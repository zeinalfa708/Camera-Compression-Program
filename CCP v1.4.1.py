#!/usr/bin/env python3
# Camera Compression Program (CCP)
# 2026 Zeinalfa708
#
# Versioning Format: (Proud.Improvement.Kid)
# - Proud:       Only change if the program changes massively or becomes a nearly different program.
# - Improvement: Change when a few or many features are added.
# - Kid:         Change for bug fixes, a single update, minor tweaks, or experimental changes.
# Note: Always update __version__ below whenever modifying this program.

__version__ = "1.4.1"

import ctypes
import json
import math
import os
import platform
import re
import shlex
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

try:
    import msvcrt
except ImportError:  # Non-Windows fallback safety
    msvcrt = None  # type: ignore[assignment]

# ==================================================
# IN-FILE CONFIGURATION (ALL USER-EDITABLE SETTINGS)
# Defaulted for maximum compatibility across devices.
# ==================================================

# --- Platform, Hardware & Performance ---
# AUTO_DETECT: "on" (default, detect CPU cores/threads, RAM, GPU & codecs on startup)
#              or "off" (skip startup hardware probing).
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
JXL_EXTENSIONS = {".jxl"}
PHOTO_EXTENSIONS = JPEG_EXTENSIONS | JXL_EXTENSIONS
RAW_EXTENSIONS = {".cr2", ".dng", ".raf", ".arw", ".nef"}
COMPRESSIBLE_RAW_EXTENSIONS = RAW_EXTENSIONS - {".dng"}
VIDEO_EXTENSIONS = {".mp4", ".mov"}
TIMESTAMP_IMAGE_EXTENSIONS = PHOTO_EXTENSIONS | RAW_EXTENSIONS
MEDIA_EXTENSIONS = PHOTO_EXTENSIONS | RAW_EXTENSIONS | VIDEO_EXTENSIONS

INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

STEP_KEYS = ("convert", "compress", "rename", "raw", "move")
STEP_LABELS = {
    "convert": "Convert MOV to MP4",
    "compress": "Compress Photos (JPEG / JPEG XL)",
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
class FolderStats:
    """Single-pass media counts and byte totals for a directory."""

    jpg: int = 0
    jxl: int = 0
    raw: int = 0
    compressible_raw: int = 0
    mov: int = 0
    mp4: int = 0
    total: int = 0
    total_bytes: int = 0

    def add(self, other: "FolderStats") -> None:
        self.jpg += other.jpg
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
    cpu_load_limit: int = 100
    gpu_load_limit: int = 100
    max_workers: int = 0
    detected_cpu_threads: int = 1
    system_summary: str = ""
    has_ffmpeg: bool = True
    has_exiftool: bool = True


# ==================================================
# SYSTEM TELEMETRY (CPU / GPU) & PLATFORM AUTO-DETECTION
# ==================================================

# Allow nvidia-smi discovery on Windows, Linux, and WSL systems
_NVIDIA_SMI = shutil.which("nvidia-smi")
_ENCODER_PROBE_CACHE: dict[str, bool] = {}
_FFMPEG_ENCODERS_CACHE: set[str] | None = None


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

    # 2. Windows Display Adapter registry class (instant, works on Win10/11+)
    if os.name == "nt":
        try:
            import winreg

            display_class_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, display_class_path) as class_key:
                idx = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(class_key, idx)
                        idx += 1
                    except OSError:
                        break
                    if not sub_name.isdigit():
                        continue
                    try:
                        with winreg.OpenKey(class_key, sub_name) as sub_key:
                            desc, _ = winreg.QueryValueEx(sub_key, "DriverDesc")
                            if isinstance(desc, str):
                                low = desc.lower()
                                if "microsoft basic" in low or "remote display" in low:
                                    continue
                                _add_gpu(desc)
                    except OSError:
                        continue
        except OSError:
            pass
    elif sys.platform == "darwin":
        try:
            res = subprocess.run(
                ["system_profiler", "SPDisplaysDataType"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    if "Chipset Model:" in line:
                        _add_gpu(line.split(":", 1)[1])
        except (OSError, subprocess.SubprocessError):
            pass
        if not detected and platform.machine().lower() == "arm64":
            _add_gpu("Apple Silicon GPU")
    else:
        lspci = shutil.which("lspci")
        if lspci:
            try:
                res = subprocess.run([lspci], capture_output=True, text=True, timeout=2.0)
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        low = line.lower()
                        if "vga compatible controller" in low or "3d controller" in low or "display controller" in low:
                            parts = line.split(":", 2)
                            _add_gpu(parts[-1] if len(parts) >= 3 else line)
            except (OSError, subprocess.SubprocessError):
                pass
        if not detected:
            drm_root = Path("/sys/class/drm")
            vendor_map = {"0x10de": "NVIDIA GPU", "0x8086": "Intel GPU", "0x1002": "AMD GPU"}
            if drm_root.is_dir():
                for vendor_file in sorted(drm_root.glob("card*/device/vendor")):
                    try:
                        vid = vendor_file.read_text(encoding="utf-8").strip().lower()
                        if vid in vendor_map:
                            _add_gpu(vendor_map[vid])
                    except OSError:
                        continue

    return tuple(detected)


def get_compiled_ffmpeg_encoders() -> set[str]:
    """Query FFmpeg once for compiled video encoders to avoid probing missing ones."""
    global _FFMPEG_ENCODERS_CACHE
    if _FFMPEG_ENCODERS_CACHE is not None:
        return _FFMPEG_ENCODERS_CACHE
    encoders: set[str] = set()
    try:
        res = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0].startswith("V"):
                    encoders.add(parts[1])
    except (OSError, subprocess.SubprocessError):
        pass
    _FFMPEG_ENCODERS_CACHE = encoders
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


def get_cpu_thread_budget(cfg: Config) -> int:
    """Compute allowed CPU threads from detected logical threads and CPU load limit (10-100%)."""
    threads = max(1, cfg.detected_cpu_threads or (os.cpu_count() or 1))
    limit = max(10, min(100, cfg.cpu_load_limit))
    return max(1, math.ceil(threads * (limit / 100.0)))


def compute_photo_workers(cfg: Config, task_count: int) -> tuple[int, int]:
    """Return (worker_count, threads_per_worker) honoring CPU load limit and MAX_WORKERS."""
    if task_count <= 0:
        return 1, 1
    cpu_budget = get_cpu_thread_budget(cfg)
    allowed = min(cfg.max_workers, cpu_budget) if cfg.max_workers > 0 else cpu_budget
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


class ProgressTracker:
    """Thread-safe terminal progress bar with speed, ETA, telemetry, and throttled redraws."""

    def __init__(self, total: int = 0, metrics: set[str] | None = None) -> None:
        self._lock = threading.Lock()
        self.done = 0
        self.total = total
        self.stop_event = threading.Event()
        self._last_len = 0
        self._last_draw_time = 0.0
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
                self._draw_locked(force=True)

    def add_total(self, delta: int) -> None:
        with self._lock:
            self.total += delta
            self._draw_locked()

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
    global CHECKPOINT, PROGRESS, INTEGRITY, ALWAYS_SAVE_LOG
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
    try:
        cmd = [
            "ffmpeg",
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
    """Crash-recovery checkpoint supporting off, speed (10s batched JSON), and accuracy (append-only JSONL)."""

    def __init__(self, path: Path, mode: str, signature: str) -> None:
        self.path = path
        self.jsonl_path = path.with_suffix(".jsonl")
        self.mode = mode
        self.signature = signature
        self.done: set[str] = set()
        self.pending_renames: list[tuple[str, str]] = []
        self._lock = threading.Lock()
        self._dirty = 0
        self._last_flush = time.monotonic()
        self.mismatch = False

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
                if isinstance(rec.get("done"), str):
                    self.done.add(rec["done"])
                elif isinstance(rec.get("undone"), str):
                    self.done.discard(rec["undone"])

        return len(self.done) if loaded_any else None

    def contains(self, key: str) -> bool:
        with self._lock:
            return key in self.done

    def mark(self, key: str, progress: ProgressTracker | None = None) -> None:
        if self.mode == "off":
            return
        with self._lock:
            self.done.add(key)
            if self.mode == "accuracy":
                self._append_journal_locked({"sig": self.signature, "done": key})
            else:
                self._dirty += 1
                due = (
                    self._dirty >= CHECKPOINT_BATCH_SIZE
                    or (time.monotonic() - self._last_flush) >= CHECKPOINT_BATCH_SECONDS
                )
                if due:
                    self._flush_locked()

    def unmark(self, key: str) -> None:
        if self.mode == "off":
            return
        with self._lock:
            if key in self.done:
                self.done.discard(key)
                if self.mode == "accuracy":
                    self._append_journal_locked({"sig": self.signature, "undone": key})
                else:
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
        for p in (self.path, self.path.with_suffix(".json.tmp"), self.jsonl_path):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

    def _append_journal_locked(self, record: dict[str, str]) -> bool:
        try:
            with self.jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        except OSError:
            return False
        self._last_flush = time.monotonic()
        return True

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
        "vcodec": cfg.vcodec,
        "video_codec": cfg.video_codec_family,
        "rate_mode": cfg.video_rate_mode,
        "bitrate": cfg.video_bitrate,
        "crf": cfg.video_crf,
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
    found.sort(key=lambda p: p.name.casefold())
    return found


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


def print_header() -> None:
    print("=" * 48)
    print(f"   PHOTO / VIDEO ORGANIZER  v{__version__}")
    print("   Copyright (c) 2026 Zeinalfa708. All Rights Reserved.")
    print("=" * 48)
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


def find_cjxl() -> Path | None:
    for name in ("cjxl.exe", "cjxl"):
        executable = shutil.which(name)
        if executable:
            return Path(executable)
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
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


def start_quit_listener(progress: ProgressTracker) -> threading.Thread | None:
    if msvcrt is None:
        return None

    def _listener() -> None:
        while not progress.stopped:
            if msvcrt.kbhit():
                key = msvcrt.getwch()
                if key in {"\x00", "\xe0"}:
                    msvcrt.getwch()
                    continue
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


def batch_copy_photo_exif(
    pairs: list[tuple[Path, Path]],
    kind: str,
    integrity: bool,
    has_exiftool: bool = True,
    chunk_size: int = EXIF_BATCH_SIZE,
) -> set[Path]:
    """Copy EXIF metadata for many photos in batched ExifTool calls. Returns set of valid target Paths."""
    valid_targets: set[Path] = set()
    if not pairs:
        return valid_targets

    if not has_exiftool:
        for _, dst in pairs:
            if photo_output_ok(dst, dst.stem, kind, integrity):
                valid_targets.add(dst)
        return valid_targets

    # Group by source parent directory & source extension so -TagsFromFile "%f.<ext>" maps 1-to-1
    grouped: dict[tuple[Path, str], list[tuple[Path, Path]]] = {}
    for src, dst in pairs:
        grouped.setdefault((src.parent, src.suffix.lstrip(".")), []).append((src, dst))

    for (src_dir, src_ext), items in grouped.items():
        tag_pattern = str(src_dir / f"%f.{src_ext}")
        for start in range(0, len(items), chunk_size):
            chunk = items[start : start + chunk_size]
            target_args = [str(dst) for _, dst in chunk]
            try:
                res = subprocess.run(
                    [
                        "exiftool",
                        "-q",
                        "-q",
                        "-TagsFromFile",
                        tag_pattern,
                        "-all:all",
                        "-Orientation=",
                        "-overwrite_original",
                        *target_args,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            except OSError:
                continue
            if res.returncode != 0:
                continue
            for _, dst in chunk:
                if photo_output_ok(dst, dst.stem, kind, integrity):
                    valid_targets.add(dst)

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
                        if not dest.exists() or file_size(dest) == 0:
                            backup.replace(dest)
                        else:
                            backup.unlink(missing_ok=True)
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
        print(f"Sub-Page: Batch Mode — Folder Queue ({len(queue_selected)} queued, {stats.total} files, {format_size(stats.total_bytes)})")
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
# INTERACTIVE CONFIGURATION (STREAMLINED FAST WORKFLOW)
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


def resolve_input_roots(argv: list[str] | None = None) -> tuple[Path, list[Path]]:
    """Resolve target directory directly from drag-and-drop CLI args or current working directory (no Path menu)."""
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


def subpage_select_folders(root: Path, discovered: list[Path], current: list[Path], stats_map: dict[Path, FolderStats]) -> list[Path]:
    """Optional sub-page for selecting specific subfolders when multiple folders contain media."""
    selected = set(current)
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
        raw = input("Toggle folder numbers (e.g. 1 3): ").strip().lower()
        if not raw:
            if selected:
                return [d for d in discovered if d in selected]
            print("Select at least one folder.")
            time.sleep(0.7)
            continue
        if raw == "a":
            selected = set(discovered)
            continue
        if raw == "n":
            selected.clear()
            continue
        tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
        if not tokens or any(not t.isdigit() or not (1 <= int(t) <= len(discovered)) for t in tokens):
            print(f"Enter folder numbers (1-{len(discovered)}), A, N, or press Enter.")
            time.sleep(0.7)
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
    hints = {
        "convert": f"{stats.mov} MOV",
        "compress": f"{stats.jpg} JPG",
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
        raw = input("Toggle step numbers (e.g. 1 2): ").strip().lower()
        if not raw:
            if selected:
                return tuple(s for s in STEP_KEYS if s in selected)
            print("Select at least one step.")
            time.sleep(0.7)
            continue
        if raw == "a":
            selected = set(STEP_KEYS)
            continue
        if raw == "n":
            selected.clear()
            continue
        tokens = [t for t in re.split(r"[\s,;]+", raw) if t]
        if not tokens or any(not t.isdigit() or not (1 <= int(t) <= len(STEP_KEYS)) for t in tokens):
            print(f"Enter step numbers (1-{len(STEP_KEYS)}), A, N, or press Enter.")
            time.sleep(0.7)
            continue
        for t in tokens:
            step = STEP_KEYS[int(t) - 1]
            if step in selected:
                selected.remove(step)
            else:
                selected.add(step)


def subpage_runtime_options(settings: AppSettings, sys_profile: SystemProfile | None = None) -> AppSettings:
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
    cpu_load_limit = settings.cpu_load_limit
    gpu_load_limit = settings.gpu_load_limit
    max_workers = settings.max_workers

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
        print()
        print("  Enter. Save & Done")
        raw = input("Select option (1-10): ").strip()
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
                or cpu_load_limit != settings.cpu_load_limit
                or gpu_load_limit != settings.gpu_load_limit
                or max_workers != settings.max_workers
            )
            if changed:
                ok, detail = save_runtime_options_to_script(updated_settings)
                if ok:
                    print(f"Runtime options saved permanently to {detail}.")
                else:
                    print(f"WARNING: Applied for this run, but could not save to file: {detail}")
                time.sleep(0.7)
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
        else:
            print("Enter 1-10 to change an option, or press Enter to save and return.")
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
        audio_channel_mode=settings.default_audio_channel,
        audio_codec=settings.default_audio_codec,
        audio_bitrate=settings.default_audio_bitrate,
        pcm_bit_depth=settings.default_pcm_bits,
        raw_compress=raw_compress,
        raw_delete_original=raw_del,
        rename_profile=settings.default_rename_profile,
        event_name=settings.default_event_name or None,
    )


def _prompt_audio_submenu(cfg: Config, action: str) -> None:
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
        cfg.audio_channel_mode = audio_ch_options[ask_choice(f"Audio Routing [{def_ch}]: ", audio_ch_options, default=def_ch)]
        return

    if action == "audio_codec":
        if cfg.audio_channel_mode == "delete":
            print("Audio is currently set to Delete Sound. Change Audio Routing first.")
            time.sleep(1.0)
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
            print("Audio is currently set to Delete Sound. Change Audio Routing first.")
            time.sleep(1.0)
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
            print("FLAC is compressed lossless and does not use a fixed bitrate.")
            time.sleep(1.0)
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
        steps_desc = "All 5 steps" if cur.default_steps == STEP_KEYS else ", ".join(STEP_SHORT_LABELS[s] for s in cur.default_steps)
        hw_desc = cur.vcodec_explicit if cur.vcodec_explicit else BACKEND_LABELS.get(cur.vcodec_backend, cur.vcodec_backend)
        rt_desc = (
            f"{hw_desc} | {format_load_limits_label(cur.cpu_load_limit, cur.gpu_load_limit, cur.max_workers)} "
            f"| CP: {cur.checkpoint_mode} | Integrity: {'on' if cur.integrity_check else 'off'}"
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
                print(f"Default settings saved and overwritten in {detail}.")
            else:
                print(f"WARNING: Applied for this session, but could not overwrite file: {detail}")
            time.sleep(0.8)
            return cur

        if raw not in menu_opts:
            print("Enter 1-9 to change a default setting, or press Enter to save and overwrite.")
            time.sleep(0.7)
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
                achoice = input("Choice [Enter]: ").strip()
                if not achoice:
                    break
                if achoice == "1":
                    _prompt_audio_submenu(temp_cfg, "audio_routing")
                elif achoice == "2":
                    _prompt_audio_submenu(temp_cfg, "audio_codec")
                elif achoice == "3":
                    _prompt_audio_submenu(temp_cfg, "audio_bitrate")
                else:
                    print("Enter 1-3 or press Enter to return.")
                    time.sleep(0.7)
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
            updated_rt = subpage_runtime_options(cur, sys_profile=sys_profile)
            cur.vcodec_backend = updated_rt.vcodec_backend
            cur.vcodec_explicit = updated_rt.vcodec_explicit
            cur.video_codec = updated_rt.video_codec
            cur.checkpoint_mode = updated_rt.checkpoint_mode
            cur.progress_metrics = updated_rt.progress_metrics
            cur.integrity_check = updated_rt.integrity_check
            cur.always_save_log = updated_rt.always_save_log
            cur.auto_detect = updated_rt.auto_detect
            cur.cpu_load_limit = updated_rt.cpu_load_limit
            cur.gpu_load_limit = updated_rt.gpu_load_limit
            cur.max_workers = updated_rt.max_workers

        elif act == "reset":
            cur = factory_default_settings()
            ok, detail = save_runtime_options_to_script(cur)
            if ok:
                print(f"All defaults reset to factory values and saved in {detail}.")
            else:
                print(f"Reset to factory values for this session (could not write file: {detail}).")
            time.sleep(0.8)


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
) -> None:
    clear_screen()
    print_header()
    if cfg.system_summary:
        print(f"System:           {cfg.system_summary}")
    print(f"Target Folder:    {cfg.target_dir} ({len(cfg.target_dirs)} folder(s), {format_size(stats.total_bytes)})")
    parts = [
        f"{stats.jpg} JPG" if stats.jpg else None,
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
        print(f"Video Encoding:   {format_video_summary(cfg)}")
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
        f"| Auto-Log {'on' if cfg.always_save_log else 'off'}"
    )
    for w in warnings:
        print(f"WARNING: {w}")
    if not cfg.has_exiftool:
        print("WARNING: exiftool not found in PATH — EXIF copy & EXIF date sorting will use file timestamps.")
    if cfg.vcodec_fallback and cfg.vcodec_fallback_note:
        print(f"WARNING: {cfg.vcodec_fallback_note}")
    if not cfg.has_ffmpeg and (
        ("convert" in cfg.run_steps and stats.mov > 0)
        or ("compress" in cfg.run_steps and cfg.photo_mode in {"jpeg_low", "jpeg_standard", "jxl_lossy"} and stats.jpg > 0)
    ):
        print("\nERROR: ffmpeg.exe was not found in PATH. Install FFmpeg to convert/compress media.")
    if "compress" in cfg.run_steps and cfg.photo_mode == "jxl_lossless" and not cfg.cjxl_path:
        print("\nERROR: cjxl.exe (libjxl) was not found. Install libjxl to use JPEG XL Lossless Transcoding.")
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

    need_photo = "compress" in run_steps and stats.jpg > 0
    need_video = "convert" in run_steps and stats.mov > 0
    need_raw = "raw" in run_steps and stats.compressible_raw > 0

    if need_photo:
        clear_screen()
        print_header()
        print(f"Custom Setup — Photo Compression ({stats.jpg} JPG)\n")
        print("  1. Skip")
        print("  2. JPEG Low")
        print("  3. JPEG Standard")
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
            def_v = "7" if cfg.video_rate_mode == "crf" else {
                "6M": "1",
                "12M": "2",
                "24M": "3",
                "50M": "4",
                "100M": "5",
            }.get(cfg.video_bitrate, "1")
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
                        _prompt_audio_submenu(cfg, crf_act)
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
                _prompt_audio_submenu(cfg, vaction)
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
) -> Config:
    """Single-screen Quick-Start launcher with System Auto-Detection, Load Limits, Batch Queue, and Defaults."""
    if settings is None:
        settings = load_app_settings()
    has_ffmpeg = shutil.which("ffmpeg") is not None
    if sys_profile is None:
        sys_profile = detect_system_profile(enabled=settings.auto_detect, has_ffmpeg=has_ffmpeg)

    cur_target_dir = target_dir
    cur_discovered = list(discovered_dirs)
    selected_dirs = list(discovered_dirs)
    run_steps: tuple[str, ...] = settings.default_steps

    while True:
        stats = aggregate_stats(selected_dirs, stats_map)
        clear_screen()
        print_header()
        print(f"Target Folder:  {cur_target_dir} ({len(selected_dirs)}/{len(cur_discovered)} folder(s), {format_size(stats.total_bytes)})")
        parts = [
            f"{stats.jpg} JPG" if stats.jpg else None,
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
        print("  3. High Quality            - JPEG Standard, Video 24Mbps, Lossy DNG, Keep RAW, Date Naming")
        print("  4. Preserve Quality        - JPEG Skip,     Video 50Mbps, Skip DNG,  Keep RAW, Date Naming")
        print("  5. Custom Setup... (Default)")
        print()
        print("Optional Sub-Pages:")
        print("  B. Batch Mode (Enter Path / Drag & Drop Folder Queue)")
        print("  D. Default Settings (Set & Overwrite App Defaults)")
        print("  S. Select Steps to Run")
        if len(cur_discovered) > 1:
            print("  F. Select Subfolders")
        print("  O. Runtime Options (Codec / Load Limit / Workers / Auto-Detect / CP / Telemetry)")
        print()

        menu_options: dict[str, str] = {
            "0": "default_run",
            "1": "preset_1",
            "2": "preset_2",
            "3": "preset_3",
            "4": "preset_4",
            "5": "custom",
            "b": "sub_batch",
            "d": "sub_defaults",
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
            settings = subpage_default_settings(settings, stats, sys_profile=sys_profile)
            if run_steps == prev_def_steps:
                run_steps = settings.default_steps
            if settings.auto_detect != prev_auto:
                sys_profile = detect_system_profile(enabled=settings.auto_detect, has_ffmpeg=has_ffmpeg)
            continue
        if action == "sub_steps":
            run_steps = subpage_select_steps(run_steps, stats)
            continue
        if action == "sub_folders":
            selected_dirs = subpage_select_folders(cur_target_dir, cur_discovered, selected_dirs, stats_map)
            continue
        if action == "sub_options":
            prev_auto = settings.auto_detect
            settings = subpage_runtime_options(settings, sys_profile=sys_profile)
            if settings.auto_detect != prev_auto:
                sys_profile = detect_system_profile(enabled=settings.auto_detect, has_ffmpeg=has_ffmpeg)
            continue
        if not selected_dirs:
            print("Queue is empty. Press B to add at least one folder with supported media.")
            time.sleep(1.0)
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
        cfg = Config(
            target_dir=cur_target_dir,
            target_dirs=final_dirs,
            run_steps=run_steps,
            video_codec_family=settings.video_codec,
            audio_channel_mode=settings.default_audio_channel,
            audio_codec=settings.default_audio_codec,
            audio_bitrate=settings.default_audio_bitrate,
            pcm_bit_depth=settings.default_pcm_bits,
            **preset_values,  # type: ignore[arg-type]
        )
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
    cfg.cpu_load_limit = settings.cpu_load_limit
    cfg.gpu_load_limit = settings.gpu_load_limit
    cfg.max_workers = settings.max_workers
    cfg.detected_cpu_threads = sys_profile.cpu_threads
    cfg.system_summary = (
        f"{sys_profile.os_name} ({sys_profile.arch}) | "
        f"{sys_profile.cpu_cores}C/{sys_profile.cpu_threads}T | "
        f"{(sys_profile.gpus[0] if sys_profile.gpus else 'No GPU detected')}"
        if sys_profile.probed
        else f"{sys_profile.os_name} ({sys_profile.arch}) | {sys_profile.cpu_threads}T (Auto-Detect OFF)"
    )
    cfg.has_ffmpeg = has_ffmpeg
    cfg.has_exiftool = shutil.which("exiftool") is not None

    if "compress" in run_steps and cfg.photo_mode == "jxl_lossless" and final_stats.jpg > 0:
        cfg.cjxl_path = find_cjxl()
    if "raw" in run_steps and cfg.raw_compress and final_stats.compressible_raw > 0:
        cfg.dng_converter = find_dng_converter()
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

    print_config_summary(cfg, final_stats, preset_name=preset_name, warnings=settings.warnings)
    return cfg


def compute_initial_total(cfg: Config, stats_map: dict[Path, FolderStats]) -> int:
    total = 0
    for d in cfg.target_dirs:
        st = stats_map.get(d) or scan_folder_stats(d)
        if "convert" in cfg.run_steps:
            total += st.mov
        if "compress" in cfg.run_steps and cfg.photo_mode != "skip":
            total += st.jpg
        if "rename" in cfg.run_steps and cfg.rename_profile != "none":
            total += st.jpg + st.jxl + st.raw + st.mp4 + st.mov
        if "raw" in cfg.run_steps and cfg.raw_compress:
            total += st.compressible_raw
        if "move" in cfg.run_steps:
            total += st.mov + st.mp4 + st.raw
    return total


# ==================================================
# RENAME HELPERS (BATCH EXIF + PAIRED + _01 BURST)
# ==================================================


def batch_get_exif_timestamps(
    files: list[Path],
    has_exiftool: bool = True,
    chunk_size: int = EXIF_BATCH_SIZE,
) -> dict[Path, datetime]:
    """Read capture timestamps for many files in batched ExifTool JSON calls."""
    timestamps: dict[Path, datetime] = {}
    if not files or not has_exiftool:
        return timestamps
    for start in range(0, len(files), chunk_size):
        chunk = files[start : start + chunk_size]
        try:
            result = subprocess.run(
                [
                    "exiftool",
                    "-j",
                    "-d",
                    "%Y:%m:%d %H:%M:%S",
                    "-DateTimeOriginal",
                    "-CreateDate",
                    *[str(f) for f in chunk],
                ],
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


def build_video_rate_flags(encoder: str, rate_mode: str, bitrate: str, crf: int) -> list[str]:
    """Translate Bitrate or CRF quality parameters into encoder-specific FFmpeg flags."""
    if rate_mode != "crf":
        return ["-b:v", bitrate]
    if encoder.endswith("_nvenc"):
        return ["-cq", str(crf), "-b:v", "0"]
    if encoder.endswith("_qsv"):
        return ["-global_quality", str(crf)]
    if encoder.endswith("_amf"):
        return ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
    if encoder.endswith("_videotoolbox"):
        # VideoToolbox uses quality scale 1-100 where higher is better
        vt_q = max(1, min(100, 100 - crf * 2))
        return ["-q:v", str(vt_q)]
    return ["-crf", str(crf)]


def build_video_codec_extra_flags(encoder: str) -> list[str]:
    """Return container compatibility and speed flags for the selected video encoder."""
    flags: list[str] = []
    if encoder == "libx264":
        flags.extend(["-preset", "fast"])
    elif encoder == "libx265":
        flags.extend(["-preset", "fast", "-x265-params", "log-level=error"])
    elif encoder == "libsvtav1":
        flags.extend(["-preset", "6"])
    elif encoder == "libaom-av1":
        flags.extend(["-cpu-used", "6", "-row-mt", "1"])

    if "hevc" in encoder or "265" in encoder:
        flags.extend(["-tag:v", "hvc1"])
    return flags


def build_audio_command_variants(cfg: Config) -> list[list[str]]:
    """Build MP4-compatible FFmpeg audio stream mapping, stereo routing, codec, and bitrate/bit-depth flags.

    Sample rate is intentionally omitted so FFmpeg preserves the input file's original sample rate.
    """
    if cfg.audio_channel_mode == "delete":
        return [["-map", "0:v:0", "-an"]]

    if cfg.audio_codec == "pcm":
        pcm_enc = "pcm_s24le" if cfg.pcm_bit_depth == 24 else "pcm_s16le"
        codec_flags = ["-c:a", pcm_enc, "-strict", "-2"]
    elif cfg.audio_codec == "flac":
        codec_flags = ["-c:a", "flac", "-strict", "-2"]
    elif cfg.audio_codec == "libopus":
        codec_flags = ["-c:a", "libopus", "-b:a", cfg.audio_bitrate, "-strict", "-2"]
    else:
        codec_flags = ["-c:a", cfg.audio_codec, "-b:a", cfg.audio_bitrate]

    fallback_aac = ["-c:a", "aac", "-b:a", "192k"]

    if cfg.audio_channel_mode == "mono_left":
        variants = [
            ["-map", "0:v:0", "-map", "0:a:0?", "-filter:a", "pan=mono|c0=c0", *codec_flags],
        ]
        if cfg.audio_codec != "aac":
            variants.append(["-map", "0:v:0", "-map", "0:a:0?", "-filter:a", "pan=mono|c0=c0", *fallback_aac])
        variants.append(["-map", "0:v:0", "-an"])
        return variants

    if cfg.audio_channel_mode == "mono_right":
        variants = [
            ["-map", "0:v:0", "-map", "0:a:0?", "-filter:a", "pan=mono|c0=c1", *codec_flags],
            ["-map", "0:v:0", "-map", "0:a:0?", "-filter:a", "pan=mono|c0=c0", *codec_flags],
        ]
        if cfg.audio_codec != "aac":
            variants.append(["-map", "0:v:0", "-map", "0:a:0?", "-filter:a", "pan=mono|c0=c1", *fallback_aac])
        variants.append(["-map", "0:v:0", "-an"])
        return variants

    if cfg.audio_channel_mode == "reverse_stereo":
        variants = [
            ["-map", "0:v:0", "-map", "0:a:0?", "-filter:a", "pan=stereo|c0=c1|c1=c0", *codec_flags],
            ["-map", "0:v:0", "-map", "0:a:0?", *codec_flags],
        ]
        if cfg.audio_codec != "aac":
            variants.append(["-map", "0:v:0", "-map", "0:a:0?", "-filter:a", "pan=stereo|c0=c1|c1=c0", *fallback_aac])
        variants.append(["-map", "0:v:0", "-an"])
        return variants

    # Standard Stereo
    variants = [
        ["-map", "0:v:0", "-map", "0:a:0?", *codec_flags],
    ]
    if cfg.audio_codec != "aac":
        variants.append(["-map", "0:v:0", "-map", "0:a:0?", *fallback_aac])
    variants.append(["-map", "0:v:0", "-an"])
    return variants


def encode_mov(
    mov: Path,
    cfg: Config,
    codec_lock: threading.Lock,
    cpu_threads_per_worker: int = 0,
) -> tuple[bool, str]:
    """Single-pass MOV -> MP4 encode supporting H.264/H.265/AV1, Bitrate/CRF, load limits, and audio routing."""
    output = mov.with_suffix(".mp4")
    warning = ""
    audio_variants = build_audio_command_variants(cfg)
    thread_flags = ["-threads", str(cpu_threads_per_worker)] if cpu_threads_per_worker > 0 else []

    for attempt in range(2):
        with codec_lock:
            active_codec = cfg.vcodec

        rate_flags = build_video_rate_flags(active_codec, cfg.video_rate_mode, cfg.video_bitrate, cfg.video_crf)
        extra_flags = build_video_codec_extra_flags(active_codec)

        for audio_flags in audio_variants:
            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                *thread_flags,
                "-i",
                str(mov),
                *audio_flags,
                "-map_metadata",
                "0",
                "-movflags",
                "use_metadata_tags",
                "-pix_fmt",
                "yuv420p",
                *thread_flags,
                "-c:v",
                active_codec,
                *rate_flags,
                *extra_flags,
                str(output),
            ]

            try:
                res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except OSError as exc:
                output.unlink(missing_ok=True)
                return False, str(exc)

            if res.returncode == 0 and file_size(output) > 0:
                return True, warning

        output.unlink(missing_ok=True)
        with codec_lock:
            if attempt == 1 or cfg.vcodec == "libx264":
                return False, "FFmpeg failed"
            cpu_same = CODEC_BACKEND_MAP.get(cfg.video_codec_family, CODEC_BACKEND_MAP["h264"])["cpu"][0]
            if cfg.vcodec != cpu_same and probe_encoder(cpu_same):
                cfg.vcodec = cpu_same
                cfg.vcodec_fallback = True
                warning = f"Hardware encode failed; fell back to {cpu_same}"
            elif probe_encoder("libx264"):
                cfg.vcodec = "libx264"
                cfg.vcodec_fallback = True
                warning = "Encoder failed during encode; fell back to libx264"
            else:
                return False, "FFmpeg failed"

    return False, "FFmpeg failed"


def step_convert_mov(cfg: Config, directory: Path, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    print("=" * 40)
    print("[1/5] Convert MOV to MP4")
    print("=" * 40)

    mov_files = get_files({".mov"}, directory)
    if not mov_files:
        print("No MOV files found.")
        return
    if not cfg.has_ffmpeg:
        progress.log("[ERROR] ffmpeg.exe is unavailable; MOV conversion skipped.")
        progress.record_error(len(mov_files))
        progress.advance(len(mov_files))
        return
    if cfg.vcodec_fallback:
        progress.log(f"WARNING: Selected Codec not Found — using {cfg.vcodec}")

    codec_lock = threading.Lock()

    def _run_one(
        mov: Path,
        preexisted: bool,
        cpu_threads_per_worker: int = 0,
        retry: bool = False,
    ) -> bool:
        if progress.stopped:
            return False
        output = mov.with_suffix(".mp4")
        key = checkpoint_key("mov", mov)
        src_bytes = file_size(mov)
        progress.log(f"Converting {mov.name}" + (" (retry)" if retry else ""))
        t_start = time.monotonic()
        ok, detail = encode_mov(mov, cfg, codec_lock, cpu_threads_per_worker=cpu_threads_per_worker)
        elapsed = max(0.0, time.monotonic() - t_start)
        if ok and video_output_ok(output, mov.stem, cfg.integrity_check):
            progress.note_bytes(src_bytes)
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
            with codec_lock:
                using_hw = not cfg.vcodec.startswith("lib")
            _pace_gpu_if_needed(cfg, elapsed, progress, using_hw=using_hw)
            return True
        output.unlink(missing_ok=True)
        if not progress.stopped:
            progress.log(f"[ERROR] Failed to convert {mov.name}" + (f": {detail}" if detail else ""))
        return False

    eligible: list[tuple[Path, bool]] = []
    for mov in mov_files:
        if progress.stopped:
            break
        output = mov.with_suffix(".mp4")
        key = checkpoint_key("mov", mov)
        preexisted = output.exists()
        if preexisted and video_output_ok(output, mov.stem, cfg.integrity_check):
            progress.log(f"Skipping {mov.name}: {output.name} already exists")
            checkpoint.mark(key)
            progress.record_skip()
            progress.advance()
            continue
        if preexisted:
            output.unlink(missing_ok=True)
        eligible.append((mov, preexisted))

    failed: list[tuple[Path, bool]] = []
    if eligible and not progress.stopped:
        video_workers, cpu_threads_per_worker = compute_video_workers(cfg, len(eligible))
        pool = ThreadPoolExecutor(max_workers=video_workers)
        try:
            future_map = {
                pool.submit(_run_one, mov, preexisted, cpu_threads_per_worker): (mov, preexisted)
                for mov, preexisted in eligible
            }
            for future in as_completed(future_map):
                mov, preexisted = future_map[future]
                if progress.stopped:
                    break
                if not future.result():
                    failed.append((mov, preexisted))
                    if not cfg.integrity_check:
                        progress.record_error()
                progress.advance()
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

    if cfg.integrity_check and not progress.stopped:
        retry_threads = 0 if cfg.cpu_load_limit >= 100 else get_cpu_thread_budget(cfg)
        for mov, preexisted in failed:
            if progress.stopped:
                break
            progress.add_total(1)
            if not _run_one(mov, preexisted, cpu_threads_per_worker=retry_threads, retry=True):
                progress.record_error()
            progress.advance()

    checkpoint.flush()


def _compress_one_photo_deferred_exif(
    photo: Path,
    cfg: Config,
    orig_backup_dir: Path | None,
    threads_per_worker: int,
    stop_event: threading.Event,
) -> tuple[bool, str, Path | None, Path | None]:
    """Encode a single photo without spawning per-file ExifTool.

    Returns (ok, error_or_msg, exif_src_path, exif_dst_path).
    """
    if stop_event.is_set():
        return False, "Stopped", None, None

    t_str = str(max(1, threads_per_worker))

    if cfg.photo_mode in {"jpeg_low", "jpeg_standard"}:
        assert cfg.jpeg_q is not None and orig_backup_dir is not None
        backup_src = orig_backup_dir / photo.name
        temp = photo.with_name(f"temp_{uuid.uuid4().hex}.jpg")
        try:
            photo.replace(backup_src)
        except OSError as exc:
            return False, str(exc), None, None

        try:
            ff = run_cmd([
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-threads",
                t_str,
                "-y",
                "-i",
                str(backup_src),
                "-q:v",
                cfg.jpeg_q,
                str(temp),
            ])
            if ff.returncode != 0 or not photo_output_ok(temp, temp.stem, "jpg", cfg.integrity_check):
                backup_src.replace(photo)
                return False, "FFmpeg compression failed", None, None
            temp.replace(photo)
            return True, f"Compressed {photo.name}", backup_src, photo
        except OSError as exc:
            if backup_src.exists() and not photo.exists():
                try:
                    backup_src.replace(photo)
                except OSError:
                    pass
            return False, str(exc), None, None
        finally:
            temp.unlink(missing_ok=True)

    output = photo.with_suffix(".jxl")
    temp = photo.with_name(f"temp_{uuid.uuid4().hex}.jxl")
    try:
        if cfg.photo_mode == "jxl_lossless":
            assert cfg.cjxl_path is not None
            enc = run_cmd([
                str(cfg.cjxl_path),
                "--lossless_jpeg=1",
                "-e",
                JXL_LOSSLESS_EFFORT,
                f"--num_threads={t_str}",
                str(photo),
                str(temp),
            ])
            if enc.returncode != 0 or not photo_output_ok(temp, temp.stem, "jxl", cfg.integrity_check):
                return False, "cjxl lossless transcoding failed", None, None
            temp.replace(output)
            # cjxl --lossless_jpeg=1 preserves JPEG metadata natively; no ExifTool needed
            return True, f"Converted {photo.name} -> {output.name}", photo, None

        enc = run_cmd([
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-threads",
            t_str,
            "-y",
            "-i",
            str(photo),
            "-c:v",
            "libjxl",
            "-distance",
            JXL_LOSSY_DISTANCE,
            "-effort",
            JXL_LOSSY_EFFORT,
            str(temp),
        ])
        if enc.returncode != 0 or not photo_output_ok(temp, temp.stem, "jxl", cfg.integrity_check):
            return False, "FFmpeg libjxl failed", None, None
        temp.replace(output)
        return True, f"Converted {photo.name} -> {output.name}", photo, output
    except OSError as exc:
        return False, str(exc), None, None
    finally:
        temp.unlink(missing_ok=True)


def _finalize_photo_batch(
    encoded: list[tuple[Path, str, Path | None, Path | None]],
    cfg: Config,
    progress: ProgressTracker,
    checkpoint: Checkpoint,
) -> list[Path]:
    """Run batched ExifTool copy (if needed), finalize originals, and return any failed source Paths."""
    if not encoded:
        return []

    is_jxl = cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}
    exif_pairs = [(src, dst) for _, _, src, dst in encoded if src is not None and dst is not None]
    valid_exif_dsts: set[Path] = set()
    if exif_pairs:
        kind = "jxl" if is_jxl else "jpg"
        valid_exif_dsts = batch_copy_photo_exif(
            exif_pairs,
            kind=kind,
            integrity=cfg.integrity_check,
            has_exiftool=cfg.has_exiftool,
        )

    failed_photos: list[Path] = []
    for photo, msg, src, dst in encoded:
        if dst is not None and dst not in valid_exif_dsts:
            # ExifTool batch copy failed for this item; restore original so no data is lost
            if is_jxl:
                dst.unlink(missing_ok=True)
            elif src is not None and src.exists():
                try:
                    src.replace(photo)
                except OSError:
                    pass
            failed_photos.append(photo)
            if not cfg.integrity_check:
                progress.record_error()
            progress.log(f"[ERROR] {photo.name} - Batch EXIF copy failed")
            continue

        if is_jxl:
            output = photo.with_suffix(".jxl")
            if cfg.jxl_delete_original:
                try:
                    photo.unlink()
                    progress.log(f"Converted {photo.name} -> {output.name} (deleted original)")
                except OSError as exc:
                    if "rename" in cfg.run_steps:
                        progress.add_total(1)
                    progress.log(f"Converted {photo.name} -> {output.name}, but could not delete original: {exc}")
            else:
                if "rename" in cfg.run_steps:
                    progress.add_total(1)
                progress.log(msg)
        else:
            if src is not None:
                src.unlink(missing_ok=True)
            progress.log(msg)

        checkpoint.mark(checkpoint_key("photo", photo), progress)
        progress.record_success()

    return failed_photos


def step_compress_jpeg(cfg: Config, directory: Path, progress: ProgressTracker, checkpoint: Checkpoint) -> None:
    print()
    print("=" * 40)
    print("[2/5] Compress Photos (JPEG / JPEG XL)")
    print("=" * 40)

    if cfg.photo_mode == "skip":
        print("Skipped.")
        return

    recover_stale_exif_backups(directory)

    jpg_files = get_files(JPEG_EXTENSIONS, directory)
    if not jpg_files:
        print("No JPEG files found.")
        return

    if cfg.photo_mode == "jxl_lossless" and not cfg.cjxl_path:
        progress.log("[ERROR] cjxl.exe is unavailable; lossless JPEG-to-JXL transcoding skipped.")
        progress.record_error(len(jpg_files))
        progress.advance(len(jpg_files))
        return

    if cfg.photo_mode in {"jpeg_low", "jpeg_standard", "jxl_lossy"} and not cfg.has_ffmpeg:
        progress.log("[ERROR] ffmpeg.exe is unavailable; photo compression skipped.")
        progress.record_error(len(jpg_files))
        progress.advance(len(jpg_files))
        return

    is_jxl = cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}
    eligible: list[Path] = []
    reserved: set[str] = set()
    for photo in jpg_files:
        key = checkpoint_key("photo", photo)
        if not is_jxl and checkpoint.contains(key):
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

    orig_backup_dir: Path | None = None
    if cfg.photo_mode in {"jpeg_low", "jpeg_standard"}:
        orig_backup_dir = directory / f".ccp_exif_src_{uuid.uuid4().hex[:8]}"
        orig_backup_dir.mkdir(exist_ok=True)

    try:
        workers, threads_per_worker = compute_photo_workers(cfg, len(eligible))
        retry_threads = get_cpu_thread_budget(cfg)

        encoded: list[tuple[Path, str, Path | None, Path | None]] = []
        failed: list[Path] = []

        pool = ThreadPoolExecutor(max_workers=workers)
        try:
            future_map = {
                pool.submit(
                    _compress_one_photo_deferred_exif,
                    p,
                    cfg,
                    orig_backup_dir,
                    threads_per_worker,
                    progress.stop_event,
                ): p
                for p in eligible
            }
            for future in as_completed(future_map):
                photo = future_map[future]
                if progress.stopped:
                    break
                src_bytes = file_size(photo)
                ok, msg, exif_src, exif_dst = future.result()
                if ok:
                    progress.note_bytes(src_bytes)
                    encoded.append((photo, msg, exif_src, exif_dst))
                elif not progress.stopped:
                    failed.append(photo)
                    if not cfg.integrity_check:
                        progress.record_error()
                    progress.log(f"[ERROR] {photo.name} - {msg}")
                progress.advance()
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

        failed.extend(_finalize_photo_batch(encoded, cfg, progress, checkpoint))

        if cfg.integrity_check and failed and not progress.stopped:
            retry_encoded: list[tuple[Path, str, Path | None, Path | None]] = []
            for photo in failed:
                if progress.stopped:
                    break
                progress.add_total(1)
                progress.log(f"Integrity retry for {photo.name}...")
                src_bytes = file_size(photo)
                ok, msg, exif_src, exif_dst = _compress_one_photo_deferred_exif(
                    photo, cfg, orig_backup_dir, retry_threads, progress.stop_event
                )
                if ok:
                    progress.note_bytes(src_bytes)
                    retry_encoded.append((photo, msg, exif_src, exif_dst))
                elif not progress.stopped:
                    progress.record_error()
                    progress.log(f"[ERROR] {photo.name} - {msg}")
                progress.advance()

            still_failed = _finalize_photo_batch(retry_encoded, cfg, progress, checkpoint)
            if still_failed:
                progress.record_error(len(still_failed))
    finally:
        if orig_backup_dir is not None:
            recover_stale_exif_backups(directory)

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
        exif_cache = batch_get_exif_timestamps(photo_files + raw_files, has_exiftool=cfg.has_exiftool)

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
        key = checkpoint_key("raw", raw)
        out_key = str(out.resolve()).casefold()
        if out.exists() and checkpoint.contains(key) and raw_output_ok(out, raw.stem, cfg.integrity_check):
            progress.log(f"Skipping {raw.name}: {out.name} already converted")
            progress.record_skip()
            progress.advance()
            continue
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
            res = run_cmd(
                [str(cfg.dng_converter), "-c", "-lossy", "-d", str(directory.resolve()), *[str(r.resolve()) for r in batch]]
            )
            if res.returncode != 0:
                progress.log(f"[ERROR] Adobe DNG Converter exited with code {res.returncode}.")
        except OSError as exc:
            progress.log(f"[ERROR] Failed to start Adobe DNG Converter: {exc}")

        for raw in batch:
            progress.note_bytes(file_size(raw))
            out = raw.with_suffix(".dng")
            if not raw_output_ok(out, raw.stem, cfg.integrity_check):
                out.unlink(missing_ok=True)
                progress.record_error()
                progress.log(f"[ERROR] Conversion did not create a valid DNG for {raw.name}.")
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
                if "move" in cfg.run_steps:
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
    total_dirs = len(cfg.target_dirs)
    for idx, directory in enumerate(cfg.target_dirs, start=1):
        if progress.stopped:
            break
        if total_dirs > 1:
            progress.log(f"--- Processing folder [{idx}/{total_dirs}]: {directory} ---")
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
        "=" * 48,
        f"     PHOTO / VIDEO ORGANIZER LOG v{__version__}",
        "=" * 48,
        f"Timestamp:        {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"System:           {cfg.system_summary}",
        f"Target Folder:    {cfg.target_dir} ({len(cfg.target_dirs)} folder(s))",
        f"Steps:            {', '.join(cfg.run_steps)}",
        f"Photo Mode:       {cfg.photo_label}",
        f"Video Encoding:   {format_video_summary(cfg)}",
        f"Video Audio:      {format_audio_summary(cfg)}",
        f"RAW Compression:  {'Lossy DNG' if cfg.raw_compress else 'Skip'}",
        f"Rename Profile:   {cfg.rename_profile}",
        f"Load Limits:      {format_load_limits_label(cfg.cpu_load_limit, cfg.gpu_load_limit, cfg.max_workers)}",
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
        target_dir, roots = resolve_input_roots()
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}")
        if sys.stdin.isatty():
            input("Press Enter to exit...")
        return

    settings = load_app_settings()
    has_ffmpeg = shutil.which("ffmpeg") is not None
    if settings.auto_detect:
        print("Detecting system hardware & video codecs...")
        sys.stdout.flush()
    sys_profile = detect_system_profile(enabled=settings.auto_detect, has_ffmpeg=has_ffmpeg)

    discovered, stats_map = discover_media_dirs_with_stats(roots)
    if not discovered:
        if not sys.stdin.isatty():
            print_header()
            print(f"No supported photo, video, or RAW files were found in: {target_dir}")
            return
        # Allow building a Batch Mode queue directly when launched in an empty folder
        while not discovered:
            clear_screen()
            print_header()
            line1, line2 = format_system_banner(sys_profile, has_ffmpeg)
            print(line1)
            print(line2)
            print()
            print(f"No supported photo, video, or RAW files were found in: {target_dir}")
            print()
            raw = input("Enter folder path(s) or drag & drop folder(s) for Batch Queue (Enter to exit): ").strip()
            if not raw:
                return
            added_roots, invalid = resolve_batch_input_folders(raw)
            if invalid:
                print("Not found: " + ", ".join(invalid))
            if added_roots:
                af, afl, ab = append_folders_to_queue(added_roots, discovered, [], stats_map)
                if discovered:
                    target_dir = compute_anchor_dir(discovered)
                    break
                print("No supported photo, video, or RAW files found in the entered folder(s).")
            time.sleep(1.0)

    cfg = prompt_config(
        target_dir=target_dir,
        discovered_dirs=discovered,
        stats_map=stats_map,
        settings=settings,
        sys_profile=sys_profile,
    )
    bytes_before = compute_media_bytes(cfg.target_dirs)
    total_ops = compute_initial_total(cfg, stats_map)

    checkpoint = Checkpoint(cfg.target_dir / CHECKPOINT_FILENAME, cfg.checkpoint_mode, pipeline_signature(cfg))
    checkpoint.load()

    progress = ProgressTracker(total=total_ops, metrics=set(cfg.progress_metrics))
    apply_pending_renames(checkpoint, progress)

    listener = start_quit_listener(progress) if sys.stdin.isatty() else None
    progress.draw()
    if sys.stdin.isatty():
        print("\nPress 'q' to quit at any time.\n")

    try:
        run_pipeline(cfg, progress, checkpoint)
    except KeyboardInterrupt:
        progress.request_stop()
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