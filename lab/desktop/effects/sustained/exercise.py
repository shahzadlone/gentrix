"""One fresh private seat, host, guest pair and 10 PTYs per pass. See run.sh."""

import json
import os
import re
import sys
import traceback
from contextlib import ExitStack, closing
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

DESKTOP = Path(__file__).resolve().parents[2]
MATRIX = DESKTOP / "matrix"
LOSS = Path(__file__).with_name("loss.cjs").resolve()
sys.path.insert(0, str(MATRIX))
from study import CLIENTS, STREAM, Surface, compare
from desk import Guests, Host, Workspace, command, process
from run import Desk, wait_for, workspace
from trial import elapsed, resources


def distribution(samples):
    values = sorted(samples)
    return {
        "n": len(values),
        "p50_ms": values[ceil(0.50 * len(values)) - 1],
        "p95_ms": values[ceil(0.95 * len(values)) - 1],
        "max_ms": values[-1],
        "over_33_ms": sum(t > 1000 / 30 for t in values),
        "over_100_ms": sum(t > 100 for t in values),
    }


class CountedHost(Host):
    keys = 0
    frames = 0

    def press(self, key):
        # Host.press checks actual X focus (including focus proxies) before XTEST
        # and demands the corresponding command from the release client.
        result = super().press(key)
        self.keys += 1
        return result

    def paint(self, fields, pixels):
        size = super().paint(fields, pixels)
        self.frames += 1
        return size


def progress(stream):
    return [int(re.findall(r"(\d+)   ridge", grid)[-1]) for grid in stream.output]


def identities(jobs):
    ids = [frame["foreground"] for job in jobs for frame in job.frames]
    assert min(ids) > 0 and len(set(ids)) == 8
    return ids


def snapshot(desk, stream, start):
    result = {
        "at_ms": elapsed(start),
        "host": resources(desk.host.proc.pid),
        "stream_rows": progress(stream),
    }
    if desk.guests:
        result["guests"] = resources(desk.guests.proc.pid)
    return result


def verify_pixels(desk, record):
    errors = compare(desk.host.screen, desk.guests, desk.split)
    record["max_mean_error"] = max(record["max_mean_error"], *errors)
    record["pixel_checks"] += 1


def check_edits(desk):
    # Validate the input lines, not changing status text elsewhere on the grid.
    for prompt, job in zip(desk.prompts, desk.jobs):
        assert re.search(rf"\btrail{prompt}\b", job.output[1])
        assert re.search(rf"^{'v' * len(prompt)}#", job.output[0], re.M)


def terminal_key(desk, key):
    start = monotonic()
    action = desk.host.press(key)
    index = desk.agent
    job = desk.jobs[index]
    job.write(desk.terminal, action)
    if desk.terminal == 1:
        desk.prompts[index] += action
        expected = "trail" + desk.prompts[index]
    else:
        expected = "v" * len(desk.prompts[index]) + "#"
    wait_for(lambda: expected in job.output[desk.terminal], "focused terminal draft")
    desk.draw()
    return elapsed(start)


def interlock(desk, which, record):
    # Park both SDK attachments; guests.cjs also checks that stale saves throw.
    guests = desk.guests
    drafts = desk.drafts.copy()
    check_edits(desk)
    park = desk.press("F8")
    wait_for(lambda: min(guests.compare(desk.host.screen, desk.split)) > 2, "park masked both")
    desk.press("z")
    assert desk.parked and desk.drafts == drafts
    start = monotonic()
    desk.press("F8")
    assert not desk.parked
    verify_pixels(desk, record)
    recover = elapsed(start)

    # Force the active guest down. Re-read both renderers to prove its sibling
    # actually remained, rather than comparing a cached sibling ID to itself.
    desk.press(str(which + 1))
    ids = guests.pids.copy()
    start = monotonic()
    assert desk.host.press("F9") == "f9"
    guests.update([which], desk.split, desk.drafts, crash=True)
    guests.update([1 - which], desk.split, desk.drafts)
    assert ids[which] != guests.pids[which] and ids[1 - which] == guests.pids[1 - which]
    assert desk.drafts == drafts
    check_edits(desk)
    desk.draw()
    verify_pixels(desk, record)
    record["interruptions"].append({
        "guest": which, "park_ms": park, "recover_ms": recover, "rebind_ms": elapsed(start)
    })


def phase(desk, stream, seconds, record):
    embedded = desk.guests is not None
    # Closed loop, never queue a second resize before the visible header pulse.
    # Same excursion in each mode; twice the steps on the structured path.
    step = 64 if embedded else 32
    widths = [*range(560 + step, 689, step), *range(688 - step, 431, -step), *range(432 + step, 561, step)]
    motion, edits, switches, terminals = [], [], [], []
    rounds = 0
    start = monotonic()
    memory = [snapshot(desk, stream, start)]
    while True:
        if embedded and len(record["interruptions"]) < 2:
            which = len(record["interruptions"])
            if monotonic() - start >= (0.25 + which * 0.5) * seconds:
                interlock(desk, which, record)
        for index, key in enumerate(("a", "b")):
            switches.append(desk.press(str(index + 1)))
            assert desk.active == index
            expected = desk.drafts.copy()
            expected[index] += key
            edits.append(desk.press(key))
            assert desk.drafts == expected
        prior = desk.agent
        switches.append(desk.press("Down"))
        assert desk.active == 3 and desk.agent == (prior + 1) % 4
        terminals.append(terminal_key(desk, "m"))
        switches.append(desk.press("3"))
        assert desk.active == 2 and desk.terminal == 0
        terminals.append(terminal_key(desk, "v"))
        check_edits(desk)
        for width in widths:
            tick = monotonic()
            desk.resize(width)
            motion.append(elapsed(tick))
        if embedded:
            check = monotonic()
            try:
                verify_pixels(desk, record)
            except TimeoutError:
                if record["repeat"] <= 2:
                    raise
                # A diagnostic pass records a stale or incorrectly composited
                # frame but keeps exercising focus, both faults and recovery.
                record.setdefault("mismatches", []).append({
                    "round": rounds + 1,
                    "errors": desk.guests.compare(desk.host.screen, desk.split),
                    "nonopaque_pixels": [
                        len(buf) // 4 - buf[3::4].count(255) for buf in desk.guests.pixels
                    ],
                })
                start += monotonic() - check
        rounds += 1
        done = monotonic() - start >= seconds and (not embedded or len(record["interruptions"]) == 2)
        if done or elapsed(start) - memory[-1]["at_ms"] >= 4000:
            memory.append(snapshot(desk, stream, start))
            assert all(a < b for a, b in zip(memory[-2]["stream_rows"], memory[-1]["stream_rows"]))
        if done:
            break
    return {
        "duration_ms": elapsed(start), "rounds": rounds, "memory": memory,
        "resize": distribution(motion), "edit": distribution(edits),
        "switch": distribution(switches), "terminal": distribution(terminals),
    }


def run(packages, log, record):
    with ExitStack() as stack:
        screen = Surface()
        stack.callback(screen.conn.close)
        record["stage"] = "terminals"
        jobs = [stack.enter_context(workspace(None, log)) for _ in range(4)]
        for job in jobs:
            job.write(0, "i")
            job.write(1, "trail")
        wait_for(lambda: all(
            "INSERT" in job.output[0] and re.search(r"\btrail\b", job.output[1]) for job in jobs
        ), "Vim insert mode and unsent drafts")
        original = identities(jobs)
        root = Path(stack.enter_context(TemporaryDirectory()))
        (root / "stream.py").write_text(STREAM)
        stream = stack.enter_context(closing(Desk(root, None, log)))
        wait_for(lambda: all("gentrix $" in text for text in stream.output), "both stream shells")
        for index in (0, 1):
            stream.write(index, "python3 stream.py\r")
        wait_for(lambda: all("storm" in text for text in stream.output), "both producers active")
        record["stage"] = "launch"
        start = monotonic()
        proc = stack.enter_context(process(command(record["client"], packages), log))
        host = CountedHost(screen, proc)
        desk = Workspace(host, jobs, None)
        desk.draw()
        record["first_ms"] = elapsed(start)
        record["stage"] = "structured"
        record["structured"] = phase(desk, stream, 7, record)
        record["stage"] = "attach"
        assert host.press("Return") == "enter"
        args = [os.environ["TRIAL_ELECTRON"], "--ozone-platform=x11", str(LOSS)]
        with process(args, log) as renderer:
            guests = Guests(renderer)
            guests.update([0, 1], desk.split, desk.drafts)
            desk.guests = guests
            desk.draw()
            verify_pixels(desk, record)
            record["stage"] = "roam"
            start = monotonic()
            with guests.roam(desk.split):
                desk.draw()
                verify_pixels(desk, record)
                record["roam_ms"] = elapsed(start)
                record["three_pages"] = resources(renderer.pid)
            desk.draw()
            verify_pixels(desk, record)
            record["stage"] = "embedded"
            record["embedded"] = phase(desk, stream, 23, record)
            assert host.press("Return") == "enter"
            desk.guests = None
            desk.draw()
            wait_for(lambda: min(guests.compare(screen, desk.split)) > 2, "both images released")
        record["stage"] = "drain"
        rounds = record["structured"]["rounds"] + record["embedded"]["rounds"]
        assert desk.drafts == ["a" * rounds, "b" * rounds]
        assert identities(jobs) == original and sum(map(len, desk.prompts)) == rounds
        assert all(desk.prompts)
        check_edits(desk)
        (root / "stop").touch()
        wait_for(lambda: all("drained " in text for text in stream.output), "drain both streams")
        record["drained"] = [int(t.split("drained ")[-1].split()[0]) for t in stream.output]
        record["keys"] = host.keys
        record["frames"] = host.frames
        record["after_detach"] = resources(proc.pid)
        record["stage"] = "shutdown"


if __name__ == "__main__":
    display = os.environ["DISPLAY"]
    if not __debug__ or not re.fullmatch(r":76[0-3]", display) or os.environ["GENTRIX_PRIVATE_DISPLAY"] != display:
        raise RuntimeError("requires private Xvfb; use run.sh")
    packages, output, client, repeat = sys.argv[1:]
    assert client in CLIENTS
    row = dict(client=client, repeat=int(repeat), group=int(display[1:]) - 760,
               stage="display", interruptions=[], pixel_checks=0, max_mean_error=0)
    with (Path(output) / "private.log").open("w") as log:
        try:
            run(Path(packages), log, row)
            row["stage"] = "complete"
        except Exception as exc:
            traceback.print_exc(file=log)
            row["failure"] = type(exc).__name__
    (Path(output) / "row.json").write_text(json.dumps(row) + "\n")
    print(client, repeat, row["stage"], row.get("failure", ""), flush=True)
