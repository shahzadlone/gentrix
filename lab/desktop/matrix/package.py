"""Stage only each adapter, not system runtimes. Run the extracted copy on both paths."""

import argparse
import hashlib
import json
import os
import subprocess
import tarfile
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CLIENTS = [
    r["id"] for r in json.loads((HERE.parent / "wide/platforms.json").read_text())[:15]
]


def stage(src, name, target, profile):
    if name in ("gtk", "tk"):
        copyfile(HERE / f"{name}_desk.py", target / "desk.py")
        copyfile(HERE / "wire.py", target / "wire.py")
    elif name == "swing":
        subprocess.run(
            [
                "jar",
                "--create",
                "--file",
                str(target / "desk.jar"),
                "--main-class",
                "Desk",
                "-C",
                str(src / "swing"),
                ".",
            ],
            check=True,
        )
    elif name == "electron":
        copytree(HERE / "electron", target / "electron")
    else:
        binary = {"imgui": src / "imgui-view", "qt": src / "bin/qt"}.get(
            name, src / f"target-{name}" / profile / "desk"
        )
        copyfile(binary, target / "desk")
        os.chmod(target / "desk", 0o755)
        if profile == "release":
            subprocess.run(["strip", "--strip-debug", str(target / "desk")], check=True)


def digests(base):
    files = {}
    for path in sorted(base.rglob("*")):
        if path.is_file():
            with path.open("rb") as f:
                files[str(path.relative_to(base))] = hashlib.file_digest(
                    f, "sha256"
                ).hexdigest()
    return files


def package(src, name, path, profile):
    archive = path / f"{name}.tar.gz"
    with TemporaryDirectory() as d:
        base = Path(d)
        stage(src, name, base, profile)
        before = digests(base)
        with tarfile.open(archive, "x:gz", compresslevel=1) as tar:
            for rel in before:
                tar.add(base / rel, arcname=rel)
        dest = path / name
        dest.mkdir()
        with tarfile.open(archive) as tar:
            tar.extractall(dest, filter="data")
        if before != digests(dest):
            raise ValueError(f"{name}: extraction changed contents")
        stats = {
            "archive_bytes": archive.stat().st_size,
            "bytes": sum((dest / f).stat().st_size for f in before),
            "files": len(before),
            "profile": profile,
            "digests": before,
        }
        if (dest / "desk").exists():
            elf = subprocess.check_output(
                ["readelf", "-d", str(dest / "desk")], text=True
            )
            stats["direct_libraries"] = [
                line.split("[")[1].split("]")[0]
                for line in elf.splitlines()
                if "(NEEDED)" in line
            ]
        (path / f"{name}.json").write_text(json.dumps(stats, indent=2) + "\n")
        print(name, stats["archive_bytes"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--profile", choices=["debug", "release"], default="release")
    parser.add_argument("--clients", nargs="+", choices=CLIENTS, default=CLIENTS)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True)
    for client in args.clients:
        package(args.build, client, args.out, args.profile)
