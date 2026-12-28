"""Exercise disposable one-row lenses while the real shell stays live."""

from pathlib import Path
from time import monotonic
import json
import shutil
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3] / "workbench"))
from journey import workspace, wait_for


def probe(t):
    c = t.start()
    original = t.inventory()[0].split()[10]
    files = c.act("launch", host="home", tool="files")["panes"][1]
    data = c.act("open", pane=files["id"], pin=files["pin"])["panes"][2]
    pane = data["id"]
    selected = c.act("select", pane=pane, row=1)
    grants = t.link("inspect")
    directory = t.root / "installed"
    directory.mkdir(mode=0o700)
    assert len(t.inventory()) == 1
    host = [t.bin / "lens", t.root, directory]
    outcomes = {}

    def call(op, args, deny=None):
        packet = json.dumps(args) if isinstance(args, dict) else args
        result = sp.run([*host, op, packet], capture_output=True, text=True, timeout=6)
        if deny:
            assert result.returncode and not result.stdout and deny in result.stderr, (
                result
            )
            return
        assert not result.returncode, result.stderr
        return json.loads(result.stdout)

    def choose():
        return {o["recipient"].split(":")[0]: o for o in call("choices", pane)}

    def share(o):
        c.act("share", **o)
        assert grants.ask("selected", **o)["shared"]

    def install(name):
        target = directory / name
        shutil.copyfile(HERE / name, target)
        target.chmod(0o600)
        return target

    assert not choose()
    call("choices", files["id"], "Data pane")
    trail = install("trail.lens")
    offer = choose()["trail"]
    record = install("record.lens")
    both = choose()
    assert list(both) == ["record", "trail"] and both["trail"] == offer
    outcomes["choices"] = list(both)
    for label, old, new, reason in [
        ("duplicate", "", "", "duplicate"),
        ("incompatible", '"protocol":1', '"protocol":2', "unsupported"),
        ("permission", "selection.read-once", "shell.write", "unsupported"),
    ]:
        path = directory / "extra.lens"
        body = record.read_text().replace(old, new)
        path.write_text(body)
        path.chmod(0o600)
        call("choices", pane, reason)
        path.unlink()
        outcomes[label] = "refused"
    call("render", offer, "share")
    share(offer)
    call("render", both["record"], "share")
    assert "error" in grants.ask(
        "read", **{k: v for k, v in offer.items() if k != "recipient"}
    )
    start = monotonic()
    rendered = call("render", offer)
    outcomes["render_ms"] = round((monotonic() - start) * 1000, 2)
    assert rendered["card"]["fields"][1][1] == "11.9 km / 7.39 mi"
    outcomes["trail"] = rendered["card"]
    call("render", offer, "share")
    share(both["record"])
    outcomes["record"] = call("render", both["record"])["card"]
    assert outcomes["record"]["fields"][0] == ["Trail", "Maple Pass"]
    # A capability granted to an old program cannot read on behalf of an update.
    share(offer)
    trail.write_text(trail.read_text() + "\n# release 2\n")
    call("render", offer, "changed")
    upgrade = choose()["trail"]
    call("render", upgrade, "share")
    share(upgrade)
    assert call("render", upgrade)["card"] == rendered["card"]
    trail.unlink()
    assert list(choose()) == ["record"]
    call("render", upgrade, "changed")
    outcomes["upgrade"] = "new approval required"
    # Run a disclosure probe without mounting any project or user directories.
    fixture = directory / "test.lens"

    def package(body):
        fixture.write_text(
            '# gentrix-lens {"protocol":1,"id":"test","accepts":["text/csv"],"requires":["selection.read-once"]}\nimport json, os, sys, time\np=json.load(sys.stdin)\n'
            + body
            + "\n"
        )
        fixture.chmod(0o600)
        o = choose()["test"]
        share(o)
        return o

    check = package(
        'assert sorted(p)==["columns","protocol","row"]\nassert not os.path.exists('
        + repr(str(t.root))
        + ') and not os.path.exists("/home") and not os.getenv("HOME")\nprint(json.dumps({"title":"Selection","fields":[[p["columns"][0],p["row"][0]]] }))'
    )
    assert call("render", check)["card"]["fields"] == [["Trail", "Maple Pass"]]
    outcomes["input"] = ["columns", "protocol", "row"]
    for label, body, reason in [
        (
            "action",
            'print(json.dumps({"title":"Unexpected","fields":[],"command":"run"}))',
            "unknown field",
        ),
        ("oversize", 'print("a"*33000)', "oversize"),
        ("exit", "sys.exit(7)", "failed"),
    ]:
        bad = package(body)
        call("render", bad, reason)
        call("render", bad, "share")
        outcomes[label] = "refused"

    def delayed(body, during, expected):
        o = package(body)
        start = monotonic()
        with sp.Popen(
            [*host, "render", json.dumps(o)], stdout=sp.PIPE, stderr=sp.PIPE, text=True
        ) as child:
            wait_for(
                lambda: not grants.ask("selected", **o)["shared"], "share consumed"
            )
            during()
            out, err = child.communicate(timeout=4)
            assert child.returncode and expected in err and not out, (out, err)
        return round((monotonic() - start) * 1000, 2)

    def shell():
        started = monotonic()
        take = c.act("take")
        c.act("send", grant=take["grant"], text="echo independent")
        wait_for(
            lambda: "\nindependent\n" in c.state()["panes"][0]["text"],
            "shell during blocked lens",
        )
        outcomes["shell_ms"] = round((monotonic() - started) * 1000, 2)

    outcomes["timeout_ms"] = delayed("time.sleep(15)", shell, "timed out")
    slow = 'time.sleep(.24)\nprint(json.dumps({"title":"Delayed","fields":[["Name",p["row"][0]]] }))'
    delayed(slow, fixture.unlink, "discarded late card")
    delayed(slow, lambda: c.act("select", pane=pane, row=2), "discarded late card")
    outcomes["discarded"] = [
        "uninstalled while running",
        "changed selection while running",
    ]
    assert c.state()["revision"] == selected["revision"] + 1
    assert t.inventory()[0].split()[10] == original and len(t.inventory()) == 1
    return outcomes


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    with workspace(
        Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), 5
    ) as instance:
        result = probe(instance)
    print(result)
    Path(sys.argv[3]).write_text(json.dumps(result, indent=2) + "\n")
