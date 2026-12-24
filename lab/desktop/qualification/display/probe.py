"""Run through run.sh only. Keep raw identifiers, profiles and logs out of the publication."""

import io
import itertools
import json
import os
import subprocess as sp
import sys
from contextlib import contextmanager
from pathlib import Path
from queue import Empty
from time import monotonic, sleep

import run
from PIL import Image, ImageChops

ROOT = Path(os.environ["XDG_RUNTIME_DIR"])
A, B = "HEADLESS-1", "HEADLESS-2"
ROLES = ("work", "review")
CLIENTS = ("qt", "electron", "rune", "rune-ozone")
PAGE = (
    run.PAGE.replace(
        b"width:innerWidth,",
        b"""width:innerWidth,height:innerHeight,dpr:devicePixelRatio,
  screen:[screen.width,screen.height],point:window.point,""",
    )
    .replace(
        b"</style>",
        b"""
body::after { content:""; position:fixed; pointer-events:none; left:24px; top:460px;
  width:128px; height:12px; background:repeating-linear-gradient(to right,#000 0 1px,#fff 1px 2px) }
</style>""",
    )
    .replace(
        b"</script>",
        b"""
addEventListener('pointerdown', e => { window.point=[e.clientX,e.clientY]; });
setInterval(()=>report('sample'),250);
</script>""",
    )
)


def ipc(*args):
    return json.loads(sp.check_output(["swaymsg", "-r", *args], timeout=4))


def command(text):
    if not all(x["success"] for x in ipc(text)):
        raise RuntimeError("compositor command failed")


def tree_nodes(node):
    yield node
    for child in node["nodes"] + node["floating_nodes"]:
        yield from tree_nodes(child)


MODE = os.getenv("GENTRIX_HANDOFF")
HANDOFF = MODE in ("1", "adaptive", "fixed", "headless", "xft")


def window(pid):
    # A privately mounted GTK runtime is launched via bwrap. Sway reports
    # the Wayland peer's outer PID, not the launcher PID.
    for n in tree_nodes(ipc("-t", "get_tree")):
        current = n.get("pid")
        while current and current > 1:
            if current == pid:
                return n
            try:
                current = int(Path(f"/proc/{current}/stat").read_text().rsplit(")", 1)[1].split()[1])
            except FileNotFoundError:
                break
    return None


@contextmanager
def compositor(log):
    config = ROOT / "sway.conf"
    config.write_text("""xwayland disable
default_border none
default_floating_border none
focus_follows_mouse no
mouse_warping none
output HEADLESS-1 mode 1344x900 pos 0 0 scale 1
output HEADLESS-2 mode 1680x1125 pos 1344 0 scale 1.25
""")
    sway = sp.Popen(["sway", "-c", config], stdout=log, stderr=log)
    try:

        def socket(pattern):
            if sway.poll() is not None:
                raise RuntimeError("compositor exited")
            return next((str(p) for p in ROOT.glob(pattern) if p.is_socket()), None)

        os.environ["SWAYSOCK"] = run.wait_for(lambda: socket("sway-ipc.*.sock"), "private IPC")
        os.environ["WAYLAND_DISPLAY"] = os.environ["LAB_WAYLAND"] = run.wait_for(
            lambda: socket("wayland-*"), "private Wayland"
        )
        run.wait_for(lambda: len(ipc("-t", "get_outputs")) == 2, "two outputs")
        with sp.Popen([ROOT / "seat"], stdin=sp.PIPE, stdout=sp.PIPE, stderr=log, text=True) as seat:
            if seat.stdout.readline() != "ok\n":
                raise RuntimeError("virtual input unavailable")
            try:
                yield seat
            finally:
                seat.stdin.close()
    finally:
        sway.terminate()
        sway.wait(timeout=5)


def adapter(client):
    # Desk.attach sets X11 defaults. Override them only in the exec environment,
    # keeping the existing real Rust owner, relay and browser profile setup.
    host = client.split("-")[0].upper()
    flags = " --ozone-platform=wayland" if host in ("ELECTRON", "CEF") else ""
    if host == "CEF" and MODE in ("adaptive", "headless"):
        platform = "headless" if MODE == "headless" else "wayland"
        # GPUI supplies an explicit Wayland preference when there is no X11
        # display. Append the CEF override after that argument.
        flags = f" --ozone-platform={platform} --enable-logging=stderr --vmodule=render_widget_host_view_base=1"
    args = f'"$@"{flags}' if host == "CEF" else f'{flags} "$@"'
    path = ROOT / host
    path.write_text(f'''#!/bin/sh
export QT_QPA_PLATFORM=wayland RUNE_UNIX_BACKEND=wayland
exec "$REAL_{host}" {args}
''')
    path.chmod(0o700)
    os.environ.setdefault("REAL_" + host, os.environ["TRIAL_" + host])
    os.environ["TRIAL_" + host] = str(path)


def prepare(client):
    adapter(client)
    if client == "rune-ozone" or MODE in ("headless", "adaptive"):
        adapter("cef")
    elif "REAL_CEF" in os.environ:
        os.environ["TRIAL_CEF"] = os.environ["REAL_CEF"]
    command(f"focus output {A}")
    command(f"output {B} enable mode 1680x1125 pos 1344 0 scale 1.25")


class Input:
    def __init__(self, seat, offset):
        self.seat = seat
        self.offset = offset

    def event(self, op, a, b=0):
        print(op, a, b, file=self.seat.stdin, flush=True)
        if self.seat.stdout.readline() != "ok\n":
            raise RuntimeError("seat disconnected")

    def click(self, x, y):
        self.event("m", x + self.offset, y)
        sleep(0.05)
        self.event("b", 1)
        sleep(0.035)
        self.event("b", 0)
        sleep(0.08)

    def type(self, text):
        for ch in text:
            code = {"i": 23, "a": 30, "b": 48, "c": 46, "d": 32, "e": 18, "w": 17, "r": 19, "x": 45}[ch]
            self.event("k", code, 1)
            sleep(0.025)
            self.event("k", code, 0)
            sleep(0.025)


def sample(server, event, roles, seconds=1.5):
    deadline = monotonic() + seconds
    found = {}
    while len(found) < len(roles) and monotonic() < deadline:
        try:
            record = server.events.get(timeout=max(0.01, deadline - monotonic()))
        except Empty:
            break
        if record["event"] == event and record["role"] in roles:
            found[record["role"]] = record
    return found


def grab(output, scale):
    data = sp.check_output(["grim", "-t", "ppm", "-s", str(scale), "-o", output, "-"], timeout=5)
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def contrast(image, scale):
    # Sample the central 120 CSS px of the Work ruler, avoiding its edges.
    y = round((66 + 466) * scale)
    row = [image.getpixel((x, y))[1] for x in range(round(268 * scale), round(388 * scale))]
    return {
        "min": min(row),
        "max": max(row),
        "samples": len(row),
        "intermediate": sum(16 < value < 239 for value in row),
        "transitions": sum((a < 128) != (b < 128) for a, b in itertools.pairwise(row)),
    }


def summary(record, initial, expected):
    if not record:
        return None
    return {
        "css": [record["width"], record["height"]],
        "dpr": record["dpr"],
        "screen": record["screen"],
        "point": record.get("point"),
        "same_document": record["id"] == initial.get("id"),
        "profile_marker": record["stored"] == record["role"],
        "draft_ok": record["draft"] == expected,
        "characters": len(record["draft"]),
    }


def processes(desk):
    return [(f["shell"], f["foreground"]) for f in desk.frames]


def stage(desk, seat, output, index, start, out, client):
    node, procs, pages = start
    transition = None
    letters = "abcdeab"
    if HANDOFF and index == 4:
        command(f"output {B} disable")
        run.wait_for(lambda: not any(o["active"] and o["name"] == B for o in ipc("-t", "get_outputs")), "disable B")
        Input(seat, 0).event("w", 1344)
        transition = "disable active output"
    elif HANDOFF and index == 5:
        command(f"output {B} enable mode 2016x1350 pos 1344 0 scale 1.5")
        run.wait_for(lambda: any(o["active"] and o["name"] == B for o in ipc("-t", "get_outputs")), "enable B")
        Input(seat, 0).event("w", 2688)
        transition = "restore at 150%"
    elif index:
        if index == 3:
            command(f"output {B} mode 2688x1800 scale 2")
        command(f"[con_id={node['id']}] move container to output {output}")
        command(f"[con_id={node['id']}] focus")
    sleep(0.55)
    current = window(desk.process.pid)
    arrival = None
    if transition:
        assert current and current["id"] == node["id"]
        arrival = {
            "action": transition,
            "focused": current["focused"],
            "visible": current["visible"],
            "output": "A" if current["rect"]["x"] == 0 else "B",
        }
        # Never type into a background surface. Test the explicit recovery path
        # as well if Sway did not automatically bring the user back.
        moved = current["rect"]["x"] != (0 if output == A else 1344)
        if moved:
            command(f"[con_id={node['id']}] move container to output {output}")
        if moved or not current["focused"] or not current["visible"]:
            command(f"[con_id={node['id']}] focus")
            sleep(0.55)
            current = window(desk.process.pid)
    screen = next(o for o in ipc("-t", "get_outputs") if o["name"] == output)
    scale = screen["scale"]
    if MODE in ("adaptive", "headless"):
        run.send(desk.process, f"density {round(scale * 100)}")
        sleep(0.55)
    x = screen["rect"]["x"]
    assert current and current["rect"]["x"] == x and screen["rect"]["width"] == 1344
    assert screen["rect"]["height"] == 900 and screen["active"]
    result = {
        "output": "A" if output == A else "B",
        "scale": scale,
        "shell": current["shell"],
        "same_window": current["id"] == node["id"],
        "focused": current["focused"],
        "logical": [current["rect"][k] for k in ("width", "height")],
        "mode": [screen["current_mode"][k] for k in ("width", "height")],
    }
    device = Input(seat, x)
    if arrival:
        result["arrival"] = arrival
    if HANDOFF and index:
        assert current["focused"] and current["visible"]
        # Vim owned focus at departure. Exercise the first key *before* a
        # pointer click can hide a lost-focus bug. Undo only a verified edit.
        prefix = letters[:index]
        device.type("x")
        sleep(0.3)
        result["first_key_vim"] = desk.output[0].startswith(prefix + "x# Ridgeline")
        if result["first_key_vim"]:
            device.event("k", 14, 1)
            device.event("k", 14, 0)
            sleep(0.2)
        result["first_key_restored"] = desk.output[0].startswith(prefix + "# Ridgeline")
    # Work and Review: click into the draft, append one character then hit
    # the actual Check button. No injected DOM focus or page mutations.
    server = desk.server
    before = desk.output[0]
    for role, offset, letter in [("work", 0, "w"), ("review", 550, "r")]:
        initial = pages.get(role, {})
        if not initial:
            continue
        device.click(390 + offset, 434)
        device.type(letter)
        device.click(700 + offset, 497)
        rec = sample(server, "check", (role,)).get(role)
        result[role] = summary(rec, initial, letter * (index + 1))
    result["vim_unchanged_by_pages"] = before == desk.output[0]
    device.click(410, 700)
    if not index:
        device.type("i")
    sleep(0.15)
    result["insert"] = "INSERT" in desk.output[0]

    def editor():
        box = tuple(round(v * scale) for v in (250, 610, 850, 685))
        return grab(output, scale).crop(box)

    prior = editor()
    device.type(letters[index])
    sleep(0.3)
    result["vim_prefix"] = desk.output[0].startswith(letters[: index + 1] + "# Ridgeline")
    delta = ImageChops.difference(prior, editor()).convert("L").histogram()
    result["terminal_changed_pixels"] = sum(delta[25:])
    # The agent receives a draft only, never Return. Return to Vim for capture.
    device.click(100, 350)
    device.click(410, 700)
    device.type("xx" + letters[index])
    sleep(0.22)
    draft = "".join("xx" + ch for ch in letters[: index + 1])
    result["codex_draft"] = any(line.rstrip().endswith(draft) for line in desk.output[1].splitlines())
    device.click(100, 290)
    if HANDOFF:
        device.click(410, 700)
    sleep(0.25)
    result["same_pty_processes"] = processes(desk) == procs
    result["vim_after_switch"] = desk.output[0].startswith(letters[: index + 1] + "# Ridgeline")
    while not server.events.empty():
        server.events.get_nowait()
    live = sample(server, "sample", ROLES, 0.7) if pages else {}
    result["sample"] = {r: summary(p, pages.get(r, {}), r[0] * (index + 1)) for r, p in live.items()}
    image = grab(output, scale)
    result["capture"] = list(image.size)
    y = round(69 * scale)
    result["header_pixels"] = [
        sum(image.getpixel((i, y)) == color for i in range(image.width))
        for color in [(65, 229, 140), (118, 183, 255)]
    ]
    result["work_ruler"] = contrast(image, scale)
    image.save(out / f"{client}-{index}.webp", lossless=True, method=2)
    if index == 3 and client != "rune-ozone":
        # Native pixels: bottom of Work including ruler and top of the Vim pane.
        image.crop((480, 920, 1580, 1340)).save(out / f"{client}-detail.webp", lossless=True)
    return result


def trial(client, seat, log, out):
    prepare(client)
    data = {"client": client, "stages": []}
    with run.site(record=True, page=PAGE) as server, run.workspace(server, log) as desk:
        try:
            desk.attach(client.split("-")[0])
        except (RuntimeError, TimeoutError, Empty):
            data["failure"] = "before ready"
            data["exit"] = desk.process.poll()
            return data
        node = run.wait_for(lambda: window(desk.process.pid), "mapped surface")
        pages = sample(server, "ready", ROLES, 4)
        data["ready"] = sorted(pages)
        data["fresh"] = {r: p["previous"] is None for r, p in pages.items()}
        start = node, processes(desk), pages
        if HANDOFF:
            Input(seat, 0).event("w", 2688)
        sequence = (A, B, A, B, A, B, A) if HANDOFF else (A, B, A, B, A)
        for index, output in enumerate(sequence):
            result = stage(desk, seat, output, index, start, out, client)
            data["stages"].append(result)
            print(client, index, result["codex_draft"], result["work_ruler"], flush=True)
        desk.detach()
        data["exit"] = desk.process.returncode
    return data


def main():
    assert not os.getenv("DISPLAY") and os.environ["WLR_BACKENDS"] == "headless"
    out = Path(sys.argv[1])
    data = {"compositor": sp.check_output(["sway", "--version"], text=True).strip(), "trials": []}
    with (out / "compositor.log").open("w") as journal, compositor(journal) as seat:
        for client in sys.argv[2:] or CLIENTS:
            assert client in (*CLIENTS, "gpui", "gtk")
            if MODE in ("adaptive", "headless", "fixed"):
                assert client in ("gpui", "rune")
                os.environ["TRIAL_ADAPTIVE"] = MODE
            with (out / f"{client}.log").open("w") as log:
                data["trials"].append(trial(client, seat, log, out))
            (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
