"""The window, offscreen: title, every page, both modes, a real queue (convert, cancel, retry, clear), the album
panel, history, About and its links, and the command-line entry points."""
import os
import shutil

import pytest

pytest.importorskip("PySide6")
from tekshift import APP_VERSION, engine  # noqa: E402

from conftest import pump, wait_for  # noqa: E402


@pytest.fixture
def src(tmp_path, media_dir):
    d = tmp_path / "src"
    shutil.copytree(media_dir, d)
    return d


def run_and_wait(win, timeout=180):
    win.start()
    assert win.running
    assert wait_for(lambda: not win.running, timeout), "the batch never finished"
    pump(0.05)


# ---- start-up and brand ----------------------------------------------------------------------------
def test_window_starts_on_convert_with_gold_tek_and_ember_shift(make_window):
    from tekshift.gui.theme import manager
    win = make_window()
    assert win.current_page == "convert"
    title = win.titlebar.title
    assert title.parts() == ("Tek", "Shift")
    assert (title.first_role, title.second_role) == ("action", "danger")
    t = manager().theme
    assert (t.action.upper(), t.danger.upper()) == ("#D9A441", "#E5573B")        # TekTribe Ember
    assert "#d9a441" in title.text().lower() and "#e5573b" in title.text().lower()
    assert win.windowTitle().startswith("TekShift")


def test_every_page_opens(make_window):
    win = make_window()
    for key in ("convert", "album", "history", "about"):
        win.navigate(key)
        pump(0.05)
        assert win.current_page == key and win.pages[key].isVisible()
    for section in ("output", "ffmpeg", "appearance", "updates"):
        win.open_settings(section)
        pump(0.05)
        assert win.settings_panel.isVisible()
    win.settings_panel.close_panel()


def test_settings_show_ffmpeg_and_updates_off(make_window, ffmpeg):
    win = make_window()
    win.open_settings("ffmpeg")
    pump(0.05)
    text = win.ffmpeg_label.text()
    # Windows paths ignore case (PATH lookup can return "ffmpeg.EXE"), so compare them normalised.
    assert os.path.normcase(ffmpeg) in os.path.normcase(text)
    assert ("GPL" if win.ff.gpl else "LGPL") in text
    assert win.settings.check_updates_on_start is False
    win.open_settings("updates")
    pump(0.05)
    win.settings_panel.close_panel()


# ---- adding files ------------------------------------------------------------------------------------
def test_adding_files_and_smart_mode(make_window, src):
    win = make_window()
    win.add_paths([str(src / "01 First Song.wav"), str(src / "second.flac"), str(src / "notes.txt")])
    # a file picked by hand is always tried; one ffmpeg can't read is listed with the reason, never converted
    assert [i.filename for i in win.items] == ["01 First Song.wav", "second.flac", "notes.txt"]
    assert win.items[2].error and "1 could not be read" in win.status_text
    assert win.settings.mode == "audio"
    assert win.convert_page.start._label == "Convert 2 files"
    win.clear_items()
    win.add_paths([str(src / "clip.mp4")])
    assert win.settings.mode == "video"                          # only video added: Video mode
    assert win.convert_page.start._label.endswith("1 file")
    win.add_paths([str(src / "clip.mp4")])
    assert len(win.items) == 1 and "Nothing new" in win.status_text


def test_remove_and_folder_add(make_window, src):
    win = make_window()
    win.add_paths([str(src)])
    names = sorted(i.filename for i in win.items)
    assert "notes.txt" not in names and "clip.mp4" in names
    first = win.items[0]
    win.remove_item(first.id)
    assert first not in win.items


def test_mode_switch_rebuilds_the_options(make_window):
    win = make_window(mode="audio")
    assert hasattr(win.convert_page, "family_toggles")
    win.set_mode("video")
    pump(0.05)
    from PySide6.QtWidgets import QComboBox
    assert win.settings.mode == "video" and win.convert_page.mode.current == "video"
    combos = {c.accessibleName() for c in win.convert_page.findChildren(QComboBox)}
    assert "Video preset" in combos


def test_audio_format_toggles_and_qualities(make_window):
    win = make_window(default_presets=["mp3_320"])
    page = win.convert_page
    assert page.family_toggles["MP3"].isChecked() and not page.family_toggles["FLAC"].isChecked()
    page.family_toggles["FLAC"].setChecked(True)
    assert "flac_8" in win.settings.default_presets
    win.pick_family_preset("MP3", "mp3_v0")
    assert "mp3_v0" in win.settings.default_presets and "mp3_320" not in win.settings.default_presets
    page.family_toggles["MP3"].setChecked(False)
    assert all(not k.startswith("mp3") for k in win.settings.default_presets)


# ---- the queue -------------------------------------------------------------------------------------
def test_audio_batch_converts_with_album_tags(make_window, src, tmp_path, ffmpeg):
    from tekshift import media
    win = make_window(default_presets=["mp3_320", "flac_8"])
    win.add_paths([str(src / "01 First Song.wav"), str(src / "second.flac")])
    win.choose_out_dir(str(tmp_path / "out"))
    win.choose_cover(str(src / "cover.jpg"))
    win.album.artist, win.album.album = "Napištu", "Glass Tests"
    run_and_wait(win)
    assert [j.status for j in win.jobs] == [engine.DONE] * 4
    assert win.status_text.startswith("Finished: 4 done")
    back = media.probe(ffmpeg, win.jobs[0].final_path)
    assert back.tags["album"] == "Glass Tests" and back.has_cover
    assert len(win.history) == 4
    rows = win.convert_page.job_rows
    assert all(r.open_btn.isVisibleTo(r) for r in rows.values())
    rows[win.jobs[0].id].open_btn.click()
    assert win.opened == [os.path.dirname(win.jobs[0].final_path)]
    assert win.convert_page.clear_done.isVisibleTo(win.convert_page)
    win.convert_page.clear_done.click()
    assert win.jobs == [] and len(win.history) == 4


def test_video_batch_skips_audio_and_uses_the_preset(make_window, src, tmp_path):
    win = make_window(mode="video", video_preset="mp4_720")
    win.add_paths([str(src / "clip_vp9.mkv"), str(src / "third.mp3")])
    assert win.settings.mode == "video"
    win.choose_out_dir(str(tmp_path / "out"))
    run_and_wait(win)
    statuses = {os.path.basename(j.item.source): j.status for j in win.jobs}
    assert statuses == {"clip_vp9.mkv": engine.DONE, "third.mp3": engine.SKIPPED}
    assert win.jobs[0].final_path.endswith(".mp4") and win.jobs[0].encoder


def test_open_folder_when_done(make_window, src, tmp_path):
    win = make_window(open_output_when_done=True, default_presets=["wav"])
    win.add_paths([str(src / "third.mp3")])
    win.choose_out_dir(str(tmp_path / "out"))
    run_and_wait(win)
    assert win.opened == [str(tmp_path / "out")]


def test_cancel_then_retry(make_window, src, tmp_path, monkeypatch):
    win = make_window(mode="video", video_preset="webm_vp9", video_quality="high")
    win.add_paths([str(src / "clip.mp4")])
    win.choose_out_dir(str(tmp_path / "out"))
    win.start()
    assert win.convert_page.cancel.isVisibleTo(win.convert_page)
    assert wait_for(lambda: win.jobs[0].status == engine.RUNNING, 30)
    win.convert_page.cancel.click()
    assert wait_for(lambda: not win.running, 60)
    assert win.jobs[0].status == engine.CANCELLED and "1 cancelled" in win.status_text
    assert win.convert_page.retry.isVisibleTo(win.convert_page)
    win.update_setting(video_quality="fast")
    win.convert_page.retry.click()
    assert wait_for(lambda: not win.running, 180)
    assert win.jobs[0].status == engine.DONE


def test_failed_job_is_shown_and_the_rest_carry_on(make_window, src, tmp_path):
    win = make_window(default_presets=["mp3_192"])
    (src / "broken.flac").write_bytes(b"fLaC" + b"\x00" * 100)
    win.add_paths([str(src / "broken.flac"), str(src / "third.mp3")])
    win.choose_out_dir(str(tmp_path / "out"))
    run_and_wait(win)
    by = {os.path.basename(j.item.source): j for j in win.jobs}
    assert by["third.mp3"].status == engine.DONE
    assert by["broken.flac"].status in (engine.SKIPPED, engine.ERROR)


def test_output_inside_a_source_folder_is_refused(make_window, src):
    win = make_window()
    win.add_paths([str(src / "third.mp3")])
    win.choose_out_dir(str(src / "converted"))
    win.start()
    assert not win.running and win.jobs == []
    assert win.message is not None and win.message.isVisible()


# ---- album panel -------------------------------------------------------------------------------------
def test_album_panel_numbers_moves_and_lyrics(make_window, src):
    win = make_window()
    win.add_paths([str(src / "01 First Song.wav"), str(src / "second.flac"), str(src / "third.mp3")])
    win.navigate("album")
    pump(0.05)
    page = win.pages["album"]
    win.number_tracks()
    assert [i.track_no for i in win.items] == [1, 2, 3]
    third = win.items[2]
    win.move_item(third.id, -1)
    assert win.items[1] is third
    win.move_item(win.items[0].id, -1)                           # already first: nothing happens
    assert win.items[1] is third
    page.edits["artist"].setText("  Napištu ")
    assert win.album.artist == "Napištu"
    from tekshift.gui.pages import TrackRow
    rows = page.findChildren(TrackRow)
    assert len(rows) == 3
    rows[0].lyrics.setPlainText("line one\nline two")
    assert win.items[0].lyrics == "line one\nline two"
    win.titles_from_names()
    assert win.items[0].title == "First Song"


def test_cover_choice_and_bad_picture(make_window, src, tmp_path):
    from PIL import Image
    win = make_window()
    win.choose_cover(str(src / "cover.png"))
    assert win.album.cover_path.endswith("cover.png")
    gif = tmp_path / "x.gif"
    Image.new("RGB", (4, 4)).save(gif)
    win.choose_cover(str(gif))
    assert win.album.cover_path.endswith("cover.png")           # refused, old one kept
    assert win.message is not None and win.message.isVisible()
    win.clear_cover()
    assert win.album.cover_path == ""


# ---- history and About --------------------------------------------------------------------------------
def test_history_lists_and_clears(make_window, src, tmp_path):
    win = make_window(default_presets=["wav"])
    win.add_paths([str(src / "third.mp3")])
    win.choose_out_dir(str(tmp_path / "out"))
    run_and_wait(win)
    win.navigate("history")
    pump(0.05)
    from tekshift.gui.pages import JobRow
    assert len(win.pages["history"].findChildren(JobRow)) == 1
    win.clear_history()
    assert win.history == [] and win.pages["history"].findChildren(JobRow) == []


def test_about_links_version_and_copy(make_window):
    from PySide6.QtGui import QGuiApplication
    win = make_window()
    win.navigate("about")
    pump(0.05)
    about = win.pages["about"]
    assert about.title.parts() == ("Tek", "Shift")
    assert (about.title.first_role, about.title.second_role) == ("action", "danger")
    about.gh.click()
    about.ov.click()
    assert win.urls == ["https://github.com/Napistu69/TekTribe-Audio-Converter", "https://overseer.ae"]
    about.copy.click()
    text = QGuiApplication.clipboard().text()
    assert text.startswith(f"TekShift {APP_VERSION}") and "ffmpeg" in text
    assert "MIT" in " ".join(lb.text() for lb in about.findChildren(type(about.update_status)))


def test_manual_update_check_reports_back(make_window, monkeypatch):
    from tekshift import updates

    class Res:
        update_available, message, url = True, "TekShift 2.0.1 is out.", "https://example.invalid/r"
    monkeypatch.setattr(updates, "check_latest", lambda *a, **k: Res())
    win = make_window()
    win.navigate("about")
    win.pages["about"].up.click()
    assert wait_for(lambda: win.update_status == "TekShift 2.0.1 is out.", 5)
    assert win.pages["about"].update_status.text() == "TekShift 2.0.1 is out."


# ---- entry points ----------------------------------------------------------------------------------
def test_diagnose_runs_without_a_window(ffmpeg, tmp_path, monkeypatch):
    import json
    from tekshift.gui.app import main
    monkeypatch.setenv("PATH", os.path.dirname(ffmpeg) + os.pathsep + os.environ.get("PATH", ""))
    out = tmp_path / "diag.json"
    assert main(["TekShift", "--diagnose", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["version"] == APP_VERSION


def test_every_icon_draws_a_real_shape(app):
    """Regression: the gear (sidebar Settings) drew only its centre dot."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    from tekshift.gui.theme.icons import ICONS, draw_icon
    small = []
    for name in ICONS:
        img = QImage(48, 48, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        draw_icon(p, name, QRectF(0, 0, 48, 48), QColor("#ffffff"))
        p.end()
        xs = [x for x in range(48) for y in range(48) if img.pixelColor(x, y).alpha() > 60]
        ys = [y for x in range(48) for y in range(48) if img.pixelColor(x, y).alpha() > 60]
        if not xs or max(max(xs) - min(xs), max(ys) - min(ys)) < 20:
            small.append(name)
    assert small == []
