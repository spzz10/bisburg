"""Where things are on the player's PC (D-owner-2026-12-04-localedit.9). Standard library only.

PD2 keeps single-player saves in `<Diablo II>\\Save` (not `Saved Games`, not `Save\\ProjectD2`, which holds the
online characters). The install is found through the registry's `InstallPath` (HKCU, then HKLM's 32-bit view), kept only
when `ProjectD2\\ProjectDiablo.dll` is there, then a few usual folders. An unelevated game under Program Files may
have its writes redirected to `%LOCALAPPDATA%\\VirtualStore`: when that copy of the Save folder holds
characters, it is the one the game reads, so it wins.
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path, PureWindowsPath

WINDOWS = sys.platform == "win32"
APP_NAME = "BISburg"
CREATE_NO_WINDOW = 0x08000000
_JOBS: list = []          # job handles kept open for the app's life (tie_to_app)


def data_dir() -> Path:
    """Backups, tables, the model and the config: per user, never in the game folder. The first builds used
    `PD2ChatEditor`; that folder (with its 3 GB model) is moved over once."""
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    new, old = base / "BISburg", base / "PD2ChatEditor"
    if not new.exists() and old.is_dir():
        try:
            os.replace(old, new)
        except OSError:
            return old
    return new


def tie_to_app(proc) -> bool:
    """Windows: put `proc` in a job object that kills it when this process ends, however it ends (Quit, a
    closed tab, a crash, Task Manager), so the model never stays in the graphics card's memory without the app.
    Elsewhere nothing: stop() covers a normal exit. Standard library only (ctypes)."""
    if not WINDOWS:
        return False
    import ctypes
    from ctypes import wintypes

    class IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("r_ops", "w_ops", "o_ops", "r_bytes", "w_bytes", "o_bytes")]

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k32.CreateJobObjectW(None, None)
    if not job:
        return False
    info = Extended()
    info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):   # ExtendedLimitInformation
        return False
    if not k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):
        return False
    _JOBS.append(job)
    return True


def _registry_paths() -> list[Path]:
    if not WINDOWS:
        return []
    import winreg
    out = []
    for root, sub, flags in ((winreg.HKEY_CURRENT_USER, r"Software\Blizzard Entertainment\Diablo II", 0),
                             (winreg.HKEY_LOCAL_MACHINE, r"Software\Blizzard Entertainment\Diablo II",
                              winreg.KEY_WOW64_32KEY),
                             (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Blizzard Entertainment\Diablo II", 0)):
        try:
            with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | flags) as k:
                v, _ = winreg.QueryValueEx(k, "InstallPath")
                if v:
                    out.append(Path(v))
        except OSError:
            continue
    return out


def _usual_paths() -> list[Path]:
    if not WINDOWS:
        home = Path.home()
        return [home / "Games/project-diablo-2/drive_c/Program Files (x86)/Diablo II"]
    drives = [f"{d}:\\" for d in "CDEFG"]
    names = [r"Program Files (x86)\Diablo II", r"Program Files\Diablo II", r"Diablo II", r"Games\Diablo II",
             r"bnet\Diablo II", r"Blizzard\Diablo II"]
    return [Path(d) / n for d in drives for n in names]


def is_pd2(game: Path) -> bool:
    return (game / "ProjectD2" / "ProjectDiablo.dll").is_file()


def find_game() -> Path | None:
    seen = set()
    for p in _registry_paths() + _usual_paths():
        key = str(p).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if is_pd2(p):
                return p
        except OSError:
            continue
    return None


def save_dir_for(game: Path) -> Path:
    save = game / "Save"
    if WINDOWS:
        local = Path(os.environ.get("LOCALAPPDATA") or "")
        drive = game.drive
        rel = str(game)[len(drive):].lstrip("\\/")
        vs = local / "VirtualStore" / rel / "Save"
        if vs.is_dir() and any(vs.glob("*.d2s")):
            return vs
    return save


def game_running() -> bool:
    """Is a Diablo II Game.exe running (its saves must not be written then).

    A tasklist that fails counts as running (writes refused, nothing lost). Its output is matched as bytes, so a
    Windows language or code page cannot break the check.
    """
    if not WINDOWS:
        from pd2save.ops import game_running_proc
        return game_running_proc()
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Game.exe", "/FO", "CSV", "/NH"],
                           capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return True   # unknown = assume it runs: a refused write is better than a save the game overwrites
    if r.returncode != 0:
        return True   # tasklist failed: unknown = running
    return b"game.exe" in r.stdout.lower()


def is_access_error(e: OSError) -> bool:
    """True only for genuine permission or write-protect errors; False for sharing locks and disk-full."""
    win, no = getattr(e, "winerror", None), e.errno
    if win in (32, 33, 39, 112) or no in (errno.EBUSY, errno.ENOSPC):
        return False
    return (
        win in (5, 19)
        or no in (errno.EACCES, errno.EPERM, errno.EROFS)
        or isinstance(e, PermissionError)
    )


def can_write(folder: Path) -> OSError | None:
    """Create and remove a tiny probe file in `folder`; return None on success or the OSError on failure."""
    probe = Path(folder) / f".bisburg-write-test-{os.getpid()}-{threading.get_ident()}.tmp"
    try:
        probe.unlink(missing_ok=True)
    except OSError as e:
        return e
    try:
        with open(probe, "xb") as f:
            f.write(b"0")
    except OSError as e:
        with contextlib.suppress(OSError):
            probe.unlink(missing_ok=True)
        return e
    for _ in range(2):
        try:
            probe.unlink(missing_ok=True)
            break
        except OSError:
            pass
    return None


def under_program_files(path: Path | str) -> bool:
    """True when `path` sits inside a Windows Program Files folder (works on Linux for Windows path strings)."""
    parts = tuple(p.lower() for p in PureWindowsPath(str(path)).parts)
    if any(p == "program files" or p.startswith("program files (") for p in parts):
        return True
    for env in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        raw = os.environ.get(env, "").strip()
        if not raw:
            continue
        wp = PureWindowsPath(raw)
        ep = tuple(p.lower() for p in wp.parts)
        if wp.name and len(parts) >= len(ep) and parts[: len(ep)] == ep:
            return True
    return False


def read_only_files(folder: Path, only: set[str] | None = None) -> list[str]:
    """Sorted names of save files in `folder` marked read-only (restricted to `only` when provided)."""
    p = Path(folder)
    want = {n.lower() for n in only} if only is not None else None
    try:
        dir_ok = os.access(p, os.W_OK)
    except OSError:
        dir_ok = False
    out: list[str] = []
    seen: set[str] = set()
    for g in ("*.d2s", "*.stash"):
        try:
            matches = list(p.glob(g))
        except OSError:
            continue
        for f in matches:
            if f.name in seen:
                continue
            if want is not None and f.name.lower() not in want:
                continue
            try:
                if not (f.stat().st_mode & stat.S_IWRITE) or (dir_ok and not os.access(f, os.W_OK)):
                    seen.add(f.name)
                    out.append(f.name)
            except OSError:
                continue
    return sorted(out)
