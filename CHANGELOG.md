# Changelog

All notable changes to TekShift are listed here. Versions follow semantic versioning.

## [2.0.0] - Unreleased

TekTribe Audio Converter & Tagger becomes **TekShift**, now converting audio **and** video.

### Added
- **Video mode:** General MP4 1080p / 720p, Web / Share, WebM (VP9), MKV AV1, Discord 20 MB and the old 8 MB limit (works out the bitrate, lowers the size if needed, checks the result), Rewrap to MP4 / MKV (no re-encoding), and Extract audio.
- Graphics card encoding (NVIDIA, Intel, AMD) when it works, with automatic fall-back to the processor.
- Queue with progress, time left and speed per file, Cancel, Retry failed and Clear finished, plus a session History.
- Smart mode: switches to Video mode when you only add videos, and to Audio mode when you only add songs.
- New audio formats: M4A 128, MP3 V2 and 128, Opus 96, OGG Vorbis, FLAC level 5, ALAC and WAV.
- Loudness levelling: Streaming (−14 LUFS), Podcast (−16 LUFS), Broadcast (−23 LUFS).
- Settings: FFmpeg section with self-check, and Conversion & output choices.
- Self-check without a window: `TekShift.exe --diagnose report.json`.

### Changed
- New TekTribe Ember glass look (PySide6 / Qt), with the gold "Tek" and ember "Shift" title, a new Ember icon, and Settings for theme, font, text size, screen scale and colours.
- Works in narrow windows and at 28 pt / 200% on 4K screens: rows wrap and menus shorten instead of cutting words off.
- Tagging is done by ffmpeg itself (through a small tag file), so long lyrics and big covers work.
- Settings live in `%APPDATA%\TekTribe\TekShift\`. Old 1.x settings are read once and never changed.
- The LGPL ffmpeg build is included, so there is nothing extra to install.
- Update check at start-up is off unless you switch it on.

### Removed
- The tkinter interface.
- **mutagen** (GPL). The app now contains no GPL code.

### Fixed
- Loudness levelling failed on sounds shorter than 3 seconds.
- Discord sizing failed on very busy footage that the encoder could not shrink enough; it now lowers the picture size.
- Progress could briefly jump backwards.
- The sidebar Settings gear showed only a dot.
- "Conversion & output" in the Settings menu was cut off at normal size.

## Earlier versions

- **1.1.2**: keep the Convert button visible after the window is fitted to the screen.
- **1.1.1**: screen scale capped at 200%, window frame kept on screen.
- **1.1.0**: Settings, 4K / high-DPI scaling, About, update check.
- **1.0.0**: first release of TekTribe Audio Converter & Tagger.
