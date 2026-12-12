# Formatlas

**English** · [Türkçe](README.tr.md)

**Your files, in any format.**

Formatlas is an all-in-one Windows x64 desktop application for image, video, audio, PDF, document, disc, and archive workflows. Every workspace and utility lives inside a single window with a collapsible sidebar, preserving queues and settings as you switch between tools.

- **Download for Windows x64:** [Latest Release (`Formatlas-Setup.msi`)](https://github.com/eneeeskaraca/Formatlas/releases/latest)
- **100% local processing:** No accounts, no subscriptions, no cloud uploads. Only explicit online features (Web Video Download and Update Check) use the internet.
- **Non-destructive by default:** Source files are never overwritten; name collisions automatically create numbered copies.
- **Turkish & English interface:** Switch languages live in Settings without restarting.

---

## Overview of Workspaces & Utilities

| Section | What it does |
| --- | --- |
| **Images** | Batch convert HEIC, Camera RAW, PNG, WebP, AVIF, SVG, ICO, animated GIF, resize, rotate, enhance, size-cap |
| **Video & Audio** | Convert, trim, fast-trim, split, join, mix, mux, extract frames, slideshows, stem separation, reverse, effects, subtitles, tags, cover art |
| **PDF & Documents** | Merge, split, images→PDF, compress, AES-256 password, render pages, extract JPEGs, Word/Excel/HTML/TXT/Markdown, CAJ/KDH, e-books |
| **Archive** | Batch extract ZIP, RAR, 7z (with password support); create ZIP and 7z archives |
| **Conversion Recipes** | Reusable image pipelines (WebP/JPG/PNG, resize, metadata stripping, numbering, ZIP/folder) + File Explorer right-click integration |
| **Clipboard Image** | Global `Ctrl+V` screenshot paste, live pixel crop canvas, save as WebP or send directly to any saved recipe |
| **Logo Pack** | Trim margins, remove flat backgrounds, light/dark + 16 px previews, export color SVG + PNG + 16/32 px favicons + 7-size ICO ZIP |
| **Clean Metadata** | Selective batch metadata removal for JPG, JPEG, and PNG (EXIF, XMP, IPTC, comments, text chunks, ICC, orientation) |
| **Player** | Built-in local video/audio player with track switching, playback speed, frame stepping, PNG capture, and trim markers |
| **Screen Recording** | Full Windows desktop recording to MP4 with FPS, cursor visibility, and optional microphone input |
| **Download Video** | Public single-video download (Best / 1080p / 720p / 480p / MP3) via `yt-dlp` and FFmpeg |
| **Rip Disc** | Unprotected DVD-Video, Blu-ray (`BDMV`/ISO/drive), and audio CD ripping to local video or lossless WAV/FLAC |
| **Batch Rename** | Live preview, conflict validation, find/replace, prefix/suffix, casing, extension, numbering, manual ordering, and undo |
| **Text to Speech** | Typed/pasted text or batch TXT files to PCM WAV using installed Windows voices |

---

## Images

- **Wide format support:** Convert `HEIC`/`HEIF`, `JPG`, `JPEG`, `PNG`, `WebP`, `AVIF`, `BMP`, `TIFF`, `GIF`, `TGA`, and `ICO` to `JPG`, `JPEG`, `PNG`, `WebP`, `AVIF`, `BMP`, `TIFF`, `GIF`, `TGA`, `ICO`, or `SVG` (from PNG).
- **Camera RAW decoding:** Opens `DNG`, `CR2`, `CR3`, `NEF`, `ARW`, `RAF`, `ORF`, `RW2`, `PEF`, and other RAW formats directly from sensor data as 8-bit sRGB with camera white balance and orientation applied, plus optional EXIF/GPS carryover.
- **PNG → SVG:**
  - *Exact · Embedded PNG*: lossless pixel-identical SVG with transparency, bit depth, and color profile preserved.
  - *Color vector* and *Black-and-white vector*: editable SVG vector paths powered by VTracer.
- **Quality & file size limit:** Adjustable quality for JPG, JPEG, WebP, and AVIF, plus an optional **File size limit (KiB)** that preserves dimensions and automatically finds the highest quality that fits the target size.
- **Batch resize, rotate & flip:** Resize by original dimensions, pixel bounds (auto width/height), or percentage with aspect-ratio lock and no-upscale protection; rotate (`90°`, `180°`, `270°`) and flip horizontally, vertically, or both.
- **Enhance image:** Brightness, contrast, saturation, gamma, sharpness, and auto tone-range adjustments with a live side-by-side before/after preview.
- **Transparency, animation & icons:**
  - Preserves alpha in PNG, WebP, AVIF, TIFF, TGA, and ICO; fills white background for JPEG and BMP.
  - Preserves frames and timings when exporting animated GIFs from GIF, APNG, WebP, and AVIF.
  - Builds 7-size Windows `.ico` files (`16`, `24`, `32`, `48`, `64`, `128`, `256` px) centered with aspect ratio preserved.
- **Metadata & color profiles:** Automatically applies EXIF orientation and preserves compatible embedded ICC color profiles; EXIF/GPS retention is opt-in (stripped by default).
- **Queue productivity:** Drag-and-drop files or folders, sort by name/size/date, save & reopen `.fmtqueue` plans, run **parallel jobs** with live elapsed time and Windows CPU/GPU usage, and choose post-queue **notifications** or a cancellable 30-second **PC shutdown**.
- **Built-in HEIC codec:** No paid Windows HEVC extension required.

---

## Conversion Recipes

- Built-in **Prepare for sharing** recipe converts images to WebP, caps the long edge at `1600 px` (without upscaling smaller images), strips EXIF and XMP while keeping ICC profiles, and packs results into a single ZIP file.
- Customize and save unlimited named recipes: WebP, JPG, or PNG format, quality, long-edge limit, selective EXIF/XMP/ICC stripping, sequential filename numbering, and ZIP or folder output.
- Pin any saved recipe with **Use in context menu** so right-clicking an image or folder in Windows File Explorer and choosing **Apply Formatlas recipe** runs it immediately.

---

## Clipboard Image

- Press **`Ctrl+V`** from anywhere in Formatlas (outside editable text fields) or open **Clipboard Image → Paste from clipboard** to load a screenshot or copied image.
- Drag directly on the canvas to select a crop region with a live `W × H px` readout, or click **Reset crop** to restore the full image.
- Export immediately via **Save as WebP** (defaults to `Pictures / Formatlas`, never overwriting existing files) or send directly to **Prepare for sharing** or any saved recipe via **Send to recipe**.

---

## Logo Pack

- Drop or choose a PNG logo to trim transparent margins automatically.
- Optional **Make flat background transparent** removes a solid-color backdrop surrounding the logo while preserving clean edges.
- Live previews on both light and dark surfaces alongside an actual-size `16 px` icon preview.
- Exports a single ZIP containing your selected assets: editable color vector **SVG**, transparent **PNG**, `16 px` and `32 px` **favicon PNGs**, and a 7-size Windows **ICO**.

---

## Clean Metadata

- Batch-clean `JPG`, `JPEG`, and `PNG` files or folders without re-encoding image pixels or losing PNG transparency or animation frames.
- Individually toggle which metadata categories to remove: **EXIF**, **XMP**, **IPTC**, **comments**, **PNG text chunks**, and other embedded blocks.
- Preserves ICC color profiles and EXIF orientation by default so visual appearance stays intact (**Select all** includes them if desired).
- Per-file result table lists exactly which metadata types were stripped; outputs are saved safely with a `-temiz` suffix.

---

## Video and Audio

Powered by bundled [FFmpeg](https://ffmpeg.org/) (FFmpeg, FFprobe, FFplay):

- **Video formats:** `MP4`, `MKV`, `MOV`, `WebM`, `AVI`, `WMV`, `MPG`, `3GP`, `FLV`, `SWF`, `RM`, `TS`, `MTS`, `M2TS`, `OGV`, animated `GIF`, and `M3U8` (HLS playlists + MPEG-TS segments with configurable segment duration; completed local M3U8 playlists also open as inputs).
- **Audio formats:** `MP3`, `M4A` (AAC or lossless ALAC), `AAC`, `WAV`, `FLAC`, `Ogg`, `Opus`, `WMA`, `AMR`, `AC-3`, `DTS`, `MMF`, `MP2`, `M4R`, `WavPack`, and `MKA`, plus direct audio extraction from video.
- **BIK & MIDI support:** Reads BIK video/audio streams and converts `MID`/`MIDI` files (including trim, split, join, and mix) using Windows sounds or custom `SF2`, `SF3`, and `DLS` soundfonts.
- **Full encoding controls:** Video/audio codecs, quality presets, resolution, aspect-ratio presets (`16:9`, `9:16`, `4:3`, `1:1`, `21:9`) with fit/crop/stretch, frame rate, keyframe interval, video/audio bitrates, sample rate, sample format/bit depth, channel layout, and volume.
- **Hardware acceleration:** NVIDIA NVENC, Intel Quick Sync, AMD AMF, and Windows Media Foundation for H.264, HEVC, and AV1 (subject to GPU/driver support).
- **Target file size limit:** Two-pass encoding for H.264 MP4 and MKV capped in `MiB` or percentage of source size.
- **Device & custom output profiles:** Built-in MP4 profiles (iPhone & iPad, iPod, PSP, BlackBerry, Zune) plus user-saved **Output profiles**—check multiple profiles to produce several outputs from the same source in a single run.
- **Editing & batch operations:**
  - **Convert**, **Trim** (start/end range), **Fast trim** (lossless stream copy), **Split** (by duration or max file size).
  - **Join end-to-end** (supports inserting photos with custom duration, intro title cards with title/author, per-track **Audio gaps**, and lossless **Stream-copy join** for matching streams).
  - **Mix audio** simultaneously, **Add audio to video** (replace or keep source audio tracks, optional audio/video looping).
  - **Extract video frames** (current frame, regular intervals, or all native frames in a range to PNG, JPG, JPEG, WebP, BMP, or TIFF).
  - **Create video from images** (ordered slideshow with per-image duration and optional soundtrack).
  - **Separate vocals and music** (2-stem vocals/accompaniment or 4-stem drums/bass/vocals/other as 44.1 kHz stereo 24-bit WAV or FLAC via local Demucs).
  - **Save in reverse** (full video or trimmed range, preserving synchronized audio channels and variable frame timing).
  - **Split media streams** (extract video, audio, and subtitle tracks individually into per-source folders, with optional time-range trimming for text subtitles).
  - **Edit tags & cover art** and **Extract cover art** for MP3, FLAC, M4A, MP4, MOV, MKV, and MKA without re-encoding.
  - **Damaged file recovery** attempt for readable streams.
- **Effects, overlays & subtitles:**
  - Speed (`0.25×`–`4×` with pitch preservation), rotation, mirroring, audio/video noise reduction, fade-in/fade-out, echo.
  - **Color & sharpness** (brightness, contrast, saturation, gamma, sharpness, gentle enhance preset, B&W, sepia, negative) and video **stabilization** (`libvidstab`).
  - **Background audio** (mix or replace, volume, loop, or sequential **Random from folder**).
  - Visual **Pick on video** tools for crop, logo removal, and multi-region timed blur; visual **Position on video** tool for image watermarks (width, opacity, preset corners, or custom placement).
  - Burn in `SRT`, `ASS`, `SSA`, `VTT`, or embedded text subtitles with custom font size, colors, and outline, or preserve selectable soft subtitle tracks in MP4, MOV, MKV, and WebM.
- **Queue management:** Save/load `.fmtqueue` plans, parallel jobs, elapsed time + CPU/GPU monitor, post-queue notification or cancellable 30-second shutdown.

---

## Built-in Player

- Open any local video or audio file directly or from the media queue.
- Switch between embedded audio and subtitle tracks, adjust playback speed (`0.5×`–`2×`), step frame-by-frame, save the displayed frame as PNG, and mark start/end points directly for **Trim** and **Fast trim**.

---

## PDF and Documents

- **Merge PDFs** in queue order with optional automatic lossless post-compression.
- **Split & extract pages** by single pages or ranges (e.g. `1-3, 5`).
- **Images to PDF:** Pack ordered images into a multi-page PDF with configurable DPI.
- **Lossless PDF compression** (preserves password protection on encrypted PDFs).
- **PDF security:** Add an AES-256 open password or save an unlocked copy when you know the current password.
- **Render & extract:** Export PDF pages to PNG or JPG at selectable resolution, or extract embedded JPEG images directly.
- **Text & Office export:** Extract selectable PDF text to `TXT`, `HTML`, editable `DOCX`, or `XLSX` (detected tables placed on separate sheets).
- **Local Markdown (`MD`):** Convert `DOCX`, `PPTX`, `XLSX`, `XLS`, `PDF`, `HTML`, `CSV`, `TXT`, `EPUB`, and `IPYNB` to Markdown completely offline.
- **Office, CAJ & E-books:**
  - Convert `DOCX`/`DOC` to `PDF` (and legacy `DOC`) via installed Microsoft Word or LibreOffice; write legacy `XLS` directly.
  - Convert `CAJ` and `KDH` documents offline to `PDF` via bundled `caj2pdf`.
  - **Convert e-books** (`EPUB`, `MOBI`, `AZW`, `AZW3`, `KEPUB`, `PDF`, `DOCX`, `FB2`, `TXT`, `RTF`) using installed or portable Calibre.

---

## Archive

- **Batch extract** `ZIP`, `RAR`, and `7z` archives into dedicated collision-safe subfolders, with optional password entry.
- **Create ZIP** and **Create 7z** archives from files and folders, preserving nested subfolders and empty directories.

---

## Screen Recording

- Record the entire Windows desktop to `MP4` with selectable frame rate, cursor visibility toggle, output folder, and optional microphone selection.

---

## Download Video

- Paste a single public video URL and download at **Best quality**, `1080p`, `720p`, `480p`, or **MP3 audio only** using bundled `yt-dlp` and FFmpeg. Defaults to `Downloads / Formatlas`.

---

## Rip Disc

- Rip unprotected **DVD-Video** (drive, `VIDEO_TS` folder, or ISO) with automatic main-title or manual title selection.
- Rip unprotected **Blu-ray** (drive, `BDMV` folder, or ISO) with automatic longest-playlist selection.
- Rip standard **Audio CDs** (drive or `CUE`/`BIN`) to individual tracks, including lossless `WAV` and `FLAC`.

---

## Text to Speech

- Type or paste text, or batch-import `TXT` files (UTF-8, UTF-16/UTF-32 with BOM, and Windows Turkish encoding).
- Choose any installed Windows voice, speech rate, and volume; long texts are chunked and merged into a single PCM `WAV` file.

---

## Batch Rename

- Add files or folders and combine **base name**, **find & replace**, **prefix**, **suffix**, **case formatting**, **extension change**, and **sequential numbering**.
- Reorder items manually, inspect live new-name previews, catch collisions or invalid Windows names before applying, and **undo** the last batch rename while the window remains open.

---

## Settings, Windows Integration & Updates

- **Theme:** Light, Dark (AMOLED black), or Follow Windows theme.
- **Language:** Follow Windows language (default), `Türkçe`, or `English`—switches every open workspace, menu, notification, and File Explorer context-menu command live without restarting.
- **Default output folder:** Override the default output folder across tools.
- **Startup & system tray:** Choose the startup workspace (or last used), launch automatically with Windows, and optionally start minimized to the notification tray. Minimizing keeps queues running in the background; launching Formatlas again focuses the existing window.
- **File Explorer context menu:** Enable **Convert with Formatlas** on videos and **Apply Formatlas recipe** on images and folders directly from Settings.
- **Verified in-app updates:** Check for updates manually or enable background automatic updates. Installed copies verify SHA-256 checksums and upgrade via Windows Installer (`.msi`), and clicking **Close and update** automatically relaunches Formatlas once the upgrade finishes.

---

## Installation & Uninstallation

### Windows Installer (Recommended)
1. Download `Formatlas-<version>-Setup.msi` from the [Latest Release](https://github.com/eneeeskaraca/Formatlas/releases/latest).
2. Run the installer and launch **Formatlas** from the Start menu or desktop shortcut.
3. Uninstall anytime via **Settings → Apps → Installed apps → Formatlas → Uninstall**. The uninstaller cleanly closes running/tray instances and removes staged updates, preferences, context-menu entries, and startup registration while preserving your files.

### Portable ZIP
- Download `Formatlas-<version>-windows-x64.zip`, extract it, and run `Formatlas.exe` (keep `_internal` next to `Formatlas.exe`).

### Optional External Tools
- **E-book conversion:** Installed or portable [Calibre](https://calibre-ebook.com/).
- **Vocals & music separation:** Local [Demucs](https://github.com/facebookresearch/demucs) environment.
- **MIDI soundfonts:** Local [FluidSynth](https://www.fluidsynth.org/) (`SF2`/`SF3`/`DLS`).

---

## Command Line (CLI)

Formatlas also supports headless batch processing from PowerShell or Command Prompt (set `FORMATLAS_LANGUAGE=en` or `tr` to override CLI language):

```powershell
# Images
python -m formatlas --cli "C:\Photos\photo.heic" --format jpg --quality 90
python -m formatlas --cli "C:\Photos" --format png --width 1920 --output "C:\Output"
python -m formatlas --cli "C:\Images\logo.png" --format svg --svg-mode color

# Video & audio
python -m formatlas --media convert "C:\Media\clip.mov" --format mp4 --codec hevc --size 1280 720
python -m formatlas --media trim "C:\Media\clip.mp4" --format mp4 --start 5 --end 18
python -m formatlas --media frames "C:\Media\clip.mp4" --format png --frame-mode interval --frame-interval 0.5
```

---

## License & Third-Party Components

Formatlas is developed by [Enes Karaca](https://github.com/eneeeskaraca). If you find Formatlas useful, consider starring this repository on GitHub.

- **Formatlas source code:** Released under the [MIT License](LICENSE).
- **Packaged Windows releases** bundle open-source third-party components under their own licenses, including:
  - [FFmpeg 9.1 Full](https://github.com/FFmpeg/FFmpeg/tree/74e4393595) ([Gyan builds](https://www.gyan.dev/ffmpeg/builds/)) — GNU GPL v3
  - [Qt 6.12.0](https://download.qt.io/official_releases/qt/6.12/6.12.0/single/) & [Qt for Python / PySide6 6.12.0](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/) — GNU LGPL v3
  - [Pillow](https://pillow.readthedocs.io/), [pillow-heif / libheif](https://pillow-heif.readthedocs.io/), [rawpy / LibRaw](https://pypi.org/project/rawpy/), [VTracer](https://pypi.org/project/vtracer/), [pypdf](https://pypi.org/project/pypdf/), [pikepdf](https://pypi.org/project/pikepdf/), [pdfplumber](https://pypi.org/project/pdfplumber/), [pypdfium2](https://pypi.org/project/pypdfium2/), [libarchive-c](https://pypi.org/project/libarchive-c/), [caj2pdf](https://github.com/rwv/caj2pdf-rust), and [yt-dlp](https://github.com/yt-dlp/yt-dlp)

Full third-party license texts and notices are included inside every release at `_internal/formatlas/assets/THIRD_PARTY_NOTICES.txt`.
