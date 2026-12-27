"""Measure real native transcript widgets on disposable hosted desktops, not a room bitmap."""

import json
import os
from pathlib import Path
import platform
import shutil
import subprocess as sp
import sys
import tempfile
from threading import Timer
from time import monotonic, sleep
import tomllib

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "surface"
sys.path.insert(0, str(HERE.parent / "native"))
from fit import COMPACT


def prepare(name, dest):
    # Fit the window to small hosted displays. The whole first editor, the
    # start of the peer transcript and the top of a guest must fit in the crop.
    shutil.copytree(SOURCE / name, dest)
    main = dest / ("main.cpp" if name == "qt" else "main.rs")
    text = main.read_text(encoding="utf-8")
    size = {
        "qt": "setFixedSize(1344, 900)",
        "egui": "with_inner_size([1344., 900.])",
        "gpui": "size(px(1344.), px(900.))",
    }[name]
    assert text.count(size) == 1
    changed = size.replace("1344", str(COMPACT[0])).replace("900", str(COMPACT[1]))
    main.write_text(text.replace(size, changed), encoding="utf-8")
    if name == "qt":
        main.rename(dest / "qt.cpp")


def set_font(name, src, result):
    if (
        name != "gpui"
        or result["system"] != "Darwin"
        or os.getenv("GENTRIX_MENLO") != "1"
    ):
        return
    # Change only the requested transcript font, not the chrome, glyphs,
    # row pitch, packet timing or acceptance thresholds.
    path = src / "layout.rs"
    source = path.read_text()
    old = 'font("Noto Sans Mono CJK SC")'
    assert source.count(old) == 1
    path.write_text(source.replace(old, 'font("Menlo")'))
    result["font"] = "Menlo"


def compile_window(name, root):
    from build import build, D, WIN, run

    src = root / "src"
    if name == "qt":
        return build(name, root)[0]
    manifest = (D / "wide" if name == "egui" else D) / name
    for f in ("Cargo.toml", "Cargo.lock"):
        shutil.copy2(manifest / f, root / f)
    if WIN:
        tools = sorted(
            (Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10/bin").glob(
                "*/x64/fxc.exe"
            )
        )
        if tools:
            os.environ["PATH"] = str(tools[-1].parent) + os.pathsep + os.environ["PATH"]
    flags = (
        ["--features", "eframe/accesskit,eframe/clipboard"]
        if name == "egui"
        else ["--locked"]
    )
    run(
        "cargo",
        "build",
        "--jobs",
        "3",
        *flags,
        cwd=root,
        env={**os.environ, "CARGO_INCREMENTAL": "0", "CARGO_PROFILE_DEV_DEBUG": "0"},
    )
    app = tomllib.loads((root / "Cargo.toml").read_text())["package"]["name"]
    assert (src / "main.rs").exists()
    return root / "target/debug" / (app + (".exe" if WIN else ""))


def project(root):
    exe = root / ("view.exe" if os.name == "nt" else "view")
    sp.run(
        ["rustc", "--edition", "2024", "-O", SOURCE / "viewport.rs", "-o", exe],
        check=True,
    )
    source = "load 0 20\n" + "".join(f"Ridgeline · {i}   café  界\n" for i in range(20))
    source += "load 1 1\nReady\npage 0 -1\npage 0 1\n"
    stream = sp.check_output([exe], input=source.encode(), timeout=5).splitlines(
        keepends=True
    )
    assert (
        len(stream) == 44
        and stream[1:11] == stream[34:44]
        and stream[23:33] != stream[1:11]
    )
    # The projection's tick changes red by only eight. That is smaller
    # than the capture tolerance, so give each revision a disjoint witness.
    packets = []
    for i, red in enumerate((48, 96, 160, 224)):
        start = i * 11
        header = stream[start].split(b" ", 5)
        header[2:5] = [str(red).encode(), b"164", b"112"]
        packets.append(b" ".join(header) + b"".join(stream[start + 1 : start + 11]))
    return packets


def scene(path):
    with Image.open(SOURCE / "images" / path) as im:
        return im.convert("RGB").crop((112, 408, 672, 856))


def sample(proc, out, result, views):
    from probe import windows, mac, MAC, observe

    capture, _ = (mac if MAC else windows)(proc.pid, out, result)

    def post(blob):
        proc.stdin.write(blob)
        proc.stdin.flush()

    def read(check):
        until = monotonic() + 10
        while monotonic() < until:
            if proc.poll() is not None:
                result["exit"] = proc.returncode
                raise ChildProcessError(proc.returncode)
            frame = capture()
            if frame is not None:
                w, h = result["window"]
                scale = max(1, round(frame.width / w))
                left = (frame.width - scale * COMPACT[0]) // 2
                bottom = frame.height - left
                image = frame.crop(
                    (
                        left,
                        bottom - scale * COMPACT[1],
                        left + scale * COMPACT[0],
                        bottom,
                    )
                ).resize(COMPACT, Image.Resampling.BOX)
                if check(image):
                    return image
            sleep(0.08)
        raise TimeoutError(result["phase"])

    def marked(packet):
        rgb = tuple(map(int, packet.split(b"\n", 1)[0].split()[2:5]))
        return lambda im: (
            max(abs(a - b) for a, b in zip(im.getpixel((628, 74)), rgb)) < 14
        )

    def delta(a, b, rect):
        return sum(
            ImageChops.difference(a.crop(rect), b.crop(rect))
            .convert("L")
            .histogram()[20:]
        )

    result["phase"] = "first"
    post(views[1] + views[0])
    before = read(marked(views[0]))
    result["access"] = observe(proc.pid)
    result["phase"] = "history"
    post(views[2])
    history = read(marked(views[2]))
    post(views[3])
    tail = read(marked(views[3]))
    text = (128, 100, 654, 300)
    result["ink"] = [
        sum(frame.crop(text).convert("L").histogram()[96:])
        for frame in (before, history, tail)
    ]
    result.update(
        scrolled=delta(before, history, text),
        restored=delta(before, tail, text),
        peer=delta(before, history, (690, 100, 890, 300)),
    )
    assert result["scrolled"] > 100 and result["restored"] < 20 and result["peer"] < 20
    result["phase"] = "guest"
    result["guest"] = []
    for path in ("qt-profiles.webp", "qt-workspace.webp", "qt-profiles.webp"):
        guest = scene(path)
        post(b"image 0\n" + guest.convert("RGBA").tobytes())
        target = guest.crop((0, 0, 560, 180))

        def matches(im):
            diff = ImageChops.difference(im.crop((112, 408, 672, 588)), target)
            return sum(diff.convert("L").histogram()[20:]) < 100

        image = read(matches)
        result["guest"].append(delta(image, tail, text))
    assert max(result["guest"]) < 20
    proc.stdin.close()
    assert proc.wait(timeout=12) == 0
    result["phase"] = "pass"


def main(name):
    if (
        not __debug__
        or name not in ("qt", "gpui", "egui")
        or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
        or sys.platform not in ("darwin", "win32")
    ):
        raise ValueError("hosted trial only")
    result = dict(
        client=name,
        system=platform.system(),
        arch=platform.machine(),
        phase="prepare",
        witness="disjoint",
    )
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = Path(folder)
            prepare(name, root / "src")
            set_font(name, root / "src", result)
            os.environ["GENTRIX_FITTED_HOSTS"] = str(root / "src")
            os.environ["GENTRIX_PAIRED_READBACK"] = "1"
            views = project(root)
            result["phase"] = "build"
            app = compile_window(name, root)
            result["exe_bytes"] = app.stat().st_size
            if name == "egui" and sys.platform == "win32":
                sp.run(
                    [
                        r"C:\msys64\usr\bin\bash.exe",
                        "-lc",
                        "pacman -Sy --noconfirm --needed mingw-w64-ucrt-x86_64-mesa",
                    ],
                    check=True,
                )
                bins = Path("C:/msys64/ucrt64/bin")
                for file in ("opengl32.dll", "libgallium_wgl.dll"):
                    shutil.copy2(bins / file, app.parent)
                # Resolve Mesa's transitive libraries from its own UCRT installation
                # before unrelated PATH entries. Only the test window needs that PATH.
                result["driver"] = "UCRT-first Mesa / llvmpipe"
            child_env = os.environ.copy()
            if "driver" in result:
                child_env.update(
                    PATH=str(bins) + os.pathsep + child_env["PATH"],
                    GALLIUM_DRIVER="llvmpipe",
                )
            errors = root / "errors.log"
            with (
                errors.open("wb") as log,
                sp.Popen(
                    [app],
                    cwd=root,
                    stdin=sp.PIPE,
                    stdout=sp.PIPE,
                    stderr=log,
                    env=child_env,
                ) as proc,
            ):
                guard = Timer(70, proc.kill)
                guard.start()
                try:
                    sample(proc, root, result, views)
                finally:
                    guard.cancel()
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
                    diagnostic = errors.read_text(
                        encoding="utf-8", errors="replace"
                    ).lower()
                    result["diagnosis"] = [
                        key
                        for key in (
                            "glutin",
                            "wgl",
                            "opengl",
                            "pixel format",
                            "accesskit",
                            "no available",
                            "unsupported",
                            "panicked",
                            "os error",
                            "adapter",
                            "permission",
                            "assertion",
                            "surface input",
                            "font",
                            "cjk fallback",
                            "winit",
                            "error:",
                        )
                        if key in diagnostic
                    ]
                    if result["phase"] != "pass":
                        print(diagnostic, file=sys.stderr)
    finally:
        print(
            "::notice title=Gentrix window::"
            + json.dumps(result, separators=(",", ":")),
            flush=True,
        )


if __name__ == "__main__":
    main(sys.argv[1])
