"""Settings: safe defaults (offline), a tolerant loader, and the one-time, read-only upgrade from 1.1.x."""
import json
import os
import sys

import pytest

from tekshift import config, updates
from tekshift.settings import DEFAULT_PRESET_KEYS, Settings, legacy_look, settings_from_legacy

OLD_1_1 = {
    "settings": {"font_family": "Segoe UI", "font_size": 14, "ui_scale": 150, "theme": "void",
                 "custom_accent": "#ff8800", "default_output_dir": "D:/Music/Out",
                 "default_presets": ["mp3_320", "flac_8", "no_such_preset"], "default_opus_ext": ".ogg",
                 "open_output_when_done": True, "check_updates_on_startup": True, "window_zoomed": True},
    "ffmpeg_path": "C:/Tools/ffmpeg/bin/ffmpeg.exe",
}


@pytest.fixture
def old_file(tmp_path, monkeypatch):
    path = tmp_path / "old" / "config.json"
    path.parent.mkdir()
    path.write_text(json.dumps(OLD_1_1), encoding="utf-8")
    os.utime(path, (1_700_000_000, 1_700_000_000))
    monkeypatch.setenv("TEKSHIFT_LEGACY_CONFIG", str(path))
    return path


def test_defaults_are_safe():
    s = Settings()
    assert s.check_updates_on_start is False            # offline unless you ask
    assert s.default_presets == DEFAULT_PRESET_KEYS
    assert (s.mode, s.tags_mode, s.loudness, s.ffmpeg_variant, s.hardware) == ("audio", "album", "off", "auto", "auto")
    assert s.strip_metadata is False


def test_fresh_install_loads_defaults_and_writes_nothing(isolated_config):
    s = Settings.load()
    assert s == Settings()
    assert not (isolated_config / "config.json").exists()


def test_settings_live_in_appdata_tektribe_tekshift(monkeypatch, tmp_path):
    monkeypatch.delenv("TEKSHIFT_CONFIG")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert config.config_path() == os.path.join(str(tmp_path), "TekTribe", "TekShift", "config.json")


def test_save_and_load_round_trip(isolated_config):
    s = Settings(mode="video", video_preset="discord_20", loudness="podcast", sample_rate=48000, hardware="cpu")
    s.save()
    assert Settings.load() == s
    assert not [p for p in os.listdir(isolated_config) if p.startswith(".config-")]      # no temp files left


def test_tolerant_loader_keeps_good_values_and_drops_bad_ones():
    s = Settings.from_dict({"mode": "video", "loudness": "deafening", "sample_rate": 12345, "channels": True,
                            "check_updates_on_start": "yes", "default_presets": ["nope", 3], "video_preset": "discord_8",
                            "default_output_dir": "  D:/Out  "})
    assert (s.mode, s.loudness, s.sample_rate, s.channels) == ("video", "off", 0, 0)
    assert s.check_updates_on_start is False and s.default_presets == DEFAULT_PRESET_KEYS
    assert (s.video_preset, s.default_output_dir) == ("discord_8", "D:/Out")
    assert Settings.from_dict("garbage") == Settings()


def test_broken_config_file_falls_back_to_defaults(isolated_config):
    (isolated_config / "config.json").write_text("{ not json", encoding="utf-8")
    assert Settings.load() == Settings()


def test_upgrade_from_1_1_is_read_only_and_happens_once(old_file, isolated_config):
    before = (old_file.read_bytes(), os.path.getmtime(old_file))
    s = Settings.load()
    assert s.migrated_from == str(old_file)
    assert s.default_output_dir == "D:/Music/Out"
    assert s.default_presets == ["mp3_320", "flac_8"]
    assert (s.default_opus_ext, s.open_output_when_done, s.window_zoomed) == (".ogg", True, True)
    assert s.check_updates_on_start is True                   # they had chosen it in 1.1.x: kept
    assert (s.ffmpeg_variant, s.ffmpeg_custom) == ("custom", "C:/Tools/ffmpeg/bin/ffmpeg.exe")
    assert (isolated_config / "config.json").exists()
    assert (old_file.read_bytes(), os.path.getmtime(old_file)) == before
    assert os.listdir(old_file.parent) == ["config.json"]

    edited = Settings.load()
    edited.default_output_dir = "E:/New"
    edited.save()
    assert Settings.load().default_output_dir == "E:/New"      # the old file never seeds again
    assert (old_file.read_bytes(), os.path.getmtime(old_file)) == before


def test_upgrade_keeps_updates_off_when_1_1_had_them_off():
    old = {"settings": {"check_updates_on_startup": False}}
    assert settings_from_legacy(old).check_updates_on_start is False
    assert settings_from_legacy({"settings": {}}).check_updates_on_start is False


def test_broken_or_foreign_old_file_is_ignored(tmp_path, monkeypatch):
    bad = tmp_path / "config.json"
    for content in ("{ broken", json.dumps({"something": "else"}), json.dumps([1, 2])):
        bad.write_text(content, encoding="utf-8")
        monkeypatch.setenv("TEKSHIFT_LEGACY_CONFIG", str(bad))
        assert config.legacy() == ({}, "")
        assert Settings.load() == Settings()


def test_old_look_is_handed_over_but_old_defaults_are_not(old_file):
    look = legacy_look()
    assert look == {"font_family": "Segoe UI", "font_size": 14, "ui_scale": 150, "theme": "void",
                    "custom_accent": "#ff8800"}
    plain = {"settings": {"font_size": 9, "theme": "emerald", "ui_scale": 0}}
    assert legacy_look(plain) == {}                            # never chose anything: TekShift's Ember look


def test_hand_over_legacy_look_writes_appearance_once(old_file, isolated_config):
    pytest.importorskip("PySide6")
    from tekshift.gui.app import hand_over_legacy_look
    from tekshift.gui.theme import Appearance
    assert hand_over_legacy_look(str(isolated_config)) is True
    a = Appearance.load(isolated_config / "appearance.json")
    assert (a.theme, a.font_size, a.ui_scale) == ("void", 14, 150)
    (isolated_config / "appearance.json").write_text(json.dumps({"theme": "forest"}), encoding="utf-8")
    assert hand_over_legacy_look(str(isolated_config)) is False
    assert json.loads((isolated_config / "appearance.json").read_text()) == {"theme": "forest"}


def test_test_runs_never_see_real_settings(monkeypatch):
    monkeypatch.delenv("TEKSHIFT_LEGACY_CONFIG")
    assert config.legacy_config_paths() == []                  # TEKSHIFT_CONFIG is set: no real old files


def test_where_1_1_kept_its_file(monkeypatch, tmp_path):
    monkeypatch.delenv("TEKSHIFT_CONFIG")
    monkeypatch.delenv("TEKSHIFT_LEGACY_CONFIG")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    tools = tmp_path / "Tools"
    exe_dir = tools / "TekShift-2.0.0"
    for name in ("TekShift-2.0.0", "TekTribeAudioConverter-1.1.1", "TekTribe Audio Converter-1.1.2", "TekGrab-1.0.0"):
        (tools / name).mkdir(parents=True)
    for name, t in (("TekTribeAudioConverter-1.1.1", 1_600_000_000), ("TekTribe Audio Converter-1.1.2", 1_700_000_000),
                    ("TekGrab-1.0.0", 1_800_000_000)):
        p = tools / name / "config.json"
        p.write_text("{}")
        os.utime(p, (t, t))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "TekShift.exe"))
    assert config.legacy_config_paths() == [
        str(exe_dir / "config.json"),
        str(tools / "TekTribe Audio Converter-1.1.2" / "config.json"),       # newest 1.1.x first
        str(tools / "TekTribeAudioConverter-1.1.1" / "config.json"),
        os.path.join(str(tmp_path / "appdata"), "TekTribe", "AudioConverter", "config.json"),
    ]


def test_appdata_legacy_file_is_found(monkeypatch, tmp_path):
    monkeypatch.delenv("TEKSHIFT_CONFIG")
    monkeypatch.delenv("TEKSHIFT_LEGACY_CONFIG")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    old = tmp_path / "TekTribe" / "AudioConverter" / "config.json"
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps(OLD_1_1), encoding="utf-8")
    data, path = config.legacy()
    assert path == str(old) and data["ffmpeg_path"]
    s = Settings.load()
    assert s.migrated_from == str(old)
    assert json.loads(old.read_text(encoding="utf-8")) == OLD_1_1
    assert os.path.exists(os.path.join(str(tmp_path), "TekTribe", "TekShift", "config.json"))


def test_update_check_never_runs_at_start_unless_switched_on(make_window, monkeypatch):
    calls = []
    monkeypatch.setattr(updates, "check_latest", lambda *a, **k: calls.append(1))
    from tekshift.gui.window import TekShiftWindow
    from conftest import pump
    win = TekShiftWindow(Settings(), interactive=False, startup_checks=True, background_probe=False)
    pump(2.0)
    win.close()
    win.deleteLater()
    assert calls == []


def test_update_check_runs_at_start_when_switched_on(make_window, monkeypatch):
    calls = []

    class Res:
        update_available, message, url = False, "You have the latest.", ""
    monkeypatch.setattr(updates, "check_latest", lambda *a, **k: (calls.append(1), Res())[1])
    from tekshift.gui.window import TekShiftWindow
    from conftest import pump, wait_for
    win = TekShiftWindow(Settings(check_updates_on_start=True), interactive=False, startup_checks=True,
                         background_probe=False)
    assert wait_for(lambda: calls, 5)
    pump(0.2)
    win.close()
    win.deleteLater()
