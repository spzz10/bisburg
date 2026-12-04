"""Publish a release on GitHub: tag v<version> on the pushed main, attach the installer and its .sha256
(the app's updater takes only `BISburg-Setup-<version>.exe` with its `.sha256` from the same release).

    sh localedit/windows/build.sh
    python3 tools/release.py --token-file PATH --notes notes.md

The token (a GitHub token with contents:write on this repository) is read from the file and never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
from pathlib import Path

REPO = "spzz10/bisburg"
ROOT = Path(__file__).resolve().parents[1]


def call(token: str, method: str, url: str, body=None, raw: bytes | None = None, kind="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
        "Content-Type": kind, "User-Agent": "bisburg-release"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--notes", required=True, help="a Markdown file: the release's text")
    a = ap.parse_args()
    version = re.search(r'__version__ = "([^"]+)"', (ROOT / "localedit/__init__.py").read_text()).group(1)
    exe = ROOT / "localedit/windows/out" / f"BISburg-Setup-{version}.exe"
    if not exe.is_file():
        raise SystemExit(f"build it first: {exe} is missing")
    sha = exe.with_name(exe.name + ".sha256")
    sha.write_text(f"{hashlib.sha256(exe.read_bytes()).hexdigest()}  {exe.name}\n")
    token = Path(a.token_file).expanduser().read_text().strip()
    rel = call(token, "POST", f"https://api.github.com/repos/{REPO}/releases", {
        "tag_name": f"v{version}", "target_commitish": "main", "name": f"BISburg {version}",
        "body": Path(a.notes).read_text()})
    up = rel["upload_url"].split("{")[0]
    for f in (exe, sha):
        out = call(token, "POST", f"{up}?name={f.name}", raw=f.read_bytes(), kind="application/octet-stream")
        print(out["browser_download_url"])
    print(rel["html_url"])


if __name__ == "__main__":
    main()
