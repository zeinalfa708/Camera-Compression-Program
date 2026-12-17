# Camera Compression Program (CCP)
# 2026 Zeinalfa708
#
# Versioning Format: (Proud.Improvement.Kid)
# - Proud:       Only change if the program changes massively or becomes a nearly different program.
# - Improvement: Change when a few or many features are added.
# - Kid:         Change for bug fixes, a single update, minor tweaks, or experimental changes.
# Note: Always update __version__ below whenever modifying this program.

__version__ = "1.4.12"

import ctypes
import hashlib
import io
import json
import math
import os
import platform
import re
import select
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

try:
    import msvcrt
except ImportError:  # Non-Windows fallback safety
    msvcrt = None  # type: ignore[assignment]

try:
    import termios
    import tty
except ImportError:  # Windows fallback safety
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

# ==================================================
# IN-FILE CONFIGURATION (ALL USER-EDITABLE SETTINGS)
# Defaulted for maximum compatibility across devices.
# ==================================================

# --- Platform, Hardware & Performance ---
# AUTO_DETECT: "on" (default, detect CPU cores/threads, RAM, GPU & codecs on startup)
#              or "off" (skip startup hardware/tool probing until needed).
AUTO_DETECT = "on"

# VCODEC: "auto" (default, auto-detect best compatible GPU encoder with CPU fallback),
#         "qsv" (Intel Quick Sync), "nvenc" (Nvidia), "amf" (AMD),
#         "videotoolbox" (Apple macOS), "cpu" (Software),
#         or a specific FFmpeg encoder name (e.g. "h264_nvenc", "hevc_qsv", "libx264").
VCODEC = "auto"

# VIDEO_CODEC: "h264" (default, widest compatibility), "h265" (HEVC), or "av1"
VIDEO_CODEC = "h264"

# CPU_LOAD_LIMIT: 10 to 100 (%) — limits CPU threads & photo/software-video load.
#                 100 (default) = maximum available CPU performance.
CPU_LOAD_LIMIT = 100

# GPU_LOAD_LIMIT: 10 to 100 (%) — limits concurrent GPU sessions & HW pacing target.
#                 100 (default) = maximum allowed GPU concurrency/load.
GPU_LOAD_LIMIT = 100

# MAX_WORKERS: Maximum concurrent workers allowed (0 = Auto / Maximum default, 1-128 = fixed cap).
MAX_WORKERS = 0

# --- Runtime Behavior ---
# CHECKPOINT: "off" (disabled, fastest), "speed" (default, batched saves every 10s),
#             or "accuracy" (saved & fsynced after every file via append-only journal).
CHECKPOINT = "speed"

# PROGRESS: "files" (default: files/s + ETA), or comma-separated extras:
#           "files, mb, mbps, cpu, gpu"
PROGRESS = "files"

# INTEGRITY: "on" (verify output files & retry failed/skipped items) or "off"
INTEGRITY = "on"

# ALWAYS_SAVE_LOG: "off" (default, ask Y/N with 30s timeout) or
#                  "on" (automatically save log after processing without prompting)
ALWAYS_SAVE_LOG = "off"

# SMART_STORAGE_SENSE: "off" (default) or "on" (estimate expected compressed size
#                      and warn before running if drive free space is lower).
SMART_STORAGE_SENSE = "off"

# VIDEO_FASTSTART: "off" (default, avoids rewriting finished MP4s a second time to save TBW)
#                  or "on" (append -movflags +faststart for web streaming).
VIDEO_FASTSTART = "off"

# DELETE_ORIG_MOV: "off" (default, keep original .MOV files) or
#                  "on" (unlink original .MOV only after verified MP4 replacement).
DELETE_ORIG_MOV = "off"

# --- Default Pipeline Settings (OVERWRITTEN BY FRONT MENU -> D. DEFAULT SETTINGS) ---
DEFAULT_STEPS = "convert,compress,rename,raw,move"
DEFAULT_PHOTO_MODE = "skip"
DEFAULT_JXL_DELETE = "on"
DEFAULT_VIDEO_RATE_MODE = "bitrate"
DEFAULT_VIDEO_BITRATE = "6M"
DEFAULT_VIDEO_CRF = 23
DEFAULT_AUDIO_CHANNEL = "mono_left"
DEFAULT_AUDIO_CODEC = "aac"
DEFAULT_AUDIO_BITRATE = "192k"
DEFAULT_PCM_BITS = 16
DEFAULT_RAW_MODE = "skip"
DEFAULT_RENAME_PROFILE = "none"
DEFAULT_EVENT_NAME = ""

# --- Advanced Tuning, Folders & Quality Constants ---
VIDEO_DIR = Path("Video")
RAW_DIR = Path("RAW")
DNG_BATCH_SIZE = 64
EXIF_BATCH_SIZE = 128

# JXL effort (1-9): lower = faster encoding (5 or 6 is much faster than 7 with small size overhead).
JXL_LOSSY_DISTANCE = "2.2"
JXL_LOSSY_EFFORT = "7"
JXL_LOSSLESS_EFFORT = "7"

CHECKPOINT_FILENAME = "ccp_checkpoint.json"
CHECKPOINT_BATCH_SIZE = 100
CHECKPOINT_BATCH_SECONDS = 10.0  # Updated from 2.0s to 10.0s in Stability Update
LOG_SAVE_TIMEOUT_SECONDS = 30
PROGRESS_DRAW_INTERVAL = 0.08

# ==================================================
# INTERNAL CONSTANTS
# ==================================================

JPEG_EXTENSIONS = {".jpg", ".jpeg"}
PNG_EXTENSIONS = {".png"}
JXL_EXTENSIONS = {".jxl"}
PHOTO_EXTENSIONS = JPEG_EXTENSIONS | PNG_EXTENSIONS | JXL_EXTENSIONS
RAW_EXTENSIONS = {".cr2", ".dng", ".raf", ".arw", ".nef"}
COMPRESSIBLE_RAW_EXTENSIONS = RAW_EXTENSIONS - {".dng"}
VIDEO_EXTENSIONS = {".mp4", ".mov"}
TIMESTAMP_IMAGE_EXTENSIONS = PHOTO_EXTENSIONS | RAW_EXTENSIONS
MEDIA_EXTENSIONS = PHOTO_EXTENSIONS | RAW_EXTENSIONS | VIDEO_EXTENSIONS

INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
VALID_PRESET_KEYS = ("0", "1", "2", "3", "4")

STEP_KEYS = ("convert", "compress", "rename", "raw", "move")
STEP_LABELS = {
    "convert": "Convert MOV to MP4",
        "compress": "Compress Photos (JPEG / PNG / JPEG XL)",
    "rename": "Rename Files",
    "raw": "Compress RAW to Lossy DNG",
    "move": "Move Files",
}
STEP_SHORT_LABELS = {
    "convert": "Convert MOV",
    "compress": "Compress Photos",
    "rename": "Rename",
    "raw": "RAW to DNG",
    "move": "Move Files",
}
STEP_TIMING_LABELS = {
    "convert": "Convert",
    "compress": "Compress",
    "rename": "Rename",
    "raw": "RAW",
    "move": "Move",
}

VCODEC_MAP: dict[str, str] = {
    "auto": "auto",
    "detect": "auto",
    "automatic": "auto",
    "qsv": "h264_qsv",
    "intel": "h264_qsv",
    "quicksync": "h264_qsv",
    "nvenc": "h264_nvenc",
    "nvidia": "h264_nvenc",
    "amf": "h264_amf",
    "amd": "h264_amf",
    "videotoolbox": "h264_videotoolbox",
    "vt": "h264_videotoolbox",
    "apple": "h264_videotoolbox",
    "mac": "h264_videotoolbox",
    "cpu": "libx264",
    "software": "libx264",
    "sw": "libx264",
}

VCODEC_LABELS: dict[str, str] = {
    "h264_qsv": "Intel Quick Sync (H.264 QSV)",
    "h264_nvenc": "NVIDIA (H.264 NVENC)",
    "h264_amf": "AMD (H.264 AMF)",
    "h264_videotoolbox": "Apple VideoToolbox (H.264)",
    "libx264": "Software CPU (libx264)",
    "hevc_qsv": "Intel Quick Sync (H.265 QSV)",
    "hevc_nvenc": "NVIDIA (H.265 NVENC)",
    "hevc_amf": "AMD (H.265 AMF)",
    "hevc_videotoolbox": "Apple VideoToolbox (H.265)",
    "libx265": "Software CPU (libx265)",
    "av1_qsv": "Intel Quick Sync (AV1 QSV)",
    "av1_nvenc": "NVIDIA (AV1 NVENC)",
    "av1_amf": "AMD (AV1 AMF)",
    "libsvtav1": "Software CPU (SVT-AV1)",
    "libaom-av1": "Software CPU (libaom-AV1)",
}

VCODEC_REVERSE_MAP: dict[str, str] = {
    "h264_qsv": "qsv",
    "h264_nvenc": "nvenc",
    "h264_amf": "amf",
    "h264_videotoolbox": "videotoolbox",
    "libx264": "cpu",
}

BACKEND_LABELS: dict[str, str] = {
    "auto": "Auto-Detect (Best Available)",
    "qsv": "Intel Quick Sync (QSV)",
    "nvenc": "NVIDIA (NVENC)",
    "amf": "AMD (AMF)",
    "videotoolbox": "Apple VideoToolbox",
    "cpu": "Software (CPU)",
}

VIDEO_CODEC_LABELS: dict[str, str] = {
    "h264": "H.264 (AVC)",
    "h265": "H.265 (HEVC)",
    "av1": "AV1",
}

CODEC_BACKEND_MAP: dict[str, dict[str, tuple[str, ...]]] = {
    "h264": {
        "qsv": ("h264_qsv",),
        "nvenc": ("h264_nvenc",),
        "amf": ("h264_amf",),
        "videotoolbox": ("h264_videotoolbox",),
        "cpu": ("libx264",),
    },
    "h265": {
        "qsv": ("hevc_qsv",),
        "nvenc": ("hevc_nvenc",),
        "amf": ("hevc_amf",),
        "videotoolbox": ("hevc_videotoolbox",),
        "cpu": ("libx265",),
    },
    "av1": {
        "qsv": ("av1_qsv",),
        "nvenc": ("av1_nvenc",),
        "amf": ("av1_amf",),
        "videotoolbox": (),
        "cpu": ("libsvtav1", "libaom-av1"),
    },
}

AUDIO_CHANNEL_LABELS: dict[str, str] = {
    "mono_left": "Mono Left",
    "mono_right": "Mono Right",
    "stereo": "Standard Stereo",
    "reverse_stereo": "Reverse Stereo",
    "delete": "Delete Sound",
}

AUDIO_CODEC_LABELS: dict[str, str] = {
    "aac": "AAC",
    "pcm": "PCM (Uncompressed)",
    "flac": "FLAC (Lossless)",
    "libopus": "Opus",
    "libmp3lame": "MP3",
}

PHOTO_MODE_META: dict[str, tuple[str | None, str]] = {
    "skip": (None, "Skip"),
    "jpeg_low": ("7", "JPEG Low"),
    "jpeg_standard": ("4", "JPEG Standard"),
    "jxl_lossless": (None, "JPEG XL Lossless"),
    "jxl_lossy": (None, "JPEG XL Lossy"),
}

RAW_MODE_META: dict[str, tuple[bool, bool, str]] = {
    "skip": (False, False, "Skip"),
    "keep": (True, False, "Lossy DNG (Keep Original)"),
    "delete": (True, True, "Lossy DNG (Delete Original)"),
}


@dataclass
class StepTiming:
    """Per-step execution timing, item count, and active backend/encoder summary."""

    step: str
    label: str
    elapsed: float = 0.0
    items: int = 0
    backends: list[str] = field(default_factory=list)

    def add(self, elapsed: float, items: int, backend: str = "") -> None:
        self.elapsed += max(0.0, elapsed)
        self.items += max(0, items)
        if backend and backend not in {"none", "skip"} and backend not in self.backends:
            self.backends.append(backend)


@dataclass
class SystemProfile:
    """Auto-detected hardware, OS, and video codec capabilities."""

    os_name: str = "Unknown OS"
    arch: str = "unknown"
    cpu_model: str = "Unknown CPU"
    cpu_cores: int = 1
    cpu_threads: int = 1
    ram_gb: float | None = None
    gpus: tuple[str, ...] = ()
    detected_backend: str = "cpu"
    hw_priority: tuple[str, ...] = ("cpu",)
    codec_support: dict[str, str] = field(default_factory=dict)
    performance_tier: str = "Standard"
    probed: bool = False


@dataclass
class RequirementItem:
    """Single tool/runtime requirement check result."""

    name: str
    required: bool
    status: str  # "green", "yellow", or "red"
    detail: str
    unavailable_reason: str = ""


@dataclass
class SystemRequirementsReport:
    """Aggregated system requirements check result across core and optional tools."""

    overall_status: str  # "green", "yellow", "red", or "white" (skipped)
    headline: str
    items: tuple[RequirementItem, ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass
class BenchmarkPrediction:
    """Heuristic prediction or measured FFmpeg benchmark score."""

    color: str  # "white", "yellow", "green", or "blue"
    message: str
    source: str = "Prediction"  # "Prediction" or "Live Benchmark"
    measured_encoder: str = ""
    measured_fps: float | None = None
    measured_speed_x: float | None = None
    error: str = ""


@dataclass
class StorageDriveEstimate:
    """Expected output size and peak space requirement for a single storage drive/volume."""

    device_label: str
    drive_anchor: Path
    free_bytes: int | None
    source_bytes: int
    estimated_output_bytes: int
    peak_extra_bytes: int
    mov_count: int = 0
    jpg_count: int = 0
    raw_count: int = 0
    warning_level: str = "ok"  # "ok", "tight", "low", or "unknown"


@dataclass
class FolderStats:
    """Single-pass media counts and byte totals for a directory."""

    jpg: int = 0
    png: int = 0
    jxl: int = 0
    raw: int = 0
    compressible_raw: int = 0
    mov: int = 0
    mp4: int = 0
    total: int = 0
    total_bytes: int = 0

    def add(self, other: "FolderStats") -> None:
        self.jpg += other.jpg
        self.png += other.png
        self.jxl += other.jxl
        self.raw += other.raw
        self.compressible_raw += other.compressible_raw
        self.mov += other.mov
        self.mp4 += other.mp4
        self.total += other.total
        self.total_bytes += other.total_bytes


@dataclass
class AppSettings:
    """Validated startup settings loaded from the in-file configuration constants."""

    vcodec_backend: str
    vcodec_explicit: str | None
    video_codec: str
    checkpoint_mode: str
    progress_metrics: tuple[str, ...]
    integrity_check: bool
    always_save_log: bool
    auto_detect: bool = True
    smart_storage_sense: bool = False
    video_faststart: bool = False
    delete_orig_mov: bool = False
    cpu_load_limit: int = 100
    gpu_load_limit: int = 100
    max_workers: int = 0
    default_steps: tuple[str, ...] = STEP_KEYS
    default_photo_mode: str = "skip"
    default_jxl_delete: bool = True
    default_video_rate_mode: str = "bitrate"
    default_video_bitrate: str = "6M"
    default_video_crf: int = 23
    default_audio_channel: str = "mono_left"
    default_audio_codec: str = "aac"
    default_audio_bitrate: str = "192k"
    default_pcm_bits: int = 16
    default_raw_mode: str = "skip"
    default_rename_profile: str = "none"
    default_event_name: str = ""
    warnings: tuple[str, ...] = ()


@dataclass
class Config:
    """Runtime execution configuration for a pipeline session."""

    target_dir: Path = Path(".")
    target_dirs: tuple[Path, ...] = field(default_factory=lambda: (Path("."),))
    run_steps: tuple[str, ...] = STEP_KEYS
    photo_mode: str = "skip"
    jpeg_q: str | None = None
    photo_label: str = "Skip"
    jxl_delete_original: bool = True
    cjxl_path: Path | None = None
    video_codec_family: str = "h264"
    video_rate_mode: str = "bitrate"
    video_bitrate: str = "6M"
    video_crf: int = 23
    video_quality: str = "Standard"
    video_faststart: bool = False
    delete_orig_mov: bool = False
    vcodec: str = "libx264"
    vcodec_fallback: bool = False
    vcodec_fallback_note: str = ""
    audio_channel_mode: str = "mono_left"
    audio_codec: str = "aac"
    audio_bitrate: str = "192k"
    pcm_bit_depth: int = 16
    raw_compress: bool = False
    raw_delete_original: bool = False
    dng_converter: Path | None = None
    rename_profile: str = "none"
    event_name: str | None = None
    checkpoint_mode: str = "speed"
    progress_metrics: tuple[str, ...] = ()
    integrity_check: bool = True
    always_save_log: bool = False
    auto_detect: bool = True
    smart_storage_sense: bool = False
    cpu_load_limit: int = 100
    gpu_load_limit: int = 100
    max_workers: int = 0
    detected_cpu_threads: int = 1
    detected_ram_gb: float | None = None
    system_summary: str = ""
    storage_summary: str = ""
    has_ffmpeg: bool = True
    has_exiftool: bool = True


# ==================================================
# SYSTEM TELEMETRY (CPU / GPU) & PLATFORM AUTO-DETECTION
# ==================================================

# Allow nvidia-smi discovery on Windows, Linux, and WSL systems
_NVIDIA_SMI = shutil.which("nvidia-smi")
_ENCODER_PROBE_CACHE: dict[str, bool] = {}
_FFMPEG_ENCODERS_CACHE: set[str] | None = None

# Session-level caches for optional tool filesystem scans (invalidated only on manual refresh)
_CJXL_CACHE_VALID = False
_CJXL_PATH_CACHE: Path | None = None
_DNG_CACHE_VALID = False
_DNG_PATH_CACHE: Path | None = None

# Cached absolute tool paths to avoid repeated PATH lookups on every media file
FFMPEG_BIN: str | None = None
FFPROBE_BIN: str | None = None
EXIFTOOL_BIN: str | None = None


def invalidate_tool_caches() -> None:
    """Clear cached optional tool paths and FFmpeg encoder probes (used on manual refresh)."""
    global _FFMPEG_ENCODERS_CACHE
    global _CJXL_CACHE_VALID, _CJXL_PATH_CACHE
    global _DNG_CACHE_VALID, _DNG_PATH_CACHE
    _FFMPEG_ENCODERS_CACHE = None
    _ENCODER_PROBE_CACHE.clear()
    _CJXL_CACHE_VALID = False
    _CJXL_PATH_CACHE = None
    _DNG_CACHE_VALID = False
    _DNG_PATH_CACHE = None


def refresh_tool_bins() -> tuple[str | None, str | None, str | None]:
    """Resolve and cache absolute paths for ffmpeg, ffprobe, and exiftool."""
    global FFMPEG_BIN, FFPROBE_BIN, EXIFTOOL_BIN
    _sync_process_path_from_registry()
    FFMPEG_BIN = shutil.which("ffmpeg")
    FFPROBE_BIN = shutil.which("ffprobe")
    EXIFTOOL_BIN = shutil.which("exiftool")
    return FFMPEG_BIN, FFPROBE_BIN, EXIFTOOL_BIN


_ANSI_ENABLED: bool | None = None
_ANSI_CODES: dict[str, str] = {
    "reset": "\033[0m",
    "red": "\033[91m",
    "green": "\033[92m",
    "yellow": "\033[93m",
    "blue": "\033[94m",
    "white": "\033[97m",
}


def _enable_ansi_colors() -> bool:
    """Enable ANSI color escape sequences on supported terminals (including Windows VT mode)."""
    global _ANSI_ENABLED
    if _ANSI_ENABLED is not None:
        return _ANSI_ENABLED
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        _ANSI_ENABLED = False
        return False
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
            if handle in (0, -1):
                _ANSI_ENABLED = False
                return False
            mode = ctypes.c_uint32(0)
            if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                _ANSI_ENABLED = False
                return False
            enable_vt = 0x0004  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            if not (mode.value & enable_vt):
                if not kernel32.SetConsoleMode(handle, mode.value | enable_vt):
                    _ANSI_ENABLED = False
                    return False
        except (AttributeError, OSError):
            _ANSI_ENABLED = False
            return False
    _ANSI_ENABLED = True
    return True


def colorize(text: str, color: str) -> str:
    """Apply ANSI color codes when supported; otherwise return plain text."""
    if not _enable_ansi_colors():
        return text
    code = _ANSI_CODES.get(color.lower(), "")
    if not code:
        return text
    return f"{code}{text}{_ANSI_CODES['reset']}"


def color_badge(color: str, label: str | None = None) -> str:
    """Return a colored status badge such as [GREEN] or [BLUE]."""
    text = (label or color).upper()
    return colorize(f"[{text}]", color)


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


class _SYSTEM_LOGICAL_PROCESSOR_INFORMATION_UNION(ctypes.Union):
    _fields_ = [("Reserved", ctypes.c_uint64 * 2)]


class _SYSTEM_LOGICAL_PROCESSOR_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("ProcessorMask", ctypes.c_size_t),
        ("Relationship", ctypes.c_int),
        ("Data", _SYSTEM_LOGICAL_PROCESSOR_INFORMATION_UNION),
    ]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def _filetime_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def read_cpu_times() -> tuple[int, int] | None:
    """Read cumulative CPU (idle, total) ticks on Windows or Linux."""
    if os.name == "nt":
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

    proc_stat = Path("/proc/stat")
    if proc_stat.is_file():
        try:
            first_line = proc_stat.read_text(encoding="utf-8").splitlines()[0]
            parts = first_line.split()
            if parts[0] == "cpu" and len(parts) >= 5:
                nums = [int(x) for x in parts[1:]]
                idle_val = nums[3] + (nums[4] if len(nums) > 4 else 0)
                return idle_val, sum(nums)
        except (OSError, ValueError, IndexError):
            return None
    return None


def query_gpu_percent() -> float | None:
    """Best-effort GPU utilization query via nvidia-smi."""
    if not _NVIDIA_SMI:
        return None
    try:
        res = subprocess.run(
            [_NVIDIA_SMI, "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=1.0,
        )
        if res.returncode == 0:
            vals = [float(line.strip()) for line in res.stdout.splitlines() if line.strip()]
            if vals:
                return max(vals)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _detect_cpu_model() -> str:
    """Detect human-readable CPU brand string using OS-native interfaces."""
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if isinstance(val, str) and val.strip():
                    return re.sub(r"\s+", " ", val.strip())
        except OSError:
            pass
    elif sys.platform == "darwin":
        try:
            res = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.is_file():
            try:
                for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.lower().startswith(("model name", "hardware")):
                        parts = line.split(":", 1)
                        if len(parts) == 2 and parts[1].strip():
                            return parts[1].strip()
            except OSError:
                pass
    proc = platform.processor().strip()
    return proc if proc else "Unknown CPU"


def _detect_physical_cores(logical_threads: int) -> int:
    """Detect physical CPU core count; fall back cleanly to logical thread count."""
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            buf_len = ctypes.c_uint32(0)
            kernel32.GetLogicalProcessorInformation(None, ctypes.byref(buf_len))
            item_size = ctypes.sizeof(_SYSTEM_LOGICAL_PROCESSOR_INFORMATION)
            if buf_len.value > 0 and buf_len.value % item_size == 0:
                count = buf_len.value // item_size
                buf = (_SYSTEM_LOGICAL_PROCESSOR_INFORMATION * count)()
                if kernel32.GetLogicalProcessorInformation(buf, ctypes.byref(buf_len)):
                    # Relationship == 0 corresponds to RelationProcessorCore
                    cores = sum(1 for entry in buf if entry.Relationship == 0)
                    if cores > 0:
                        return cores
        except (AttributeError, OSError, ValueError):
            pass
    elif sys.platform == "darwin":
        try:
            res = subprocess.run(
                ["sysctl", "-n", "hw.physicalcpu"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode == 0 and res.stdout.strip().isdigit():
                val = int(res.stdout.strip())
                if val > 0:
                    return val
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    else:
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.is_file():
            try:
                core_pairs: set[tuple[str, str]] = set()
                phys_id = "0"
                for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    low = line.lower()
                    if low.startswith("physical id") and ":" in line:
                        phys_id = line.split(":", 1)[1].strip()
                    elif low.startswith("core id") and ":" in line:
                        core_pairs.add((phys_id, line.split(":", 1)[1].strip()))
                if core_pairs:
                    return len(core_pairs)
            except OSError:
                pass
    return max(1, logical_threads)


def _detect_ram_gb() -> float | None:
    """Detect total installed system RAM in gigabytes."""
    if os.name == "nt":
        try:
            mem = _MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                return round(mem.ullTotalPhys / (1024**3), 1)
        except (AttributeError, OSError):
            pass
    elif sys.platform == "darwin":
        try:
            res = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode == 0 and res.stdout.strip().isdigit():
                return round(int(res.stdout.strip()) / (1024**3), 1)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    else:
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            try:
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        return round(kb / (1024**2), 1)
            except (OSError, ValueError, IndexError):
                pass
    return None


def _detect_available_ram_gb() -> float | None:
    """Detect currently available system RAM in gigabytes (Windows / Linux)."""
    if os.name == "nt":
        try:
            mem = _MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
                return round(mem.ullAvailPhys / (1024**3), 2)
        except (AttributeError, OSError):
            pass
    elif sys.platform != "darwin":
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            try:
                mem_free_kb: int | None = None
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("MemAvailable:"):
                        return round(int(line.split()[1]) / (1024**2), 2)
                    if line.startswith("MemFree:"):
                        mem_free_kb = int(line.split()[1])
                if mem_free_kb is not None:
                    return round(mem_free_kb / (1024**2), 2)
            except (OSError, ValueError, IndexError):
                pass
    return None


def _detect_gpus() -> tuple[str, ...]:
    """Detect installed GPUs quickly with zero external dependencies."""
    detected: list[str] = []
    seen_lower: set[str] = set()

    def _add_gpu(name: str) -> None:
        cleaned = re.sub(r"\s+", " ", name.strip())
        if cleaned and cleaned.casefold() not in seen_lower:
            seen_lower.add(cleaned.casefold())
            detected.append(cleaned)

    # 1. NVIDIA query via nvidia-smi (fast, works across Windows/Linux)
    if _NVIDIA_SMI:
        try:
            res = subprocess.run(
                [_NVIDIA_SMI, "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    _add_gpu(line)
        except (OSError, subprocess.SubprocessError):
            pass

    # 2. OS-native fallback queries for Intel / AMD / Apple GPUs
    if os.name == "nt":
        found_win_gpu = False
        powershell_bin = shutil.which("powershell") or shutil.which("pwsh")
        if powershell_bin:
            try:
                res = subprocess.run(
                    [
                        powershell_bin,
                        "-NoProfile",
                        "-Command",
                        "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
                    ],
                    capture_output=True,
                    text=True,
                    errors="ignore",
                    timeout=3.0,
                )
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        if line.strip():
                            _add_gpu(line)
                            found_win_gpu = True
            except (OSError, subprocess.SubprocessError):
                pass
        if not found_win_gpu and shutil.which("wmic"):
            try:
                res = subprocess.run(
                    ["wmic", "path", "win32_VideoController", "get", "name"],
                    capture_output=True,
                    text=True,
                    errors="ignore",
                    timeout=2.5,
                )
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        cleaned = line.strip()
                        if cleaned and cleaned.casefold() != "name":
                            _add_gpu(cleaned)
            except (OSError, subprocess.SubprocessError):
                pass
    elif sys.platform == "darwin":
        if shutil.which("system_profiler"):
            try:
                res = subprocess.run(
                    ["system_profiler", "SPDisplaysDataType"],
                    capture_output=True,
                    text=True,
                    errors="ignore",
                    timeout=3.0,
                )
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        if "Chipset Model:" in line:
                            _add_gpu(line.split(":", 1)[1])
            except (OSError, subprocess.SubprocessError):
                pass
    else:
        lspci_bin = shutil.which("lspci")
        if lspci_bin:
            try:
                res = subprocess.run(
                    [lspci_bin],
                    capture_output=True,
                    text=True,
                    errors="ignore",
                    timeout=2.5,
                )
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        if any(
                            tag in line
                            for tag in ("VGA compatible controller:", "3D controller:", "Display controller:")
                        ):
                            parts = line.split(":", 2)
                            _add_gpu(parts[2] if len(parts) >= 3 else line)
            except (OSError, subprocess.SubprocessError):
                pass

    return tuple(detected)


def _iter_path_entries() -> list[str]:
    """Collect cleaned PATH entries from the process environment and (on Windows) live Registry."""
    raw_sources: list[str] = [os.environ.get("PATH", "")]
    if os.name == "nt":
        try:
            import winreg

            reg_locations = (
                (winreg.HKEY_CURRENT_USER, r"Environment"),
                (
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
                ),
            )
            for hive, subkey in reg_locations:
                try:
                    with winreg.OpenKey(hive, subkey) as key:
                        val, _ = winreg.QueryValueEx(key, "Path")
                        if isinstance(val, str) and val:
                            raw_sources.append(val)
                except OSError:
                    continue
        except ImportError:
            pass

    entries: list[str] = []
    seen: set[str] = set()
    for raw_path in raw_sources:
        for chunk in raw_path.split(os.pathsep):
            cleaned = chunk.strip().strip('"').strip("'").strip()
            if not cleaned:
                continue
            expanded = os.path.expandvars(cleaned)
            norm = os.path.normcase(os.path.normpath(expanded))
            if norm not in seen:
                seen.add(norm)
                entries.append(expanded)
    return entries


def _sync_process_path_from_registry() -> None:
    """Append newly added or unquoted Windows User/System PATH directories into os.environ['PATH']."""
    if os.name != "nt":
        return
    current_raw = os.environ.get("PATH", "")
    existing: set[str] = set()
    for chunk in current_raw.split(os.pathsep):
        stripped = chunk.strip()
        # Treat quoted entries as missing so an unquoted copy is appended for shutil.which().
        if stripped and not (stripped.startswith(('"', "'")) or stripped.endswith(('"', "'"))):
            existing.add(os.path.normcase(os.path.normpath(os.path.expandvars(stripped))))

    added: list[str] = []
    for entry in _iter_path_entries():
        candidate = Path(entry)
        try:
            target_dir = candidate.parent if candidate.is_file() else candidate
            if not target_dir.is_dir():
                continue
        except OSError:
            continue
        norm = os.path.normcase(os.path.normpath(str(target_dir)))
        if norm not in existing:
            existing.add(norm)
            added.append(str(target_dir))

    if added:
        sep = os.pathsep if current_raw and not current_raw.endswith(os.pathsep) else ""
        os.environ["PATH"] = f"{current_raw}{sep}{os.pathsep.join(added)}"


def get_compiled_ffmpeg_encoders() -> set[str]:
    """Query FFmpeg once for compiled video encoders to avoid probing missing ones."""
    global _FFMPEG_ENCODERS_CACHE
    if _FFMPEG_ENCODERS_CACHE is not None:
        return _FFMPEG_ENCODERS_CACHE
    ffmpeg_bin = FFMPEG_BIN or refresh_tool_bins()[0]
    if not ffmpeg_bin:
        return set()
    encoders: set[str] = set()
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            errors="ignore",
            timeout=8.0,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0].startswith("V"):
                    encoders.add(parts[1])
            _FFMPEG_ENCODERS_CACHE = encoders
    except (OSError, subprocess.SubprocessError):
        pass
    return encoders


def _build_hw_priority(gpus: tuple[str, ...]) -> tuple[str, ...]:
    """Rank hardware encoder backends based on detected OS and GPU vendor names."""
    if sys.platform == "darwin":
        return ("videotoolbox", "cpu")

    ordered: list[str] = []
    joined = " ".join(gpus).lower()
    if any(k in joined for k in ("nvidia", "geforce", "rtx", "gtx", "quadro", "tesla")):
        ordered.append("nvenc")
    if any(k in joined for k in ("intel", "uhd", "iris", "arc")):
        ordered.append("qsv")
    if any(k in joined for k in ("amd", "radeon", "rx ")):
        ordered.append("amf")

    for fallback_hw in ("nvenc", "qsv", "amf"):
        if fallback_hw not in ordered:
            ordered.append(fallback_hw)
    ordered.append("cpu")
    return tuple(ordered)


def get_backend_priority(sys_profile: SystemProfile | None = None) -> tuple[str, ...]:
    """Return ordered backends to inspect when VCODEC is set to auto."""
    if sys_profile is not None and sys_profile.hw_priority:
        priority = list(sys_profile.hw_priority)
        if sys_profile.detected_backend in priority:
            priority.remove(sys_profile.detected_backend)
            priority.insert(0, sys_profile.detected_backend)
        if "cpu" not in priority:
            priority.append("cpu")
        return tuple(priority)
    if sys.platform == "darwin":
        return ("videotoolbox", "cpu")
    return ("nvenc", "qsv", "amf", "cpu")


def detect_system_profile(enabled: bool = True, has_ffmpeg: bool | None = None) -> SystemProfile:
    """Detect OS, CPU cores/threads, RAM, GPU(s), and best available video encoders."""
    os_name = platform.system() or os.name
    arch = platform.machine() or "unknown"
    logical_threads = os.cpu_count() or 1

    if not enabled:
        return SystemProfile(
            os_name=os_name,
            arch=arch,
            cpu_model="Auto-Detect Disabled",
            cpu_cores=logical_threads,
            cpu_threads=logical_threads,
            ram_gb=None,
            gpus=(),
            detected_backend="cpu",
            hw_priority=("videotoolbox", "cpu") if sys.platform == "darwin" else ("nvenc", "qsv", "amf", "cpu"),
            codec_support={},
            performance_tier="Manual",
            probed=False,
        )

    ffmpeg_ok = (shutil.which("ffmpeg") is not None) if has_ffmpeg is None else has_ffmpeg
    cpu_model = _detect_cpu_model()
    physical_cores = _detect_physical_cores(logical_threads)
    ram_gb = _detect_ram_gb()
    gpus = _detect_gpus()
    hw_priority = _build_hw_priority(gpus)

    detected_backend = "cpu"
    codec_support: dict[str, str] = {}
    if ffmpeg_ok:
        # Select the best hardware backend that works for H.264 (or any codec family)
        for backend in hw_priority:
            if backend == "cpu":
                continue
            for fam in ("h264", "h265", "av1"):
                if any(probe_encoder(enc) for enc in CODEC_BACKEND_MAP[fam].get(backend, ())):
                    detected_backend = backend
                    break
            if detected_backend != "cpu":
                break

        for fam in ("h264", "h265", "av1"):
            ok, label = check_codec_family_support(detected_backend, fam)
            if ok:
                codec_support[fam] = label

    if logical_threads >= 12 or (
        logical_threads >= 8 and detected_backend != "cpu" and (ram_gb is None or ram_gb >= 16.0)
    ):
        tier = "High"
    elif logical_threads >= 4:
        tier = "Standard"
    else:
        tier = "Compatibility"

    return SystemProfile(
        os_name=os_name,
        arch=arch,
        cpu_model=cpu_model,
        cpu_cores=physical_cores,
        cpu_threads=logical_threads,
        ram_gb=ram_gb,
        gpus=gpus,
        detected_backend=detected_backend,
        hw_priority=hw_priority,
        codec_support=codec_support,
        performance_tier=tier,
        probed=True,
    )


def format_system_banner(profile: SystemProfile, has_ffmpeg: bool) -> tuple[str, str]:
    """Format concise 2-line system detection summary for menus and logs."""
    if not profile.probed:
        return (
            f"System:         Auto-Detect OFF | {profile.os_name} ({profile.arch}) | {profile.cpu_threads} thread(s)",
            f"Hardware Probe: Skipped (FFmpeg: {'found' if has_ffmpeg else 'missing'})",
        )

    ram_part = f" | {profile.ram_gb:.1f} GB RAM" if profile.ram_gb is not None else ""
    line1 = (
        f"System:         {profile.os_name} ({profile.arch}) | "
        f"{profile.cpu_cores}C/{profile.cpu_threads}T{ram_part} | Tier: {profile.performance_tier}"
    )

    gpu_part = profile.gpus[0] if profile.gpus else "None / Unknown"
    if len(profile.gpus) > 1:
        gpu_part += f" (+{len(profile.gpus) - 1} more)"

    if not has_ffmpeg:
        best_part = "Best: Unavailable (ffmpeg not found)"
    else:
        short_be = {
            "nvenc": "NVENC",
            "qsv": "QSV",
            "amf": "AMF",
            "videotoolbox": "VideoToolbox",
            "cpu": "CPU",
        }.get(profile.detected_backend, profile.detected_backend.upper())
        sup_list = [VIDEO_CODEC_LABELS[k].split(" ")[0] for k in ("h264", "h265", "av1") if k in profile.codec_support]
        sup_text = f" [{', '.join(sup_list)}]" if sup_list else ""
        best_part = f"Best: {short_be}{sup_text}"

    line2 = f"Detected GPU:   {gpu_part} | {best_part}"
    return line1, line2


def format_load_limits_label(cpu_limit: int, gpu_limit: int, max_workers: int) -> str:
    """Human-readable summary for CPU/GPU load limits and worker count cap."""
    worker_text = "Auto/Max" if max_workers == 0 else str(max_workers)
    return f"CPU {cpu_limit}% | GPU {gpu_limit}% | Workers: {worker_text}"


# ==================================================
# SYSTEM REQUIREMENTS CHECK & BENCHMARK PREDICTIONS
# ==================================================


def _detect_ffmpeg_version() -> str | None:
    """Return concise FFmpeg version string when available."""
    ffmpeg_bin = FFMPEG_BIN or shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-version"],
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if res.returncode == 0 and res.stdout.strip():
            first_line = res.stdout.splitlines()[0].strip()
            match = re.search(r"ffmpeg version\s+(\S+)", first_line, re.IGNORECASE)
            return match.group(1) if match else first_line[:40]
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _detect_exiftool_version() -> str | None:
    """Return ExifTool version string when available."""
    exiftool_bin = EXIFTOOL_BIN or shutil.which("exiftool")
    if not exiftool_bin:
        return None
    try:
        res = subprocess.run(
            [exiftool_bin, "-ver"],
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _build_deferred_requirements_report() -> SystemRequirementsReport:
    """Placeholder status used when AUTO_DETECT='off' to skip eager startup tool/version probing."""
    return SystemRequirementsReport(
        overall_status="white",
        headline="Startup check skipped (AUTO_DETECT = off; press R to check)",
        items=(),
        limitations=(),
    )


def evaluate_system_requirements(
    sys_profile: SystemProfile,
    has_ffmpeg: bool,
    has_exiftool: bool,
    force_refresh: bool = False,
) -> tuple[SystemRequirementsReport, Path | None, Path | None]:
    """Check Python, FFmpeg, FFmpeg libjxl, ExifTool, Adobe DNG Converter, and cjxl.

    Returns (report, cjxl_path, dng_path) so callers reuse resolved paths without rescanning.
    """
    del sys_profile  # Reserved for future platform-specific checks
    items: list[RequirementItem] = []
    # Resolve optional binaries once (cached at module level unless force_refresh=True).
    cjxl_path = find_cjxl(force_refresh=force_refresh)
    dng_path = find_dng_converter(force_refresh=force_refresh)

    # 1. Python runtime (required)
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 10):
        items.append(
            RequirementItem(
                name="Python Runtime",
                required=True,
                status="green",
                detail=f"Python {py_ver}",
            )
        )
    else:
        items.append(
            RequirementItem(
                name="Python Runtime",
                required=True,
                status="red",
                detail=f"Python {py_ver} (requires 3.10+)",
                unavailable_reason="Modern type syntax and runtime features require Python 3.10 or newer.",
            )
        )

    # 2. FFmpeg (required core media engine)
    if has_ffmpeg:
        ff_ver = _detect_ffmpeg_version()
        items.append(
            RequirementItem(
                name="FFmpeg",
                required=True,
                status="green",
                detail=f"Installed ({ff_ver})" if ff_ver else "Installed (found in PATH)",
            )
        )
    else:
        items.append(
            RequirementItem(
                name="FFmpeg",
                required=True,
                status="red",
                detail="Not found in PATH",
                unavailable_reason="Video conversion and JPEG compression require FFmpeg to be installed and available in PATH.",
            )
        )

    # 3. FFmpeg libjxl encoder (optional; cjxl is preferred when installed)
    if has_ffmpeg:
        compiled = get_compiled_ffmpeg_encoders()
        if "libjxl" in compiled:
            detail = (
                "Available (cjxl preferred for JPEG XL)"
                if cjxl_path is not None
                else "Available (lossy JPEG XL supported)"
            )
            items.append(
                RequirementItem(
                    name="FFmpeg libjxl Encoder",
                    required=False,
                    status="green",
                    detail=detail,
                )
            )
        elif cjxl_path is not None:
            items.append(
                RequirementItem(
                    name="FFmpeg libjxl Encoder",
                    required=False,
                    status="green",
                    detail="Using cjxl (preferred for lossy JPEG XL)",
                )
            )
        else:
            items.append(
                RequirementItem(
                    name="FFmpeg libjxl Encoder",
                    required=False,
                    status="yellow",
                    detail="Not compiled into current FFmpeg build",
                    unavailable_reason="JPEG XL Lossy conversion is unavailable because neither FFmpeg libjxl nor cjxl was found.",
                )
            )
    elif cjxl_path is not None:
        items.append(
            RequirementItem(
                name="FFmpeg libjxl Encoder",
                required=False,
                status="green",
                detail="Using cjxl (preferred for lossy JPEG XL)",
            )
        )
    else:
        items.append(
            RequirementItem(
                name="FFmpeg libjxl Encoder",
                required=False,
                status="yellow",
                detail="Cannot check (FFmpeg missing)",
                unavailable_reason="JPEG XL Lossy conversion is unavailable until FFmpeg with libjxl or cjxl is installed.",
            )
        )

    # 4. ExifTool (recommended / optional with fallback)
    if has_exiftool:
        ex_ver = _detect_exiftool_version()
        items.append(
            RequirementItem(
                name="ExifTool",
                required=False,
                status="green",
                detail=f"Installed (v{ex_ver})" if ex_ver else "Installed (found in PATH)",
            )
        )
    else:
        items.append(
            RequirementItem(
                name="ExifTool",
                required=False,
                status="yellow",
                detail="Not found in PATH",
                unavailable_reason="EXIF metadata preservation and EXIF capture-date sorting are unavailable (falls back to file timestamps).",
            )
        )

    # 5. Adobe DNG Converter (optional)
    if dng_path is not None:
        items.append(
            RequirementItem(
                name="Adobe DNG Converter",
                required=False,
                status="green",
                detail=f"Installed ({dng_path.name})",
            )
        )
    else:
        items.append(
            RequirementItem(
                name="Adobe DNG Converter",
                required=False,
                status="yellow",
                detail="Not installed",
                unavailable_reason="RAW to Lossy DNG compression is unavailable because Adobe DNG Converter was not found.",
            )
        )

    # 6. libjxl / cjxl (optional)
    if cjxl_path is not None:
        items.append(
            RequirementItem(
                name="libjxl (cjxl)",
                required=False,
                status="green",
                detail=f"Installed ({cjxl_path})",
            )
        )
    else:
        items.append(
            RequirementItem(
                name="libjxl (cjxl)",
                required=False,
                status="yellow",
                detail="Not found",
                unavailable_reason="JPEG XL Lossless transcoding is unavailable because cjxl was not found in PATH or standard folders.",
            )
        )

    has_red = any(item.status == "red" for item in items)
    limitations = tuple(
        f"{item.name}: {item.unavailable_reason}"
        for item in items
        if item.status in {"yellow", "red"} and item.unavailable_reason
    )

    if has_red:
        overall = "red"
        headline = "System did NOT meet the requirements"
    elif any(item.status == "yellow" for item in items):
        overall = "yellow"
        headline = "System meets the requirements with limitation"
    else:
        overall = "green"
        headline = "System meets the requirements successfully"

    report = SystemRequirementsReport(
        overall_status=overall,
        headline=headline,
        items=tuple(items),
        limitations=limitations,
    )
    return report, cjxl_path, dng_path


def predict_benchmark_score(sys_profile: SystemProfile, has_ffmpeg: bool) -> BenchmarkPrediction:
    """Predict conversion performance tier from auto-detected hardware specs."""
    if not sys_profile.probed or not has_ffmpeg:
        reason = "Auto-Detect is off" if not sys_profile.probed else "FFmpeg is not installed"
        return BenchmarkPrediction(
            color="white",
            message="Unknown",
            source="Prediction",
            error=reason,
        )

    has_hw = sys_profile.detected_backend != "cpu"
    threads = max(1, sys_profile.cpu_threads)
    ram_gb = sys_profile.ram_gb

    if (has_hw and threads >= 6 and (ram_gb is None or ram_gb >= 8.0)) or (
        threads >= 12 and (ram_gb is None or ram_gb >= 16.0)
    ):
        return BenchmarkPrediction(
            color="blue",
            message="System can do fast converting",
            source="Prediction",
        )

    if has_hw or (threads >= 4 and (ram_gb is None or ram_gb >= 8.0)):
        return BenchmarkPrediction(
            color="green",
            message="System will work fine",
            source="Prediction",
        )

    return BenchmarkPrediction(
        color="yellow",
        message="System may lag when converting",
        source="Prediction",
    )


def run_ffmpeg_benchmark(
    settings: AppSettings,
    sys_profile: SystemProfile,
    has_ffmpeg: bool,
) -> BenchmarkPrediction:
    """Run a quick synthetic 2-second 720p FFmpeg encode to measure real-world speed."""
    if not has_ffmpeg:
        return BenchmarkPrediction(
            color="white",
            message="Unknown",
            source="Live Benchmark",
            error="FFmpeg not found in PATH",
        )

    encoder, _, _ = resolve_video_encoder(
        settings.vcodec_backend,
        settings.video_codec,
        settings.vcodec_explicit,
        sys_profile=sys_profile,
    )
    clip_seconds = 2.0
    fps_target = 30.0
    total_frames = clip_seconds * fps_target
    rate_flags = build_video_rate_flags(encoder, "bitrate", "6M", 23)
    extra_flags = build_video_codec_extra_flags(encoder)
    ffmpeg_bin = FFMPEG_BIN or shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return BenchmarkPrediction(
            color="white",
            message="Unknown",
            source="Live Benchmark",
            error="FFmpeg not found in PATH",
        )

    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size=1280x720:rate={int(fps_target)}:duration={clip_seconds}",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        encoder,
        *rate_flags,
        *extra_flags,
        "-f",
        "null",
        "-",
    ]

    t_start = time.monotonic()
    try:
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=20.0)
    except subprocess.TimeoutExpired:
        return BenchmarkPrediction(
            color="yellow",
            message="System may lag when converting",
            source="Live Benchmark",
            measured_encoder=encoder,
            error="Benchmark exceeded 20s timeout",
        )
    except Exception as exc:
        return BenchmarkPrediction(
            color="white",
            message="Unknown",
            source="Live Benchmark",
            measured_encoder=encoder,
            error=str(exc),
        )

    elapsed = max(time.monotonic() - t_start, 1e-4)
    if res.returncode != 0:
        err_lines = res.stderr.decode("utf-8", errors="ignore").strip().splitlines()
        detail = err_lines[-1][:120] if err_lines else "Benchmark encode failed"
        return BenchmarkPrediction(
            color="white",
            message="Unknown",
            source="Live Benchmark",
            measured_encoder=encoder,
            error=detail,
        )

    speed_x = clip_seconds / elapsed
    measured_fps = total_frames / elapsed
    if speed_x >= 2.5:
        color = "blue"
        message = "System can do fast converting"
    elif speed_x >= 0.9:
        color = "green"
        message = "System will work fine"
    else:
        color = "yellow"
        message = "System may lag when converting"

    return BenchmarkPrediction(
        color=color,
        message=message,
        source="Live Benchmark",
        measured_encoder=encoder,
        measured_fps=measured_fps,
        measured_speed_x=speed_x,
    )


def format_compact_system_status(
    req_report: SystemRequirementsReport,
    bench_pred: BenchmarkPrediction,
) -> str:
    """Compact colored badges for requirements status and performance score."""
    req_text = {
        "green": "Ready",
        "yellow": "Limited",
        "red": "Missing Req",
        "white": "Skipped",
    }.get(req_report.overall_status, "Unknown")
    req_badge = color_badge(req_report.overall_status, req_text)
    score_badge = color_badge(bench_pred.color, bench_pred.color.upper())
    return f"{req_badge} / {score_badge}"


def subpage_system_requirements(
    settings: AppSettings,
    sys_profile: SystemProfile,
    has_ffmpeg: bool,
    has_exiftool: bool,
    req_report: SystemRequirementsReport | None = None,
    bench_pred: BenchmarkPrediction | None = None,
) -> tuple[SystemProfile, bool, bool, SystemRequirementsReport, BenchmarkPrediction]:
    """Interactive System Requirements Check & Benchmark Predictions sub-page."""
    cur_profile = sys_profile
    cur_ffmpeg = has_ffmpeg
    cur_exiftool = has_exiftool
    # Run the check on demand if startup probing was deferred (AUTO_DETECT = "off").
    if req_report is None or not req_report.items:
        cur_report, _, _ = evaluate_system_requirements(cur_profile, cur_ffmpeg, cur_exiftool)
    else:
        cur_report = req_report
    cur_bench = bench_pred or predict_benchmark_score(cur_profile, cur_ffmpeg)
    status_note = ""

    while True:
        clear_screen()
        print_header()
        print("Sub-Page: System Requirements Check & Benchmark Predictions\n")

        # Overall requirements status banner
        print(
            f"Overall Status: {color_badge(cur_report.overall_status)} "
            f"{colorize(cur_report.headline, cur_report.overall_status)}"
        )
        if cur_report.overall_status == "yellow" and cur_report.limitations:
            print(colorize("Limitations:", "yellow"))
            for limitation in cur_report.limitations:
                print(colorize(f"  - {limitation}", "yellow"))
        elif cur_report.overall_status == "red" and cur_report.limitations:
            print(colorize("Missing Requirements:", "red"))
            for limitation in cur_report.limitations:
                print(colorize(f"  - {limitation}", "red"))
        print()

        # Detailed tool checks
        print("Tool & Runtime Checks:")
        for item in cur_report.items:
            tag = "REQ" if item.required else "OPT"
            badge = color_badge(item.status)
            print(f"  {badge:<18} [{tag}] {item.name:<24} {item.detail}")
            if item.status in {"yellow", "red"} and item.unavailable_reason:
                print(f"                     -> {colorize(item.unavailable_reason, item.status)}")
        print()

        # Hardware & Benchmark / Predictions Score
        line1, line2 = format_system_banner(cur_profile, cur_ffmpeg)
        print(line1)
        print(line2)
        print()
        print(f"Benchmark / Predictions Score ({cur_bench.source}):")
        print(f"  {color_badge(cur_bench.color)} {colorize(cur_bench.message, cur_bench.color)}")
        if cur_bench.measured_speed_x is not None and cur_bench.measured_fps is not None:
            enc_desc = VCODEC_LABELS.get(cur_bench.measured_encoder, cur_bench.measured_encoder)
            print(
                f"  Result: {cur_bench.measured_speed_x:.2f}x realtime ({cur_bench.measured_fps:.1f} FPS @ 720p) | {enc_desc}"
            )
        elif cur_bench.error:
            print(f"  Note: {cur_bench.error}")
        print()
        print("Legend:")
        print(
            f"  Requirements: {color_badge('red')} Not met   {color_badge('yellow')} Met w/ limitation   "
            f"{color_badge('green')} All met"
        )
        print(
            f"  Score:        {color_badge('white')} Unknown   {color_badge('yellow')} May lag   "
            f"{color_badge('green')} Works fine   {color_badge('blue')} Fast"
        )
        print()
        if status_note:
            print(f"> {status_note}\n")
            status_note = ""
        print("  B. Run Live FFmpeg Benchmark (2s 720p test encode)")
        print("  R. Re-Detect Hardware & Re-Check Requirements")
        print("  Enter. Back to Main Menu")
        raw = input("Choice [Enter]: ").strip().lower()
        if not raw:
            return cur_profile, cur_ffmpeg, cur_exiftool, cur_report, cur_bench
        if raw == "b":
            print("\nRunning quick FFmpeg benchmark...")
            sys.stdout.flush()
            try:
                cur_bench = run_ffmpeg_benchmark(settings, cur_profile, cur_ffmpeg)
                if cur_bench.error:
                    status_note = f"Benchmark finished with error: {cur_bench.error}"
                else:
                    status_note = "Live FFmpeg benchmark completed."
            except Exception as exc:
                cur_bench = BenchmarkPrediction(
                    color="white",
                    message="Unknown",
                    source="Live Benchmark",
                    error=str(exc),
                )
                status_note = f"Benchmark failed: {exc}"
        elif raw == "r":
            print("\nRe-detecting tools, hardware, and video codecs...")
            sys.stdout.flush()
            try:
                ff_bin, _, ex_bin = refresh_tool_bins()
                invalidate_tool_caches()
                cur_ffmpeg = ff_bin is not None
                cur_exiftool = ex_bin is not None
                cur_profile = detect_system_profile(enabled=True, has_ffmpeg=cur_ffmpeg)
                cur_report, _, _ = evaluate_system_requirements(
                    cur_profile, cur_ffmpeg, cur_exiftool, force_refresh=True
                )
                cur_bench = predict_benchmark_score(cur_profile, cur_ffmpeg)
                status_note = "System check refreshed."
            except Exception as exc:
                status_note = f"System re-check failed: {exc}"
        else:
            status_note = "Enter B to benchmark, R to re-check, or press Enter to return."


def get_cpu_thread_budget(cfg: Config) -> int:
    """Compute allowed CPU threads from detected logical threads and CPU load limit (10-100%)."""
    threads = max(1, cfg.detected_cpu_threads or (os.cpu_count() or 1))
    limit = max(10, min(100, cfg.cpu_load_limit))
    return max(1, math.ceil(threads * (limit / 100.0)))


def compute_photo_workers(cfg: Config, task_count: int, is_cjxl: bool = False) -> tuple[int, int]:
    """Return (worker_count, threads_per_worker) honoring CPU load limit, MAX_WORKERS, and RAM for cjxl."""
    if task_count <= 0:
        return 1, 1
    cpu_budget = get_cpu_thread_budget(cfg)
    allowed = min(cfg.max_workers, cpu_budget) if cfg.max_workers > 0 else cpu_budget
    if is_cjxl:
        avail_ram = _detect_available_ram_gb()
        if avail_ram is None and cfg.detected_ram_gb is not None:
            avail_ram = cfg.detected_ram_gb * 0.5
        if avail_ram is not None:
            # Reserve ~0.75 GB per concurrent cjxl worker to avoid RAM/swap thrashing on large images.
            ram_cap = max(1, int(avail_ram / 0.75))
            allowed = min(allowed, ram_cap)
    workers = max(1, min(allowed, task_count))
    threads_per_worker = max(1, cpu_budget // workers)
    return workers, threads_per_worker


def compute_video_workers(cfg: Config, task_count: int) -> tuple[int, int]:
    """Return (worker_count, cpu_threads_per_worker) honoring CPU/GPU load limits and MAX_WORKERS.

    Returns cpu_threads_per_worker == 0 when single-worker full CPU load should use FFmpeg auto threading.
    """
    if task_count <= 0:
        return 1, 0
    cpu_budget = get_cpu_thread_budget(cfg)
    is_sw = cfg.vcodec.startswith("lib")

    if is_sw:
        allowed = min(cfg.max_workers, cpu_budget) if cfg.max_workers > 0 else 1
        workers = max(1, min(allowed, task_count))
    else:
        base_hw = 3 if cfg.vcodec.endswith("_nvenc") else 2
        if cfg.max_workers > 0:
            allowed = max(1, math.ceil(cfg.max_workers * (cfg.gpu_load_limit / 100.0)))
        else:
            allowed = max(1, math.ceil(base_hw * (cfg.gpu_load_limit / 100.0)))
        workers = max(1, min(allowed, task_count))

    if cfg.cpu_load_limit >= 100 and workers == 1 and cfg.max_workers == 0:
        return workers, 0
    return workers, max(1, cpu_budget // workers)


def _pace_gpu_if_needed(
    cfg: Config,
    encode_seconds: float,
    progress: "ProgressTracker",
    using_hw: bool,
) -> None:
    """Apply responsive duty-cycle pacing or NVIDIA utilization wait when GPU_LOAD_LIMIT < 100."""
    if not using_hw or cfg.gpu_load_limit >= 100 or progress.stopped:
        return
    limit = max(10, min(99, cfg.gpu_load_limit))
    ratio_pause = encode_seconds * (100 - limit) / limit
    if _NVIDIA_SMI is not None:
        max_wait = min(10.0, max(0.5, ratio_pause))
        deadline = time.monotonic() + max_wait
        while time.monotonic() < deadline and not progress.stopped:
            gpu_pct = query_gpu_percent()
            if gpu_pct is None or gpu_pct <= limit:
                break
            progress.stop_event.wait(0.25)
        return
    cooldown = min(10.0, ratio_pause)
    if cooldown > 0.05:
        progress.stop_event.wait(cooldown)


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


class ActiveProcs:
    """Thread-safe registry of active subprocess.Popen handles for instant termination."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: set[subprocess.Popen[bytes]] = set()
        self._terminating = False

    def register(self, proc: subprocess.Popen[bytes]) -> bool:
        """Register a running process; immediately terminate it if stop was already requested."""
        with self._lock:
            if self._terminating:
                try:
                    proc.terminate()
                except OSError:
                    pass
                return False
            self._procs.add(proc)
            return True

    def unregister(self, proc: subprocess.Popen[bytes]) -> None:
        with self._lock:
            self._procs.discard(proc)

    def terminate_all(self) -> None:
        """Immediately terminate all registered subprocesses with zero polling delay."""
        with self._lock:
            self._terminating = True
            procs = list(self._procs)
        for proc in procs:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass


class ProgressTracker:
    """Thread-safe terminal progress bar with speed, ETA, telemetry, step timing, and throttled redraws."""

    def __init__(self, total: int = 0, metrics: set[str] | None = None) -> None:
        self._lock = threading.Lock()
        self.done = 0
        self.total = total
        self.stop_event = threading.Event()
        self.listener_stop = threading.Event()
        self.active_procs = ActiveProcs()
        self._last_len = 0
        self._last_draw_time = 0.0
        self.logs: list[str] = []
        self.succeeded = 0
        self.skipped = 0
        self.errors = 0

        self._metrics = metrics or set()
        self._start_time = time.monotonic()
        self._end_time: float | None = None
        self.step_timings: dict[str, StepTiming] = {}
        self.photo_encoders_used: list[str] = []
        self._bytes_processed = 0
        self._prev_cpu = read_cpu_times() if "cpu" in self._metrics else None
        self._cpu_pct: float | None = None
        self._gpu_pct: float | None = None
        self._telemetry_stop = threading.Event()
        self._telemetry_thread: threading.Thread | None = None

        need_cpu = "cpu" in self._metrics
        need_gpu = "gpu" in self._metrics and _NVIDIA_SMI is not None
        if need_cpu or need_gpu:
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
            if "gpu" in self._metrics and _NVIDIA_SMI is not None:
                gpu = query_gpu_percent()
                if gpu is not None:
                    with self._lock:
                        self._gpu_pct = gpu
            self._telemetry_stop.wait(1.5)

    def mark_finished(self) -> None:
        """Freeze total run duration once pipeline execution finishes."""
        with self._lock:
            if self._end_time is None:
                self._end_time = time.monotonic()

    def done_count(self) -> int:
        with self._lock:
            return self.done

    def record_step_timing(self, step: str, elapsed: float, items: int, backend: str = "") -> None:
        """Accumulate elapsed seconds, item count, and active backend/encoder for a pipeline step."""
        with self._lock:
            rec = self.step_timings.get(step)
            if rec is None:
                rec = StepTiming(step=step, label=STEP_TIMING_LABELS.get(step, step.title()))
                self.step_timings[step] = rec
            rec.add(elapsed, items, backend)

    def record_photo_encoder(self, encoder_label: str) -> None:
        """Record the active photo encoder backend used during compression."""
        if not encoder_label:
            return
        with self._lock:
            if encoder_label not in self.photo_encoders_used:
                self.photo_encoders_used.append(encoder_label)

    def get_photo_encoder_label(self) -> str:
        with self._lock:
            return ", ".join(self.photo_encoders_used)

    def format_timing_line(self) -> str:
        """Format a concise single-line per-step and total timing summary."""
        parts: list[str] = []
        with self._lock:
            for step in STEP_KEYS:
                rec = self.step_timings.get(step)
                if rec is not None:
                    parts.append(f"{rec.label} {rec.elapsed:.2f}s")
            end = self._end_time if self._end_time is not None else time.monotonic()
            total = max(end - self._start_time, 0.0)
        parts.append(f"Total {total:.2f}s")
        return "Timing:   " + " | ".join(parts)

    def format_step_breakdown_lines(self) -> list[str]:
        """Format detailed per-step timing, item counts, and active backends for the log file."""
        lines: list[str] = []
        with self._lock:
            for step in STEP_KEYS:
                rec = self.step_timings.get(step)
                if rec is not None:
                    be_text = ", ".join(rec.backends) if rec.backends else "none"
                    lines.append(f"{rec.label + ':':<10}{rec.elapsed:.2f}s | {rec.items} item(s) | {be_text}")
        return lines

    def shutdown(self) -> None:
        self.listener_stop.set()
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
        should_terminate = False
        with self._lock:
            if not self.stop_event.is_set():
                self.stop_event.set()
                self.listener_stop.set()
                should_terminate = True
                self.logs.append("Quit requested. Stopping...")
                self._clear_line_locked()
                sys.stdout.write("\nQuit requested. Stopping...\n")
                sys.stdout.flush()
                self._draw_locked(force=True)
        if should_terminate:
            self.active_procs.terminate_all()

    def add_total(self, delta: int) -> None:
        """Increase the progress bar total when newly created outputs add downstream steps."""
        if delta > 0:
            with self._lock:
                # Guard against total ever drifting below done.
                self.total = max(self.total + delta, self.done)
                self._draw_locked(force=True)

    def advance(self, count: int = 1) -> None:
        with self._lock:
            self.done += count
            self._draw_locked(force=(self.done >= self.total))

    def draw(self, msg: str = "", force: bool = True) -> None:
        with self._lock:
            self._draw_locked(msg=msg, force=force)

    def log(self, msg: str = "") -> None:
        with self._lock:
            if msg:
                self.logs.append(msg)
            self._clear_line_locked()
            sys.stdout.write(f"{msg}\n")
            sys.stdout.flush()
            self._last_len = 0
            self._draw_locked(force=True)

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
        eta = (
            format_eta((self.total - self.done) / rate)
            if (self.done > 0 and rate > 0 and self.total > self.done)
            else ("00:00" if self.done >= self.total and self.total > 0 else "--")
        )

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

    def _draw_locked(self, msg: str = "", force: bool = False) -> None:
        if self.total <= 0:
            return
        now = time.monotonic()
        if not force and not msg and self.done < self.total and (now - self._last_draw_time) < PROGRESS_DRAW_INTERVAL:
            return
        self._last_draw_time = now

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


def _parse_bool_setting(raw_val: str, name: str, default: bool, warnings: list[str]) -> bool:
    norm = raw_val.strip().lower()
    if norm in {"on", "true", "yes", "1"}:
        return True
    if norm in {"off", "false", "no", "0"}:
        return False
    warnings.append(f"Unknown {name} '{raw_val}'; defaulting to {'on' if default else 'off'}.")
    return default


def _parse_int_setting(
    raw_val: object,
    name: str,
    min_val: int,
    max_val: int,
    default: int,
    warnings: list[str],
) -> int:
    if isinstance(raw_val, int) and not isinstance(raw_val, bool):
        if min_val <= raw_val <= max_val:
            return raw_val
        clamped = max(min_val, min(max_val, raw_val))
        warnings.append(f"{name} '{raw_val}' out of range ({min_val}-{max_val}); clamped to {clamped}.")
        return clamped
    warnings.append(f"Invalid {name} '{raw_val}'; defaulting to {default}.")
    return default


def load_app_settings() -> AppSettings:
    warnings: list[str] = []

    raw_vcodec = VCODEC.strip().lower().replace(" ", "").replace("-", "_")
    vcodec_backend = "auto"
    vcodec_explicit: str | None = None
    if raw_vcodec in {"auto", "detect", "automatic"}:
        vcodec_backend = "auto"
    elif raw_vcodec in {"qsv", "intel", "quicksync"}:
        vcodec_backend = "qsv"
    elif raw_vcodec in {"nvenc", "nvidia"}:
        vcodec_backend = "nvenc"
    elif raw_vcodec in {"amf", "amd"}:
        vcodec_backend = "amf"
    elif raw_vcodec in {"videotoolbox", "vt", "apple", "mac"}:
        vcodec_backend = "videotoolbox"
    elif raw_vcodec in {"cpu", "software", "sw"}:
        vcodec_backend = "cpu"
    elif raw_vcodec in VCODEC_LABELS or raw_vcodec.startswith(("h264_", "hevc_", "av1_", "lib")):
        vcodec_explicit = raw_vcodec
        if raw_vcodec.endswith("_nvenc"):
            vcodec_backend = "nvenc"
        elif raw_vcodec.endswith("_amf"):
            vcodec_backend = "amf"
        elif raw_vcodec.endswith("_videotoolbox"):
            vcodec_backend = "videotoolbox"
        elif raw_vcodec.startswith("lib"):
            vcodec_backend = "cpu"
        elif raw_vcodec.endswith("_qsv"):
            vcodec_backend = "qsv"
    else:
        warnings.append(f"Unknown VCODEC '{VCODEC}'; defaulting to Auto-Detect (auto).")

    raw_family = VIDEO_CODEC.strip().lower().replace(".", "").replace("-", "").replace(" ", "")
    if raw_family in {"h264", "avc", "264"}:
        video_codec = "h264"
    elif raw_family in {"h265", "hevc", "265"}:
        video_codec = "h265"
    elif raw_family in {"av1"}:
        video_codec = "av1"
    else:
        warnings.append(f"Unknown VIDEO_CODEC '{VIDEO_CODEC}'; defaulting to H.264.")
        video_codec = "h264"

    auto_detect = _parse_bool_setting(AUTO_DETECT, "AUTO_DETECT", True, warnings)
    cpu_load_limit = _parse_int_setting(CPU_LOAD_LIMIT, "CPU_LOAD_LIMIT", 10, 100, 100, warnings)
    gpu_load_limit = _parse_int_setting(GPU_LOAD_LIMIT, "GPU_LOAD_LIMIT", 10, 100, 100, warnings)
    max_workers = _parse_int_setting(MAX_WORKERS, "MAX_WORKERS", 0, 128, 0, warnings)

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

    integrity_check = _parse_bool_setting(INTEGRITY, "INTEGRITY", True, warnings)
    always_save_log = _parse_bool_setting(ALWAYS_SAVE_LOG, "ALWAYS_SAVE_LOG", False, warnings)
    smart_storage_sense = _parse_bool_setting(SMART_STORAGE_SENSE, "SMART_STORAGE_SENSE", False, warnings)
    video_faststart = _parse_bool_setting(VIDEO_FASTSTART, "VIDEO_FASTSTART", False, warnings)
    delete_orig_mov = _parse_bool_setting(DELETE_ORIG_MOV, "DELETE_ORIG_MOV", False, warnings)

    parsed_steps = tuple(
        s.strip().lower() for s in DEFAULT_STEPS.split(",") if s.strip().lower() in STEP_KEYS
    )
    if not parsed_steps:
        parsed_steps = STEP_KEYS

    def_photo = DEFAULT_PHOTO_MODE.strip().lower()
    if def_photo not in PHOTO_MODE_META:
        def_photo = "skip"
    def_jxl_del = _parse_bool_setting(DEFAULT_JXL_DELETE, "DEFAULT_JXL_DELETE", True, warnings)

    def_rate_mode = DEFAULT_VIDEO_RATE_MODE.strip().lower()
    if def_rate_mode not in {"bitrate", "crf"}:
        def_rate_mode = "bitrate"
    def_bitrate = DEFAULT_VIDEO_BITRATE.strip().upper()
    if not re.fullmatch(r"\d{1,3}M", def_bitrate):
        def_bitrate = "6M"
    def_crf = DEFAULT_VIDEO_CRF if isinstance(DEFAULT_VIDEO_CRF, int) and 0 <= DEFAULT_VIDEO_CRF <= 51 else 23

    def_audio_ch = DEFAULT_AUDIO_CHANNEL.strip().lower()
    if def_audio_ch not in AUDIO_CHANNEL_LABELS:
        def_audio_ch = "mono_left"
    def_audio_codec = DEFAULT_AUDIO_CODEC.strip().lower()
    if def_audio_codec not in AUDIO_CODEC_LABELS:
        def_audio_codec = "aac"
    def_audio_bitrate = DEFAULT_AUDIO_BITRATE.strip().lower()
    if not re.fullmatch(r"\d{3}k", def_audio_bitrate):
        def_audio_bitrate = "192k"
    def_pcm_bits = DEFAULT_PCM_BITS if DEFAULT_PCM_BITS in {16, 24} else 16

    def_raw_mode = DEFAULT_RAW_MODE.strip().lower()
    if def_raw_mode not in RAW_MODE_META:
        def_raw_mode = "skip"

    def_rename = DEFAULT_RENAME_PROFILE.strip().lower()
    if def_rename not in {"none", "sequence", "date", "date_event", "event"}:
        def_rename = "none"
    def_event = sanitize_event_name(DEFAULT_EVENT_NAME) if DEFAULT_EVENT_NAME else ""

    return AppSettings(
        vcodec_backend=vcodec_backend,
        vcodec_explicit=vcodec_explicit,
        video_codec=video_codec,
        checkpoint_mode=checkpoint_mode,
        progress_metrics=tuple(metrics),
        integrity_check=integrity_check,
        always_save_log=always_save_log,
        auto_detect=auto_detect,
        smart_storage_sense=smart_storage_sense,
        video_faststart=video_faststart,
        delete_orig_mov=delete_orig_mov,
        cpu_load_limit=cpu_load_limit,
        gpu_load_limit=gpu_load_limit,
        max_workers=max_workers,
        default_steps=parsed_steps,
        default_photo_mode=def_photo,
        default_jxl_delete=def_jxl_del,
        default_video_rate_mode=def_rate_mode,
        default_video_bitrate=def_bitrate,
        default_video_crf=def_crf,
        default_audio_channel=def_audio_ch,
        default_audio_codec=def_audio_codec,
        default_audio_bitrate=def_audio_bitrate,
        default_pcm_bits=def_pcm_bits,
        default_raw_mode=def_raw_mode,
        default_rename_profile=def_rename,
        default_event_name=def_event,
        warnings=tuple(warnings),
    )


def factory_default_settings() -> AppSettings:
    """Return clean factory default settings tuned for maximum cross-device compatibility."""
    return AppSettings(
        vcodec_backend="auto",
        vcodec_explicit=None,
        video_codec="h264",
        checkpoint_mode="speed",
        progress_metrics=(),
        integrity_check=True,
        always_save_log=False,
        auto_detect=True,
        smart_storage_sense=False,
        video_faststart=False,
        delete_orig_mov=False,
        cpu_load_limit=100,
        gpu_load_limit=100,
        max_workers=0,
        default_steps=STEP_KEYS,
        default_photo_mode="skip",
        default_jxl_delete=True,
        default_video_rate_mode="bitrate",
        default_video_bitrate="6M",
        default_video_crf=23,
        default_audio_channel="mono_left",
        default_audio_codec="aac",
        default_audio_bitrate="192k",
        default_pcm_bits=16,
        default_raw_mode="skip",
        default_rename_profile="none",
        default_event_name="",
        warnings=(),
    )


def save_runtime_options_to_script(settings: AppSettings) -> tuple[bool, str]:
    """Persist Runtime & Default Settings permanently into the in-file configuration constants of this script."""
    global AUTO_DETECT, VCODEC, VIDEO_CODEC, CPU_LOAD_LIMIT, GPU_LOAD_LIMIT, MAX_WORKERS
    global CHECKPOINT, PROGRESS, INTEGRITY, ALWAYS_SAVE_LOG, SMART_STORAGE_SENSE
    global VIDEO_FASTSTART, DELETE_ORIG_MOV
    global DEFAULT_STEPS, DEFAULT_PHOTO_MODE, DEFAULT_JXL_DELETE
    global DEFAULT_VIDEO_RATE_MODE, DEFAULT_VIDEO_BITRATE, DEFAULT_VIDEO_CRF
    global DEFAULT_AUDIO_CHANNEL, DEFAULT_AUDIO_CODEC, DEFAULT_AUDIO_BITRATE, DEFAULT_PCM_BITS
    global DEFAULT_RAW_MODE, DEFAULT_RENAME_PROFILE, DEFAULT_EVENT_NAME

    auto_detect_val = "on" if settings.auto_detect else "off"
    vcodec_val = settings.vcodec_explicit if settings.vcodec_explicit else settings.vcodec_backend
    video_codec_val = settings.video_codec
    cpu_limit_val = max(10, min(100, settings.cpu_load_limit))
    gpu_limit_val = max(10, min(100, settings.gpu_load_limit))
    max_workers_val = max(0, min(128, settings.max_workers))
    cp_val = settings.checkpoint_mode
    progress_val = "files" if not settings.progress_metrics else "files, " + ", ".join(settings.progress_metrics)
    integrity_val = "on" if settings.integrity_check else "off"
    always_log_val = "on" if settings.always_save_log else "off"
    storage_sense_val = "on" if settings.smart_storage_sense else "off"
    faststart_val = "on" if settings.video_faststart else "off"
    delete_mov_val = "on" if settings.delete_orig_mov else "off"
    steps_val = ",".join(settings.default_steps)
    jxl_del_val = "on" if settings.default_jxl_delete else "off"
    safe_event = sanitize_event_name(settings.default_event_name) if settings.default_event_name else ""

    AUTO_DETECT = auto_detect_val
    VCODEC = vcodec_val
    VIDEO_CODEC = video_codec_val
    CPU_LOAD_LIMIT = cpu_limit_val
    GPU_LOAD_LIMIT = gpu_limit_val
    MAX_WORKERS = max_workers_val
    CHECKPOINT = cp_val
    PROGRESS = progress_val
    INTEGRITY = integrity_val
    ALWAYS_SAVE_LOG = always_log_val
    SMART_STORAGE_SENSE = storage_sense_val
    VIDEO_FASTSTART = faststart_val
    DELETE_ORIG_MOV = delete_mov_val
    DEFAULT_STEPS = steps_val
    DEFAULT_PHOTO_MODE = settings.default_photo_mode
    DEFAULT_JXL_DELETE = jxl_del_val
    DEFAULT_VIDEO_RATE_MODE = settings.default_video_rate_mode
    DEFAULT_VIDEO_BITRATE = settings.default_video_bitrate
    DEFAULT_VIDEO_CRF = settings.default_video_crf
    DEFAULT_AUDIO_CHANNEL = settings.default_audio_channel
    DEFAULT_AUDIO_CODEC = settings.default_audio_codec
    DEFAULT_AUDIO_BITRATE = settings.default_audio_bitrate
    DEFAULT_PCM_BITS = settings.default_pcm_bits
    DEFAULT_RAW_MODE = settings.default_raw_mode
    DEFAULT_RENAME_PROFILE = settings.default_rename_profile
    DEFAULT_EVENT_NAME = safe_event

    if getattr(sys, "frozen", False):
        return False, "Running as a compiled executable; cannot modify script file."

    try:
        script_path = Path(__file__).resolve()
    except NameError:
        return False, "Script file path is unavailable."

    if not script_path.is_file():
        return False, f"Script file not found: {script_path}"

    try:
        content = script_path.read_bytes().decode("utf-8")
        replacements = (
            (r'^AUTO_DETECT\s*=\s*["\'][^"\']*["\']', f'AUTO_DETECT = "{auto_detect_val}"'),
            (r'^VCODEC\s*=\s*["\'][^"\']*["\']', f'VCODEC = "{vcodec_val}"'),
            (r'^VIDEO_CODEC\s*=\s*["\'][^"\']*["\']', f'VIDEO_CODEC = "{video_codec_val}"'),
            (r'^CPU_LOAD_LIMIT\s*=\s*\d+', f'CPU_LOAD_LIMIT = {cpu_limit_val}'),
            (r'^GPU_LOAD_LIMIT\s*=\s*\d+', f'GPU_LOAD_LIMIT = {gpu_limit_val}'),
            (r'^MAX_WORKERS\s*=\s*\d+', f'MAX_WORKERS = {max_workers_val}'),
            (r'^CHECKPOINT\s*=\s*["\'][^"\']*["\']', f'CHECKPOINT = "{cp_val}"'),
            (r'^PROGRESS\s*=\s*["\'][^"\']*["\']', f'PROGRESS = "{progress_val}"'),
            (r'^INTEGRITY\s*=\s*["\'][^"\']*["\']', f'INTEGRITY = "{integrity_val}"'),
            (r'^ALWAYS_SAVE_LOG\s*=\s*["\'][^"\']*["\']', f'ALWAYS_SAVE_LOG = "{always_log_val}"'),
            (r'^SMART_STORAGE_SENSE\s*=\s*["\'][^"\']*["\']', f'SMART_STORAGE_SENSE = "{storage_sense_val}"'),
            (r'^VIDEO_FASTSTART\s*=\s*["\'][^"\']*["\']', f'VIDEO_FASTSTART = "{faststart_val}"'),
            (r'^DELETE_ORIG_MOV\s*=\s*["\'][^"\']*["\']', f'DELETE_ORIG_MOV = "{delete_mov_val}"'),
            (r'^DEFAULT_STEPS\s*=\s*["\'][^"\']*["\']', f'DEFAULT_STEPS = "{steps_val}"'),
            (r'^DEFAULT_PHOTO_MODE\s*=\s*["\'][^"\']*["\']', f'DEFAULT_PHOTO_MODE = "{settings.default_photo_mode}"'),
            (r'^DEFAULT_JXL_DELETE\s*=\s*["\'][^"\']*["\']', f'DEFAULT_JXL_DELETE = "{jxl_del_val}"'),
            (
                r'^DEFAULT_VIDEO_RATE_MODE\s*=\s*["\'][^"\']*["\']',
                f'DEFAULT_VIDEO_RATE_MODE = "{settings.default_video_rate_mode}"',
            ),
            (
                r'^DEFAULT_VIDEO_BITRATE\s*=\s*["\'][^"\']*["\']',
                f'DEFAULT_VIDEO_BITRATE = "{settings.default_video_bitrate}"',
            ),
            (r'^DEFAULT_VIDEO_CRF\s*=\s*\d+', f'DEFAULT_VIDEO_CRF = {settings.default_video_crf}'),
            (
                r'^DEFAULT_AUDIO_CHANNEL\s*=\s*["\'][^"\']*["\']',
                f'DEFAULT_AUDIO_CHANNEL = "{settings.default_audio_channel}"',
            ),
            (
                r'^DEFAULT_AUDIO_CODEC\s*=\s*["\'][^"\']*["\']',
                f'DEFAULT_AUDIO_CODEC = "{settings.default_audio_codec}"',
            ),
            (
                r'^DEFAULT_AUDIO_BITRATE\s*=\s*["\'][^"\']*["\']',
                f'DEFAULT_AUDIO_BITRATE = "{settings.default_audio_bitrate}"',
            ),
            (r'^DEFAULT_PCM_BITS\s*=\s*\d+', f'DEFAULT_PCM_BITS = {settings.default_pcm_bits}'),
            (r'^DEFAULT_RAW_MODE\s*=\s*["\'][^"\']*["\']', f'DEFAULT_RAW_MODE = "{settings.default_raw_mode}"'),
            (
                r'^DEFAULT_RENAME_PROFILE\s*=\s*["\'][^"\']*["\']',
                f'DEFAULT_RENAME_PROFILE = "{settings.default_rename_profile}"',
            ),
            (r'^DEFAULT_EVENT_NAME\s*=\s*["\'][^"\']*["\']', f'DEFAULT_EVENT_NAME = "{safe_event}"'),
        )
        updated = content
        for pattern, replacement in replacements:
            updated, count = re.subn(pattern, replacement, updated, count=1, flags=re.MULTILINE)
            if count == 0:
                return False, f"Could not locate configuration constant matching {pattern}."

        tmp_path = script_path.with_name(f".{script_path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp_path.write_bytes(updated.encode("utf-8"))
            tmp_path.replace(script_path)
        finally:
            tmp_path.unlink(missing_ok=True)
    except OSError as exc:
        return False, str(exc)

    return True, script_path.name


def probe_encoder(encoder: str) -> bool:
    """Test an FFmpeg video encoder by rendering a tiny dummy clip (skipping uncompiled ones instantly)."""
    if encoder in _ENCODER_PROBE_CACHE:
        return _ENCODER_PROBE_CACHE[encoder]
    compiled = get_compiled_ffmpeg_encoders()
    if compiled and encoder not in compiled:
        _ENCODER_PROBE_CACHE[encoder] = False
        return False
    ffmpeg_bin = FFMPEG_BIN or shutil.which("ffmpeg")
    if not ffmpeg_bin:
        _ENCODER_PROBE_CACHE[encoder] = False
        return False
    try:
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "nullsrc=s=256x256:d=0.1",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            encoder,
        ]
        if encoder == "libsvtav1":
            cmd.extend(["-preset", "8"])
        elif encoder == "libaom-av1":
            cmd.extend(["-cpu-used", "8", "-row-mt", "1"])
        cmd.extend(["-f", "null", "-"])
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=5.0)
        ok = res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    _ENCODER_PROBE_CACHE[encoder] = ok
    return ok


def resolve_video_encoder(
    backend: str,
    codec_family: str,
    explicit_encoder: str | None = None,
    sys_profile: SystemProfile | None = None,
) -> tuple[str, bool, str]:
    """Return (working_encoder, fell_back, fallback_note) for the requested backend and codec family."""
    if explicit_encoder:
        if probe_encoder(explicit_encoder):
            return explicit_encoder, False, ""
        if explicit_encoder != "libx264" and probe_encoder("libx264"):
            return "libx264", True, f"Encoder '{explicit_encoder}' unavailable — fell back to libx264."
        return explicit_encoder, explicit_encoder != "libx264", ""

    family_map = CODEC_BACKEND_MAP.get(codec_family, CODEC_BACKEND_MAP["h264"])

    if backend == "auto":
        ordered_backends = get_backend_priority(sys_profile)
        # 1. Try hardware backends for the requested codec family first
        for cand_be in ordered_backends:
            if cand_be == "cpu":
                continue
            for enc in family_map.get(cand_be, ()):
                if probe_encoder(enc):
                    return enc, False, ""
        # 2. Try CPU encoders for the requested codec family
        for cpu_enc in family_map.get("cpu", ()):
            if probe_encoder(cpu_enc):
                return cpu_enc, False, ""
        # 3. Fallback to H.264 across hardware then CPU
        if codec_family != "h264":
            h264_map = CODEC_BACKEND_MAP["h264"]
            for cand_be in ordered_backends:
                for enc in h264_map.get(cand_be, ()):
                    if probe_encoder(enc):
                        label = VIDEO_CODEC_LABELS.get(codec_family, codec_family.upper())
                        return enc, True, f"{label} is not supported on this system — fell back to {enc}."
        return "libx264", True, "No working encoder found; defaulting to libx264."

    primary_candidates = family_map.get(backend, family_map["cpu"])
    for enc in primary_candidates:
        if probe_encoder(enc):
            return enc, False, ""

    # Fallback 1: Same codec family on CPU (e.g. hevc_qsv -> libx265, av1_qsv -> libsvtav1)
    if backend != "cpu":
        for cpu_enc in family_map["cpu"]:
            if probe_encoder(cpu_enc):
                return cpu_enc, False, ""

    # Fallback 2: Requested codec family (e.g. AV1) unsupported on both GPU & CPU -> fall back to H.264
    if codec_family != "h264":
        h264_map = CODEC_BACKEND_MAP["h264"]
        for enc in (*h264_map.get(backend, ()), *h264_map["cpu"]):
            if probe_encoder(enc):
                label = VIDEO_CODEC_LABELS.get(codec_family, codec_family.upper())
                return (
                    enc,
                    True,
                    f"{label} is not supported on this system — fell back to {enc}.",
                )

    fallback_default = primary_candidates[0] if primary_candidates else "libx264"
    return fallback_default, True, f"No working encoder found for {fallback_default}."


def check_codec_family_support(
    backend: str,
    codec_family: str,
    sys_profile: SystemProfile | None = None,
) -> tuple[bool, str]:
    """Return (is_supported, label) checking active backend first (or auto priority), then CPU fallback."""
    family_map = CODEC_BACKEND_MAP[codec_family]
    if backend == "auto":
        for cand_be in get_backend_priority(sys_profile):
            for enc in family_map.get(cand_be, ()):
                if probe_encoder(enc):
                    if cand_be == "cpu":
                        return True, f"CPU ({enc})"
                    return True, f"Supported - {VCODEC_LABELS.get(enc, enc)}"
        return False, "Not Supported"

    for enc in family_map.get(backend, ()):
        if probe_encoder(enc):
            if backend == "cpu":
                return True, f"Supported - CPU ({enc})"
            return True, f"Supported - {VCODEC_LABELS.get(enc, enc)}"
    if backend != "cpu":
        for cpu_enc in family_map.get("cpu", ()):
            if probe_encoder(cpu_enc):
                return True, f"CPU ({cpu_enc})"
    return False, "Not Supported"


class Checkpoint:
    """Crash-recovery checkpoint supporting off, speed (append-only JSONL), and accuracy (fsynced JSONL)."""

    def __init__(self, path: Path, mode: str, signature: str) -> None:
        self.path = path
        self.jsonl_path = path.with_suffix(".jsonl")
        self.mode = mode
        self.signature = signature
        self.done: set[str] = set()
        self.pending_renames: list[tuple[str, str]] = []
        self.pending_rename_origs: dict[str, str] = {}
        self._lock = threading.Lock()
        self._dirty = 0
        self._journal_dirty = False
        self._journal_fh: io.TextIOWrapper | None = None
        self._last_flush = time.monotonic()
        self.mismatch = False

    def has_entries(self) -> bool:
        """Fast check indicating whether any completed checkpoint keys are loaded."""
        with self._lock:
            return bool(self.done)

    def load(self) -> int | None:
        if self.mode == "off":
            return None

        loaded_any = False
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = None
            if isinstance(data, dict):
                if data.get("signature") != self.signature:
                    self.mismatch = True
                    return -1
                loaded_any = True
                completed = data.get("completed")
                if isinstance(completed, list):
                    self.done = {str(x) for x in completed}
                pending = data.get("pending_renames")
                if isinstance(pending, list):
                    for entry in pending:
                        if (
                            isinstance(entry, dict)
                            and isinstance(entry.get("source"), str)
                            and isinstance(entry.get("target"), str)
                        ):
                            self.pending_renames.append((entry["source"], entry["target"]))
                            if isinstance(entry.get("orig"), str):
                                self.pending_rename_origs[entry["source"]] = entry["orig"]

        if self.jsonl_path.is_file():
            try:
                lines = self.jsonl_path.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            for raw_line in lines:
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    rec = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue
                if rec.get("sig") != self.signature:
                    if not loaded_any:
                        self.mismatch = True
                        return -1
                    continue
                loaded_any = True
                self._journal_dirty = True
                if isinstance(rec.get("done"), str):
                    self.done.add(rec["done"])
                elif isinstance(rec.get("undone"), str):
                    self.done.discard(rec["undone"])

        return len(self.done) if loaded_any else None

    def contains(self, key: str) -> bool:
        with self._lock:
            return key in self.done

    def mark(self, key: str, progress: ProgressTracker | None = None) -> None:
        del progress
        if self.mode == "off":
            return
        with self._lock:
            self.done.add(key)
            self._append_journal_locked({"sig": self.signature, "done": key})

    def unmark(self, key: str) -> None:
        if self.mode == "off":
            return
        with self._lock:
            if key in self.done:
                self.done.discard(key)
                self._append_journal_locked({"sig": self.signature, "undone": key})

    def remap_renamed_path(self, old_path: Path, new_path: Path, photo_mode: str) -> None:
        """Re-key completed checkpoint entries after a rename so resumed runs never double-compress."""
        if self.mode == "off":
            return
        old_res = old_path.resolve()
        new_res = new_path.resolve()
        prefixes = (f"compress::{photo_mode}::", "convert::", "raw::")
        with self._lock:
            for prefix in prefixes:
                old_key = f"{prefix}{old_res}"
                if old_key in self.done:
                    new_key = f"{prefix}{new_res}"
                    self.done.discard(old_key)
                    self.done.add(new_key)
                    self._append_journal_locked({"sig": self.signature, "undone": old_key})
                    self._append_journal_locked({"sig": self.signature, "done": new_key})

    def set_pending_renames(
        self,
        pairs: list[tuple[Path, Path]],
        orig_sources: dict[Path, Path] | None = None,
    ) -> None:
        if self.mode == "off" or not pairs:
            return
        with self._lock:
            self.pending_renames = [(str(s), str(t)) for s, t in pairs]
            self.pending_rename_origs = {}
            if orig_sources:
                for src_tmp, orig_path in orig_sources.items():
                    self.pending_rename_origs[str(src_tmp)] = str(orig_path)
            self._write_snapshot_locked()

    def clear_pending_renames(self) -> None:
        if self.mode == "off":
            return
        with self._lock:
            if not self.pending_renames:
                return
            self.pending_renames = []
            self.pending_rename_origs.clear()
            self._write_snapshot_locked()

    def flush(self, compact: bool = False) -> None:
        if self.mode == "off":
            return
        with self._lock:
            if self._journal_fh is not None:
                try:
                    self._journal_fh.flush()
                except OSError:
                    pass
            if compact:
                self._close_journal_locked()
                if self._journal_dirty or self.pending_renames:
                    if self._write_snapshot_locked():
                        self._journal_dirty = False
                        try:
                            self.jsonl_path.unlink(missing_ok=True)
                        except OSError:
                            pass
            self._dirty = 0
            self._last_flush = time.monotonic()

    def clear(self) -> None:
        if self.mode == "off":
            return
        with self._lock:
            self._close_journal_locked()
            self.done.clear()
            self.pending_renames.clear()
            self.pending_rename_origs.clear()
            self._dirty = 0
            self._journal_dirty = False
        for p in (self.path, self.path.with_suffix(".json.tmp"), self.jsonl_path):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

    def _ensure_journal_open_locked(self) -> io.TextIOWrapper | None:
        if self._journal_fh is not None and not self._journal_fh.closed:
            return self._journal_fh
        try:
            needs_newline = False
            if self.jsonl_path.is_file() and self.jsonl_path.stat().st_size > 0:
                with self.jsonl_path.open("rb") as rf:
                    rf.seek(-1, os.SEEK_END)
                    needs_newline = rf.read(1) != b"\n"
            fh = self.jsonl_path.open("a", encoding="utf-8")
            if needs_newline:
                fh.write("\n")
            self._journal_fh = fh
            return fh
        except OSError:
            return None

    def _close_journal_locked(self) -> None:
        if self._journal_fh is not None:
            try:
                self._journal_fh.flush()
                self._journal_fh.close()
            except OSError:
                pass
            self._journal_fh = None

    def _append_journal_locked(self, record: dict[str, str]) -> bool:
        fh = self._ensure_journal_open_locked()
        if fh is None:
            return False
        try:
            fh.write(json.dumps(record, separators=(",", ":")) + "\n")
            self._journal_dirty = True
            if self.mode == "accuracy":
                fh.flush()
                os.fsync(fh.fileno())
                self._last_flush = time.monotonic()
            else:
                self._dirty += 1
                due = (
                    self._dirty >= CHECKPOINT_BATCH_SIZE
                    or (time.monotonic() - self._last_flush) >= CHECKPOINT_BATCH_SECONDS
                )
                if due:
                    fh.flush()
                    self._dirty = 0
                    self._last_flush = time.monotonic()
        except OSError:
            self._close_journal_locked()
            return False
        return True

    def _write_snapshot_locked(self) -> bool:
        pending_payload: list[dict[str, str]] = []
        for s, t in self.pending_renames:
            item: dict[str, str] = {"source": s, "target": t}
            orig = self.pending_rename_origs.get(s)
            if orig:
                item["orig"] = orig
            pending_payload.append(item)
        payload = {
            "version": __version__,
            "signature": self.signature,
            "completed": sorted(self.done),
            "pending_renames": pending_payload,
        }
        tmp = self.path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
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


def apply_pending_renames(
    checkpoint: Checkpoint,
    progress: ProgressTracker,
    photo_mode: str = "skip",
) -> None:
    """Complete any rename pairs journaled before an interrupted run."""
    if not checkpoint.pending_renames:
        return
    for src_str, dst_str in list(checkpoint.pending_renames):
        src, dst = Path(src_str), Path(dst_str)
        if src.exists() and not dst.exists():
            try:
                src.rename(dst)
                orig_str = checkpoint.pending_rename_origs.get(src_str)
                if orig_str:
                    checkpoint.remap_renamed_path(Path(orig_str), dst, photo_mode)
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
        "vcodec": cfg.vcodec,
        "video_codec": cfg.video_codec_family,
        "rate_mode": cfg.video_rate_mode,
        "bitrate": cfg.video_bitrate,
        "crf": cfg.video_crf,
        "faststart": cfg.video_faststart,
        "del_mov": cfg.delete_orig_mov,
        "audio_ch": cfg.audio_channel_mode,
        "audio_codec": cfg.audio_codec,
        "audio_bitrate": cfg.audio_bitrate,
        "pcm_bits": cfg.pcm_bit_depth,
        "raw": cfg.raw_compress,
        "raw_del": cfg.raw_delete_original,
        "rename": cfg.rename_profile,
        "event": cfg.event_name,
    }
    return json.dumps(data, sort_keys=True)


# ==================================================
# FAST FILE DISCOVERY & HELPERS
# ==================================================


def get_files(extensions: set[str], directory: Path = Path(".")) -> list[Path]:
    """Return sorted files in `directory` matching any extension in `extensions` via os.scandir."""
    normalized = {ext.lower() for ext in extensions}
    found: list[Path] = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_file():
                    suffix = os.path.splitext(entry.name)[1].lower()
                    if suffix in normalized:
                        found.append(Path(entry.path))
    except OSError:
        return []
    found.sort(key=lambda p: (p.name.casefold(), p.name))
    return found


def get_photo_sources(directory: Path, photo_mode: str) -> list[Path]:
    """Return source formats supported by the selected photo encoder."""
    extensions = set(JPEG_EXTENSIONS)
    # cjxl handles PNG directly, retaining transparency and supporting lossless encoding.
    if photo_mode in {"jxl_lossless", "jxl_lossy"}:
        extensions.update(PNG_EXTENSIONS)
    return get_files(extensions, directory)


def jxl_destination_map(sources: list[Path]) -> dict[Path, Path]:
    """Assign stable, collision-free JPEG XL output paths to source images."""
    destinations: dict[Path, Path] = {}
    used: set[str] = set()
    for source in sources:
        candidate = source.with_suffix(".jxl")
        if candidate.name.casefold() in used:
            tag = source.suffix.lower().lstrip(".") or "image"
            candidate = source.with_name(f"{source.stem}_{tag}.jxl")
            index = 2
            while candidate.name.casefold() in used:
                candidate = source.with_name(f"{source.stem}_{tag}_{index}.jxl")
                index += 1
        used.add(candidate.name.casefold())
        destinations[source] = candidate
    return destinations


def scan_folder_stats(directory: Path) -> FolderStats:
    """Single-pass os.scandir() media count and byte size calculation (zero extra stat syscalls on Windows)."""
    stats = FolderStats()
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                suffix = os.path.splitext(entry.name)[1].lower()
                if suffix not in MEDIA_EXTENSIONS:
                    continue
                try:
                    fsize = entry.stat().st_size
                except OSError:
                    fsize = 0
                stats.total += 1
                stats.total_bytes += fsize
                if suffix in JPEG_EXTENSIONS:
                    stats.jpg += 1
                elif suffix in PNG_EXTENSIONS:
                    stats.png += 1
                elif suffix in JXL_EXTENSIONS:
                    stats.jxl += 1
                elif suffix in RAW_EXTENSIONS:
                    stats.raw += 1
                    if suffix != ".dng":
                        stats.compressible_raw += 1
                elif suffix == ".mov":
                    stats.mov += 1
                elif suffix == ".mp4":
                    stats.mp4 += 1
    except OSError:
        pass
    return stats


def discover_media_dirs_with_stats(roots: list[Path]) -> tuple[list[Path], dict[Path, FolderStats]]:
    """Find all folders under `roots` containing supported media in a single directory tree traversal."""
    found: list[Path] = []
    seen: set[Path] = set()
    stats_map: dict[Path, FolderStats] = {}
    skip_names = {VIDEO_DIR.name.casefold(), RAW_DIR.name.casefold(), "__pycache__"}

    def _walk(folder: Path) -> None:
        resolved = folder.resolve()
        if resolved in seen:
            return
        seen.add(resolved)

        folder_stats = FolderStats()
        subdirs: list[Path] = []
        try:
            with os.scandir(resolved) as entries:
                for entry in entries:
                    if entry.is_dir():
                        low = entry.name.casefold()
                        if low not in skip_names and not entry.name.startswith("."):
                            subdirs.append(Path(entry.path))
                    elif entry.is_file():
                        suffix = os.path.splitext(entry.name)[1].lower()
                        if suffix in MEDIA_EXTENSIONS:
                            try:
                                fsize = entry.stat().st_size
                            except OSError:
                                fsize = 0
                            folder_stats.total += 1
                            folder_stats.total_bytes += fsize
                            if suffix in JPEG_EXTENSIONS:
                                folder_stats.jpg += 1
                            elif suffix in PNG_EXTENSIONS:
                                folder_stats.png += 1
                            elif suffix in JXL_EXTENSIONS:
                                folder_stats.jxl += 1
                            elif suffix in RAW_EXTENSIONS:
                                folder_stats.raw += 1
                                if suffix != ".dng":
                                    folder_stats.compressible_raw += 1
                            elif suffix == ".mov":
                                folder_stats.mov += 1
                            elif suffix == ".mp4":
                                folder_stats.mp4 += 1
        except OSError:
            return

        if folder_stats.total > 0:
            found.append(resolved)
            stats_map[resolved] = folder_stats

        subdirs.sort(key=lambda p: p.name.casefold())
        for sub in subdirs:
            _walk(sub)

    for root in roots:
        _walk(root)

    return found, stats_map


def aggregate_stats(directories: tuple[Path, ...] | list[Path], stats_map: dict[Path, FolderStats]) -> FolderStats:
    total = FolderStats()
    for d in directories:
        s = stats_map.get(d)
        if s is not None:
            total.add(s)
        else:
            total.add(scan_folder_stats(d))
    return total


def compute_media_bytes(directories: tuple[Path, ...] | list[Path]) -> int:
    total = 0
    for d in directories:
        for folder in (d, d / VIDEO_DIR.name, d / RAW_DIR.name):
            if folder.is_dir():
                total += scan_folder_stats(folder).total_bytes
    return total


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(cmd)


def clear_screen() -> None:
    if sys.stdout.isatty():
        os.system("cls" if os.name == "nt" else "clear")


def print_header(status_line: str | None = None) -> None:
    print("=" * 48)
    print(f"   PHOTO / VIDEO ORGANIZER  v{__version__}")
    print("   Copyright (c) 2026 Zeinalfa708. All Rights Reserved.")
    print("=" * 48)
    if status_line:
        print(status_line)
    print()


def ask_choice(prompt: str, options: dict[str, object], default: str, allow_letter_case: bool = False) -> str:
    normalized_options = {k if allow_letter_case else k.lower(): k for k in options}
    while True:
        raw = input(prompt).strip()
        if not raw:
            return default
        lookup = raw if allow_letter_case else raw.lower()
        if lookup in normalized_options:
            return normalized_options[lookup]
        valid = ", ".join(options.keys())
        print(f"Invalid choice '{raw}'. Enter one of: {valid} (or press Enter for '{default}').")


def ask_int_range(prompt: str, min_val: int, max_val: int, default: int) -> int:
    while True:
        raw = input(prompt).strip()
        if not raw:
            return default
        cleaned = re.sub(r"(?i)(mbps|kbps|mb|kb|crf|%)$", "", raw).strip()
        if cleaned.isdigit():
            val = int(cleaned)
            if min_val <= val <= max_val:
                return val
        print(f"Invalid value '{raw}'. Enter a whole number from {min_val} to {max_val} (or Enter for {default}).")


def prompt_yes_no_timeout(prompt: str, timeout: int = LOG_SAVE_TIMEOUT_SECONDS) -> tuple[bool, bool]:
    """Read Y/N with a live countdown on Windows TTY; returns (yes, timed_out)."""
    if msvcrt is None or os.name != "nt" or not sys.stdin.isatty():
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


def _scan_for_cjxl() -> Path | None:
    """Perform filesystem and PATH discovery for the cjxl executable."""
    _sync_process_path_from_registry()
    names = ("cjxl.exe", "cjxl") if os.name == "nt" else ("cjxl",)

    # 1. Standard PATH lookup
    for name in names:
        executable = shutil.which(name)
        if executable:
            return Path(executable)

    # 2. Direct scan of cleaned PATH + live Windows Registry PATH (handles quotes, exe paths, and bin/)
    name_set = {n.casefold() for n in names}
    for entry in _iter_path_entries():
        cand = Path(entry)
        try:
            if cand.is_file() and cand.name.casefold() in name_set:
                return cand
            if cand.is_dir():
                for name in names:
                    for probe in (cand / name, cand / "bin" / name):
                        if probe.is_file():
                            return probe
        except OSError:
            continue

    # 3. Script directory and common OS / package-manager install folders
    search_roots: list[Path] = []
    try:
        search_roots.append(Path(__file__).resolve().parent)
    except (NameError, OSError):
        pass

    if os.name == "nt":
        for env_key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "USERPROFILE", "ProgramData"):
            val = os.environ.get(env_key)
            if val:
                base = Path(val)
                search_roots.append(base)
                if env_key == "LOCALAPPDATA":
                    search_roots.append(base / "Programs")
                    search_roots.append(base / "Microsoft" / "WinGet" / "Links")
                    search_roots.append(base / "Microsoft" / "WinGet" / "Packages")
                elif env_key == "USERPROFILE":
                    search_roots.append(base / "scoop" / "apps")
                    search_roots.append(base / "Downloads")
                elif env_key == "ProgramData":
                    search_roots.append(base / "chocolatey" / "bin")
        sys_drive = os.environ.get("SystemDrive", "C:") + "\\"
        search_roots.extend([Path(sys_drive), Path(sys_drive) / "tools"])
        patterns = (
            "cjxl.exe",
            "bin/cjxl.exe",
            "*jxl*/cjxl.exe",
            "*jxl*/bin/cjxl.exe",
            "*jxl*/*/cjxl.exe",
            "libjxl/current/cjxl.exe",
            "libjxl/current/bin/cjxl.exe",
        )
    else:
        search_roots.extend(
            [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/usr/bin"), Path.home() / ".local" / "bin"]
        )
        patterns = ("cjxl", "bin/cjxl", "*jxl*/cjxl", "*jxl*/bin/cjxl")

    seen_roots: set[str] = set()
    for root in search_roots:
        norm_root = os.path.normcase(os.path.normpath(str(root)))
        if norm_root in seen_roots:
            continue
        seen_roots.add(norm_root)
        try:
            if not root.is_dir():
                continue
        except OSError:
            continue
        for pattern in patterns:
            try:
                for candidate in root.glob(pattern):
                    try:
                        if candidate.is_file():
                            return candidate
                    except OSError:
                        continue
            except OSError:
                continue
    return None


def find_cjxl(force_refresh: bool = False) -> Path | None:
    """Locate cjxl executable using a session-level cache (invalidated via force_refresh)."""
    global _CJXL_CACHE_VALID, _CJXL_PATH_CACHE
    if _CJXL_CACHE_VALID and not force_refresh:
        return _CJXL_PATH_CACHE
    _CJXL_PATH_CACHE = _scan_for_cjxl()
    _CJXL_CACHE_VALID = True
    return _CJXL_PATH_CACHE


def _scan_for_dng_converter() -> Path | None:
    """Perform filesystem and PATH discovery for Adobe DNG Converter."""
    executable = shutil.which("Adobe DNG Converter.exe")
    if executable:
        return Path(executable)
    if sys.platform == "darwin":
        mac_path = Path("/Applications/Adobe DNG Converter.app/Contents/MacOS/Adobe DNG Converter")
        if mac_path.is_file():
            return mac_path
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


def find_dng_converter(force_refresh: bool = False) -> Path | None:
    """Locate Adobe DNG Converter using a session-level cache (invalidated via force_refresh)."""
    global _DNG_CACHE_VALID, _DNG_PATH_CACHE
    if _DNG_CACHE_VALID and not force_refresh:
        return _DNG_PATH_CACHE
    _DNG_PATH_CACHE = _scan_for_dng_converter()
    _DNG_CACHE_VALID = True
    return _DNG_PATH_CACHE


def start_quit_listener(progress: ProgressTracker) -> threading.Thread | None:
    """Start a non-blocking 'q' quit listener on Windows (msvcrt) or POSIX (termios/select)."""
    if msvcrt is not None:

        def _win_listener() -> None:
            while not progress.stopped and not progress.listener_stop.is_set():
                if msvcrt.kbhit():
                    key = msvcrt.getwch()
                    if key in {"\x00", "\xe0"}:
                        msvcrt.getwch()
                        continue
                    if key.lower() == "q":
                        progress.request_stop()
                        break
                progress.listener_stop.wait(0.1)

        thread = threading.Thread(target=_win_listener, daemon=True)
        thread.start()
        return thread

    if termios is not None and tty is not None and select is not None and sys.stdin.isatty():
        try:
            fd = sys.stdin.fileno()
            old_settings = termios.tcgetattr(fd)
        except (OSError, ValueError, termios.error):
            return None

        def _posix_listener() -> None:
            try:
                tty.setcbreak(fd)
                while not progress.stopped and not progress.listener_stop.is_set():
                    try:
                        rlist, _, _ = select.select([fd], [], [], 0.1)
                    except (OSError, ValueError):
                        break
                    if not rlist:
                        continue
                    try:
                        ch = os.read(fd, 1)
                    except OSError:
                        break
                    if not ch or ch == b"\x04":
                        break
                    if ch in {b"q", b"Q"}:
                        progress.request_stop()
                        break
            except (OSError, ValueError, termios.error):
                pass
            finally:
                try:
                    termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
                except (OSError, ValueError, termios.error):
                    pass

        thread = threading.Thread(target=_posix_listener, daemon=True)
        thread.start()
        return thread

    return None


# ==================================================
# FILE INTEGRITY & MEDIA HELPERS
# ==================================================


def file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


_FP_CHUNK_BYTES = 65536


def file_fingerprint(path: Path) -> str | None:
    """Fast content fingerprint (size + blake2b of head/mid/tail) to prevent double-compression on resume."""
    try:
        size = path.stat().st_size
        digest = hashlib.blake2b(digest_size=16)
        digest.update(size.to_bytes(8, "little", signed=False))
        with path.open("rb") as fh:
            if size <= _FP_CHUNK_BYTES * 3:
                digest.update(fh.read())
            else:
                digest.update(fh.read(_FP_CHUNK_BYTES))
                fh.seek(max(0, (size - _FP_CHUNK_BYTES) // 2))
                digest.update(fh.read(_FP_CHUNK_BYTES))
                fh.seek(max(0, size - _FP_CHUNK_BYTES))
                digest.update(fh.read(_FP_CHUNK_BYTES))
        return f"{size}:{digest.hexdigest()}"
    except OSError:
        return None


def video_output_ok(path: Path, expected_stem: str, integrity: bool = True) -> bool:
    """Verify a converted MP4 output exists, is non-empty, and (when integrity=True) has a valid video stream."""
    try:
        file_stat = path.stat()
    except OSError:
        return False
    size = file_stat.st_size
    if not stat.S_ISREG(file_stat.st_mode) or size <= 0:
        return False
    if expected_stem and path.stem.casefold() != expected_stem.casefold():
        return False
    if not integrity:
        return True
    if size < 32:
        return False
    ffprobe_bin = FFPROBE_BIN or shutil.which("ffprobe")
    if ffprobe_bin:
        try:
            res = subprocess.run(
                [
                    ffprobe_bin,
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=codec_type",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "csv=p=0",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=10.0,
            )
            if res.returncode != 0:
                return False
            tokens = [line.strip().strip(",") for line in res.stdout.splitlines() if line.strip().strip(",")]
            if not any("video" in tok.lower() for tok in tokens):
                return False
            for tok in tokens:
                if "video" in tok.lower() or tok.upper() == "N/A":
                    continue
                try:
                    if float(tok) <= 0:
                        return False
                except ValueError:
                    pass
            return True
        except (OSError, subprocess.SubprocessError):
            return False
    # Fallback container header check when ffprobe is unavailable
    try:
        with path.open("rb") as fh:
            header = fh.read(16)
        return len(header) >= 12 and header[4:8] == b"ftyp"
    except OSError:
        return False


def photo_output_ok(path: Path, expected_stem: str, kind: str, integrity: bool = True) -> bool:
    """Verify a compressed JPEG/JXL photo exists, is non-empty, and (when integrity=True) matches format markers."""
    try:
        file_stat = path.stat()
    except OSError:
        return False
    size = file_stat.st_size
    if not stat.S_ISREG(file_stat.st_mode) or size <= 0:
        return False
    if expected_stem and path.stem.casefold() != expected_stem.casefold():
        return False
    if not integrity:
        return True
    norm_kind = kind.lower().lstrip(".")
    try:
        with path.open("rb") as fh:
            if norm_kind in {"jpg", "jpeg"}:
                if size < 16:
                    return False
                if not fh.read(4).startswith(b"\xff\xd8"):
                    return False
                fh.seek(max(0, size - 64))
                return fh.read(64).rstrip(b"\x00").endswith(b"\xff\xd9")
            if norm_kind == "jxl":
                if size < 12:
                    return False
                head = fh.read(12)
                return head.startswith(b"\xff\x0a") or head == b"\x00\x00\x00\x0cJXL \r\n\x87\n"
    except OSError:
        return False
    return True


def raw_output_ok(path: Path, expected_stem: str, integrity: bool = True) -> bool:
    """Verify a compressed DNG output exists, is non-empty, and (when integrity=True) has a valid TIFF/DNG header."""
    try:
        file_stat = path.stat()
    except OSError:
        return False
    size = file_stat.st_size
    if not stat.S_ISREG(file_stat.st_mode) or size <= 0:
        return False
    if expected_stem and path.stem.casefold() != expected_stem.casefold():
        return False
    if not integrity:
        return True
    if size < 16:
        return False
    try:
        with path.open("rb") as fh:
            header = fh.read(4)
        return header in {b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"}
    except OSError:
        return False


def _batch_exif_stay_open(
    pairs: list[tuple[Path, Path]],
    exiftool_bin: str,
    kind: str,
    integrity: bool,
) -> tuple[set[Path], list[tuple[Path, Path]]]:
    """Copy EXIF across pairs using one persistent ExifTool process with per-file verification."""
    valid_targets: set[Path] = set()
    remaining: list[tuple[Path, Path]] = []
    if not pairs:
        return valid_targets, remaining

    try:
        proc = subprocess.Popen(
            [exiftool_bin, "-stay_open", "True", "-@", "-"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return valid_targets, list(pairs)

    assert proc.stdin is not None and proc.stdout is not None
    broken = False
    try:
        for idx, (src, dst) in enumerate(pairs, start=1):
            src_str = str(src)
            dst_str = str(dst)
            if broken or "\n" in src_str or "\r" in src_str or "\n" in dst_str or "\r" in dst_str:
                remaining.append((src, dst))
                continue
            escaped_src = src_str.replace("%", "%%")
            cmd_block = (
                "-charset\nfilename=UTF8\n"
                "-TagsFromFile\n"
                f"{escaped_src}\n"
                "-all:all\n-Orientation=\n-overwrite_original\n"
                f"{dst_str}\n"
                f"-execute{idx}\n"
            )
            try:
                proc.stdin.write(cmd_block.encode("utf-8"))
                proc.stdin.flush()
            except OSError:
                broken = True
                remaining.append((src, dst))
                continue

            marker = f"{{ready{idx}}}"
            out_lines: list[str] = []
            eof_hit = False
            while True:
                raw_line = proc.stdout.readline()
                if not raw_line:
                    eof_hit = True
                    break
                text_line = raw_line.decode("utf-8", errors="ignore").strip()
                if text_line == marker:
                    break
                if text_line:
                    out_lines.append(text_line)

            if eof_hit:
                broken = True
                remaining.append((src, dst))
                continue

            updated_ok = any(
                re.search(r"\b1\s+(?:image\s+)?files?\s+(?:updated|unchanged)\b", ln, re.IGNORECASE)
                for ln in out_lines
            )
            if updated_ok and photo_output_ok(dst, dst.stem, kind, integrity):
                valid_targets.add(dst)
            else:
                remaining.append((src, dst))
    finally:
        if not broken:
            try:
                proc.stdin.write(b"-stay_open\nFalse\n")
                proc.stdin.flush()
            except OSError:
                pass
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except OSError:
                pass
        try:
            proc.wait(timeout=10.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except OSError:
                pass

    return valid_targets, remaining


def _batch_exif_with_argfile(
    pairs: list[tuple[Path, Path]],
    exiftool_bin: str,
    kind: str,
    integrity: bool,
) -> set[Path]:
    """Copy EXIF via UTF-8 temporary -@ argfile with per-file retry so one bad file never wipes a chunk."""
    valid_targets: set[Path] = set()
    if not pairs:
        return valid_targets

    def _run_chunk(chunk: list[tuple[Path, Path]]) -> int:
        arg_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".args", delete=False
            ) as fh:
                arg_path = Path(fh.name)
                for idx, (src, dst) in enumerate(chunk):
                    if idx > 0:
                        fh.write("-execute\n")
                    escaped_src = str(src).replace("%", "%%")
                    fh.write("-charset\nfilename=UTF8\n-q\n-q\n")
                    fh.write(f"-TagsFromFile\n{escaped_src}\n")
                    fh.write("-all:all\n-Orientation=\n-overwrite_original\n")
                    fh.write(f"{dst}\n")
            res = subprocess.run(
                [exiftool_bin, "-@", str(arg_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return res.returncode
        except OSError:
            return -1
        finally:
            if arg_path is not None:
                arg_path.unlink(missing_ok=True)

    for start in range(0, len(pairs), EXIF_BATCH_SIZE):
        chunk = pairs[start : start + EXIF_BATCH_SIZE]
        if _run_chunk(chunk) == 0:
            for _, dst in chunk:
                if photo_output_ok(dst, dst.stem, kind, integrity):
                    valid_targets.add(dst)
        else:
            for src, dst in chunk:
                if _run_chunk([(src, dst)]) == 0 and photo_output_ok(dst, dst.stem, kind, integrity):
                    valid_targets.add(dst)

    return valid_targets


def batch_copy_photo_exif(
    pairs: list[tuple[Path, Path]],
    kind: str,
    integrity: bool,
    has_exiftool: bool = True,
    chunk_size: int = EXIF_BATCH_SIZE,
) -> set[Path]:
    """Copy EXIF metadata via persistent ExifTool (-stay_open) with UTF-8 argfile fallback and per-file isolation."""
    del chunk_size  # Kept for signature compatibility; -stay_open handles full batches without chunk restarts.
    valid_targets: set[Path] = set()
    if not pairs:
        return valid_targets

    if not has_exiftool:
        for _, dst in pairs:
            if photo_output_ok(dst, dst.stem, kind, integrity):
                valid_targets.add(dst)
        return valid_targets

    exiftool_bin = EXIFTOOL_BIN or shutil.which("exiftool")
    if not exiftool_bin:
        return valid_targets

    valid_targets, remaining = _batch_exif_stay_open(pairs, exiftool_bin, kind, integrity)
    if remaining:
        valid_targets.update(_batch_exif_with_argfile(remaining, exiftool_bin, kind, integrity))
    return valid_targets


def recover_stale_exif_backups(directory: Path) -> None:
    """Restore any original JPEGs left in temporary EXIF backup folders after an interrupted run."""
    try:
        entries = list(directory.iterdir())
    except OSError:
        return
    for entry in entries:
        if entry.is_dir() and entry.name.startswith(".ccp_exif_src_"):
            try:
                for backup in entry.iterdir():
                    if backup.is_file():
                        dest = directory / backup.name
                        # The backup is the original JPEG. A replacement may have been
                        # written just before a crash, but it is safe to regenerate;
                        # dropping this backup would permanently discard the original.
                        backup.replace(dest)
                entry.rmdir()
            except OSError:
                pass


# ==================================================
# BATCH QUEUE & PATH PARSING
# ==================================================


def compute_anchor_dir(roots: list[Path]) -> Path:
    """Return a writable anchor folder for checkpoints and logs across queued directories."""
    if not roots:
        return Path.cwd().resolve()
    if len(roots) == 1:
        return roots[0]
    try:
        common = Path(os.path.commonpath([str(r) for r in roots])).resolve()
        # Avoid drive/filesystem roots where write permissions may be restricted
        if common.is_dir() and common != common.parent:
            return common
    except ValueError:
        pass
    return roots[0]


def parse_dropped_paths(raw: str) -> list[str]:
    """Parse one or more folder/file paths entered or dragged-and-dropped into the terminal."""
    text = raw.strip()
    if not text:
        return []
    # Strip PowerShell drag-and-drop invocation prefix if present
    if text.startswith("& "):
        text = text[2:].strip()

    unquoted = text.strip('"').strip("'")
    if unquoted and Path(unquoted).expanduser().exists():
        return [unquoted]

    if os.name == "nt":
        pattern = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')
        tokens = [
            val
            for match in pattern.finditer(text)
            if (val := (match.group(1) or match.group(2) or match.group(3)))
        ]
        # Preserve single unquoted mistyped path containing spaces for cleaner error feedback
        if (
            '"' not in text
            and "'" not in text
            and len(tokens) > 1
            and not any(Path(tok).expanduser().exists() for tok in tokens)
        ):
            return [text]
        return tokens

    unescaped = re.sub(r"\\(.)", r"\1", unquoted)
    if unescaped and Path(unescaped).expanduser().exists():
        return [unescaped]
    try:
        return [tok for tok in shlex.split(text, posix=True) if tok]
    except ValueError:
        return [unquoted] if unquoted else []


def resolve_batch_input_folders(raw: str) -> tuple[list[Path], list[str]]:
    """Convert raw entered/drag-and-dropped input into existing directory Paths and invalid entries."""
    valid_roots: list[Path] = []
    invalid: list[str] = []
    for piece in parse_dropped_paths(raw):
        cleaned = piece.strip().strip('"').strip("'")
        if not cleaned:
            continue
        candidate = Path(cleaned).expanduser()
        if candidate.is_file():
            resolved = candidate.parent.resolve()
        elif candidate.is_dir():
            resolved = candidate.resolve()
        else:
            invalid.append(cleaned)
            continue
        if resolved not in valid_roots:
            valid_roots.append(resolved)
    return valid_roots, invalid


def append_folders_to_queue(
    new_roots: list[Path],
    discovered_dirs: list[Path],
    selected_dirs: list[Path],
    stats_map: dict[Path, FolderStats],
) -> tuple[int, int, int]:
    """Scan new_roots and append any newly discovered media folders to the conversion queue.

    Returns (added_folders, added_files, added_bytes).
    """
    found, new_stats = discover_media_dirs_with_stats(new_roots)
    added_folders = 0
    added_files = 0
    added_bytes = 0
    for folder in found:
        st = new_stats[folder]
        stats_map[folder] = st
        if folder not in discovered_dirs:
            discovered_dirs.append(folder)
            added_folders += 1
            added_files += st.total
            added_bytes += st.total_bytes
        if folder not in selected_dirs:
            selected_dirs.append(folder)
    return added_folders, added_files, added_bytes


def subpage_batch_queue(
    discovered_dirs: list[Path],
    selected_dirs: list[Path],
    stats_map: dict[Path, FolderStats],
) -> tuple[Path, list[Path], list[Path]]:
    """Interactive Batch Mode sub-page to enter paths or drag-and-drop folders into a conversion queue."""
    queue_discovered = list(discovered_dirs)
    queue_selected = list(selected_dirs)
    message = ""

    while True:
        clear_screen()
        print_header()
        stats = aggregate_stats(queue_selected, stats_map)
        print(
            f"Sub-Page: Batch Mode — Folder Queue ({len(queue_selected)} queued, "
            f"{stats.total} files, {format_size(stats.total_bytes)})"
        )
        print()
        if queue_selected:
            for idx, folder in enumerate(queue_selected, start=1):
                st = stats_map.get(folder) or scan_folder_stats(folder)
                print(f"  {idx}. {folder} ({st.total} files, {format_size(st.total_bytes)})")
        else:
            print("  (Queue is empty)")
        print()
        print("Enter folder path(s) or drag & drop folder(s) here to add to the queue.")
        print("Commands:  R <num...> (Remove)  |  C (Clear queue)  |  A (Add current dir)  |  Enter (Done)")
        if message:
            print(f"\n> {message}")
            message = ""
        print()

        raw = input("Queue Path / Command [Enter = Done]: ").strip()
        if not raw:
            anchor = compute_anchor_dir(queue_selected if queue_selected else queue_discovered)
            return anchor, queue_discovered, queue_selected

        low = raw.lower()
        if low == "c" and not Path(raw).exists():
            queue_discovered.clear()
            queue_selected.clear()
            message = "Queue cleared."
            continue

        if low == "a" and not Path(raw).exists():
            cwd = Path.cwd().resolve()
            af, afl, ab = append_folders_to_queue([cwd], queue_discovered, queue_selected, stats_map)
            message = (
                f"Added {af} media folder(s) from current directory ({afl} files, {format_size(ab)})."
                if af
                else "No new media folders found in current directory."
            )
            continue

        if (low == "r" or low.startswith("r ")) and not Path(raw).exists():
            if not queue_selected:
                message = "Queue is already empty."
                continue
            rem_part = raw[1:].strip() if low.startswith("r ") else input("Remove queue number(s) (e.g. 1 3): ").strip()
            tokens = [t for t in re.split(r"[\s,;]+", rem_part) if t]
            if not tokens or any(not t.isdigit() or not (1 <= int(t) <= len(queue_selected)) for t in tokens):
                message = f"Enter valid queue number(s) between 1 and {len(queue_selected)}."
                continue
            drop_targets = {queue_selected[int(t) - 1] for t in tokens}
            queue_selected = [f for f in queue_selected if f not in drop_targets]
            queue_discovered = [f for f in queue_discovered if f not in drop_targets]
            message = f"Removed {len(drop_targets)} folder(s) from queue."
            continue

        roots, invalid = resolve_batch_input_folders(raw)
        parts: list[str] = []
        if roots:
            af, afl, ab = append_folders_to_queue(roots, queue_discovered, queue_selected, stats_map)
            if af:
                parts.append(f"Added {af} folder(s) ({afl} files, {format_size(ab)})")
            else:
                parts.append("No new supported media found in entered path(s)")
        if invalid:
            parts.append("Not found: " + ", ".join(invalid))
        message = " | ".join(parts) if parts else "No valid folder path entered."


# ==================================================
# INTERACTIVE CONFIGURATION & CLI PARSING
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
            "audio_channel_mode": "stereo",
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
            "audio_channel_mode": "stereo",
            "raw_compress": False,
            "raw_delete_original": False,
            "rename_profile": "date",
        },
    ),
}


def parse_cli_args(argv: list[str] | None = None) -> tuple[str | None, list[str]]:
    """Parse optional --preset <0|1|2|3|4> flag while keeping drag-and-drop paths verbatim."""
    args = list(sys.argv[1:] if argv is None else argv)
    preset_key: str | None = None
    path_args: list[str] = []
    end_of_flags = False
    idx = 0

    while idx < len(args):
        tok = args[idx]
        if not end_of_flags and tok == "--":
            end_of_flags = True
            idx += 1
            continue
        if not end_of_flags and tok == "--preset":
            if idx + 1 >= len(args):
                raise ValueError(
                    f"Missing value after --preset. Expected one of: {', '.join(VALID_PRESET_KEYS)}."
                )
            val = args[idx + 1].strip()
            if val not in VALID_PRESET_KEYS:
                raise ValueError(
                    f"Invalid --preset value '{val}'. Expected one of: {', '.join(VALID_PRESET_KEYS)}."
                )
            preset_key = val
            idx += 2
            continue
        if not end_of_flags and tok.startswith("--preset="):
            val = tok.split("=", 1)[1].strip()
            if val not in VALID_PRESET_KEYS:
                raise ValueError(
                    f"Invalid --preset value '{val}'. Expected one of: {', '.join(VALID_PRESET_KEYS)}."
                )
            preset_key = val
            idx += 1
            continue
        path_args.append(tok)
        idx += 1

    return preset_key, path_args


def resolve_input_roots(argv: list[str] | None = None) -> tuple[Path, list[Path]]:
    """Resolve target directory directly from drag-and-drop CLI args or current working directory."""
    args = sys.argv[1:] if argv is None else argv
    if not args:
        cwd = Path.cwd().resolve()
        return cwd, [cwd]

    roots: list[Path] = []
    for raw in args:
        cleaned = raw.strip().strip('"').strip("'")
        if not cleaned:
            continue
        candidate = Path(cleaned).expanduser()
        if candidate.is_file():
            resolved = candidate.parent.resolve()
        elif candidate.is_dir():
            resolved = candidate.resolve()
        else:
            raise FileNotFoundError(f"Dragged/target path does not exist: {candidate}")
        if resolved not in roots:
            roots.append(resolved)

    if not roots:
        cwd = Path.cwd().resolve()
        return cwd, [cwd]

    return compute_anchor_dir(roots), roots


def subpage_select_folders(
    root: Path,
    discovered: list[Path],
    current: list[Path],
    stats_map: dict[Path, FolderStats],
) -> list[Path]:
    """Optional sub-page for selecting specific subfolders when multiple folders contain media."""
    selected = set(current)
    status_note = ""
    while True:
        clear_screen()
        print_header()
        print(f"Sub-Page: Select Folders ({len(selected)}/{len(discovered)} selected)")
        print(f"Root: {root}\n")
        for idx, folder in enumerate(discovered, start=1):
            mark = "x" if folder in selected else " "
            try:
                rel = "." if folder == root else str(folder.relative_to(root))
            except ValueError:
                rel = str(folder)
            st = stats_map.get(folder) or scan_folder_stats(folder)
            print(f"  [{mark}] {idx}. {rel} ({st.total} files, {format_size(st.total_bytes)})")
        print()
        print("  A. Select All")
        print("  N. Unselect All")
        print("  Enter. Done")
        if status_note:
            print(f"\n> {status_note}\n")
            status_note = ""
        raw = input("Toggle folder numbers (e.g. 1 3): ").strip().lower()
        if not raw:
            if selected:
                return [d for d in discovered if d in selected]
            status_note = "Select at least one folder."
            continue
        if raw == "a":
            selected = set(discovered)
            continue
        if raw == "n":
            selected.clear()
            continue
        tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
        if not tokens or any(not t.isdigit() or not (1 <= int(t) <= len(discovered)) for t in tokens):
            status_note = f"Enter folder numbers (1-{len(discovered)}), A, N, or press Enter."
            continue
        for t in tokens:
            folder = discovered[int(t) - 1]
            if folder in selected:
                selected.remove(folder)
            else:
                selected.add(folder)


def subpage_select_steps(current_steps: tuple[str, ...], stats: FolderStats) -> tuple[str, ...]:
    """Optional sub-page for enabling/disabling individual pipeline steps."""
    selected = set(current_steps)
    status_note = ""
    hints = {
        "convert": f"{stats.mov} MOV",
        "compress": f"{stats.jpg} JPG, {stats.png} PNG (JXL)",
        "rename": f"{stats.total} file(s)",
        "raw": f"{stats.compressible_raw} RAW",
        "move": f"{stats.mov + stats.mp4} video, {stats.raw} RAW",
    }
    while True:
        clear_screen()
        print_header()
        print("Sub-Page: Select Steps to Run\n")
        for idx, step in enumerate(STEP_KEYS, start=1):
            mark = "x" if step in selected else " "
            print(f"  [{mark}] {idx}. {STEP_LABELS[step]:<36} ({hints[step]})")
        print()
        print("  A. All Steps")
        print("  N. Clear")
        print("  Enter. Done")
        if status_note:
            print(f"\n> {status_note}\n")
            status_note = ""
        raw = input("Toggle step numbers (e.g. 1 2): ").strip().lower()
        if not raw:
            if selected:
                return tuple(s for s in STEP_KEYS if s in selected)
            status_note = "Select at least one step."
            continue
        if raw == "a":
            selected = set(STEP_KEYS)
            continue
        if raw == "n":
            selected.clear()
            continue
        tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
        if not tokens or any(not t.isdigit() or not (1 <= int(t) <= len(STEP_KEYS)) for t in tokens):
            status_note = f"Enter step numbers (1-{len(STEP_KEYS)}), A, N, or press Enter."
            continue
        for t in tokens:
            step = STEP_KEYS[int(t) - 1]
            if step in selected:
                selected.remove(step)
            else:
                selected.add(step)


def subpage_runtime_options(
    settings: AppSettings,
    sys_profile: SystemProfile | None = None,
    status_out: list[str] | None = None,
) -> AppSettings:
    """Optional sub-page to configure and permanently save Hardware, Codec, Load Limits, Workers, and Runtime options."""
    backend_cycle = (
        ["auto", "videotoolbox", "cpu"]
        if sys.platform == "darwin"
        else ["auto", "qsv", "nvenc", "amf", "cpu"]
    )
    codec_cycle = ["h264", "h265", "av1"]
    cp_cycle = ["speed", "accuracy", "off"]
    telemetry_presets: list[tuple[str, tuple[str, ...]]] = [
        ("files/s + ETA (Default)", ()),
        ("files/s + MB/s + CPU", ("mb", "cpu")),
        ("Full (MB/s + Mbps + CPU + GPU)", ("mb", "mbps", "cpu", "gpu")),
    ]

    backend = settings.vcodec_backend
    explicit_enc = settings.vcodec_explicit
    vcodec_family = settings.video_codec
    cp_mode = settings.checkpoint_mode
    integrity = settings.integrity_check
    always_log = settings.always_save_log
    metrics = settings.progress_metrics
    auto_detect = settings.auto_detect
    smart_storage_sense = settings.smart_storage_sense
    video_faststart = settings.video_faststart
    delete_orig_mov = settings.delete_orig_mov
    cpu_load_limit = settings.cpu_load_limit
    gpu_load_limit = settings.gpu_load_limit
    max_workers = settings.max_workers
    status_note = ""

    while True:
        clear_screen()
        print_header()
        print("Sub-Page: Runtime Options (Saved Permanently to Script)\n")
        if explicit_enc:
            hw_label = explicit_enc
        elif backend == "auto" and sys_profile is not None and sys_profile.probed:
            det_name = BACKEND_LABELS.get(sys_profile.detected_backend, sys_profile.detected_backend)
            hw_label = f"Auto (Detected: {det_name})"
        else:
            hw_label = BACKEND_LABELS.get(backend, backend)
        codec_label = VIDEO_CODEC_LABELS.get(vcodec_family, vcodec_family)
        cp_label = "speed (10s batch)" if cp_mode == "speed" else cp_mode
        tel_label = "files/s + ETA" if not metrics else "files/s + " + ", ".join(m.upper() for m in metrics)
        worker_label = "Auto (Maximum)" if max_workers == 0 else str(max_workers)
        print(f"  1. Hardware Backend:    {hw_label}")
        print(f"  2. Default Video Codec: {codec_label}")
        print(f"  3. Checkpoint Mode:     {cp_label}")
        print(f"  4. Integrity Check:     {'on' if integrity else 'off'}")
        print(f"  5. Always Save Log:     {'on (auto-save after run)' if always_log else 'off (ask Y/N)'}")
        print(f"  6. Live Telemetry:      {tel_label}")
        print(f"  7. Auto-Detect System:  {'on' if auto_detect else 'off'}")
        print(f"  8. CPU Load Limit:      {cpu_load_limit}%")
        print(f"  9. GPU Load Limit:      {gpu_load_limit}%")
        print(f" 10. Max Workers:         {worker_label}")
        print(f" 11. Smart Storage Sense: {'on' if smart_storage_sense else 'off (default)'}")
        print(f" 12. Video Faststart:     {'on (web streaming)' if video_faststart else 'off (default, less TBW)'}")
        print(f" 13. Delete Orig MOV:     {'on (delete after verified MP4)' if delete_orig_mov else 'off (default, keep .MOV)'}")
        print()
        if status_note:
            print(f"> {status_note}\n")
            status_note = ""
        print("  Enter. Save & Done")
        raw = input("Select option (1-13): ").strip()
        if not raw:
            updated_settings = AppSettings(
                vcodec_backend=backend,
                vcodec_explicit=explicit_enc,
                video_codec=vcodec_family,
                checkpoint_mode=cp_mode,
                progress_metrics=metrics,
                integrity_check=integrity,
                always_save_log=always_log,
                auto_detect=auto_detect,
                smart_storage_sense=smart_storage_sense,
                video_faststart=video_faststart,
                delete_orig_mov=delete_orig_mov,
                cpu_load_limit=cpu_load_limit,
                gpu_load_limit=gpu_load_limit,
                max_workers=max_workers,
                default_steps=settings.default_steps,
                default_photo_mode=settings.default_photo_mode,
                default_jxl_delete=settings.default_jxl_delete,
                default_video_rate_mode=settings.default_video_rate_mode,
                default_video_bitrate=settings.default_video_bitrate,
                default_video_crf=settings.default_video_crf,
                default_audio_channel=settings.default_audio_channel,
                default_audio_codec=settings.default_audio_codec,
                default_audio_bitrate=settings.default_audio_bitrate,
                default_pcm_bits=settings.default_pcm_bits,
                default_raw_mode=settings.default_raw_mode,
                default_rename_profile=settings.default_rename_profile,
                default_event_name=settings.default_event_name,
                warnings=(),
            )
            changed = (
                backend != settings.vcodec_backend
                or explicit_enc != settings.vcodec_explicit
                or vcodec_family != settings.video_codec
                or cp_mode != settings.checkpoint_mode
                or integrity != settings.integrity_check
                or always_log != settings.always_save_log
                or metrics != settings.progress_metrics
                or auto_detect != settings.auto_detect
                or smart_storage_sense != settings.smart_storage_sense
                or video_faststart != settings.video_faststart
                or delete_orig_mov != settings.delete_orig_mov
                or cpu_load_limit != settings.cpu_load_limit
                or gpu_load_limit != settings.gpu_load_limit
                or max_workers != settings.max_workers
            )
            if changed:
                ok, detail = save_runtime_options_to_script(updated_settings)
                if ok:
                    msg = f"Runtime options saved permanently to {detail}."
                else:
                    msg = f"WARNING: Applied for this run, but could not save to file: {detail}"
                if status_out is not None:
                    status_out.append(msg)
            return updated_settings
        if raw == "1":
            explicit_enc = None
            idx = (backend_cycle.index(backend) + 1) % len(backend_cycle) if backend in backend_cycle else 0
            backend = backend_cycle[idx]
        elif raw == "2":
            idx = (codec_cycle.index(vcodec_family) + 1) % len(codec_cycle) if vcodec_family in codec_cycle else 0
            vcodec_family = codec_cycle[idx]
        elif raw == "3":
            idx = (cp_cycle.index(cp_mode) + 1) % len(cp_cycle) if cp_mode in cp_cycle else 0
            cp_mode = cp_cycle[idx]
        elif raw == "4":
            integrity = not integrity
        elif raw == "5":
            always_log = not always_log
        elif raw == "6":
            preset_tuples = [p[1] for p in telemetry_presets]
            idx = (preset_tuples.index(metrics) + 1) % len(preset_tuples) if metrics in preset_tuples else 0
            metrics = preset_tuples[idx]
        elif raw == "7":
            auto_detect = not auto_detect
        elif raw == "8":
            cpu_load_limit = ask_int_range(
                f"Enter CPU Load Limit in % (10-100) [{cpu_load_limit}]: ",
                10,
                100,
                cpu_load_limit,
            )
        elif raw == "9":
            gpu_load_limit = ask_int_range(
                f"Enter GPU Load Limit in % (10-100) [{gpu_load_limit}]: ",
                10,
                100,
                gpu_load_limit,
            )
        elif raw == "10":
            max_workers = ask_int_range(
                f"Enter Max Workers (0 = Auto/Max, 1-128) [{max_workers}]: ",
                0,
                128,
                max_workers,
            )
        elif raw == "11":
            smart_storage_sense = not smart_storage_sense
        elif raw == "12":
            video_faststart = not video_faststart
        elif raw == "13":
            delete_orig_mov = not delete_orig_mov
        else:
            status_note = "Enter 1-13 to change an option, or press Enter to save and return."
            time.sleep(0.7)


def format_default_photo_label(mode: str, jxl_delete: bool) -> str:
    _, label = PHOTO_MODE_META.get(mode, (None, "Skip"))
    if mode in {"jxl_lossless", "jxl_lossy"}:
        return f"{label} ({'Delete' if jxl_delete else 'Keep'} Original)"
    return label


def format_default_video_quality_label(rate_mode: str, bitrate: str, crf: int) -> str:
    if rate_mode == "crf":
        return f"CRF {crf}"
    return f"Bitrate {bitrate.replace('M', ' Mbps')}"


def format_default_audio_label(ch_mode: str, codec: str, bitrate: str, pcm_bits: int) -> str:
    ch_label = AUDIO_CHANNEL_LABELS.get(ch_mode, ch_mode)
    if ch_mode == "delete":
        return ch_label
    ac_label = AUDIO_CODEC_LABELS.get(codec, codec.upper())
    if codec == "pcm":
        return f"{ch_label} | {ac_label} {pcm_bits}-bit"
    if codec == "flac":
        return f"{ch_label} | {ac_label}"
    return f"{ch_label} | {ac_label} {bitrate.replace('k', ' Kbps')}"


def format_default_summary_line(settings: AppSettings) -> str:
    photo_s = format_default_photo_label(settings.default_photo_mode, settings.default_jxl_delete)
    codec_s = VIDEO_CODEC_LABELS.get(settings.video_codec, settings.video_codec.upper())
    rate_s = format_default_video_quality_label(
        settings.default_video_rate_mode, settings.default_video_bitrate, settings.default_video_crf
    )
    _, _, raw_s = RAW_MODE_META.get(settings.default_raw_mode, (False, False, "Skip"))
    ren_s = settings.default_rename_profile
    if ren_s in {"date_event", "event"} and settings.default_event_name:
        ren_s = f"{ren_s} ({settings.default_event_name})"
    return f"{photo_s}, {codec_s} {rate_s}, {raw_s}, Rename: {ren_s}"


def build_config_from_app_defaults(
    target_dir: Path,
    target_dirs: tuple[Path, ...],
    run_steps: tuple[str, ...],
    settings: AppSettings,
) -> Config:
    """Create a Config object populated with the user's saved AppSettings defaults."""
    jpeg_q, photo_label = PHOTO_MODE_META.get(settings.default_photo_mode, (None, "Skip"))
    raw_compress, raw_del, _ = RAW_MODE_META.get(settings.default_raw_mode, (False, False, "Skip"))
    if settings.default_video_rate_mode == "crf":
        v_qual = {18: "CRF High Quality", 23: "CRF Balanced", 28: "CRF Compact"}.get(
            settings.default_video_crf, "CRF Custom"
        )
    else:
        v_qual = {
            "6M": "Standard",
            "12M": "High",
            "24M": "Higher",
            "50M": "Ultra",
            "100M": "Maximum",
        }.get(settings.default_video_bitrate, "Custom Bitrate")

    return Config(
        target_dir=target_dir,
        target_dirs=target_dirs,
        run_steps=run_steps,
        photo_mode=settings.default_photo_mode,
        jpeg_q=jpeg_q,
        photo_label=photo_label,
        jxl_delete_original=settings.default_jxl_delete,
        video_codec_family=settings.video_codec,
        video_rate_mode=settings.default_video_rate_mode,
        video_bitrate=settings.default_video_bitrate,
        video_crf=settings.default_video_crf,
        video_quality=v_qual,
        video_faststart=settings.video_faststart,
        delete_orig_mov=settings.delete_orig_mov,
        audio_channel_mode=settings.default_audio_channel,
        audio_codec=settings.default_audio_codec,
        audio_bitrate=settings.default_audio_bitrate,
        pcm_bit_depth=settings.default_pcm_bits,
        raw_compress=raw_compress,
        raw_delete_original=raw_del,
        rename_profile=settings.default_rename_profile,
        event_name=settings.default_event_name or None,
    )


def _prompt_audio_submenu(
    cfg: Config,
    action: str,
    status_out: list[str] | None = None,
) -> None:
    """Shared interactive screen for Audio Routing, Audio Codec, and Audio Bitrate / PCM Bit Depth."""
    if action == "audio_routing":
        clear_screen()
        print_header()
        print("Custom Setup — Audio Routing (Advanced)\n")
        print("  1. Mono Left       - Use Left channel only")
        print("  2. Mono Right      - Use Right channel only")
        print("  3. Standard Stereo - Keep original Left & Right channels")
        print("  4. Reverse Stereo  - Swap Left and Right channels")
        print("  5. Delete Sound    - Remove audio track completely")
        print()
        audio_ch_options = {
            "1": "mono_left",
            "2": "mono_right",
            "3": "stereo",
            "4": "reverse_stereo",
            "5": "delete",
        }
        rev_ch = {v: k for k, v in audio_ch_options.items()}
        def_ch = rev_ch.get(cfg.audio_channel_mode, "1")
        cfg.audio_channel_mode = audio_ch_options[
            ask_choice(f"Audio Routing [{def_ch}]: ", audio_ch_options, default=def_ch)
        ]
        return

    if action == "audio_codec":
        if cfg.audio_channel_mode == "delete":
            msg = "Audio is currently set to Delete Sound. Change Audio Routing first."
            if status_out is not None:
                status_out.append(msg)
            return
        clear_screen()
        print_header()
        print("Custom Setup — Audio Codec (Advanced) [MP4 Compatible, Original Sample Rate]\n")
        print("  1. AAC  - Standard MP4 audio")
        print("  2. PCM  - Uncompressed lossless (16-bit / 24-bit)")
        print("  3. FLAC - Compressed lossless")
        print("  4. Opus - High-efficiency compressed audio")
        print("  5. MP3  - Legacy MP4 compatible audio")
        print()
        acodec_options = {
            "1": "aac",
            "2": "pcm",
            "3": "flac",
            "4": "libopus",
            "5": "libmp3lame",
        }
        rev_ac = {v: k for k, v in acodec_options.items()}
        def_ac = rev_ac.get(cfg.audio_codec, "1")
        cfg.audio_codec = acodec_options[ask_choice(f"Audio Codec [{def_ac}]: ", acodec_options, default=def_ac)]
        return

    if action == "audio_bitrate":
        if cfg.audio_channel_mode == "delete":
            msg = "Audio is currently set to Delete Sound. Change Audio Routing first."
            if status_out is not None:
                status_out.append(msg)
            return
        if cfg.audio_codec == "pcm":
            clear_screen()
            print_header()
            print("Custom Setup — PCM Bit Depth (Advanced) [Original Sample Rate]\n")
            print("  1. 16-bit PCM (pcm_s16le)")
            print("  2. 24-bit PCM (pcm_s24le)")
            print()
            pcm_options = {"1": 16, "2": 24}
            def_pcm = "2" if cfg.pcm_bit_depth == 24 else "1"
            cfg.pcm_bit_depth = pcm_options[ask_choice(f"PCM Bit Depth [{def_pcm}]: ", pcm_options, default=def_pcm)]
            return
        if cfg.audio_codec == "flac":
            msg = "FLAC is compressed lossless and does not use a fixed bitrate."
            if status_out is not None:
                status_out.append(msg)
            return
        clear_screen()
        print_header()
        print(f"Custom Setup — Audio Bitrate (Advanced) [{AUDIO_CODEC_LABELS[cfg.audio_codec]}, Original Sample Rate]\n")
        print("  1. 128 Kbps")
        print("  2. 160 Kbps")
        print("  3. 192 Kbps")
        print("  4. 256 Kbps")
        print("  5. 320 Kbps")
        print("  6. Custom (Enter 128 to 320 Kbps)")
        print()
        abitrate_options = {
            "1": "128k",
            "2": "160k",
            "3": "192k",
            "4": "256k",
            "5": "320k",
            "6": "custom",
        }
        rev_ab = {v: k for k, v in abitrate_options.items() if v != "custom"}
        def_ab = rev_ab.get(cfg.audio_bitrate, "3")
        ab_choice = ask_choice(f"Audio Bitrate [{def_ab}]: ", abitrate_options, default=def_ab)
        if abitrate_options[ab_choice] == "custom":
            cur_kbps = int(cfg.audio_bitrate[:-1]) if cfg.audio_bitrate[:-1].isdigit() else 192
            kbps_val = ask_int_range(f"Enter Audio Bitrate in Kbps (128-320) [{cur_kbps}]: ", 128, 320, cur_kbps)
            cfg.audio_bitrate = f"{kbps_val}k"
        else:
            cfg.audio_bitrate = abitrate_options[ab_choice]


def subpage_default_settings(
    settings: AppSettings,
    stats: FolderStats,
    sys_profile: SystemProfile | None = None,
    status_out: list[str] | None = None,
) -> AppSettings:
    """Front-menu sub-page allowing the user to configure and overwrite all app default settings permanently."""
    cur = AppSettings(
        vcodec_backend=settings.vcodec_backend,
        vcodec_explicit=settings.vcodec_explicit,
        video_codec=settings.video_codec,
        checkpoint_mode=settings.checkpoint_mode,
        progress_metrics=settings.progress_metrics,
        integrity_check=settings.integrity_check,
        always_save_log=settings.always_save_log,
        auto_detect=settings.auto_detect,
        smart_storage_sense=settings.smart_storage_sense,
        video_faststart=settings.video_faststart,
        delete_orig_mov=settings.delete_orig_mov,
        cpu_load_limit=settings.cpu_load_limit,
        gpu_load_limit=settings.gpu_load_limit,
        max_workers=settings.max_workers,
        default_steps=settings.default_steps,
        default_photo_mode=settings.default_photo_mode,
        default_jxl_delete=settings.default_jxl_delete,
        default_video_rate_mode=settings.default_video_rate_mode,
        default_video_bitrate=settings.default_video_bitrate,
        default_video_crf=settings.default_video_crf,
        default_audio_channel=settings.default_audio_channel,
        default_audio_codec=settings.default_audio_codec,
        default_audio_bitrate=settings.default_audio_bitrate,
        default_pcm_bits=settings.default_pcm_bits,
        default_raw_mode=settings.default_raw_mode,
        default_rename_profile=settings.default_rename_profile,
        default_event_name=settings.default_event_name,
        warnings=(),
    )
    status_note = ""

    while True:
        clear_screen()
        print_header()
        print("Sub-Page: Default Settings (Overwrite App Defaults)\n")
        photo_desc = format_default_photo_label(cur.default_photo_mode, cur.default_jxl_delete)
        codec_desc = VIDEO_CODEC_LABELS.get(cur.video_codec, cur.video_codec.upper())
        vqual_desc = format_default_video_quality_label(
            cur.default_video_rate_mode, cur.default_video_bitrate, cur.default_video_crf
        )
        audio_desc = format_default_audio_label(
            cur.default_audio_channel, cur.default_audio_codec, cur.default_audio_bitrate, cur.default_pcm_bits
        )
        _, _, raw_desc = RAW_MODE_META.get(cur.default_raw_mode, (False, False, "Skip"))
        ren_desc = cur.default_rename_profile + (
            f" ({cur.default_event_name})"
            if cur.default_rename_profile in {"date_event", "event"} and cur.default_event_name
            else ""
        )
        steps_desc = (
            "All 5 steps" if cur.default_steps == STEP_KEYS else ", ".join(STEP_SHORT_LABELS[s] for s in cur.default_steps)
        )
        hw_desc = cur.vcodec_explicit if cur.vcodec_explicit else BACKEND_LABELS.get(cur.vcodec_backend, cur.vcodec_backend)
        rt_desc = (
            f"{hw_desc} | {format_load_limits_label(cur.cpu_load_limit, cur.gpu_load_limit, cur.max_workers)} "
            f"| CP: {cur.checkpoint_mode} | Integrity: {'on' if cur.integrity_check else 'off'} "
            f"| Storage Sense: {'on' if cur.smart_storage_sense else 'off'} "
            f"| Faststart: {'on' if cur.video_faststart else 'off'} "
            f"| Del MOV: {'on' if cur.delete_orig_mov else 'off'}"
        )

        print(f"  1. Default Photo Mode:    {photo_desc}")
        print(f"  2. Default Video Codec:   {codec_desc}")
        print(f"  3. Default Video Quality: {vqual_desc}")
        print(f"  4. Default Video Audio:   {audio_desc}")
        print(f"  5. Default RAW Mode:      {raw_desc}")
        print(f"  6. Default Rename:        {ren_desc}")
        print(f"  7. Default Steps:         {steps_desc}")
        print(f"  8. Hardware & Runtime:    {rt_desc}")
        print()
        print("  9. Reset All to Factory Defaults")
        print("  Enter. Save & Overwrite App Defaults")
        print()
        if status_note:
            print(f"> {status_note}\n")
            status_note = ""

        menu_opts = {
            "1": "photo",
            "2": "vcodec",
            "3": "vquality",
            "4": "vaudio",
            "5": "raw",
            "6": "rename",
            "7": "steps",
            "8": "runtime",
            "9": "reset",
        }
        raw = input("Choice [Enter to Save]: ").strip().lower()
        if not raw:
            ok, detail = save_runtime_options_to_script(cur)
            if ok:
                msg = f"Default settings saved and overwritten in {detail}."
            else:
                msg = f"WARNING: Applied for this session, but could not overwrite file: {detail}"
            if status_out is not None:
                status_out.append(msg)
            return cur

        if raw not in menu_opts:
            status_note = "Enter 1-9 to change a default setting, or press Enter to save and overwrite."
            continue

        act = menu_opts[raw]
        if act == "photo":
            clear_screen()
            print_header()
            print("Default Settings — Default Photo Compression\n")
            print("  1. Skip")
            print("  2. JPEG Low")
            print("  3. JPEG Standard")
            print("  4. JPEG XL Lossless (Delete Original)")
            print("  5. JPEG XL Lossless (Keep Original)")
            print("  6. JPEG XL Lossy (Delete Original)")
            print("  7. JPEG XL Lossy (Keep Original)")
            print()
            p_opts = {
                "1": ("skip", True),
                "2": ("jpeg_low", True),
                "3": ("jpeg_standard", True),
                "4": ("jxl_lossless", True),
                "5": ("jxl_lossless", False),
                "6": ("jxl_lossy", True),
                "7": ("jxl_lossy", False),
            }
            cur.default_photo_mode, cur.default_jxl_delete = p_opts[ask_choice("Photo Default [1]: ", p_opts, default="1")]

        elif act == "vcodec":
            clear_screen()
            print_header()
            print("Default Settings — Default Video Codec\n")
            print("  1. H.264 (AVC)")
            print("  2. H.265 (HEVC)")
            print("  3. AV1")
            print()
            vc_opts = {"1": "h264", "2": "h265", "3": "av1"}
            cur.video_codec = vc_opts[ask_choice("Video Codec Default [1]: ", vc_opts, default="1")]

        elif act == "vquality":
            clear_screen()
            print_header()
            print("Default Settings — Default Video Quality\n")
            print("  1. Bitrate: Standard - 6 Mbps")
            print("  2. Bitrate: High     - 12 Mbps")
            print("  3. Bitrate: Higher   - 24 Mbps")
            print("  4. Bitrate: Ultra    - 50 Mbps")
            print("  5. Bitrate: Maximum  - 100 Mbps")
            print("  6. Bitrate: Custom   - Enter 1 to 100 Mbps")
            print("  7. CRF: High Quality (CRF 18)")
            print("  8. CRF: Balanced     (CRF 23)")
            print("  9. CRF: Compact      (CRF 28)")
            print(" 10. CRF: Custom       (Enter 0 to 51)")
            print()
            vq_opts = {
                "1": ("bitrate", "6M", 23),
                "2": ("bitrate", "12M", 23),
                "3": ("bitrate", "24M", 23),
                "4": ("bitrate", "50M", 23),
                "5": ("bitrate", "100M", 23),
                "6": ("bitrate_custom", "25M", 23),
                "7": ("crf", "6M", 18),
                "8": ("crf", "6M", 23),
                "9": ("crf", "6M", 28),
                "10": ("crf_custom", "6M", 23),
            }
            rmode, rbit, rcrf = vq_opts[ask_choice("Video Quality Default [1]: ", vq_opts, default="1")]
            if rmode == "bitrate_custom":
                mbps_val = ask_int_range("Enter Default Bitrate in Mbps (1-100) [25]: ", 1, 100, 25)
                cur.default_video_rate_mode = "bitrate"
                cur.default_video_bitrate = f"{mbps_val}M"
            elif rmode == "crf_custom":
                crf_val = ask_int_range("Enter Default CRF (0-51) [23]: ", 0, 51, 23)
                cur.default_video_rate_mode = "crf"
                cur.default_video_crf = crf_val
            else:
                cur.default_video_rate_mode = rmode
                cur.default_video_bitrate = rbit
                cur.default_video_crf = rcrf

        elif act == "vaudio":
            temp_cfg = build_config_from_app_defaults(Path("."), (Path("."),), STEP_KEYS, cur)
            vaudio_status = ""
            while True:
                clear_screen()
                print_header()
                print("Default Settings — Default Video Audio")
                print(f"Current: {format_audio_summary(temp_cfg)}\n")
                print("  1. Audio Routing (Advanced)")
                print("  2. Audio Codec (Advanced)")
                print("  3. Audio Bitrate / PCM Bit Depth (Advanced)")
                print("  Enter. Done")
                print()
                if vaudio_status:
                    print(f"> {vaudio_status}\n")
                    vaudio_status = ""
                achoice = input("Choice [Enter]: ").strip()
                if not achoice:
                    break
                msg_out: list[str] = []
                if achoice == "1":
                    _prompt_audio_submenu(temp_cfg, "audio_routing", status_out=msg_out)
                elif achoice == "2":
                    _prompt_audio_submenu(temp_cfg, "audio_codec", status_out=msg_out)
                elif achoice == "3":
                    _prompt_audio_submenu(temp_cfg, "audio_bitrate", status_out=msg_out)
                else:
                    vaudio_status = "Enter 1-3 or press Enter to return."
                if msg_out:
                    vaudio_status = msg_out[-1]
            cur.default_audio_channel = temp_cfg.audio_channel_mode
            cur.default_audio_codec = temp_cfg.audio_codec
            cur.default_audio_bitrate = temp_cfg.audio_bitrate
            cur.default_pcm_bits = temp_cfg.pcm_bit_depth

        elif act == "raw":
            clear_screen()
            print_header()
            print("Default Settings — Default RAW Compression\n")
            print("  1. Skip")
            print("  2. Lossy DNG (Keep Original)")
            print("  3. Lossy DNG (Delete Original)")
            print()
            raw_opts = {"1": "skip", "2": "keep", "3": "delete"}
            cur.default_raw_mode = raw_opts[ask_choice("RAW Default [1]: ", raw_opts, default="1")]

        elif act == "rename":
            clear_screen()
            print_header()
            print("Default Settings — Default Rename Profile\n")
            print("  1. Don't Rename")
            print("  2. Sequence (0001, 0002, ... and strip IMG/MVI prefixes)")
            print("  3. Date (YYYYMMDD_HHMMSS, add _01 only for duplicates)")
            print("  4. Date + Event Name (YYYYMMDD_EVENT-NAME)")
            print("  5. Event Name Sequence (EVENT-NAME_0001)")
            print()
            ren_opts = {
                "1": "none",
                "2": "sequence",
                "3": "date",
                "4": "date_event",
                "5": "event",
            }
            cur.default_rename_profile = ren_opts[ask_choice("Rename Default [1]: ", ren_opts, default="1")]
            if cur.default_rename_profile in {"date_event", "event"}:
                print()
                while True:
                    sanitized = sanitize_event_name(input("Default Event name (spaces -> dashes): "))
                    if sanitized:
                        cur.default_event_name = sanitized
                        break
                    print("Event name cannot be empty or contain only invalid filename characters.")
            else:
                cur.default_event_name = ""

        elif act == "steps":
            cur.default_steps = subpage_select_steps(cur.default_steps, stats)

        elif act == "runtime":
            msg_out = []
            updated_rt = subpage_runtime_options(cur, sys_profile=sys_profile, status_out=msg_out)
            cur.vcodec_backend = updated_rt.vcodec_backend
            cur.vcodec_explicit = updated_rt.vcodec_explicit
            cur.video_codec = updated_rt.video_codec
            cur.checkpoint_mode = updated_rt.checkpoint_mode
            cur.progress_metrics = updated_rt.progress_metrics
            cur.integrity_check = updated_rt.integrity_check
            cur.always_save_log = updated_rt.always_save_log
            cur.auto_detect = updated_rt.auto_detect
            cur.smart_storage_sense = updated_rt.smart_storage_sense
            cur.video_faststart = updated_rt.video_faststart
            cur.delete_orig_mov = updated_rt.delete_orig_mov
            cur.cpu_load_limit = updated_rt.cpu_load_limit
            cur.gpu_load_limit = updated_rt.gpu_load_limit
            cur.max_workers = updated_rt.max_workers
            if msg_out:
                status_note = msg_out[-1]

        elif act == "reset":
            cur = factory_default_settings()
            ok, detail = save_runtime_options_to_script(cur)
            if ok:
                status_note = f"All defaults reset to factory values and saved in {detail}."
            else:
                status_note = f"Reset to factory values for this session (could not write file: {detail})."


def format_size(num_bytes: int) -> str:
    """Format a byte count into a human-readable size string."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{num_bytes} B"


def format_video_summary(cfg: Config) -> str:
    codec_name = VIDEO_CODEC_LABELS.get(cfg.video_codec_family, cfg.video_codec_family.upper())
    enc_desc = VCODEC_LABELS.get(cfg.vcodec, cfg.vcodec)
    fb = " [FALLBACK]" if cfg.vcodec_fallback else ""
    if cfg.video_rate_mode == "crf":
        rate_desc = f"{cfg.video_quality} (CRF {cfg.video_crf})"
    else:
        rate_desc = f"{cfg.video_quality} ({cfg.video_bitrate}bps)"
    return f"{codec_name} | {rate_desc} | {enc_desc}{fb}"


def format_audio_summary(cfg: Config) -> str:
    ch_label = AUDIO_CHANNEL_LABELS.get(cfg.audio_channel_mode, cfg.audio_channel_mode)
    if cfg.audio_channel_mode == "delete":
        return ch_label
    ac_label = AUDIO_CODEC_LABELS.get(cfg.audio_codec, cfg.audio_codec.upper())
    if cfg.audio_codec == "pcm":
        detail = f"{cfg.pcm_bit_depth}-bit"
    elif cfg.audio_codec == "flac":
        detail = "Lossless"
    else:
        detail = cfg.audio_bitrate.replace("k", " Kbps")
    return f"{ch_label} | {ac_label} {detail} (Original Sample Rate)"


def print_config_summary(
    cfg: Config,
    stats: FolderStats,
    preset_name: str | None = None,
    warnings: tuple[str, ...] = (),
    clear: bool = True,
) -> None:
    if clear:
        clear_screen()
    print_header()
    if cfg.system_summary:
        print(f"System:           {cfg.system_summary}")
    print(f"Target Folder:    {cfg.target_dir} ({len(cfg.target_dirs)} folder(s), {format_size(stats.total_bytes)})")
    parts = [
        f"{stats.jpg} JPG" if stats.jpg else None,
        f"{stats.png} PNG" if stats.png else None,
        f"{stats.jxl} JXL" if stats.jxl else None,
        f"{stats.raw} RAW" if stats.raw else None,
        f"{stats.mov} MOV" if stats.mov else None,
        f"{stats.mp4} MP4" if stats.mp4 else None,
    ]
    print(f"Detected Files:   {', '.join(p for p in parts if p) or 'None'}")
    print(f"Steps:            {', '.join(STEP_SHORT_LABELS[s] for s in cfg.run_steps)}")
    if preset_name:
        print(f"Preset:           {preset_name}")
    if "compress" in cfg.run_steps:
        if cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}:
            jxl_action = "delete originals" if cfg.jxl_delete_original else "keep originals"
            print(f"Photo Mode:       {cfg.photo_label} ({jxl_action})")
        else:
            print(f"Photo Mode:       {cfg.photo_label}")
    if "convert" in cfg.run_steps and stats.mov:
        fs_label = "on" if cfg.video_faststart else "off"
        mov_orig_label = "delete originals" if cfg.delete_orig_mov else "keep originals"
        print(f"Video Encoding:   {format_video_summary(cfg)} | Faststart: {fs_label}")
        print(
            f"Video Originals:  {mov_orig_label}"
            + (" (WARNING: .MOV unlinked after verified MP4)" if cfg.delete_orig_mov else "")
        )
        print(f"Video Audio:      {format_audio_summary(cfg)}")
    if "raw" in cfg.run_steps:
        if cfg.raw_compress:
            orig = "delete originals" if cfg.raw_delete_original else "keep originals"
            print(f"RAW Compression:  Lossy DNG ({orig})")
        else:
            print("RAW Compression:  Skip")
    if "rename" in cfg.run_steps:
        print(f"Rename Profile:   {cfg.rename_profile}" + (f" ({cfg.event_name})" if cfg.event_name else ""))
    print(f"Load Limits:      {format_load_limits_label(cfg.cpu_load_limit, cfg.gpu_load_limit, cfg.max_workers)}")
    print(
        f"Options:          Checkpoint {cfg.checkpoint_mode} | Integrity {'on' if cfg.integrity_check else 'off'} "
        f"| Auto-Log {'on' if cfg.always_save_log else 'off'} "
        f"| Storage Sense {'on' if cfg.smart_storage_sense else 'off'}"
    )
    for w in warnings:
        print(f"WARNING: {w}")
    if not cfg.has_exiftool:
        print("WARNING: exiftool not found in PATH — EXIF copy & EXIF date sorting will use file timestamps.")
    if cfg.vcodec_fallback and cfg.vcodec_fallback_note:
        print(f"WARNING: {cfg.vcodec_fallback_note}")
    if not cfg.has_ffmpeg and (
        ("convert" in cfg.run_steps and stats.mov > 0)
        or ("compress" in cfg.run_steps and cfg.photo_mode in {"jpeg_low", "jpeg_standard"} and stats.jpg > 0)
        or (
            "compress" in cfg.run_steps
            and cfg.photo_mode == "jxl_lossy"
            and (stats.jpg > 0 or stats.png > 0)
            and not cfg.cjxl_path
        )
    ):
        print("\nERROR: ffmpeg.exe was not found in PATH. Install FFmpeg to convert/compress media.")
    if "compress" in cfg.run_steps and cfg.photo_mode == "jxl_lossless" and not cfg.cjxl_path:
        print("\nERROR: cjxl.exe (libjxl) was not found. Install libjxl to use JPEG XL Lossless Transcoding.")
    if (
        "compress" in cfg.run_steps
        and cfg.photo_mode == "jxl_lossy"
        and (stats.jpg > 0 or stats.png > 0)
        and not cfg.cjxl_path
        and (not cfg.has_ffmpeg or "libjxl" not in get_compiled_ffmpeg_encoders())
    ):
        print("\nERROR: Neither FFmpeg libjxl nor cjxl was found for JPEG XL Lossy encoding.")
    if "raw" in cfg.run_steps and cfg.raw_compress and not cfg.dng_converter:
        print("\nERROR: Adobe DNG Converter was not found. Install it to use RAW compression.")
    print()


def prompt_custom_config(
    target_dir: Path,
    target_dirs: tuple[Path, ...],
    stats: FolderStats,
    run_steps: tuple[str, ...],
    settings: AppSettings,
    sys_profile: SystemProfile | None = None,
) -> Config:
    """Interactive Custom Setup where every menu clears the screen and renders a vertical drop-down list."""
    cfg = build_config_from_app_defaults(target_dir, target_dirs, run_steps, settings)

    need_photo = "compress" in run_steps and (stats.jpg > 0 or stats.png > 0)
    need_video = "convert" in run_steps and stats.mov > 0
    need_raw = "raw" in run_steps and stats.compressible_raw > 0

    if need_photo:
        clear_screen()
        print_header()
        print(f"Custom Setup — Photo Compression ({stats.jpg} JPG, {stats.png} PNG; PNG requires JPEG XL)\n")
        print("  1. Skip")
        if stats.jpg:
            print("  2. JPEG Low (JPG only)")
            print("  3. JPEG Standard (JPG only)")
        print("  4. JPEG XL Lossless (Delete Original)")
        print("  5. JPEG XL Lossless (Keep Original)")
        print("  6. JPEG XL Lossy (Delete Original)")
        print("  7. JPEG XL Lossy (Keep Original)")
        print()
        photo_options: dict[str, tuple[str, str | None, str, bool]] = {
            "1": ("skip", None, "Skip", True),
            "2": ("jpeg_low", "7", "JPEG Low", True),
            "3": ("jpeg_standard", "4", "JPEG Standard", True),
            "4": ("jxl_lossless", None, "JPEG XL Lossless", True),
            "5": ("jxl_lossless", None, "JPEG XL Lossless", False),
            "6": ("jxl_lossy", None, "JPEG XL Lossy", True),
            "7": ("jxl_lossy", None, "JPEG XL Lossy", False),
        }
        if not stats.jpg:
            photo_options.pop("2")
            photo_options.pop("3")
        def_p = "1"
        for k, (pmode, _, _, pdel) in photo_options.items():
            if pmode == cfg.photo_mode and (pmode not in {"jxl_lossless", "jxl_lossy"} or pdel == cfg.jxl_delete_original):
                def_p = k
                break
        pchoice = ask_choice(f"Photo Choice [{def_p}]: ", photo_options, default=def_p)
        cfg.photo_mode, cfg.jpeg_q, cfg.photo_label, cfg.jxl_delete_original = photo_options[pchoice]

    if need_video:
        # 1. Video Codec Selection — show supported hardware/CPU codecs matching previous format
        clear_screen()
        print_header()
        print(f"Custom Setup — Video Codec ({stats.mov} MOV)\n")
        print("Checking supported video codecs...")
        sys.stdout.flush()

        active_backend = settings.vcodec_backend
        supported_codecs: list[tuple[str, str]] = []
        for fam in ("h264", "h265", "av1"):
            ok, enc_desc = check_codec_family_support(active_backend, fam, sys_profile=sys_profile)
            if ok:
                supported_codecs.append((fam, enc_desc))

        if not supported_codecs:
            supported_codecs.append(("h264", f"CPU ({VCODEC_LABELS['libx264']})"))

        clear_screen()
        print_header()
        print(f"Custom Setup — Video Codec ({stats.mov} MOV)\n")

        default_idx = 1
        for idx, (fam, _) in enumerate(supported_codecs, start=1):
            if fam == settings.video_codec:
                default_idx = idx
                break

        codec_choices: dict[str, str] = {}
        for idx, (fam, enc_desc) in enumerate(supported_codecs, start=1):
            key = str(idx)
            codec_choices[key] = fam
            is_def = " (Default)" if idx == default_idx else ""
            print(f"  {key}. {VIDEO_CODEC_LABELS[fam]:<12} [{enc_desc}]{is_def}")
        print()

        cchoice = ask_choice(f"Video Codec [{default_idx}]: ", codec_choices, default=str(default_idx))
        cfg.video_codec_family = codec_choices[cchoice]

        # 2. Unified Video Settings (Bitrate / CRF Mode / Advanced Audio Sub-Menus)
        video_status = ""
        while True:
            clear_screen()
            print_header()
            codec_disp = VIDEO_CODEC_LABELS.get(cfg.video_codec_family, cfg.video_codec_family.upper())
            print(f"Custom Setup — Video Settings ({codec_disp})")
            print(f"Audio: {format_audio_summary(cfg)}\n")
            print("  1. Bitrate: Standard - 6 Mbps")
            print("  2. Bitrate: High     - 12 Mbps")
            print("  3. Bitrate: Higher   - 24 Mbps")
            print("  4. Bitrate: Ultra    - 50 Mbps")
            print("  5. Bitrate: Maximum  - 100 Mbps")
            print("  6. Bitrate: Custom   - Enter 1 to 100 Mbps")
            print("  7. CRF Mode")
            print()
            print("  8. Audio Routing (Advanced)")
            print("  9. Audio Codec (Advanced)")
            print(" 10. Audio Bitrate (Advanced)")
            print()
            if video_status:
                print(f"> {video_status}\n")
                video_status = ""

            video_menu_options = {
                "1": ("bitrate", "6M", "Standard"),
                "2": ("bitrate", "12M", "High"),
                "3": ("bitrate", "24M", "Higher"),
                "4": ("bitrate", "50M", "Ultra"),
                "5": ("bitrate", "100M", "Maximum"),
                "6": ("bitrate_custom", "25M", "Custom Bitrate"),
                "7": ("crf_menu", "", ""),
                "8": ("audio_routing", "", ""),
                "9": ("audio_codec", "", ""),
                "10": ("audio_bitrate", "", ""),
            }
            def_v = (
                "7"
                if cfg.video_rate_mode == "crf"
                else {
                    "6M": "1",
                    "12M": "2",
                    "24M": "3",
                    "50M": "4",
                    "100M": "5",
                }.get(cfg.video_bitrate, "1")
            )
            vchoice = ask_choice(f"Video Settings [{def_v}]: ", video_menu_options, default=def_v)
            vaction, vbit, vlabel = video_menu_options[vchoice]

            if vaction == "bitrate":
                cfg.video_rate_mode = "bitrate"
                cfg.video_bitrate = vbit
                cfg.video_quality = vlabel
                break

            if vaction == "bitrate_custom":
                cur_mbps = int(cfg.video_bitrate[:-1]) if cfg.video_bitrate[:-1].isdigit() else 25
                mbps_val = ask_int_range(f"Enter Bitrate in Mbps (1-100) [{cur_mbps}]: ", 1, 100, cur_mbps)
                cfg.video_rate_mode = "bitrate"
                cfg.video_bitrate = f"{mbps_val}M"
                cfg.video_quality = "Custom Bitrate"
                break

            if vaction == "crf_menu":
                back_to_bitrate = False
                crf_status = ""
                while True:
                    clear_screen()
                    print_header()
                    print(f"Custom Setup — CRF Mode ({codec_disp})")
                    print(f"Audio: {format_audio_summary(cfg)}\n")
                    print("  1. High Quality (CRF 18 - Near Lossless)")
                    print("  2. Balanced     (CRF 23 - Recommended)")
                    print("  3. Compact      (CRF 28 - Smaller Size)")
                    print("  4. Custom       (Enter CRF 0 to 51)")
                    print()
                    print("  5. Audio Routing (Advanced)")
                    print("  6. Audio Codec (Advanced)")
                    print("  7. Audio Bitrate (Advanced)")
                    print("  8. Back to Bitrate Mode")
                    print()
                    if crf_status:
                        print(f"> {crf_status}\n")
                        crf_status = ""
                    crf_options = {
                        "1": ("crf", 18, "CRF High Quality"),
                        "2": ("crf", 23, "CRF Balanced"),
                        "3": ("crf", 28, "CRF Compact"),
                        "4": ("crf_custom", -1, "CRF Custom"),
                        "5": ("audio_routing", 0, ""),
                        "6": ("audio_codec", 0, ""),
                        "7": ("audio_bitrate", 0, ""),
                        "8": ("back", 0, ""),
                    }
                    def_crf_choice = {18: "1", 23: "2", 28: "3"}.get(cfg.video_crf, "2")
                    crf_choice = ask_choice(f"CRF Choice [{def_crf_choice}]: ", crf_options, default=def_crf_choice)
                    crf_act, crf_val, crf_label = crf_options[crf_choice]

                    if crf_act == "back":
                        back_to_bitrate = True
                        break
                    if crf_act in {"audio_routing", "audio_codec", "audio_bitrate"}:
                        msg_out: list[str] = []
                        _prompt_audio_submenu(cfg, crf_act, status_out=msg_out)
                        if msg_out:
                            crf_status = msg_out[-1]
                        continue
                    if crf_act == "crf_custom":
                        crf_val = ask_int_range(
                            f"Enter CRF value (0 = Lossless, 51 = Lowest) [{cfg.video_crf}]: ",
                            0,
                            51,
                            cfg.video_crf,
                        )
                    cfg.video_rate_mode = "crf"
                    cfg.video_crf = crf_val
                    cfg.video_quality = crf_label
                    break

                if back_to_bitrate:
                    continue
                break

            if vaction in {"audio_routing", "audio_codec", "audio_bitrate"}:
                msg_out = []
                _prompt_audio_submenu(cfg, vaction, status_out=msg_out)
                if msg_out:
                    video_status = msg_out[-1]
                continue

    if need_raw:
        clear_screen()
        print_header()
        print(f"Custom Setup — RAW Compression ({stats.compressible_raw} RAW)\n")
        print("  1. Skip")
        print("  2. Lossy DNG (Keep Original)")
        print("  3. Lossy DNG (Delete Original)")
        print()
        raw_options = {
            "1": (False, False),
            "2": (True, False),
            "3": (True, True),
        }
        def_r = "3" if (cfg.raw_compress and cfg.raw_delete_original) else ("2" if cfg.raw_compress else "1")
        rchoice = ask_choice(f"RAW Choice [{def_r}]: ", raw_options, default=def_r)
        cfg.raw_compress, cfg.raw_delete_original = raw_options[rchoice]

    if "rename" in run_steps:
        clear_screen()
        print_header()
        print("Custom Setup — Rename Profile\n")
        print("  1. Don't Rename")
        print("  2. Sequence (0001, 0002, ... and strip IMG/MVI prefixes)")
        print("  3. Date (YYYYMMDD_HHMMSS, add _01 only for duplicates)")
        print("  4. Date + Event Name (YYYYMMDD_EVENT-NAME)")
        print("  5. Event Name Sequence (EVENT-NAME_0001)")
        print()
        rename_options = {
            "1": "none",
            "2": "sequence",
            "3": "date",
            "4": "date_event",
            "5": "event",
        }
        rev_ren = {v: k for k, v in rename_options.items()}
        def_ren = rev_ren.get(cfg.rename_profile, "1")
        cfg.rename_profile = rename_options[ask_choice(f"Rename Choice [{def_ren}]: ", rename_options, default=def_ren)]

        if cfg.rename_profile in {"date_event", "event"}:
            print()
            prompt_ev = (
                f"Event name (spaces -> dashes) [{cfg.event_name}]: "
                if cfg.event_name
                else "Event name (spaces -> dashes): "
            )
            while True:
                raw_ev = input(prompt_ev)
                if not raw_ev.strip() and cfg.event_name:
                    break
                sanitized = sanitize_event_name(raw_ev)
                if sanitized:
                    cfg.event_name = sanitized
                    break
                print("Event name cannot be empty or contain only invalid filename characters.")

    return cfg


def prompt_config(
    target_dir: Path,
    discovered_dirs: list[Path],
    stats_map: dict[Path, FolderStats],
    settings: AppSettings | None = None,
    sys_profile: SystemProfile | None = None,
    forced_preset: str | None = None,
) -> Config:
    """Single-screen Quick-Start launcher (or direct --preset runner) with lazy tool probing."""
    if settings is None:
        settings = load_app_settings()
    if FFMPEG_BIN is None and EXIFTOOL_BIN is None:
        refresh_tool_bins()
    has_ffmpeg = FFMPEG_BIN is not None
    has_exiftool = EXIFTOOL_BIN is not None
    if sys_profile is None:
        sys_profile = detect_system_profile(enabled=settings.auto_detect, has_ffmpeg=has_ffmpeg)

    cur_target_dir = target_dir
    cur_discovered = list(discovered_dirs)
    selected_dirs = list(discovered_dirs)
    run_steps: tuple[str, ...] = settings.default_steps
    status_note = ""

    cached_cjxl: Path | None = None
    cached_dng: Path | None = None
    req_checked = False

    if forced_preset is not None:
        choice = forced_preset
    else:
        # Defer eager tool/version/codec probing when AUTO_DETECT = "off".
        if settings.auto_detect:
            req_report, cached_cjxl, cached_dng = evaluate_system_requirements(sys_profile, has_ffmpeg, has_exiftool)
            req_checked = True
        else:
            req_report = _build_deferred_requirements_report()
        bench_pred = predict_benchmark_score(sys_profile, has_ffmpeg)

        while True:
            stats = aggregate_stats(selected_dirs, stats_map)
            clear_screen()
            print_header(format_compact_system_status(req_report, bench_pred))
            print(
                f"Target Folder:  {cur_target_dir} ({len(selected_dirs)}/{len(cur_discovered)} folder(s), "
                f"{format_size(stats.total_bytes)})"
            )
            parts = [
                f"{stats.jpg} JPG" if stats.jpg else None,
                f"{stats.png} PNG" if stats.png else None,
                f"{stats.jxl} JXL" if stats.jxl else None,
                f"{stats.raw} RAW" if stats.raw else None,
                f"{stats.mov} MOV" if stats.mov else None,
                f"{stats.mp4} MP4" if stats.mp4 else None,
            ]
            print(f"Detected Files: {', '.join(p for p in parts if p) or 'None'}")
            print()
            print("Quick Presets (1-Step Start):")
            print(f"  0. My Default Settings     - {format_default_summary_line(settings)}")
            print("  1. Documentation           - JPEG Low,      Video 6Mbps,  Lossy DNG, Del RAW,  Date Naming")
            print("  2. Documentation Important - JPEG Low,      Video 12Mbps, Lossy DNG, Keep RAW, Date Naming")
            print("  3. High Quality            - JPEG Standard, Video 24Mbps Stereo, Lossy DNG, Keep RAW, Date Naming")
            print("  4. Preserve Quality        - JPEG Skip,     Video 50Mbps Stereo, Skip DNG,  Keep RAW, Date Naming")
            print("  5. Custom Setup... (Default)")
            print()
            print("Optional Sub-Pages:")
            print("  B. Batch Mode (Enter Path / Drag & Drop Folder Queue)")
            print("  D. Default Settings (Set & Overwrite App Defaults)")
            print("  R. System Requirements Check (Tools & Benchmark)")
            print("  S. Select Steps to Run")
            if len(cur_discovered) > 1:
                print("  F. Select Subfolders")
            print("  O. Runtime Options (Codec / Load Limit / Workers / Auto-Detect / Storage Sense / Faststart / CP)")
            print()
            if status_note:
                print(f"> {status_note}\n")
                status_note = ""

            menu_options: dict[str, str] = {
                "0": "default_run",
                "1": "preset_1",
                "2": "preset_2",
                "3": "preset_3",
                "4": "preset_4",
                "5": "custom",
                "b": "sub_batch",
                "d": "sub_defaults",
                "r": "sub_requirements",
                "s": "sub_steps",
                "o": "sub_options",
            }
            if len(cur_discovered) > 1:
                menu_options["f"] = "sub_folders"

            choice = ask_choice("Choice [5]: ", menu_options, default="5")
            action = menu_options[choice]
            if action == "sub_batch":
                cur_target_dir, cur_discovered, selected_dirs = subpage_batch_queue(
                    cur_discovered, selected_dirs, stats_map
                )
                continue
            if action == "sub_defaults":
                prev_def_steps = settings.default_steps
                prev_auto = settings.auto_detect
                msg_out: list[str] = []
                settings = subpage_default_settings(settings, stats, sys_profile=sys_profile, status_out=msg_out)
                if msg_out:
                    status_note = msg_out[-1]
                if run_steps == prev_def_steps:
                    run_steps = settings.default_steps
                if settings.auto_detect != prev_auto:
                    sys_profile = detect_system_profile(enabled=settings.auto_detect, has_ffmpeg=has_ffmpeg)
                    if settings.auto_detect:
                        req_report, cached_cjxl, cached_dng = evaluate_system_requirements(
                            sys_profile, has_ffmpeg, has_exiftool
                        )
                        req_checked = True
                    else:
                        req_report = _build_deferred_requirements_report()
                        req_checked = False
                    bench_pred = predict_benchmark_score(sys_profile, has_ffmpeg)
                continue
            if action == "sub_requirements":
                sys_profile, has_ffmpeg, has_exiftool, req_report, bench_pred = subpage_system_requirements(
                    settings,
                    sys_profile,
                    has_ffmpeg,
                    has_exiftool,
                    req_report=req_report,
                    bench_pred=bench_pred,
                )
                if req_report.items:
                    # Module caches are populated by evaluate_system_requirements() (O(1) retrieval).
                    cached_cjxl = find_cjxl()
                    cached_dng = find_dng_converter()
                    req_checked = True
                continue
            if action == "sub_steps":
                run_steps = subpage_select_steps(run_steps, stats)
                continue
            if action == "sub_folders":
                selected_dirs = subpage_select_folders(cur_target_dir, cur_discovered, selected_dirs, stats_map)
                continue
            if action == "sub_options":
                prev_auto = settings.auto_detect
                msg_out = []
                settings = subpage_runtime_options(settings, sys_profile=sys_profile, status_out=msg_out)
                if msg_out:
                    status_note = msg_out[-1]
                if settings.auto_detect != prev_auto:
                    sys_profile = detect_system_profile(enabled=settings.auto_detect, has_ffmpeg=has_ffmpeg)
                    if settings.auto_detect:
                        req_report, cached_cjxl, cached_dng = evaluate_system_requirements(
                            sys_profile, has_ffmpeg, has_exiftool
                        )
                        req_checked = True
                    else:
                        req_report = _build_deferred_requirements_report()
                        req_checked = False
                    bench_pred = predict_benchmark_score(sys_profile, has_ffmpeg)
                continue
            if not selected_dirs:
                status_note = "Queue is empty. Press B to add at least one folder with supported media."
                continue
            break

    final_dirs = tuple(selected_dirs)
    final_stats = aggregate_stats(final_dirs, stats_map)

    preset_name: str | None = None
    if choice == "0":
        preset_name = "My Default Settings"
        cfg = build_config_from_app_defaults(cur_target_dir, final_dirs, run_steps, settings)
    elif choice in PRESETS:
        preset_name, preset_values = PRESETS[choice]
        cfg_kwargs: dict[str, object] = {
            "target_dir": cur_target_dir,
            "target_dirs": final_dirs,
            "run_steps": run_steps,
            "video_codec_family": settings.video_codec,
            "video_faststart": settings.video_faststart,
            "delete_orig_mov": settings.delete_orig_mov,
            "audio_channel_mode": settings.default_audio_channel,
            "audio_codec": settings.default_audio_codec,
            "audio_bitrate": settings.default_audio_bitrate,
            "pcm_bit_depth": settings.default_pcm_bits,
        }
        cfg_kwargs.update(preset_values)
        cfg = Config(**cfg_kwargs)  # type: ignore[arg-type]
    else:
        cfg = prompt_custom_config(
            cur_target_dir, final_dirs, final_stats, run_steps, settings, sys_profile=sys_profile
        )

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
    cfg.always_save_log = settings.always_save_log
    cfg.auto_detect = settings.auto_detect
    cfg.smart_storage_sense = settings.smart_storage_sense
    cfg.video_faststart = settings.video_faststart
    cfg.delete_orig_mov = settings.delete_orig_mov
    cfg.cpu_load_limit = settings.cpu_load_limit
    cfg.gpu_load_limit = settings.gpu_load_limit
    cfg.max_workers = settings.max_workers
    cfg.detected_cpu_threads = sys_profile.cpu_threads
    cfg.detected_ram_gb = sys_profile.ram_gb
    cfg.system_summary = (
        f"{sys_profile.os_name} ({sys_profile.arch}) | "
        f"{sys_profile.cpu_cores}C/{sys_profile.cpu_threads}T | "
        f"{(sys_profile.gpus[0] if sys_profile.gpus else 'No GPU detected')}"
        if sys_profile.probed
        else f"{sys_profile.os_name} ({sys_profile.arch}) | {sys_profile.cpu_threads}T (Auto-Detect OFF)"
    )
    cfg.has_ffmpeg = has_ffmpeg
    cfg.has_exiftool = has_exiftool

    # Reuse already-scanned optional tool paths, or discover lazily only when the chosen steps need them.
    if "compress" in run_steps and cfg.photo_mode in {"jxl_lossless", "jxl_lossy"} and (final_stats.jpg > 0 or final_stats.png > 0):
        cfg.cjxl_path = cached_cjxl if req_checked else find_cjxl()
    if "raw" in run_steps and cfg.raw_compress and final_stats.compressible_raw > 0:
        cfg.dng_converter = cached_dng if req_checked else find_dng_converter()
    if "convert" in run_steps and final_stats.mov > 0 and cfg.has_ffmpeg:
        print("Probing video encoder...")
        sys.stdout.flush()
        cfg.vcodec, cfg.vcodec_fallback, cfg.vcodec_fallback_note = resolve_video_encoder(
            settings.vcodec_backend,
            cfg.video_codec_family,
            settings.vcodec_explicit,
            sys_profile=sys_profile,
        )
    else:
        resolved_be = sys_profile.detected_backend if settings.vcodec_backend == "auto" else settings.vcodec_backend
        fallback_default = CODEC_BACKEND_MAP.get(cfg.video_codec_family, CODEC_BACKEND_MAP["h264"]).get(
            resolved_be, ("libx264",)
        )
        cfg.vcodec = settings.vcodec_explicit or (fallback_default[0] if fallback_default else "libx264")

    print_config_summary(
        cfg,
        final_stats,
        preset_name=preset_name,
        warnings=settings.warnings,
        clear=(forced_preset is None),
    )
    return cfg


def compute_initial_total(cfg: Config, stats_map: dict[Path, FolderStats]) -> int:
    total = 0
    for d in cfg.target_dirs:
        st = stats_map.get(d) or scan_folder_stats(d)
        if "convert" in cfg.run_steps:
            total += st.mov
        if "compress" in cfg.run_steps and cfg.photo_mode != "skip":
            total += st.jpg
            if cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}:
                total += st.png
        if "rename" in cfg.run_steps and cfg.rename_profile != "none":
            total += st.jpg + st.png + st.jxl + st.raw + st.mp4 + st.mov
        if "raw" in cfg.run_steps and cfg.raw_compress:
            total += st.compressible_raw
        if "move" in cfg.run_steps:
            total += st.mov + st.mp4 + st.raw
    return total


# ==================================================
# SMART STORAGE SENSE
# ==================================================


def _probe_video_duration_seconds(path: Path, ffprobe_path: str) -> float | None:
    """Query video duration in seconds via ffprobe with a tight timeout."""
    try:
        res = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if res.returncode == 0 and res.stdout.strip():
            val = float(res.stdout.strip())
            if val > 0:
                return val
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _estimate_audio_bps(cfg: Config) -> int:
    """Estimate target audio track bitrate in bits per second."""
    if cfg.audio_channel_mode == "delete":
        return 0
    is_mono = cfg.audio_channel_mode in {"mono_left", "mono_right"}
    channels = 1 if is_mono else 2
    if cfg.audio_codec == "pcm":
        return 48_000 * cfg.pcm_bit_depth * channels
    if cfg.audio_codec == "flac":
        return 450_000 * channels
    match = re.match(r"(\d+)", cfg.audio_bitrate.strip())
    kbps = int(match.group(1)) if match else 192
    return kbps * 1_000


def _estimate_mov_output_bytes(
    mov_files: list[Path],
    cfg: Config,
    ffprobe_path: str | None,
) -> tuple[int, int, int]:
    """Return (source_bytes, estimated_output_bytes, pending_count) for MOV -> MP4 conversions."""
    pending: list[tuple[Path, int]] = []
    for mov in mov_files:
        mp4 = mov.with_suffix(".mp4")
        if mp4.exists() and file_size(mp4) > 0:
            continue
        pending.append((mov, file_size(mov)))

    if not pending:
        return 0, 0, 0

    src_bytes = sum(sz for _, sz in pending)
    audio_bps = _estimate_audio_bps(cfg)

    if cfg.video_rate_mode == "bitrate":
        match = re.match(r"(\d+)", cfg.video_bitrate.strip())
        target_mbps = int(match.group(1)) if match else 6
        total_target_bps = target_mbps * 1_000_000 + audio_bps

        est_bytes = 0
        if ffprobe_path:
            if len(pending) <= 20:
                probed_any = False
                for mov, sz in pending:
                    dur = _probe_video_duration_seconds(mov, ffprobe_path)
                    if dur is not None:
                        est_bytes += int(dur * total_target_bps / 8)
                        probed_any = True
                    else:
                        fallback_ratio = max(0.06, min(1.50, total_target_bps / 40_000_000.0))
                        est_bytes += int(sz * fallback_ratio)
                if probed_any:
                    return src_bytes, est_bytes, len(pending)
            else:
                step = max(1, len(pending) // 8)
                sample = pending[::step][:8]
                sample_dur = 0.0
                sample_sz = 0
                for mov, sz in sample:
                    dur = _probe_video_duration_seconds(mov, ffprobe_path)
                    if dur is not None and sz > 0:
                        sample_dur += dur
                        sample_sz += sz
                if sample_dur > 0 and sample_sz > 0:
                    est_total_dur = src_bytes * (sample_dur / sample_sz)
                    est_bytes = int(est_total_dur * total_target_bps / 8)
                    return src_bytes, est_bytes, len(pending)

        # Fast heuristic assuming ~40 Mbps typical camera MOV source bitrate
        ratio = max(0.06, min(1.50, total_target_bps / 40_000_000.0))
        return src_bytes, int(src_bytes * ratio), len(pending)

    # CRF mode estimation using relative codec efficiency curve
    codec_factor = {"h264": 1.0, "h265": 0.65, "av1": 0.50}.get(cfg.video_codec_family, 1.0)
    crf_ratio = 0.35 * (2.0 ** ((23 - cfg.video_crf) / 6.0))
    ratio = max(0.04, min(1.60, crf_ratio * codec_factor))
    return src_bytes, int(src_bytes * ratio), len(pending)


def _estimate_photo_output_and_peak(jpg_files: list[Path], cfg: Config) -> tuple[int, int, int, int]:
    """Return (source_bytes, estimated_output_bytes, peak_extra_bytes, pending_count) for photo compression."""
    if cfg.photo_mode == "skip" or not jpg_files:
        return 0, 0, 0, 0

    is_jxl = cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}
    ratio_map = {
        "jpeg_low": (0.40, 0.45),      # Backup copy kept until batch EXIF completes
        "jpeg_standard": (0.60, 0.65),
        "jxl_lossless": (0.78, 0.78),  # Batch encodes before original deletion
        "jxl_lossy": (0.28, 0.28),
    }
    out_ratio, peak_ratio = ratio_map.get(cfg.photo_mode, (0.60, 0.65))

    src_bytes = 0
    pending_count = 0
    outputs = jxl_destination_map(jpg_files) if is_jxl else {}
    for photo in jpg_files:
        if is_jxl:
            out = outputs[photo]
            if out.exists() and file_size(out) > 0:
                continue
        src_bytes += file_size(photo)
        pending_count += 1

    if pending_count == 0:
        return 0, 0, 0, 0
    return src_bytes, int(src_bytes * out_ratio), int(src_bytes * peak_ratio), pending_count


def _estimate_raw_output_and_peak(raw_files: list[Path], cfg: Config) -> tuple[int, int, int, int]:
    """Return (source_bytes, estimated_output_bytes, peak_extra_bytes, pending_count) for RAW -> Lossy DNG."""
    if not cfg.raw_compress or not raw_files:
        return 0, 0, 0, 0

    sizes: list[int] = []
    for raw in raw_files:
        out = raw.with_suffix(".dng")
        if out.exists():
            continue
        sizes.append(file_size(raw))

    if not sizes:
        return 0, 0, 0, 0

    dng_ratio = 0.35
    src_bytes = sum(sizes)
    est_output = int(src_bytes * dng_ratio)
    if cfg.raw_delete_original and len(sizes) > DNG_BATCH_SIZE:
        peak_batch_src = sum(sorted(sizes, reverse=True)[:DNG_BATCH_SIZE])
        peak_extra = int(peak_batch_src * dng_ratio)
    else:
        peak_extra = est_output
    return src_bytes, est_output, peak_extra, len(sizes)


def _volume_key_and_label(directory: Path) -> tuple[str, str, Path]:
    """Identify the storage volume/drive hosting `directory` across Windows, macOS, and Linux."""
    resolved = directory.resolve()
    anchor = Path(resolved.anchor) if resolved.anchor else resolved
    if os.name == "nt":
        drive = os.path.splitdrive(str(resolved))[0]
        label = f"{drive}\\" if drive else str(anchor)
        return label.casefold(), label, Path(label) if drive else anchor
    try:
        dev_id = str(os.stat(resolved).st_dev)
    except OSError:
        dev_id = str(anchor)
    return dev_id, str(anchor), anchor


def estimate_storage_requirements(cfg: Config) -> list[StorageDriveEstimate]:
    """Estimate expected compressed output sizes and compare against free space on each target drive."""
    ffprobe_path = (FFPROBE_BIN or shutil.which("ffprobe")) if cfg.has_ffmpeg else None
    grouped: dict[str, StorageDriveEstimate] = {}

    for directory in cfg.target_dirs:
        vol_key, label, anchor = _volume_key_and_label(directory)
        if vol_key not in grouped:
            try:
                free_bytes: int | None = shutil.disk_usage(directory).free
            except OSError:
                free_bytes = None
            grouped[vol_key] = StorageDriveEstimate(
                device_label=label,
                drive_anchor=anchor,
                free_bytes=free_bytes,
                source_bytes=0,
                estimated_output_bytes=0,
                peak_extra_bytes=0,
            )

        est = grouped[vol_key]

        if "convert" in cfg.run_steps:
            mov_src, mov_out, mov_cnt = _estimate_mov_output_bytes(
                get_files({".mov"}, directory), cfg, ffprobe_path
            )
            est.source_bytes += mov_src
            est.estimated_output_bytes += mov_out
            est.peak_extra_bytes += mov_out
            est.mov_count += mov_cnt

        if "compress" in cfg.run_steps and cfg.photo_mode != "skip":
            ph_src, ph_out, ph_peak, ph_cnt = _estimate_photo_output_and_peak(
                get_photo_sources(directory, cfg.photo_mode), cfg
            )
            est.source_bytes += ph_src
            est.estimated_output_bytes += ph_out
            est.peak_extra_bytes += ph_peak
            est.jpg_count += ph_cnt

        if "raw" in cfg.run_steps and cfg.raw_compress:
            rw_src, rw_out, rw_peak, rw_cnt = _estimate_raw_output_and_peak(
                get_files(COMPRESSIBLE_RAW_EXTENSIONS, directory), cfg
            )
            est.source_bytes += rw_src
            est.estimated_output_bytes += rw_out
            est.peak_extra_bytes += rw_peak
            est.raw_count += rw_cnt

    results: list[StorageDriveEstimate] = []
    for est in grouped.values():
        required = max(est.estimated_output_bytes, est.peak_extra_bytes)
        if est.free_bytes is None:
            est.warning_level = "unknown"
        elif required > 0 and est.free_bytes < required:
            est.warning_level = "low"
        elif required > 0 and est.free_bytes < int(required * 1.10):
            est.warning_level = "tight"
        else:
            est.warning_level = "ok"
        results.append(est)

    return results


def check_smart_storage_sense(cfg: Config) -> tuple[bool, str]:
    """Run Smart Storage Sense estimate, display warnings if low, and confirm before processing."""
    if not cfg.smart_storage_sense:
        return True, "Off"

    print("Smart Storage Sense: Calculating expected compressed size...")
    sys.stdout.flush()
    estimates = estimate_storage_requirements(cfg)

    total_est = sum(e.estimated_output_bytes for e in estimates)
    total_peak = sum(e.peak_extra_bytes for e in estimates)
    if total_peak <= 0 and total_est <= 0:
        print(f"Smart Storage Sense: {color_badge('green', 'OK')} No new output files estimated (all skipped).")
        print()
        return True, "Enabled (no new outputs estimated)"

    print("=" * 48)
    print("         SMART STORAGE SENSE ESTIMATE")
    print("=" * 48)
    has_warning = False
    summary_parts: list[str] = []

    for est in estimates:
        free_str = format_size(est.free_bytes) if est.free_bytes is not None else "Unknown"
        required = max(est.estimated_output_bytes, est.peak_extra_bytes)
        item_counts = ", ".join(
            p
            for p in (
                f"{est.mov_count} MOV" if est.mov_count else None,
                f"{est.jpg_count} photo(s)" if est.jpg_count else None,
                f"{est.raw_count} RAW" if est.raw_count else None,
            )
            if p
        )
        print(f"Drive:            {est.device_label} ({item_counts or '0 pending'})")
        print(f"  Source Size:    {format_size(est.source_bytes)}")
        print(f"  Est. Output:    ~{format_size(est.estimated_output_bytes)} (peak needed: ~{format_size(required)})")
        print(f"  Drive Free:     {free_str}")

        if est.warning_level == "low" and est.free_bytes is not None:
            shortfall = required - est.free_bytes
            has_warning = True
            print(
                f"  Status:         {color_badge('red', 'LOW SPACE')} "
                + colorize(
                    f"Free storage is lower than estimated size (short by ~{format_size(shortfall)}).",
                    "red",
                )
            )
            summary_parts.append(f"{est.device_label} LOW (est {format_size(required)}, free {free_str})")
        elif est.warning_level == "tight" and est.free_bytes is not None:
            has_warning = True
            print(
                f"  Status:         {color_badge('yellow', 'TIGHT SPACE')} "
                + colorize("Less than 10% safety headroom above estimated size.", "yellow")
            )
            summary_parts.append(f"{est.device_label} TIGHT (est {format_size(required)}, free {free_str})")
        elif est.warning_level == "unknown":
            print(f"  Status:         {color_badge('white', 'UNKNOWN')} Could not query free space.")
            summary_parts.append(f"{est.device_label} UNKNOWN (est {format_size(required)})")
        else:
            print(f"  Status:         {color_badge('green', 'OK')} Sufficient free space available.")
            summary_parts.append(f"{est.device_label} OK (est {format_size(required)}, free {free_str})")
        print()

    summary_text = "; ".join(summary_parts) if summary_parts else f"est ~{format_size(total_est)}"
    if has_warning:
        print(colorize("WARNING: Free drive storage is lower than or very close to the estimated compressed size!", "yellow"))
        print("Tip: Free up disk space, remove folders from the queue, or choose smaller bitrate/quality.")
        if sys.stdin.isatty():
            raw = input("Continue anyway? (y/N): ").strip().lower()
            if raw not in {"y", "yes"}:
                return False, f"Cancelled ({summary_text})"
        print()

    return True, summary_text


def export_log_txt(cfg: Config, progress: ProgressTracker, summary_lines: list[str]) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = cfg.target_dir / f"organizer_log_{timestamp}.txt"

    photo_enc = progress.get_photo_encoder_label()
    photo_mode_text = cfg.photo_label
    if cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}:
        photo_mode_text += f" ({'delete originals' if cfg.jxl_delete_original else 'keep originals'})"
    if photo_enc:
        photo_mode_text += f" [{photo_enc}]"

    video_enc_text = format_video_summary(cfg)
    if "convert" in cfg.run_steps:
        video_enc_text += (
            f" | Faststart: {'on' if cfg.video_faststart else 'off'}"
            f" | MOV: {'delete originals' if cfg.delete_orig_mov else 'keep originals'}"
        )

    if cfg.raw_compress:
        raw_text = f"Lossy DNG ({'delete originals' if cfg.raw_delete_original else 'keep originals'})"
    else:
        raw_text = "Skip"

    header_lines = [
        "=" * 48,
        f"     PHOTO / VIDEO ORGANIZER LOG v{__version__}",
        "=" * 48,
        f"Timestamp:        {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"System:           {cfg.system_summary}",
        f"Target Folder:    {cfg.target_dir} ({len(cfg.target_dirs)} folder(s))",
        f"Steps:            {', '.join(cfg.run_steps)}",
        f"Photo Mode:       {photo_mode_text}",
        f"Video Encoding:   {video_enc_text}",
        f"Video Audio:      {format_audio_summary(cfg)}",
        f"RAW Compression:  {raw_text}",
        f"Rename Profile:   {cfg.rename_profile}",
        f"Load Limits:      {format_load_limits_label(cfg.cpu_load_limit, cfg.gpu_load_limit, cfg.max_workers)}",
        f"Checkpoint:       {cfg.checkpoint_mode} | Integrity: {'on' if cfg.integrity_check else 'off'}",
        f"Storage Sense:    {'on' if cfg.smart_storage_sense else 'off'}"
        + (f" ({cfg.storage_summary})" if cfg.storage_summary else ""),
        "",
        "--- Operations ---",
    ]
    content = (
        "\n".join(header_lines + progress.logs + ["", "--- Summary ---"] + summary_lines) + "\n"
    )
    log_path.write_text(content, encoding="utf-8")
    return log_path


# ==================================================
# VIDEO FLAGS & MEDIA PROCESSING PIPELINE
# ==================================================


def build_video_rate_flags(encoder: str, rate_mode: str, bitrate: str, crf: int) -> list[str]:
    """Return FFmpeg video rate-control flags compatible with the active hardware/software encoder."""
    if rate_mode == "crf":
        clamped_crf = max(0, min(51, int(crf)))
        if encoder.endswith("_nvenc"):
            return ["-rc", "vbr", "-cq", str(clamped_crf), "-b:v", "0"]
        if encoder.endswith("_qsv"):
            return ["-global_quality", str(clamped_crf)]
        if encoder.endswith("_amf"):
            return ["-rc", "cqp", "-qp_i", str(clamped_crf), "-qp_p", str(clamped_crf)]
        if encoder.endswith("_videotoolbox"):
            # Map CRF (0=best..51=worst) onto VideoToolbox quality scale (100=best..1=worst).
            vt_q = max(1, min(100, int(round(100.0 - (clamped_crf / 51.0) * 99.0))))
            return ["-q:v", str(vt_q)]
        if encoder == "libaom-av1":
            return ["-crf", str(clamped_crf), "-b:v", "0"]
        return ["-crf", str(clamped_crf)]

    match = re.match(r"(\d+)", bitrate.strip())
    mbps = max(1, int(match.group(1))) if match else 6
    target = f"{mbps}M"
    bufsize = f"{mbps * 2}M"
    if encoder.endswith("_nvenc"):
        return ["-rc", "vbr", "-b:v", target, "-maxrate", target, "-bufsize", bufsize]
    return ["-b:v", target, "-maxrate", target, "-bufsize", bufsize]


def build_video_codec_extra_flags(encoder: str) -> list[str]:
    """Return balanced speed/quality preset flags tailored to each FFmpeg video encoder."""
    if encoder.endswith("_nvenc"):
        return ["-preset", "p4"]
    if encoder.endswith("_qsv"):
        return ["-preset", "medium"]
    if encoder.endswith("_amf"):
        return ["-quality", "balanced"]
    if encoder.endswith("_videotoolbox"):
        return []
    if encoder == "libsvtav1":
        return ["-preset", "6"]
    if encoder == "libaom-av1":
        return ["-cpu-used", "6", "-row-mt", "1"]
    if encoder in {"libx264", "libx265"}:
        return ["-preset", "medium"]
    return []


def build_audio_flags(cfg: Config) -> list[str]:
    """Return FFmpeg audio routing and codec flags while preserving the original sample rate."""
    if cfg.audio_channel_mode == "delete":
        return ["-an"]

    flags: list[str] = []
    if cfg.audio_channel_mode == "mono_left":
        flags.extend(["-af", "pan=mono|c0=c0"])
    elif cfg.audio_channel_mode == "mono_right":
        flags.extend(["-af", "pan=mono|c0=c1"])
    elif cfg.audio_channel_mode == "reverse_stereo":
        flags.extend(["-af", "pan=stereo|c0=c1|c1=c0"])

    if cfg.audio_codec == "pcm":
        pcm_fmt = "pcm_s24le" if cfg.pcm_bit_depth == 24 else "pcm_s16le"
        flags.extend(["-c:a", pcm_fmt])
    elif cfg.audio_codec == "flac":
        flags.extend(["-c:a", "flac", "-strict", "-2"])
    elif cfg.audio_codec in {"libopus", "libmp3lame", "aac"}:
        flags.extend(["-c:a", cfg.audio_codec, "-b:a", cfg.audio_bitrate])
    else:
        flags.extend(["-c:a", "aac", "-b:a", cfg.audio_bitrate])
    return flags


def _run_subprocess_interruptible(
    cmd: list[str],
    progress: ProgressTracker,
    timeout: float | None = None,
) -> tuple[int, str]:
    """Run a subprocess blocking directly on communicate() with instant stop cancellation."""
    if progress.stopped:
        return -1, "Stopped by user."
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        return -3, str(exc)

    if not progress.active_procs.register(proc):
        try:
            proc.communicate(timeout=2.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            proc.communicate()
        return -1, "Stopped by user."

    try:
        _, stderr_bytes = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
            except OSError:
                pass
            proc.communicate()
        return -2, f"Timed out after {timeout:.0f}s." if timeout is not None else "Timed out."
    finally:
        progress.active_procs.unregister(proc)

    if progress.stopped:
        return -1, "Stopped by user."
    stderr_text = (stderr_bytes or b"").decode("utf-8", errors="ignore").strip()
    return proc.returncode or 0, stderr_text


def _step_convert_videos(
    directory: Path,
    cfg: Config,
    progress: ProgressTracker,
    checkpoint: Checkpoint,
) -> str:
    """Convert all MOV files in `directory` to MP4 using the resolved hardware/software encoder."""
    mov_files = get_files({".mov"}, directory)
    if not mov_files:
        return "none"

    ffmpeg_bin = FFMPEG_BIN or shutil.which("ffmpeg")
    if not cfg.has_ffmpeg or not ffmpeg_bin:
        for mov in mov_files:
            progress.log(f"[ERROR] ffmpeg missing — cannot convert {mov.name}")
            progress.record_error()
            progress.advance()
        return "ffmpeg missing"

    rate_flags = build_video_rate_flags(cfg.vcodec, cfg.video_rate_mode, cfg.video_bitrate, cfg.video_crf)
    extra_flags = build_video_codec_extra_flags(cfg.vcodec)
    audio_flags = build_audio_flags(cfg)
    faststart_flags = ["-movflags", "+faststart"] if cfg.video_faststart else []
    using_hw = not cfg.vcodec.startswith("lib")

    pending: list[Path] = []
    for mov in mov_files:
        if progress.stopped:
            return cfg.vcodec
        cp_key = f"convert::{mov.resolve()}"
        dst = mov.with_suffix(".mp4")
        if checkpoint.contains(cp_key) and video_output_ok(dst, mov.stem, cfg.integrity_check):
            progress.record_skip()
            progress.advance()
            continue
        if video_output_ok(dst, mov.stem, cfg.integrity_check):
            checkpoint.mark(cp_key, progress)
            progress.record_skip()
            progress.advance()
            continue
        pending.append(mov)

    if not pending:
        return cfg.vcodec

    workers, threads_per_worker = compute_video_workers(cfg, len(pending))
    thread_flags = ["-threads", str(threads_per_worker)] if threads_per_worker > 0 else []

    def _convert_one(mov: Path) -> None:
        if progress.stopped:
            return
        dst = mov.with_suffix(".mp4")
        tmp = mov.with_name(f".{mov.stem}.{uuid.uuid4().hex[:6]}.tmp.mp4")
        cp_key = f"convert::{mov.resolve()}"
        src_bytes = file_size(mov)
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            *thread_flags,  # Limit software decode threads
            "-i",
            str(mov),
            *thread_flags,  # Limit encode threads
            "-map_metadata",
            "0",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            cfg.vcodec,
            *rate_flags,
            *extra_flags,
            *audio_flags,
            *faststart_flags,
            str(tmp),
        ]
        t0 = time.monotonic()
        try:
            rc, err_text = _run_subprocess_interruptible(cmd, progress)
            if progress.stopped:
                return
            if rc != 0 or not video_output_ok(tmp, tmp.stem, cfg.integrity_check):
                detail = err_text.splitlines()[-1][:140] if err_text else "Invalid output file"
                progress.log(f"[ERROR] Convert failed ({mov.name}): {detail}")
                progress.record_error()
                return
            dst_existed = dst.exists()
            tmp.replace(dst)
            try:
                shutil.copystat(mov, dst)
            except OSError:
                pass
            orig_deleted = False
            if cfg.delete_orig_mov and not progress.stopped:
                if video_output_ok(dst, mov.stem, cfg.integrity_check):
                    try:
                        mov.unlink(missing_ok=True)
                        orig_deleted = not mov.exists()
                    except OSError as exc:
                        progress.log(f"Converted: {dst.name}, could not delete original {mov.name}: {exc}")
                else:
                    progress.log(f"[ERROR] Verification failed after replace for {dst.name}; keeping original {mov.name}.")
                    progress.record_error()
                    return
            if not dst_existed and not orig_deleted:
                extra_ops = (1 if ("rename" in cfg.run_steps and cfg.rename_profile != "none") else 0) + (
                    1 if "move" in cfg.run_steps else 0
                )
                if extra_ops:
                    progress.add_total(extra_ops)
            progress.note_bytes(src_bytes)
            checkpoint.mark(cp_key, progress)
            progress.record_success()
            suffix_note = " (deleted original)" if orig_deleted else ""
            progress.log(f"Converted: {mov.name} -> {dst.name}{suffix_note}")
        except OSError as exc:
            progress.log(f"[ERROR] Convert failed ({mov.name}): {exc}")
            progress.record_error()
        finally:
            tmp.unlink(missing_ok=True)
            progress.advance()
            _pace_gpu_if_needed(cfg, time.monotonic() - t0, progress, using_hw)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_convert_one, mov) for mov in pending]
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as exc:
                progress.log(f"[ERROR] Unexpected video worker error: {exc}")
                progress.record_error()

    return cfg.vcodec


def _step_compress_photos(
    directory: Path,
    cfg: Config,
    progress: ProgressTracker,
    checkpoint: Checkpoint,
) -> str:
    """Compress JPEG photos or transcode/re-encode them to JPEG XL with ExifTool metadata preservation."""
    recover_stale_exif_backups(directory)
    if cfg.photo_mode == "skip":
        return "skip"

    jpg_files = get_photo_sources(directory, cfg.photo_mode)
    if not jpg_files:
        return "none"

    is_jxl = cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}
    cjxl_bin = cfg.cjxl_path or (find_cjxl() if is_jxl else None)
    use_cjxl = is_jxl and cjxl_bin is not None
    # Prefer cjxl for jxl_lossy (native metadata preservation); fall back to FFmpeg libjxl only when cjxl is absent.
    use_ffmpeg_jxl = (
        cfg.photo_mode == "jxl_lossy"
        and not use_cjxl
        and cfg.has_ffmpeg
        and "libjxl" in get_compiled_ffmpeg_encoders()
    )
    ffmpeg_bin = FFMPEG_BIN or shutil.which("ffmpeg")

    if cfg.photo_mode in {"jpeg_low", "jpeg_standard"}:
        if not cfg.has_ffmpeg or not ffmpeg_bin:
            for photo in jpg_files:
                progress.log(f"[ERROR] ffmpeg missing — cannot compress {photo.name}")
                progress.record_error()
                progress.advance()
            return "ffmpeg missing"
        active_encoder = "ffmpeg/jpeg"
    elif cfg.photo_mode == "jxl_lossless":
        if cjxl_bin is None:
            for photo in jpg_files:
                progress.log(f"[ERROR] cjxl missing — cannot transcode {photo.name}")
                progress.record_error()
                progress.advance()
            return "cjxl missing"
        active_encoder = "cjxl"
    else:  # "jxl_lossy"
        if use_cjxl:
            active_encoder = "cjxl"
        elif use_ffmpeg_jxl and ffmpeg_bin:
            active_encoder = "ffmpeg/libjxl"
        else:
            for photo in jpg_files:
                progress.log(f"[ERROR] Neither cjxl nor FFmpeg libjxl found — cannot encode {photo.name}")
                progress.record_error()
                progress.advance()
            return "cjxl/libjxl missing"

    progress.record_photo_encoder(active_encoder)

    pending: list[Path] = []
    has_cp_entries = checkpoint.has_entries()
    jxl_destinations = jxl_destination_map(jpg_files) if is_jxl else {}
    for photo in jpg_files:
        if progress.stopped:
            return active_encoder
        cp_key = f"compress::{cfg.photo_mode}::{photo.resolve()}"
        if is_jxl:
            dst_jxl = jxl_destinations[photo]
            if checkpoint.contains(cp_key) and photo_output_ok(dst_jxl, dst_jxl.stem, "jxl", cfg.integrity_check):
                progress.record_skip()
                progress.advance()
                continue
            if photo_output_ok(dst_jxl, dst_jxl.stem, "jxl", cfg.integrity_check):
                checkpoint.mark(cp_key, progress)
                progress.record_skip()
                progress.advance()
                continue
        elif has_cp_entries:
            if checkpoint.contains(cp_key):
                progress.record_skip()
                progress.advance()
                continue
            fp = file_fingerprint(photo)
            if fp and checkpoint.contains(f"compress_fp::{cfg.photo_mode}::{fp}"):
                progress.record_skip()
                progress.advance()
                continue
        pending.append(photo)

    if not pending:
        return active_encoder

    workers, threads_per_worker = compute_photo_workers(cfg, len(pending), is_cjxl=use_cjxl)
    thread_flags = ["-threads", str(threads_per_worker)] if threads_per_worker > 0 else []
    backup_dir: Path | None = None
    backup_lock = threading.Lock()
    exif_pairs_lock = threading.Lock()
    jpeg_exif_pairs: list[tuple[Path, Path]] = []
    jxl_exif_pairs: list[tuple[Path, Path, bool]] = []

    def _compress_one(photo: Path) -> None:
        nonlocal backup_dir
        if progress.stopped:
            return
        cp_key = f"compress::{cfg.photo_mode}::{photo.resolve()}"
        src_bytes = file_size(photo)
        ext = ".jxl" if is_jxl else ".jpg"
        tmp = photo.with_name(f".{photo.stem}.{uuid.uuid4().hex[:6]}.tmp{ext}")
        try:
            if cfg.photo_mode in {"jpeg_low", "jpeg_standard"}:
                assert ffmpeg_bin is not None
                cmd = [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    *thread_flags,  # Limit software decode threads
                    "-i",
                    str(photo),
                    *thread_flags,  # Limit encode threads
                    "-q:v",
                    str(cfg.jpeg_q or "4"),
                    "-map_metadata",
                    "0",
                    str(tmp),
                ]
            elif cfg.photo_mode == "jxl_lossless":
                assert cjxl_bin is not None
                cmd = [
                    str(cjxl_bin),
                    str(photo),
                    str(tmp),
                    "-d",
                    "0",
                    "-e",
                    str(JXL_LOSSLESS_EFFORT),
                    "--num_threads",
                    str(max(1, threads_per_worker)),
                ]
            elif use_cjxl:
                assert cjxl_bin is not None
                cmd = [
                    str(cjxl_bin),
                    str(photo),
                    str(tmp),
                    "-j",
                    "0",
                    "-d",
                    str(JXL_LOSSY_DISTANCE),
                    "-e",
                    str(JXL_LOSSY_EFFORT),
                    "--num_threads",
                    str(max(1, threads_per_worker)),
                ]
            else:
                assert ffmpeg_bin is not None
                cmd = [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    *thread_flags,  # Limit software decode threads
                    "-i",
                    str(photo),
                    *thread_flags,  # Limit encode threads
                    "-c:v",
                    "libjxl",
                    "-distance",
                    str(JXL_LOSSY_DISTANCE),
                    "-effort",
                    str(JXL_LOSSY_EFFORT),
                    str(tmp),
                ]

            rc, err_text = _run_subprocess_interruptible(cmd, progress)
            if progress.stopped:
                return
            kind = "jxl" if is_jxl else "jpg"
            if rc != 0 or not photo_output_ok(tmp, tmp.stem, kind, cfg.integrity_check):
                detail = err_text.splitlines()[-1][:140] if err_text else "Invalid output file"
                progress.log(f"[ERROR] Photo failed ({photo.name}): {detail}")
                progress.record_error()
                return

            if is_jxl:
                dst = jxl_destinations[photo]
                dst_existed = dst.exists()
                tmp.replace(dst)
                try:
                    shutil.copystat(photo, dst)
                except OSError:
                    pass
                progress.note_bytes(src_bytes)
                if use_ffmpeg_jxl:
                    if cfg.has_exiftool:
                        with exif_pairs_lock:
                            jxl_exif_pairs.append((photo, dst, dst_existed))
                    else:
                        if not dst_existed and "rename" in cfg.run_steps and cfg.rename_profile != "none":
                            progress.add_total(1)
                        checkpoint.mark(cp_key, progress)
                        progress.record_success()
                        if cfg.jxl_delete_original:
                            progress.log(
                                f"Encoded JXL: {photo.name} -> {dst.name} (kept original: exiftool missing for EXIF copy)"
                            )
                        else:
                            progress.log(f"Encoded JXL: {photo.name} -> {dst.name}")
                else:
                    orig_deleted = False
                    if cfg.jxl_delete_original:
                        try:
                            photo.unlink(missing_ok=True)
                            orig_deleted = not photo.exists()
                        except OSError as exc:
                            progress.log(f"Encoded JXL: {dst.name}, could not delete original {photo.name}: {exc}")
                    if not dst_existed and not orig_deleted and "rename" in cfg.run_steps and cfg.rename_profile != "none":
                        progress.add_total(1)
                    checkpoint.mark(cp_key, progress)
                    progress.record_success()
                    progress.log(f"Encoded JXL: {photo.name} -> {dst.name}")
            elif not cfg.has_exiftool:
                # Skip .ccp_exif_src_* backup folder when ExifTool is unavailable.
                tmp.replace(photo)
                progress.note_bytes(src_bytes)
                checkpoint.mark(cp_key, progress)
                if checkpoint.mode != "off":
                    fp = file_fingerprint(photo)
                    if fp:
                        checkpoint.mark(f"compress_fp::{cfg.photo_mode}::{fp}", progress)
                progress.record_success()
                progress.log(f"Compressed: {photo.name}")
            else:
                with backup_lock:
                    if backup_dir is None:
                        backup_dir = directory / f".ccp_exif_src_{uuid.uuid4().hex[:8]}"
                        backup_dir.mkdir(exist_ok=True)
                    backup_path = backup_dir / photo.name
                photo.replace(backup_path)
                try:
                    tmp.replace(photo)
                except OSError:
                    backup_path.replace(photo)
                    raise
                progress.note_bytes(src_bytes)
                with exif_pairs_lock:
                    jpeg_exif_pairs.append((backup_path, photo))
        except OSError as exc:
            progress.log(f"[ERROR] Photo failed ({photo.name}): {exc}")
            progress.record_error()
        finally:
            tmp.unlink(missing_ok=True)
            progress.advance()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [executor.submit(_compress_one, p) for p in pending]
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as exc:
                progress.log(f"[ERROR] Unexpected photo worker error: {exc}")
                progress.record_error()

    # Batch-copy EXIF metadata back onto recompressed JPEGs (restoring originals on failure).
    if jpeg_exif_pairs:
        valid_jpegs = batch_copy_photo_exif(
            jpeg_exif_pairs,
            "jpg",
            cfg.integrity_check,
            has_exiftool=cfg.has_exiftool,
        )
        for backup_path, dst in jpeg_exif_pairs:
            cp_key = f"compress::{cfg.photo_mode}::{dst.resolve()}"
            if dst in valid_jpegs:
                backup_path.unlink(missing_ok=True)
                checkpoint.mark(cp_key, progress)
                if checkpoint.mode != "off":
                    fp = file_fingerprint(dst)
                    if fp:
                        checkpoint.mark(f"compress_fp::{cfg.photo_mode}::{fp}", progress)
                progress.record_success()
                progress.log(f"Compressed: {dst.name}")
            else:
                try:
                    backup_path.replace(dst)
                except OSError:
                    pass
                progress.log(f"[ERROR] EXIF copy/verify failed for {dst.name}; restored original.")
                progress.record_error()

    if backup_dir is not None and backup_dir.is_dir():
        try:
            backup_dir.rmdir()
        except OSError:
            pass

    # Batch-copy EXIF metadata for FFmpeg-encoded lossy JXLs; never delete original unless metadata copy succeeded.
    if jxl_exif_pairs:
        valid_jxls = batch_copy_photo_exif(
            [(src, dst) for src, dst, _ in jxl_exif_pairs],
            "jxl",
            cfg.integrity_check,
            has_exiftool=cfg.has_exiftool,
        )
        for src, dst, dst_existed in jxl_exif_pairs:
            cp_key = f"compress::{cfg.photo_mode}::{src.resolve()}"
            if dst in valid_jxls:
                orig_deleted = False
                if cfg.jxl_delete_original:
                    try:
                        src.unlink(missing_ok=True)
                        orig_deleted = not src.exists()
                    except OSError as exc:
                        progress.log(f"Encoded JXL: {dst.name}, could not delete original {src.name}: {exc}")
                if not dst_existed and not orig_deleted and "rename" in cfg.run_steps and cfg.rename_profile != "none":
                    progress.add_total(1)
                checkpoint.mark(cp_key, progress)
                progress.record_success()
                progress.log(f"Encoded JXL: {src.name} -> {dst.name}")
            else:
                if not dst_existed:
                    dst.unlink(missing_ok=True)
                progress.log(f"[ERROR] EXIF copy/verify failed for {dst.name}; keeping original.")
                progress.record_error()

    return active_encoder


def _extension_priority(ext: str) -> int:
    """Rank extensions when picking one timestamp representative per stem group.

    Order: RAW -> JPG -> MOV -> MP4 -> DNG -> JXL.
    """
    low = ext.lower()
    if low in COMPRESSIBLE_RAW_EXTENSIONS:
        return 0
    if low in JPEG_EXTENSIONS:
        return 1
    if low in PNG_EXTENSIONS:
        return 2
    if low == ".mov":
        return 2
    if low == ".mp4":
        return 3
    if low == ".dng":
        return 4
    if low in JXL_EXTENSIONS:
        return 5
    return 6


def _extract_media_timestamps(files: list[Path], has_exiftool: bool) -> dict[Path, datetime]:
    """Read capture timestamps in batched ExifTool calls with file mtime fallback."""
    timestamps: dict[Path, datetime] = {}
    exiftool_bin = (EXIFTOOL_BIN or shutil.which("exiftool")) if has_exiftool else None
    if exiftool_bin and files:
        for start in range(0, len(files), EXIF_BATCH_SIZE):
            chunk = files[start : start + EXIF_BATCH_SIZE]
            by_name = {p.name: p for p in chunk}
            try:
                res = subprocess.run(
                    [
                        exiftool_bin,
                        "-q",
                        "-T",
                        "-filename",
                        "-DateTimeOriginal",
                        "-CreateDate",
                        "-MediaCreateDate",
                        "-d",
                        "%Y%m%d_%H%M%S",
                        *[str(p) for p in chunk],
                    ],
                    capture_output=True,
                    text=True,
                    errors="ignore",
                    timeout=30.0,
                )
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        cols = line.split("\t")
                        if len(cols) < 2:
                            continue
                        target = by_name.get(cols[0].strip())
                        if target is None:
                            continue
                        for val in cols[1:]:
                            cleaned = val.strip()
                            if re.fullmatch(r"\d{8}_\d{6}", cleaned):
                                try:
                                    timestamps[target] = datetime.strptime(cleaned, "%Y%m%d_%H%M%S")
                                    break
                                except ValueError:
                                    continue
            except (OSError, subprocess.SubprocessError):
                break

    for path in files:
        if path not in timestamps:
            try:
                timestamps[path] = datetime.fromtimestamp(path.stat().st_mtime)
            except OSError:
                timestamps[path] = datetime.now()
    return timestamps


def _step_rename_files(
    directory: Path,
    cfg: Config,
    progress: ProgressTracker,
    checkpoint: Checkpoint,
) -> str:
    """Rename media files safely using stem-grouped timestamps and a 2-phase crash-recoverable plan."""
    if cfg.rename_profile == "none":
        return "skip"

    files = get_files(MEDIA_EXTENSIONS, directory)
    if not files:
        return "none"

    # Group files sharing the same case-insensitive stem so paired media stay matched.
    groups_map: dict[str, list[Path]] = {}
    for item in files:
        groups_map.setdefault(item.stem.casefold(), []).append(item)

    stem_groups: list[tuple[Path, list[Path]]] = []
    for members in groups_map.values():
        members.sort(key=lambda p: (_extension_priority(p.suffix), p.suffix.casefold(), p.name.casefold()))
        stem_groups.append((members[0], members))

    # Query capture timestamps once per stem group using the highest-priority source file.
    representatives = [rep for rep, _ in stem_groups]
    timestamps = _extract_media_timestamps(representatives, cfg.has_exiftool)
    ordered_groups = sorted(
        stem_groups,
        key=lambda g: (timestamps[g[0]], g[0].stem.casefold(), g[0].name.casefold()),
    )

    source_names_cf = {p.name.casefold() for p in files}
    reserved_cf: set[str] = set()
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_file() and entry.name.casefold() not in source_names_cf:
                    reserved_cf.add(entry.name.casefold())
    except OSError:
        pass

    event = sanitize_event_name(cfg.event_name or "") or "EVENT"
    plan: list[tuple[Path, Path]] = []
    # Track next duplicate index per (base, extension) so bursts stay O(N) while pairs stay matched.
    dup_counters: dict[tuple[str, str], int] = {}

    for idx, (rep, members) in enumerate(ordered_groups, start=1):
        dt = timestamps[rep]
        if cfg.rename_profile == "sequence":
            base = f"{idx:04d}"
        elif cfg.rename_profile == "event":
            base = f"{event}_{idx:04d}"
        elif cfg.rename_profile == "date_event":
            base = f"{dt.strftime('%Y%m%d')}_{event}"
        else:  # "date"
            base = dt.strftime("%Y%m%d_%H%M%S")

        base_cf = base.casefold()
        exts_lower = {m.suffix.lower() for m in members}
        final_base = base
        if any(f"{final_base}{ext}".casefold() in reserved_cf for ext in exts_lower):
            dup = max(dup_counters.get((base_cf, ext), 1) for ext in exts_lower)
            while True:
                trial = f"{base}_{dup:02d}"
                dup += 1
                if not any(f"{trial}{ext}".casefold() in reserved_cf for ext in exts_lower):
                    final_base = trial
                    break
            for ext in exts_lower:
                dup_counters[(base_cf, ext)] = dup

        local_seen: set[str] = set()
        for member in members:
            ext = member.suffix.lower()
            candidate_name = f"{final_base}{ext}"
            # Handle case-sensitive POSIX folders containing both e.g. .JPG and .jpg with the same stem.
            if candidate_name.casefold() in reserved_cf or candidate_name.casefold() in local_seen:
                sub_dup = 1
                while True:
                    alt_name = f"{final_base}_{sub_dup:02d}{ext}"
                    sub_dup += 1
                    if alt_name.casefold() not in reserved_cf and alt_name.casefold() not in local_seen:
                        candidate_name = alt_name
                        break
            local_seen.add(candidate_name.casefold())
            reserved_cf.add(candidate_name.casefold())
            dst = directory / candidate_name
            if dst.name != member.name:
                plan.append((member, dst))
            else:
                progress.record_skip()
                progress.advance()

    ts_source = "exiftool" if (cfg.has_exiftool and (EXIFTOOL_BIN or shutil.which("exiftool"))) else "mtime"
    backend_label = f"{ts_source} ({len(ordered_groups)}/{len(files)} stems)"

    if not plan or progress.stopped:
        return backend_label

    staged: list[tuple[Path, Path, Path]] = []
    token = uuid.uuid4().hex[:8]
    for idx, (src, dst) in enumerate(plan):
        if progress.stopped:
            break
        tmp = directory / f".ccp_ren_{token}_{idx}{dst.suffix.lower()}"
        try:
            src.rename(tmp)
            staged.append((src, tmp, dst))
        except OSError as exc:
            progress.log(f"[ERROR] Rename stage failed ({src.name}): {exc}")
            progress.record_error()
            progress.advance()

    if not staged:
        return backend_label

    checkpoint.set_pending_renames(
        [(tmp, dst) for _, tmp, dst in staged],
        orig_sources={tmp: src for src, tmp, _ in staged},
    )
    for src, tmp, dst in staged:
        try:
            tmp.replace(dst)
            checkpoint.remap_renamed_path(src, dst, cfg.photo_mode)
            progress.record_success()
            progress.log(f"Renamed: {src.name} -> {dst.name}")
        except OSError as exc:
            try:
                tmp.replace(src)
            except OSError:
                pass
            progress.log(f"[ERROR] Rename failed ({src.name} -> {dst.name}): {exc}")
            progress.record_error()
        finally:
            progress.advance()
    checkpoint.clear_pending_renames()
    return backend_label


def _step_compress_raw(
    directory: Path,
    cfg: Config,
    progress: ProgressTracker,
    checkpoint: Checkpoint,
) -> str:
    """Convert non-DNG RAW files to lossy DNG in batches via Adobe DNG Converter."""
    if not cfg.raw_compress:
        return "skip"

    raw_files = get_files(COMPRESSIBLE_RAW_EXTENSIONS, directory)
    if not raw_files:
        return "none"

    if cfg.dng_converter is None:
        for raw in raw_files:
            progress.log(f"[ERROR] Adobe DNG Converter missing — cannot compress {raw.name}")
            progress.record_error()
            progress.advance()
        return "DNG Converter missing"

    pending: list[Path] = []
    for raw in raw_files:
        if progress.stopped:
            return "DNG Converter"
        dng_path = raw.with_suffix(".dng")
        cp_key = f"raw::{raw.resolve()}"
        if (checkpoint.contains(cp_key) or dng_path.exists()) and raw_output_ok(dng_path, raw.stem, cfg.integrity_check):
            checkpoint.mark(cp_key, progress)
            progress.record_skip()
            progress.advance()
            continue
        pending.append(raw)

    for start in range(0, len(pending), DNG_BATCH_SIZE):
        if progress.stopped:
            return "DNG Converter"
        batch = pending[start : start + DNG_BATCH_SIZE]
        existing_dngs = {raw for raw in batch if raw.with_suffix(".dng").exists()}
        cmd = [
            str(cfg.dng_converter),
            "-c",
            "-lossy",
            "-mp",
            "-d",
            str(directory),
            *[str(p) for p in batch],
        ]
        rc, err_text = _run_subprocess_interruptible(cmd, progress)
        if progress.stopped:
            return "DNG Converter"
        if rc != 0:
            detail = err_text.splitlines()[-1][:140] if err_text else f"Exit code {rc}"
            progress.log(f"[ERROR] Adobe DNG Converter batch error: {detail}")

        for raw in batch:
            dng_path = raw.with_suffix(".dng")
            cp_key = f"raw::{raw.resolve()}"
            if raw_output_ok(dng_path, raw.stem, cfg.integrity_check):
                progress.note_bytes(file_size(raw))
                orig_deleted = False
                if cfg.raw_delete_original:
                    try:
                        raw.unlink(missing_ok=True)
                        orig_deleted = not raw.exists()
                    except OSError as exc:
                        progress.log(f"Compressed RAW: {dng_path.name}, could not delete original {raw.name}: {exc}")
                if raw not in existing_dngs and not orig_deleted and "move" in cfg.run_steps:
                    progress.add_total(1)
                checkpoint.mark(cp_key, progress)
                progress.record_success()
                progress.log(f"Compressed RAW: {raw.name} -> {dng_path.name}")
            else:
                progress.log(f"[ERROR] Lossy DNG missing or invalid for {raw.name}")
                progress.record_error()
            progress.advance()

    return "DNG Converter"


def _unique_destination(folder: Path, filename: str) -> Path:
    """Return a non-colliding destination path inside `folder`."""
    candidate = folder / filename
    if not candidate.exists():
        return candidate
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    idx = 1
    while True:
        alt = folder / f"{stem}_{idx:02d}{suffix}"
        if not alt.exists():
            return alt
        idx += 1


def _step_move_files(
    directory: Path,
    cfg: Config,
    progress: ProgressTracker,
    checkpoint: Checkpoint,
) -> str:
    """Organize video files into Video/ and RAW files into RAW/ subfolders without overwriting."""
    del cfg, checkpoint
    targets = [
        (get_files(VIDEO_EXTENSIONS, directory), directory / VIDEO_DIR),
        (get_files(RAW_EXTENSIONS, directory), directory / RAW_DIR),
    ]
    moved_any_target = False
    for files, dest_dir in targets:
        if not files or progress.stopped:
            continue
        moved_any_target = True
        try:
            dest_dir.mkdir(exist_ok=True)
        except OSError as exc:
            for item in files:
                progress.log(f"[ERROR] Could not create {dest_dir.name}/ for {item.name}: {exc}")
                progress.record_error()
                progress.advance()
            continue

        for item in files:
            if progress.stopped:
                return "shutil.move"
            try:
                dst = _unique_destination(dest_dir, item.name)
                shutil.move(str(item), str(dst))
                progress.record_success()
                progress.log(f"Moved: {item.name} -> {dest_dir.name}/{dst.name}")
            except OSError as exc:
                progress.log(f"[ERROR] Move failed ({item.name}): {exc}")
                progress.record_error()
            finally:
                progress.advance()

    return "shutil.move" if moved_any_target else "none"


def run_pipeline(cfg: Config, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    """Execute enabled pipeline steps sequentially across every queued media directory with timing."""
    step_runners = (
        ("convert", _step_convert_videos),
        ("compress", _step_compress_photos),
        ("rename", _step_rename_files),
        ("raw", _step_compress_raw),
        ("move", _step_move_files),
    )
    for directory in cfg.target_dirs:
        if progress.stopped:
            return
        progress.log(f"--- Processing: {directory} ---")
        for step_key, runner in step_runners:
            if step_key not in cfg.run_steps or progress.stopped:
                continue
            done_before = progress.done_count()
            t0 = time.monotonic()
            backend = runner(directory, cfg, progress, checkpoint)
            elapsed = time.monotonic() - t0
            items_done = max(0, progress.done_count() - done_before)
            progress.record_step_timing(step_key, elapsed, items_done, backend or "")


# ==================================================
# ENTRY POINT
# ==================================================


def main() -> None:
    try:
        preset_key, path_args = parse_cli_args()
    except ValueError as exc:
        print(f"ERROR: {exc}")
        print('Usage: python "CCP (Work File).py" [--preset 0|1|2|3|4] [folder_or_file ...]')
        sys.exit(2)

    try:
        target_dir, roots = resolve_input_roots(path_args)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}")
        if sys.stdin.isatty() and preset_key is None:
            input("Press Enter to exit...")
        sys.exit(1)

    settings = load_app_settings()
    ff_bin, _, ex_bin = refresh_tool_bins()
    has_ffmpeg = ff_bin is not None
    has_exiftool = ex_bin is not None
    if settings.auto_detect and preset_key is None:
        print("Detecting system hardware & video codecs...")
        sys.stdout.flush()
    # Skip eager hardware detection when AUTO_DETECT="off" or running headless via --preset.
    sys_profile = detect_system_profile(enabled=(settings.auto_detect and preset_key is None), has_ffmpeg=has_ffmpeg)

    discovered, stats_map = discover_media_dirs_with_stats(roots)
    if not discovered:
        if not sys.stdin.isatty() or preset_key is not None:
            print_header()
            print(f"No supported photo, video, or RAW files were found in: {target_dir}")
            if preset_key is not None:
                sys.exit(1)
            return
        # Allow building a Batch Mode queue or opening Requirements Check when launched in an empty folder
        empty_status = ""
        while not discovered:
            clear_screen()
            print_header()
            line1, line2 = format_system_banner(sys_profile, has_ffmpeg)
            print(line1)
            print(line2)
            print()
            print(f"No supported photo, video, or RAW files were found in: {target_dir}")
            if empty_status:
                print(f"\n> {empty_status}")
                empty_status = ""
            print()
            raw = input(
                "Enter/drag folder path(s) for Batch Queue, R for System Check (Enter to exit): "
            ).strip()
            if not raw:
                return
            if raw.lower() == "r" and not Path(raw).exists():
                sys_profile, has_ffmpeg, has_exiftool, _, _ = subpage_system_requirements(
                    settings, sys_profile, has_ffmpeg, has_exiftool
                )
                continue
            added_roots, invalid = resolve_batch_input_folders(raw)
            notes: list[str] = []
            if invalid:
                notes.append("Not found: " + ", ".join(invalid))
            if added_roots:
                append_folders_to_queue(added_roots, discovered, [], stats_map)
                if discovered:
                    target_dir = compute_anchor_dir(discovered)
                    break
                notes.append("No supported photo, video, or RAW files found in the entered folder(s).")
            empty_status = " | ".join(notes) if notes else "Enter a valid folder path or press Enter to exit."

    cfg = prompt_config(
        target_dir,
        discovered,
        stats_map,
        settings=settings,
        sys_profile=sys_profile,
        forced_preset=preset_key,
    )
    if cfg.smart_storage_sense:
        proceed, storage_summary = check_smart_storage_sense(cfg)
        cfg.storage_summary = storage_summary
        if not proceed:
            print("Aborted by user due to Smart Storage Sense warning. No files were modified.")
            if sys.stdin.isatty() and preset_key is None:
                input("Press Enter to exit...")
            return

    bytes_before = compute_media_bytes(cfg.target_dirs)
    total_ops = compute_initial_total(cfg, stats_map)

    checkpoint = Checkpoint(cfg.target_dir / CHECKPOINT_FILENAME, cfg.checkpoint_mode, pipeline_signature(cfg))
    checkpoint.load()

    progress = ProgressTracker(total=total_ops, metrics=set(cfg.progress_metrics))
    apply_pending_renames(checkpoint, progress, photo_mode=cfg.photo_mode)

    listener = start_quit_listener(progress) if sys.stdin.isatty() else None
    progress.draw()
    if sys.stdin.isatty():
        if listener is not None:
            print("\nPress 'q' to quit at any time.\n")
        else:
            print("\nPress Ctrl+C to quit.\n")

    try:
        run_pipeline(cfg, progress, checkpoint)
    except KeyboardInterrupt:
        progress.request_stop()
    finally:
        checkpoint.flush(compact=True)
        progress.mark_finished()
        progress.shutdown()
        if listener is not None:
            listener.join(timeout=1.0)

    bytes_after = compute_media_bytes(cfg.target_dirs)
    if progress.stopped:
        status = "STOPPED BY USER"
    elif progress.errors:
        status = "COMPLETED WITH ERRORS"
    else:
        status = "COMPLETED"

    input_stats = aggregate_stats(cfg.target_dirs, stats_map)
    format_parts = [
        f"{input_stats.jpg} JPG" if input_stats.jpg else None,
        f"{input_stats.png} PNG" if input_stats.png else None,
        f"{input_stats.jxl} JXL" if input_stats.jxl else None,
        f"{input_stats.raw} RAW" if input_stats.raw else None,
        f"{input_stats.mov} MOV" if input_stats.mov else None,
        f"{input_stats.mp4} MP4" if input_stats.mp4 else None,
    ]
    summary_lines = [
        f"Status:    {status}",
        f"Folders:   {len(cfg.target_dirs)}",
        f"Input:     {input_stats.total} media file(s) ({', '.join(x for x in format_parts if x) or 'none'})",
        f"Succeeded: {progress.succeeded} | Skipped: {progress.skipped} | Errors: {progress.errors}",
    ]
    if bytes_before > 0:
        diff = bytes_before - bytes_after
        pct = (diff / bytes_before) * 100
        if bytes_after <= bytes_before:
            delta_text = f"saved {format_size(diff)}, {pct:.1f}%"
        else:
            delta_text = f"grew +{format_size(bytes_after - bytes_before)}, +{abs(pct):.1f}%"
        summary_lines.append(
            f"Storage:   {format_size(bytes_before)} -> {format_size(bytes_after)} ({delta_text})"
        )
    summary_lines.extend(progress.format_step_breakdown_lines())
    summary_lines.append(progress.format_timing_line())

    print()
    print("=" * 40)
    print(f"            {status}")
    print("=" * 40)
    for line in summary_lines:
        print(line)
    print()

    if not progress.stopped and not progress.errors:
        checkpoint.clear()

    if cfg.always_save_log:
        try:
            saved_path = export_log_txt(cfg, progress, summary_lines)
            print(f"Log automatically saved to: {saved_path}")
        except OSError as exc:
            print(f"Could not save log: {exc}")
    else:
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
    try:
        main()
    except Exception as exc:
        print(f"\nFATAL ERROR: {exc}")
        if sys.stdin.isatty():
            input("Press Enter to exit...")
        raise
