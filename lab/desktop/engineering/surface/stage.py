"""Offer independent terminal updates with two live guest layers in the same window."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
from time import monotonic, sleep

from PIL import Image, ImageChops
from Xlib import X, XK
from Xlib.ext import xtest

from client import (
    NAMES,
    changes,
    click,
    clipboard,
    near,
    process,
    require_seat,
    running,
    wait_for,
)
from probe import clock, live, ms, resources
from handoff import handoff


def settled(g, row):
    # The static pages can acknowledge a DOM transition before their first useful
    # compositor paint. Re-sample at the SAME size, never replay the edit.
    for _ in range(5):
        previous = g.pixels.copy()
        before = g.state.copy()
        g.resize(g.split)
        assert g.state == before
        if previous == g.pixels and all(
            Image.frombytes("RGBA", (560, 448), data).getextrema()[0][1] > 128
            for data in g.pixels
        ):
            return
        row["unsettled"] += 1
    raise AssertionError("no stable populated pair")


def paint_frame(client, data, side):
    expected = Image.frombytes("RGBA", (560, 448), data).convert("RGB")
    client.post(f"image {side}\n".encode() + data)

    def check():
        actual = client.screen.grab(112 + 560 * side, 408, 560, 448)
        delta = ImageChops.difference(actual, expected)
        return all(hi <= 4 for lo, hi in delta.getextrema())

    wait_for(check, f"guest {side} pixels within four RGB levels", 4)


def guest_frame(client, guest, side):
    paint_frame(client, guest.pixels[side], side)


def pair(c, g, row, left, right):
    g.show([left, right])
    settled(g, row)
    for i, title in enumerate((left, right)):
        label = "Gents · Review" if title == "gents" else "Browser · " + title.title()
        c.post(f"title {i} {label}\n".encode())
        guest_frame(c, g, i)


def tap(c, g, i, what):
    x, y = g.state[i][what]
    click(c.screen, 112 + 560 * i + x, 408 + y)
    event = c.receive("guest")
    assert event == f"guest {i} {x} {y}", (event, i, x, y)
    if what == "link":
        g.click(i, x, y)
        guest_frame(c, g, i)


def type_guest(c, g, i, ch):
    t = monotonic()
    c.keys(ch)
    action = c.receive("guestkey")
    assert action == f"guestkey {i} {ch}", action
    old = g.state[i]["draft"]
    g.key(i, ch)
    assert g.state[i]["draft"] == old + ch
    guest_frame(c, g, i)
    return ms(t)


def guest_trial(c, g, row, root):
    g.reset()
    c.editor(0)
    c.keys("Control_L+a", *"pine")
    original = c.transcript(0)
    row["unsettled"] = 0
    row["electron"] = g.info["electron"]
    pair(c, g, row, "blue", "gold")
    for side, ch in enumerate("ab"):
        tap(c, g, side, "field")
        row["web_ms"].append(type_guest(c, g, side, ch))
    assert [s["draft"] for s in g.state] == ["a", "b"]
    tap(c, g, 0, "link")
    assert g.state[0]["path"] == "/preview" and g.state[1]["path"] == "/edit"
    c.render(root / "profiles.webp")
    tap(c, g, 0, "link")
    assert g.state[0]["path"] == "/edit" and g.state[0]["draft"] == "a"
    cover = b"\x14\x14\x14\xff" * (560 * 448)
    paint_frame(c, cover, 1)
    pair(c, g, row, "blue", "gents")
    tap(c, g, 1, "field")
    for ch in "review":
        row["agent_ms"].append(type_guest(c, g, 1, ch))
    assert g.state[0]["draft"] == "a" and g.state[1]["draft"] == "review"
    before = g.state.copy()
    t = monotonic()
    paint_frame(c, cover, 1)
    g.crash(1)
    assert g.state[1]["pid"] != before[1]["pid"] and g.state[0] == before[0]
    g.key(1, "z", before[1]["lease"])
    assert g.info["denied"] == "stale" and g.state[1]["draft"] == "review"
    settled(g, row)
    guest_frame(c, g, 1)
    row["crash_ms"] = ms(t)
    g.revoke(1)
    g.key(1, "z")
    assert g.info["denied"] == "revoked" and g.state[1]["draft"] == "review"
    g.grant(1)
    before = g.state.copy()
    for side in (0, 1):
        paint_frame(c, cover, side)
    g.park()
    g.key(0, "z")
    assert g.info["denied"] == "parked"
    t = monotonic()
    g.recover()
    settled(g, row)
    for side in (0, 1):
        assert g.state[side]["pid"] != before[side]["pid"]
        assert g.state[side]["lease"] != before[side]["lease"]
        assert g.state[side]["draft"] == ("a", "review")[side]
        guest_frame(c, g, side)
    row["recovery_ms"] = ms(t)
    assert changes(original, c.transcript(0)) < 20
    c.editor(0)
    c.keys("Control_L+a", "Control_L+c")
    row["draft_during_crash"] = clipboard() == "pine"
    c.keys("End")
    c.render(root / "workspace.webp")
    return [c.screen.grab(112 + 560 * i, 408, 560, 448) for i in range(2)]


def offer(c, packets, rate, start):
    times = []
    for i, packet in enumerate(packets):
        delay = start + i / rate - monotonic()
        if delay > 0:
            sleep(delay)
        times.append(ms(start))
        c.post(packet)
    return times


def burst(c, pool, rate, side):
    # Ordered projections are prepared beforehand. The frozen pane must not repaint
    # different text, even while the peer has new output and the user is typing.
    other = c.transcript(1 - side)
    before = c.transcript(side)
    c.editor(1 - side)
    c.keys("Control_L+a", "BackSpace")
    sleep(0.1)
    while not c.events.empty():
        c.events.get_nowait()
    packets = []
    tokens = []
    for n in range(48):
        _, token, _ = c.project(
            f"append {side} Bundle · {rate} Hz   /   {n + 1:02} of 48"
        )
        tokens.append(token)
        packets.append(c.packets[side])
    seen = []
    start = monotonic() + 0.02
    cpu = clock(c.proc.pid)
    writer = pool.submit(offer, c, packets, rate, start)
    at = 0
    latencies = []
    pending = None
    expected = "oak"
    while monotonic() - start < 4:
        point = c.marker(side)
        t = ms(start)
        # Markers repeat in red every 32 samples. Green and blue disambiguate.
        if point in tokens:
            index = tokens.index(point)
            if not seen or seen[-1][0] != index:
                seen.append([index, t])
        if not pending and at < 3 and t >= (at + 1) * 10000 / rate:
            key = c.screen.conn.keysym_to_keycode(XK.string_to_keysym(expected[at]))
            pending = monotonic()
            for event in (X.KeyPress, X.KeyRelease):
                xtest.fake_input(c.screen.conn, event, key)
            c.screen.conn.sync()
            at += 1
        if pending and not c.events.empty():
            msg = c.events.get_nowait()
            if msg == f"edit {1 - side} {expected[:at]}":
                latencies.append(ms(pending))
                pending = None
            else:
                print("intermediate", msg, flush=True)
        if (
            writer.done()
            and near(point, tokens[-1])
            and (len(latencies) == 3 or t > 48000 / rate + 200)
        ):
            break
        sleep(0.0004)
    sent = writer.result(timeout=3)
    cpu_ms = round(1000 * (clock(c.proc.pid) - cpu))
    assert near(c.marker(side), tokens[-1]) and seen and seen[-1][0] == 47, seen[-3:]
    assert all(a[0] < b[0] for a, b in zip(seen, seen[1:]))
    delta = changes(before, c.transcript(side))
    peer = changes(other, c.transcript(1 - side))
    c.keys("Control_L+a", "Control_L+c")
    draft = clipboard()
    return dict(
        rate=rate,
        side=side,
        sent=sent,
        seen=seen,
        keys=latencies,
        cpu_ms=cpu_ms,
        changed=delta,
        peer=peer,
        typed=draft == expected,
    )


def run(c, g, root, row, log, reverse):
    row["start"] = resources(c.proc.pid)
    row["phase"] = "copy"
    original = c.transcript(0)
    c.copy(row)
    row["phase"] = "navigation"
    c.navigation(row, original)
    row["phase"] = "guests"
    guests = guest_trial(c, g, row, root)
    row["phase"] = "motion"
    with ThreadPoolExecutor(max_workers=1) as pool:
        for rate in [240, 120, 60] if reverse else [60, 120, 240]:
            for side in [1, 0] if reverse else [0, 1]:
                result = burst(c, pool, rate, side)
                row["bursts"].append(result)
                print(
                    rate,
                    side,
                    len(result["seen"]),
                    result["keys"],
                    result["typed"],
                    result["peer"],
                    flush=True,
                )
    row["end"] = resources(c.proc.pid)
    row["guest_changes"] = [
        changes(im, c.screen.grab(112 + 560 * i, 408, 560, 448))
        for i, im in enumerate(guests)
    ]
    c.render(root / "motion.webp")
    if os.environ["DISPLAY"] == ":754":
        row["phase"] = "reconnect"
        row["mobile"] = handoff(c, root, log)
    row["phase"] = "complete"


def main(out, release, keeper, *names):
    require_seat()
    assert os.environ["DISPLAY"] in (":754", ":842")
    mode = out / "mode.json"
    results = {
        "mode": json.loads(mode.read_text()) if mode.exists() else None,
        "rows": {},
    }
    with (
        (out / "private.log").open("w") as log,
        process(live.command(), log) as provider,
    ):
        g = live.Live(provider)
        for i, name in enumerate(names or NAMES):
            root = out / name
            root.mkdir()
            row = results["rows"][name] = dict(
                phase="startup", bursts=[], web_ms=[], agent_ms=[]
            )
            try:
                with running(root, release.parent, keeper, name, log) as c:
                    run(
                        c,
                        g,
                        root,
                        row,
                        log,
                        (i + int(os.environ["DISPLAY"] == ":842")) % 2,
                    )
            finally:
                (out / "results.json").write_text(
                    json.dumps(results, separators=(",", ":")) + "\n"
                )
                print(name, row["phase"], flush=True)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), *sys.argv[4:])
