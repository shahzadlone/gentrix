"""Is a running Rust owner sufficient when the controller stops reading?"""

import argparse
import fcntl
import json
import os
import sys
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

COUNT = 8192


def produce():
    with open("progress", "ab", buffering=0) as progress:
        for i in range(COUNT):
            print(f"ridge {i + 1:06} " + "x" * 84, flush=True)
            progress.write(b".")
    print("pressure finished", flush=True)


def measure(owner, root, paused):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "integrated"))
    from run import launch, send, stop, wait_for

    root.mkdir()
    (root / "pressure.py").symlink_to(Path(__file__).resolve())
    progress = root / "progress"
    output = {"grids": 0}

    def drain():
        for line in proc.stdout:
            fields = line.split()
            if fields[:2] == ["grid", "1"]:
                output["grids"] += 1
                if "pressure finished" in bytes.fromhex(fields[4]).decode():
                    output["finished_ms"] = round((monotonic() - start) * 1000, 2)

    with (root / "private.log").open("w") as log:
        env = {"PATH": "/usr/bin:/bin"}
        if "LD_LIBRARY_PATH" in os.environ:
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
        proc = launch([str(owner)], root, env, log)
        reader = Thread(target=drain)
        output["pipe_bytes"] = fcntl.fcntl(proc.stdout, fcntl.F_GETPIPE_SZ)
        start = monotonic()
        try:
            if not paused:
                reader.start()
            send(proc, "1 " + b"python3 -B pressure.py --producer\r".hex())
            wait_for(
                lambda: progress.exists() or proc.poll() is not None,
                "pressure producer",
            )
            if proc.poll() is not None:
                raise RuntimeError(f"owner startup exit {proc.returncode}")
            output["samples"] = []
            for _ in range(4):
                sleep(0.1)
                output["samples"].append(
                    [round((monotonic() - start) * 1000, 2), progress.stat().st_size]
                )
            if paused:
                reader.start()
            wait_for(lambda: "finished_ms" in output, "pressure terminal marker")
            output["written"] = progress.stat().st_size
        finally:
            if reader.ident is None:
                reader.start()
            stop(proc)
            reader.join(timeout=2)
            proc.stdout.close()
    return output


if __name__ == "__main__":
    if sys.argv[1:] == ["--producer"]:
        produce()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("owner", type=Path)
        parser.add_argument("output", type=Path)
        args = parser.parse_args()
        os.umask(0o077)
        args.output.mkdir()
        result = {
            name: measure(args.owner.resolve(), args.output / name, name == "paused")
            for name in ("drained", "paused")
        }
        (args.output / "results.json").write_text(json.dumps(result, indent=2) + "\n")
        print(result)
