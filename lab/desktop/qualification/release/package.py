"""Measure one relocated, split archive installation at a time, without downloading dependencies."""

import json
import os
import re
import shutil
import socket
import subprocess as sp
import sys
from pathlib import Path

desktop, here, ghost, qt, electron, rune, sidecar, cef = map(Path, sys.argv[1:])
integrated = desktop / "integrated"
gpui_result = os.environ.get("GPUI_RESULT")
root = Path.cwd()
installed = root / "relocated"
assert [name for _, name in socket.if_nameindex()] == ["lo"] and os.getuid() != 0
assert not int(re.search(r"CapEff:\s*(\w+)", Path("/proc/self/status").read_text())[1], 16)


def output(*args):
    return sp.check_output(args, text=True).strip()


def verify(name, signature):
    return sp.run(
        [
            "openssl",
            "dgst",
            "-sha256",
            "-verify",
            "public.pem",
            "-signature",
            f"{signature}.sig",
            f"{name}.tar.zst",
        ],
        check=False,
        capture_output=True,
    ).returncode


def pack(name):
    folder = Path(name)
    files = [p for p in folder.rglob("*") if p.is_file()]
    assert all(not p.is_symlink() and not p.stat().st_mode & 0o6000 for p in files)
    archive = f"{name}.tar.zst"
    sp.run(
        [
            "tar",
            "--sort=name",
            "--mtime=@0",
            "--numeric-owner",
            "--owner=0",
            "--group=0",
            "-I",
            "zstd -q -6 --single-thread",
            "-cf",
            archive,
            name,
        ],
        check=True,
    )
    sp.run(["openssl", "dgst", "-sha256", "-sign", "local.pem", "-out", f"{name}.sig", archive], check=True)
    assert verify(name, name) == 0
    stats = {
        "files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
        "zstd": Path(archive).stat().st_size,
        "signature": Path(f"{name}.sig").stat().st_size,
    }
    shutil.rmtree(folder)
    sp.run(["tar", "-xf", archive, "-C", installed], check=True)
    return stats


def stage_engine(route):
    target = Path("engine")
    if route == "electron":
        shutil.copytree(electron.parent, target)
    elif route == "qt-private":
        target.mkdir()
        for lib in ["Core", "Quick", "QuickDelegatesQml"]:
            shutil.copy(Path("/usr/lib") / f"libQt6WebEngine{lib}.so.6", target)
        shutil.copy("/usr/lib/qt6/QtWebEngineProcess", target)
        shutil.copytree("/usr/lib/qt6/qml/QtWebEngine", target / "qml/QtWebEngine")
        shutil.copytree("/usr/share/qt6/translations/qtwebengine_locales", target / "locales")
        res = target / "resources"
        res.mkdir()
        for file in Path("/usr/share/qt6/resources").glob("qtwebengine*.pak"):
            shutil.copy(file, res)
        shutil.copy("/usr/share/qt6/resources/v8_context_snapshot.bin", res)
    elif route in ("rune", "gpui"):
        shutil.copytree(cef / "Resources", target)
        for file in (cef / "Release").iterdir():
            if file.name == "libcef.so":
                sp.run(["strip", "--strip-unneeded", "-o", target / file.name, file], check=True)
            else:
                shutil.copy(file, target)
        for file in ("LICENSE.txt", "CREDITS.html"):
            shutil.copy(cef / file, target)
        shutil.copy(sidecar, target / "cef-host")
    else:
        return None
    return pack("engine")


def stage_client(route):
    app = Path("app")
    script = app / "lab/desktop/integrated"
    script.mkdir(parents=True)
    for file in ["guest.html", "run.py"]:
        shutil.copy(integrated / file, script)
    if route == "electron":
        shutil.copytree(integrated / "electron", script / "electron")
        (app / "design/marks").mkdir(parents=True)
        shutil.copy(desktop.parents[1] / "design/marks/weave.svg", app / "design/marks")
    elif route == "gpui":
        shutil.copy(os.environ["TRIAL_GPUI"], app / "client")
        shutil.copytree("notices", app / "notices")
    else:
        shutil.copy(rune if route == "rune" else qt, app / "client")
    return pack("app")


def dependencies(route):
    # Count the transitive loader closure, not development packages or disk usage of entire distros.
    targets = ["A/owner", "engine/electron" if route == "electron" else "app/client"]
    if route in ("rune", "gpui"):
        targets.append("engine/cef-host")
    env = dict(os.environ, LD_LIBRARY_PATH=f"{installed}/common:{installed}/engine")
    external = {}
    for exe in targets:
        text = sp.check_output(["ldd", installed / exe], env=env, text=True)
        assert "not found" not in text
        for path in re.findall(r"\s(/\S+) \(0x", text):
            lib = Path(path).resolve()
            if not lib.is_relative_to(installed):
                external[lib.name] = lib.stat().st_size
    return dict(sorted(external.items()))


installed.mkdir()
sp.run(
    ["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", "local.pem"],
    check=True,
)
sp.run(["openssl", "pkey", "-in", "local.pem", "-pubout", "-out", "public.pem"], check=True)
Path("common").mkdir()
for lib in ["libghostty-vt.so.1", "libsimdutf.so.37"]:
    shutil.copy(ghost / "lib" / lib, "common")
for component in ("libghostty-vt", "simdutf"):
    shutil.copytree(ghost / "share/licenses" / component, Path("common/licenses") / component)
result = {
    "components": {key: pack(key) for key in ("common", "A", "B")},
    "wrong_owner_signature_rejected": verify("B", "A") == 1,
    "network": "loopback only",
    "effective_capabilities": 0,
    "qt_packages": output("pacman", "-Q", "qt6-base", "qt6-declarative", "qt6-webengine").splitlines(),
    "qt_chromium_and_security_patch": output("./versions").split(),
    "electron": None if gpui_result else (electron.parent / "version").read_text().strip(),
    "cef": re.search(r"CEF Version:\s+(\S+)", (cef / "README.txt").read_text())[1],
    "libcef_original": (cef / "Release/libcef.so").stat().st_size,
    "routes": {},
}
if gpui_result:
    result["cargo"] = json.loads(Path("notices/inventory.json").read_text())
for route in (("gpui",) if gpui_result else ("qt", "qt-private", "electron", "rune")):
    print("Staging", route, flush=True)
    entry = result["routes"][route] = {
        "app": stage_client(route),
        "engine": stage_engine(route),
        "external_elf_bytes": dependencies(route),
    }
    if route in ("rune", "gpui"):
        result["libcef_stripped"] = (installed / "engine/libcef.so").stat().st_size
    entry["launches"] = json.loads(output("python3", here / "launch.py", installed, route))
    print(route, entry["launches"], flush=True)
    for section in ["app", "engine"]:
        if (installed / section).exists():
            shutil.rmtree(installed / section)
            Path(f"{section}.tar.zst").unlink()
destination = Path(gpui_result) if gpui_result else here / "results.json"
with destination.open("x" if gpui_result else "w") as out:
    print(json.dumps(result, indent=2), file=out)
