"""Build and probe each adapter on the current physical Windows x64 or macOS arm64 host.

Use a local, unlocked, disposable graphical session only, with build caches and
SKIA archives pre-provisioned. No installs, input injection, account operations,
signing or uploads. Preserve the private logs locally; share results.json only.
See effects/platforms/{stage,smoke}.py --help for the runtime prerequisites.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[2]
PLATFORMS = DESKTOP / "effects/platforms"
sys.path.insert(0, str(DESKTOP / "matrix"))
from package import CLIENTS


def inventory():
    return {
        "system": platform.system(),
        "machine": platform.machine(),
        "tools": {
            name: bool(shutil.which(name))
            for name in (
                "cl",
                "link.exe",
                "fxc.exe",
                "xcrun",
                "sw_vers",
                "wine",
                "wine64",
                "qemu-system-x86_64",
                "virsh",
                "VBoxManage",
                "vmrun",
            )
        },
    }


def require_console(parser):
    if any(
        os.environ.get(key) for key in ("CI", "SSH_CONNECTION", "SSH_TTY", "RUNNER_OS")
    ):
        parser.error("Use a dedicated local console, not CI or a remote login")
    machine = platform.machine().lower()
    if sys.platform == "win32" and machine in ("amd64", "x86_64"):
        import ctypes as c

        user, kernel = c.windll.user32, c.windll.kernel32
        if hasattr(c.windll.ntdll, "wine_get_version") or user.GetSystemMetrics(0x1000):
            parser.error("Wine and remote desktops are not native local consoles")
        process, native = c.c_ushort(), c.c_ushort()
        kernel.GetCurrentProcess.restype = c.c_void_p
        if not kernel.IsWow64Process2(
            c.c_void_p(kernel.GetCurrentProcess()), c.byref(process), c.byref(native)
        ):
            parser.error("Unable to identify host CPU")
        if process.value or native.value != 0x8664:
            parser.error("Use native x64 Windows and Python")
        if (
            not user.GetForegroundWindow()
            or c.windll.shcore.GetScaleFactorForDevice(0) != 100
        ):
            parser.error("Unlock the desktop and use 100% scaling")
        size = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
    elif sys.platform == "darwin" and machine == "arm64":
        import Quartz as q

        session = q.CGSessionCopyCurrentDictionary()
        if (
            not session
            or not session.get(q.kCGSessionOnConsoleKey)
            or session.get("CGSSessionScreenIsLocked")
        ):
            parser.error("Use an unlocked Aqua console")
        if not q.CGPreflightScreenCaptureAccess():
            parser.error("Requires pre-authorized Screen Recording on the isolated Mac")
        bounds = q.CGDisplayBounds(q.CGMainDisplayID())
        size = bounds.size.width, bounds.size.height
    else:
        parser.error(
            "Native Windows x64 or Apple silicon Python required; use run.sh on Linux"
        )
    if size[0] < 1344 or size[1] < 900:
        parser.error("Need 1344 × 900 usable logical pixels")


def trial(name, args):
    work = args.out / name
    work.mkdir()
    root, raw = work / "stage", work / "smoke.json"
    if name in ("freya", "vizia") and not os.getenv(
        name.upper() + "_SKIA", ""
    ).startswith("file:"):
        return {"status": "requires local " + name.upper() + "_SKIA file URI"}
    if name == "electron" and not Path(os.getenv("TRIAL_ELECTRON", "")).is_file():
        return {"status": "requires TRIAL_ELECTRON executable"}
    if name == "imgui" and not (args.fonts and os.getenv("IMGUI_ROOT")):
        return {"status": "requires IMGUI_ROOT and --fonts"}
    probe = [
        sys.executable,
        "-B",
        PLATFORMS / "smoke.py",
        root,
        raw,
        "--isolated-desktop",
        "--clients",
        name,
    ]
    if name == "imgui":
        probe.extend(["--fonts", *args.fonts])
    with (work / "local.log").open("xb") as log:

        def execute(argv):
            return subprocess.run(
                argv,
                cwd=work,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                check=False,
            ).returncode

        code = execute(
            [sys.executable, "-B", PLATFORMS / "stage.py", root, "--clients", name]
        )
        if code:
            return {"status": "stage failed", "code": code}
        code = execute(probe)
    if not raw.is_file() or not raw.stat().st_size:
        return {"status": "probe failed", "code": code}
    observation = json.loads(raw.read_text(encoding="utf-8"))
    if (observation["system"], observation["machine"]) != (
        platform.system(),
        platform.machine(),
    ):
        return {"status": "runtime identity mismatch"}
    item = observation["clients"][name]
    # Do not propagate exception strings: they can contain local paths and arguments.
    return {
        "status": "passed" if not code and item["passed"] else "display or exit failed",
        "visible": item["visible"],
        "exit": item.get("exit"),
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "out", type=Path, nargs="?", help="new private output outside the repository"
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="only print local host and tool availability",
    )
    parser.add_argument("--isolated-desktop", action="store_true")
    parser.add_argument("--clients", nargs="+", choices=CLIENTS, default=CLIENTS)
    parser.add_argument("--fonts", nargs=3, type=lambda p: Path(p).resolve(strict=True))
    args = parser.parse_args()
    if args.inspect:
        print(json.dumps(inventory(), indent=2))
        return 0
    if not args.isolated_desktop or not args.out:
        parser.error("Provide a new output directory and --isolated-desktop")
    require_console(parser)
    args.out = args.out.resolve()
    if args.out.is_relative_to(DESKTOP.parents[1]):
        parser.error("Use private external storage")
    args.out.mkdir(mode=0o700)
    os.environ.update(CARGO_NET_OFFLINE="true", PYTHONDONTWRITEBYTECODE="1")
    results = {**inventory(), "clients": {}}
    for name in dict.fromkeys(args.clients):
        print(name, "— keep the test window in front; focus if necessary.", flush=True)
        try:
            item = trial(name, args)
        except (OSError, json.JSONDecodeError) as exc:
            item = {"status": type(exc).__name__}
        results["clients"][name] = item
        print(item, flush=True)
        temp = args.out / "progress.json"
        temp.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        temp.replace(args.out / "results.json")
    return int(any(row["status"] != "passed" for row in results["clients"].values()))


if __name__ == "__main__":
    sys.exit(main())
