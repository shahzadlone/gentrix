"""Record comparable integrated desktop journeys. Only run from measure.sh."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from queue import Empty
from time import monotonic, sleep

from PIL import ImageChops
from run import AVAILABLE, CLIENTS, HERE, site, wait_for, workspace
from Xlib import X, display
from Xlib.ext import xtest

sys.path.insert(0, str(HERE.parent))
from input.probe import accessibility, focus_window, service_process, tree, type_keys
from motion import gpu_ticks
from trial import BLUE, MINT, Screen, elapsed, resources


class Surface(Screen):
    def __init__(self, width=1344):
        self.conn = display.Display(os.environ["DISPLAY"])
        self.root = self.conn.screen().root
        g = self.root.get_geometry()
        if (g.width, g.height, g.depth) != (width, 900, 24):
            raise ValueError(f"requires the isolated {width}x900x24 screen")

    def capture(self, path):
        self.grab(0, 0, 1344, 900).save(path, lossless=True, method=3)

    def move(self, x, y):
        xtest.fake_input(self.conn, X.MotionNotify, x=x, y=y)
        self.conn.sync()

    def seam(self):
        pixels = self.grab(240, 68, 1100, 1)
        if pixels.getpixel((16, 0)) != MINT or pixels.getpixel((1080, 0)) != BLUE:
            return None
        raw = pixels.tobytes()
        edge = raw.find(bytes(BLUE) * 10) // 3
        return edge if edge > 0 and raw[24 : (edge - 7) * 3] == bytes(MINT) * (edge - 15) else None

    def drag(self):
        self.move(790, 310)
        sleep(0.08)
        xtest.fake_input(self.conn, X.ButtonPress, 1)
        self.conn.sync()
        sleep(0.06)
        start = monotonic()
        samples, issued = [], []
        for step in range(1, 25):
            issued.append(elapsed(start))
            self.move(790 + step * 5, 310)
            deadline = start + step / 60
            while True:
                samples.append([elapsed(start), self.seam()])
                if monotonic() >= deadline:
                    break
                sleep(0.003)
        xtest.fake_input(self.conn, X.ButtonRelease, 1)
        self.conn.sync()
        released = monotonic()
        wait_for(lambda: self.seam() in (670, 671), "visible 670 px split", 4)
        return {
            "samples": samples,
            "issued": issued,
            "duration_ms": round(1000 * (released - start), 1),
            "settle_ms": elapsed(released),
            "distinct": len({(w - 550 + 2) // 5 for _, w in samples if w is not None and 553 <= w <= 672}),
            "width": self.seam(),
        }

    def keys(self, text):
        type_keys(self, [k if k != " " else "space" for k in text])

    def terminal(self):
        return self.grab(250, 600, 1050, 282)


def cpu_sample(pid):
    todo = [pid]
    ticks = {}
    while todo:
        pid = todo.pop()
        if pid in ticks:
            continue
        root = Path("/proc") / str(pid)
        try:
            fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
            ticks[pid] = int(fields[11]) + int(fields[12])
            for file in (root / "task").glob("*/children"):
                todo.extend(map(int, file.read_text().split()))
        except (FileNotFoundError, ProcessLookupError):
            continue
    return ticks


def idle(screen, pid):
    screen.move(40, 50)
    sleep(0.25)
    initial = cpu_sample(pid)
    start = monotonic()
    previous = None
    changed = 0
    for i in range(25):
        sleep(max(0, start + i / 24 - monotonic()))
        frame = screen.grab(12, 450, 206, 280).tobytes()
        changed += previous is not None and previous != frame
        previous = frame
    final = cpu_sample(pid)
    seconds = monotonic() - start
    delta = sum(final[k] - initial[k] for k in final.keys() & initial.keys())
    return {
        "changed": changed,
        "seconds": round(seconds, 3),
        "cpu_pct": round(delta * 100 / os.sysconf("SC_CLK_TCK") / seconds, 2),
        "processes_changed": initial.keys() != final.keys(),
    }


def page(server, kind, role=None):
    until = monotonic() + 5
    while monotonic() < until:
        try:
            value = server.events.get(timeout=until - monotonic())
        except Empty:
            break
        if value["event"] == kind and (not role or value["role"] == role):
            return value
    raise TimeoutError(f"no {kind} from {role}")


def attach(desk, screen, name):
    start = monotonic()
    desk.attach(name)
    wait_for(lambda: focus_window(screen), "no desktop window")
    # No WM on these servers. Place the actual client at the same root origin;
    # otherwise a toolkit's X11 frame inset becomes a false drag-width error.
    win = screen.conn.get_input_focus().focus
    geometry = win.get_geometry()
    if geometry.x or geometry.y or geometry.border_width:
        win.configure(x=0, y=0, border_width=0)
        screen.conn.sync()
    wait_for(lambda: screen.seam() and abs(screen.seam() - 550) <= 6, "both browser headers")
    headers = elapsed(start)
    pages = [page(desk.server, "ready") for _ in range(2)]
    assert {p["role"] for p in pages} == {"work", "review"}
    assert all(p["stored"] == p["role"] for p in pages)
    sleep(0.25)
    return headers, {p["role"]: p for p in pages}


def snapshot(bus):
    nodes, unknown = tree(bus)
    fields = {name for _, name, _, _ in nodes if name in ("Work draft", "Review draft")}
    return {
        "nodes": len(nodes) - 1,
        "fields": sorted(fields),
        "unavailable": len(unknown),
        "editor": any(
            "Skyline Trail" in (value or "") and "TRAILS" in value
            for _, name, _, text in nodes
            for value in (name, text)
        ),
        "roles": sorted({role for role, _, _, _ in nodes[1:]}),
    }


def journey(desk, screen, bus, name, path, first, compose):
    result = {"client": name}
    server = desk.server
    initial = [(p["shell"], p["foreground"]) for p in desk.frames]
    assert all(a != b and b > 0 for a, b in initial)
    result["headers_ms"], pages = attach(desk, screen, name)
    assert all(not p["previous"] for p in pages.values())
    pid = desk.app.pid
    result["live"] = resources(pid)
    result["runtime"] = resources(desk.session.pid)
    if first:
        screen.capture(path / "editor.webp")
        result["accessibility"] = snapshot(bus)
    result["matrix"] = idle(screen, pid)
    screen.click(108, 840)
    desk.expect("event matrix 0")
    result["off"] = idle(screen, pid)
    print(name, "sidebar changes on/off:", result["matrix"]["changed"], result["off"]["changed"], flush=True)
    assert result["matrix"]["changed"] and not result["off"]["changed"], "Matrix visibility"
    screen.click(108, 840)
    desk.expect("event matrix 1")
    screen.click(168, 222)
    desk.expect("event inbox 1")
    screen.click(100, 350)
    desk.expect("event terminal 1")
    screen.click(410, 700)
    screen.keys("compare routes")
    wait_for(lambda: "compare routes" in desk.output[1], "agent input")
    assert "compare routes" not in desk.output[0]
    sleep(0.18)
    if first:
        screen.capture(path / "agent.webp")
    screen.click(60, 222)
    desk.expect("event inbox 0")
    screen.click(100, 290)
    desk.expect("event terminal 0")
    screen.click(410, 700)
    type_keys(screen, ["Shift_L+a"])
    wait_for(lambda: "INSERT" in desk.output[0], "Vim insert mode")
    screen.keys(" ")
    result["echo_ms"] = []
    result["pixels_ms"] = []
    text = ""
    sleep(0.12)
    for ch in "alpine":
        text += ch
        old = screen.terminal()
        start = monotonic()
        code = screen.conn.keysym_to_keycode(ord(ch))
        for ev in (X.KeyPress, X.KeyRelease):
            xtest.fake_input(screen.conn, ev, code)
        screen.conn.sync()
        wait_for(
            lambda prior=old: ImageChops.difference(prior, screen.terminal()).getbbox(), "terminal repaint"
        )
        result["pixels_ms"].append(elapsed(start))
        wait_for(lambda suffix=text: desk.output[0].splitlines()[0].endswith(suffix), "Vim echo")
        result["echo_ms"].append(round((desk.last_change[0] - start) * 1000, 2))
    assert "alpine" not in desk.output[1]
    before = desk.output.copy()
    for role, x, value in [("work", 390, "keep the title"), ("review", 930, "check the map")]:
        screen.click(x, 434)
        screen.keys(value + "x")
        type_keys(screen, ["BackSpace"])
        screen.click(700 if role == "work" else 1250, 497)
        report = page(server, "check", role)
        assert report["draft"] == value and report["id"] == pages[role]["id"], report
        pages[role]["draft"] = value
    assert desk.output == before, "browser keys reached a terminal"
    if compose:
        screen.click(390, 434)
        type_keys(screen, ["acute", "e"])
        screen.click(700, 497)
        note = page(server, "check", "work")["draft"]
        result["composed"] = "é" in note
        pages["work"]["draft"] = note
    gpu_start, _ = gpu_ticks(pid)
    result["drag"] = screen.drag()
    desk.expect("event split 670")
    gpu_end, _ = gpu_ticks(pid)
    result["gfx_ms"] = round(
        sum(gpu_end[k] - gpu_start[k] for k in gpu_start.keys() & gpu_end.keys()) / 1e6, 2
    )
    sleep(0.16)
    if first:
        screen.capture(path / "split.webp")
    result["busy"] = resources(pid)
    screen.click(1250, 30)
    desk.expect("event park 1")
    wait_for(lambda: screen.seam() is None, "park did not hide pages")
    screen.keys("hidden")
    sleep(0.12)
    assert desk.output == before, "parked input leaked"
    # A live producer changes the PTY while its UI is hidden, without saving the Vim buffer.
    desk.write(0, " parked")
    wait_for(lambda: "alpine parked" in desk.output[0], "hidden PTY stopped")
    result["parked"] = resources(pid)
    if first:
        screen.capture(path / "park.webp")
    screen.move(1250, 30)
    start = monotonic()
    for button in (X.ButtonPress, X.ButtonRelease):
        xtest.fake_input(screen.conn, button, 1)
        screen.conn.sync()
    desk.expect("event park 0")
    wait_for(lambda: screen.seam() in (670, 671), "lost split after recover")
    result["recover_ms"] = elapsed(start)
    for role, x, width in [("work", 825, 670), ("review", 1250, 430)]:
        screen.click(x, 497)
        check = page(server, "check", role)
        for field in ("draft", "stored", "id"):
            assert check[field] == pages[role][field], (role, field, check[field])
        assert check["width"] == width, check
    assert "alpine parked" in desk.output[0] and "compare routes" in desk.output[1]
    if first:
        screen.capture(path / "recovered.webp")
    desk.detach()
    wait_for(lambda: screen.seam() is None, "old client remained visible")
    desk.write(0, " again")
    wait_for(lambda: "alpine parked again" in desk.output[0], "PTY stopped with client")
    result["reopen_ms"], reopened = attach(desk, screen, name)
    assert all(reopened[r]["id"] != pages[r]["id"] and not reopened[r]["draft"] for r in pages)
    result["profile_return"] = [r for r in ("work", "review") if reopened[r]["previous"] == r]
    assert initial == [(p["shell"], p["foreground"]) for p in desk.frames]
    assert "compare routes" in desk.output[1]
    screen.click(410, 700)
    screen.keys(" live")
    wait_for(lambda: "alpine parked again live" in desk.output[0], "reattached input")
    sleep(0.14)
    if first:
        screen.capture(path / "reattached.webp")
    type_keys(screen, ["Escape", "Shift_L+semicolon", "q", "Shift_L+1", "Return"])
    wait_for(lambda: not desk.frames[0]["alternate"] and "gentrix $" in desk.output[0], "Vim exit")
    assert "alpine" not in (desk.work / "trails.py").read_text()
    screen.keys("echo summit")
    type_keys(screen, ["Return"])
    wait_for(lambda: "\nsummit\n" in desk.output[0], "shell execution")
    result.update(
        same_pty=True, real_shell=True, preserved_drafts=2, split_restored=True, replacement_drafts=0
    )
    desk.detach()
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--clients", nargs="+", choices=AVAILABLE, default=CLIENTS)
    args = p.parse_args()
    if not __debug__ or args.rounds < 1 or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]:
        p.error("use measure.sh with assertions on a private display")
    compose = os.environ["GENTRIX_BACKEND"] == "xvfb"
    if compose:
        subprocess.run(["setxkbmap", "-layout", "us", "-variant", "intl"], check=True)
    screen = Surface()
    with service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"), accessibility() as bus:
        for turn in range(args.rounds):
            start = turn % len(args.clients)
            for name in args.clients[start:] + args.clients[:start]:
                path = args.output / f"{turn + 1}-{name}"
                path.mkdir()
                with (
                    (path / "client.log").open("w") as log,
                    site(True) as server,
                    workspace(server, log) as desk,
                ):
                    try:
                        record = journey(desk, screen, bus, name, path, turn == 0, compose)
                        record.update(round=turn + 1, backend=os.environ["GENTRIX_BACKEND"])
                        (path / "record.json").write_text(json.dumps(record) + "\n")
                        print(
                            path.name,
                            record["headers_ms"],
                            record["live"]["pss_mib"],
                            record["drag"]["distinct"],
                            record["recover_ms"],
                            flush=True,
                        )
                    except Exception:
                        screen.capture(path / "failure.webp")
                        print(
                            "last editor row:",
                            desk.output[0].splitlines()[:1],
                            "agent draft:",
                            "compare routes" in desk.output[1],
                            file=sys.stderr,
                        )
                        raise
    screen.conn.close()


if __name__ == "__main__":
    main()
