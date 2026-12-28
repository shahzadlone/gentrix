"""End-to-end evidence against a disposable keeper, native provider and real DefraDB."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import socket
import statistics
import subprocess as sp
import tempfile
from time import monotonic, sleep


def wait_for(check, what):
    deadline = monotonic() + 6
    while monotonic() < deadline:
        if value := check():
            return value
        sleep(0.025)
    raise TimeoutError(what)


class Link:
    def __init__(self, root, role="workspace"):
        self.conn = socket.socket(socket.AF_UNIX)
        self.conn.settimeout(8)
        self.conn.connect(str(root / role))
        self.stream = self.conn.makefile("rb")

    def close(self):
        self.stream.close()
        self.conn.close()

    def ask(self, op, **args):
        self.conn.sendall((json.dumps(dict(op=op, **args)) + "\n").encode())
        return json.loads(self.stream.readline())

    def state(self):
        return self.ask("state")["state"]

    def act(self, op, **args):
        if "revision" not in args:
            args["revision"] = self.state()["revision"]
        reply = self.ask(op, **args)
        assert "state" in reply, (op, reply)
        return reply["state"]


class Trial:
    def __init__(self, root, binaries):
        self.root, self.bin = root, binaries
        self.links = []
        self.owner = None
        self.keeper = [binaries / "gentrix-keeper-lab", "-d", root]
        self.app = [binaries / "gentrix-workbench", root]
        self.epoch = sp.check_output([*self.keeper, "start"], text=True).split()[1]

    def link(self, role="workspace"):
        peer = Link(self.root, role)
        self.links.append(peer)
        return peer

    def start(self, bare=False):
        args = [*self.app, "serve", self.epoch, self.bin / "panes"]
        self.owner = sp.Popen(
            args + (["--bare"] if bare else []), stdout=sp.PIPE, text=True
        )
        assert self.owner.stdout.readline().strip() == "ready " + self.epoch
        self.client = self.link()
        return self.client

    def disconnect(self, crash=False):
        if self.owner and self.owner.poll() is None:
            if crash:
                self.owner.kill()
            else:
                self.link().ask("shutdown", owner=self.epoch)
            self.owner.wait(timeout=5)
        for client in self.links:
            client.close()
        self.links.clear()

    def inventory(self):
        return sp.check_output(
            [*self.keeper, "list", self.epoch], text=True
        ).splitlines()[2:]


@contextmanager
def workspace(binaries, volume, count):
    with tempfile.TemporaryDirectory(dir=volume, prefix="gx.") as work:
        root = Path(work)
        (root / "peer").mkdir()
        (root / "home").mkdir()
        with (root / "home/routes.csv").open("w") as stream:
            stream.write(
                "Trail,Region,Distance km,Status\nSkyline,Rainier,8.9,Open\nMaple Pass,Cascades,11.9,Check snow\nCascade Pass,Cascades,12.0,Open\nTolmie Peak,Rainier,9.0,Open\nRialto,Olympic,5.3,Check tides\n"
            )
            for i in range(5, count):
                stream.write(f"Ridge {i},Cascades,{i % 25}.4,Review\n")
        (root / "home/survey.json").write_text(
            '{"team":{"name":"Summit","slope":15},"safe":true}'
        )
        (root / "home/weather.tsv").write_text("Station\tWind\nNorth\tCalm\n")
        t = Trial(root, binaries)
        try:
            yield t
        finally:
            try:
                t.disconnect()
            finally:
                sp.run([*t.keeper, "stop", t.epoch], check=True, stdout=sp.DEVNULL)


def exercise(t):
    profile = {}
    c = t.start(bare=True)
    screen = c.state()
    assert not screen["tools"] and len(screen["panes"]) == 1
    original = t.inventory()[0].split()[10]
    assert "error" in c.ask(
        "launch", tool="files", host="home", revision=screen["revision"]
    )
    registered = c.act("register")
    assert [i["id"] for i in registered["tools"]] == ["files"]
    file = c.act("launch", tool="files", host="home")["panes"][1]
    assert file["target"] == "routes.csv"
    sel = dict(pane=file["id"], pin=file["pin"])
    start = monotonic()
    view = c.act("open", **sel)["panes"][2]
    profile["first_page_ms"] = round((monotonic() - start) * 1000, 2)
    assert view["rows"][0][0] == "Skyline" and view["more"]
    assert view["offset"] == 0 and view["type"] == "table"
    assert len(t.inventory()) == 1
    profile["ptys"] = len(t.inventory())
    pane = view["id"]
    grid = c.act("view", pane=pane, view="grid")["panes"][2]
    assert grid["rows"] == view["rows"] and grid["pin"] == view["pin"]
    nxt = c.act("next", pane=pane)["panes"][2]
    assert nxt["rows"][0][0] == "Ridge 24"
    back = c.act("prev", pane=pane)["panes"][2]
    assert back["rows"] == view["rows"]
    end = c.act("filter", pane=pane, query="Ridge 149999")["panes"][2]
    assert len(end["rows"]) == 1 and end["rows"][0][0] == "Ridge 149999"
    c.act("filter", pane=pane, query="")
    selected = c.act("select", pane=pane, row=1)["panes"][2]
    agent = t.link("inspect")
    rev = c.state()["revision"]
    pin = dict(revision=rev, pane=pane, pin=selected["pin"])
    assert "error" in agent.ask("take", revision=rev)
    assert "error" in agent.ask("read", **pin)
    assert "Maple Pass" not in json.dumps(
        agent.ask("selected", revision=rev, pane=pane)
    )
    c.act("share", **pin)
    reply = agent.ask("read", **pin)
    assert reply["row"] == ["Maple Pass", "Cascades", "11.9", "Check snow"]
    assert "error" in agent.ask("read", **pin)
    profile["shared_row"] = reply["row"]
    grid_text = sp.check_output([*t.app, "show", pane], text=True)
    assert "> Maple Pass" in grid_text and "Skyline" in grid_text
    profile["selected_text"] = next(
        s.rstrip() for s in grid_text.splitlines() if s.startswith("> ")
    )
    c.act("share", **pin)
    c.act("select", pane=pane, row=2)
    assert "error" in agent.ask("read", **pin)
    # Two desktop clients editing one Defra head at exactly the same base.
    d = t.link()
    base = c.state()["revision"]
    with ThreadPoolExecutor(2) as pool:
        tasks = [
            pool.submit(link.ask, "ratio", ratio=ratio, revision=base)
            for link, ratio in ((c, 35), (d, 60))
        ]
        replies = [task.result() for task in tasks]
    (won,) = [r["state"] for r in replies if "state" in r]
    (lost,) = [r["error"] for r in replies if "error" in r]
    assert "stale" in lost and won["revision"] == base + 1
    profile["race"] = {"base": base, "committed": won["revision"], "refused": lost}
    samples = []
    for i in range(20):
        start = monotonic()
        won = c.act("ratio", ratio=39 + i % 3, revision=won["revision"])
        samples.append(round((monotonic() - start) * 1000, 3))
    profile["layout_ms"] = samples
    profile["median_ms"] = round(statistics.median(samples), 3)
    assert "error" in c.ask("copy", revision=won["revision"], **sel)
    c.act("copy", confirmed=True, **sel)
    target = t.root / "peer/routes.csv"
    source = t.root / "home/routes.csv"
    assert target.read_bytes() == source.read_bytes()
    profile["copied"] = target.stat().st_size
    assert "error" in c.ask("copy", revision=won["revision"], confirmed=True, **sel)
    assert target.stat().st_size == profile["copied"]
    # A writer is bound to the connection, not just a number or the draft.
    take = c.act("take")
    assert "error" in d.ask(
        "send", revision=take["revision"], grant=take["grant"], text="echo wrong"
    )
    other = d.act("take")
    assert not c.state()["writer"]
    assert "error" in c.ask(
        "send", revision=take["revision"], grant=take["grant"], text="echo stale"
    )
    sent = d.act(
        "send",
        grant=other["grant"],
        text='printf "connected:%s\\n" "$BASHPID"; read line; printf "reply:%s\\n" "$line"',
    )
    wait_for(
        lambda: f"connected:{original}" in c.state()["panes"][0]["text"],
        "live Bash identity",
    )
    assert sent["revision"] == won["revision"]
    os.kill(sent["provider"], signal.SIGKILL)
    wait_for(lambda: not c.state()["tools"], "provider crash detection")
    assert d.state()["writer"]
    d.act("send", grant=other["grant"], text="kept")
    wait_for(
        lambda: "reply:kept" in c.state()["panes"][0]["text"],
        "live while service offline",
    )
    refreshed = c.act("register")["panes"][2]
    assert refreshed["rows"][refreshed["selected"]][0] == "Cascade Pass"
    # An acknowledged durable layout survives replacement of the coordinator.
    c.act("share", pane=pane, pin=refreshed["pin"])
    t.disconnect(crash=True)
    begin = monotonic()
    c = t.start()
    restored = c.state()
    profile["reopen_ms"] = round((monotonic() - begin) * 1000, 2)
    assert (
        restored["ratio"] == won["ratio"]
        and restored["revision"] == won["revision"]
        and not restored["writer"]
    )
    assert (
        restored["panes"][2]["pin"] == refreshed["pin"]
        and restored["panes"][2]["view"] == "grid"
    )
    assert t.inventory()[0].split()[10] == original
    assert "error" in t.link("inspect").ask(
        "read", revision=restored["revision"], pane=pane, pin=refreshed["pin"]
    )
    # Simulate a power interruption between the keeper park and catalog commit.
    t.disconnect(crash=True)
    sp.run([*t.keeper, "park", "0", t.epoch], check=True)
    c = t.start()
    parked = c.state()
    assert parked["parked"] and not parked["panes"] and not parked["writer"]
    assert "error" in c.ask("take", revision=parked["revision"])
    recovered = c.act("recover")
    assert recovered["panes"][2]["pin"] == refreshed["pin"] and not recovered["writer"]
    profile["restored_row"] = recovered["panes"][2]["rows"][2][0]
    # A changed source must invalidate even an approved, previously selected row.
    c.act("share", pane=pane, pin=refreshed["pin"])
    source.write_text("Name,Flag\nreplacement,false\n")
    stale = t.link("inspect").ask(
        "read", revision=recovered["revision"], pane=pane, pin=refreshed["pin"]
    )
    assert "error" in stale
    assert "error" in c.ask("open", revision=recovered["revision"], **sel)
    profile["replacement_denied"] = True
    c.act("park")
    t.disconnect()
    c = t.start()
    assert c.state()["parked"]
    resumed = c.act("recover")
    assert not resumed["panes"][2]["rows"] and resumed["panes"][2]["selected"] == -1
    assert c.act("refresh", pane=pane)["panes"][2]["rows"] == [["replacement", "false"]]
    assert t.inventory()[0].split()[10] == original
    profile["same_shell"] = True
    profile["catalog_bytes"] = sum(
        p.stat().st_size for p in (t.root / "catalog").rglob("*") if p.is_file()
    )
    return profile


def directories(t):
    nested = t.root / "home/archive"
    nested.mkdir()
    (nested / "one.txt").write_text("hello\n")
    c = t.start()
    view = c.act("launch", host="home", tool="files")["panes"][1]
    pane = view["id"]
    folder = c.act("open", pane=pane, pin=view["pin"])["panes"][1]
    assert folder["target"] == "archive/one.txt"
    text = c.act("open", pane=pane, pin=folder["pin"])["panes"][2]
    assert "hello" in text["rows"][0]
    assert "error" in c.ask(
        "open", revision=c.state()["revision"], pane=text["id"], pin=text["pin"]
    )
    assert len(c.act("close", pane=text["id"])["panes"]) == 2
    assert c.act("up", pane=pane)["panes"][1]["target"] == "archive"
    c.act("filter", pane=pane, query="waiting")
    c.act("unregister")
    result = c.act("register")["panes"][1]
    assert result["rows"] == [] and "filter" in result["actions"]
    assert (
        c.act("filter", pane=pane, query="routes")["panes"][1]["target"] == "routes.csv"
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bin", type=Path)
    p.add_argument("volume", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    with workspace(args.bin.resolve(), args.volume.resolve(), 5) as t:
        directories(t)
    with workspace(args.bin.resolve(), args.volume.resolve(), 150000) as t:
        results = exercise(t)
    print(results)
    args.output.write_text(json.dumps(results, indent=2) + "\n")
