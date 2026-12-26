"""Stage one isolated process per hosted job. Keep build and observation separate."""

import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tomllib

HERE = Path(__file__).resolve().parent
FITTED = "GENTRIX_FITTED_HOSTS" in os.environ
CONTROL = FITTED and os.getenv("GENTRIX_NATIVE_CONTROL") == "1"
HOSTS = Path(os.environ.get("GENTRIX_FITTED_HOSTS", HERE.parent / "hosts"))
D = HERE.parents[1]
WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
RUST = ("slint", "iced", "egui", "freya", "floem", "vizia", "gpui", "rune", "dioxus")
CLIENTS = (*RUST, "gtk", "tk", "electron", "swing", "qt", "quick", "imgui")
EXE = "desk.exe" if WIN else "desk"


def run(*args, **options):
    if args[0] != "cargo":
        return sp.run(args, check=True, **options)
    # Retain the failing crate, not compiler paths or dependency logs.
    import re

    result = sp.run(args, stderr=sp.PIPE, **options)
    sys.stderr.buffer.write(result.stderr)
    if result.returncode:
        failed = re.findall(
            rb"(?:could not compile|failed to run custom build command for|failed to get) `([0-9a-zA-Z_-]+)",
            result.stderr,
        )
        if failed:
            print("::notice title=Gentrix crate::" + failed[0].decode("ascii"))
        result.check_returncode()


def qt(out):
    if not WIN and not MAC:
        return
    run(sys.executable, "-m", "pip", "install", "aqtinstall==3.3.0")
    system, arch = ("windows", "win64_msvc2022_64") if WIN else ("mac", "clang_64")
    run(
        sys.executable,
        "-m",
        "aqt",
        "install-qt",
        system,
        "desktop",
        "6.8.3",
        arch,
        "-O",
        out / "sdk",
        "--archives",
        "qtbase",
        "qtdeclarative",
        "qtshadertools",
    )
    root = next((out / "sdk/6.8.3").glob("*/lib/cmake/Qt6/Qt6Config.cmake")).parents[3]
    os.environ["CMAKE_PREFIX_PATH"] = str(root)
    os.environ["PATH"] = str(root / "bin") + os.pathsep + os.environ["PATH"]
    os.environ["QT_PLUGIN_PATH"] = str(root / "plugins")
    if MAC:
        os.environ["DYLD_FRAMEWORK_PATH"] = str(root / "lib")
        os.environ["DYLD_LIBRARY_PATH"] = str(root / "lib")


def gtk_python():
    if WIN:
        msys = Path("C:/msys64")
        run(
            msys / "usr/bin/bash.exe",
            "-lc",
            "pacman -S --noconfirm --needed mingw-w64-ucrt-x86_64-{gtk4,python,python-gobject}",
        )
        bins = msys / "ucrt64/bin"
        os.environ["PATH"] = str(bins) + os.pathsep + os.environ["PATH"]
        return bins / "python.exe"
    if MAC:
        run("brew", "install", "gtk4", "pygobject3", "python@3.15")
        prefix = Path(
            sp.check_output(["brew", "--prefix", "python@3.15"], text=True).strip()
        )
        return prefix / "bin/python3.15"
    return sys.executable


def rust(client, out):
    source = (D if client in ("gpui", "rune") else D / "wide") / client
    for file in ("Cargo.toml", "Cargo.lock"):
        shutil.copy2(source / file, out / file)
    (out / "src").mkdir()
    shutil.copy2(HOSTS / "pipe.rs", out / "src")
    shutil.copy2(HOSTS / (client + ".rs"), out / "src/main.rs")
    name = tomllib.loads((out / "Cargo.toml").read_text())["package"]["name"]
    if WIN:
        # The GPUI D3D build requires the Windows SDK shader compiler.
        kits = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10/bin"
        compilers = sorted(kits.glob("*/x64/fxc.exe"))
        if compilers:
            os.environ["PATH"] = (
                str(compilers[-1].parent) + os.pathsep + os.environ["PATH"]
            )
    run(
        "cargo",
        "build",
        "--message-format=short",
        "--locked",
        "--jobs",
        "3",
        cwd=out,
        env={
            **os.environ,
            "CARGO_PROFILE_DEV_DEBUG": "0",
            "CARGO_INCREMENTAL": "0",
            "CARGO_PROFILE_DEV_OPT_LEVEL": "0",
        },
    )
    return [out / "target/debug" / (name + (".exe" if WIN else ""))]


def build(client, out):
    if client in RUST:
        return rust(client, out)
    if client in ("quick", "qt", "imgui"):
        if client != "imgui":
            qt(out)
        run(
            "cmake",
            "-S",
            HERE,
            "-B",
            out / "cpp",
            "-DCLIENT=" + client,
            "-DPRESENTER_SOURCE=" + HOSTS.as_posix(),
            "-DSOFTWARE=" + ("ON" if CONTROL else "OFF"),
            "-DCMAKE_BUILD_TYPE=Release",
        )
        run("cmake", "--build", out / "cpp", "--config", "Release", "--parallel", "2")
        run("cmake", "--install", out / "cpp", "--config", "Release", "--prefix", out)
        return [out / EXE]
    if client == "electron":
        npm = "npm.cmd" if WIN else "npm"
        run(
            npm,
            "install",
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            "electron@44.11.2",
            cwd=out,
        )
        run("node", "node_modules/electron/install.js", cwd=out)
        executable = sp.check_output(
            ["node", "-p", "require('electron')"], text=True, cwd=out
        ).strip()
        return [
            executable,
            "--user-data-dir=" + str(out / "profile"),
            HOSTS / "electron/main.cjs",
        ]
    if client == "swing":
        run(
            "javac",
            "--release",
            "17",
            "-encoding",
            "UTF-8",
            "-d",
            out,
            HOSTS / "Stage.java",
        )
        return ["java", "-cp", out, "Stage"]
    if client == "gtk":
        return [gtk_python(), "-B", HOSTS / "gtk.py"]
    if client == "tk":
        return [sys.executable, "-B", HOSTS / "tk.py"]
    raise ValueError(client)
