"""CPU and memory observations on an isolated desk with two cooperating pages."""

import argparse
import json
import os
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path
from subprocess import SubprocessError
from time import monotonic, sleep

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from composition.live.probe import (
    CLIENTS,
    Host,
    Live,
    Surface,
    Workspace,
    command,
    ms,
    process,
    workspace,
)
from measure import cpu_sample
from trial import resources


def measure(live, row, condition):
    pids = [live.desk.host.proc.pid, live.renderer.pid]
    # Let the previous state's already in-flight paints drain before sampling.
    sleep(0.15)
    before = live.pull("state")
    cpu = [cpu_sample(pid) for pid in pids]
    start = monotonic()
    if condition == "stream":
        while monotonic() - start < 1:
            live.pull()
    else:
        sleep(1)
    elapsed = monotonic() - start
    after_cpu = [cpu_sample(pid) for pid in pids]
    after = live.pull("state")
    amounts = []
    for initial, final in zip(cpu, after_cpu, strict=True):
        shared = initial.keys() & final.keys()
        ticks = sum(final[k] - initial[k] for k in shared)
        amounts.append(
            None
            if initial.keys() != final.keys()
            else round(100 * ticks / os.sysconf("SC_CLK_TCK") / elapsed, 2)
        )
    sample = {
        "elapsed_ms": round(elapsed * 1000, 2),
        "cpu": amounts,
        "memory": [resources(pid) for pid in pids],
    }
    for k in ["count", "paints"]:
        sample[k] = [b[k] - a[k] for a, b in zip(before, after, strict=True)]
    row[condition] = sample
    if condition != "stream":
        assert all(not s["painting"] and not s["draft"] for s in before + after)
        assert live.visible()
    if condition == "suspended":
        assert sample["count"] == [0, 0]


def trial(args, screen, jobs, row, log):
    with process(command(row["client"], args.release), log) as native:
        host = Host(screen, native)
        desk = Workspace(host, jobs, None)
        desk.draw()
        row["stage"] = "open"
        with process(
            [
                os.environ["TRIAL_ELECTRON"],
                "--ozone-platform=x11",
                str(HERE.parent / "composition/live/live.cjs"),
            ],
            log,
        ) as renderer:
            live = Live(desk, renderer, row, args.out)
            live.pull("open")
            live.ready()
            live.verify("open")
            row["stage"] = "park"
            old = live.pixels.copy()
            host.press("F8")
            desk.parked = True
            live.absent = {0, 1}
            live.invalidate((0, 1))
            live.pull("park")
            host.press("z")
            measure(live, row, "hidden")
            live.pull("suspend")
            measure(live, row, "suspended")
            row["stage"] = "resume"
            start = monotonic()
            host.press("F8")
            desk.parked = False
            live.absent.clear()
            live.replay(old)
            live.pull("recover")
            row["resume_ms"] = ms(start)
            live.ready()
            live.verify("resumed")
            row["stage"] = "stream"
            measure(live, row, "stream")
            live.type("a")
            assert [s["draft"] for s in live.ready()] == ["a", ""]
            row["stage"] = "exit"
    row["stage"] = "pass"


def run(args):
    screen = Surface()
    result = {
        "seat": os.environ["GENTRIX_BACKEND"],
        "ticks": os.sysconf("SC_CLK_TCK"),
        "clients": [],
    }
    with ExitStack() as stack:
        stack.callback(screen.conn.close)
        log = stack.enter_context((args.out / "private.log").open("w"))
        jobs = [stack.enter_context(workspace(None, log)) for _ in range(4)]
        for client in args.clients or CLIENTS:
            row = {"client": client, "stage": "start"}
            result["clients"].append(row)
            try:
                trial(args, screen, jobs, row, log)
            except (
                AssertionError,
                RuntimeError,
                OSError,
                ValueError,
                SubprocessError,
            ) as err:
                row["error"] = type(err).__name__
                traceback.print_exc(file=log)
            print(
                client,
                row["stage"],
                [row[k]["cpu"] for k in ("hidden", "suspended", "stream") if k in row],
                flush=True,
            )
            (args.out / "results.json").write_text(
                json.dumps(result, separators=(",", ":")) + "\n"
            )
    return int(any(r["stage"] != "pass" for r in result["clients"]))


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("DISPLAY") not in (":754", ":755", ":842")
        or os.environ["DISPLAY"] != os.environ.get("GENTRIX_PRIVATE_DISPLAY")
    ):
        raise RuntimeError("use composition/live/run.sh --residency")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("clients", nargs="*")
    opts = parser.parse_args()
    if set(opts.clients) - set(CLIENTS):
        parser.error("unknown desk")
    sys.exit(run(opts))
