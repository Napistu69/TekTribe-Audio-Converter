"""The project around the code: packaging leaves out GPL and unused parts, the build and CI keep it that way,
and the docs, screenshots, licence files and version all agree."""
import os
import re

from tekshift import APP_NAME, APP_VERSION

from conftest import ROOT


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


SHOTS = ["audio", "video", "album", "narrow", "settings", "about"]


def test_spec_builds_one_folder_tekshift_exe_without_gpl_or_unused_parts():
    spec = read("tekshift.spec")
    assert 'name="TekShift"' in spec and "COLLECT(" in spec and "exclude_binaries=True" in spec
    for mod in ("tkinter", "mutagen", "PySide6.QtNetwork", "PIL.ImageTk"):
        assert f'"{mod}"' in spec, mod
    for dll in ("opengl32sw.dll", "qtuiotouchplugin.dll", "qt6network.dll"):
        assert f'"{dll}"' in spec, dll
    assert '"LICENSE"' in spec and '"NOTICE"' in spec and '"vendor", "ffmpeg"' in spec
    assert "upx=False" in spec


def test_requirements_have_no_gpl_python():
    for name in ("requirements.txt", "requirements-build.txt"):
        assert not re.search(r"^\s*(mutagen|mediafile|pytaglib)", read(name), re.M | re.I), name
    assert "-r requirements.txt" in read("requirements-build.txt")
    pins = read("requirements.txt")
    assert "PySide6-Essentials==" in pins and "Pillow==" in pins


def test_build_script_bundles_licences_checks_and_refuses_protected_folders():
    ps = read("build_windows.ps1")
    assert "Copy-Item LICENSE, NOTICE" in ps
    assert "tools\\fetch_ffmpeg.py" in ps and "pytest" in ps and "tekshift.spec" in ps
    assert "C:\\TekTribe" in ps and "Proton ?Drive" in ps
    assert "mutagen" in ps and "--diagnose" in ps
    assert "build_windows.ps1" in read("build_windows.bat")


def test_ci_is_read_only_offscreen_tested_and_guards_against_mutagen():
    yml = read(".github", "workflows", "build-windows.yml")
    assert re.search(r"^permissions:\s*\n\s+contents: read\s*$", yml, re.M)
    assert "QT_QPA_PLATFORM: offscreen" in yml
    assert "python -m pytest -q" in yml and "TEKSHIFT_TEST_FFMPEG" in yml
    assert "mutagen" in yml and "find_spec('mutagen')" in yml
    assert "tools/fetch_ffmpeg.py" in yml and "tekshift.spec" in yml
    assert not os.path.exists(os.path.join(ROOT, ".github", "workflows", "release-windows.yml"))


def test_ffmpeg_pin_is_the_lgpl_build_with_its_checksum():
    src = read("tools", "fetch_ffmpeg.py")
    assert "win64-lgpl-shared" in src and "gpl-shared" not in src.replace("lgpl-shared", "")
    assert re.search(r'SHA256 = "[0-9a-f]{64}"', src)


def test_notice_names_every_shipped_part_and_no_gpl():
    notice = read("NOTICE")
    for part in ("FFmpeg", "LGPL-2.1", "PySide6", "LGPL-3.0", "Pillow", "Python", APP_VERSION):
        assert part in notice, part
    assert "no GPL code" in notice and "No mutagen" in notice
    assert "MIT License" in read("LICENSE")


def test_version_resource_is_tekshift_exe():
    import importlib.util
    spec = importlib.util.spec_from_file_location("version_info", os.path.join(ROOT, "tools", "version_info.py"))
    vi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vi)
    text = vi.render()
    assert "'OriginalFilename', 'TekShift.exe'" in text and f"'ProductVersion', '{APP_VERSION}'" in text
    assert f"'ProductName', '{APP_NAME}'" in text


def test_changelog_has_this_version():
    log = read("CHANGELOG.md")
    assert re.search(rf"^## \[{re.escape(APP_VERSION)}\]", log, re.M)
    assert "mutagen" in log


def test_readme_links_all_six_shots_and_they_exist():
    readme = read("README.md")
    for name in SHOTS:
        rel = f"docs/shots/{name}.png"
        assert f"({rel})" in readme, rel
        assert os.path.getsize(os.path.join(ROOT, rel)) > 10_000, rel
    assert "TekTribe Audio Converter & Tagger" in readme and "Napistu69/TekTribe-Audio-Converter" in readme
    assert "NOTICE" in readme and "LICENSE" in readme and "mutagen" in readme
    assert "TekShift.exe" in readme


def test_no_old_tkinter_pictures_are_left():
    left = [p for p in os.listdir(os.path.join(ROOT, "docs")) if p.endswith(".png")]
    assert left == []


def test_icon_files():
    from PIL import Image
    png = Image.open(os.path.join(ROOT, "assets", "icon.png"))
    assert png.size == (256, 256)
    ico = Image.open(os.path.join(ROOT, "assets", "icon.ico"))
    assert (16, 16) in ico.info["sizes"] and (256, 256) in ico.info["sizes"]
    assert os.path.isfile(os.path.join(ROOT, "assets", "icon.svg"))
