"""Stage Linux Cargo declarations, bundled notices and MPL source before offline packaging."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

manifest = Path(__file__).resolve().parents[2] / "gpui/Cargo.toml"
target = "x86_64-unknown-linux-gnu"
metadata = json.loads(
    subprocess.check_output(
        [
            "cargo",
            "metadata",
            "--locked",
            "--offline",
            "--format-version=1",
            "--manifest-path",
            manifest,
            "--filter-platform",
            target,
        ]
    )
)
out = Path(sys.argv[1])
out.mkdir()
packages = []
prefixes = ("LICENCE", "LICENSE", "COPYING", "NOTICE", "COPYRIGHT")
for crate in sorted(metadata["packages"], key=lambda p: (p["name"], p["version"])):
    if crate["id"] == metadata["resolve"]["root"]:
        continue
    record = {key: crate[key] for key in ("name", "version", "license")}
    packages.append(record)
    source = Path(crate["manifest_path"]).parent
    dest = out / (crate["name"] + "-" + crate["version"])
    record["notices"] = sorted(
        file.name for file in source.iterdir() if file.name.upper().startswith(prefixes) and file.is_file()
    )
    if crate["license"] == "MPL-2.0":
        shutil.copytree(source, dest, ignore=shutil.ignore_patterns(".cargo-ok"))
        record["source_included"] = True
    elif record["notices"]:
        dest.mkdir()
        for name in record["notices"]:
            shutil.copy(source / name, dest)
(out / "inventory.json").write_text(json.dumps({"target": target, "packages": packages}, indent=2) + "\n")
