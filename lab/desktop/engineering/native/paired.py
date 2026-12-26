"""Repeat the fitted window cohort with redraw and overlapping-window readback."""

import os
from pathlib import Path
import runpy
import sys


def paired_readback():
    return os.environ.get("GENTRIX_PAIRED_READBACK") == "1"


if __name__ == "__main__":
    if sys.platform == "win32":
        os.environ["GENTRIX_PAIRED_READBACK"] = "1"
        # Electron on this runner exits without consuming inherited stdin.
        # Compare both readback paths on the same working loopback transport.
        if sys.argv[1:] == ["electron"]:
            os.environ["GENTRIX_NATIVE_CONTROL"] = "1"
    runpy.run_path(str(Path(__file__).with_name("fit.py")), run_name="__main__")
