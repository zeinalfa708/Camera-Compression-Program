#!/usr/bin/env python3
# Camera Compression Program (CCP)
# 2026 Zeinalfa708
#
# Versioning Format: (Proud.Improvement.Kid)
# - Proud:       Only change if the program changes massively or becomes a nearly different program.
# - Improvement: Change when a few or many features are added.
# - Kid:         Change for bug fixes, a single update, minor tweaks, or experimental changes.
# Note: Always update __version__ below whenever modifying this program.

__version__ = "1.3.0"

import ctypes
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# ==================================================
# IN-FILE CONFIGURATION (USER-EDITABLE)
# ==================================================
# VCODEC: "qsv" (Intel Quick Sync), "nvenc" (Nvidia), "amf" (AMD), "cpu" (Software),
#         or a specific FFmpeg encoder name (e.g. "h264_nvenc", "libx264").
VCODEC = "cpu"

# CHECKPOINT: "off" (disabled, fastest), "speed" (default, batched saves),
#             or "accuracy" (saved & fsynced after every file, slower).
CHECKPOINT = "speed"

# PROGRESS: "files" (default: files/s + ETA), or comma-separated extras:
#           "files, mb, mbps, cpu, gpu"
PROGRESS = "files"

# INTEGRITY: "on" (verify output files & retry failed/skipped items) or "off"
INTEGRITY = "on"

# ==================================================
# CONSTANTS
# ==================================================

VIDEO_DIR = Path("Video")
RAW_DIR = Path("RAW")
DNG_BATCH_SIZE = 64

JPEG_EXTENSIONS = {".jpg", ".jpeg"}
JXL_EXTENSIONS = {".jxl"}
PHOTO_EXTENSIONS = JPEG_EXTENSIONS | JXL_EXTENSIONS
RAW_EXTENSIONS = {".cr2", ".dng", ".raf", ".arw", ".nef"}
COMPRESSIBLE_RAW_EXTENSIONS = RAW_EXTENSIONS - {".dng"}
VIDEO_EXTENSIONS = {".mp4", ".mov"}
TIMESTAMP_IMAGE_EXTENSIONS = PHOTO_EXTENSIONS | RAW_EXTENSIONS
MEDIA_EXTENSIONS = PHOTO_EXTENSIONS | RAW_EXTENSIONS | VIDEO_EXTENSIONS

JXL_LOSSY_DISTANCE = "2.2"
JXL_LOSSY_EFFORT = "7"
JXL_LOSSLESS_EFFORT = "9"

CHECKPOINT_FILENAME = "ccp_checkpoint.json"
CHECKPOINT_BATCH_SIZE = 15
CHECKPOINT_BATCH_SECONDS = 2.0
LOG_SAVE_TIMEOUT_SECONDS = 30

INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

STEP_KEYS = ("convert", "compress", "rename", "raw", "move")
STEP_LABELS = {
    "convert": "Convert MOV to MP4",
    "compress": "Compress Photos (JPEG / JPEG XL)",
    "rename": "Rename Files",
    "raw": "Compress RAW to Lossy DNG",
    "move": "Move Files",
}

VCODEC_MAP: dict[str, str] = {
    "qsv": "h264_qsv",
    "intel": "h264_qsv",
    "quicksync": "h264_qsv",
    "nvenc": "h264_nvenc",
    "nvidia": "h264_nvenc",
    "amf": "h264_amf",
    "amd": "h264_amf",
    "cpu": "libx264",
    "software": "libx264",
    "sw": "libx264",
}

VCODEC_LABELS: dict[str, str] = {
    "h264_qsv": "Intel Quick Sync (QSV)",
    "h264_nvenc": "NVIDIA (NVENC)",
    "h264_amf": "AMD (AMF)",
    "libx264": "Software (CPU)",
}


@dataclass
class AppSettings:
    vcodec_requested: str
    checkpoint_mode: str
    progress_metrics: tuple[str, ...]
    integrity_check: bool
    warnings: tuple[str, ...] = ()


@dataclass
class Config:
    target_dir: Path = Path(".")
    target_dirs: tuple[Path, ...] = field(default_factory=lambda: (Path("."),))
    run_steps: tuple[str, ...] = STEP_KEYS
    photo_mode: str = "skip"
    jpeg_q: str | None = None
    photo_label: str = "Skip"
    jxl_delete_original: bool = True
    cjxl_path: Path | None = None
    video_bitrate: str = "6M"
    video_quality: str = "Standard"
    vcodec: str = "h264_qsv"
    vcodec_fallback: bool = False
    raw_compress: bool = False
    raw_delete_original: bool = False
    dng_converter: Path | None = None
    rename_profile: str = "none"
    event_name: str | None = None
    checkpoint_mode: str = "speed"
    progress_metrics: tuple[str, ...] = ()
    integrity_check: bool = True


# ==================================================
# SYSTEM TELEMETRY (CPU / GPU)
# ==================================================


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


def _filetime_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def read_cpu_times() -> tuple[int, int] | None:
    if os.name != "nt":
        return None
    idle = _FILETIME()
    kernel = _FILETIME()
    user = _FILETIME()
    try:
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
        )
    except (AttributeError, OSError):
        return None
    if not ok:
        return None
    idle_val = _filetime_to_int(idle)
    total_val = _filetime_to_int(kernel) + _filetime_to_int(user)
    return idle_val, total_val


def query_gpu_percent() -> float | None:
    """Best-effort GPU utilization query on Windows (NVIDIA SMI or typeperf)."""
    if os.name != "nt":
        return None
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            res = subprocess.run(
                [nvidia_smi, "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode == 0:
                vals = [float(line.strip()) for line in res.stdout.splitlines() if line.strip()]
                if vals:
                    return max(vals)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    try:
        res = subprocess.run(
            ["typeperf", r"\GPU Engine(*)\Utilization Percentage", "-sc", "1"],
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if res.returncode == 0:
            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip().startswith('"')]
            if len(lines) >= 2:
                parts = [p.strip('"') for p in lines[-1].split(",")[1:]]
                nums = []
                for p in parts:
                    try:
                        nums.append(float(p))
                    except ValueError:
                        continue
                if nums:
                    return min(100.0, sum(nums))
    except (OSError, subprocess.SubprocessError):
        pass
    return None


# ==================================================
# PROGRESS & LOGGING
# ==================================================


def format_eta(seconds: float) -> str:
    if seconds < 0 or seconds > 359999:
        return "--"
    secs = int(seconds + 0.5)
    hrs, rem = divmod(secs, 3600)
    mins, secs = divmod(rem, 60)
    if hrs:
        return f"{hrs:d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class ProgressTracker:
    """Thread-safe terminal progress bar with speed, ETA, telemetry, and log buffer."""

    def __init__(self, total: int = 0, metrics: set[str] | None = None) -> None:
        self._lock = threading.Lock()
        self.done = 0
        self.total = total
        self.stop_event = threading.Event()
        self._last_len = 0
        self.logs: list[str] = []
        self.succeeded = 0
        self.skipped = 0
        self.errors = 0

        self._metrics = metrics or set()
        self._start_time = time.monotonic()
        self._bytes_processed = 0
        self._prev_cpu = read_cpu_times() if "cpu" in self._metrics else None
        self._cpu_pct: float | None = None
        self._gpu_pct: float | None = None
        self._telemetry_stop = threading.Event()
        self._telemetry_thread: threading.Thread | None = None

        if "cpu" in self._metrics or "gpu" in self._metrics:
            self._telemetry_thread = threading.Thread(target=self._telemetry_loop, daemon=True)
            self._telemetry_thread.start()

    def _telemetry_loop(self) -> None:
        while not self._telemetry_stop.is_set() and not self.stop_event.is_set():
            if "cpu" in self._metrics:
                cur = read_cpu_times()
                if cur is not None and self._prev_cpu is not None:
                    d_idle = cur[0] - self._prev_cpu[0]
                    d_total = cur[1] - self._prev_cpu[1]
                    if d_total > 0:
                        with self._lock:
                            self._cpu_pct = max(0.0, min(100.0, (1.0 - d_idle / d_total) * 100.0))
                self._prev_cpu = cur
            if "gpu" in self._metrics:
                gpu = query_gpu_percent()
                if gpu is not None:
                    with self._lock:
                        self._gpu_pct = gpu
            self._telemetry_stop.wait(1.5)

    def shutdown(self) -> None:
        self._telemetry_stop.set()
        if self._telemetry_thread is not None:
            self._telemetry_thread.join(timeout=0.5)

    @property
    def stopped(self) -> bool:
        return self.stop_event.is_set()

    def note_bytes(self, num_bytes: int) -> None:
        if num_bytes > 0:
            with self._lock:
                self._bytes_processed += num_bytes

    def record_success(self, count: int = 1) -> None:
        with self._lock:
            self.succeeded += count

    def record_skip(self, count: int = 1) -> None:
        with self._lock:
            self.skipped += count

    def record_error(self, count: int = 1) -> None:
        with self._lock:
            self.errors += count

    def request_stop(self) -> None:
        with self._lock:
            if not self.stop_event.is_set():
                self.stop_event.set()
                self.logs.append("Quit requested. Stopping...")
                self._clear_line_locked()
                sys.stdout.write("\nQuit requested. Stopping...\n")
                sys.stdout.flush()
                self._draw_locked()

    def add_total(self, delta: int) -> None:
        with self._lock:
            self.total += delta
            self._draw_locked()

    def advance(self, count: int = 1) -> None:
        with self._lock:
            self.done += count
            self._draw_locked()

    def draw(self, msg: str = "") -> None:
        with self._lock:
            self._draw_locked(msg)

    def log(self, msg: str = "") -> None:
        with self._lock:
            if msg:
                self.logs.append(msg)
            self._clear_line_locked()
            sys.stdout.write(f"{msg}\n")
            sys.stdout.flush()
            self._last_len = 0
            self._draw_locked()

    def _clear_line_locked(self) -> None:
        if self._last_len > 0:
            cols = shutil.get_terminal_size((80, 20)).columns
            clear_width = min(self._last_len, max(cols - 1, 1))
            sys.stdout.write("\r" + " " * clear_width + "\r")

    def _format_line_locked(self, msg: str = "", width: int = 30) -> str:
        percent = min(self.done / self.total, 1.0) if self.total > 0 else 0.0
        filled = int(width * percent)
        bar = "[" + "#" * filled + "-" * (width - filled) + "]"

        elapsed = max(time.monotonic() - self._start_time, 1e-6)
        rate = self.done / elapsed
        eta = format_eta((self.total - self.done) / rate) if (self.done > 0 and rate > 0 and self.total > self.done) else ("00:00" if self.done >= self.total and self.total > 0 else "--")

        parts = [f"{bar} {self.done}/{self.total} {int(percent * 100)}%", f"{rate:.1f} files/s", f"ETA {eta}"]
        if "mb" in self._metrics and self._bytes_processed > 0:
            parts.append(f"{(self._bytes_processed / (1024 * 1024)) / elapsed:.1f} MB/s")
        if "mbps" in self._metrics and self._bytes_processed > 0:
            parts.append(f"{(self._bytes_processed * 8 / 1_000_000) / elapsed:.1f} Mbps")
        if "cpu" in self._metrics and self._cpu_pct is not None:
            parts.append(f"CPU {self._cpu_pct:.0f}%")
        if "gpu" in self._metrics and self._gpu_pct is not None:
            parts.append(f"GPU {self._gpu_pct:.0f}%")
        if msg:
            parts.append(msg)
        return "  ".join(parts)

    def _draw_locked(self, msg: str = "") -> None:
        if self.total <= 0:
            return
        line = self._format_line_locked(msg=msg)
        cols = shutil.get_terminal_size((80, 20)).columns
        max_len = max(cols - 1, 10)
        if len(line) > max_len:
            line = line[:max_len]

        self._clear_line_locked()
        sys.stdout.write(line)
        sys.stdout.flush()
        self._last_len = len(line)


# ==================================================
# SETTINGS, CODEC PROBE & CHECKPOINT
# ==================================================


def load_app_settings() -> AppSettings:
    warnings: list[str] = []

    raw_vcodec = VCODEC.strip().lower().replace(" ", "").replace("-", "_")
    if raw_vcodec in VCODEC_MAP:
        vcodec_requested = VCODEC_MAP[raw_vcodec]
    elif raw_vcodec in VCODEC_LABELS or raw_vcodec.startswith(("h264_", "hevc_", "av1_", "lib")):
        vcodec_requested = raw_vcodec
    else:
        warnings.append(f"Unknown VCODEC '{VCODEC}'; defaulting to Intel Quick Sync (h264_qsv).")
        vcodec_requested = "h264_qsv"

    raw_cp = CHECKPOINT.strip().lower()
    if raw_cp in {"off", "disable", "disabled", "none"}:
        checkpoint_mode = "off"
    elif raw_cp in {"speed", "fast"}:
        checkpoint_mode = "speed"
    elif raw_cp in {"accuracy", "accurate", "safe"}:
        checkpoint_mode = "accuracy"
    else:
        warnings.append(f"Unknown CHECKPOINT '{CHECKPOINT}'; defaulting to speed.")
        checkpoint_mode = "speed"

    metrics: list[str] = []
    for piece in PROGRESS.split(","):
        token = piece.strip().lower().replace(" ", "")
        if token in {"", "files", "file", "files/s"}:
            continue
        if token in {"mb/s", "mbs", "mb"}:
            token = "mb"
        if token not in {"mb", "mbps", "cpu", "gpu"}:
            warnings.append(f"Unknown PROGRESS metric '{piece.strip()}'.")
            continue
        if token not in metrics:
            metrics.append(token)

    raw_int = INTEGRITY.strip().lower()
    if raw_int in {"on", "true", "yes", "1"}:
        integrity_check = True
    elif raw_int in {"off", "false", "no", "0"}:
        integrity_check = False
    else:
        warnings.append(f"Unknown INTEGRITY '{INTEGRITY}'; defaulting to on.")
        integrity_check = True

    return AppSettings(
        vcodec_requested=vcodec_requested,
        checkpoint_mode=checkpoint_mode,
        progress_metrics=tuple(metrics),
        integrity_check=integrity_check,
        warnings=tuple(warnings),
    )


_ENCODER_PROBE_CACHE: dict[str, bool] = {}


def probe_encoder(encoder: str) -> bool:
    """Test an FFmpeg video encoder by rendering a 0.1s dummy clip."""
    if encoder in _ENCODER_PROBE_CACHE:
        return _ENCODER_PROBE_CACHE[encoder]
    try:
        res = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "nullsrc=s=256x256:d=0.1",
                "-c:v",
                encoder,
                "-f",
                "null",
                "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        ok = res.returncode == 0
    except OSError:
        ok = False
    _ENCODER_PROBE_CACHE[encoder] = ok
    return ok


def resolve_video_encoder(requested: str) -> tuple[str, bool]:
    """Return (working_encoder, fell_back_to_cpu)."""
    if probe_encoder(requested):
        return requested, False
    if requested != "libx264" and probe_encoder("libx264"):
        return "libx264", True
    return requested, requested != "libx264"


class Checkpoint:
    """Crash-recovery checkpoint supporting off, speed (batched), and accuracy (fsync) modes."""

    def __init__(self, path: Path, mode: str, signature: str) -> None:
        self.path = path
        self.mode = mode
        self.signature = signature
        self.done: set[str] = set()
        self.pending_renames: list[tuple[str, str]] = []
        self._lock = threading.Lock()
        self._dirty = 0
        self._last_flush = time.monotonic()
        self.mismatch = False

    def load(self) -> int | None:
        if self.mode == "off" or not self.path.is_file():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or data.get("signature") != self.signature:
            self.mismatch = True
            return -1
        completed = data.get("completed")
        if isinstance(completed, list):
            self.done = {str(x) for x in completed}
        pending = data.get("pending_renames")
        if isinstance(pending, list):
            for entry in pending:
                if isinstance(entry, dict) and isinstance(entry.get("source"), str) and isinstance(entry.get("target"), str):
                    self.pending_renames.append((entry["source"], entry["target"]))
        return len(self.done)

    def contains(self, key: str) -> bool:
        with self._lock:
            return key in self.done

    def mark(self, key: str, progress: ProgressTracker | None = None) -> None:
        if self.mode == "off":
            return
        flushed = False
        with self._lock:
            self.done.add(key)
            self._dirty += 1
            due = (
                self.mode == "accuracy"
                or self._dirty >= CHECKPOINT_BATCH_SIZE
                or (time.monotonic() - self._last_flush) >= CHECKPOINT_BATCH_SECONDS
            )
            if due:
                flushed = self._flush_locked()
        if flushed and self.mode == "accuracy" and progress is not None:
            progress.log(f"Checkpoint saved ({key})")

    def unmark(self, key: str) -> None:
        if self.mode == "off":
            return
        with self._lock:
            if key in self.done:
                self.done.discard(key)
                self._dirty += 1
                self._flush_locked()

    def set_pending_renames(self, pairs: list[tuple[Path, Path]]) -> None:
        if self.mode == "off" or not pairs:
            return
        with self._lock:
            self.pending_renames = [(str(s), str(t)) for s, t in pairs]
            self._flush_locked()

    def clear_pending_renames(self) -> None:
        if self.mode == "off":
            return
        with self._lock:
            if not self.pending_renames:
                return
            self.pending_renames = []
            self._flush_locked()

    def flush(self) -> None:
        if self.mode == "off":
            return
        with self._lock:
            if self._dirty or self.pending_renames:
                self._flush_locked()

    def clear(self) -> None:
        if self.mode == "off":
            return
        with self._lock:
            self.done.clear()
            self.pending_renames.clear()
            self._dirty = 0
        for p in (self.path, self.path.with_suffix(".json.tmp")):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

    def _flush_locked(self) -> bool:
        payload = {
            "version": __version__,
            "signature": self.signature,
            "completed": sorted(self.done),
            "pending_renames": [{"source": s, "target": t} for s, t in self.pending_renames],
        }
        tmp = self.path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            if self.mode == "accuracy":
                with tmp.open("rb+") as fh:
                    fh.flush()
                    os.fsync(fh.fileno())
            tmp.replace(self.path)
        except OSError:
            return False
        self._dirty = 0
        self._last_flush = time.monotonic()
        return True


def apply_pending_renames(checkpoint: Checkpoint, progress: ProgressTracker) -> None:
    """Complete any rename pairs journaled before an interrupted run."""
    if not checkpoint.pending_renames:
        return
    for src_str, dst_str in list(checkpoint.pending_renames):
        src, dst = Path(src_str), Path(dst_str)
        if src.exists() and not dst.exists():
            try:
                src.rename(dst)
                progress.log(f"Recovered rename: {src.name} -> {dst.name}")
            except OSError as exc:
                progress.log(f"[ERROR] Could not recover rename {src.name}: {exc}")
    checkpoint.clear_pending_renames()


def pipeline_signature(cfg: Config) -> str:
    data = {
        "dirs": [str(d.resolve()) for d in cfg.target_dirs],
        "steps": list(cfg.run_steps),
        "photo_mode": cfg.photo_mode,
        "jxl_del": cfg.jxl_delete_original,
        "bitrate": cfg.video_bitrate,
        "raw": cfg.raw_compress,
        "raw_del": cfg.raw_delete_original,
        "rename": cfg.rename_profile,
        "event": cfg.event_name,
    }
    return json.dumps(data, sort_keys=True)


# ==================================================
# FILE DISCOVERY & HELPERS
# ==================================================


def get_files(extensions: set[str], directory: Path = Path(".")) -> list[Path]:
    """Return sorted files in `directory` matching any extension in `extensions`."""
    normalized = {ext.lower() for ext in extensions}
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in normalized
    )


def discover_media_dirs(root: Path) -> list[Path]:
    """Find `root` and any subfolders containing supported media (ignoring Video/ and RAW/)."""
    found: list[Path] = []
    skip_names = {VIDEO_DIR.name.casefold(), RAW_DIR.name.casefold(), "__pycache__"}

    def _walk(folder: Path) -> None:
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
        except OSError:
            return
        has_media = any(p.is_file() and p.suffix.lower() in MEDIA_EXTENSIONS for p in entries)
        if has_media:
            found.append(folder)
        for p in entries:
            if p.is_dir() and p.name.casefold() not in skip_names and not p.name.startswith("."):
                _walk(p)

    _walk(root)
    return found


def aggregate_media_counts(directories: tuple[Path, ...] | list[Path]) -> dict[str, int]:
    counts = {"jpg": 0, "jxl": 0, "raw": 0, "compressible_raw": 0, "mov": 0, "mp4": 0, "total": 0}
    for d in directories:
        counts["jpg"] += len(get_files(JPEG_EXTENSIONS, d))
        counts["jxl"] += len(get_files(JXL_EXTENSIONS, d))
        counts["raw"] += len(get_files(RAW_EXTENSIONS, d))
        counts["compressible_raw"] += len(get_files(COMPRESSIBLE_RAW_EXTENSIONS, d))
        counts["mov"] += len(get_files({".mov"}, d))
        counts["mp4"] += len(get_files({".mp4"}, d))
    counts["total"] = counts["jpg"] + counts["jxl"] + counts["raw"] + counts["mov"] + counts["mp4"]
    return counts


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(cmd)


def clear_screen() -> None:
    if sys.stdout.isatty():
        os.system("cls" if os.name == "nt" else "clear")


def print_header() -> None:
    print("=" * 44)
    print(f"   PHOTO / VIDEO ORGANIZER  v{__version__}")
    print("   Copyright (c) 2026 Zeinalfa708. All Rights Reserved.")
    print("=" * 44)
    print()


def ask_choice(prompt: str, options: dict[str, object], default: str) -> str:
    while True:
        raw = input(prompt).strip()
        if not raw:
            return default
        if raw in options:
            return raw
        valid = ", ".join(options.keys())
        print(f"Invalid choice '{raw}'. Please enter one of: {valid} (or press Enter for default).")


def prompt_yes_no_timeout(prompt: str, timeout: int = LOG_SAVE_TIMEOUT_SECONDS) -> tuple[bool, bool]:
    """Read Y/N with a live countdown on Windows TTY; returns (yes, timed_out)."""
    if os.name != "nt" or not sys.stdin.isatty():
        try:
            raw = input(prompt).strip().lower()
        except EOFError:
            return False, False
        return raw in {"y", "yes"}, False

    deadline = time.monotonic() + timeout
    last_drawn = -1
    while True:
        remaining = max(0, int(deadline - time.monotonic() + 0.999))
        if remaining != last_drawn:
            sys.stdout.write(f"\r{prompt} (auto N in {remaining:>2}s): ")
            sys.stdout.flush()
            last_drawn = remaining
        if remaining <= 0:
            sys.stdout.write(f"\r{prompt} N (no response after {timeout}s)      \n")
            sys.stdout.flush()
            return False, True
        if msvcrt.kbhit():
            key = msvcrt.getwch()
            if key in {"\x00", "\xe0"}:
                msvcrt.getwch()
                continue
            if key == "\x03":
                raise KeyboardInterrupt
            if key in {"\r", "\n"}:
                sys.stdout.write("N\n")
                sys.stdout.flush()
                return False, False
            low = key.lower()
            if low in {"y", "n"}:
                sys.stdout.write(f"{key.upper()}\n")
                sys.stdout.flush()
                return low == "y", False
        time.sleep(0.05)


def sanitize_event_name(name: str) -> str:
    cleaned = INVALID_FILENAME_CHARS_RE.sub("", name.strip())
    return re.sub(r"\s+", "-", cleaned).upper()


def find_cjxl() -> Path | None:
    for name in ("cjxl.exe", "cjxl"):
        executable = shutil.which(name)
        if executable:
            return Path(executable)
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA"), "C:\\"):
        if not root:
            continue
        for pattern in ("*jxl*/cjxl.exe", "*jxl*/bin/cjxl.exe"):
            for candidate in Path(root).glob(pattern):
                if candidate.is_file():
                    return candidate
    return None


def find_dng_converter() -> Path | None:
    executable = shutil.which("Adobe DNG Converter.exe")
    if executable:
        return Path(executable)
    for program_dir in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if not program_dir:
            continue
        adobe_dir = Path(program_dir) / "Adobe"
        standard_path = adobe_dir / "Adobe DNG Converter" / "Adobe DNG Converter.exe"
        if standard_path.is_file():
            return standard_path
        for candidate in adobe_dir.glob("Adobe DNG Converter*/Adobe DNG Converter.exe"):
            if candidate.is_file():
                return candidate
    return None


def strip_embedded_raw(dng_files: list[Path]) -> tuple[bool, str]:
    file_args = [str(dng_file) for dng_file in dng_files]
    try:
        result = subprocess.run(
            ["exiftool", "-q", "-OriginalRawFileData=", "-overwrite_original", *file_args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as e:
        return False, f"Could not run ExifTool: {e}"
    if result.returncode != 0:
        details = result.stderr.decode(errors="replace").strip()
        return False, details or f"ExifTool exited with code {result.returncode}"

    try:
        remaining_raw = subprocess.run(
            ["exiftool", "-q", "-if", "$OriginalRawFileData", "-p", "$FileName", *file_args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as e:
        return False, f"Could not verify embedded RAW removal: {e}"
    if remaining_raw.stdout.strip():
        return False, "Embedded original RAW data is still present"
    details = remaining_raw.stderr.decode(errors="replace").strip()
    if remaining_raw.returncode not in (0, 2) or details:
        return False, details or f"ExifTool verification exited with code {remaining_raw.returncode}"

    for dng_file in dng_files:
        try:
            if not dng_file.is_file() or dng_file.stat().st_size == 0:
                return False, f"{dng_file.name} is missing or empty after removing embedded RAW data"
        except OSError as e:
            return False, f"Could not verify {dng_file.name}: {e}"
    return True, ""


def start_quit_listener(progress: ProgressTracker) -> threading.Thread:
    def _listener() -> None:
        while not progress.stopped:
            if msvcrt.kbhit():
                key = msvcrt.getwch()
                if key.lower() == "q":
                    progress.request_stop()
                    break
            time.sleep(0.1)

    thread = threading.Thread(target=_listener, daemon=True)
    thread.start()
    return thread


# ==================================================
# FILE INTEGRITY & MEDIA HELPERS
# ==================================================


def file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def has_media_signature(path: Path, kind: str) -> bool:
    try:
        with path.open("rb") as fh:
            head = fh.read(16)
    except OSError:
        return False
    if len(head) < 4:
        return False
    if kind == "jpg":
        return head[:3] == b"\xff\xd8\xff"
    if kind == "jxl":
        return head[:2] == b"\xff\x0a" or head[:12] == b"\x00\x00\x00\x0cJXL \x0d\x0a\x87\x0a"
    if kind == "mp4":
        return head[4:8] == b"ftyp"
    if kind == "dng":
        return head[:4] in {b"II*\x00", b"MM\x00*"}
    return True


def video_output_ok(output: Path, expected_stem: str, integrity: bool) -> bool:
    if not output.is_file() or file_size(output) == 0:
        return False
    if not integrity:
        return True
    if output.stem.casefold() != expected_stem.casefold():
        return False
    return has_media_signature(output, "mp4")


def photo_output_ok(output: Path, expected_stem: str, kind: str, integrity: bool) -> bool:
    if not output.is_file() or file_size(output) == 0:
        return False
    if not integrity:
        return True
    if output.stem.casefold() != expected_stem.casefold():
        return False
    return has_media_signature(output, kind)


def raw_output_ok(output: Path, expected_stem: str, integrity: bool) -> bool:
    if not output.is_file() or file_size(output) == 0:
        return False
    if not integrity:
        return True
    if output.stem.casefold() != expected_stem.casefold():
        return False
    return has_media_signature(output, "dng")


def has_audio_stream(path: Path) -> bool:
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            res = subprocess.run(
                [ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
                capture_output=True,
                text=True,
            )
            if res.returncode == 0:
                return bool(res.stdout.strip())
        except OSError:
            pass
    return True


def copy_video_metadata(src: Path, dst: Path) -> tuple[bool, str]:
    try:
        res = subprocess.run(
            ["exiftool", "-q", "-q", "-TagsFromFile", str(src), "-all:all", "-overwrite_original", str(dst)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        return False, str(exc)
    if res.returncode != 0:
        details = res.stderr.decode(errors="replace").strip()
        return False, details or f"ExifTool exited with code {res.returncode}"
    return True, ""


# ==================================================
# INTERACTIVE CONFIGURATION
# ==================================================

PRESETS: dict[str, tuple[str, dict[str, object]]] = {
    "1": (
        "Documentation",
        {
            "photo_mode": "jpeg_low",
            "jpeg_q": "7",
            "photo_label": "JPEG Low",
            "video_bitrate": "6M",
            "video_quality": "Standard",
            "raw_compress": True,
            "raw_delete_original": True,
            "rename_profile": "date",
        },
    ),
    "2": (
        "Documentation Important",
        {
            "photo_mode": "jpeg_low",
            "jpeg_q": "7",
            "photo_label": "JPEG Low",
            "video_bitrate": "12M",
            "video_quality": "High",
            "raw_compress": True,
            "raw_delete_original": False,
            "rename_profile": "date",
        },
    ),
    "3": (
        "High Quality",
        {
            "photo_mode": "jpeg_standard",
            "jpeg_q": "4",
            "photo_label": "JPEG Standard",
            "video_bitrate": "24M",
            "video_quality": "Higher",
            "raw_compress": True,
            "raw_delete_original": False,
            "rename_profile": "date",
        },
    ),
    "4": (
        "Preserve Quality",
        {
            "photo_mode": "skip",
            "jpeg_q": None,
            "photo_label": "Skip",
            "video_bitrate": "50M",
            "video_quality": "Highest",
            "raw_compress": False,
            "raw_delete_original": False,
            "rename_profile": "date",
        },
    ),
}


def resolve_target_dir(argv: list[str] | None = None) -> Path:
    args = sys.argv[1:] if argv is None else argv
    if args:
        candidate = Path(args[0]).expanduser()
        if candidate.is_file():
            return candidate.parent.resolve()
        if candidate.is_dir():
            return candidate.resolve()
        raise FileNotFoundError(f"Target folder does not exist: {candidate}")

    clear_screen()
    print_header()
    print(f"Current folder: {Path.cwd()}")
    print("Press Enter to use current folder, or paste a parent folder path:")
    raw = input("Folder: ").strip().strip('"')
    if not raw:
        return Path.cwd()
    candidate = Path(raw).expanduser()
    if candidate.is_file():
        return candidate.parent.resolve()
    if candidate.is_dir():
        return candidate.resolve()
    raise FileNotFoundError(f"Target folder does not exist: {candidate}")


def select_target_dirs(root: Path, discovered: list[Path]) -> list[Path]:
    if len(discovered) <= 1:
        return discovered
    selected = set(discovered)
    while True:
        clear_screen()
        print_header()
        print(f"Parent Folder: {root}")
        print(f"Found {len(discovered)} folder(s) with media:")
        print()
        for idx, folder in enumerate(discovered, start=1):
            mark = "x" if folder in selected else " "
            rel = "." if folder == root else str(folder.relative_to(root))
            cnt = aggregate_media_counts([folder])["total"]
            print(f"  [{mark}] {idx}. {rel} ({cnt} files)")
        print()
        print("A. Select All (Default)   N. Unselect All")
        print("Enter folder numbers to toggle (e.g. 1 3), or press Enter to continue.")
        raw = input("Folders: ").strip().lower()
        if not raw:
            if selected:
                return [d for d in discovered if d in selected]
            print("Select at least one folder.")
            time.sleep(0.8)
            continue
        if raw == "a":
            selected = set(discovered)
            continue
        if raw == "n":
            selected.clear()
            continue
        tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
        if not tokens or any(not t.isdigit() for t in tokens):
            print("Enter folder numbers, A, or N.")
            time.sleep(0.8)
            continue
        for t in tokens:
            idx = int(t)
            if 1 <= idx <= len(discovered):
                folder = discovered[idx - 1]
                if folder in selected:
                    selected.remove(folder)
                else:
                    selected.add(folder)


def prompt_step_selection(counts: dict[str, int]) -> tuple[str, ...]:
    selected = set(STEP_KEYS)
    hints = {
        "convert": f"{counts['mov']} MOV",
        "compress": f"{counts['jpg']} JPG",
        "rename": f"{counts['total']} file(s)",
        "raw": f"{counts['compressible_raw']} RAW",
        "move": f"{counts['mov'] + counts['mp4']} video, {counts['raw']} RAW",
    }
    while True:
        clear_screen()
        print_header()
        print("Select Steps to Run (All selected by default):")
        print()
        for idx, step in enumerate(STEP_KEYS, start=1):
            mark = "x" if step in selected else " "
            print(f"  [{mark}] {idx}. {STEP_LABELS[step]:<36} ({hints[step]})")
        print()
        print("A. All steps (Default)   N. Clear selection")
        print("Enter step numbers to run (e.g. 3 for rename only), or press Enter to accept.")
        raw = input("Steps: ").strip().lower()
        if not raw:
            if selected:
                return tuple(s for s in STEP_KEYS if s in selected)
            print("Select at least one step.")
            time.sleep(0.8)
            continue
        if raw == "a":
            return STEP_KEYS
        if raw == "n":
            selected.clear()
            continue
        tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
        if not tokens or any(not t.isdigit() for t in tokens):
            print("Use step numbers, A, or N.")
            time.sleep(0.8)
            continue
        chosen = {STEP_KEYS[int(t) - 1] for t in tokens if 1 <= int(t) <= len(STEP_KEYS)}
        if not chosen:
            print("No valid step numbers entered.")
            time.sleep(0.8)
            continue
        return tuple(s for s in STEP_KEYS if s in chosen)


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{num_bytes} B"


def compute_media_bytes(directories: tuple[Path, ...] | list[Path]) -> int:
    total = 0
    for d in directories:
        for folder in (d, d / VIDEO_DIR.name, d / RAW_DIR.name):
            if not folder.is_dir():
                continue
            for f in get_files(MEDIA_EXTENSIONS, folder):
                total += file_size(f)
    return total


def print_config_summary(
    cfg: Config,
    counts: dict[str, int],
    preset_name: str | None = None,
    warnings: tuple[str, ...] = (),
) -> None:
    clear_screen()
    print_header()
    print(f"Target Folder:    {cfg.target_dir} ({len(cfg.target_dirs)} folder(s))")
    parts = [
        f"{counts['jpg']} JPG" if counts["jpg"] else None,
        f"{counts['jxl']} JXL" if counts["jxl"] else None,
        f"{counts['raw']} RAW" if counts["raw"] else None,
        f"{counts['mov']} MOV" if counts["mov"] else None,
        f"{counts['mp4']} MP4" if counts["mp4"] else None,
    ]
    print(f"Detected Files:   {', '.join(p for p in parts if p) or 'None'}")
    print(f"Steps:            {', '.join(STEP_LABELS[s] for s in cfg.run_steps)}")
    if preset_name:
        print(f"Preset:           {preset_name}")
    if "compress" in cfg.run_steps:
        if cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}:
            jxl_action = "delete after conversion" if cfg.jxl_delete_original else "keep"
            print(f"Photo Mode:       {cfg.photo_label} (originals: {jxl_action})")
        else:
            print(f"Photo Mode:       {cfg.photo_label}")
    if "convert" in cfg.run_steps and counts["mov"]:
        codec_desc = VCODEC_LABELS.get(cfg.vcodec, cfg.vcodec)
        fb = " [FALLBACK TO CPU]" if cfg.vcodec_fallback else ""
        print(f"Video Quality:    {cfg.video_quality} ({cfg.video_bitrate}bps) | Codec: {codec_desc}{fb}")
    if "raw" in cfg.run_steps:
        if cfg.raw_compress:
            orig = "delete after conversion" if cfg.raw_delete_original else "keep"
            print(f"RAW Compression:  Lossy DNG (originals: {orig})")
        else:
            print("RAW Compression:  Skip")
    if "rename" in cfg.run_steps:
        print(f"Rename Profile:   {cfg.rename_profile}")
        if cfg.event_name:
            print(f"Event Name:       {cfg.event_name}")
    print(f"Checkpoint:       {cfg.checkpoint_mode} | Integrity Check: {'on' if cfg.integrity_check else 'off'}")
    for w in warnings:
        print(f"WARNING: {w}")
    if cfg.vcodec_fallback:
        print("WARNING: Selected Codec not Found — falling back to Software (CPU) libx264.")
    if "compress" in cfg.run_steps and cfg.photo_mode == "jxl_lossless" and not cfg.cjxl_path:
        print("\nERROR: cjxl.exe (libjxl) was not found. Install libjxl to use JPEG XL Lossless Transcoding.")
    if "raw" in cfg.run_steps and cfg.raw_compress and not cfg.dng_converter:
        print("\nERROR: Adobe DNG Converter was not found. Install it to use RAW compression.")
    print()


def prompt_custom_config(
    target_dir: Path,
    target_dirs: tuple[Path, ...],
    counts: dict[str, int],
    run_steps: tuple[str, ...],
) -> Config:
    cfg = Config(target_dir=target_dir, target_dirs=target_dirs, run_steps=run_steps)

    if "compress" in run_steps and counts["jpg"] > 0:
        clear_screen()
        print_header()
        print("Select Photo Compression:")
        print("1. Skip (Default)")
        print("2. JPEG Low")
        print("3. JPEG Standard")
        print("4. JPEG XL Lossless Transcoding (JPEG -> JXL Lossless)")
        print("5. JPEG XL Lossy")
        print()
        photo_options: dict[str, tuple[str, str | None, str]] = {
            "1": ("skip", None, "Skip"),
            "2": ("jpeg_low", "7", "JPEG Low"),
            "3": ("jpeg_standard", "4", "JPEG Standard"),
            "4": ("jxl_lossless", None, "JPEG XL Lossless Transcoding"),
            "5": ("jxl_lossy", None, "JPEG XL Lossy"),
        }
        choice = ask_choice("Choice: ", photo_options, default="1")
        cfg.photo_mode, cfg.jpeg_q, cfg.photo_label = photo_options[choice]

        if cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}:
            clear_screen()
            print_header()
            print("What should happen to the original JPEG file?")
            print("1. Delete after successful conversion (Default)")
            print("2. Keep it")
            print()
            cfg.jxl_delete_original = ask_choice("Choice: ", {"1": "Delete", "2": "Keep"}, default="1") == "1"

    if "convert" in run_steps and counts["mov"] > 0:
        clear_screen()
        print_header()
        print("Select Video Quality:")
        print("1. Standard (Default) - 6Mbps")
        print("2. High - 12Mbps")
        print("3. Higher - 24Mbps")
        print("4. Highest - 50Mbps")
        print()
        video_options = {
            "1": ("6M", "Standard"),
            "2": ("12M", "High"),
            "3": ("24M", "Higher"),
            "4": ("50M", "Highest"),
        }
        vchoice = ask_choice("Choice: ", video_options, default="1")
        cfg.video_bitrate, cfg.video_quality = video_options[vchoice]

    if "raw" in run_steps and counts["compressible_raw"] > 0:
        clear_screen()
        print_header()
        print("Select RAW Compression:")
        print("1. Skip (Default)")
        print("2. Convert to Lossy DNG")
        print()
        cfg.raw_compress = ask_choice("Choice: ", {"1": "Skip", "2": "Lossy DNG"}, default="1") == "2"

        if cfg.raw_compress:
            clear_screen()
            print_header()
            print("What should happen to the original RAW file?")
            print("1. Keep it (Default)")
            print("2. Delete after successful conversion")
            print()
            cfg.raw_delete_original = ask_choice("Choice: ", {"1": "Keep", "2": "Delete"}, default="1") == "2"

    if "rename" in run_steps:
        clear_screen()
        print_header()
        print("Select Rename Profile:")
        print("1. Don't Rename (Default)")
        print("2. Sequence (0001, 0002, ... and remove IMG/MVI prefixes)")
        print("3. Date (YYYYMMDD_HHMMSS, add _01 only for duplicates)")
        print("4. Date with Event Name (YYYYMMDD_EVENT-NAME, add _01 only for duplicates)")
        print("5. Event Name Sequence (EVENT-NAME_0001)")
        print()
        rename_options = {
            "1": "none",
            "2": "sequence",
            "3": "date",
            "4": "date_event",
            "5": "event",
        }
        cfg.rename_profile = rename_options[ask_choice("Choice: ", rename_options, default="1")]

        if cfg.rename_profile in {"date_event", "event"}:
            print()
            while True:
                sanitized = sanitize_event_name(input("Enter event name (spaces will be replaced with dashes): "))
                if sanitized:
                    cfg.event_name = sanitized
                    break
                print("Event name cannot be empty or contain only invalid filename characters.")

    return cfg


def prompt_config(target_dir: Path, target_dirs: tuple[Path, ...]) -> Config:
    counts = aggregate_media_counts(target_dirs)
    settings = load_app_settings()
    run_steps = prompt_step_selection(counts)
    cfg = prompt_custom_config(target_dir, target_dirs, counts, run_steps)

    if "compress" not in run_steps:
        cfg.photo_mode = "skip"
        cfg.jpeg_q = None
        cfg.photo_label = "Skip"
    if "raw" not in run_steps:
        cfg.raw_compress = False
        cfg.raw_delete_original = False
    if "rename" not in run_steps:
        cfg.rename_profile = "none"
        cfg.event_name = None

    cfg.checkpoint_mode = settings.checkpoint_mode
    cfg.progress_metrics = settings.progress_metrics
    cfg.integrity_check = settings.integrity_check

    if "compress" in run_steps and cfg.photo_mode == "jxl_lossless":
        cfg.cjxl_path = find_cjxl()
    if "raw" in run_steps and cfg.raw_compress:
        cfg.dng_converter = find_dng_converter()
    if "convert" in run_steps and counts["mov"] > 0:
        print("Probing video encoder...")
        sys.stdout.flush()
        cfg.vcodec, cfg.vcodec_fallback = resolve_video_encoder(settings.vcodec_requested)
    else:
        cfg.vcodec = settings.vcodec_requested

    print_config_summary(cfg, counts, preset_name=None, warnings=settings.warnings)
    return cfg


def compute_initial_total(cfg: Config) -> int:
    total = 0
    for d in cfg.target_dirs:
        if "convert" in cfg.run_steps:
            total += len(get_files({".mov"}, d))
        if "compress" in cfg.run_steps and cfg.photo_mode != "skip":
            total += len(get_files(JPEG_EXTENSIONS, d))
        if "rename" in cfg.run_steps and cfg.rename_profile != "none":
            total += (
                len(get_files(PHOTO_EXTENSIONS, d))
                + len(get_files(RAW_EXTENSIONS, d))
                + len(get_files({".mp4"}, d))
                + len(get_files({".mov"}, d))
            )
        if "raw" in cfg.run_steps and cfg.raw_compress:
            total += len(get_files(COMPRESSIBLE_RAW_EXTENSIONS, d))
        if "move" in cfg.run_steps:
            total += len(get_files(VIDEO_EXTENSIONS, d)) + len(get_files(RAW_EXTENSIONS, d))
    return total


# ==================================================
# RENAME HELPERS (BATCH EXIF + PAIRED + _01 BURST)
# ==================================================


def batch_get_exif_timestamps(files: list[Path], chunk_size: int = 128) -> dict[Path, datetime]:
    """Read capture timestamps for many files in batched ExifTool JSON calls."""
    timestamps: dict[Path, datetime] = {}
    for start in range(0, len(files), chunk_size):
        chunk = files[start : start + chunk_size]
        try:
            result = subprocess.run(
                ["exiftool", "-j", "-d", "%Y:%m:%d %H:%M:%S", "-DateTimeOriginal", "-CreateDate", *[str(f) for f in chunk]],
                capture_output=True,
                text=True,
            )
        except OSError:
            return timestamps
        if not result.stdout.strip():
            continue
        try:
            records = json.loads(result.stdout)
        except json.JSONDecodeError:
            continue
        for entry in records:
            src = entry.get("SourceFile")
            raw_val = entry.get("DateTimeOriginal") or entry.get("CreateDate")
            if not isinstance(src, str) or not isinstance(raw_val, str):
                continue
            try:
                timestamps[Path(src).resolve()] = datetime.strptime(raw_val.strip(), "%Y:%m:%d %H:%M:%S")
            except ValueError:
                continue
    return timestamps


def get_file_timestamp(f: Path, exif_cache: dict[Path, datetime] | None = None) -> datetime:
    if f.suffix.lower() in TIMESTAMP_IMAGE_EXTENSIONS and exif_cache is not None:
        try:
            cached = exif_cache.get(f.resolve())
            if cached:
                return cached
        except OSError:
            pass
    try:
        return datetime.fromtimestamp(f.stat().st_mtime)
    except OSError:
        return datetime.now()


def is_same_file(candidate: Path, current: Path) -> bool:
    try:
        return candidate.resolve() == current.resolve()
    except OSError:
        return candidate.name.casefold() == current.name.casefold()


def natural_name_key(path: Path) -> tuple[object, ...]:
    return tuple(int(p) if p.isdigit() else p.casefold() for p in re.split(r"(\d+)", path.name))


def group_files_by_stem(files: list[Path]) -> list[list[Path]]:
    groups: dict[tuple[bool, str], list[Path]] = {}
    for f in sorted(files, key=natural_name_key):
        is_vid = f.suffix.lower() in VIDEO_EXTENSIONS
        groups.setdefault((is_vid, f.stem.casefold()), []).append(f)
    return list(groups.values())


def _target_is_free(target: Path, source: Path) -> bool:
    return not target.exists() or is_same_file(target, source)


def plan_renames(
    files: list[Path],
    profile: str,
    event_name: str | None = None,
    exif_cache: dict[Path, datetime] | None = None,
) -> dict[Path, Path]:
    """Plan synchronized renames. Date duplicates use `_01`, `_02`, ... including the first shot."""
    if not files or profile == "none":
        return {}
    directory = files[0].parent
    groups = group_files_by_stem(files)

    if profile in {"date", "date_event"}:
        if profile == "date_event" and not event_name:
            return {}
        entries: list[tuple[list[Path], str]] = []
        for group in groups:
            dt = None
            for f in group:
                if f.suffix.lower() in TIMESTAMP_IMAGE_EXTENSIONS and exif_cache is not None:
                    try:
                        dt = exif_cache.get(f.resolve())
                    except OSError:
                        dt = None
                    if dt:
                        break
            if dt is None:
                dt = get_file_timestamp(group[0], exif_cache)
            base = dt.strftime("%Y%m%d_%H%M%S") if profile == "date" else f"{dt.strftime('%Y%m%d')}_{event_name}"
            entries.append((group, base))

        counts: dict[str, int] = {}
        for _, base in entries:
            counts[base] = counts.get(base, 0) + 1
        dup_bases = {b for b, c in counts.items() if c > 1}

        all_sources = {f.resolve() for f in files}
        for group, base in entries:
            if base in dup_bases:
                continue
            for f in group:
                cand = directory / f"{base}{f.suffix}"
                if cand.exists() and not is_same_file(cand, f) and cand.resolve() not in all_sources:
                    dup_bases.add(base)
                    break

        plan: dict[Path, Path] = {}
        for base in dup_bases:
            matching = [group for group, b in entries if b == base]
            offset = 1
            while True:
                stems = [f"{base}_{offset + idx:02d}" for idx in range(len(matching))]
                if all(
                    _target_is_free(directory / f"{stem}{f.suffix}", f)
                    for stem, group in zip(stems, matching)
                    for f in group
                ):
                    for stem, group in zip(stems, matching):
                        for f in group:
                            target = f.with_name(f"{stem}{f.suffix}")
                            if target.name != f.name:
                                plan[f] = target
                    break
                offset += 1

        for group, base in entries:
            if base in dup_bases:
                continue
            for f in group:
                target = f.with_name(f"{base}{f.suffix}")
                if target.name != f.name:
                    plan[f] = target
        return plan

    if profile == "sequence":
        plan = {}
        used_stems: set[str] = set()
        for group in groups:
            stem = group[0].stem
            number = stem[4:] if stem.upper().startswith(("IMG_", "MVI_")) else (stem if stem.isdigit() else None)
            chosen_stem: str | None = None
            if number and number.isdigit():
                cand = f"{int(number):04d}"
                if cand not in used_stems and all(_target_is_free(directory / f"{cand}{f.suffix}", f) for f in group):
                    chosen_stem = cand
            if chosen_stem is None:
                counter = 1
                while True:
                    cand = f"{counter:04d}"
                    if cand not in used_stems and all(_target_is_free(directory / f"{cand}{f.suffix}", f) for f in group):
                        chosen_stem = cand
                        break
                    counter += 1
            used_stems.add(chosen_stem)
            for f in group:
                target = f.with_name(f"{chosen_stem}{f.suffix}")
                if target.name != f.name:
                    plan[f] = target
        return plan

    if profile == "event" and event_name:
        plan = {}
        counter = 1
        for group in groups:
            while True:
                cand = f"{event_name}_{counter:04d}"
                counter += 1
                if all(_target_is_free(directory / f"{cand}{f.suffix}", f) for f in group):
                    for f in group:
                        target = f.with_name(f"{cand}{f.suffix}")
                        if target.name != f.name:
                            plan[f] = target
                    break
        return plan

    return {}


# ==================================================
# PIPELINE STEPS
# ==================================================


def checkpoint_key(kind: str, path: Path) -> str:
    return f"{kind}:{path.resolve().as_posix().casefold()}"


def encode_mov(mov: Path, cfg: Config) -> tuple[bool, str]:
    output = mov.with_suffix(".mp4")
    keep_audio = has_audio_stream(mov)
    warning = ""
    for attempt in range(2):
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(mov), "-map_metadata", "0"]
        if keep_audio:
            cmd.extend(["-filter:a", "pan=mono|c0=c0"])
        else:
            cmd.append("-an")
        cmd.extend(["-c:v", cfg.vcodec, "-b:v", cfg.video_bitrate, str(output)])

        try:
            res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        except OSError as exc:
            output.unlink(missing_ok=True)
            return False, str(exc)

        if res.returncode == 0 and file_size(output) > 0:
            break
        output.unlink(missing_ok=True)
        if attempt == 1 or cfg.vcodec == "libx264" or not probe_encoder("libx264"):
            return False, "FFmpeg failed"
        cfg.vcodec = "libx264"
        cfg.vcodec_fallback = True
        warning = "Selected Codec not Found during encode; fell back to libx264"

    copied, detail = copy_video_metadata(mov, output)
    if warning:
        detail = f"{warning}. {detail}".strip()
    if not copied:
        return True, f"WARNING: metadata copy incomplete for {mov.name}: {detail}"
    return True, detail


def step_convert_mov(cfg: Config, directory: Path, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    print("=" * 40)
    print("[1/5] Convert MOV to MP4")
    print("=" * 40)

    mov_files = get_files({".mov"}, directory)
    if not mov_files:
        print("No MOV files found.")
        return
    if cfg.vcodec_fallback:
        progress.log(f"WARNING: Selected Codec not Found — using {cfg.vcodec}")

    def _run_one(mov: Path, preexisted: bool, retry: bool = False) -> bool:
        output = mov.with_suffix(".mp4")
        key = checkpoint_key("mov", mov)
        progress.log(f"Converting {mov.name}" + (" (retry)" if retry else ""))
        progress.note_bytes(file_size(mov))
        ok, detail = encode_mov(mov, cfg)
        if ok and video_output_ok(output, mov.stem, cfg.integrity_check):
            progress.record_success()
            checkpoint.mark(key, progress)
            if detail:
                progress.log(detail)
            progress.log(f"Converted {mov.name} -> {output.name}")
            if not preexisted:
                if "rename" in cfg.run_steps:
                    progress.add_total(1)
                if "move" in cfg.run_steps:
                    progress.add_total(1)
            return True
        output.unlink(missing_ok=True)
        progress.log(f"[ERROR] Failed to convert {mov.name}" + (f": {detail}" if detail else ""))
        return False

    failed: list[tuple[Path, bool]] = []
    for mov in mov_files:
        if progress.stopped:
            break
        output = mov.with_suffix(".mp4")
        key = checkpoint_key("mov", mov)
        preexisted = output.exists()
        if preexisted and video_output_ok(output, mov.stem, cfg.integrity_check):
            if checkpoint.contains(key) and cfg.checkpoint_mode == "accuracy":
                progress.log(f"Checkpoint: {mov.name} already converted")
            else:
                progress.log(f"Skipping {mov.name}: {output.name} already exists")
                checkpoint.mark(key)
            progress.record_skip()
            progress.advance()
            continue
        if preexisted:
            output.unlink(missing_ok=True)
        if not _run_one(mov, preexisted):
            failed.append((mov, preexisted))
            if not cfg.integrity_check:
                progress.record_error()
        progress.advance()

    if cfg.integrity_check and not progress.stopped:
        for mov, preexisted in failed:
            if progress.stopped:
                break
            progress.add_total(1)
            if not _run_one(mov, preexisted, retry=True):
                progress.record_error()
            progress.advance()

    checkpoint.flush()


def _compress_one_photo(photo: Path, cfg: Config) -> tuple[bool, str, bool]:
    """Compress/convert a single JPEG. Returns (ok, message, added_extra_file)."""
    if cfg.photo_mode in {"jpeg_low", "jpeg_standard"}:
        assert cfg.jpeg_q is not None
        temp = photo.with_name(f"temp_{uuid.uuid4().hex}.jpg")
        try:
            ff = run_cmd(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(photo), "-q:v", cfg.jpeg_q, str(temp)])
            if ff.returncode != 0:
                return False, "FFmpeg failed", False
            ex = run_cmd(["exiftool", "-q", "-q", "-TagsFromFile", str(photo), "-all:all", "-Orientation=", str(temp), "-overwrite_original"])
            if ex.returncode != 0:
                return False, "ExifTool failed", False
            if not photo_output_ok(temp, temp.stem, "jpg", cfg.integrity_check):
                return False, "Output JPEG failed integrity check", False
            temp.replace(photo)
            return True, f"Compressed {photo.name}", False
        except OSError as exc:
            return False, str(exc), False
        finally:
            temp.unlink(missing_ok=True)

    output = photo.with_suffix(".jxl")
    temp = photo.with_name(f"temp_{uuid.uuid4().hex}.jxl")
    try:
        if cfg.photo_mode == "jxl_lossless":
            assert cfg.cjxl_path is not None
            enc = run_cmd([str(cfg.cjxl_path), "--lossless_jpeg=1", "-e", JXL_LOSSLESS_EFFORT, str(photo), str(temp)])
            if enc.returncode != 0:
                return False, "cjxl lossless transcoding failed", False
        else:
            enc = run_cmd(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(photo), "-c:v", "libjxl", "-distance", JXL_LOSSY_DISTANCE, "-effort", JXL_LOSSY_EFFORT, str(temp)])
            if enc.returncode != 0:
                return False, "FFmpeg libjxl failed", False
            ex = run_cmd(["exiftool", "-q", "-q", "-TagsFromFile", str(photo), "-all:all", "-Orientation=", str(temp), "-overwrite_original"])
            if ex.returncode != 0:
                return False, "ExifTool failed", False

        if not photo_output_ok(temp, temp.stem, "jxl", cfg.integrity_check):
            return False, "Output JXL failed integrity check", False
        temp.replace(output)
        if cfg.jxl_delete_original:
            try:
                photo.unlink()
            except OSError as exc:
                return True, f"Converted {photo.name} -> {output.name}, but could not delete original: {exc}", True
            return True, f"Converted {photo.name} -> {output.name} (deleted original)", False
        return True, f"Converted {photo.name} -> {output.name}", True
    except OSError as exc:
        return False, str(exc), False
    finally:
        temp.unlink(missing_ok=True)


def step_compress_jpeg(cfg: Config, directory: Path, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    print()
    print("=" * 40)
    print("[2/5] Compress Photos (JPEG / JPEG XL)")
    print("=" * 40)

    if cfg.photo_mode == "skip":
        print("Skipped.")
        return

    jpg_files = get_files(JPEG_EXTENSIONS, directory)
    if not jpg_files:
        print("No JPEG files found.")
        return

    if cfg.photo_mode == "jxl_lossless" and not cfg.cjxl_path:
        progress.log("[ERROR] cjxl.exe is unavailable; lossless JPEG-to-JXL transcoding skipped.")
        progress.record_error(len(jpg_files))
        progress.advance(len(jpg_files))
        return

    is_jxl = cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}
    eligible: list[Path] = []
    reserved: set[str] = set()
    for photo in jpg_files:
        key = checkpoint_key("photo", photo)
        if not is_jxl and checkpoint.contains(key):
            if cfg.checkpoint_mode == "accuracy":
                progress.log(f"Checkpoint: {photo.name} already compressed")
            progress.record_skip()
            progress.advance()
            continue
        if is_jxl:
            out = photo.with_suffix(".jxl")
            out_key = str(out.resolve()).casefold()
            if out.exists() and photo_output_ok(out, photo.stem, "jxl", cfg.integrity_check):
                progress.log(f"Skipping {photo.name}: {out.name} already exists")
                checkpoint.mark(key)
                progress.record_skip()
                progress.advance()
                continue
            if out_key in reserved:
                progress.log(f"[ERROR] Cannot convert {photo.name}: {out.name} collides in batch.")
                progress.record_error()
                progress.advance()
                continue
            reserved.add(out_key)
        eligible.append(photo)

    if not eligible:
        return

    failed: list[Path] = []
    workers = os.cpu_count() or 4
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {pool.submit(_compress_one_photo, p, cfg): p for p in eligible}
        for future in as_completed(future_map):
            photo = future_map[future]
            if progress.stopped:
                break
            progress.note_bytes(file_size(photo))
            ok, msg, added_extra = future.result()
            if added_extra and "rename" in cfg.run_steps:
                progress.add_total(1)
            if ok:
                checkpoint.mark(checkpoint_key("photo", photo), progress)
                progress.record_success()
                progress.log(msg)
            else:
                failed.append(photo)
                if not cfg.integrity_check:
                    progress.record_error()
                progress.log(f"[ERROR] {photo.name} - {msg}")
            progress.advance()

    if cfg.integrity_check and failed and not progress.stopped:
        for photo in failed:
            if progress.stopped:
                break
            progress.add_total(1)
            progress.log(f"Integrity retry for {photo.name}...")
            ok, msg, added_extra = _compress_one_photo(photo, cfg)
            if added_extra and "rename" in cfg.run_steps:
                progress.add_total(1)
            if ok:
                checkpoint.mark(checkpoint_key("photo", photo), progress)
                progress.record_success()
                progress.log(msg)
            else:
                progress.record_error()
                progress.log(f"[ERROR] {photo.name} - {msg}")
            progress.advance()

    checkpoint.flush()


def step_rename_files(cfg: Config, directory: Path, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    print()
    print("=" * 40)
    print("[3/5] Rename Files")
    print("=" * 40)

    if cfg.rename_profile == "none":
        print("Skipped.")
        return

    photo_files = get_files(PHOTO_EXTENSIONS, directory)
    raw_files = get_files(RAW_EXTENSIONS, directory)
    mp4_files = get_files({".mp4"}, directory)
    mov_files = get_files({".mov"}, directory)
    all_files = photo_files + raw_files + mp4_files + mov_files
    if not all_files:
        print("No files to rename.")
        return

    exif_cache: dict[Path, datetime] | None = None
    if cfg.rename_profile in {"date", "date_event"}:
        exif_cache = batch_get_exif_timestamps(photo_files + raw_files)

    plan = plan_renames(all_files, cfg.rename_profile, cfg.event_name, exif_cache)
    checkpoint.set_pending_renames(list(plan.items()))

    # Two-phase rename via temp names avoids swap collisions (e.g. A -> B, B -> A).
    temps: dict[Path, Path] = {}
    for src, dst in plan.items():
        if progress.stopped:
            break
        progress.note_bytes(file_size(src))
        if not src.exists():
            progress.record_skip()
            progress.advance()
            continue
        if dst.exists() and dst not in plan and not is_same_file(dst, src):
            progress.record_error()
            progress.log(f"[ERROR] Target already exists for {src.name} -> {dst.name}")
            progress.advance()
            continue
        tmp = src.with_name(f".ccp-tmp-{uuid.uuid4().hex[:8]}{src.suffix}")
        try:
            src.rename(tmp)
            temps[src] = tmp
        except OSError as exc:
            progress.record_error()
            progress.log(f"Failed rename {src.name}: {exc}")
            progress.advance()

    for src, dst in plan.items():
        if src not in temps:
            continue
        tmp = temps[src]
        try:
            tmp.rename(dst)
            progress.record_success()
            progress.log(f"Renamed {src.name} -> {dst.name}")
        except OSError as exc:
            progress.record_error()
            progress.log(f"Failed rename {src.name}: {exc}")
        progress.advance()

    unchanged = len(all_files) - len(plan)
    if unchanged > 0:
        progress.record_skip(unchanged)
        progress.advance(unchanged)

    checkpoint.clear_pending_renames()


def step_compress_raw(cfg: Config, directory: Path, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    print()
    print("=" * 40)
    print("[4/5] Compress RAW to Lossy DNG")
    print("=" * 40)

    if not cfg.raw_compress:
        print("Skipped.")
        return

    raw_files = get_files(COMPRESSIBLE_RAW_EXTENSIONS, directory)
    if not raw_files:
        print("No supported RAW files found.")
        return
    if not cfg.dng_converter:
        progress.log("[ERROR] Adobe DNG Converter is unavailable; RAW files were not converted.")
        progress.record_error(len(raw_files))
        progress.advance(len(raw_files))
        return

    eligible: list[Path] = []
    reserved: set[str] = set()
    for raw in raw_files:
        out = raw.with_suffix(".dng")
        out_key = str(out.resolve()).casefold()
        if out.exists() or out_key in reserved:
            progress.log(f"[ERROR] Cannot convert {raw.name}: {out.name} already exists.")
            progress.record_error()
            progress.advance()
            continue
        reserved.add(out_key)
        eligible.append(raw)

    for start in range(0, len(eligible), DNG_BATCH_SIZE):
        if progress.stopped:
            break
        batch = eligible[start : start + DNG_BATCH_SIZE]
        progress.log(f"Converting {len(batch)} RAW file(s) in {directory.name} to Lossy DNG")
        try:
            res = run_cmd([str(cfg.dng_converter), "-c", "-lossy", "-e", "-d", str(directory.resolve()), *[str(r.resolve()) for r in batch]])
            if res.returncode != 0:
                progress.log(f"[ERROR] Adobe DNG Converter exited with code {res.returncode}.")
        except OSError as exc:
            progress.log(f"[ERROR] Failed to start Adobe DNG Converter: {exc}")

        outputs = [r.with_suffix(".dng") for r in batch if raw_output_ok(r.with_suffix(".dng"), r.stem, cfg.integrity_check)]
        stripped, strip_err = strip_embedded_raw(outputs) if outputs else (True, "")

        for raw in batch:
            progress.note_bytes(file_size(raw))
            out = raw.with_suffix(".dng")
            if not raw_output_ok(out, raw.stem, cfg.integrity_check):
                out.unlink(missing_ok=True)
                progress.record_error()
                progress.log(f"[ERROR] Conversion did not create a valid DNG for {raw.name}.")
            elif not stripped:
                out.unlink(missing_ok=True)
                progress.record_error()
                progress.log(f"[ERROR] Could not remove embedded RAW data for {raw.name}: {strip_err}")
            elif cfg.raw_delete_original:
                try:
                    raw.unlink()
                    checkpoint.mark(checkpoint_key("raw", raw), progress)
                    progress.record_success()
                    progress.log(f"Converted {raw.name} and deleted the original")
                except OSError as exc:
                    progress.add_total(1)
                    progress.record_error()
                    progress.log(f"[ERROR] Converted {raw.name}, could not delete original: {exc}")
            else:
                progress.add_total(1)
                checkpoint.mark(checkpoint_key("raw", raw), progress)
                progress.record_success()
                progress.log(f"Converted {raw.name} -> {out.name}")
            progress.advance()

    checkpoint.flush()


def move_files(files: list[Path], dest_dir: Path, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    if not files:
        return
    dest_dir.mkdir(exist_ok=True)
    for f in files:
        if progress.stopped:
            break
        progress.note_bytes(file_size(f))
        dest = dest_dir / f.name
        if dest.exists():
            progress.log(f"[ERROR] Skipping move {f.name}: {dest_dir.name}/{f.name} already exists")
            progress.record_error()
            progress.advance()
            continue
        progress.log(f"Moving {f.name} to {dest_dir.name}/")
        try:
            shutil.move(str(f), str(dest))
            checkpoint.mark(checkpoint_key("move", f), progress)
            progress.record_success()
        except OSError as exc:
            progress.record_error()
            progress.log(f"Failed move {f.name}: {exc}")
        progress.advance()


def step_move_files(cfg: Config, directory: Path, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    print()
    print("=" * 40)
    print("[5/5] Move Files")
    print("=" * 40)

    move_files(get_files(VIDEO_EXTENSIONS, directory), directory / VIDEO_DIR.name, progress, checkpoint)
    if not progress.stopped:
        move_files(get_files(RAW_EXTENSIONS, directory), directory / RAW_DIR.name, progress, checkpoint)


def run_pipeline(cfg: Config, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    for directory in cfg.target_dirs:
        if progress.stopped:
            break
        if len(cfg.target_dirs) > 1:
            progress.log(f"--- Processing folder: {directory} ---")
        if "convert" in cfg.run_steps and not progress.stopped:
            step_convert_mov(cfg, directory, progress, checkpoint)
        if "compress" in cfg.run_steps and not progress.stopped:
            step_compress_jpeg(cfg, directory, progress, checkpoint)
        if "rename" in cfg.run_steps and not progress.stopped:
            step_rename_files(cfg, directory, progress, checkpoint)
        if "raw" in cfg.run_steps and not progress.stopped:
            step_compress_raw(cfg, directory, progress, checkpoint)
        if "move" in cfg.run_steps and not progress.stopped:
            step_move_files(cfg, directory, progress, checkpoint)


def export_log_txt(cfg: Config, progress: ProgressTracker, summary_lines: list[str]) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = cfg.target_dir / f"organizer_log_{timestamp}.txt"
    header_lines = [
        "=" * 44,
        f"     PHOTO / VIDEO ORGANIZER LOG v{__version__}",
        "=" * 44,
        f"Timestamp:        {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Target Folder:    {cfg.target_dir} ({len(cfg.target_dirs)} folder(s))",
        f"Steps:            {', '.join(cfg.run_steps)}",
        f"Photo Mode:       {cfg.photo_label}",
        f"Video Quality:    {cfg.video_quality} ({cfg.video_bitrate}bps) | Codec: {cfg.vcodec}",
        f"RAW Compression:  {'Lossy DNG' if cfg.raw_compress else 'Skip'}",
        f"Rename Profile:   {cfg.rename_profile}",
        f"Checkpoint:       {cfg.checkpoint_mode} | Integrity: {'on' if cfg.integrity_check else 'off'}",
        "",
        "--- Operations ---",
    ]
    content = "\n".join(header_lines + progress.logs + ["", "--- Summary ---"] + summary_lines) + "\n"
    log_path.write_text(content, encoding="utf-8")
    return log_path


# ==================================================
# ENTRY POINT
# ==================================================


def main() -> None:
    try:
        target_dir = resolve_target_dir()
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}")
        input("Press Enter to exit...")
        return

    discovered = discover_media_dirs(target_dir)
    if not discovered:
        print_header()
        print(f"No supported photo, video, or RAW files were found in: {target_dir}")
        return

    selected_dirs = select_target_dirs(target_dir, discovered)
    if not selected_dirs:
        return

    cfg = prompt_config(target_dir=target_dir, target_dirs=tuple(selected_dirs))
    bytes_before = compute_media_bytes(cfg.target_dirs)
    total_ops = compute_initial_total(cfg)

    checkpoint = Checkpoint(cfg.target_dir / CHECKPOINT_FILENAME, cfg.checkpoint_mode, pipeline_signature(cfg))
    restored = checkpoint.load()

    progress = ProgressTracker(total=total_ops, metrics=set(cfg.progress_metrics))
    if checkpoint.mismatch:
        progress.log("Previous checkpoint did not match current settings; starting fresh.")
    elif restored:
        progress.log(f"Resuming from checkpoint: {restored} finished item(s) recorded.")
    apply_pending_renames(checkpoint, progress)

    listener = start_quit_listener(progress) if sys.stdin.isatty() else None
    progress.draw()
    if sys.stdin.isatty():
        print("\nPress 'q' to quit at any time.\n")

    try:
        run_pipeline(cfg, progress, checkpoint)
    except KeyboardInterrupt:
        progress.request_stop()
        progress.log("Interrupted. Saving checkpoint...")
    finally:
        checkpoint.flush()
        progress.shutdown()
        if listener is not None:
            listener.join(timeout=0.5)

    bytes_after = compute_media_bytes(cfg.target_dirs)
    status = "STOPPED" if progress.stopped else ("COMPLETE WITH ERRORS" if progress.errors else "COMPLETE")
    summary_lines = [
        f"Status:    {status}",
        f"Folders:   {len(cfg.target_dirs)}",
        f"Succeeded: {progress.succeeded} | Skipped: {progress.skipped} | Errors: {progress.errors}",
    ]
    if bytes_before > 0:
        saved = bytes_before - bytes_after
        pct = (saved / bytes_before) * 100
        summary_lines.append(
            f"Storage:   {format_size(bytes_before)} -> {format_size(bytes_after)} "
            f"(saved {format_size(max(saved, 0))}, {pct:.1f}%)"
        )

    print()
    print("=" * 40)
    print(f"            {status}")
    print("=" * 40)
    for line in summary_lines:
        print(line)
    print()

    if not progress.stopped and not progress.errors:
        checkpoint.clear()

    save_log, timed_out = prompt_yes_no_timeout("Save log to .txt? (y/N): ", LOG_SAVE_TIMEOUT_SECONDS)
    if save_log:
        try:
            saved_path = export_log_txt(cfg, progress, summary_lines)
            print(f"Log saved to: {saved_path}")
        except OSError as exc:
            print(f"Could not save log: {exc}")
    elif timed_out:
        print(f"No response after {LOG_SAVE_TIMEOUT_SECONDS}s; closing.")


if __name__ == "__main__":
    main()
