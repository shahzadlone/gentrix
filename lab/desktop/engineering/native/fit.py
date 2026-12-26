"""Make an isolated same-aspect presenter variant small enough for a 1024 × 768 VM."""

import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
import re
import shutil

# The fixed-frame lab protocol has two compile-time dimensions shared by all
# sixteen clients. Keep the wire and widget size in lockstep in a scratch tree.
COMPACT = (896, 600)


def prepare(folder):
    original = Path(__file__).resolve().parent.parent / "hosts"
    shutil.copytree(original, folder)
    dimensions = dict(zip(("1344", "900"), map(str, COMPACT)))
    for path in folder.rglob("*"):
        if path.suffix not in (".py", ".cpp", ".rs", ".java", ".cjs", ".html"):
            continue
        source = path.read_text(encoding="utf-8")
        changed = re.sub(
            r"(?<![\w.])(1344|900)(?=px|\b)", lambda m: dimensions[m[1]], source
        )
        if source != changed:
            path.write_text(changed, encoding="utf-8")
    return folder


if __name__ == "__main__":
    with TemporaryDirectory() as work:
        src = prepare(Path(work) / "hosts")
        job = subprocess.run(
            [sys.executable, "-B", Path(__file__).with_name("probe.py"), *sys.argv[1:]],
            env={**os.environ, "GENTRIX_FITTED_HOSTS": str(src)},
        )
        sys.exit(job.returncode)
