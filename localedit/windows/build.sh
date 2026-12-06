#!/bin/sh
# Build the BISburg installer. Run from the repository's root:
#   sh localedit/windows/build.sh            -> localedit/windows/out/BISburg-Setup-<version>.exe
# Downloads two pinned files (checked by SHA-256): the embedded Python and llama.cpp's Windows Vulkan build.
# Inno Setup runs in a container (rootless podman).
set -eu
VERSION=${VERSION:-$(python3 -c 'import re;print(re.search(r"__version__ = \"([^\"]+)",open("localedit/__init__.py").read()).group(1))')}
PY=3.13.17
PY_ZIP=python-$PY-embed-amd64.zip
PY_SHA=9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38
LLAMA=b12977
LLAMA_ZIP=llama-$LLAMA-bin-win-vulkan-x64.zip
LLAMA_SHA=7eb25d19b6279242eadcd6bca45a1ffb2660b7de7fe074014ae6e2dc739c511f

ROOT=$(pwd)
W=$ROOT/localedit/windows
# a version whose tag exists (here or on GitHub) was released already: stop before building it again
python3 "$ROOT/tools/release.py" --check "$VERSION"
# the commit this build is made from: tools/release.py tags exactly this one
COMMIT=$(git -C "$ROOT" rev-parse HEAD)
DIRTY=$(git -C "$ROOT" status --porcelain -- pd2save localedit)
rm -f "$W/out/BISburg-Setup-$VERSION.commit"
CACHE=$W/cache
B=$W/build
mkdir -p "$CACHE"
fetch() {   # url file sha
  [ -f "$CACHE/$2" ] || curl -sfL --retry 3 -o "$CACHE/$2.part" "$1" && { [ -f "$CACHE/$2" ] || mv "$CACHE/$2.part" "$CACHE/$2"; }
  echo "$3  $CACHE/$2" | sha256sum -c - >/dev/null || { echo "checksum mismatch: $2" >&2; rm -f "$CACHE/$2"; exit 1; }
}
fetch "https://www.python.org/ftp/python/$PY/$PY_ZIP" "$PY_ZIP" "$PY_SHA"
fetch "https://github.com/ggml-org/llama.cpp/releases/download/$LLAMA/$LLAMA_ZIP" "$LLAMA_ZIP" "$LLAMA_SHA"

rm -rf "$B" && mkdir -p "$B/python" "$B/llama" "$B/app"
unzip -q "$CACHE/$PY_ZIP" -d "$B/python"
# the embedded Python reads only its ._pth: add the app folder
printf 'python313.zip\n.\n..\\app\n' > "$B/python/python313._pth"
unzip -q "$CACHE/$LLAMA_ZIP" -d "$B/llama"
# the app: pd2save and localedit, without the tests, the eval and this folder (the template comes along)
tar -C "$ROOT" --exclude=__pycache__ --exclude='pd2save/tests' --exclude='localedit/tests' --exclude='localedit/evals' \
    --exclude='localedit/windows' -cf - pd2save localedit | tar -C "$B/app" -xf -
git -C "$ROOT" rev-parse --short=12 HEAD > "$B/app/REVISION" 2>/dev/null || true
du -sh "$B"

podman run --rm --userns=keep-id:uid=1000,gid=101 -v "$W":/work docker.io/amake/innosetup:latest \
    "/DAppVersion=$VERSION" installer.iss
if [ -z "$DIRTY" ]; then
    echo "$COMMIT" > "$W/out/BISburg-Setup-$VERSION.commit"
else
    echo "uncommitted changes in pd2save/ or localedit/: this build records no commit and cannot be released" >&2
fi
ls -la "$W/out"
sha256sum "$W"/out/*.exe
