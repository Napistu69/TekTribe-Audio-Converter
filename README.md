# TekTribe Audio Converter & Tagger

A local Windows app that turns WAV / FLAC / AIFF masters into light, fully tagged files for the web and for archives: **M4A, MP3, Opus and FLAC**, with cover art and lyrics embedded.

**Zero network. Zero telemetry. Zero DRM. Zero watermarks.** The app never connects to anything; `grep -rn "socket\|urllib\|http" tektribe_converter/` returns nothing.

![TekTribe Audio Converter & Tagger](docs/ui_preview.png)

## Masters stay untouched
- Inputs are only read, never opened for writing. They're passed to ffmpeg as `-i` and nothing more.
- Every file the app writes is checked against every input, including other spellings of the same path and hard links. A match stops the run.
- Existing files are never overwritten. A clash gets a ` (2)` suffix.
- Temp files go to the system temp folder, never next to your masters. The output folder can't be a source folder or sit inside one.

## Formats
Pick any mix, for one track or a whole batch, in a single pass.

| Family | Presets | Notes |
|---|---|---|
| M4A (AAC-LC) | 320 / 256 / 192 kbps | `+faststart`, so playback starts instantly in browsers, PWAs and iOS Safari |
| MP3 (LAME) | 320 CBR / V0 VBR / 192 CBR | Tagged as ID3v2.3, which every Windows player reads |
| Opus (libopus VBR) | 128 / 160 / 192 kbps | `.opus` or `.ogg` container |
| FLAC | Lossless, level 8 | Decodes bit-identical to the master |

When you pick more than one family, files are sorted into `M4A/ MP3/ Opus/ FLAC/` subfolders. A single family goes straight into the output folder, unless you turn subfolders on.

## Tags and cover art
- **Album fields:** Artist, Album, Album artist, Year, Genre, Comment, and a PNG/JPEG cover. You can keep the original cover or downscale it to 1400 / 1000 / 600 px.
- **Track fields:** Title (filled in from the filename), Track # (numbered 1..N automatically and editable, reorder with ▲▼), and Lyrics.
- **How each format stores them:**
  - **MP3:** ID3v2.3 frames `TIT2 TPE1 TALB TPE2 TYER TCON TRCK COMM USLT APIC` (front cover)
  - **M4A:** MP4 atoms `©nam ©ART ©alb aART ©day ©gen ©cmt trkn ©lyr covr`
  - **FLAC:** Vorbis comments plus a native PICTURE block
  - **Opus / Ogg:** Vorbis comments plus a `METADATA_BLOCK_PICTURE` (RFC 7845)

## ffmpeg
ffmpeg is **not bundled**. Releases contain only the app, so no GPL binaries ride inside it. Bring any Windows `ffmpeg.exe` and use whichever of these suits you:

1. **Beside the exe.** Put `ffmpeg.exe` in the same folder as `TekTribeAudioConverter.exe`. A subfolder `ffmpeg\` or `ffmpeg\bin\` also works.
2. **Change ffmpeg…** Click the button in the header (it reads **Locate ffmpeg.exe** while ffmpeg is missing) and pick the file. The path is saved in `config.json` next to the app.
3. **PATH.** If `ffmpeg` already runs from a terminal, the app finds it.

The header pill reads `ffmpeg ready · <source>` once ffmpeg is found. To check without opening the GUI, run `TekTribeAudioConverter.exe --diagnose report.json`.

## Download
Grab `TekTribeAudioConverter.exe` and its `.sha256` from **Releases**, then verify it:
```
certutil -hashfile TekTribeAudioConverter.exe SHA256
```
Releases are built by `.github/workflows/release-windows.yml` on a clean Windows runner for every `v*` tag. The build is unsigned, so Windows SmartScreen may show "unknown publisher".

## Build it yourself (Windows)
1. Install Python 3.12+ from python.org, with tcl/tk ticked.
2. Run `build_windows.bat`. It builds in `%USERPROFILE%\TekTribeTools\build` and leaves this folder untouched.
3. The output is `build\dist\TekTribeAudioConverter.exe`.

Manual alternative:
```
py -3 -m venv venv
venv\Scripts\pip install -r requirements.txt -r requirements-build.txt
venv\Scripts\pyinstaller --noconfirm --clean tektribe_audio_converter.spec
```

## Run from source and test
```
pip install -r requirements.txt
python app.py
python tests/test_converter.py      # needs ffmpeg + ffprobe on PATH
```

## Layout
```
app.py                         entry point (--diagnose)
tektribe_converter/            engine.py (safety + encode), tagger.py, presets.py,
                               ffmpeg_locator.py, gui.py, widgets.py, theme.py
tests/test_converter.py        end-to-end: encode, ffprobe, mutagen, safety guards
tektribe_audio_converter.spec  PyInstaller one-file, windowed, no UPX
```

MIT licensed. Built for the TekTribe.
