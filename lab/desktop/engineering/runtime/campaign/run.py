"""Run the decision matrix. No previous results, desktop sessions or phones are used."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
from select import select
import signal
import socket
import subprocess as sp
import sys
from time import monotonic

R = Path(__file__).resolve().parent.parent
# Independent failures should not hide evidence from other questions. Keep
# hardware timings free from model startup and the two inference servers.
WAVES = (
    ("returning", "allocation", "checkpoint", "demand", "bay"),
    ("roaming", "field", "cold"),
    ("guests", "before"),
    ("after", "pending"),
    ("both",),  # includes recovery and audit in two Linux VMs
    ("journey",),
    ("android",),
    ("conversation",),
    ("dispatch",),
    ("pressure",),
    ("scale",),
    ("fixed",),
    ("visible",),
)


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def stop(p):
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGTERM)
        try:
            p.wait(6)
        except sp.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait(6)


def run(args, log, env=None):
    proc = sp.Popen(
        args,
        env=env,
        stdout=log,
        stderr=sp.STDOUT,
        stdin=sp.DEVNULL,
        start_new_session=True,
    )
    try:
        if proc.wait(200):
            raise RuntimeError(f"exit {proc.returncode}")
    finally:
        stop(proc)


def android(kit, folder, log):
    if (kit / "monitor").exists() or (kit / "adb.sock").exists():
        raise ValueError("use a fresh disposable Android kit")
    env = dict(
        os.environ,
        V=str(kit),
        PYTHONPATH=os.environ["GHOSTTY_PREFIX"] + "/lib/python3.14/site-packages",
    )
    vm = sp.Popen(
        ["bash", R.parent / "continuity/phone/android.sh"],
        env=env,
        stdin=sp.DEVNULL,
        stdout=sp.PIPE,
        stderr=log,
        start_new_session=True,
    )
    try:
        deadline = monotonic() + 110
        banner = b""
        while b"Android seat ready\n" not in banner:
            if not select([vm.stdout], [], [], max(0, deadline - monotonic()))[0]:
                raise TimeoutError("VM startup")
            part = os.read(vm.stdout.fileno(), 4096)
            if not part:
                raise RuntimeError("VM stopped during startup")
            log.write(part)
            banner += part
        try:
            run([env["PHONE_PYTHON"], "-B", R / "roaming/android.py", folder], log, env)
        finally:
            with socket.socket(socket.AF_UNIX) as monitor:
                monitor.settimeout(3)
                monitor.connect(str(kit / "monitor"))
                monitor.sendall(b"quit\n")
            vm.wait(15)
    finally:
        stop(vm)


def execute(name, options):
    folder = options.out / name
    if (
        name == "android"
        and not options.android_kit
        or name == "bay"
        and not options.bay
    ):
        return "prerequisite missing"
    with (options.out / (name + ".log")).open("wb", buffering=0) as log:
        try:
            if name == "android":
                android(options.android_kit, folder, log)
            elif name == "bay":
                run(
                    [sys.executable, "-B", R / "bay/trial.py", folder, options.bay], log
                )
            elif name in ("field", "roaming"):
                run(["bash", R / name / "run.sh", folder], log)
            else:
                run(
                    [
                        "bash",
                        R / "run.sh",
                        options.stage,
                        os.environ["GENTS"],
                        os.environ["LLAMA_ARCHIVE"],
                        os.environ["GGUF"],
                        folder,
                        name,
                    ],
                    log,
                )
                folder = folder / name
            if not json.loads((folder / "results.json").read_bytes()):
                raise ValueError("empty evidence")
            if name == "both" and not json.loads(
                (folder.parent / "agentboot/results.json").read_bytes()
            ):
                raise ValueError("no agent reboot evidence")
        except (OSError, ValueError, RuntimeError, KeyError, sp.TimeoutExpired) as e:
            log.write(str(e).encode())
            return "failed"
    return "passed"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", type=Path, help="private runtime and guest builds")
    cli.add_argument("out", type=Path, help="new private directory outside checkout")
    cli.add_argument(
        "--bay",
        type=Path,
        help="pinned installed preview, private trial registries only",
    )
    cli.add_argument(
        "--android-kit", type=Path, help="fresh uninstalled x86 VM kit, never a phone"
    )
    cli.add_argument(
        "--repair",
        action="store_true",
        help="rerun only unsuccessful lanes, preserving prior logs and outputs",
    )
    args = cli.parse_args()
    if not __debug__ or os.getuid() == 0:
        cli.error("use an unprivileged Linux account, with assertions")
    args.stage = args.stage.resolve()
    args.out = args.out.resolve()
    if args.out.is_relative_to(R.parents[3]):
        cli.error("keep scratch outside the checkout")
    os.umask(0o077)
    if not args.repair:
        args.out.mkdir()
    manifest = dict(
        kernel=platform.release(),
        architecture=platform.machine(),
        python=platform.python_version(),
        binaries={
            p: digest(args.stage / p)
            for p in (
                "window",
                "guests-window",
                "runtime",
                "gateway",
                "decision-owner",
                "owner-candidate",
                "lib/libghostty-vt.so.1",
                "lib/libdefra_ffi.so",
            )
        },
        waves=WAVES,
        results={},
    )
    if args.repair:
        old = json.loads((args.out / "manifest.json").read_bytes())
        if any(
            old[k] != v for k, v in manifest.items() if k not in ("results", "waves")
        ) or old["waves"] != list(map(list, WAVES)):
            cli.error("run a new campaign when binaries, platform or matrix change")
        manifest = old
        retry = [
            name
            for wave in WAVES
            for name in wave
            if old["results"].get(name) != "passed"
        ]
        if not retry:
            cli.error("no incomplete lanes")
        attempts = manifest.setdefault("attempts", [])
        saved = args.out / f"attempt-{len(attempts) + 1}"
        saved.mkdir()
        for name in retry:
            for path in (args.out / name, args.out / (name + ".log")):
                if path.exists():
                    path.rename(saved / path.name)
        attempts.append(
            {name: old["results"].pop(name, "not finished") for name in retry}
        )
    with ThreadPoolExecutor(max_workers=5) as pool:
        for wave in WAVES:
            wave = [n for n in wave if n not in manifest["results"]]
            if not wave:
                continue
            print("Starting: " + ", ".join(wave), flush=True)
            for name, status in zip(
                wave, pool.map(lambda n: execute(n, args), wave), strict=True
            ):
                manifest["results"][name] = status
                print(f"{name}: {status}", flush=True)
                (args.out / "manifest.json").write_text(
                    json.dumps(manifest, indent=2) + "\n"
                )
    if any(v != "passed" for v in manifest["results"].values()):
        raise SystemExit(
            "Incomplete campaign; inspect named private logs. No automatic resubmission."
        )


if __name__ == "__main__":
    main()
