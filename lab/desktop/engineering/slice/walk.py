"""Two actual native calls. Only UI gestures can approve them in this trial."""

from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
from time import monotonic

from workspace import Workspace
from native import Gents
from desktop import Desktop
from mobile import Phone
from transport import clients


def binding_controls(home, state):
    rows = home.journal.rows()
    body = json.loads(rows[-1]["body"])
    assert body["proposal"]["question"] == state["question"]
    base = dict(rows=rows, session=home.native.session, epoch=home.shell.rig.epoch)
    tests = dict(
        other_shell=base | dict(epoch="different"),
        other_session=base | dict(session="other"),
        reversed=base | dict(rows=rows[::-1]),
    )
    results = {}
    for key, packet in tests.items():
        reply = json.loads(
            sp.check_output(
                [home.binary], input=json.dumps(packet).encode() + b"\n", env={}
            )
        )
        assert reply == {"result": "mismatch"}
        results[key] = reply["result"]
    return results


def walk(home, ui, phone, server, device):
    started = monotonic()
    marks = []

    def mark(label):
        point = dict(
            label=label,
            ms=round(1000 * (monotonic() - started)),
            records=len(home.journal.db.rows),
        )
        print(point, flush=True)
        marks.append(point)

    desktop = ui.wait("ready", 0, contains="/ridgeline")
    assert phone.status() == "ready"
    ui.shot("start")
    ui.key("r")
    first = ui.wait("pending", 0)
    phone.refresh()
    assert phone.status() == "pending"
    phone.inspect()
    assert phone.status() == "reviewing"
    phone.page.set_viewport_size(dict(width=320, height=690))
    assert phone.page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert phone.page.locator("#value").text_content() == first["fingerprint"]
    phone.shot("small")
    mark("Both clients inspected the first call")
    ui.key("d")
    ui.wait("denied", 2)
    ui.shot("deny")
    # A real stale tap from the other client, not a manufactured HTTP request.
    phone.decide("once")
    assert phone.status() == "stale"
    phone.shot("stale")
    assert home.native.audit()["choices"] == ["deny"]
    mark("Desktop denied; the older phone decision lost")
    phone.page.set_viewport_size(dict(width=390, height=844))
    ui.key("r")
    second = ui.wait("pending", 2)
    ui.shot("review")
    assert (
        first["word"] == second["word"]
        and first["fingerprint"] != second["fingerprint"]
    )
    assert first["question"] != second["question"]
    for wrong in (
        dict(fingerprint=first["fingerprint"]),
        dict(question=first["question"]),
    ):
        msg = (
            dict(
                op="decide",
                question=second["question"],
                fingerprint=second["fingerprint"],
                choice="once",
            )
            | wrong
        )
        assert home.request("phone", msg)["result"] == "stale"
    assert home.request("phone", dict(op="park"))["result"] == "blocked"
    assert home.request("desktop", dict(op="park"))["result"] == "blocked"
    assert home.native.current() and len(home.journal.rows()) == 2
    phone.refresh()
    phone.inspect()
    assert phone.page.locator("#value").text_content() == second["fingerprint"]
    phone.shot("inspect")
    ui.kill()
    mark("Second call; desktop terminated with review open")
    home.cut = True
    phone.decide("once")
    assert phone.status() == "interrupted"
    phone.shot("lost")
    # A timeout by itself is insufficient. Both owner processes must have gone.
    with home.lock:
        assert home.proc is None and home.journal.vm.vm is None
    mark("Native answer sent; owner and storage guest killed before outcome")
    phone.reload()
    assert phone.status() == "interrupted"
    assert phone.page.evaluate("Object.values(sessionStorage)") == [second["question"]]
    restored = home.recover()
    assert (
        restored["phase"] == "uncertain" and restored["question"] == second["question"]
    )
    ui.open()
    ui.wait("uncertain", 3)
    ui.shot("uncertain")
    phone.lookup()
    assert phone.status() == "unknown"
    phone.shot("unknown")
    controls = binding_controls(home, second)
    retry = dict(
        op="decide",
        question=second["question"],
        fingerprint=second["fingerprint"],
        choice="once",
    )
    assert home.request("phone", retry)["result"] == "unknown"
    assert home.request("desktop", dict(op="review"))["result"] == "blocked"
    mark("Three rows: missing outcome, no second dispatch")
    result = home.request("host", dict(op="reconcile"))
    assert result["phase"] == "verified" and result["records"] == 4
    assert home.request("host", dict(op="reconcile"))["result"] == "blocked"
    ui.wait("verified", 4)
    # Throw away even the reconciled in-memory result before asking for the receipt.
    assert home.recover()["phase"] == "verified"
    phone.lookup()
    assert phone.status() == "verified"
    assert (
        phone.page.locator("#value").text_content()
        == result["sha"]
        == sha256(second["word"].encode()).hexdigest()
    )
    assert phone.page.evaluate("sessionStorage.length") == 0
    phone.shot("receipt")
    mark("Fresh native trace and bytes proved the receipt after a second cold boot")
    ui.key("v")
    checked = ui.wait("verified", 4, contains=result["sha"])
    assert checked["shell"] == desktop["shell"] and checked["epoch"] == desktop["epoch"]
    ui.shot("verified")
    ui.key("h")
    frozen = ui.wait("verified", 4, narrow=True)
    assert (
        result["sha"] in frozen["history"] and result["sha"] not in frozen["terminal"]
    )
    ui.shot("history")
    ui.kill()
    with home.lock:
        home.shell.reattach()
    ui.open()
    again = ui.wait("verified", 4, narrow=True)
    assert (
        again["history"] == frozen["history"]
        and again["terminal"] == frozen["terminal"]
    )
    ui.key("l")
    ui.wait("verified", 4, contains=result["sha"])
    mark("Frozen copy and live shell survived a new admission process")
    ui.key("p")
    parked = ui.wait("verified", 4, parked=True)
    assert not parked["terminal"] and not parked["history"]
    ui.shot("parked")
    phone.refresh()
    assert phone.page.locator("#tab").text_content() == "Parked"
    assert home.request("desktop", dict(op="verify"))["result"] == "blocked"
    ui.kill()
    ui.open()
    ui.wait("verified", 4, parked=True)
    ui.key("p")
    resumed = ui.wait("verified", 4, contains=result["sha"])
    assert (
        resumed["shell"] == desktop["shell"]
        and resumed["terminal"] == checked["terminal"]
    )
    ui.shot("restored")
    mark("Resumed original shell with a fresh writer")
    with server.guard:
        del server.enrolled[device]
    assert phone.page.reload().status == 403
    # Count JavaScript sends separately from wire attempts. A request may arrive
    # again on a new TLS connection after the previous one ended with no bytes.
    attempts = [e for e in server.events if e["op"] == "decide"]
    print("Decision deliveries:", attempts)
    assert (
        attempts[0]["question"] == first["question"]
        and attempts[0]["result"] == "stale"
    )
    assert attempts[1]["fetch"] and attempts[0]["fetch"] != attempts[1]["fetch"]
    assert all(
        e["fetch"] == attempts[1]["fetch"]
        and e["question"] == second["question"]
        and e["result"] == "lost"
        for e in attempts[1:]
    )
    assert len({e["channel"] for e in attempts[1:]}) == len(attempts) - 1
    assert [e["result"] for e in home.events if e["op"] == "decide"] == [
        "saved",
        "stale",
        "stale",
        "stale",
        "cut",
        "unknown",
    ]
    assert all(e["tls"] == "TLSv1.3" for e in server.events)
    audit = home.native.audit()
    assert audit["choices"] == ["deny", "once"] and audit["sha"] == result["sha"]
    rows = home.journal.rows()
    assert len(rows) == 4
    return dict(
        target=desktop["target"],
        session=desktop["session"],
        epoch=desktop["epoch"],
        native=audit,
        terminal=home.shell.metrics,
        checks=controls,
        revoked=403,
        timeline=marks,
        events=home.events,
        mobile=server.events,
        boots=home.journal.vm.boots,
        owners=home.boots,
        journal=[
            dict(
                revision=r["revision"],
                reference=r["reference"],
                doc=r["_docID"],
                event=json.loads(r["body"]),
            )
            for r in rows
        ],
    )


def main(stage, gents, model, vt, out):
    if (
        not __debug__
        or not os.getuid()
        or socket.if_nameindex() != [(1, "lo")]
        or os.environ.get("DISPLAY")
    ):
        raise SystemExit("Use the unprivileged isolated runner")
    with ExitStack() as stack:
        native = Gents(stack, gents, model, vt, out)
        home = Workspace(stack, stage, native)
        sock, server, device = stack.enter_context(clients(home))
        ui = stack.enter_context(Desktop(stage / "window", sock, out))
        phone = stack.enter_context(
            Phone(
                "https://" + server.authority, out, Path("phone.pem"), Path("phone.key")
            )
        )
        data = walk(home, ui, phone, server, device)
    (out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
