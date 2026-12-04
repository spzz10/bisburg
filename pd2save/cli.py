"""JSON command line for the save manager.

    echo '{"op": "list"}' | python3 -m pd2save
    python3 -m pd2save list
    python3 -m pd2save show name=Foo section=all

Request: {"op": str, "args": {...}, "stage_if_running": bool}
Reply:   {"ok": true, "result": ...} or {"ok": false, "error": str, "refused": bool}

Used as an SSH forced command (see deploy/savehost/), the request arrives on stdin
and SSH_ORIGINAL_COMMAND is ignored, so the caller cannot run anything else.
"""

from __future__ import annotations

import json
import sys

from .ops import GameRunning, Refused, SaveManager

MAX_REQUEST = 256 * 1024   # four trimmed armory characters for `simulate` (~40 KB each, D244.1)


def handle(req: dict, mgr: SaveManager | None = None) -> dict:
    if not isinstance(req, dict) or not isinstance(req.get("op"), str):
        return {"ok": False, "error": "request must be an object with an 'op' string", "refused": True}
    args = req.get("args") or {}
    if not isinstance(args, dict):
        return {"ok": False, "error": "'args' must be an object", "refused": True}
    try:
        mgr = mgr or SaveManager.from_config()
        result = mgr.run(req["op"], args, stage_if_running=bool(req.get("stage_if_running")))
        return {"ok": True, "result": result}
    except GameRunning as e:
        return {"ok": False, "error": str(e), "refused": True, "game_running": True}
    except Refused as e:
        return {"ok": False, "error": str(e), "refused": True}
    except TypeError as e:  # wrong/missing argument names
        return {"ok": False, "error": f"bad arguments: {e}", "refused": True}
    except Exception as e:  # never leak a traceback to the caller
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "refused": False}


def _coerce(v: str):
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    if v.lstrip("-").isdigit():
        return int(v)
    if v.startswith(("[", "{")):
        return json.loads(v)
    return v


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        req = {"op": argv[0], "args": dict((a.split("=", 1)[0], _coerce(a.split("=", 1)[1]))
                                          for a in argv[1:] if "=" in a)}
    else:
        raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
        if len(raw) > MAX_REQUEST:
            print(json.dumps({"ok": False, "error": "request too large", "refused": True}))
            return 2
        try:
            req = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            print(json.dumps({"ok": False, "error": "request is not JSON", "refused": True}))
            return 2
    out = handle(req)
    sys.stdout.write(json.dumps(out, default=str) + "\n")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
