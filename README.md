# TekShift 2.0.0

**TekShift** is a free Windows app that converts audio and video on your own PC. It turns songs into MP3, M4A, Opus, OGG, FLAC, ALAC or WAV, and videos into MP4, WebM or MKV. It can shrink a video to fit Discord's 20 MB limit, pull the sound out of a video, or change a video's container without losing quality. The **Album tags** panel adds artist, album, year, track numbers, lyrics and cover art.

It used to be called **TekTribe Audio Converter & Tagger** (versions 1.x, which only did audio). The GitHub project keeps its old name, [Napistu69/TekTribe-Audio-Converter](https://github.com/Napistu69/TekTribe-Audio-Converter), so old links still work.

Everything happens on your computer. There is no account, no cloud, no tracking and no ads. Your original files are only read, never changed, and no existing file is ever written over.

![TekShift converting three songs to MP3 and FLAC with album tags](docs/shots/audio.png)

## Install

1. Download `TekShift-2.0.0-win64.zip` from the [Releases](https://github.com/Napistu69/TekTribe-Audio-Converter/releases) page.
2. Unzip it anywhere, for example a new folder `TekShift-2.0.0`, and double-click `TekShift.exe`. There is nothing to install.
3. ffmpeg, the free program that does the converting, is included in the `_internal\ffmpeg` folder. It is an LGPL build with no GPL parts.

The app is not signed, so Windows may show "unknown publisher" the first time. Click **More info**, then **Run anyway**.

## Use it

**Convert audio**

1. Drop files or folders on the window, or use **Add files…** / **Add folder…**.
2. Stay in **Audio** mode (top right).
3. Switch on one or more formats and pick a quality for each. If you pick more than one, each format goes into its own folder.
4. Choose where to save under **Save to**, then press **Convert**.

Other audio options: sample rate, channels, bit depth for lossless files, loudness levelling (Streaming −14, Podcast −16, Broadcast −23), and tags: **Album** (use the Album tags panel), **Keep** (keep the original tags) or **None**.

**Convert video**

1. Add videos. If you only add videos, TekShift switches to **Video** mode by itself.
2. Pick a preset:
   - General MP4 1080p or 720p
   - Web / Share
   - WebM (VP9)
   - MKV AV1
   - Discord 20 MB, or the old Discord 8 MB
   - Rewrap to MP4 or MKV, which only changes the container, so it is instant and loses no quality
   - Extract audio, which saves the sound unchanged
3. Press **Convert**.

The graphics card is used when it works, and the processor takes over if it fails. The Discord presets work out the bitrate from each video's length, lower the picture size if needed, and check that the result fits.

![TekShift Video mode, a clip sized for Discord 20 MB](docs/shots/video.png)

**Album tags**

Fill in Artist, Album, Album artist, Year, Genre and Comment, and choose a PNG or JPEG cover. Each track gets a number, a title (taken from the file name) and optional lyrics. **Number 1…N** numbers them in order, the arrows move tracks, and **Use file names** resets the titles.

Covers and lyrics go into MP3, M4A, ALAC, FLAC, Opus and OGG. WAV only keeps basic text tags.

![The Album tags panel with cover art and track lyrics](docs/shots/album.png)

**Queue and history**

Each output shows its progress, the time left and the encoder used. **Cancel** stops the run and leaves nothing half-written behind. **Retry failed** tries the failed or cancelled ones again, and **Clear finished** tidies the list. **History** lists what was made since TekShift started. Nothing is kept after you close it.

**Narrow windows**

The layout rearranges itself in a narrow window, so nothing is cut off.

![TekShift in a narrow window](docs/shots/narrow.png)

## Settings

Settings are kept in `%APPDATA%\TekTribe\TekShift\`.

- **Conversion & output:** default output folder, how files are named, subfolders per format, and whether to open the output folder when done.
- **FFmpeg:** which ffmpeg is used, picking your own, a self-check, and graphics card or processor encoding.
- **Appearance:** theme (TekTribe Ember by default), font, text size 7–28 pt, screen scale 100–200%, and your own colours.
- **Updates:** the check when TekShift starts is **off** by default.

If you used version 1.x, TekShift reads your old settings once. The old settings file is never changed.

![Settings, FFmpeg section](docs/shots/settings.png)

**About** shows the version, the MIT licence, which ffmpeg is used, and buttons for [GitHub](https://github.com/Napistu69/TekTribe-Audio-Converter) and [overseer.ae](https://overseer.ae).

![About TekShift](docs/shots/about.png)

## Your files are safe

- Original files are only read.
- Existing files are never overwritten. A name that is already taken gets ` (2)`.
- The output folder can't be the folder your files came from, or a folder inside it.
- ffmpeg is only allowed to open files on your PC, never the internet.

## Privacy

TekShift only goes online when you press **Check updates** (or switch on the start-up check). That sends one question to GitHub asking for the latest version, and nothing about you or your files. There is no telemetry.

## Licence

TekShift is open source under the MIT licence. The zip contains `LICENSE` (MIT) and `NOTICE` (the open-source parts it uses) beside `TekShift.exe`.

TekShift contains **no GPL code**: no **mutagen**, and the bundled ffmpeg is an LGPL build. It uses Qt for Python (PySide6, LGPL v3), Pillow (MIT-CMU) and Python (PSF).

## Build it yourself (Windows)

You need Python 3.12 and an internet connection.

```
build_windows.bat
```

The script installs the pinned packages, downloads the pinned LGPL ffmpeg (checked against its SHA-256), runs the tests, builds `dist\TekShift\TekShift.exe`, and makes `dist\TekShift-2.0.0-win64.zip` with its checksum. It refuses to run inside `C:\TekTribe` or a Proton Drive folder.

## Run from source and test

```
pip install -r requirements-build.txt
python app.py
python -m pytest -q
```

To check without opening the window, run `TekShift.exe --diagnose report.json`.

The version is kept in one place: `APP_VERSION` in `tekshift/__init__.py`.

## Project layout

```
app.py                      start-up (--diagnose)
tekshift/                   engine.py, tagger.py, presets.py, ffmpeg.py, media.py, settings.py, config.py,
                            updates.py, diagnose.py
tekshift/gui/               window.py, pages.py, settings_pages.py, parts.py, theme/ (Ember glass look)
tests/                      engine, tagger, settings, GUI, layout and project tests
tools/                      fetch_ffmpeg.py, make_icon.py, make_shots.py, version_info.py
tekshift.spec               the PyInstaller build
```
