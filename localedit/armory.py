"""The PD2 armory for the import: any player's online character, by name or by link.

`pd2save.armory` turns the armory's answer into a single-player character and never goes to the network;
this module fetches that answer on the player's own PC, and only when the player asks for an import.

What is accepted, as on bisburg.com: a bare character name, a projectdiablo2.com character link
(/character/<name>, /armory/character/<name>) or a pd2.tools build link (/builds/character/<name>). A link
only carries the name in its path; only the name is ever sent.

Sources, in order:
  1. https://api.projectdiablo2.com/game/character/<name>  GET  (PD2's own armory),
  2. https://export.exiledagain.org:8443/export  POST {"name": ...}  (the export page's copy of 1., asked only
     when 1. did not give a character).
The import also asks
  3. https://api.pd2.tools/api/v1/characters/<name>  GET: pd2.tools' stored copy of the armory answer. Copies
     made before the armory dropped them hold a rare item's name and affix ids and poison as stored;
     `pd2save.armory` uses them only on items it checks to be the same item, so an old copy never adds, drops
     or changes an item. When it fails, is slow or has no such character, the import runs on the armory alone.

Answers are kept for ten minutes (the preview and its "Do it" convert the same input), at most eight names.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlsplit

from . import __version__

API_URL = "https://api.projectdiablo2.com/game/character/{name}"
EXPORT_URL = "https://export.exiledagain.org:8443/export"
PD2TOOLS_URL = "https://api.pd2.tools/api/v1/characters/{name}"
TIMEOUT = 20.0
PD2TOOLS_TIMEOUT = 10.0
MAX_BYTES = 2 * 1024 * 1024            # armory answers are about 100 KB
PD2TOOLS_MAX_BYTES = 8 * 1024 * 1024   # 4-16 MB decoded, nearly all of it the damage calculator, which is cut off
CACHE_TTL = 10 * 60.0
CACHE_SIZE = 8
USER_AGENT = f"bisburg-app/{__version__} (single-player save editor; a lookup only when the player asks)"
PROGRESS = ("normal", "nightmare", "hell", "done")
PROGRESS_WORDS = {"normal": "nothing unlocked", "nightmare": "Nightmare unlocked", "hell": "Hell unlocked",
                  "done": "every quest and waypoint done in all three difficulties"}

# PD2 names are 2-15 letters with at most one '-' or '_'; the export endpoint takes up to 16 of A-Za-z0-9_-.
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{2,16}$")
_PATHS = (
    ("pd2.tools", re.compile(r"^/builds/character/([^/?#]+)")),
    ("projectdiablo2.com", re.compile(r"^/(?:armory/)?character/([^/?#]+)")),
)
_PT_CUT = re.compile(rb',\s*"damageCalculation"\s*:')


class ArmoryError(Exception):
    """A lookup that gave no usable character; `message` is safe to show the player."""

    def __init__(self, message: str, not_found: bool = False):
        super().__init__(message)
        self.message = message
        self.not_found = not_found


def character_name(text: str) -> str:
    """The character name in a bare name or a pd2.tools / projectdiablo2.com character link. Anything else is
    refused before anything is fetched."""
    s = (text or "").strip().strip("<>").strip()
    if not s:
        raise ArmoryError("Give a character name or a pd2.tools / projectdiablo2.com character link.")
    if "/" in s or "." in s:
        try:
            parts = urlsplit(s if "://" in s else "https://" + s)
        except ValueError:
            parts = None
        host = (parts.hostname or "").lower() if parts else ""
        for domain, rx in _PATHS:
            if host == domain or host.endswith("." + domain):
                m = rx.match(parts.path or "")
                if m:
                    s = unquote(m.group(1))
                    break
        else:
            raise ArmoryError("Only pd2.tools build links (/builds/character/<name>) and "
                              "projectdiablo2.com character links (/character/<name>) are understood.")
    if not NAME_RE.fullmatch(s):
        raise ArmoryError(f"{s[:40]!r} is not a PD2 character name.")
    return s


# ---- what the chat box reads as an import, in code: a name or a link is not for the model to spell ----------

_LINK = re.compile(r"(?:https?://)?(?:[\w-]+\.)*(?:pd2\.tools|projectdiablo2\.com)/[^\s<>\"']+", re.I)
_IMPORT = re.compile(r"^\s*(?:(?:please|pls|can you|could you)\s+)?import\b[\s:]*(.*)$", re.I | re.S)
_FILLER = {"the", "my", "a", "an", "this", "that", "online", "armory", "ladder", "pd2", "character", "char",
           "build", "player", "named", "called", "from", "of", "link"}
_AS = re.compile(r"\b(?:as|name\s+(?:it|him|her)|call\s+(?:it|him|her))\s+[\"']?([A-Za-z][A-Za-z_-]{1,14})\b", re.I)
_DONE = re.compile(r"\b(?:every(?:thing)?|all)\b.*\b(?:unlocked|done|finished|difficult)|\b(?:finished|completed)\b", re.I)
_DIFF = re.compile(r"\b(nightmare|hell)\b", re.I)


def spot(text: str) -> tuple[dict, bool] | None:
    """(the import command, were there other words) when `text` asks for an armory import: it holds a character
    link, or reads "import <name>". None for anything else, which goes to the model as before."""
    text = " ".join(str(text or "").split())
    m = _LINK.search(text)
    if m:
        src = m.group(0).rstrip(".,;:!?)]>")
        rest = (text[:m.start()] + " " + text[m.end():]).strip()
        try:
            character_name(src)
        except ArmoryError:
            return None
    else:
        m = _IMPORT.match(text)
        if not m:
            return None
        words = m.group(1).split()
        while words and words[0].lower().strip(":,") in _FILLER:
            words.pop(0)
        if not words:
            return None
        src = words[0].strip("\"'.,;:!?()<>")
        if not NAME_RE.fullmatch(src):
            return None
        rest = " ".join(words[1:])
    cmd: dict = {"do": "import", "from": src}
    a = _AS.search(rest)
    if a:
        cmd["name"] = a.group(1)
        rest = rest[:a.start()] + " " + rest[a.end():]
    if _DONE.search(rest):
        cmd["difficulty"] = "done"
        rest = _DONE.sub(" ", rest)
    else:
        d = _DIFF.search(rest)
        if d:
            cmd["difficulty"] = d.group(1).lower()
    left = [w for w in re.findall(r"[a-z0-9']+", rest.lower())
            if w not in _FILLER and w not in ("import", "please", "pls", "in", "with", "and", "to", "up", "me", "for",
                                              "nightmare", "hell", "unlocked", "sp", "single", "player", "singleplayer",
                                              "into", "save", "new", "as", "it", "is")]
    return cmd, bool(left)


# ---- fetching -------------------------------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The hosts are fixed: a redirect could point anywhere, so it is an error, never followed."""

    def redirect_request(self, *a, **kw):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _http(method: str, url: str, body: dict | None = None, timeout: float = TIMEOUT, limit: int = MAX_BYTES,
          cut: re.Pattern | None = None) -> tuple[int, bytes]:
    """(status, body) of one request. Raises on a network failure, an answer over `limit` or one that takes
    longer than `timeout` in all. `cut`: reading stops where this first matches (the rest is never needed)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdr = {"Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": USER_AGENT}
    if data is not None:
        hdr["Content-Type"] = "application/json"
    t0 = time.monotonic()
    try:
        r = _OPENER.open(urllib.request.Request(url, data=data, headers=hdr, method=method), timeout=timeout)
    except urllib.error.HTTPError as e:   # an answer with a status: the armory's "no such character" is a 500
        r = e
    with r:
        gz = (r.headers.get("Content-Encoding") or "").lower() == "gzip"
        z = zlib.decompressobj(16 + zlib.MAX_WBITS) if gz else None
        out = bytearray()
        while True:
            chunk = r.read(64 * 1024)
            if not chunk:
                break
            start = max(0, len(out) - 64)
            out += z.decompress(chunk) if z else chunk
            if cut:
                m = cut.search(out, start)
                if m:
                    del out[m.end():]
                    break
            if len(out) > limit:
                raise ValueError("answer too large")
            if time.monotonic() - t0 > timeout:
                raise TimeoutError("answer too slow")
        return int(getattr(r, "status", None) or r.code), bytes(out)


def _check(data) -> dict:
    """The armory answer if it has the shape the converter reads, else ArmoryError."""
    if not isinstance(data, dict):
        raise ArmoryError("The armory answered with something that is not a character.")
    ch = data.get("character")
    if not isinstance(ch, dict) or not isinstance(data.get("items"), list):
        raise ArmoryError("The armory's answer has changed shape (no character or items).")
    cls = ch.get("class")
    if not isinstance(ch.get("name"), str) or not isinstance(ch.get("level"), int) \
            or not isinstance(cls, dict) or not isinstance(cls.get("id"), int):
        raise ArmoryError("The armory's answer has changed shape (character name, level or class missing).")
    return data


def _not_found(status: int, body: bytes) -> bool:
    # api.projectdiablo2.com answers an unknown name with 500 {"name": "GeneralError", "message": "Failed to
    # parse character: <name>. ..."}; the export page passes that on with status 200.
    if status not in (200, 404, 500) or len(body) > 4096:
        return False
    try:
        err = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    if not isinstance(err, dict) or "character" in err:
        return False
    msg = str(err.get("message", "")).lower()
    return "failed to parse character" in msg or err.get("className") == "not-found" or status == 404


_lock = threading.Lock()
_cache: dict[str, tuple[float, dict]] = {}
_pt_cache: dict[str, tuple[float, dict]] = {}


def _kept(cache: dict, key: str):
    with _lock:
        hit = cache.get(key)
        return hit[1] if hit and time.monotonic() - hit[0] < CACHE_TTL else None


def _keep(cache: dict, key: str, value) -> None:
    with _lock:
        cache.pop(key, None)
        cache[key] = (time.monotonic(), value)
        while len(cache) > CACHE_SIZE:
            cache.pop(next(iter(cache)))


def fetch(name_or_link: str, http=_http) -> dict:
    """The armory's answer (checked) for a name or link. ArmoryError says why there is none."""
    name = character_name(name_or_link)
    hit = _kept(_cache, name.lower())
    if hit is not None:
        return hit
    errors, not_found = [], 0
    for method, url, body in (("GET", API_URL.format(name=name), None), ("POST", EXPORT_URL, {"name": name})):
        host = urlsplit(url).hostname or url
        try:
            status, raw = http(method, url, body)
        except Exception as e:   # down, refused, TLS, timeout, too large
            errors.append(f"{host}: {type(e).__name__}")
            continue
        if _not_found(status, raw):
            not_found += 1
            continue
        if status != 200:
            errors.append(f"{host}: HTTP {status}")
            continue
        try:
            data = _check(json.loads(raw.decode("utf-8")))
        except ArmoryError as e:
            errors.append(f"{host}: {e.message}")
            continue
        except (UnicodeDecodeError, ValueError):
            errors.append(f"{host}: not JSON")
            continue
        _keep(_cache, name.lower(), data)
        return data
    if not_found:
        raise ArmoryError(f"The PD2 armory has no character named {name!r} (online characters only; check the "
                          "spelling)." + (f" ({'; '.join(errors)})" if errors else ""), not_found=True)
    raise ArmoryError("The PD2 armory could not be reached (" + "; ".join(errors) + "). Check the internet "
                      "connection and try again.")


# ---- pd2.tools' copy: only what pd2save compares (is it still the same item?) and reads -------------------------

_PT_ITEM_KEYS = ("id", "base_code", "is_ethereal", "socket_count")
_PT_MOD_KEYS = ("name", "values", "corrupted")


def parse_pd2tools(raw: bytes) -> dict:
    """pd2.tools' character answer without its `damageCalculation` (and what follows it). ValueError if it is
    not a character with items."""
    text = raw.decode("utf-8", errors="strict")
    data = None
    m = re.search(r',\s*"damageCalculation"\s*:', text)
    if m and m.start() > 0:
        try:
            data = json.loads(text[:m.start()] + "}")
        except ValueError:
            data = None
    if data is None:
        data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list) \
            or not isinstance(data.get("character"), dict):
        raise ValueError("no character or items")
    return data


def _pt_item(it):
    if not isinstance(it, dict):
        return None
    out = {k: it[k] for k in _PT_ITEM_KEYS if k in it}
    q = it.get("quality")
    if isinstance(q, dict):
        out["quality"] = {"id": q.get("id")}
    mods = it.get("modifiers")
    if isinstance(mods, list):
        out["modifiers"] = [{k: m[k] for k in _PT_MOD_KEYS if k in m} for m in mods if isinstance(m, dict)]
    if isinstance(it.get("rare"), dict):
        out["rare"] = it["rare"]
    if isinstance(it.get("socketed"), list):
        out["socketed"] = [_pt_item(c) for c in it["socketed"]]
    return out


def prune_pd2tools(data: dict) -> dict:
    ch = data.get("character") if isinstance(data.get("character"), dict) else {}
    merc = data.get("mercenary") if isinstance(data.get("mercenary"), dict) else {}
    season, upd = ch.get("season"), data.get("lastUpdated")
    return {"status": "ok",
            "season": season if isinstance(season, int) and not isinstance(season, bool) else None,
            "updated": upd if isinstance(upd, int) and not isinstance(upd, bool) else None,
            "items": [_pt_item(i) for i in data["items"] if isinstance(i, dict)],
            "mercenary": {"items": [_pt_item(i) for i in merc.get("items") or [] if isinstance(i, dict)]}}


def _ids(items) -> set:
    out: set = set()
    for it in items if isinstance(items, list) else []:
        if isinstance(it, dict):
            if isinstance(it.get("id"), int):
                out.add(it["id"])
            out |= _ids(it.get("socketed"))
    return out


def _useful(it: dict) -> bool:
    """An item (or one of its socketed items) with something the armory does not give."""
    if it.get("rare") or any(m.get("name") == "poisonmindam" for m in it.get("modifiers") or []):
        return True
    return any(isinstance(c, dict) and _useful(c) for c in it.get("socketed") or [])


def trim_pd2tools(pt: dict, data: dict) -> dict:
    """What goes to the converter beside the armory answer: only the items of pd2.tools' copy whose id is an
    armory item's and that carry something the armory does not give."""
    if pt.get("status") != "ok":
        return {k: pt[k] for k in ("status", "message") if k in pt}
    merc = data.get("mercenary") if isinstance(data.get("mercenary"), dict) else {}
    have = _ids(data.get("items")) | _ids(merc.get("items"))

    def keep(items):
        return [i for i in items or [] if isinstance(i, dict) and i.get("id") in have and _useful(i)]
    return {"status": "ok", "season": pt.get("season"), "updated": pt.get("updated"),
            "items": keep(pt.get("items")), "mercenary": {"items": keep((pt.get("mercenary") or {}).get("items"))}}


def pd2tools(name_or_link: str, http=_http) -> dict:
    """pd2.tools' copy of the character, pruned: {"status": "ok", ...} or {"status": "none" | "failed",
    "message"}. Never raises for pd2.tools' sake."""
    name = character_name(name_or_link)
    hit = _kept(_pt_cache, name.lower())
    if hit is not None:
        return hit
    try:
        status, raw = http("GET", PD2TOOLS_URL.format(name=name), None, PD2TOOLS_TIMEOUT, PD2TOOLS_MAX_BYTES, _PT_CUT)
    except Exception as e:
        res = {"status": "failed", "message": f"pd2.tools did not answer ({type(e).__name__})"}
    else:
        if status == 404:
            res = {"status": "none", "message": f"pd2.tools has no character named {name!r}"}
        elif status != 200:
            res = {"status": "failed", "message": f"pd2.tools answered HTTP {status}"}
        else:
            try:
                res = prune_pd2tools(parse_pd2tools(raw))
            except ValueError as e:
                res = {"status": "failed", "message": f"pd2.tools' answer was not usable ({e})"}
    _keep(_pt_cache, name.lower(), res)
    return res


def both(name_or_link: str) -> tuple[dict, dict]:
    """(the armory's answer, pd2.tools' copy cut down to what the converter may use), asked at the same time.
    An armory failure is the import's failure (ArmoryError); pd2.tools' never is."""
    character_name(name_or_link)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, p = pool.submit(fetch, name_or_link), pool.submit(pd2tools, name_or_link)
        data = a.result()
        try:
            pt = p.result()
        except Exception as e:
            pt = {"status": "failed", "message": f"pd2.tools was not asked ({type(e).__name__})"}
    return data, trim_pd2tools(pt, data)
