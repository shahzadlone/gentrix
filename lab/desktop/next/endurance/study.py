"""Repeat timed loads in one integrated workspace. Use measure.sh --endurance."""

import argparse
import json
import os
import sys
from pathlib import Path
from time import monotonic, sleep

DESKTOP = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(DESKTOP / "integrated"), str(DESKTOP)]
from measure import (
    Surface,
    X,
    accessibility,
    attach,
    elapsed,
    page,
    service_process,
    xtest,
)
from motion import gpu_ticks
from qualification.load import study as load
from run import AVAILABLE, PAGE, send, site, wait_for, workspace

CLIENTS = ("electron", "gpui", "gtk", "qt", "rune")
# Use a marker that can only change through guest input. A cursor blink or a
# terminal refresh must not count as a response to the timed key.
DOCUMENT = PAGE.replace(
    b"function report(event){",
    b"""
let ticks=0, hiddenTicks=0, timer=null;
const badge=document.createElement('button');
badge.style.cssText='position:absolute;right:22px;top:62px;width:126px;height:34px;background:#102922;color:white';
badge.textContent='Timer off';
badge.onclick=()=>{
  if(timer===null){
    timer=setInterval(()=>{
      if(document.hidden) hiddenTicks++;
      badge.textContent='Sample '+(++ticks);
    },100);
  }else{
    clearInterval(timer);timer=null;badge.textContent='Timer off';
  }
  report('toggle');
};
const marker=document.createElement('div');
marker.style.cssText='position:absolute;top:66px;left:14px;width:28px;height:24px';
function mark(){marker.style.background=$('draft').value.endsWith('x')?'#ff6040':'#41e58c'}
$('draft').addEventListener('input',mark);mark();
document.body.append(badge,marker);
function report(event){""",
).replace(
    b"event,role,id,previous",
    b"event,role,id,ticks,hiddenTicks,running:timer!==null,previous",
)


def telemetry():
    def values(path, field):
        return [
            (p / field).read_text().strip()
            for p in Path(path).glob("*")
            if (p / field).exists()
        ]

    power = []
    for device in Path("/sys/class/hwmon").glob("*"):
        if (device / "name").read_text().strip() == "amdgpu":
            power.extend(
                p for p in device.glob("power*_average") if os.access(p, os.R_OK)
            )
    zones = [
        p for p in Path("/sys/class/powercap").glob("*") if (p / "energy_uj").exists()
    ]
    return power, {
        "power_supply_scopes": values("/sys/class/power_supply", "scope"),
        "energy_uj_readable": {
            (p / "name").read_text().strip(): os.access(p / "energy_uj", os.R_OK)
            for p in zones
        },
        "amdgpu_power_average": [
            p.with_name(p.name.replace("average", "label")).read_text().strip()
            for p in power
        ],
        "logical_cpus": os.cpu_count(),
        "ticks_per_second": os.sysconf("SC_CLK_TCK"),
    }


def host():
    # The Linux 'some' total is microseconds with at least one waiting task.
    result = {}
    for kind in ("cpu", "memory"):
        path = Path("/proc/pressure", kind)
        if path.exists():
            result[kind] = int(path.read_text().splitlines()[0].split("total=")[1])
    return result


def state(desk):
    return {
        "client": load.sample([desk.process.pid]),
        "owner": load.sample([desk.session.pid]),
    }


def counters(desk):
    gfx, missed = gpu_ticks(desk.process.pid)
    return (
        gfx,
        missed,
        host(),
        load.cpu([desk.process.pid]),
        load.cpu([desk.session.pid]),
        monotonic(),
    )


def measure(desk, power, duration, action=None):
    gfx, missing, pressure, client, owner, start = counters(desk)
    marks, watts = [], []
    for i in range(round(4 * duration)):
        sleep(max(0, start + (i + 0.25) / 4 - monotonic()))
        if power:
            watts.append([int(p.read_text()) / 1e6 for p in power])
        if action:
            marks.append(action(i, elapsed(start)))
    sleep(max(0, start + duration - monotonic()))
    end_gfx, missed, end_pressure, a, b, end = counters(desk)
    dt = end - start
    ids = end_gfx.keys() & gfx.keys()
    result = {
        "seconds": round(dt, 3),
        "client_cpu": load.cpu_rate(client, a, dt),
        "owner_cpu": load.cpu_rate(owner, b, dt),
        "churn": [len(client.keys() ^ a.keys()), len(owner.keys() ^ b.keys())],
        "host_stall_pct": {
            kind: round((end_pressure[kind] - v) / (1e4 * dt), 2)
            for kind, v in pressure.items()
        },
        "gfx_ms_per_s": round(sum(end_gfx[i] - gfx[i] for i in ids) / (1e6 * dt), 2)
        if ids
        else None,
        "gfx_unreadable": missing + missed,
        "watts": watts,
        **state(desk),
    }
    if action:
        result["keys"] = marks
    return result


def timers(screen, desk, docs, enabled):
    # The changing number beneath a held pointer can be replaced before
    # mouseup. Use the stable button padding for both timer transitions.
    for role, x in (("work", 652), ("review", 1202)):
        screen.click(x, 143)
        event = page(desk.server, "toggle", role)
        assert event["id"] == docs[role]["id"] and event["running"] == enabled


def matrix(screen, desk, enabled):
    screen.click(108, 840)
    desk.expect(f"event matrix {int(enabled)}")


def transition(screen, desk, hidden):
    start = monotonic()
    for kind in (X.ButtonPress, X.ButtonRelease):
        xtest.fake_input(screen.conn, kind, 1)
    screen.conn.sync()
    desk.expect(f"event park {int(hidden)}")
    wait_for(lambda: (screen.seam() is None) == hidden, "park/recover header")
    return elapsed(start)


def cycle(screen, desk, docs, count):
    screen.move(1250, 30)
    sleep(0.04)
    pairs = [
        [transition(screen, desk, True), transition(screen, desk, False)]
        for _ in range(count)
    ]
    start = monotonic()
    ticks = load.check(screen, desk, docs)
    return {"park_recover_ms": pairs, "both_drafts_ms": elapsed(start), "ticks": ticks}


def key(screen, desk, docs, index, offset):
    pink = index % 2 == 0
    color = (255, 96, 64) if pink else (65, 229, 140)
    code = screen.conn.keysym_to_keycode(ord("x") if pink else 0xFF08)
    start = monotonic()
    for kind in (X.KeyPress, X.KeyRelease):
        xtest.fake_input(screen.conn, kind, code)
    screen.conn.sync()
    wait_for(lambda: screen.colors(143, {266: color}), "browser edit marker")
    visible = elapsed(start)
    event = page(desk.server, "input", "work")
    assert event["id"] == docs["work"]["id"]
    assert event["draft"] == docs["work"]["draft"] + ("x" if pink else "")
    return {"offset_ms": offset, "visible_ms": visible}


def focus(screen):
    screen.click(390, 434)
    wait_for(lambda: screen.colors(143, {266: (65, 229, 140)}), "base marker")


def controls(screen, desk, docs, power, seconds):
    readings = {}

    def read(label, parked=False):
        before = load.check(screen, desk, docs)
        start = monotonic()
        if parked:
            load.park(screen, desk, True)
        screen.move(40, 50)
        sleep(0.25)
        result = measure(desk, power, seconds)
        if parked:
            load.park(screen, desk, False)
        after = load.check(screen, desk, docs)
        result.update(
            tick_seconds=round(monotonic() - start, 3),
            ticks=[
                [a - b for a, b in zip(new, old)] for new, old in zip(after, before)
            ],
        )
        readings[label] = result

    read("matrix")
    matrix(screen, desk, False)
    read("quiet")
    read("park_quiet", True)
    timers(screen, desk, docs, True)
    read("timer")
    read("park_timer", True)
    matrix(screen, desk, True)
    read("both")
    matrix(screen, desk, False)
    return readings


def start_stream(desk, seconds):
    start = monotonic()
    desk.write(0, f"python3 stream.py {seconds}\r")
    # A previous burst also ends with rows of altitude data. Require a fresh
    # foreground process to have scrolled its predecessor's sentinel away.
    wait_for(
        lambda: (
            desk.frames[0]["foreground"] != desk.frames[0]["shell"]
            and "altitude 1460m" in desk.output[0]
            and "stream complete" not in desk.output[0]
        ),
        "new producer",
    )
    return start, elapsed(start)


def drained(desk, start, seconds):
    wait_for(
        lambda: "stream complete\ngentrix $" in desk.output[0], "producer sentinel"
    )
    assert f"{seconds * 50 - 1:05}.11" in desk.output[0]
    return round((desk.last_change[0] - start) * 1000, 2)


def play(screen, desk, docs, power, args, client, row):
    (desk.work / "stream.py").write_text(load.PRODUCER)
    desk.write(0, "\x1b:q!\r")
    wait_for(
        lambda: not desk.frames[0]["alternate"] and "gentrix $" in desk.output[0],
        "shell after Vim",
    )
    # Fill history first; an empty history growing to its retention limit is
    # not the same thing as a desktop retaining one frame per park cycle.
    desk.write(0, "seq 1 12000\r")
    wait_for(
        lambda: (
            "12000\ngentrix $" in desk.output[0] and desk.frames[0]["history"] >= 9000
        ),
        "history warmup",
    )
    focus(screen)
    # Finish CPU accounting before the producer is reaped. All four 250 ms
    # key slots still fit; an overrun is recorded via churn and elapsed time.
    interval = args.seconds - 0.10
    row["baseline"] = measure(
        desk, power, interval, lambda i, offset: key(screen, desk, docs, i, offset)
    )
    epochs = row["epochs"] = []
    for epoch in range(args.epochs):
        focus(screen)
        start, startup = start_stream(desk, args.seconds)
        capture = epoch == 0
        image = None

        def edit(index, offset, capture=capture):
            nonlocal image
            result = key(screen, desk, docs, index, offset)
            result["streaming"] = (
                "altitude 1460m" in desk.output[0]
                and "stream complete" not in desk.output[0]
            )
            if capture and index == 0:
                image = screen.grab(0, 0, 1344, 900)
            return result

        active = measure(desk, power, interval, edit)
        drain = drained(desk, start, args.seconds)
        history = desk.frames[0]["history"]
        if image:
            image.save(args.dest / f"{client}.webp", lossless=True, method=3)
        recovered = cycle(screen, desk, docs, args.cycles)
        assert (
            "compare routes" in desk.output[1] and "stream complete" in desk.output[0]
        )
        sleep(0.35)
        epochs.append(
            {
                "active": active,
                "first_ms": startup,
                "drained_ms": drain,
                "history": history,
                **recovered,
                "settled": state(desk),
            }
        )
        print(
            client,
            epoch + 1,
            active["client_cpu"],
            epochs[-1]["settled"]["client"]["pss"],
            flush=True,
        )
    timers(screen, desk, docs, False)
    # Change only visibility: no browser timer, typing or Matrix animation.
    for parked, label in ((False, "stream_only"), (True, "park_stream")):
        if parked:
            load.park(screen, desk, True)
        screen.move(40, 50)
        sleep(0.25)
        start, startup = start_stream(desk, args.seconds)
        row[label] = measure(desk, power, interval)
        row[label].update(
            first_ms=startup, drained_ms=drained(desk, start, args.seconds)
        )
    load.park(screen, desk, False)
    load.check(screen, desk, docs)
    screen.move(40, 50)
    sleep(0.35)
    row["end_quiet"] = measure(desk, power, args.idle)
    row["late_quiet"] = measure(desk, power, args.idle)
    load.check(screen, desk, docs)


def journey(screen, log, client, args, power):
    start = monotonic()
    with site(True, DOCUMENT) as server, workspace(server, log) as desk:
        headers, docs = attach(desk, screen, client)
        load.select(screen, load.top(screen))
        screen.click(445, 578)
        desk.expect("event terminal 1")
        screen.click(410, 700)
        screen.keys("compare routes")
        wait_for(lambda: "compare routes" in desk.output[1], "unsent local agent input")
        screen.click(320, 578)
        desk.expect("event terminal 0")
        for role, x in (("work", 390), ("review", 930)):
            screen.click(x, 434)
            docs[role]["draft"] = role + " note"
            screen.keys(docs[role]["draft"])
        row = {
            "headers_ms": headers,
            "controls": controls(screen, desk, docs, power, args.idle),
        }
        initial = [(p["shell"], p["foreground"]) for p in desk.frames]
        play(screen, desk, docs, power, args, client, row)
        assert initial[0][0] == desk.frames[0]["shell"]
        assert initial[1] == (desk.frames[1]["shell"], desk.frames[1]["foreground"])
        assert "compare routes" in desk.output[1]
        seen = load.cpu([desk.process.pid, desk.session.pid])
        row["seconds"] = round(monotonic() - start, 3)
    sleep(0.35)
    states = []
    for pid in seen:
        try:
            states.append(
                Path("/proc", str(pid), "stat").read_text().rsplit(")", 1)[1].split()[0]
            )
        except FileNotFoundError:
            pass
    row.update(live_after_stop=sum(s != "Z" for s in states), zombies=states.count("Z"))
    return row


def button_probe(screen, log, client):
    # The first GTK run lost a timer-stop click. Cross content mutation
    # with hit location, and count both pointer edges independently of click.
    document = PAGE.replace(
        b"function report(event){",
        b"""
const badge=document.createElement('button');
badge.style.cssText='position:absolute;right:22px;top:62px;width:126px;height:34px;background:#102922;color:white';
badge.textContent='Sample 0';
document.body.append(badge);
let ticks=0,down=0,up=0,clicks=0,changes=0,held=0;
setInterval(()=>{
  const value='Sample '+(++ticks);
  if((role==='work')===(up<4)) badge.textContent=value;
  else badge.firstChild.data=value;
},100);
badge.onmousedown=()=>{held=performance.now();down++;changes=ticks};
badge.onmouseup=()=>{
  held=Math.round((performance.now()-held)*10)/10;
  up++;changes=ticks-changes;setTimeout(()=>report('edges'),50)
};
badge.onclick=()=>{clicks++};
function report(event){""",
    ).replace(
        b"event,role,id,previous", b"event,role,id,down,up,clicks,changes,held,previous"
    )
    with site(True, document) as server, workspace(server, log) as desk:
        attach(desk, screen, client)
        load.select(screen, load.top(screen))
        observations = []
        seen = {"work": 0, "review": 0}
        for index in range(4):
            for role, center in (("work", 705), ("review", 1255)):
                for pad in (bool(index % 2), not index % 2):
                    screen.move(center - 53 if pad else center, 143)
                    sleep(0.04)
                    pressed = monotonic()
                    for kind in (X.ButtonPress, X.ButtonRelease):
                        xtest.fake_input(screen.conn, kind, 1)
                        screen.conn.sync()
                        if kind == X.ButtonPress:
                            sleep(0.14)
                    x_ms = elapsed(pressed)
                    event = page(server, "edges", role)
                    assert (
                        event["down"]
                        == event["up"]
                        == index * 2 + 1 + (pad != bool(index % 2))
                    )
                    observations.append(
                        {
                            "role": role,
                            "mutation": "replace"
                            if (role == "work") == (index < 2)
                            else "update",
                            "driver_ms": x_ms,
                            "dom_ms": event["held"],
                            "location": "padding" if pad else "text",
                            "updates": event["changes"],
                            "clicks": event["clicks"] - seen[role],
                        }
                    )
                    seen[role] = event["clicks"]
    return observations


def parking_only(screen, log, client):
    # Repeat with no output flood, DOM timer, Matrix or timed key probes.
    with site(True, DOCUMENT) as server, workspace(server, log) as desk:
        attach_ms, docs = attach(desk, screen, client)
        load.select(screen, load.top(screen))
        matrix(screen, desk, False)
        load.check(screen, desk, docs)
        sleep(0.35)
        roots = [desk.process.pid]
        row = {"headers_ms": attach_ms, "start": load.sample(roots), "blocks": []}
        for _ in range(3):
            cycle(screen, desk, docs, 8)
            sleep(0.35)
            row["blocks"].append(load.sample(roots))
        row["quiet"] = load.idle(roots, 2)
        # A/B/A: keep the real producer and parser running throughout each
        # trial but withhold its grids from the parked client in the middle.
        desk.write(0, "\x1b:q!\r")
        wait_for(
            lambda: not desk.frames[0]["alternate"] and "gentrix $" in desk.output[0],
            "shell after Vim",
        )
        (desk.work / "stream.py").write_text(load.PRODUCER)
        load.park(screen, desk, True)
        for phase in ("delivered", "withheld", "restored"):
            sleep(0.25)
            if phase == "withheld":
                with desk.lock:
                    assert desk.app is desk.process
                    desk.app = None
            start, _ = start_stream(desk, 1)
            row[phase] = load.idle(roots, 0.9)
            row[phase]["drained_ms"] = drained(desk, start, 1)
            if phase == "withheld":
                with desk.lock:
                    desk.app = desk.process
                    send(desk.session, "snapshot")
        load.park(screen, desk, False)
        load.check(screen, desk, docs)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--buttons", action="store_true", help="isolate clicks on changing browser text"
    )
    mode.add_argument(
        "--parking-only", action="store_true", help="isolate retention without the load"
    )
    parser.add_argument("--clients", choices=AVAILABLE, nargs="+", default=CLIENTS)
    parser.add_argument(
        "--epochs", type=int, default=3, help="bounded load/park blocks per client"
    )
    parser.add_argument(
        "--seconds", type=int, default=2, help="PTY stream duration per block"
    )
    parser.add_argument(
        "--idle", type=float, default=1.25, help="duration per idle measurement"
    )
    parser.add_argument(
        "--cycles", type=int, default=8, help="park/recover pairs per block"
    )
    args = parser.parse_args()
    if (
        not __debug__
        or not os.environ.get("DISPLAY")
        or os.environ["DISPLAY"] != os.environ.get("GENTRIX_PRIVATE_DISPLAY")
    ):
        parser.error("use integrated/measure.sh --endurance with assertions enabled")
    if min(args.epochs, args.seconds, args.cycles, args.idle) < 1:
        parser.error("durations and counts must be at least one")
    screen = Surface()
    power, sensors = telemetry()
    data = {
        "backend": os.environ["GENTRIX_BACKEND"],
        "sensors": sensors,
        "config": {
            k: v
            for k, v in vars(args).items()
            if k not in ("dest", "buttons", "parking_only")
        },
        "clients": {},
    }
    order = args.clients if data["backend"] == "gpu" else reversed(args.clients)
    with (
        (args.dest / "private.log").open("w") as log,
        service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
        accessibility(),
    ):
        for client in order:
            if args.buttons:
                data["clients"][client] = button_probe(screen, log, client)
            elif args.parking_only:
                data["clients"][client] = parking_only(screen, log, client)
            else:
                data["clients"][client] = journey(screen, log, client, args, power)
            (args.dest / "results.json").write_text(json.dumps(data, indent=2) + "\n")
    screen.conn.close()


if __name__ == "__main__":
    main()
