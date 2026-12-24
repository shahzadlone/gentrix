# /// script
# requires-python = ">=3.11"
# dependencies = ["py-rattler==0.30.2"]
# ///
"""Resolve the split-workspace dependencies without building or installing targets.

Run `uv run lab/desktop/matrix/ports/check.py` with Cargo, rustc and the lab
SDKs on PATH. Set IMGUI_ROOT, TRIAL_ELECTRON and PKG_CONFIG_PATH as for the
Linux builds. Network: locked Cargo sources, conda-forge repodata and upstream
release manifests. --inventory FILE exports the exact rows behind each digest.
"""

import argparse
import asyncio
from collections import Counter
from datetime import UTC, datetime
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tomllib
from urllib.request import urlopen

import rattler

HERE = Path(__file__).resolve().parent
DESKTOP = HERE.parents[1]
WIDE = DESKTOP / "wide"
MATRIX = HERE.parent
CUTOFF = datetime(2026, 12, 24, tzinfo=UTC)
TARGETS = {
    "linux": ("x86_64-unknown-linux-gnu", "linux-64", "X11/Xlib.h", {"__linux": "6.6", "__glibc": "2.39", "__unix": "0"}),
    "macos": ("aarch64-apple-darwin", "osx-arm64", "CoreFoundation/CoreFoundation.h", {"__osx": "14.0", "__unix": "0"}),
    "windows": ("x86_64-pc-windows-msvc", "win-64", "windows.h", {"__win": "10.0"}),
}
PYTHON = ["python==3.14.10", "python_abi 3.14.* *_cp314"]
SPECS = {
    "gtk": [*PYTHON, "gtk4==4.24.2", "pygobject==3.58.1"],
    "tk": [*PYTHON, "tk==8.6.13", "pillow==13.0.0"],
    "qt": ["qt6-main==6.12.1"],
    "imgui": ["glfw==3.5.1"],
}
SOURCES = {
    "gtk": "gtk_desk.py", "tk": "tk_desk.py", "qt": "qt.cpp", "imgui": "imgui.cpp",
    "electron": "electron/main.cjs", "swing": "Desk.java",
}
# Source review, not promises about what a particular driver or screen reader does.
NOTES = {
    "egui": ("eframe / Glow", "Needs working OpenGL. X11 feature, no AccessKit here. Retain OFL and Ubuntu font notices for epaint defaults."),
    "iced": ("iced / tiny-skia", "Software surface, X11 on Linux. Provide DejaVu or retest wrapping with system substitutes. Check focus and accessible text separately."),
    "slint": ("winit / Slint software renderer", "X11 on Linux. Review the selected license, attribution and toolkit redistribution conditions before exposing plugin APIs."),
    "gpui": ("gpui_platform", "Different renderers: Linux wgpu, Apple platform, Windows D3D11. Check shader tools, GPU fallback and platform font metrics separately."),
    "dioxus": ("Dioxus Native DOM / Blitz / Vello CPU", "Not a webview. Native DOM and CPU surface need scaling and focus tests; check MPL terms on Stylo and related files."),
    "freya": ("freya-winit / Freya Skia", "Use the Freya fork's matching Skia archive or build it natively. Include Skia and codec notices, not just the Rust bindings' MIT text."),
    "floem": ("floem-winit / Vger", "Test the selected wgpu adapter and fallback on each GPU. Check MPL terms for collections and SVG dependencies."),
    "vizia": ("vizia_winit / Skia", "Target-specific Skia features need different archives from Freya. Verify the active GL context, text layout and Skia notices."),
    "rune": ("Rune / rune-image", "Pin the git revision. Test CPU boot and GPU transitions separately. Embedded typefaces carry OFL terms in addition to MIT."),
    "electron": ("Electron 44.11.2 / sandboxed DOM", "Distribute native helpers, resources, locales and third-party notices; sign nested helpers on macOS. Replace the Linux X11 launcher flags."),
    "qt": ("Qt 6 Widgets / QPainter", "Not Quick or WebEngine. Ship the target QPA plugin and Qt libraries; plan relinking and notices for LGPL, or obtain commercial terms."),
    "gtk": ("CPython / PyGObject / GTK 4", "Ship matching GI typelibs, loaders, schemas, themes and native libraries. Verify the display backend; no VTE or WebKitGTK in this client. Reconcile package and upstream license labels."),
    "swing": ("Swing / AWT / java.desktop", "Include a desktop-capable runtime and legal files. Run jlink and jpackage with the target JDK; a portable JAR alone does not include a VM."),
    "imgui": ("Dear ImGui 1.92.5 / GLFW / OpenGL", "Bundle the three font files or replace fc-match. Include ImGui and GLFW notices. Check context and shader versions, especially on macOS."),
    "tk": ("CPython / tkinter / Pillow ImageTk", "Ship _tkinter, Tcl/Tk scripts and Pillow's native components. Solve uses Tk 8.6.13, not the Linux lab's 8.6.16. Test Aqua and Win32 scaling separately."),
}
PORT_BLOCKERS = {
    ("qt", "windows"): ["qt.cpp uses unistd.h, ::read and a QSocketNotifier on stdin. MSVC needs a Windows pipe reader; a pipe is not a Winsock socket."],
    ("imgui", "windows"): ["Set binary mode for stdin before std::cin reads RGBA. Windows CRT text translation can change bytes or signal premature EOF."],
}
MARKERS = {
    "linux": "x11 x11-dl x11rb wayland-client gpui_platform_linux gpui_renderer_wgpu rune-x11",
    "macos": "objc2-app-kit metal gpui_platform_apple gpui_platform_macos rune-objc",
    "windows": "windows-sys windows gpui_platform_windows gpui_renderer_d3d11 rune-win32",
}
ELECTRON = "https://github.com/electron/electron/releases/download/v44.11.2/SHASUMS256.txt"
TEMURIN = "https://api.github.com/repos/adoptium/temurin21-binaries/releases/tags/jdk-21.0.13.1%2B2"
SKIA = {
    "freya": ("freya-rs/rust-skia", "746613b43b596b9d2114"),
    "vizia": ("rust-skia/skia-binaries", "30669978c3f39a73e8a7"),
}


def probe(*argv, **env):
    if not shutil.which(argv[0]):
        return None
    p = subprocess.run(argv, capture_output=True, text=True, timeout=15, env={**os.environ, **env})
    return p.stdout.strip() if p.returncode == 0 else None


def host_tools(python):
    electron = os.environ.get("TRIAL_ELECTRON", "electron")
    java = probe("java", "--list-modules") or ""
    header = Path(os.environ["IMGUI_ROOT"]) / "imgui.h" if "IMGUI_ROOT" in os.environ else None
    imgui = re.search(r'#define IMGUI_VERSION\s+"([^"]+)"', header.read_text()) if header and header.is_file() else None
    return {
        "host": f"{platform.system()} {platform.machine()}",
        "rustc": probe("rustc", "-V"), "cargo": probe("cargo", "-V"),
        "clang": (probe("clang++", "--version") or "").partition("\n")[0] or None,
        "apple_sdk": probe("xcrun", "--sdk", "macosx", "--show-sdk-version"),
        "tools_on_path": {tool: bool(shutil.which(tool)) for tool in (
            "c++", "cl", "link.exe", "xcrun", "codesign", "signtool", "javac", "jar", "jlink", "jpackage", "fc-match"
        )},
        "pkg_config": {name: probe("pkg-config", "--modversion", name) for name in ("Qt6Widgets", "gtk4", "glfw3", "gl")},
        "imgui": imgui[1] if imgui else None,
        "jdk_desktop": next((line for line in java.splitlines() if line.startswith("java.desktop@")), None),
        "python": probe(python, "-V"),
        "gtk": probe(python, "-c", "import gi; gi.require_version('Gtk','4.0'); from gi.repository import Gtk; print(gi.__version__,Gtk.get_major_version(),Gtk.get_minor_version(),Gtk.get_micro_version())"),
        "tk": probe(python, "-c", "import tkinter, PIL, PIL.ImageTk; print(tkinter.Tcl().eval('info patchlevel'),tkinter.TkVersion,PIL.__version__)"),
        "electron": probe(electron, "-p", "process.versions.electron", ELECTRON_RUN_AS_NODE="1"),
        "bun": probe("bun", "--version"),
    }


def target_tools(os_name):
    triple, subdir, header, virtual = TARGETS[os_name]
    machine = platform.machine().lower().replace("amd64", "x86_64").replace("arm64", "aarch64")
    native = platform.system() == {"linux": "Linux", "macos": "Darwin", "windows": "Windows"}[os_name] and triple.startswith(machine + "-")
    libdir = probe("rustc", "--print", "target-libdir", "--target", triple)
    std = bool(libdir and any(Path(libdir).glob("libstd-*.rlib")))
    blockers = []
    if not native:
        blockers.append("No matching native host in this run.")
    if not std:
        blockers.append("Target Rust standard library not found in the active toolchain.")
    headers = None
    if shutil.which("clang++"):
        check = subprocess.run(
            ["clang++", "--target=" + triple, "-std=c++20", "-fsyntax-only", "-x", "c++", "-"],
            input=f"#include <{header}>\n#include <thread>\n", text=True, capture_output=True, timeout=15,
        )
        headers = check.returncode == 0
    if headers is not True:
        blockers.append(f"Clang target header probe failed ({header}, thread)." if headers is False else "clang++ unavailable for header probe.")
    if os_name != "linux":
        blockers.append("Port Xlib/XTest input and capture, X11 launch flags and ELF packaging before replaying the harness.")
    if os_name == "windows":
        blockers.append("Replace POSIX PTYs and pipe select with a ConPTY and Windows I/O path.")
    return {"triple": triple, "native": native, "rust_std": std, "clang_headers": headers,
            "subdir": subdir, "virtual_packages": virtual, "blockers": blockers}


@cache
def fetch(url):
    with urlopen(url, timeout=20) as response:
        return response.read().decode()


@cache
def assets(url):
    if url == ELECTRON:
        return {name.lstrip("*"): digest for digest, name in map(str.split, fetch(url).splitlines())}
    return {item["name"]: item["digest"].removeprefix("sha256:") for item in json.loads(fetch(url))["assets"] if item.get("digest")}


def release(url, filename):
    return {"manifest": url, "file": filename, "sha256": assets(url).get(filename)}


def runtime(name, os_name):
    if name == "electron":
        arch = {"linux": "linux-x64", "macos": "darwin-arm64", "windows": "win32-x64"}[os_name]
        return release(ELECTRON, f"electron-v44.11.2-{arch}.zip")
    arch = {"linux": "x64_linux", "macos": "aarch64_mac", "windows": "x64_windows"}[os_name]
    ext = "zip" if os_name == "windows" else "tar.gz"
    return release(TEMURIN, f"OpenJDK21U-jdk_{arch}_hotspot_21.0.13.1_2.{ext}")


def skia(name, triple, version, features):
    repo, commit = SKIA[name]
    # Binary-cache keys for the two pinned bindings, default dynamic MSVC CRT.
    codecs = {"jpeg-decode": "jpegd", "jpeg-encode": "jpege", "webp-decode": "webpd", "webp-encode": "webpe"}
    flags = features - {"binary-cache", "embed-icudtl", "jpeg"}
    suffix = "-".join(sorted(codecs.get(f, f) for f in flags))
    url = f"https://api.github.com/repos/{repo}/releases/tags/{version}"
    return release(url, f"skia-binaries-{commit}-{triple}-{suffix}.tar.gz")


def summarize(rows, method, evidence):
    licenses = Counter(rows.values())
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"method": method, "count": len(rows), "evidence": sorted(evidence),
            "inventory_sha256": digest, "licenses": dict(sorted(licenses.items()))}


def cargo(name, manifest, os_name):
    triple = TARGETS[os_name][0]
    data = subprocess.check_output([
        "cargo", "tree", "--locked", "--target", triple, "--manifest-path", manifest,
        "--edges", "normal,build", "--prefix", "none", "--format", "{p}|{l}|{f}",
    ], text=True, env={**os.environ, "CARGO_CACHE_RUSTC_INFO": "0"})
    direct = tomllib.loads(manifest.read_text())["dependencies"]
    markers = set(MARKERS[os_name].split()) | {"accesskit_" + {"linux": "unix", "macos": "macos", "windows": "windows"}[os_name]}
    evidence = set()
    rows = {}
    bindings = None
    for line in data.splitlines()[1:]:  # Exclude the local experiment package and its absolute path.
        pkg, license_id, features = line.removesuffix(" (*)").split("|")
        dependency, version, *_ = pkg.split()
        entry = rows.setdefault(pkg, (license_id or "undeclared", set()))
        entry[1].update(f for f in features.split(",") if f)
        if dependency in direct or dependency in markers:
            evidence.add(f"{dependency} {version}")
        if dependency in ("skia-bindings", "freya-skia-bindings"):
            bindings = (version.removeprefix("v"), entry[1])
    inventory = {pkg + "|" + ",".join(sorted(features)): lic for pkg, (lic, features) in rows.items()}
    info = summarize(inventory, "cargo tree", evidence)
    if name in SKIA:
        info["archive"] = skia(name, triple, *bindings)
    return info, inventory


async def conda(name, os_name, gateway):
    _, subdir, _, requirements = TARGETS[os_name]
    virtual = [rattler.GenericVirtualPackage(rattler.PackageName(k), rattler.Version(v), rattler.BuildString("0"))
               for k, v in requirements.items()]
    records = await rattler.solve(
        ["conda-forge"], SPECS[name], gateway=gateway, platforms=[subdir, "noarch"],
        virtual_packages=virtual, exclude_newer=CUTOFF,
    )
    roots = {s.split("==")[0] for s in SPECS[name] if "==" in s}
    rows = {f"{r.subdir}/{r.file_name}#{r.sha256.hex()}": r.license or "undeclared" for r in records}
    return summarize(rows, "conda-forge", [r.file_name for r in records if r.name.normalized in roots]), rows


async def run(args):
    gateway = rattler.Gateway(max_concurrent_requests=12)
    result = {
        "scope": "Dependency and toolchain evidence only. No native builds, execution, signing or installation here. Host probes are separate from target resolution.",
        "methods": {
            "cargo tree": "Locked normal + build graph for the current manifest features, excluding the local root. Unique package IDs, including host build dependencies and proc macros. Not a linked runtime count.",
            "conda-forge": f"Independent metadata solves per client and target (py-rattler 0.30.2, cutoff {CUTOFF.isoformat()}). Counts include transitive packages. These are prospective environments, not the Linux lab installations or proof of usable plugins, SDKs or drivers.",
            "release": "Exact target archive with published SHA-256; counts one distribution, not its internals. Archive contents not downloaded or verified.",
            "licenses": "Upstream summaries plus package metadata, including alternatives and build tools. Not a license clearance or a redistribution inventory for binaries, assets or bundled code.",
            "native": "Matches host OS and CPU only. Rust std checks libstd in the active sysroot. Header probes use Clang syntax-only with default SDK search paths, not a link test. Null means not detected.",
        },
        "shared": {
            "isolated": "All isolated panes additionally require the Electron distribution listed for that target, its Chromium/Node notices, and the browser bundle built from wide/gents/bun.lock. The structured path does not add this guest runtime.",
            "gents": "https://github.com/gents-ai/gents/tree/58fa7f9204388a867f6fea529bbfd65c26542706",
            "notices": "Review Gents Apache-2.0 and third-party notices, plus DejaVu font permissions if bundled. Native accessibility, IME, DPI, GPU and recovery still need target runs.",
        },
        "tools": host_tools(args.python),
        "targets": {key: target_tools(key) for key in TARGETS},
        "clients": {},
    }
    inventory = {}
    catalog = json.loads((WIDE / "platforms.json").read_text())[:15]
    if {row["id"] for row in catalog} != NOTES.keys():
        raise ValueError("Review the changed candidate list before collecting")
    for row in catalog:
        name = row["id"]
        stack, packaging = NOTES[name]
        client = result["clients"][name] = {
            "name": "Qt Widgets" if name == "qt" else row["name"],
            "stack": stack, "packaging": packaging, "targets": {},
            "license": "LGPLv3, GPL or commercial (Qt Widgets)" if name == "qt" else row["license"],
            "reference": "https://doc.qt.io/qt-6/qtwidgets-index.html" if name == "qt" else row["urls"][0],
        }
        if name in SOURCES:
            source = MATRIX / SOURCES[name]
        else:
            base = (DESKTOP if name in ("rune", "gpui") else WIDE) / name
            source = base / "src/bin/desk.rs"
            manifest = base / "Cargo.toml"
            client["dependencies"] = tomllib.loads(manifest.read_text())["dependencies"]
            client["lock_sha256"] = hashlib.sha256((base / "Cargo.lock").read_bytes()).hexdigest()
        if not source.is_file():
            raise FileNotFoundError(source)
        client["source"] = source.relative_to(DESKTOP).as_posix()
        if name in SPECS:
            client["specs"] = SPECS[name]
        if name == "imgui":
            client["source_pin"] = "https://github.com/ocornut/imgui/tree/6d910d5487d11ca567b61c7824b0c78c569d62f0"
        for os_name in TARGETS:
            if name in SPECS:
                info, rows = await conda(name, os_name, gateway)
            elif name in ("swing", "electron"):
                asset = runtime(name, os_name)
                rows = {asset["file"] + "#" + asset["sha256"]: client["license"]} if asset["sha256"] else {}
                info = summarize(rows, "release", [asset["file"]])
                info["archive"] = asset
            else:
                info, rows = cargo(name, manifest, os_name)
            info["resolved"] = bool(rows) and ("archive" not in info or bool(info["archive"]["sha256"]))
            info["blockers"] = list(PORT_BLOCKERS.get((name, os_name), ()))
            if not info["resolved"]:
                info["blockers"].append("Expected release archive or digest missing; dependency path incomplete.")
            client["targets"][os_name] = info
            if args.inventory:
                inventory.setdefault(name, {})[os_name] = rows
    if args.inventory:
        args.inventory.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", default=sys._base_executable, help="Interpreter for local GTK/Tk import probes")
    parser.add_argument("--output", type=Path, default=HERE / "results.json")
    parser.add_argument("--inventory", type=Path)
    asyncio.run(run(parser.parse_args()))
