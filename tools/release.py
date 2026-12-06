"""Publish a release on GitHub: tag v<version> on the commit the installer was built from, attach the installer
and its .sha256 (the app's updater takes only `BISburg-Setup-<version>.exe` with its `.sha256` from the same
release).

    sh localedit/windows/build.sh
    python3 tools/release.py --token-file PATH --notes notes.md

build.sh runs `python3 tools/release.py --check VERSION` first (stops when tag v<version> already exists, here or
on GitHub) and, once built, writes the full SHA of the commit it built next to the installer
(`BISburg-Setup-<version>.commit`). The release is tagged on that SHA, never on whatever main is at publish time:
two sessions releasing at once each get their tag on their own build. The tag ref is created first and on its
own, so of two releases of the same version only one gets through.

The token (a GitHub token with contents:write on this repository) is read from the file and never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "spzz10/bisburg"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "localedit/windows/out"


def call(token: str, method: str, url: str, body=None, raw: bytes | None = None, kind="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
        "Content-Type": kind, "User-Agent": "bisburg-release"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


def version_at(ref: str | None = None) -> str:
    text = git("show", f"{ref}:localedit/__init__.py").stdout if ref else (ROOT / "localedit/__init__.py").read_text()
    m = re.search(r'__version__ = "([^"]+)"', text)
    if not m:
        raise SystemExit(f"no __version__ in localedit/__init__.py{' at ' + ref if ref else ''}")
    return m.group(1)


def refuse_existing_tag(version: str) -> None:
    """Stop when tag v<version> exists in this checkout or on GitHub (that version was released already)."""
    tag = f"v{version}"
    if git("rev-parse", "-q", "--verify", f"refs/tags/{tag}").returncode == 0:
        raise SystemExit(f"tag {tag} already exists here: {version} was released already; bump __version__ "
                         f"in localedit/__init__.py to the next free number")
    remote = git("ls-remote", "--tags", "origin", f"refs/tags/{tag}")
    if remote.returncode != 0:
        raise SystemExit(f"could not ask GitHub whether tag {tag} exists (git ls-remote failed): "
                         f"{remote.stderr.strip()}")
    if remote.stdout.strip():
        raise SystemExit(f"tag {tag} already exists on GitHub ({remote.stdout.split()[0][:12]}): {version} was "
                         f"released already; git fetch, rebase on origin/main and take the next version number")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", metavar="VERSION", help="only check that tag v<VERSION> is free (build.sh runs this)")
    ap.add_argument("--token-file")
    ap.add_argument("--notes", help="a Markdown file: the release's text")
    a = ap.parse_args()
    if a.check:
        refuse_existing_tag(a.check)
        return
    if not (a.token_file and a.notes):
        ap.error("--token-file and --notes are required")
    version = version_at()
    refuse_existing_tag(version)
    exe = OUT / f"BISburg-Setup-{version}.exe"
    if not exe.is_file():
        raise SystemExit(f"build it first: {exe} is missing")
    built = exe.with_suffix(".commit")
    if not built.is_file():
        raise SystemExit(f"{built.name} is missing: build the installer again with localedit/windows/build.sh, "
                         f"which records the commit it builds")
    sha = built.read_text().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SystemExit(f"{built.name} does not hold a commit SHA: build the installer again")
    if version_at(sha) != version:
        raise SystemExit(f"{exe.name} was built from {sha[:12]}, whose version is {version_at(sha)}, not {version}: "
                         f"build the installer again")
    if git("fetch", "-q", "origin", "main").returncode != 0 or \
            git("merge-base", "--is-ancestor", sha, "FETCH_HEAD").returncode != 0:
        raise SystemExit(f"the built commit {sha[:12]} is not on GitHub's main: push it first "
                         f"(git push origin HEAD:main), then release")
    shafile = exe.with_name(exe.name + ".sha256")
    shafile.write_text(f"{hashlib.sha256(exe.read_bytes()).hexdigest()}  {exe.name}\n")
    token = Path(a.token_file).expanduser().read_text().strip()
    tag = f"v{version}"
    try:   # the tag first, on the built commit: GitHub refuses a second one with the same name (422)
        call(token, "POST", f"https://api.github.com/repos/{REPO}/git/refs", {"ref": f"refs/tags/{tag}", "sha": sha})
    except urllib.error.HTTPError as e:
        if e.code == 422:
            raise SystemExit(f"tag {tag} was created on GitHub meanwhile (another release of {version}): "
                             f"nothing published; take the next version number")
        raise
    print(f"tagged {tag} on {sha[:12]}", file=sys.stderr)
    rel = call(token, "POST", f"https://api.github.com/repos/{REPO}/releases", {
        "tag_name": tag, "target_commitish": sha, "name": f"BISburg {version}",
        "body": Path(a.notes).read_text()})
    up = rel["upload_url"].split("{")[0]
    for f in (exe, shafile):
        out = call(token, "POST", f"{up}?name={f.name}", raw=f.read_bytes(), kind="application/octet-stream")
        print(out["browser_download_url"])
    print(rel["html_url"])


if __name__ == "__main__":
    main()
