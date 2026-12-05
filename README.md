# TekTribe Audio Converter & Tagger

A local Windows app that turns WAV / FLAC / AIFF masters into light, fully tagged files for the web and for archives: **M4A, MP3, Opus and FLAC**, with cover art and lyrics embedded.

## Download

**[Download TekTribeAudioConverter.exe](https://github.com/Napistu69/TekTribe-Audio-Converter/releases/latest/download/TekTribeAudioConverter.exe)** — latest Windows build (v1.1.1).

Also on the **[Releases](https://github.com/Napistu69/TekTribe-Audio-Converter/releases)** page, with a `TekTribeAudioConverter.exe.sha256` file. Verify the download:

```
certutil -hashfile TekTribeAudioConverter.exe SHA256
```

ffmpeg is not bundled: place `ffmpeg.exe` beside the app, pick it with **Change ffmpeg…**, or have it on `PATH`. Releases are built on a clean Windows runner for every `v*` tag. The build is unsigned, so Windows SmartScreen may show "unknown publisher".

**Local conversion. Zero telemetry. Zero DRM. Zero watermarks.** Your audio, tags and cover art never leave the machine. The one thing the app can send over the network is a plain "latest release" lookup on GitHub, and only when you click **Check for updates** (or turn the startup check on). Nothing is uploaded. `tektribe_converter/updates.py` is the only module that touches the network, and a test enforces that.

![TekTribe Audio Converter & Tagger](docs/ui_preview.png)

## Settings, 4K and readability
Open **⚙ Settings** in the header (or press `Ctrl+,`). Changes show up live in the preview; **Apply** and **OK** re-skin the whole window at once, with nothing lost and no restart.

![Settings window](docs/ui_settings.png)

- **UI scale.** The window follows your monitor's real DPI (per-monitor DPI aware on Windows), so it's no longer tiny on a 4K screen. **Auto** reads the display; if Windows is still at 100% on a 3840 px wide screen, Auto steps up to 150%. Pick **100–200%** to override it. Auto is also capped at 200%. Every size in the app (padding, rows, buttons, icons, covers, the window itself) goes through that one scale. Windows never grow past the visible work area (the screen minus the taskbar). The Settings footer (OK, Apply, Cancel, Reset) stays pinned at the bottom; the panels scroll, and the two columns collapse to one when the window is narrow. Enter saves, Esc cancels. The same clamp applies to the main window and the About box.
- **Font and size.** Any installed font, 7–28 pt, with a live preview.
- **Colours.** Presets: **Emerald forest** (default), **Forest**, **Void** (the original dark teal), **High contrast** and **Light**. You can also override **text**, **accent**, **background** and the **Convert button** colour with a colour picker or a `#RRGGBB` code. Panels, borders and hover colours follow your background. The window warns when a combination is hard to read. **Reset to defaults** undoes it all.
- **Behaviour.** Default output folder, default formats (**Use current formats as default**), open the output folder when a conversion finishes, remember window size and position, and check for updates on startup (off by default).
- **About** (header or `F1`): version, MIT licence, the ffmpeg version and path, where settings are stored, and links to the project on GitHub and to overseer.ae. The same links sit in the footer.
- **Check for updates.** Asks the GitHub Releases API for the latest tag, compares it as a version number and offers to open the release page. With no published release it says so. The check runs in the background with a short timeout, so the window never freezes, and the app never downloads or installs anything by itself.

Settings are stored in the `settings` block of `config.json` beside the exe (or in `%APPDATA%\TekTribe\AudioConverter` when that folder isn't writable). Delete the file to start fresh.

![The same window at 200% scale on a 4K display](docs/ui_preview_4k.png)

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
python -m unittest discover -s tests -v   # end-to-end tests need ffmpeg + ffprobe on PATH; GUI tests need a display
```
The version lives in one place, `APP_VERSION` in `tektribe_converter/__init__.py`. The app, the About box, the update check and the exe's Windows version resource (generated by `tools/version_info.py` during the build) all read it. To release, bump it, push a matching `vX.Y.Z` tag, and the workflow checks the tag against it.

## Layout
```
app.py                         entry point (--diagnose)
tektribe_converter/            engine.py (safety + encode), tagger.py, presets.py, ffmpeg_locator.py,
                               gui.py, dialogs.py (Settings, About), widgets.py, theme.py, scaling.py,
                               settings.py, updates.py, config.py
tests/test_converter.py        end-to-end: encode, ffprobe, mutagen, safety guards
tests/test_settings.py         settings, themes and contrast, scaling, update check, version single source
tests/test_gui.py              Settings dialog, live rebuild, About, update prompts (needs a display)
tools/                         capture_preview.py (docs screenshots), make_icon.py, version_info.py
tektribe_audio_converter.spec  PyInstaller one-file, windowed, no UPX
```

MIT licensed. Built for the TekTribe.
