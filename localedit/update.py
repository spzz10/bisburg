"""Is there a newer BISburg release (D-owner-2026-12-04-localedit.15)?

The app asks GitHub's API for the repository's latest release at start (then at most every six hours while it
runs) and the page shows a notice with a link to it. That request is the app's only network traffic besides the
model's one download; it can be switched off on the page. Nothing is downloaded or installed by this module.
Standard library only.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

from . import REPO, __version__

API = f"https://api.github.com/repos/{REPO}/releases/latest"
EVERY = 6 * 3600


def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3]) or (0,)


class Updates:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.latest: str | None = None
        self.url: str | None = None
        self.checked = 0.0
        self.error = ""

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
            self.error = ""
        except Exception as e:   # offline, rate-limited: the page just shows no notice
            self.error = str(e)

    def status(self) -> dict:
        return {"current": __version__, "latest": self.latest, "url": self.url, "enabled": self.enabled,
                "available": bool(self.latest and vtuple(self.latest) > vtuple(__version__))}
