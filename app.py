"""Entry point: python app.py (also the PyInstaller entry script).

python app.py --diagnose [report.json]   no-window self-check, exit code 0 when it passes.
python app.py file_or_folder ...         opens with those files added."""
import sys

from tekshift.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
