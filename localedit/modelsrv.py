"""The model on the player's PC (D-owner-2026-12-04-localedit.1, .8, .14): download it once, run llama-server.

The weights come from one pinned Hugging Face revision and are kept only when their SHA-256 matches. llama-server
(the llama.cpp build shipped next to the app) listens on 127.0.0.1 only. It is started when the app starts, put to
sleep (stopped, the graphics card's memory freed) after a while without requests and woken by the next one, and
stopped when the app stops; on Windows it sits in a job object that closes with the app, so it cannot outlive it
even when the app is killed. Standard library only.

`MODELS` are the models the app offers. A model is offered only when it scored at least as well as the default on
the eval (localedit/evals, D-owner-2026-12-04-localedit.6, .18); `vram_gb` is what it measured with the app's 8k
context. The smallest is the default (owner 2026-12-04: it does fine and downloads fastest); Settings switches.
"""

from __future__ import annotations

import errno
import hashlib
import http.client
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from . import winsys

PORT = 18571
PORTS_TRIED = 10     # 18571 taken by another program or reserved by Windows (Hyper-V, WSL, Docker): the next free one
# llama-server's log when it cannot listen on its port: "couldn't bind HTTP server socket, hostname: ..., port: ..."
BIND_FAILED = re.compile(r"couldn't bind|failed to bind|address already in use|access permissions", re.I)


def reserved_ports_help(again: str) -> str:
    """What to do when Windows has reserved the ports (the app's page and the model say the same)."""
    return ("Restart the PC (Windows picks its reserved ports again when it starts) and " + again + ". To see the "
            "reserved ports, run this in a command prompt:\nnetsh interface ipv4 show excludedportrange protocol=tcp")


def free_port(first: int, last: int, notes: list[str]) -> int:
    """The first local port from `first` to `last` that no program listens on and Windows lets us bind; 0 = none."""
    for port in range(first, last + 1):
        with socket.socket() as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                notes.append(f"127.0.0.1:{port}: in use by another program")
                continue
        try:
            with socket.socket() as s:
                s.bind(("127.0.0.1", port))
        except OSError as e:     # WinError 10013: reserved (Hyper-V, WSL, Docker)
            notes.append(f"127.0.0.1:{port}: {e}")
            continue
        return port
    return 0
CTX = 8192
LLAMA_BUILD = "b12977"
# A first load can take minutes (slow disk, no graphics card, the 9B model, antivirus scanning the file): the
# server keeps loading while its process is alive, up to this cap, then it is stopped with a plain message.
LOAD_CAP = 600.0


def download_advice(e: BaseException, kept: int) -> str:
    """Plain words for why the model download stopped, and what to do about it."""
    reason = getattr(e, "reason", None)   # URLError wraps the socket error
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 404:
            why = "The model is no longer at its download address; a BISburg update may fix this."
        elif e.code in (401, 403, 429):
            why = "The download site refused the download for now; wait a few minutes."
        else:
            why = f"The download site had a problem (HTTP {e.code}); wait a minute."
    elif isinstance(e, socket.gaierror) or isinstance(reason, socket.gaierror):
        why = "Your PC could not reach the download site; check that you are online."
    elif isinstance(e, TimeoutError) or isinstance(reason, TimeoutError):
        why = "The download stopped answering (a slow or dropped connection, or the PC went to sleep)."
    elif isinstance(e, OSError) and e.errno == errno.ENOSPC:
        why = "The disk is full; free up some space."
    elif isinstance(e, (ConnectionError, http.client.HTTPException, urllib.error.URLError)) \
            or isinstance(reason, ConnectionError):
        why = "The connection dropped during the download."
    else:
        why = f"The download stopped ({e})."
    then = (f" Press Download to pick up from the {kept / 1e9:.2f} GB already here." if kept
            else " Press Download to try again.")
    return why + then


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    quant: str
    maker: str
    license: str
    repo: str
    revision: str
    file: str
    sha256: str
    bytes: int
    vram_gb: float          # measured with -c 8192, every layer on the card
    score: str              # the eval line the player sees
    default: bool = False

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.file}"

    @property
    def page(self) -> str:
        return f"https://huggingface.co/{self.repo}/tree/{self.revision}"


MODELS: dict[str, Model] = {m.id: m for m in (
    Model("qwen3.5-4b", "Qwen3.5 4B", "Q4_K_M", "Qwen team (Alibaba Cloud)", "Apache-2.0",
          "ggml-org/Qwen3.5-4B-GGUF", "8d43d974efc48399cb58957ad49c8b26bf5a109c", "Qwen3.5-4B-Q4_K_M.gguf",
          "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14", 3032091584, 3.5,
          "the default: 88% right on 50 requests it had never seen", default=True),
    Model("qwen3.5-9b", "Qwen3.5 9B", "Q4_K_M", "Qwen team (Alibaba Cloud)", "Apache-2.0",
          "unsloth/Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5", "Qwen3.5-9B-Q4_K_M.gguf",
          "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8", 5680522464, 5.5,
          "optional: 92% on those 50 but lower on older tests, twice the download; needs an 8 GB card"),
)}
DEFAULT = next(m.id for m in MODELS.values() if m.default)

# llama-server --list-devices: "  Vulkan0: NVIDIA GeForce RTX 2080 Ti (11241 MiB, 10425 MiB free)"
DEVICE = re.compile(r"^\s*(\w+\d+):\s+(.+?)\s+\((\d+) MiB,\s+(\d+) MiB free\)", re.M)
# llama-server's log once the weights are placed: "load_tensors: offloaded 20/33 layers to GPU"
OFFLOADED = re.compile(r"offloaded (\d+)/(\d+) layers to GPU")
# llama-server's log when memory ran out ("cudaMalloc failed: out of memory", "failed to allocate ... buffer",
# Vulkan "ErrorOutOfDeviceMemory", "std::bad_alloc"): only then is "not enough memory" the reason we give
ALLOC_FAILED = re.compile(r"out of (device |host )?memory|OutOf\w*Memory|failed to allocate|unable to allocate|"
                          r"alloc\w* (buffer )?failed|cudaMalloc failed|bad_alloc|not enough memory", re.I)
# Windows error numbers Popen raises when the program is not allowed to run
BLOCKED_WHY = {5: "access was denied", 225: "Windows Defender or another antivirus program flagged it as a threat",
               1260: "a Windows policy (AppLocker or Software Restriction) blocks it",
               4551: "Windows' application control (WDAC / Smart App Control) blocks it"}
# exit codes of a llama-server that dies at once on Windows, and what they mean
CRASH_WHY = {0xC0000135: "a DLL it needs is missing (often the Microsoft Visual C++ Redistributable or a graphics driver file)",
             0xC000007B: "a DLL it needs is the wrong version or broken (reinstall BISburg or update the graphics driver)",
             0xC000001D: "this processor lacks an instruction it needs",
             0xC0000005: "it crashed (access violation), most often in the graphics driver: update the graphics driver",
             0xC0000409: "it crashed (stack buffer overrun), most often in the graphics driver: update the graphics driver"}

# How llama-server places the model, tried in this order until one loads:
#   gpu = every layer on the graphics card; fit = llama.cpp's --fit puts what fits there and the rest on the
#   processor; cpu = all on the processor (-ngl 0). A small card starts at "fit"; what worked is remembered.
OFFLOAD = ("gpu", "fit", "cpu")
OFFLOAD_ARGS = {"gpu": ["-ngl", "999"], "fit": ["--fit", "on"], "cpu": ["-ngl", "0"]}
# a placement below the usual one is remembered only for a while: a driver crash or memory another program held
# can be gone by then, so after this many starts or days the card is tried again (a real failure costs one load)
RETRY_STARTS, RETRY_DAYS = 5, 3


class ModelServer:
    def __init__(self, data: Path, llama_dir: Path | None, model_id: str | None = None, port: int = PORT):
        self.dir = data / "model"
        self.llama_dir = llama_dir
        self.first_port = port   # llama-server listens on the first free one of PORTS_TRIED ports from here
        self.port = port
        self.proc: subprocess.Popen | None = None
        self.model = MODELS.get(model_id or "", MODELS[DEFAULT])
        self.state = "missing"   # missing | downloading | checking | ready | starting | running | asleep | error
        self.error = ""
        self.done_bytes = 0
        self._speed: list[tuple[float, int]] = []
        self.last_used = time.time()
        self.gpus: list[dict] | None = None
        self.offload = ""        # the OFFLOAD step of the server that is starting or running
        self.slower = False      # running with part or all of the model on the processor
        self.fell = ""           # why it runs below the usual placement: "crash" | "memory" | "" (not known / not fallen)
        self._kept = False       # this start is on the remembered lower placement, already counted in offload.json
        self._back_to = ""       # a retry of the card: if it fails, the placement that worked before (one extra try)
        self.load_started = 0.0  # when the server that is starting was launched (the page shows how long)
        self.help_url = ""       # a page the error's next step points to (the app's Releases when llama-server is gone)
        self._lock = threading.Lock()
        if self.have(self.model):
            self.state = "ready"

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def _last_port(self) -> int:
        return self.first_port + PORTS_TRIED - 1

    def _no_port(self, notes: list[str], logf: Path | None = None) -> None:
        """Every port tried is taken or reserved: say so plainly (not "out of memory"), and why in the log."""
        try:
            with open(self.dir / "llama-server.log", "a" if logf else "w") as f:
                f.write("--- BISburg: no free local port for the model ---\n" + "\n".join(notes) + "\n")
        except OSError:
            pass
        self.state, self.offload, self.slower = "error", "", False
        self.error = (f"The model could not start: the local ports {self.first_port} to {self._last_port} on this PC "
                      "are all taken by other programs or reserved by Windows (Hyper-V, WSL and Docker reserve blocks "
                      "of ports). " + reserved_ports_help("press Start the model again").replace("\n", " "))

    def _blocked(self, msg: str) -> None:
        """llama-server could not even be launched: say why, and leave the state where Start the model works again."""
        self.state, self.offload, self.slower, self.error = "error", "", False, msg

    # ------------------------------------------------------------ files
    def path(self, m: Model) -> Path:
        return self.dir / m.file

    def have(self, m: Model) -> bool:
        return self.path(m).exists() and (self.dir / (m.file + ".ok")).exists()

    # ------------------------------------------------------------ what the page shows
    def status(self) -> dict:
        m = self.model
        total = m.bytes
        speed = self._rate()
        left = (total - self.done_bytes) / speed if speed > 0 and self.state == "downloading" else None
        return {"state": self.state, "error": self.error, "progress": round(self.done_bytes / total, 4) if total else 0,
                "done_bytes": self.done_bytes, "have": self.have(m), "speed": round(speed), "seconds_left": round(left) if left else None,
                "model": {**asdict(m), "url": m.url, "page": m.page, "size_gb": round(m.bytes / 1e9, 2),
                          "stored_at": str(self.path(m)), "runtime": f"llama.cpp {LLAMA_BUILD} (Vulkan)"},
                "models": [{"id": x.id, "name": f"{x.name} {x.quant}", "size_gb": round(x.bytes / 1e9, 2),
                            "vram_gb": x.vram_gb, "score": x.score, "downloaded": self.have(x),
                            "selected": x.id == m.id, "fits": self._fits(x)} for x in MODELS.values()],
                "gpus": self.gpus, "offload": self.offload, "slower": self.slower, "fell": self.fell,
                "help_url": self.help_url,
                "load_seconds": round(time.time() - self.load_started) if self.state == "starting" else 0}

    def _fits(self, m: Model) -> bool | None:
        if not self.gpus:
            return None
        return max(g["total_mb"] for g in self.gpus) / 1024 >= m.vram_gb + 1.0   # room for the desktop and the game


    def _rate(self) -> float:
        s = self._speed
        if len(s) < 2:
            return 0.0
        (t0, b0), (t1, b1) = s[0], s[-1]
        return (b1 - b0) / (t1 - t0) if t1 > t0 else 0.0

    def detect_gpus(self) -> list[dict]:
        """The graphics cards llama.cpp's Vulkan build sees, with their memory; [] = none (it runs on the CPU)."""
        exe = self.exe()
        if not exe:
            self.gpus = []
            return self.gpus
        try:
            out = subprocess.run([str(exe), "--list-devices"], capture_output=True, text=True, timeout=30,
                                 cwd=str(exe.parent), creationflags=winsys.CREATE_NO_WINDOW if winsys.WINDOWS else 0)
            text = (out.stdout or "") + (out.stderr or "")
        except (OSError, subprocess.SubprocessError):
            text = ""
        self.gpus = [{"id": d, "name": n, "total_mb": int(t), "free_mb": int(f)} for d, n, t, f in DEVICE.findall(text)]
        return self.gpus

    # ------------------------------------------------------------ choosing a model
    def select(self, model_id: str) -> None:
        m = MODELS.get(model_id)
        if m is None:
            raise ValueError("no such model")
        if m.id == self.model.id:
            return
        self.stop()
        with self._lock:
            self.model, self.error, self.done_bytes = m, "", 0
            self.state = "ready" if self.have(m) else "missing"
        if self.state == "ready":
            self.start()

    # ------------------------------------------------------------ download
    def download(self) -> None:
        """Fetch the weights in the background (resumes a partial file), then check the SHA-256."""
        with self._lock:
            if self.state in ("downloading", "checking", "starting", "running"):
                return
            self.state, self.error = "downloading", ""
        threading.Thread(target=self._download, args=(self.model,), daemon=True).start()

    def _download(self, m: Model) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            part = self.path(m).with_suffix(".part")
            have = part.stat().st_size if part.exists() else 0
            if have >= m.bytes:   # the whole file is already here (stopped while checking): check it
                self.done_bytes = have
            else:
                self._fetch(m, part, have)
            if self.model is not m:      # another model was chosen meanwhile; the part file is resumed later
                return
            self.state = "checking"
            h = hashlib.sha256()
            with open(part, "rb") as f:
                for buf in iter(lambda: f.read(1 << 22), b""):
                    h.update(buf)
            if h.hexdigest() != m.sha256:
                part.unlink(missing_ok=True)
                self.done_bytes = 0
                self.state, self.error = "error", ("The downloaded model was damaged on the way, so it was thrown away. "
                                                   "Press Download to fetch it again.")
                return
            os.replace(part, self.path(m))
            (self.dir / (m.file + ".ok")).write_text(m.sha256)
            self.state, self.done_bytes = "ready", m.bytes
            self.start()
        except Exception as e:   # shown on the page; Download resumes from the .part file
            if self.model is not m:   # another model was chosen meanwhile; its card is not this one's
                return
            try:
                part = self.path(m).with_suffix(".part")
                self.done_bytes = part.stat().st_size if part.exists() else 0
            except OSError:
                self.done_bytes = 0
            self.state, self.error = "error", download_advice(e, self.done_bytes)

    def _fetch(self, m: Model, part: Path, have: int) -> None:
        """Download the rest of the weights into the .part file, from byte `have` on."""
        req = urllib.request.Request(m.url, headers={"User-Agent": "bisburg-chat-editor",
                                                     **({"Range": f"bytes={have}-"} if have else {})})
        with urllib.request.urlopen(req, timeout=60) as r:
            if have and r.status != 206:   # the server ignored the range: start over
                have = 0
            with open(part, "ab" if have else "wb") as f:
                self.done_bytes = have
                self._speed = [(time.time(), have)]
                while self.model is m:
                    buf = r.read(1 << 20)
                    if not buf:
                        break
                    f.write(buf)
                    self.done_bytes += len(buf)
                    now = time.time()
                    self._speed = [x for x in self._speed if now - x[0] < 8] + [(now, self.done_bytes)]
        if self.model is m and part.stat().st_size < m.bytes:   # the stream ended early without an error
            raise http.client.IncompleteRead(b"", m.bytes - part.stat().st_size)

    # ------------------------------------------------------------ server
    def exe(self) -> Path | None:
        if not self.llama_dir:
            return None
        p = self.llama_dir / ("llama-server.exe" if winsys.WINDOWS else "llama-server")
        return p if p.exists() else None

    # what placement worked last time, per model and graphics card (offload.json next to the weights)
    def _gpu_key(self) -> str:
        return ",".join(f"{g['name']}:{g['total_mb']}" for g in self.gpus or [])

    def _remembered(self) -> dict | None:
        try:
            v = json.loads((self.dir / "offload.json").read_text()).get(self.model.id) or {}
        except (OSError, ValueError, AttributeError):
            return None
        return v if v.get("gpus") == self._gpu_key() and v.get("offload") in OFFLOAD else None

    def _remember(self, how: str, starts: int = 0, at: float | None = None) -> None:
        f = self.dir / "offload.json"
        try:
            d = json.loads(f.read_text()) if f.exists() else {}
            d = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            d = {}
        d[self.model.id] = {"offload": how, "gpus": self._gpu_key(), "at": round(time.time() if at is None else at),
                            "starts": starts, "why": self.fell if how != "gpu" else ""}
        try:
            f.write_text(json.dumps(d))
        except OSError:
            pass

    def _first_try(self) -> str:
        self.fell, self._back_to, self._kept = "", "", False
        if self.gpus == []:          # no graphics card llama.cpp can use: the processor it is
            return "cpu"
        usual = "fit" if self._fits(self.model) is False else "gpu"
        v = self._remembered()
        how = v and v["offload"]
        if not how or OFFLOAD.index(how) <= OFFLOAD.index(usual):
            return how or usual
        # below the usual placement since a failed start: keep it a while, then try the card again
        starts = (v.get("starts") if isinstance(v.get("starts"), int) else 0) + 1
        at = v.get("at") if isinstance(v.get("at"), (int, float)) else 0   # saved before 0.38.1: retry now
        self.fell = v.get("why") if v.get("why") in ("crash", "memory") else ""
        if starts >= RETRY_STARTS or time.time() - at >= RETRY_DAYS * 86400:
            self._back_to = how
            return usual
        self._remember(how, starts, at)
        self._kept = True
        return how

    def start(self) -> None:
        with self._lock:
            if self.state not in ("ready", "asleep", "error") or not self.have(self.model):
                return
            if self.proc is not None and self.proc.poll() is None:   # one is still loading: never a second one
                return
            exe = self.exe()
            if exe is None:
                from . import REPO
                self.help_url = f"https://github.com/{REPO}/releases/latest"
                self.state, self.error = "error", (
                    f"{'llama-server.exe' if winsys.WINDOWS else 'llama-server'} is gone from the BISburg folder, so the "
                    "model cannot start. Most often an antivirus program removed it (a false alarm): restore it from the "
                    "antivirus quarantine and allow it, or the install is broken: install BISburg again from the "
                    "Releases page. Your saves and the downloaded model are kept.")
                return
            notes: list[str] = []
            port = free_port(self.first_port, self._last_port, notes)
            if not port:
                self._no_port(notes)
                return
            self.port = port
            self.state, self.error, self.help_url = "starting", "", ""
            self.load_started = time.time()
        self._launch(exe, self._first_try(), first=True)

    def _launch(self, exe: Path, how: str, first: bool) -> None:
        self.offload, self.slower = how, how == "cpu"
        self.load_started = time.time()   # each placement gets the whole LOAD_CAP
        args = [str(exe), "-m", str(self.path(self.model)), "--host", "127.0.0.1", "--port", str(self.port),
                "-c", str(CTX), "--parallel", "1", *OFFLOAD_ARGS[how], "--jinja", "--no-webui", "-fa", "on"]
        logf = self.dir / "llama-server.log"
        try:
            log = open(logf, "w" if first else "a")
        except OSError as e:   # Controlled Folder Access, a read-only folder, a full disk
            self._blocked(f"BISburg could not write its model log {logf} ({e.strerror or e}). Windows' Controlled "
                          "folder access or an antivirus program may be blocking BISburg there: allow BISburg in "
                          "Windows Security (Virus & threat protection > Ransomware protection > Allow an app "
                          "through Controlled folder access), make sure the disk has free space, then press Start the model.")
            return
        try:
            log.write(f"--- BISburg: starting on port {self.port} with {' '.join(OFFLOAD_ARGS[how])} ---\n")
            log.flush()
            flags = winsys.CREATE_NO_WINDOW if winsys.WINDOWS else 0
            self.proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         cwd=str(exe.parent), creationflags=flags)
        except OSError as e:   # WinError 5 / 225 / 1260 / 4551: an antivirus, Defender, AppLocker or WDAC said no
            self.proc = None
            code = getattr(e, "winerror", None) or e.errno
            why = BLOCKED_WHY.get(code, e.strerror or str(e))
            try:
                log.write(f"--- BISburg: llama-server could not be started: {e} ---\n")
            except OSError:
                pass
            log.close()
            self._blocked(f"Windows would not run {exe} ({why}; error {code}). It is part of BISburg; it is not "
                          "code-signed, so antivirus programs sometimes block it by mistake. Allow it: in Windows "
                          "Security open Virus & threat protection > Protection history, pick the llama-server.exe "
                          "entry and choose Allow (or Restore), or add the BISburg folder "
                          f"{exe.parent} as an exclusion in your antivirus; a work PC's AppLocker or app control rules "
                          "need the PC's admin. Then press Start the model.")
            return
        log.close()   # the child keeps its own handle
        try:
            winsys.tie_to_app(self.proc)
        except Exception:   # noqa: BLE001 - without the tie, stop() and the page's close still stop it
            pass
        self.last_used = time.time()
        threading.Thread(target=self._wait_ready, args=(self.proc, exe, how, logf), daemon=True).start()

    def _wait_ready(self, proc: subprocess.Popen, exe: Path, how: str, logf: Path) -> None:
        while True:
            if self.proc is not proc:   # stopped (or replaced) by the app: nothing to report
                return
            if proc.poll() is not None:   # it died on its own while loading
                try:
                    this = logf.read_text(errors="replace").rsplit("--- BISburg: starting", 1)[-1]
                except OSError:
                    this = ""
                if BIND_FAILED.search(this):   # its port was taken in the meantime: the next free one, same placement
                    notes = [f"127.0.0.1:{self.port}: llama-server could not listen on it"]
                    port = free_port(self.port + 1, self._last_port, notes)
                    if not port:
                        self._no_port(notes, logf)
                        return
                    self.port = port
                    self._launch(exe, how, first=False)
                    return
                # otherwise the memory ran out or the driver crashed: a smaller placement (on a retry of the
                # card, straight back to the one that worked before, so a card that still fails costs one load)
                rest = OFFLOAD[OFFLOAD.index(how) + 1:]
                if rest and self.gpus != []:
                    self.fell = "memory" if ALLOC_FAILED.search(this) else "crash"
                    nxt, self._back_to, self._kept = self._back_to or rest[0], "", False
                    self._launch(exe, nxt, first=False)
                    return
                self.state, self.offload, self.slower = "error", "", False
                m = self.model
                if ALLOC_FAILED.search(this):
                    self.error = (f"The model could not start on this PC. It needs about {m.vram_gb:g} GB of graphics "
                                  f"memory, or about {m.bytes / 1e9 + 1.5:.0f} GB of free memory to run on the processor. "
                                  "Close the game and other programs, then press Start the model.")
                    return
                rc = proc.returncode
                code = f"0x{rc & 0xFFFFFFFF:08X}" if rc < 0 and winsys.WINDOWS or rc > 0xFFFF else str(rc)
                why = CRASH_WHY.get(rc & 0xFFFFFFFF)
                self.error = (f"The model stopped while loading (llama-server exit code {code}" +
                              (f": {why}" if why else "") + f"). What it wrote before it stopped is in {logf}. "
                              "Press Start the model to try again.")
                return
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=2) as r:
                    if json.load(r).get("status") == "ok":
                        if how != "cpu":
                            try:
                                got = OFFLOADED.findall(logf.read_text(errors="replace"))
                            except OSError:
                                got = []
                            self.slower = bool(got) and int(got[-1][0]) < int(got[-1][1])
                        self.state = "running"
                        self._back_to = ""
                        if self._kept:   # the remembered placement, counted when it was picked: keep its count
                            return
                        if how == "gpu" or OFFLOAD.index(how) <= OFFLOAD.index(
                                "fit" if self._fits(self.model) is False else "gpu"):
                            self.fell = ""
                        self._remember(how)
                        return
            except Exception:
                pass
            if time.time() - self.load_started > LOAD_CAP:   # alive but still not ready: give up, plainly
                self.stop()
                self.state = "error"
                self.error = (f"The model was still loading after {LOAD_CAP / 60:g} minutes, so BISburg stopped it. "
                              "This PC is too slow for it right now: close the game and other programs, let an antivirus "
                              "scan finish, then press Start the model. If you picked a bigger model, the default one loads faster.")
                return
            time.sleep(0.5)

    def wake(self, timeout: float = 150.0) -> bool:
        """Start the model if it is asleep (or was never started) and wait until it answers. False with the state
        still "starting" = a slow load that goes on by itself (the caller says so; it is not an error)."""
        self.last_used = time.time()
        if self.state == "running":
            return True
        if self.state in ("ready", "asleep"):
            self.start()
        end = time.time() + timeout
        while time.time() < end and self.state == "starting":
            time.sleep(0.2)
        self.last_used = time.time()
        return self.state == "running"

    def sleep_if_idle(self, minutes: float) -> bool:
        """Stop the model (free the graphics card) after `minutes` without a request; 0 = never."""
        if minutes and self.state == "running" and time.time() - self.last_used > minutes * 60:
            self.stop()
            self.state = "asleep"
            return True
        return False

    def stop(self) -> None:
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        if self.state in ("running", "starting"):
            self.state = "ready"
        self.offload, self.slower = "", False
