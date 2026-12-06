#!/usr/bin/env python3
# Camera Compression Program (CCP)
# 2026 Zeinalfa708
#
# Versioning Format: (Proud.Improvement.Kid)
# - Proud:       Only change if the program changes massively or becomes a nearly different program.
# - Improvement: Change when a few or many features are added.
# - Kid:         Change for bug fixes, a single update, minor tweaks, or experimental changes.
# Note: Always update __version__ below whenever modifying this program.

__version__ = "1.2.0"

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
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# ==================================================
# CONFIG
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

JXL_LOSSY_DISTANCE = "2.2"
JXL_LOSSY_EFFORT = "7"
JXL_LOSSLESS_EFFORT = "9"

INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class Config:
    target_dir: Path = Path(".")
    photo_mode: str = "skip"
    jpeg_q: str | None = None
    photo_label: str = "Skip"
    jxl_delete_original: bool = True
    cjxl_path: Path | None = None
    video_bitrate: str = "6M"
    video_quality: str = "Standard"
    raw_compress: bool = False
    raw_delete_original: bool = False
    dng_converter: Path | None = None
    rename_profile: str = "none"
    event_name: str | None = None


# ==================================================
# PROGRESS & LOGGING
# ==================================================


class ProgressTracker:
    """Thread-safe terminal progress bar, logger, and stop signal."""

    def __init__(self, total: int = 0) -> None:
        self._lock = threading.Lock()
        self.done = 0
        self.total = total
        self.stop_event = threading.Event()
        self._last_len = 0
        self.logs: list[str] = []
        self.succeeded = 0
        self.skipped = 0
        self.errors = 0

    @property
    def stopped(self) -> bool:
        return self.stop_event.is_set()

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

    def _draw_locked(self, msg: str = "", width: int = 40) -> None:
        if self.total <= 0:
            return
        percent = min(self.done / self.total, 1.0)
        filled = int(width * percent)
        bar = "[" + "#" * filled + "-" * (width - filled) + "]"
        line = f"{bar} {self.done}/{self.total} {int(percent * 100)}%"
        if msg:
            line += f" {msg}"

        cols = shutil.get_terminal_size((80, 20)).columns
        max_len = max(cols - 1, 10)
        if len(line) > max_len:
            line = line[:max_len]

        self._clear_line_locked()
        sys.stdout.write(line)
        sys.stdout.flush()
        self._last_len = len(line)


# ==================================================
# HELPERS
# ==================================================


def get_files(extensions: set[str], directory: Path = Path(".")) -> list[Path]:
    """Return sorted files in `directory` matching any extension in `extensions`."""
    normalized = {ext.lower() for ext in extensions}
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in normalized
    )


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(cmd)


def clear_screen() -> None:
    """Clear the terminal screen when running interactively."""
    if sys.stdout.isatty():
        os.system("cls" if os.name == "nt" else "clear")


def print_header() -> None:
    print("=" * 44)
    print(f"   PHOTO / VIDEO ORGANIZER  v{__version__}")
    print("   Copyright (c) 2026 Ztech. All Rights Reserved.")
    print("=" * 44)
    print()


def ask_choice(prompt: str, options: dict[str, object], default: str) -> str:
    """Prompt the user for a menu choice, returning `default` on empty input."""
    while True:
        raw = input(prompt).strip()
        if not raw:
            return default
        if raw in options:
            return raw
        valid = ", ".join(options.keys())
        print(f"Invalid choice '{raw}'. Please enter one of: {valid} (or press Enter for default).")


def sanitize_event_name(name: str) -> str:
    cleaned = INVALID_FILENAME_CHARS_RE.sub("", name.strip())
    return re.sub(r"\s+", "-", cleaned).upper()


def find_cjxl() -> Path | None:
    for name in ("cjxl.exe", "cjxl"):
        executable = shutil.which(name)
        if executable:
            return Path(executable)

    search_roots = (
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("LOCALAPPDATA"),
        "C:\\",
    )
    for root in search_roots:
        if not root:
            continue
        root_path = Path(root)
        for pattern in ("*jxl*/cjxl.exe", "*jxl*/bin/cjxl.exe"):
            for candidate in root_path.glob(pattern):
                if candidate.is_file():
                    return candidate

    return None


def find_dng_converter() -> Path | None:
    executable = shutil.which("Adobe DNG Converter.exe")
    if executable:
        return Path(executable)

    program_dirs = (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"))
    for program_dir in program_dirs:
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
            return False, f"Could not verify {dng_file.name} after removing embedded RAW data: {e}"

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
    if not args:
        return Path.cwd()
    candidate = Path(args[0]).expanduser()
    if candidate.is_file():
        return candidate.parent.resolve()
    if candidate.is_dir():
        return candidate.resolve()
    raise FileNotFoundError(f"Target folder does not exist: {candidate}")


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{num_bytes} B"


def compute_folder_media_bytes(target_dir: Path) -> int:
    media_exts = PHOTO_EXTENSIONS | RAW_EXTENSIONS | VIDEO_EXTENSIONS
    total = 0
    for folder in (target_dir, target_dir / VIDEO_DIR.name, target_dir / RAW_DIR.name):
        if not folder.is_dir():
            continue
        for f in get_files(media_exts, directory=folder):
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return total


def print_config_summary(cfg: Config, preset_name: str | None = None) -> None:
    clear_screen()
    print_header()
    print(f"Target Folder:    {cfg.target_dir}")
    jpg_count = len(get_files(JPEG_EXTENSIONS, cfg.target_dir))
    jxl_count = len(get_files(JXL_EXTENSIONS, cfg.target_dir))
    raw_count = len(get_files(RAW_EXTENSIONS, cfg.target_dir))
    mov_count = len(get_files({".mov"}, cfg.target_dir))
    mp4_count = len(get_files({".mp4"}, cfg.target_dir))
    counts = [
        f"{jpg_count} JPG" if jpg_count else None,
        f"{jxl_count} JXL" if jxl_count else None,
        f"{raw_count} RAW" if raw_count else None,
        f"{mov_count} MOV" if mov_count else None,
        f"{mp4_count} MP4" if mp4_count else None,
    ]
    detected = ", ".join(c for c in counts if c) or "None"
    print(f"Detected Files:   {detected}")
    if preset_name:
        print(f"Preset:           {preset_name}")
    if cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}:
        jxl_action = "delete after conversion" if cfg.jxl_delete_original else "keep"
        print(f"Photo Mode:       {cfg.photo_label} (originals: {jxl_action})")
    else:
        print(f"Photo Mode:       {cfg.photo_label}")
    print(f"Video Quality:    {cfg.video_quality} ({cfg.video_bitrate}bps)")
    if cfg.raw_compress:
        original_action = "delete after conversion" if cfg.raw_delete_original else "keep"
        print(f"RAW Compression:  Lossy DNG (originals: {original_action})")
    else:
        print("RAW Compression:  Skip")
    print(f"Rename Profile:   {cfg.rename_profile}")
    if cfg.event_name:
        print(f"Event Name:       {cfg.event_name}")
    if cfg.photo_mode == "jxl_lossless" and not cfg.cjxl_path:
        print()
        print("ERROR: cjxl.exe (libjxl) was not found.")
        print("FFmpeg cannot perform lossless JPEG-to-JXL transcoding without increasing file size.")
        print("Install libjxl (cjxl.exe) or add it to PATH to use JPEG XL Lossless Transcoding.")
    if cfg.raw_compress and not cfg.dng_converter:
        print()
        print("ERROR: Adobe DNG Converter was not found.")
        print("Install it or add Adobe DNG Converter.exe to PATH to use RAW compression.")
    print()


def prompt_custom_config() -> Config:
    cfg = Config()

    # Photo compression mode
    clear_screen()
    print_header()
    print("Select Photo Compression:")
    print("1. Skip (Default)")
    print("2. JPEG Low")
    print("3. JPEG Standard")
    print("4. JPEG XL Lossless Transcoding (Lossless JPEG -> JXL, smaller file size)")
    print("5. JPEG XL Lossy (Target ~250-500KB/photo, higher quality)")
    print()
    photo_options: dict[str, tuple[str, str | None, str]] = {
        "1": ("skip", None, "Skip"),
        "2": ("jpeg_low", "7", "JPEG Low"),
        "3": ("jpeg_standard", "4", "JPEG Standard"),
        "4": ("jxl_lossless", None, "JPEG XL Lossless Transcoding"),
        "5": ("jxl_lossy", None, "JPEG XL Lossy"),
    }
    photo_choice = ask_choice("Choice: ", photo_options, default="1")
    cfg.photo_mode, cfg.jpeg_q, cfg.photo_label = photo_options[photo_choice]

    if cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}:
        clear_screen()
        print_header()
        print("What should happen to the original JPEG file?")
        print("1. Delete after successful conversion (Default)")
        print("2. Keep it")
        print()
        jxl_orig_choice = ask_choice("Choice: ", {"1": "Delete", "2": "Keep"}, default="1")
        cfg.jxl_delete_original = jxl_orig_choice == "1"

    # Video quality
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
    video_choice = ask_choice("Choice: ", video_options, default="1")
    cfg.video_bitrate, cfg.video_quality = video_options[video_choice]

    # RAW compression
    clear_screen()
    print_header()
    print("Select RAW Compression:")
    print("1. Skip (Default)")
    print("2. Convert to Lossy DNG")
    print()
    raw_choice = ask_choice("Choice: ", {"1": "Skip", "2": "Lossy DNG"}, default="1")
    cfg.raw_compress = raw_choice == "2"

    if cfg.raw_compress:
        clear_screen()
        print_header()
        print("What should happen to the original RAW file?")
        print("1. Keep it (Default)")
        print("2. Delete after successful conversion")
        print()
        delete_choice = ask_choice("Choice: ", {"1": "Keep", "2": "Delete"}, default="1")
        cfg.raw_delete_original = delete_choice == "2"

    # Rename profile
    clear_screen()
    print_header()
    print("Select Rename Profile:")
    print("1. Don't Rename (Default)")
    print("2. Sequence (0001, 0002, ... and remove IMG/MVI prefixes)")
    print("3. Date (YYYYMMDD_HHMMSS, add seq only for duplicates)")
    print("4. Date with Event Name (YYYYMMDD_EVENT-NAME, add seq only for duplicates)")
    print("5. Event Name Sequence (EVENT-NAME_0001)")
    print()
    rename_options = {
        "1": "none",
        "2": "sequence",
        "3": "date",
        "4": "date_event",
        "5": "event",
    }
    rename_choice = ask_choice("Choice: ", rename_options, default="1")
    cfg.rename_profile = rename_options[rename_choice]

    if cfg.rename_profile in {"date_event", "event"}:
        print()
        while True:
            raw_event = input("Enter event name (spaces will be replaced with dashes): ")
            sanitized = sanitize_event_name(raw_event)
            if sanitized:
                cfg.event_name = sanitized
                break
            print("Event name cannot be empty or contain only invalid filename characters.")

    return cfg


def prompt_config(target_dir: Path | None = None) -> Config:
    resolved_dir = target_dir.resolve() if target_dir is not None else Path.cwd()
    clear_screen()
    print_header()

    print(f"Target Folder: {resolved_dir}")
    print()
    print("Select Quick Preset:")
    print("1. Documentation           - JPEG Low,      Video 6Mbps,  Lossy DNG, Delete Original RAW, Date Naming")
    print("2. Documentation Important - JPEG Low,      Video 12Mbps, Lossy DNG, Keep Original RAW,   Date Naming")
    print("3. High Quality            - JPEG Standard, Video 24Mbps, Lossy DNG, Keep Original RAW,   Date Naming")
    print("4. Preserve Quality        - JPEG Skip,     Video 50Mbps, Skip DNG,  Keep Original RAW,   Date Naming")
    print("5. Custom (Default)")
    print()

    preset_options = {**{k: v[0] for k, v in PRESETS.items()}, "5": "Custom"}
    preset_choice = ask_choice("Choice: ", preset_options, default="5")

    preset_name: str | None = None
    if preset_choice in PRESETS:
        preset_name, preset_values = PRESETS[preset_choice]
        cfg = Config(target_dir=resolved_dir, **preset_values)  # type: ignore[arg-type]
    else:
        cfg = prompt_custom_config()
        cfg.target_dir = resolved_dir

    if cfg.photo_mode == "jxl_lossless":
        cfg.cjxl_path = find_cjxl()
    if cfg.raw_compress:
        cfg.dng_converter = find_dng_converter()

    print_config_summary(cfg, preset_name=preset_name)
    return cfg


def compute_initial_total(cfg: Config) -> int:
    d = cfg.target_dir
    mov_files = get_files({".mov"}, d)
    jpg_files = get_files(JPEG_EXTENSIONS, d)
    photo_files = get_files(PHOTO_EXTENSIONS, d)
    raw_files = get_files(RAW_EXTENSIONS, d)
    mp4_files = get_files({".mp4"}, d)
    video_files = get_files(VIDEO_EXTENSIONS, d)
    raw_compress_files = get_files(COMPRESSIBLE_RAW_EXTENSIONS, d)

    total = len(mov_files)  # Step 1: MOV -> MP4
    if cfg.photo_mode != "skip":
        total += len(jpg_files)  # Step 2: JPEG / JPEG XL compression
    if cfg.rename_profile != "none":
        total += len(photo_files) + len(raw_files) + len(mp4_files) + len(mov_files)  # Step 3: Rename
    if cfg.raw_compress:
        total += len(raw_compress_files)  # Step 4: RAW compression
    total += len(video_files) + len(raw_files)  # Step 5: Move
    return total


# ==================================================
# RENAME HELPERS
# ==================================================


def get_sequence_number(base_name: str, suffix: str, directory: Path = Path(".")) -> int:
    """Find the next available 1-based sequence number for a filename."""
    counter = 1
    while True:
        seq_str = f"{counter:04d}"
        test_name = f"{base_name}_{seq_str}{suffix}" if base_name else f"{seq_str}{suffix}"
        if not (directory / test_name).exists():
            return counter
        counter += 1


def get_exif_timestamp(f: Path) -> datetime | None:
    """Read image capture timestamp from EXIF when available."""
    try:
        result = subprocess.run(
            ["exiftool", "-s3", "-DateTimeOriginal", "-CreateDate", str(f)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            return None
        for line in result.stdout.splitlines():
            value = line.strip()
            if not value:
                continue
            try:
                return datetime.strptime(value, "%Y:%m:%d %H:%M:%S")
            except ValueError:
                continue
    except OSError:
        return None
    return None


def batch_get_exif_timestamps(files: list[Path], chunk_size: int = 128) -> dict[Path, datetime]:
    """Read capture timestamps for many files in batched ExifTool JSON calls."""
    timestamps: dict[Path, datetime] = {}
    if not files:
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
            source = entry.get("SourceFile")
            if not source:
                continue
            raw_val = entry.get("DateTimeOriginal") or entry.get("CreateDate")
            if not isinstance(raw_val, str):
                continue
            try:
                dt = datetime.strptime(raw_val.strip(), "%Y:%m:%d %H:%M:%S")
            except ValueError:
                continue
            try:
                timestamps[Path(source).resolve()] = dt
            except OSError:
                pass

    return timestamps


def get_file_timestamp(f: Path, exif_cache: dict[Path, datetime] | None = None) -> datetime:
    """Return photo/video timestamp for naming, falling back to mtime or now."""
    if f.suffix.lower() in TIMESTAMP_IMAGE_EXTENSIONS:
        if exif_cache is not None:
            try:
                cached = exif_cache.get(f.resolve())
                if cached:
                    return cached
            except OSError:
                pass
        else:
            dt = get_exif_timestamp(f)
            if dt:
                return dt
    try:
        return datetime.fromtimestamp(f.stat().st_mtime)
    except OSError:
        return datetime.now()


def is_same_file(candidate: Path, current: Path) -> bool:
    try:
        return candidate.resolve() == current.resolve()
    except OSError:
        return candidate.name.casefold() == current.name.casefold()


def stem_has_collision(base_stem: str, group: list[Path], directory: Path) -> bool:
    """Return True if any file in `group` would collide with a different existing file."""
    for f in group:
        candidate = directory / f"{base_stem}{f.suffix}"
        if candidate.exists() and not is_same_file(candidate, f):
            return True
    return False


def get_group_sequence_stem(base_name: str, group: list[Path], directory: Path) -> str:
    """Find the next 1-based sequence stem that avoids collisions for all files in `group`."""
    counter = 1
    while True:
        seq_str = f"{counter:04d}"
        candidate_stem = f"{base_name}_{seq_str}" if base_name else seq_str
        if not stem_has_collision(candidate_stem, group, directory):
            return candidate_stem
        counter += 1


def compute_group_target_stem(
    group: list[Path],
    profile: str,
    event_name: str | None = None,
    exif_cache: dict[Path, datetime] | None = None,
) -> str | None:
    """Compute a shared target stem for a matched file group (e.g. JPG/JXL + RAW pair)."""
    if not group:
        return None
    directory = group[0].parent

    if profile == "sequence":
        stem = group[0].stem
        stem_upper = stem.upper()
        number = None
        if stem_upper.startswith(("IMG_", "MVI_")):
            number = stem[4:]
        elif stem.isdigit():
            number = stem

        if number and number.isdigit():
            candidate_stem = f"{int(number):04d}"
            if not stem_has_collision(candidate_stem, group, directory):
                return candidate_stem

        return get_group_sequence_stem("", group, directory)

    if profile in {"date", "date_event"}:
        if profile == "date_event" and not event_name:
            return None
        dt: datetime | None = None
        if exif_cache is not None:
            for f in group:
                if f.suffix.lower() in TIMESTAMP_IMAGE_EXTENSIONS:
                    try:
                        dt = exif_cache.get(f.resolve())
                    except OSError:
                        dt = None
                    if dt:
                        break
        if dt is None:
            dt = get_file_timestamp(group[0], exif_cache=exif_cache)

        base_stem = dt.strftime("%Y%m%d_%H%M%S") if profile == "date" else f"{dt.strftime('%Y%m%d')}_{event_name}"
        if not stem_has_collision(base_stem, group, directory):
            return base_stem
        return get_group_sequence_stem(base_stem, group, directory)

    if profile == "event" and event_name:
        return get_group_sequence_stem(event_name, group, directory)

    return None


def rename_file_sequence(f: Path) -> str | None:
    """Sequence rename: 0001, 0002, ... and remove IMG/MVI prefix."""
    stem_upper = f.stem.upper()
    suffix = f.suffix

    number = None
    if stem_upper.startswith(("IMG_", "MVI_")):
        number = f.stem[4:]
    elif f.stem.isdigit():
        number = f.stem

    if number and number.isdigit():
        candidate_name = f"{int(number):04d}{suffix}"
        candidate_path = f.with_name(candidate_name)
        if is_same_file(candidate_path, f):
            return None
        if not candidate_path.exists():
            return candidate_name

    seq = get_sequence_number("", suffix, directory=f.parent)
    return f"{seq:04d}{suffix}"


def rename_file_with_base(f: Path, base_name: str) -> str | None:
    """Rename to `base_name + suffix`, appending `_0001` only on collision."""
    target = f.with_name(f"{base_name}{f.suffix}")
    if is_same_file(target, f):
        return None
    if not target.exists():
        return target.name

    seq = get_sequence_number(base_name, f.suffix, directory=f.parent)
    return f"{base_name}_{seq:04d}{f.suffix}"


def apply_rename(f: Path, profile: str, event_name: str | None = None) -> str | None:
    """Compute new filename for `f` based on `profile`, or None if unchanged."""
    if profile == "sequence":
        return rename_file_sequence(f)
    if profile == "date":
        dt = get_file_timestamp(f)
        return rename_file_with_base(f, dt.strftime("%Y%m%d_%H%M%S"))
    if profile == "date_event" and event_name:
        dt = get_file_timestamp(f)
        return rename_file_with_base(f, f"{dt.strftime('%Y%m%d')}_{event_name}")
    if profile == "event" and event_name:
        seq = get_sequence_number(event_name, f.suffix, directory=f.parent)
        return f"{event_name}_{seq:04d}{f.suffix}"
    return None


# ==================================================
# PIPELINE STEPS
# ==================================================


def step_convert_mov(cfg: Config, progress: ProgressTracker) -> None:
    print("=" * 40)
    print("[1/5] Convert MOV to MP4")
    print("=" * 40)

    for mov in get_files({".mov"}, cfg.target_dir):
        if progress.stopped:
            break

        output = mov.with_suffix(".mp4")
        if output.exists():
            progress.log(f"Skipping {mov.name}: {output.name} already exists")
            progress.record_skip()
            progress.advance()
            continue

        progress.log(f"Converting {mov.name}")
        try:
            result = run_cmd(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-n",
                    "-i",
                    str(mov),
                    "-filter:a",
                    "pan=mono|c0=c0",
                    "-b:v",
                    cfg.video_bitrate,
                    "-c:v",
                    "h264_qsv",
                    str(output),
                ]
            )
            if result.returncode != 0:
                progress.log(f"ERROR: failed to convert {mov.name}")
                progress.record_error()
            elif output.is_file():
                progress.record_success()
                # Account for the newly created MP4 in rename (if enabled) and move steps
                extra_ops = 1 + (1 if cfg.rename_profile != "none" else 0)
                progress.add_total(extra_ops)
        except OSError as e:
            progress.log(f"ERROR: could not run ffmpeg for {mov.name}: {e}")
            progress.record_error()

        progress.advance()


def step_compress_jpeg(cfg: Config, progress: ProgressTracker) -> None:
    print()
    print("=" * 40)
    print("[2/5] Compress Photos (JPEG / JPEG XL)")
    print("=" * 40)

    if cfg.photo_mode == "skip":
        print("Skipped.")
        return

    jpg_files = get_files(JPEG_EXTENSIONS, cfg.target_dir)
    if not jpg_files:
        print("No JPEG files found.")
        return

    if cfg.photo_mode == "jxl_lossless" and not cfg.cjxl_path:
        progress.log("[ERROR] cjxl.exe is unavailable; lossless JPEG-to-JXL transcoding was skipped.")
        progress.record_error(len(jpg_files))
        progress.advance(len(jpg_files))
        return

    is_jxl = cfg.photo_mode in {"jxl_lossless", "jxl_lossy"}
    eligible_photos: list[Path] = []
    if is_jxl:
        reserved_outputs: set[str] = set()
        for photo in jpg_files:
            output = photo.with_suffix(".jxl")
            output_key = str(output.resolve()).casefold()
            if output.exists() or output_key in reserved_outputs:
                progress.log(f"[ERROR] Cannot convert {photo.name}: {output.name} already exists.")
                progress.record_error()
                progress.advance()
                continue
            reserved_outputs.add(output_key)
            eligible_photos.append(photo)
    else:
        eligible_photos = jpg_files

    if not eligible_photos:
        return

    def compress_photo(photo: Path) -> tuple[str, bool, str, bool]:
        if progress.stopped:
            return (photo.name, False, "Cancelled", False)

        if cfg.photo_mode in {"jpeg_low", "jpeg_standard"}:
            assert cfg.jpeg_q is not None
            temp = photo.with_name(f"temp_{uuid.uuid4().hex}.jpg")
            try:
                ffmpeg = run_cmd(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-y",
                        "-i",
                        str(photo),
                        "-q:v",
                        cfg.jpeg_q,
                        str(temp),
                    ]
                )
                if ffmpeg.returncode != 0:
                    return (photo.name, False, "FFmpeg failed", False)

                exif = run_cmd(
                    [
                        "exiftool",
                        "-q",
                        "-q",
                        "-TagsFromFile",
                        str(photo),
                        "-all:all",
                        "-Orientation=",
                        str(temp),
                        "-overwrite_original",
                    ]
                )
                if exif.returncode != 0:
                    return (photo.name, False, "ExifTool failed", False)

                if not temp.is_file() or temp.stat().st_size == 0:
                    return (photo.name, False, "Temp file missing or empty", False)

                temp.replace(photo)
                return (photo.name, True, f"Compressed {photo.name}", False)
            except OSError as e:
                return (photo.name, False, str(e), False)
            finally:
                if temp.exists():
                    try:
                        temp.unlink()
                    except OSError:
                        pass

        output = photo.with_suffix(".jxl")
        temp = photo.with_name(f"temp_{uuid.uuid4().hex}.jxl")
        try:
            if cfg.photo_mode == "jxl_lossless":
                assert cfg.cjxl_path is not None
                enc = run_cmd(
                    [
                        str(cfg.cjxl_path),
                        "--lossless_jpeg=1",
                        "-e",
                        JXL_LOSSLESS_EFFORT,
                        str(photo),
                        str(temp),
                    ]
                )
                if enc.returncode != 0:
                    return (photo.name, False, "cjxl lossless transcoding failed", False)
            else:
                enc = run_cmd(
                    [
                        "ffmpeg",
                        "-hide_banner",
                        "-loglevel",
                        "error",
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
                    ]
                )
                if enc.returncode != 0:
                    return (photo.name, False, "FFmpeg libjxl failed", False)

                exif = run_cmd(
                    [
                        "exiftool",
                        "-q",
                        "-q",
                        "-TagsFromFile",
                        str(photo),
                        "-all:all",
                        "-Orientation=",
                        str(temp),
                        "-overwrite_original",
                    ]
                )
                if exif.returncode != 0:
                    return (photo.name, False, "ExifTool failed", False)

            if not temp.is_file() or temp.stat().st_size == 0:
                return (photo.name, False, "Output JXL file missing or empty", False)

            temp.replace(output)
            if cfg.jxl_delete_original:
                try:
                    photo.unlink()
                except OSError as e:
                    return (
                        photo.name,
                        True,
                        f"Converted {photo.name} -> {output.name}, but could not delete original: {e}",
                        True,
                    )
                return (photo.name, True, f"Converted {photo.name} -> {output.name} (deleted original)", False)
            return (photo.name, True, f"Converted {photo.name} -> {output.name}", True)
        except OSError as e:
            return (photo.name, False, str(e), False)
        finally:
            if temp.exists():
                try:
                    temp.unlink()
                except OSError:
                    pass

    workers = os.cpu_count() or 4
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(compress_photo, photo) for photo in eligible_photos]
        for future in as_completed(futures):
            if progress.stopped:
                break
            name, ok, msg, added_extra_file = future.result()
            if added_extra_file and cfg.rename_profile != "none":
                progress.add_total(1)
            if ok:
                progress.record_success()
                progress.log(msg)
            else:
                if msg == "Cancelled":
                    progress.record_skip()
                else:
                    progress.record_error()
                progress.log(f"[ERROR] {name} - {msg}")
            progress.advance()


def step_rename_files(cfg: Config, progress: ProgressTracker) -> None:
    print()
    print("=" * 40)
    print("[3/5] Rename Files")
    print("=" * 40)

    if cfg.rename_profile == "none":
        print("Skipped.")
        return

    photo_files = get_files(PHOTO_EXTENSIONS, cfg.target_dir)
    raw_files = get_files(RAW_EXTENSIONS, cfg.target_dir)
    mp4_files = get_files({".mp4"}, cfg.target_dir)
    mov_files = get_files({".mov"}, cfg.target_dir)

    exif_cache: dict[Path, datetime] | None = None
    if cfg.rename_profile in {"date", "date_event"}:
        timestamp_images = [f for f in (photo_files + raw_files) if f.exists()]
        exif_cache = batch_get_exif_timestamps(timestamp_images)

    # Group photo+RAW pairs by stem, and video files by stem, so pairs stay synchronized.
    grouped_files: dict[tuple[bool, str], list[Path]] = {}
    for f in photo_files + raw_files:
        grouped_files.setdefault((False, f.stem.casefold()), []).append(f)
    for f in mp4_files + mov_files:
        grouped_files.setdefault((True, f.stem.casefold()), []).append(f)

    for group in grouped_files.values():
        if progress.stopped:
            return
        existing = [f for f in group if f.exists()]
        missing_count = len(group) - len(existing)
        if missing_count:
            progress.advance(missing_count)
        if not existing:
            continue

        new_stem = compute_group_target_stem(
            existing,
            cfg.rename_profile,
            cfg.event_name,
            exif_cache=exif_cache,
        )
        for f in existing:
            if progress.stopped:
                return
            if new_stem:
                new_name = f"{new_stem}{f.suffix}"
                if new_name != f.name:
                    try:
                        f.rename(f.with_name(new_name))
                        progress.record_success()
                        progress.log(f"Renamed {f.name} -> {new_name}")
                    except OSError as e:
                        progress.record_error()
                        progress.log(f"Failed rename {f.name}: {e}")
                else:
                    progress.record_skip()
            else:
                progress.record_skip()
            progress.advance()


def step_compress_raw(cfg: Config, progress: ProgressTracker) -> None:
    print()
    print("=" * 40)
    print("[4/5] Compress RAW to Lossy DNG")
    print("=" * 40)

    if not cfg.raw_compress:
        print("Skipped.")
        return

    raw_files = get_files(COMPRESSIBLE_RAW_EXTENSIONS, cfg.target_dir)

    if not cfg.dng_converter:
        progress.log("[ERROR] Adobe DNG Converter is unavailable; RAW files were not converted.")
        progress.record_error(len(raw_files))
        progress.advance(len(raw_files))
        return

    if not raw_files:
        print("No supported RAW files found.")
        return

    raw_files_by_folder: dict[Path, list[Path]] = {}
    reserved_outputs: set[str] = set()
    for raw in raw_files:
        output = raw.with_suffix(".dng")
        output_key = str(output.resolve()).casefold()
        if output.exists() or output_key in reserved_outputs:
            progress.log(f"[ERROR] Cannot convert {raw.name}: {output.name} already exists.")
            progress.record_error()
            progress.advance()
            continue
        reserved_outputs.add(output_key)
        raw_files_by_folder.setdefault(raw.parent, []).append(raw)

    for output_dir, folder_raw_files in raw_files_by_folder.items():
        for start in range(0, len(folder_raw_files), DNG_BATCH_SIZE):
            if progress.stopped:
                return

            batch = folder_raw_files[start : start + DNG_BATCH_SIZE]
            progress.log(f"Converting {len(batch)} RAW file(s) in {output_dir} to Lossy DNG")
            try:
                result = run_cmd(
                    [
                        str(cfg.dng_converter),
                        "-c",
                        "-lossy",
                        "-e",
                        "-d",
                        str(output_dir.resolve()),
                        *[str(raw.resolve()) for raw in batch],
                    ]
                )
            except OSError as e:
                progress.log(f"[ERROR] Failed to start Adobe DNG Converter: {e}")
            else:
                if result.returncode != 0:
                    progress.log(f"[ERROR] Adobe DNG Converter exited with code {result.returncode}.")

            outputs: list[Path] = []
            conversion_errors: dict[Path, str] = {}
            for raw in batch:
                output = raw.with_suffix(".dng")
                try:
                    output_created = output.is_file() and output.stat().st_size > 0
                except OSError:
                    output_created = False

                if not output_created:
                    conversion_errors[raw] = "Conversion did not create a valid DNG"
                    try:
                        output.unlink(missing_ok=True)
                    except OSError as e:
                        progress.log(f"[ERROR] Could not remove incomplete DNG {output.name}: {e}")
                else:
                    outputs.append(output)

            if outputs:
                stripped, strip_error = strip_embedded_raw(outputs)
            else:
                stripped, strip_error = True, ""

            for raw in batch:
                output = raw.with_suffix(".dng")
                output_error = conversion_errors.get(raw)
                if not output_error and not stripped:
                    output_error = f"Could not remove embedded RAW data: {strip_error}"
                    try:
                        output.unlink(missing_ok=True)
                    except OSError as e:
                        progress.log(f"[ERROR] Could not remove incomplete DNG {output.name}: {e}")

                if output_error:
                    progress.record_error()
                    progress.log(f"[ERROR] {output_error} for {raw.name}.")
                elif cfg.raw_delete_original:
                    try:
                        raw.unlink()
                    except OSError as e:
                        progress.add_total(1)
                        progress.record_error()
                        progress.log(f"[ERROR] Converted {raw.name}, but could not delete the original: {e}")
                    else:
                        progress.record_success()
                        progress.log(f"Converted {raw.name} and deleted the original")
                else:
                    progress.add_total(1)
                    progress.record_success()
                    progress.log(f"Converted {raw.name} -> {output.name}")

                progress.advance()


def move_files(files: list[Path], dest_dir: Path, progress: ProgressTracker) -> None:
    if not files:
        return
    dest_dir.mkdir(exist_ok=True)
    for f in files:
        if progress.stopped:
            break
        dest = dest_dir / f.name
        if dest.exists():
            progress.log(f"[ERROR] Skipping move {f.name}: {dest_dir.name}/{f.name} already exists")
            progress.record_error()
            progress.advance()
            continue

        progress.log(f"Moving {f.name} to {dest_dir.name}/")
        try:
            shutil.move(str(f), str(dest))
            progress.record_success()
        except OSError as e:
            progress.record_error()
            progress.log(f"Failed move {f.name}: {e}")
        progress.advance()


def step_move_files(cfg: Config, progress: ProgressTracker) -> None:
    print()
    print("=" * 40)
    print("[5/5] Move Files")
    print("=" * 40)

    move_files(get_files(VIDEO_EXTENSIONS, cfg.target_dir), cfg.target_dir / VIDEO_DIR.name, progress)
    if not progress.stopped:
        move_files(get_files(RAW_EXTENSIONS, cfg.target_dir), cfg.target_dir / RAW_DIR.name, progress)


def export_log_txt(
    cfg: Config,
    progress: ProgressTracker,
    summary_lines: list[str],
) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = cfg.target_dir / f"organizer_log_{timestamp}.txt"
    header_lines = [
        "=" * 40,
        "     PHOTO / VIDEO ORGANIZER LOG",
        "=" * 40,
        f"Timestamp:        {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Target Folder:    {cfg.target_dir}",
        f"Photo Mode:       {cfg.photo_label}",
        f"Video Quality:    {cfg.video_quality} ({cfg.video_bitrate}bps)",
        f"RAW Compression:  {'Lossy DNG' if cfg.raw_compress else 'Skip'}",
        f"Rename Profile:   {cfg.rename_profile}",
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
    except FileNotFoundError as e:
        print(f"ERROR: {e}")
        input("Press Enter to exit...")
        return

    cfg = prompt_config(target_dir=target_dir)
    bytes_before = compute_folder_media_bytes(cfg.target_dir)
    total_ops = compute_initial_total(cfg)
    progress = ProgressTracker(total=total_ops)

    start_quit_listener(progress)
    progress.draw()
    print("\nPress 'q' to quit at any time.\n")

    step_convert_mov(cfg, progress)
    if not progress.stopped:
        step_compress_jpeg(cfg, progress)
    if not progress.stopped:
        step_rename_files(cfg, progress)
    if not progress.stopped:
        step_compress_raw(cfg, progress)
    if not progress.stopped:
        step_move_files(cfg, progress)

    bytes_after = compute_folder_media_bytes(cfg.target_dir)
    summary_lines = [
        f"Status:    {'STOPPED' if progress.stopped else 'COMPLETE'}",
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
    print("            STOPPED" if progress.stopped else "            COMPLETE")
    print("=" * 40)
    for line in summary_lines:
        print(line)
    print()

    save_choice = input("Save log to .txt? (y/N): ").strip().lower()
    if save_choice in {"y", "yes"}:
        try:
            saved_path = export_log_txt(cfg, progress, summary_lines)
            print(f"Log saved to: {saved_path}")
        except OSError as e:
            print(f"Could not save log: {e}")
        print()

    input("Press Enter to exit...")


if __name__ == "__main__":
    main()
