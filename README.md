# Camera Compression Program (CCP)

CCP is an interactive command-line tool for processing camera photos and videos in one or more folders. It can convert MOV video, compress supported photos, create lossy DNG copies from RAW files, rename media using capture dates or sequences, and organize video and RAW files into subfolders.

**Current version:** 1.4.12  
**Primary platform:** Windows  
**Python:** 3.10 or newer

## Features

- **Batch folder workflow:** open the program in a folder, provide folder paths, or pass multiple paths on the command line. CCP can discover media in subfolders so you can select the folders to process.
- **Choose workflow steps:** convert, compress, rename, process RAW files, and move files can be selected independently.
- **Photo compression:** recompress JPEG as JPEG, or encode JPEG and PNG as JPEG XL. PNG is only included in JPEG XL modes to preserve transparency.
- **Video conversion:** convert MOV to MP4 with H.264, H.265, or AV1 when the selected FFmpeg encoder is available. Hardware encoding can fall back to software encoding.
- **Audio options:** choose channel routing, audio codec, and quality when converting video.
- **RAW workflow:** use Adobe DNG Converter to create lossy DNG files from supported RAW formats.
- **Rename profiles:** keep names, number files, use capture dates, or add an event name. When EXIF dates are unavailable, file timestamps are used.
- **Organization:** move video files into `Video/` and RAW/DNG files into `RAW/`.
- **Recovery and verification:** checkpoints can resume interrupted runs, and output integrity checks help detect invalid results before cleanup.
- **Progress and job summary:** view processing speed and ETA, then review input formats, successes, skips, errors, storage change, and per-step timing and backend information.
- **Storage estimate:** optional Smart Storage Sense estimates required output space before processing.
- **System detection:** inspect available tools, hardware, codecs, and an estimated performance rating.

## Supported formats

| Format | CCP workflow |
| --- | --- |
| `.jpg`, `.jpeg` | JPEG recompression or JPEG XL encoding |
| `.png` | JPEG XL encoding only; retains transparency |
| `.jxl` | Recognized, renamed, and included in media scans; not recompressed by the photo step |
| `.cr2`, `.raf`, `.arw`, `.nef` | Optional conversion to lossy DNG |
| `.dng` | Recognized and organized; not converted again by the RAW step |
| `.mov` | Converted to MP4; can optionally keep or delete the original after output verification |
| `.mp4` | Recognized and organized; not re-encoded by CCP |

Actual codec and metadata support depends on the installed FFmpeg, ExifTool, and optional converter builds. PNG photo compression requires a JPEG XL mode and a compatible encoder (`cjxl`, or FFmpeg `libjxl` for lossy mode).

## Requirements

### Core runtime

- Windows and Python 3.10+
- FFmpeg (`ffmpeg` and `ffprobe`) available on `PATH` for video conversion and JPEG recompression. CCP can still be used for operations that do not need FFmpeg.

### Optional tools

- **ExifTool** (`exiftool` on `PATH`): copies photo metadata and reads capture dates. Without it, CCP uses file timestamps for date naming and reports metadata limitations.
- **Adobe DNG Converter**: required for RAW-to-lossy-DNG processing.
- **JPEG XL tools**: `cjxl` enables JPEG XL lossless and lossy encoding; FFmpeg built with `libjxl` can provide the lossy encoder fallback.

CCP checks tool availability and reports when a selected operation cannot run. Hardware video encoders are optional; software encoding is available when supported by FFmpeg.

## Getting started

1. Install Python and the tools needed for the operations you plan to use. Add command-line tools to `PATH` where possible.
2. Download or clone this repository.
3. Open PowerShell or Command Prompt in the project folder and run:

   ```powershell
   python "CCP v1.4.12.py"
   ```

   With no folder argument, CCP starts from the current working directory.
4. Choose a preset or configure the steps and settings interactively.
5. Review the target folders and selected operations before starting.

You can also drag a folder onto the Python script in Windows Explorer, or pass paths directly:

```powershell
python "CCP v1.4.12.py" "D:\Photos\DCIM\100CANON"
```

Pass multiple directories to queue them in one run:

```powershell
python "CCP v1.4.12.py" "D:\Photos\Card1" "E:\Photos\Card2"
```

To start directly with a preset, use `--preset` followed by `0` through `4`:

```powershell
python "CCP v1.4.12.py" --preset 3 "D:\Photos\DCIM\100CANON"
```

Preset `0` uses your saved defaults. Presets `1`–`4` are built-in workflows; you can also use the custom setup from the interactive menu.

## Workflow steps

1. **Convert:** convert `.mov` files to `.mp4` using the chosen codec, quality, and audio settings.
2. **Compress:** recompress JPEG photos or encode JPEG/PNG photos as JPEG XL.
3. **Rename:** rename supported media using a sequence, capture date, or event-based profile. Duplicate timestamps receive suffixes to avoid overwrites.
4. **RAW:** create lossy DNG output with Adobe DNG Converter, optionally keeping or deleting the source RAW file.
5. **Move:** organize `.mov`/`.mp4` files under `Video/` and RAW/DNG files under `RAW/`.

The program runs selected steps in this order. Review the configuration summary before processing, especially when choosing options that delete originals.

## Configuration

The main options are defined near the top of `CCP v1.4.12.py`. You can edit them directly or use the interactive default/runtime settings pages.

| Setting | Purpose |
| --- | --- |
| `VCODEC` | Choose automatic hardware selection, a backend such as `nvenc`, `qsv`, `amf`, or `cpu`, or an FFmpeg encoder name |
| `VIDEO_CODEC` | Select the video format family: H.264, H.265, or AV1 |
| `CPU_LOAD_LIMIT`, `GPU_LOAD_LIMIT`, `MAX_WORKERS` | Limit concurrent processing and hardware load |
| `CHECKPOINT` | `off`, `speed` (batched saves), or `accuracy` (save each completed item) |
| `PROGRESS` | Select files/s and ETA, with optional MB/s, Mbps, CPU, or GPU readings |
| `INTEGRITY` | Enable or disable output validation |
| `ALWAYS_SAVE_LOG` | Automatically save a text log instead of prompting at the end |
| `SMART_STORAGE_SENSE` | Estimate output storage before the job |
| `DELETE_ORIG_MOV` | Delete a MOV only after its MP4 output passes verification |
| `VIDEO_FASTSTART` | Enable MP4 faststart for streaming use; may require an additional file rewrite |

The interactive settings screens expose additional defaults for photo mode, video quality, audio, RAW handling, and renaming. Settings are stored in the script; keep a backup before editing configuration manually.

## Presets

Preset choices and defaults can be adjusted in the interactive settings.

| Preset | Typical configuration |
| --- | --- |
| 1 — Documentation | JPEG Low, 6 Mbps video, lossy DNG, delete RAW originals, date rename |
| 2 — Documentation Important | JPEG Low, 12 Mbps video, lossy DNG, keep RAW originals, date rename |
| 3 — High Quality | JPEG Standard, 24 Mbps video, lossy DNG, keep RAW originals, date rename |
| 4 — Preserve Quality | Skip photo and RAW compression, 50 Mbps video, keep originals, date rename |
| 5 — Custom | Choose workflow steps and settings interactively |

## Checkpoints, logs, and output

- Checkpoints are written in the target area so interrupted work can resume. The `speed` mode batches checkpoint updates; `accuracy` writes each completed item more frequently.
- A successful, error-free run clears the checkpoint. Failed or stopped runs retain recovery information.
- CCP shows a final summary and can export a timestamped `organizer_log_YYYYMMDD_HHMMSS.txt` log.
- Video and RAW files are moved into `Video/` and `RAW/`. Compressed photos and JPEG XL files remain in the selected folder unless renamed.

## Safety notes

- Keep a separate backup of important media before running any bulk conversion or deletion workflow.
- Original MOV, source-photo deletion in JPEG XL mode, and RAW deletion are controlled by settings or choices. Check the displayed configuration before confirming a run.
- Output validation reduces the chance of removing a source after a failed conversion, but it does not replace a backup.
- Try new settings on copies of files first, especially when changing codecs, quality, or original-deletion options.

## Documentation

- [Changelog](Changelog.md) — recorded changes since the published v1.2.0 baseline.
- [Past Improvement notes](../Past%20Improvement.txt) — project development notes.

## License

No open-source license is specified in this repository. Contact the copyright holder before redistributing or reusing the program beyond the permissions granted by the repository owner.

