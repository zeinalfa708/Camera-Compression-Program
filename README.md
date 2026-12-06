# Camera-Compression-Program (CCP)
a python program that does compression to your camera's photos and videos!

## Features

- **Quick Presets** for common workflows, plus a **Custom** step-by-step mode with screen-clearing menus.
- **5-Step Pipeline**:
  1. **MOV → MP4**: Converts `.mov` videos to `.mp4` using FFmpeg (`h264_qsv`, mono audio) at your chosen bitrate.
  2. **Photo Compression (JPEG / JPEG XL)**:
     - Re-encode JPEGs (`JPEG Low` or `JPEG Standard`) in-place while preserving EXIF metadata and clearing orientation tags after auto-rotation.
     - Convert JPEGs to **JPEG XL Lossy** (`libjxl`, `-distance 2.2`, targeting ~250–500 KB per photo) or **JPEG XL Lossless Transcoding** (`cjxl --lossless_jpeg=1 -e 9` for smaller lossless files).
  3. **Paired Rename**: Renames photos (`.jpg`, `.jpeg`, `.jxl`), RAW files, and videos using batched ExifTool timestamp reads, keeping photo + RAW pairs synchronized.
  4. **RAW → Lossy DNG**: Batch-converts `.cr2`, `.raf`, `.arw`, `.nef` to Lossy DNG via Adobe DNG Converter and strips embedded original RAW data with ExifTool.
  5. **Organize into Subfolders**: Moves videos (`.mp4`, `.mov`) into `Video/` and RAW files (`.cr2`, `.dng`, `.raf`, `.arw`, `.nef`) into `RAW/`, leaving compressed `.jpg`/`.jxl` photos in the target folder.
- **Target Folder Support**: Run in the current directory or pass/drag-and-drop any folder path as an argument.
- **Summary & Log Export**: Displays succeeded/skipped/error counts and storage savings (`MB`/`GB` and `%`), with an option to export the full log to `organizer_log_YYYYMMDD_HHMMSS.txt`.
- **Safe Stop**: Press `q` at any time during processing to stop cleanly after active tasks finish.

---

## Requirements

- **Windows** with **Python 3.10+**
- **[FFmpeg](https://ffmpeg.org/)** (`ffmpeg` in `PATH`) with `h264_qsv` (Intel Quick Sync) and `libjxl` support
- **[ExifTool](https://exiftool.org/)** (`exiftool` in `PATH`)
- **Optional**:
  - **Adobe DNG Converter** (`Adobe DNG Converter.exe` in `PATH` or `Program Files\Adobe\...`) — required for **RAW → Lossy DNG** compression
  - **libjxl (`cjxl.exe`)** (`cjxl.exe` in `PATH` or `Program Files`) — required for **JPEG XL Lossless Transcoding**

---

## Usage

### Run in the current folder
```powershell
python "CCP v1.2.0.py"
```

### Run on a specific folder (or drag-and-drop a folder onto the script)
```powershell
python "CCP v1.2.0.py" "D:\DCIM\100CANON"
```

---

## Quick Presets

| # | Preset | Photo Mode | Video Bitrate | RAW Mode | Original RAW | Rename |
|---|--------|------------|---------------|----------|--------------|--------|
| 1 | **Documentation** | JPEG Low (`-q:v 7`) | 6 Mbps | Lossy DNG | Delete | Date (`YYYYMMDD_HHMMSS`) |
| 2 | **Documentation Important** | JPEG Low (`-q:v 7`) | 12 Mbps | Lossy DNG | Keep | Date (`YYYYMMDD_HHMMSS`) |
| 3 | **High Quality** | JPEG Standard (`-q:v 4`) | 24 Mbps | Lossy DNG | Keep | Date (`YYYYMMDD_HHMMSS`) |
| 4 | **Preserve Quality** | Skip | 50 Mbps | Skip | Keep | Date (`YYYYMMDD_HHMMSS`) |
| 5 | **Custom (Default)** | Choose per step | Choose per step | Choose per step | Choose per step | Choose per step |

---

## Custom Mode Options

### 1. Photo Compression
- **Skip (Default)**: Leave `.jpg`/`.jpeg` files untouched.
- **JPEG Low**: `ffmpeg -q:v 7` (smallest JPEG size).
- **JPEG Standard**: `ffmpeg -q:v 4` (balanced quality).
- **JPEG XL Lossless Transcoding**: Uses `cjxl --lossless_jpeg=1 -e 9` to recompress JPEG data losslessly into `.jxl` for smaller file size.
- **JPEG XL Lossy**: Uses `ffmpeg -c:v libjxl -distance 2.2 -effort 7` (targets ~250–500 KB/photo with higher visual quality than JPEG Low).
- When using either JPEG XL mode, you are prompted to **Delete** (default) or **Keep** the original `.jpg`/`.jpeg` files after verified conversion.

### 2. Video Quality (`.MOV` → `.MP4`)
- **Standard (Default)**: 6 Mbps
- **High**: 12 Mbps
- **Higher**: 24 Mbps
- **Highest**: 50 Mbps

### 3. RAW Compression
- **Skip (Default)**
- **Convert to Lossy DNG**: Converts supported RAWs in batches of 64, strips embedded original RAW data, and lets you **Keep (Default)** or **Delete** the original RAW files.

### 4. Rename Profiles
- **Don't Rename (Default)**
- **Sequence**: `0001`, `0002`, ... (strips `IMG_` / `MVI_` prefixes).
- **Date**: `YYYYMMDD_HHMMSS` (adds `_0001` only on timestamp collisions).
- **Date with Event Name**: `YYYYMMDD_EVENT-NAME` (adds `_0001` only on collisions).
- **Event Name Sequence**: `EVENT-NAME_0001`, `EVENT-NAME_0002`, ...

> Photo + RAW pairs sharing the same stem (e.g., `IMG_0005.JPG` / `IMG_0005.jxl` and `IMG_0005.CR2`) are grouped together so both files always receive the same base name.

---

## Output Structure

```text
<Target Folder>/
├── Video/                          # Converted .mp4 and original .mov files
├── RAW/                            # Original RAW files and/or .dng files
├── 20261117_092404.jxl             # Compressed & renamed photos stay in root
└── organizer_log_YYYYMMDD_HHMMSS.txt  # Optional exported log
```
