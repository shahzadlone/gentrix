"""Real client pressure trial. Only launch through integrated/measure.sh --load."""

import argparse
import json
import os
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep

DESKTOP = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(DESKTOP / "integrated"))
from measure import (
    Surface,
    X,
    accessibility,
    attach,
    cpu_sample,
    elapsed,
    page,
    service_process,
    type_keys,
    xtest,
)
from run import AVAILABLE, CLIENTS, PAGE, Desk, site, wait_for, workspace

# The local document itself counts callbacks, even when it cannot present a frame.
GUEST = PAGE.replace(
    b"function report(event){",
    b"""
let ticks=0, hiddenTicks=0;
const activity=document.createElement('span');
activity.style.cssText='position:absolute;right:12px;top:64px;padding:4px 10px;border-radius:8px;background:#092218;color:white';
document.body.append(activity);
$('check').addEventListener('click',()=>{
    setInterval(()=>{if(document.hidden) hiddenTicks++;activity.textContent='sample '+(++ticks)},100);
},{once:true});
function report(event){""",
).replace(b"event,role,id,previous", b"event,role,id,ticks,hiddenTicks,previous")

# Write lines from a real child, not injected grids. The last line is an end-to-end sentinel.
PRODUCER = """import sys,time
start=time.monotonic()
for i in range(int(sys.argv[1])*50):
    sys.stdout.write(''.join(f'{i:05}.{j}  '+('altitude 1460m   '*4)+'\\n' for j in range(12)))
    sys.stdout.flush()
    time.sleep(max(0, start+(i+1)/50-time.monotonic()))
print('stream complete')
"""


def cpu(roots):
    return {k: v for pid in roots for k, v in cpu_sample(pid).items()}


def sample(roots):
    ticks = cpu(roots)
    fds = dirty = rss = pss = retired = 0
    for pid in ticks:
        base = Path("/proc", str(pid))
        # An exited shell stays in the paired owner's child list until wait().
        # It has no address space. Do not treat denied reads as zero memory.
        try:
            fields = (base / "smaps_rollup").read_text().splitlines()
            opened = sum(1 for _ in (base / "fd").iterdir())
        except (ProcessLookupError, FileNotFoundError):
            if pid in roots:
                raise
            retired += 1
            continue
        fds += opened
        values = {
            k: int(v.split()[0])
            for k, v in (s.split(":", 1) for s in fields[1:])
            if k in {"Pss", "Rss", "Private_Dirty"}
        }
        rss += values["Rss"]
        pss += values["Pss"]
        dirty += values["Private_Dirty"]
    return {
        "processes": len(ticks) - retired,
        "exited": retired,
        "pss": round(pss / 1024, 1),
        "rss_sum": round(rss / 1024, 1),
        "fds": fds,
        "private_dirty": round(dirty / 1024, 1),
    }


def cpu_rate(first, last, dt):
    return round(
        sum(last[p] - first[p] for p in last.keys() & first.keys()) * 100 / os.sysconf("SC_CLK_TCK") / dt, 1
    )


def idle(roots, seconds):
    first = cpu(roots)
    t = monotonic()
    sleep(seconds)
    last = cpu(roots)
    rate = cpu_rate(first, last, monotonic() - t)
    return dict(sample(roots), cpu=rate, churn=len(first.keys() ^ last.keys()))


def scale(log):
    rows = []
    for n in (1, 10, 100):
        with ExitStack() as stack:
            desks = []
            for i in range((n + 1) // 2):
                folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="idle-shell-"))
                d = Desk(Path(folder), None, log)
                stack.callback(d.close)
                desks.append(d)
                wait_for(lambda d=d: all("gentrix $" in text for text in d.output), "shell pair")
            if n == 1:
                d.write(1, "exit\r")
                d.expect("closed 1")
            for i in range(n):
                desks[i // 2].write(i % 2, "seq 1 1000\r")
            for i in range(n):
                desk = desks[i // 2]
                wait_for(
                    lambda i=i, d=desk: (
                        "1000\ngentrix $" in d.output[i % 2] and d.frames[i % 2]["history"] >= 980
                    ),
                    "history",
                )
            owners = [d.session.pid for d in desks]
            row = idle(owners, 1)
            row.update(ptys=n, owners=len(owners))
            assert row["processes"] == n + len(owners), row
            rows.append(row)
            print("idle", n, row, flush=True)
    return rows


def select(screen, win):
    win.configure(stack_mode=X.Above)
    win.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
    screen.conn.sync()
    wait_for(lambda: screen.conn.get_input_focus().focus == win, "X focus")
    sleep(0.08)


def top(screen):
    return next(
        win
        for win in reversed(screen.root.query_tree().children)
        if win.get_attributes().map_state == X.IsViewable and win.get_geometry().width >= 1300
    )


def park(screen, d, hidden):
    screen.click(1250, 30)
    d.expect(f"event park {int(hidden)}")
    wait_for(lambda: (screen.seam() is None) == hidden, "park transition")


def check(screen, d, docs):
    ticks = []
    for role, x in [("work", 700), ("review", 1250)]:
        screen.click(x, 497)
        response = page(d.server, "check", role)
        assert response["stored"] == role and response["id"] == docs[role]["id"]
        assert response["draft"] == docs[role]["draft"]
        ticks.append([response["ticks"], response["hiddenTicks"]])
    return ticks


def launch(stack, screen, log, client, index):
    server = stack.enter_context(site(True, GUEST))
    d = stack.enter_context(workspace(server, log))
    opening, docs = attach(d, screen, client)
    window = top(screen)
    select(screen, window)
    tag = "abcd"[index]
    screen.click(445, 578)
    d.expect("event terminal 1")
    screen.click(410, 700)
    screen.keys("compare " + tag)
    wait_for(lambda: "compare " + tag in d.output[1], "unsent draft")
    screen.click(320, 578)
    d.expect("event terminal 0")
    for role, x in [("work", 390), ("review", 930)]:
        screen.click(x, 434)
        docs[role]["draft"] = role + " " + tag
        screen.keys(docs[role]["draft"])
    assert check(screen, d, docs) == [[0, 0], [0, 0]]
    return d, window, docs, opening


def keystroke(screen, d, text):
    previous = screen.terminal().tobytes()
    key = screen.conn.keysym_to_keycode(ord(text[-1]))
    start = monotonic()
    for kind in (X.KeyPress, X.KeyRelease):
        xtest.fake_input(screen.conn, kind, key)
    screen.conn.sync()
    wait_for(lambda: d.output[0].splitlines()[0].endswith(text), "foreground Vim echo")
    parsed = round(1000 * (d.last_change[0] - start), 2)
    wait_for(lambda: screen.terminal().tobytes() != previous, "terminal pixels")
    return [parsed, elapsed(start)]


def cycle(screen, desk, count):
    # Exercise the real park button repeatedly. Not a replacement desktop or a new PTY.
    screen.move(1250, 30)
    sleep(0.04)
    checkpoints = []
    for i in range(count):
        for hidden in (1, 0):
            for event in (X.ButtonPress, X.ButtonRelease):
                xtest.fake_input(screen.conn, event, 1)
            screen.conn.sync()
            desk.expect(f"event park {hidden}")
            wait_for(lambda hidden=hidden: (screen.seam() is None) == bool(hidden), "park/recover")
        if i in (0, 9, 24, 49, 74, 99):
            checkpoints.append({"cycles": i + 1, **sample([desk.app.pid])})
    return checkpoints


def stress(screen, log, client, seconds):
    seen = set()
    with ExitStack() as stack:
        windows = [launch(stack, screen, log, client, 0)]
        first = windows[0][0]
        row = {
            "client": client,
            "single": idle([first.app.pid], 1),
            "single_owner": sample([first.session.pid]),
        }
        for i in range(1, 4):
            windows.append(launch(stack, screen, log, client, i))
        assert len({w.id for _, w, _, _ in windows}) == 4
        row["opening_ms"] = [v[3] for v in windows]
        apps = [d.app.pid for d, *_ in windows]
        owners = [d.session.pid for d, *_ in windows]
        row["four"] = sample(apps)
        row["owners"] = sample(owners)
        row["ticks_before"] = []
        for d, w, docs, _ in windows:
            select(screen, w)
            row["ticks_before"].append(check(screen, d, docs))
        for d, *_ in windows[:3]:
            d.write(0, "\x1b:q!\r")
            wait_for(
                lambda d=d: not d.frames[0]["alternate"] and "gentrix $" in d.output[0], "shell after Vim"
            )
            (d.work / "stream.py").write_text(PRODUCER)
        front = windows[-1][0]
        screen.click(410, 700)
        type_keys(screen, ["Shift_L+a"])
        wait_for(lambda: "INSERT" in front.output[0], "editor")
        for d, *_ in windows[:3]:
            d.write(0, f"python3 stream.py {seconds}\r")
        readings = []
        latencies = []
        text = ""
        for second in range(seconds):
            start = monotonic()
            a = cpu(apps)
            b = cpu(owners)
            seen.update(a)
            seen.update(b)
            for i in range(2):
                text += "ab"[i]
                latencies.append(keystroke(screen, front, text))
                if not i:
                    sleep(0.24)
            state = sample(apps)
            state["owners"] = sample(owners)["pss"]
            sleep(max(0, 1 - (monotonic() - start)))
            end = monotonic()
            aa = cpu(apps)
            bb = cpu(owners)
            state.update(
                seconds=round(end - start, 3),
                client_cpu=cpu_rate(a, aa, end - start),
                owner_cpu=cpu_rate(b, bb, end - start),
                churn=len(a.keys() ^ aa.keys()) + len(b.keys() ^ bb.keys()),
            )
            readings.append(state)
        row["samples"] = readings
        row["keys_ms"] = latencies
        for d, *_ in windows[:3]:
            wait_for(lambda d=d: "stream complete" in d.output[0], "drain flood")
        row["history"] = [d.frames[0]["history"] for d, *_ in windows[:3]]
        assert min(row["history"]) >= min(9900, seconds * 600 - 20)
        before = []
        for d, w, docs, _ in windows:
            select(screen, w)
            before.append(check(screen, d, docs))
            park(screen, d, True)
        row["before_park"] = before
        row["parked"] = idle(apps, 3)
        row["parked_owners"] = sample(owners)
        recovery = []
        counts = []
        for i, (d, w, docs, _) in enumerate(windows):
            select(screen, w)
            assert screen.seam() is None
            screen.move(1250, 30)
            sleep(0.04)
            start = monotonic()
            for kind in (X.ButtonPress, X.ButtonRelease):
                xtest.fake_input(screen.conn, kind, 1)
            screen.conn.sync()
            d.expect("event park 0")
            wait_for(lambda: screen.seam() is not None, "recover header")
            recovery.append(elapsed(start))
            counts.append(check(screen, d, docs))
            assert "compare " + "abcd"[i] in d.output[1]
            assert (
                ("stream complete" in d.output[0]) if i < 3 else d.output[0].splitlines()[0].endswith(text)
            )
        row["after_park"] = counts
        row["recover_ms"] = recovery
        row["recovered"] = sample(apps)
        seen.update(cpu(owners))
        seen.update(cpu(apps))
        for d, *_ in windows[1:]:
            d.detach()
        row["remaining"] = idle(apps[:1], 1)
        select(screen, windows[0][1])
        row["cycles"] = cycle(screen, first, 100 if seconds == 30 else 3)
        check(screen, first, windows[0][2])
        assert "stream complete" in first.output[0]
        row["after_cycles"] = idle(apps[:1], 1)
        assert all("compare " + "abcd"[i] in d.output[1] for i, (d, *_) in enumerate(windows))
        print(client, "after clients closed", row["remaining"], flush=True)
    sleep(0.35)
    alive = []
    for pid in seen:
        try:
            alive.append((Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[0])
        except FileNotFoundError:
            pass
    row["live_after_stop"] = sum(x != "Z" for x in alive)
    row["zombies"] = alive.count("Z")
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dest", type=Path)
    p.add_argument("--seconds", type=int, default=30, choices=range(2, 37))
    p.add_argument("--clients", nargs="+", choices=AVAILABLE, default=CLIENTS)
    args = p.parse_args()
    if (
        not __debug__
        or not os.environ.get("DISPLAY")
        or os.environ["DISPLAY"] != os.environ.get("GENTRIX_PRIVATE_DISPLAY")
    ):
        p.error("use measure.sh and enable assertions")
    screen = Surface()
    data = {"seconds": args.seconds, "backend": os.environ["GENTRIX_BACKEND"], "clients": []}
    with (
        (args.dest / "private.log").open("w") as log,
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility(),
    ):
        data["idle"] = scale(log)
        for client in args.clients:
            try:
                data["clients"].append(stress(screen, log, client, args.seconds))
            except Exception:
                screen.capture(args.dest / "failure.webp")
                raise
            (args.dest / "results.json").write_text(json.dumps(data, indent=2) + "\n")
    screen.conn.close()


if __name__ == "__main__":
    main()
