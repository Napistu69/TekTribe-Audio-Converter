"""python -m tekshift [--diagnose [report.json]] [files...]"""
import sys

from .gui.app import main

if __name__ == "__main__":
    sys.exit(main())
