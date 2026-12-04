"""Newer BISburg releases: notice and one-click install (D-owner-2026-12-04-localedit.15, .17).

The app asks GitHub's API for the repository's latest release at start (then at most every six hours while it
runs, switchable off on the page). When the player presses "Update", the release's installer and its `.sha256`
file are downloaded from that release only (https://github.com/<REPO>/releases/download/...), the installer is
kept only when its SHA-256 matches, then started with Inno Setup's silent switches and the app stops (stopping the
model) so the installer can replace its files; the installer starts the new version, whose page the old tab
reloads into. The model, settings and backups stay. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

from . import REPO, __version__, winsys

API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
EVERY = 6 * 3600
ASSET = re.compile(r"^BISburg-Setup-(\d+\.\d+\.\d+)\.exe$")
DETACHED_PROCESS, NEW_GROUP = 0x00000008, 0x00000200


def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3]) or (0,)


class Updates:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.latest: str | None = None
        self.url: str | None = None
        self.asset: dict | None = None        # {"name", "url", "size", "sha_url"}
        self.checked = 0.0
        self.error = ""
        self.state = "idle"                   # idle | downloading | installing | error
        self.progress = 0.0

    # ------------------------------------------------------------ check
    def check(self, force: bool = False) -> None:
        if not (self.enabled or force) or (not force and time.time() - self.checked < EVERY):
            return
        self.checked = time.time()
        threading.Thread(target=self._check, daemon=True).start()

    def _check(self) -> None:
        try:
            req = urllib.request.Request(API, headers={"User-Agent": f"bisburg-app/{__version__}",
                                                       "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.load(r)
            self.latest = str(d.get("tag_name") or "").lstrip("v") or None
            self.url = d.get("html_url")
            assets = {a.get("name"): a for a in d.get("assets", [])}
            self.asset = None
            for name, a in assets.items():
                url = str(a.get("browser_download_url") or "")
                sha = assets.get(f"{name}.sha256")
                if ASSET.match(name or "") and url.startswith(DOWNLOADS) and sha and \
                        str(sha.get("browser_download_url") or "").startswith(DOWNLOADS):
                    self.asset = {"name": name, "url": url, "size": int(a.get("size") or 0),
                                  "sha_url": sha["browser_download_url"]}
            if self.state == "error":
                self.state = "idle"
            self.error = ""
        except Exception as e:   # offline, rate-limited: the page just shows no notice
            self.error = str(e)

    def available(self) -> bool:
        return bool(self.latest and vtuple(self.latest) > vtuple(__version__))

    def status(self) -> dict:
        return {"current": __version__, "latest": self.latest, "url": self.url, "enabled": self.enabled,
                "available": self.available(), "can_install": bool(self.asset and winsys.WINDOWS and self.available()),
                "state": self.state, "progress": round(self.progress, 3), "error": self.error}

    # ------------------------------------------------------------ install
    def install(self, data: Path, stop_app) -> dict:
        if not (self.asset and self.available()):
            return {"error": "No newer version to install."}
        if not winsys.WINDOWS:
            return {"error": "Updating from the app works on Windows only."}
        if self.state in ("downloading", "installing"):
            return {"ok": True}
        self.state, self.progress, self.error = "downloading", 0.0, ""
        threading.Thread(target=self._install, args=(dict(self.asset), data, stop_app), daemon=True).start()
        return {"ok": True}

    def _install(self, a: dict, data: Path, stop_app) -> None:
        try:
            d = data / "updates"
            d.mkdir(parents=True, exist_ok=True)
            for old in d.glob("BISburg-Setup-*"):
                old.unlink(missing_ok=True)
            hdr = {"User-Agent": f"bisburg-app/{__version__}"}
            with urllib.request.urlopen(urllib.request.Request(a["sha_url"], headers=hdr), timeout=30) as r:
                want = r.read(4096).decode("ascii", "replace").split()[0].lower()
            if not re.fullmatch(r"[0-9a-f]{64}", want):
                raise RuntimeError("the release's checksum file is not readable")
            exe, part = d / a["name"], d / (a["name"] + ".part")
            h, done = hashlib.sha256(), 0
            with urllib.request.urlopen(urllib.request.Request(a["url"], headers=hdr), timeout=60) as r, \
                    open(part, "wb") as f:
                while True:
                    buf = r.read(1 << 20)
                    if not buf:
                        break
                    f.write(buf)
                    h.update(buf)
                    done += len(buf)
                    self.progress = done / a["size"] if a["size"] else 0.0
            if h.hexdigest() != want:
                part.unlink(missing_ok=True)
                raise RuntimeError("the downloaded installer does not match the release's checksum; nothing was run")
            os.replace(part, exe)
            self.state = "installing"
            subprocess.Popen([str(exe), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                              "/FORCECLOSEAPPLICATIONS", "/STARTEDBY=update"],
                             close_fds=True, creationflags=DETACHED_PROCESS | NEW_GROUP)
            time.sleep(1.0)
            stop_app()
        except Exception as e:
            self.state, self.error = "error", str(e)
