"""Matched browser integration trials. Launched only on the private displays in measure.sh."""

import argparse
import json
import os
import re
from pathlib import Path
from queue import Empty
from time import monotonic, sleep

from measure import (
    BLUE,
    MINT,
    Surface,
    X,
    accessibility,
    attach,
    cpu_sample,
    elapsed,
    page,
    resources,
    service_process,
    snapshot,
    tree,
    type_keys,
    xtest,
)
from run import PAGE, send, site, wait_for, workspace

# A thin stripe at each outer edge encodes the page's actual innerWidth in pixels.
# During a scaled preview the header moves; the two stripes still encode OLD widths.
PROBE = PAGE.replace(
    b"</html>",
    b"""
<script>
const ruler = document.createElement('div');
ruler.setAttribute('aria-hidden','true');
ruler.style.cssText='pointer-events:none;position:fixed;top:8px;left:0;right:0;height:4px';
document.body.append(ruler);
function encodeWidth(){ ruler.style.backgroundColor=`rgb(19,${innerWidth >> 5},${innerWidth & 31})`; }
addEventListener('resize',encodeWidth);encodeWidth();
</script></html>""",
)

MODES = {
    "direct": ("qt", {"TRIAL_QT_RESIZE": "direct"}),
    "qt": ("qt", {}),
    "electron": ("electron", {}),
    "stock": (
        "rune",
        {
            "TRIAL_RUNE_REFLOW": "1",
            "TRIAL_FULL_FRAMES": "1",
            "TRIAL_SYSTEM_EXTENSIONS": "1",
            "TRIAL_AX": "0",
        },
    ),
    "clean": ("rune", {"TRIAL_RUNE_REFLOW": "1", "TRIAL_FULL_FRAMES": "1", "TRIAL_AX": "0"}),
    "preview": ("rune", {"TRIAL_AX": "0"}),
    "rune": ("rune", {}),
}
BASELINE_MODES = tuple(MODES)
MODES.update({
    "gpui": ("gpui", {}),
    "gpui-live": ("gpui", {"TRIAL_GPUI_REFLOW": "1"}),
    "gpui-full": ("gpui", {"TRIAL_FULL_FRAMES": "1", "TRIAL_AX": "0"}),
    "gpui-noax": ("gpui", {"TRIAL_AX": "0"}),
})
# Destination points include motion beyond both bounds, a reversal, and a return.
PATHS = [[670], [475], [660, 390, 585], [825], [275], [550]]
FIELDS = {"work": "Work draft", "review": "Review draft"}


def process_mix(pid):
    result = {"renderers": 0, "integration": 0, "helpers_mib": 0}
    # Only summarize descendant types. Never persist process paths, command lines or IDs.
    for child in cpu_sample(pid):
        root = Path("/proc", str(child))
        try:
            args = (root / "cmdline").read_bytes().replace(b"\0", b" ").split()
            if b"--type=renderer" in args:
                result["renderers"] += 1
            if args and args[0].endswith(b"/plasma-browser-integration-host"):
                result["integration"] += 1
                result["helpers_mib"] += int(
                    re.search(r"^Pss:\s+(\d+)", (root / "smaps_rollup").read_text(), re.MULTILINE)[1]
                )
        except (FileNotFoundError, ProcessLookupError):
            continue
    result["helpers_mib"] = round(result["helpers_mib"] / 1024, 1)
    result.update(resources(pid))
    return result


def sample(screen):
    # One read: the 2px header scan and both page-width codes refer to the same framebuffer.
    band = screen.grab(240, 68, 1100, 10)
    raw = band.crop((0, 0, 1100, 1)).tobytes()
    left = bytes(MINT)
    right = bytes(BLUE)
    end = raw.find(right * 9) // 3
    mid = raw[: max(end, 0) * 3]
    # Neither header covers these pixels. Includes the divider and any filtering;
    # this is not a count of black frames, or proof of the reason for a gap.
    gap = 1100 - raw.count(left) - raw.count(right)
    clean = 280 <= end <= 820 and mid[:-6] == left * (end - 2) and raw[3 * end :] == right * (1100 - end)

    def width(x):
        code, hi, lo = band.getpixel((x, 8))
        return (hi << 5) | lo if code == 19 and hi < 32 and lo < 32 else None

    return (end if clean else None, width(15), width(1084), gap)


def sweep(screen, start, stops, shot):
    x = 240 + start
    screen.move(x, 310)
    sleep(0.04)
    xtest.fake_input(screen.conn, X.ButtonPress, 1)
    screen.conn.sync()
    sleep(0.035)
    targets = []
    source = start
    for dest in stops:
        steps = 24 // len(stops)
        targets.extend(round(source + (dest - source) * i / steps) for i in range(1, steps + 1))
        source = dest
    goal = min(800, max(300, stops[-1]))
    issued = []
    points = []
    t = monotonic()
    for i, want in enumerate(targets, 1):
        issued.append(elapsed(t))
        screen.move(240 + want, 310)
        while True:
            row = sample(screen)
            points.append([elapsed(t), *row])
            if monotonic() >= t + i / 60:
                break
            sleep(0.003)
    xtest.fake_input(screen.conn, X.ButtonRelease, 1)
    screen.conn.sync()
    released = monotonic()
    # Require both pages to have repainted at their actual widths. A preview alone cannot pass.
    stable = 0
    after = []
    while monotonic() - released < 3:
        pos, l, r, gap = sample(screen)
        after.append([elapsed(released), pos, l, r, gap])
        stable = (
            stable + 1 if pos is not None and abs(pos - goal) <= 1 and (l, r) == (goal, 1100 - goal) else 0
        )
        if stable >= 3:
            break
        sleep(0.003)
    if stable < 3:
        raise RuntimeError((goal, points[-2:], after[-3:]))
    if shot:
        screen.capture(shot)
    return {
        "start": start,
        "goal": goal,
        "issued": issued,
        "targets": [min(800, max(300, x)) for x in targets],
        "duration_ms": round((released - t) * 1000, 2),
        "samples": points,
        "after": after,
        "settle_ms": after[-3][0],
    }


def entries(bus):
    nodes, _ = tree(bus)
    return {
        name: (focus, text)
        for role, name, focus, text in nodes
        if name in FIELDS.values() and role in ("entry", "text")
    }


def observe(bus, expected, focus):
    until = monotonic() + 0.8
    while True:
        values = entries(bus)
        answer = {
            "count": len(values),
            "values": all(values.get(FIELDS[k], (None, None))[1] == v for k, v in expected.items()),
            "focus": {name for name, (on, _) in values.items() if on}
            == ({FIELDS[focus]} if focus else set()),
        }
        if (len(values) == len(expected) and answer["values"] and answer["focus"]) or monotonic() >= until:
            return answer
        sleep(0.025)


def check(desk, screen, ids, notes, left):
    for role, x, width in (("work", 240 + left - 75, left), ("review", 1265, 1100 - left)):
        screen.click(x, 497)
        event = page(desk.server, "check", role)
        assert (
            event["draft"] == notes[role]
            and event["id"] == ids[role]["id"]
            and event["stored"] == role
            and event["width"] == width
        ), (role, width, event["width"], event["draft"])


def early_click(desk, screen):
    # Drop, then click the moved Check note button before waiting for any repaint.
    # Never replay a missed click. Check which page, if any, actually handled it.
    screen.move(790, 310)
    xtest.fake_input(screen.conn, X.ButtonPress, 1)
    screen.conn.sync()
    sleep(0.04)
    screen.move(910, 310)
    sleep(0.07)
    xtest.fake_input(screen.conn, X.ButtonRelease, 1)
    screen.move(835, 497)
    xtest.fake_input(screen.conn, X.ButtonPress, 1)
    xtest.fake_input(screen.conn, X.ButtonRelease, 1)
    screen.conn.sync()
    desk.expect("event split 670")
    wait_for(lambda: sample(screen)[1:3] == (670, 430), "drop before immediate click")
    try:
        event = desk.server.events.get(timeout=0.35)
    except Empty:
        return "miss"
    assert event["event"] == "check"
    return "hit" if (event["role"], event["width"]) == ("work", 670) else "wrong"


def exercise(desk, screen, bus, mode, turn, path):
    name, flags = MODES[mode]
    for key in {k for _, opts in MODES.values() for k in opts} | {"TRIAL_BANDS"}:
        os.environ.pop(key, None)
    os.environ.update(flags)
    start = monotonic()
    opening, ids = attach(desk, screen, name)
    pid = desk.app.pid
    assert all(not p["previous"] for p in ids.values())
    result = {
        "mode": mode,
        "round": turn,
        "backend": os.environ["GENTRIX_BACKEND"],
        "opening": opening,
        "initial": process_mix(pid),
        "ax": snapshot(bus),
    }
    inspect = turn == 1 and mode not in ("stock", "clean", "preview")
    notes = {"work": "", "review": ""}
    grids = desk.output.copy()
    for role, x, word in [("work", 360, "summit"), ("review", 945, "ridgeline")]:
        screen.click(x, 434)
        screen.keys(word[:-2] + word[-1] + "x")
        type_keys(screen, ["BackSpace", "Left", word[-2], "Right"])
        notes[role] = word
        if inspect:
            result[role] = observe(bus, notes, role)
    check(desk, screen, ids, notes, 550)
    assert desk.output == grids
    sleep(max(0, start + 3.6 - monotonic()))
    result["warm"] = process_mix(pid)
    result["sweeps"] = []
    width = 550
    for i, stops in enumerate(PATHS):
        trial = sweep(screen, width, stops, (path / "expanded.webp") if not i and turn == 1 else None)
        width = trial["goal"]
        result["sweeps"].append(trial)
        desk.expect(f"event split {width}")
        check(desk, screen, ids, notes, width)
    result["resized"] = process_mix(pid)
    result["early"] = early_click(desk, screen)
    width = 670
    check(desk, screen, ids, notes, width)
    screen.click(1250, 30)
    desk.expect("event park 1")
    wait_for(lambda: screen.seam() is None, "parked page still visible")
    screen.keys("no")
    if inspect:
        result["parked"] = observe(bus, {}, None)
    screen.click(1250, 30)
    desk.expect("event park 0")
    wait_for(lambda: sample(screen)[1:3] == (width, 1100 - width), "width after recover")
    check(desk, screen, ids, notes, width)
    if inspect:
        result["recovered"] = observe(bus, notes, None)
    assert desk.output == grids
    if mode in ("rune", "gpui"):
        send(desk.app, "lose-renderer")
        wait_for(lambda: screen.seam() is None, "stale renderer still visible", 5)
        screen.click(1150, 434)
        screen.keys("s")
        changed = notes["review"] + "s"
        result["loss"] = observe(bus, {"review": changed}, "review")
        screen.click(1265, 497)
        event = page(desk.server, "check", "review")
        assert event["id"] == ids["review"]["id"] and event["draft"] == changed
        if inspect:
            screen.capture(path / "loss.webp")
        result["survivor"] = True
    desk.detach()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=BASELINE_MODES)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if (
        not __debug__
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]
        or args.rounds < 1
    ):
        parser.error("use measure.sh with assertions enabled")
    screen = Surface()
    with service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"), accessibility() as bus:
        for turn in range(1, args.rounds + 1):
            k = (turn - 1) * 2 % len(args.modes)
            for mode in args.modes[k:] + args.modes[:k]:
                path = args.output / f"{turn}-{mode}"
                path.mkdir()
                logfile = path / "client.log"
                with logfile.open("w") as log, site(True, PROBE) as server, workspace(server, log) as desk:
                    try:
                        result = exercise(desk, screen, bus, mode, turn, path)
                    except Exception:
                        screen.capture(path / "failure.webp")
                        print(path, flush=True)
                        raise
                stats = re.findall(
                    r"PAINT_STATS \w+ (\d+) (\d+) (\d+)", logfile.read_text(errors="replace")
                )
                if MODES[mode][0] in ("rune", "gpui"):
                    assert len(stats) == 2
                    result["frames"], result["payload"], result["full_bytes"] = [
                        sum(map(int, values)) for values in zip(*stats, strict=True)
                    ]
                (path / "record.json").write_text(json.dumps(result) + "\n")
                print(
                    path.name,
                    "warm MiB",
                    result["warm"]["pss_mib"],
                    "unclear",
                    [sum(x[1] is None for x in s["samples"]) for s in result["sweeps"]],
                    flush=True,
                )
    screen.conn.close()


if __name__ == "__main__":
    main()
