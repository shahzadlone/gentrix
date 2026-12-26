"""Private display: swap native session views beside an isolated Gents component."""

import argparse
import json
import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from queue import Queue
from time import monotonic, sleep

from Xlib import X

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "integrated"), str(HERE.parent / "next/selection")]
from measure import Surface, cpu_sample
from presenter import CLIENTS, CommandTimeout, presenter
from run import wait_for, workspace
from trial import elapsed, resources, until


def frame(desk, pane, index, status):
    label = ("Vim · trails.py", "Codex · unsent draft")[pane]
    grid = desk.output[pane].expandtabs().split("\n")[:12]
    assert len(grid) == 12
    return (
        "\t".join(
            [
                str(index),
                "Gentrix   /   Ridgeline     ·     " + label,
                "Local   /   independent Rust PTY owner   /   libghostty-vt",
                status,
                *(line.rstrip()[:90] or " " for line in grid),
                "↑↓  Move highlight       V  View editor       A  View agent       C  Append c",
            ]
        )
        + "\n"
    )


class Chat:
    def __init__(self, proc):
        self.proc = proc
        self.events = Queue()
        self.state = None
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.proc.stdout:
            if line.startswith("state "):
                _, name, mode, length, y = line.split()
                self.state = (name, mode, int(length), int(y))
            else:
                self.events.put(line.strip())
        self.events.put("eof")

    def expect(self, event):
        observed = self.events.get(timeout=20)
        assert observed == event, (observed, event)

    def action(self, message):
        self.proc.stdin.write(message + "\n")
        self.proc.stdin.flush()
        self.expect("ack " + message)

    def draft(self, name, length, mode="edit"):
        wait_for(
            lambda: self.state and self.state[:3] == (name, mode, length),
            f"chat {name}/{mode}/{length}",
        )


@contextmanager
def session_pane(screen):
    start = monotonic()
    with subprocess.Popen(
        [
            os.environ["TRIAL_ELECTRON"],
            "--ozone-platform=x11",
            str(HERE / "gents/host.cjs"),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        try:
            chat = Chat(proc)
            chat.expect("ready")
            chat.draft("Ridgeline", 0)

            def window():
                for win in screen.root.query_tree().children:
                    if win.get_attributes().map_state == X.IsViewable:
                        g = win.get_geometry()
                        if (g.width, g.height) == (384, 644):
                            return win
                return None

            chat.window = wait_for(window, "component host")
            chat.started_ms = elapsed(start)
            yield chat
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def sample(pid):
    return {**resources(pid), "fds": len(list(Path(f"/proc/{pid}/fd").iterdir()))}


def usage(before, pid, start):
    after = cpu_sample(pid)
    return round(
        sum(after[k] - before[k] for k in after.keys() & before.keys())
        / os.sysconf("SC_CLK_TCK")
        / (monotonic() - start)
        * 100,
        2,
    )


def refresh(view, desk, pane, index, status):
    view.send(frame(desk, pane, index, status))
    view.wait(index)


def handoff(screen, chat, view, desk, out, app):
    chat.action("focus")
    chat.window.configure(stack_mode=X.Above)
    chat.window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    screen.click(1020, chat.state[3] + 16)
    screen.keys("trail")
    chat.draft("Ridgeline", 5)
    screen.click(1110, 78)
    chat.draft("Review", 0)
    screen.click(1050, chat.state[3] + 15)
    screen.keys("ridge path")
    chat.draft("Review", 10)
    screen.click(1015, 76)
    chat.draft("Ridgeline", 5)
    screen.click(1273, 34)
    chat.draft("Ridgeline", 5, "read")
    screen.click(1273, 34)
    chat.draft("Ridgeline", 5)
    widths = []
    for width in (504, 624, 384):
        view.window.configure(width=1344 - width)
        chat.action("width " + str(width))
        until(lambda w=width: chat.window.get_geometry().width == w, "component width")
        widths.append(
            [view.window.get_geometry().width, chat.window.get_geometry().width]
        )
    chat.action("park")
    until(
        lambda: chat.window.get_attributes().map_state != X.IsViewable, "hide component"
    )
    view.focus()
    assert not view.poll.select(0), "a composer key leaked to the client"
    assert view.key("v") == "v"
    refresh(view, desk, 0, 1, "Unsent changes   ·   Work still running")
    chat.action("recover")
    until(
        lambda: chat.window.get_attributes().map_state == X.IsViewable,
        "restore component",
    )
    chat.window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    screen.click(1042, chat.state[3] + 15)
    screen.keys("s")
    chat.draft("Ridgeline", 6)
    if os.environ["GENTRIX_BACKEND"] == "gpu":
        screen.grab(0, 0, 1344, 644).save(out / f"{app}.webp", lossless=True)
    chat.action("lost")
    reason = chat.events.get(timeout=8)
    assert reason.startswith("gone "), reason
    chat.state = None
    view.focus()
    assert view.key("a") == "a"
    refresh(view, desk, 1, 5, "Sibling renderer lost   ·   CLI connected")
    chat.action("restart")
    retained = os.getenv("GENTRIX_DRAFT_HOST") == "1"
    chat.draft("Ridgeline", 6 if retained else 0)
    first = chat.state[2]
    chat.window.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    screen.click(1110, 78)
    chat.draft("Review", 10 if retained else 0)
    return {
        "sizes": widths,
        "draft_lengths": [5, 10, 5],
        "readonly_retained": True,
        "parked_then_edited": 6,
        "renderer_gone": reason,
        "cli_switched": True,
        "draft_owner": "host" if retained else "renderer",
        "after_reload": [first, chat.state[2]],
    }


def exercise(screen, desk, out, app):
    def jobs():
        return [(p["shell"], p["foreground"]) for p in desk.frames]

    original = jobs()
    desk.write(0, "iwide ")
    desk.write(1, "draft ")
    wait_for(
        lambda: "wide #" in desk.output[0] and "draft" in desk.output[1],
        "private drafts",
    )
    label = "Two live PTYs   ·   One visible viewport"
    result = {}
    start = monotonic()
    with presenter(screen, app, frame(desk, 0, 0, label)) as view:
        result["start_ms"] = elapsed(start)
        pid = view.proc.pid
        sleep(0.25)
        result["warm"] = sample(pid)
        before = cpu_sample(pid)
        start = monotonic()
        sleep(0.6)
        result["idle_cpu"] = usage(before, pid, start)
        before = cpu_sample(pid)
        start = monotonic()
        moves = []
        for i in range(24):
            index = (i + 1) % 12
            tick = monotonic()
            action = view.key("Down" if i % 2 == 0 else "Up")
            assert action in ("up", "down")
            refresh(view, desk, 0, index, label)
            moves.append(elapsed(tick))
        result["action_cpu"] = usage(before, pid, start)
        result["roundtrip_ms"] = moves
        for k, pane, index in [("v", 0, 1), ("a", 1, 5)]:
            view.key(k)
            refresh(view, desk, pane, index, label)
            old = desk.output[pane]
            other = desk.output[1 - pane]
            action = view.key("c")
            desk.write(pane, action)
            wait_for(
                lambda p=pane: ("wide c#" if p == 0 else "draft c") in desk.output[p],
                "owner edit",
            )
            assert desk.output[pane] != old and desk.output[1 - pane] == other
            refresh(view, desk, pane, index + 1, "Draft updated   ·   Not submitted")
        with session_pane(screen) as chat:
            result["chat_start_ms"] = chat.started_ms
            result["split"] = handoff(screen, chat, view, desk, out, app)
            result["chat_tree"] = sample(chat.proc.pid)
    start = monotonic()
    with presenter(screen, app, frame(desk, 1, 6, label)) as replacement:
        result["replace_ms"] = elapsed(start)
        assert jobs() == original
        assert "wide c#" in desk.output[0] and "draft c" in desk.output[1]
        replacement.key("v")
        refresh(replacement, desk, 0, 1, label)
        result["same_jobs_and_drafts"] = True
    return result


def main():
    if (
        not __debug__
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]
    ):
        raise RuntimeError("use integrated/measure.sh")
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    p.add_argument("--soak", type=int, metavar="SECONDS")
    p.add_argument("--interval", type=int, default=120)
    p.add_argument("--rates", type=int, choices=range(1, 11))
    p.add_argument("--inside", action="store_true")
    p.add_argument("--remap", choices=("direct", "marker"))
    p.add_argument("--focus-probe", choices=("request", "verified", "pair"))
    args = p.parse_args()
    screen = Surface(width=2304 if args.focus_probe == "pair" else 1344)
    try:
        if args.focus_probe == "pair":
            sys.path.insert(0, str(HERE.parent))
            from assurance.focus.pair import compare

            compare(screen, args.output, CLIENTS)
            return
        if args.focus_probe:
            sys.path.insert(0, str(HERE.parent))
            from assurance.focus.probe import compare

            compare(screen, args.output, CLIENTS, args.focus_probe)
            return
        if args.remap:
            sys.path.insert(0, str(HERE.parent))
            from resilience.remap import compare

            compare(screen, args.output, CLIENTS, args.remap)
            return
        if args.inside:
            from inside import inside

            inside(screen, args.output, CLIENTS)
            return
        if args.soak:
            from soak import monitor

            monitor(screen, args.output, CLIENTS, args.soak, args.interval)
            return
        if args.rates:
            from rates import trial

            failed = []
            with (args.output / "rates.jsonl").open("x", buffering=1) as records:
                for turn in range(args.rates):
                    for app in CLIENTS if turn % 2 == 0 else reversed(CLIENTS):
                        try:
                            row = trial(screen, app, turn, sample, usage)
                        except CommandTimeout as exc:
                            row = {"turn": turn, "missed": str(exc)}
                            failed.append((app, turn, row["missed"]))
                        except TimeoutError as exc:
                            row = {"turn": turn, "timeout": str(exc)}
                            failed.append((app, turn, row["timeout"]))
                        print(json.dumps({"client": app, **row}), file=records)
                        print(app, turn, row.get("ready_ms", "input failed"), flush=True)
            if failed:
                raise RuntimeError(f"incomplete pressure trials: {failed}")
            return
        results = {}
        with (args.output / "private.log").open("w") as log:
            for app in CLIENTS:
                with workspace(None, log) as desk:
                    results[app] = exercise(screen, desk, args.output, app)
                print(
                    app,
                    results[app]["start_ms"],
                    results[app]["replace_ms"],
                    flush=True,
                )
        (args.output / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    finally:
        screen.conn.close()


if __name__ == "__main__":
    main()
