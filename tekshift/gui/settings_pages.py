"""TekShift's own settings sections (Appearance comes from the glass kit). Changes save at once."""
from __future__ import annotations

from ..engine import NAME_PATTERNS
from .pages import bar_button
from .parts import breakable, flow_box
from .theme.layout import px
from .theme.settings_kit import APPEARANCE, Section, SettingRow, combo, section
from .theme.widgets import ToggleSwitch, label

SUBFOLDER_LABELS = {"auto": "When more than one format", "always": "Always", "never": "Never"}
VARIANT_LABELS = {"auto": "Automatic (bundled, then PATH)", "gpl": "A GPL ffmpeg I added", "custom": "One I picked"}
HARDWARE_LABELS = {"auto": "Use the graphics card when it works", "cpu": "CPU only"}


def _pick(mapping: dict, current, name: str, cb):
    keys = list(mapping)
    c = combo([mapping[k] for k in keys], keys.index(current) if current in keys else 0)
    c.setAccessibleName(name)
    c.currentIndexChanged.connect(lambda i: cb(keys[i]))
    return c


def _switch(on: bool, name: str, cb):
    t = ToggleSwitch(on)
    t.setAccessibleName(name)
    t.toggled.connect(cb)
    return t


def sections(win) -> list[Section]:
    s = win.settings

    def output():
        folder = label(breakable(s.default_output_dir or "Not set: TekShift suggests Music\\TekShift or "
                                 "Videos\\TekShift"), "caption", wrap=True)
        btns, f = flow_box(px(8))
        f.addWidget(bar_button("Choose…", "folder", None, win.choose_default_out_dir))
        f.addWidget(bar_button("Clear", "close", "flat", lambda: win.update_setting(default_output_dir="", rebuild=True)))
        return section("Conversion & output", [
            SettingRow("Default output folder", "Where new conversions go. It may not be inside a folder you "
                       "convert from, so originals stay untouched.", btns), folder,
            SettingRow("File names (audio)", "How album tracks are named.",
                       _pick(NAME_PATTERNS, s.name_pattern, "File names", lambda k: win.update_setting(name_pattern=k))),
            SettingRow("A folder per format", "MP3/, FLAC/, Opus/… inside the output folder.",
                       _pick(SUBFOLDER_LABELS, s.subfolders, "A folder per format",
                             lambda k: win.update_setting(subfolders=k))),
            SettingRow("Opus file type", ".opus is the usual one; .ogg suits older players.",
                       _pick({".opus": ".opus", ".ogg": ".ogg"}, s.default_opus_ext, "Opus file type",
                             lambda k: win.update_setting(default_opus_ext=k))),
            SettingRow("Pick Audio or Video by what I add", "All audio switches to Audio; video switches to Video.",
                       _switch(s.smart_mode, "Smart mode", lambda on: win.update_setting(smart_mode=on))),
            SettingRow("Open the folder when done", "",
                       _switch(s.open_output_when_done, "Open the folder when done",
                               lambda on: win.update_setting(open_output_when_done=on))),
        ], intro="Inputs are only ever read. Outputs never replace a file: a taken name gets “ (2)”.")

    def ffmpeg_section():
        win.ffmpeg_label = label(win.ffmpeg_text(), "caption", wrap=True)
        win.ffmpeg_label.setObjectName("w_ff_status")
        btns, f = flow_box(px(8))
        f.addWidget(bar_button("Choose ffmpeg…", "folder", None, win.choose_ffmpeg))
        f.addWidget(bar_button("Run self-check", "check", None, win.run_self_check))
        win.selfcheck_label = label(win.selfcheck_text, "caption", wrap=True)
        return section("FFmpeg", [
            SettingRow("ffmpeg in use", "", None), win.ffmpeg_label,
            SettingRow("Which ffmpeg", "TekShift ships an LGPL ffmpeg. A GPL build adds x264/x265; add it "
                       "yourself and TekShift uses it only on this PC.",
                       _pick(VARIANT_LABELS, s.ffmpeg_variant, "Which ffmpeg",
                             lambda k: win.update_setting(ffmpeg_variant=k, refresh_ffmpeg=True))),
            SettingRow("Pick an ffmpeg", "ffmpeg.exe, or its folder.", btns), win.selfcheck_label,
            SettingRow("Video encoding", "The graphics card is tried with a short test first and the CPU takes "
                       "over if it fails.", _pick(HARDWARE_LABELS, s.hardware, "Video encoding",
                                                  lambda k: win.update_setting(hardware=k))),
        ], intro="ffmpeg runs as a separate program and may only open files on this PC.")

    def updates():
        win.w_update_status = label(win.update_status, "caption", wrap=True)
        return section("Updates", [
            SettingRow("Check for updates when TekShift starts", "Off unless you switch it on. One question to "
                       "GitHub; nothing about you or your files is sent.",
                       _switch(s.check_updates_on_start, "Check at start",
                               lambda on: win.update_setting(check_updates_on_start=on))),
            SettingRow("Check now", "", bar_button("Check for updates", "retry", None,
                                                    lambda: win.check_updates(manual=True))),
            win.w_update_status,
        ])

    return [Section("output", "Conversion & output", "sliders", output),
            Section("ffmpeg", "FFmpeg", "film", ffmpeg_section),
            Section(APPEARANCE, "Appearance", "palette"),
            Section("updates", "Updates", "retry", updates)]
