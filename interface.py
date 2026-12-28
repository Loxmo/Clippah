"""Lance Clippah : ``python interface.py``. Le code est dans ``clippah/``."""

from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    code = Path(__file__).resolve().parent / "clippah"
    sys.path.insert(0, str(code))
    runpy.run_path(str(code / "interface.py"), run_name="__main__")
