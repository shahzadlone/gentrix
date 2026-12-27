"""Build local tar.zst layers and count unique host files, never raw /proc paths in results."""

from functools import lru_cache
import json
import os
from pathlib import Path
import platform
import re
from shutil import copy2
import subprocess as sp
import tarfile

CLEAN = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "HOME": os.environ["HOME"]}
QT_PLUGINS = Path("/usr/lib/qt6/plugins")
PLUGIN_GROUPS = ("platforms", "platforminputcontexts", "platformthemes", "xcbglintegrations")
QT_X11 = (
    "platforms/libqxcb.so",
    "platforminputcontexts/libcomposeplatforminputcontextplugin.so",
    "platforminputcontexts/libibusplatforminputcontextplugin.so",
    "xcbglintegrations/libqxcb-glx-integration.so",
    "xcbglintegrations/libqxcb-egl-integration.so",
)


def clean(*args):
    return sp.check_output(args, env=CLEAN, text=True).strip()


def tree(root):
    return {str(p.relative_to(root)): p for p in root.rglob("*") if p.is_file()}


def archive(files, dest):
    """Count logical bytes and a real transferable archive of the entire layer."""
    total = 0
    with sp.Popen(["zstd", "-q", "-3", "-T1", "-o", dest], stdin=sp.PIPE) as z:
        with z.stdin, tarfile.open(mode="w|", fileobj=z.stdin, dereference=True) as tar:
            for name, path in sorted(files.items()):
                info = tar.gettarinfo(str(path), name)
                info.uid = info.gid = info.mtime = 0
                info.uname = info.gname = ""
                with path.open("rb") as f:
                    tar.addfile(info, f)
                total += info.size
        if z.wait():
            raise RuntimeError("zstd failed")
    return dict(files=len(files), bytes=total, zst=dest.stat().st_size)


def package(src, dest, archive_path):
    counts = archive(tree(src), archive_path)
    dest.mkdir(parents=True)
    sp.run(["bsdtar", "-xf", archive_path, "-C", dest], check=True)
    assert counts["bytes"] == sum(p.stat().st_size for p in tree(dest).values())
    return counts


@lru_cache(None)
def linked(exe):
    output = clean("ldd", exe)
    assert "not found" not in output, output
    resolved = (line.split(" => ")[-1].split(" (0x")[0].strip() for line in output.splitlines())
    libs = {Path(p).resolve(strict=True) for p in resolved if p.startswith("/")}
    assert libs, exe.name
    return libs


def closure(paths):
    return set().union(*(linked(p) for p in paths))


def mapped(pid):
    paths = set()
    for line in Path(f"/proc/{pid}/maps").read_text().splitlines():
        parts = line.split(None, 5)
        # Some ELF dependencies, notably ICU's data library, have no executable segment.
        if len(parts) == 6 and parts[5].startswith("/"):
            p = Path(parts[5])
            if p not in paths and re.search(r"\.so(?:\.[0-9][\w.-]*)?$", p.name):
                paths.add(p.resolve(strict=True))
    return paths


def common(out, base, keeper):
    src = out / "stage-common"
    (src / "lib").mkdir(parents=True)
    copy2(base / "view", src)
    target = src / "keeper"
    copy2(keeper, target)
    deps = linked(keeper)
    for stem in ("libghostty-vt", "libsimdutf"):
        (lib,) = [p for p in deps if p.name.startswith(stem + ".so.")]
        soname = sp.check_output(["patchelf", "--print-soname", lib], text=True).strip()
        copy2(lib, src / "lib" / soname)
    # Replace the lab's absolute RPATH, including transitive lookup for simdutf.
    sp.run(["patchelf", "--force-rpath", "--set-rpath", "$ORIGIN/lib", target], check=True)
    return src


def bundle_qt(out, desk):
    src = out / "stage-qt"
    for item in QT_X11:
        target = src / "lib/qt6/plugins" / item
        target.parent.mkdir(parents=True, exist_ok=True)
        copy2(QT_PLUGINS / item, target)
    for p in closure([desk, *(QT_PLUGINS / item for item in QT_X11)]):
        if p.name.startswith("libQt6"):
            copy2(p, src / "lib" / (p.name.split(".so.")[0] + ".so.6"))
    return src


def release(out, build, name, version):
    src = out / f"stage-{name}-{version}"
    src.mkdir()
    copy2(build / name / "desk", src)
    (src / "protocol").write_text("join-v1\n")
    if name == "qt":
        sp.run(["patchelf", "--set-rpath", "$ORIGIN/../../qt/lib", src / "desk"], check=True)
        (src / "qt.conf").write_text("[Paths]\nPrefix=../../qt\nPlugins=lib/qt6/plugins\n")
    return src


def driver_fixture(out):
    directory = out / "graphics"
    directory.mkdir()
    data = json.loads(Path(os.environ["HISTORY_LAVAPIPE"]).read_text())
    driver = Path(data["ICD"]["library_path"])
    target = directory / driver.name
    copy2(driver, target)
    data["ICD"]["library_path"] = str(target)
    icd = directory / "lvp.json"
    icd.write_text(json.dumps(data))
    return icd


def host_layer(out, label, paths):
    files = {}
    for lib in paths:
        if lib.is_relative_to("/usr"):
            name = str(lib.relative_to("/"))
        else:
            # A software Vulkan ICD supplied for the private test display only.
            assert lib.parent == out / "graphics", lib.name
            name = "graphics/" + lib.name
        files[name] = lib
    result = archive(files, out / (label + ".tar.zst"))
    result["inventory"] = sorted(p.name for p in paths)
    return result


def externals(out):
    electron = Path(os.environ["TRIAL_ELECTRON"]).resolve()
    runtime = electron.parent
    add_on = archive(tree(runtime), out / "electron.tar.zst")
    add_on["version"] = (runtime / "version").read_text().strip()
    # Include executables' transitive dependencies, not optional shims or browser dlopen traffic.
    libs = closure([electron, runtime / "chrome_crashpad_handler", runtime / "chrome-sandbox"])
    external = {p for p in libs if not p.is_relative_to(runtime)}
    faces = ["Noto Sans", "Noto Sans:style=Bold", "Noto Sans Mono", "Noto Sans Mono:style=Bold"]
    latin = {Path(clean("fc-match", face, "-f", "%{file}")) for face in faces}
    cjk = Path(clean("fc-match", "Noto Sans Mono CJK SC:charset=4e2d", "-f", "%{file}"))
    assert "CJK" in cjk.name and len(latin) == 4
    return dict(
        electron=add_on,
        electron_linked=host_layer(out, "electron-linked", external),
        latin=host_layer(out, "latin", latin),
        cjk=host_layer(out, "cjk", {cjk}),
        platform_inventory={
            group: sorted(p.name for p in (QT_PLUGINS / group).glob("*.so"))
            for group in PLUGIN_GROUPS
        },
        qt_version=clean("pkg-config", "--modversion", "Qt6Widgets"),
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        system=os.uname().machine,
        distro=platform.freedesktop_os_release()["NAME"],
    ), external


def dependencies(out, name, prefix, observations, electron):
    shared = prefix / "common"
    bash = Path("/bin/bash").resolve()
    common_deps = closure([shared / "keeper", shared / "view", bash]) | {bash}
    common_deps = {p for p in common_deps | observations["core"] if not p.is_relative_to(shared)}
    targets = [prefix / "releases/1/desk"]
    tools = {Path("/usr/bin/fc-match")} if name == "egui" else set()
    qt = prefix / "qt"
    if name == "qt":
        targets.extend(qt / "lib/qt6/plugins" / item for item in QT_X11)
    libs = (closure(targets + list(tools)) | tools) - common_deps
    ui_deps = {p for p in libs if not p.is_relative_to(qt)}
    loaded = observations["desk"]
    extra = {p for p in loaded - common_deps - libs if not p.is_relative_to(qt)}
    if name == "qt":
        assert all(p.is_relative_to(qt) for p in loaded if p.name.startswith("libQt6"))
        assert qt / "lib/qt6/plugins/platforms/libqxcb.so" in loaded
        assert not any(p.name.startswith("libQt6") for p in ui_deps)
    browser = electron - common_deps - ui_deps - extra
    return dict(
        common_deps=host_layer(out, name + "-shared", common_deps),
        ui_deps=host_layer(out, name + "-linked", ui_deps),
        runtime_deps=host_layer(out, name + "-loaded", extra),
        browser_deps=host_layer(out, name + "-browser", browser),
        mapped=sorted(p.name for p in loaded),
    )
