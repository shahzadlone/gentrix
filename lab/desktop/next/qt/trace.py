"""Instrument the real GPUI handler in a private copy; no framework or routing changes."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

source = Path(__file__).resolve().parents[2] / "gpui"
out = Path(sys.argv[1]).resolve()
shutil.copytree(source, out, ignore=shutil.ignore_patterns("target"))
rust = out / "src/input.rs"
code = rust.read_text()
callbacks = [
    "text_for_range",
    "selected_text_range",
    "marked_text_range",
    "unmark_text",
    "replace_text_in_range",
    "replace_and_mark_text_in_range",
    "bounds_for_range",
]
for method in callbacks:
    # Log only the fixed lab alphabet, never arbitrary committed text.
    text = (
        'match text {"ma"|"ni"|"hao"|"马"|"好" => text, _ => "other"}'
        if method.startswith("replace")
        else '"query"'
    )
    statement = f"""
        eprintln!("IME {method} {{}} {{}}", if self.parked {{"parked"}} else if self.page.is_some() {{"page"}} else if self.selected==0 {{"vim"}} else {{"draft"}}, {text});"""
    code, n = re.subn(rf"fn {method}\s*\([^{{]*\{{", r"\g<0>" + statement, code)
    assert n == 1, method
rust.write_text(code)
# Reuse the exact release dependency artifacts without writing to the original target.
release = Path(sys.argv[2]).resolve().parent
paths = [release / "deps", *release.glob("build/*/*/out")]
args = ["rustc", "--edition=2024", "-O", "-Cstrip=symbols", "src/main.rs", "-o", "input-trace"]
for path in paths:
    if path.exists():
        args.extend(["-L", f"dependency={path}"])
for name in ("async_channel", "gpui", "gpui_platform", "image"):
    (lib,) = [lib for path in paths for lib in path.glob(f"lib{name}-*.rlib")]
    args.extend(["--extern", f"{name}={lib}"])
subprocess.run(args, check=True, cwd=out)
