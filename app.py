"""Entry point: python app.py  (also the PyInstaller entry script).

python app.py --diagnose [report.json]   prints (or writes) how ffmpeg was found, then exits. No GUI.
"""
import json
import sys


def diagnose(out_path=None):
    from tektribe_converter import APP_VERSION, config
    from tektribe_converter.ffmpeg_locator import locate
    from tektribe_converter.settings import Settings

    info = locate()
    report = {"version": APP_VERSION, "frozen": bool(getattr(sys, "frozen", False)),
              "meipass": getattr(sys, "_MEIPASS", None), "app_dir": config.app_dir(),
              "config_path": config.config_path(), "ffmpeg_path": info.path, "ffmpeg_source": info.source,
              "ffmpeg_version": info.version,
              "settings": {k: v for k, v in Settings.load().to_dict().items() if not k.startswith("window_")}}
    text = json.dumps(report, indent=2)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)


if __name__ == "__main__":
    if "--diagnose" in sys.argv:
        i = sys.argv.index("--diagnose")
        diagnose(sys.argv[i + 1] if len(sys.argv) > i + 1 else None)
    else:
        from tektribe_converter.gui import main
        main()
