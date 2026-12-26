"""Signed presenter-only packages. Toolkit runtimes and the CI driver stay external."""

import shutil
import signal
import subprocess as sp
import sys
import os
from build import HERE, HOSTS, EXE, WIN, MAC, FITTED, CONTROL, run

sys.path.insert(0, str(HERE.parent / "delivery"))
from study import sign, digests
from install import current


def package(client, argv, work, dest):
    if client == "electron":
        shutil.copytree(HOSTS / "electron", dest / "electron")
        return lambda folder: [*argv[:-1], folder / "electron/main.cjs"]
    if client in ("tk", "gtk"):
        for source in (HOSTS / "events.py", argv[-1]):
            shutil.copy2(source, dest)
        return lambda folder: [*argv[:-1], folder / argv[-1].name]
    if client == "swing":
        for source in work.glob("Stage*.class"):
            shutil.copy2(source, dest)
        return lambda folder: ["java", "-cp", folder, "Stage"]
    shutil.copy2(argv[0], dest / EXE)
    if WIN and FITTED and not CONTROL and client in ("imgui", "vizia", "egui"):
        # Use an app-local software OpenGL runtime only in the disposable trial.
        from pathlib import Path

        bins = Path("C:/msys64/ucrt64/bin")
        for file in ("opengl32.dll", "libgallium_wgl.dll"):
            shutil.copy2(bins / file, dest)
        os.environ["PATH"] += os.pathsep + str(bins)
        os.environ["GALLIUM_DRIVER"] = "llvmpipe"
    if MAC:
        run("/usr/bin/codesign", "--force", "--sign", "-", dest / EXE)
    return lambda folder: [folder / EXE]


def installs(client, argv, work, record):
    root = work / "versions"
    root.mkdir()
    key = work / "issuer.pem"
    run("openssl", "genpkey", "-algorithm", "ED25519", "-out", key)
    run("openssl", "pkey", "-in", key, "-pubout", "-out", root / "public.pem")
    a = work / "cedar"
    b = work / "iris"
    (a / "files").mkdir(parents=True)
    launch = package(client, argv, work, a / "files")
    shutil.copytree(a, b)
    for directory, view in ((a, "source"), (b, "iris-theme")):
        shutil.copyfile(
            HERE.parent / "workspace/images" / (view + ".webp"),
            directory / "files/start.webp",
        )
    hashes = {folder: digests(folder / "files") for folder in (a, b)}
    if [k for k in hashes[a] if hashes[a][k] != hashes[b][k]] != ["start.webp"]:
        raise ValueError("unexpected revision delta")
    sign(a, key, client, 1, hashes[a])
    sign(b, key, client, 2, hashes[b])
    record["commits"] = []

    def activate(feed, step, expected, stop=None):
        args = [
            sys.executable,
            "-B",
            HERE.parent / "delivery/install.py",
            root,
            client,
            feed,
        ]
        if stop:
            args.append(stop)
        result = sp.run(args, timeout=40, capture_output=True)
        status = (91 if WIN else -signal.SIGKILL) if stop else int(step == "replay")
        if result.returncode != status or (
            step == "replay" and result.stderr.strip() != b"sequence"
        ):
            raise RuntimeError("unexpected installer result", step, result.returncode)
        folder = current(root).resolve(strict=True) / client
        if digests(folder) != hashes[expected]:
            raise ValueError("installed bytes differ")
        record["commits"].append(step)
        if MAC and (folder / EXE).is_file():
            run("/usr/bin/codesign", "--verify", "--strict", folder / EXE)
            record["adhoc"] = True
        return launch(folder), folder / "start.webp"

    yield activate(a, "install", a)
    activate(b, "prepared", a, "prepared")
    yield activate(b, "upgrade", b)
    sign(a, key, client, 3, hashes[a])
    key.unlink()
    rollback = activate(a, "rollback", a)
    activate(b, "replay", a)
    yield rollback
