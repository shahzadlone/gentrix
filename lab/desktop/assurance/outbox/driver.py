"""Kill both TLS peers. Inspect two stores and actual release pixels independently."""

import argparse
import json
import os
import signal
import subprocess as sp
import sys
import traceback
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from sender import connect, draft, initialize, isolated, selected

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from boundaries.checkpoint.probe import compare
from inbox import initialize as inbox
from inbox import store
from probe import BASE, call, identities, receive, service
from study import CLIENTS, Host, Surface, command, process

RIDGE = {k: v for k, v in BASE.items() if k not in ("id", "place")}
EDIT = dict(RIDGE, text="Review the forest route instead")
VALE = dict(RIDGE, recipient="Jules", generation=8, text="Check the valley route")
# #2 is a fresh, valid submission from the second worktree, not a replay.
CUTS = [
    (1, "before", "open"),
    (3, "after", "revoked"),
    (4, "before", "expired"),
    (5, "before", "revoked"),
    (6, "after", "disconnected"),
]


def setup(root, other, log):
    root.mkdir()
    other.mkdir()
    inbox(root)
    inbox(other)
    # Two independent inboxes on the same Studio trust domain. Both accept
    # Gents, so a bug which rebuilt the request from current focus could land.
    client = identities(root, log)["Gents"]
    for file in ("studio.pem", "studio.key", "ca.pem"):
        os.link(root / file, other / file)
    with closing(store(other)) as db, db:
        db.execute(
            "UPDATE route SET place='Studio / Vale', recipient='Jules', generation=8"
        )
    sp.run(["git", "init", "-q", "-b", "Ridge", "Ridge"], cwd=root, check=True)
    sp.run(
        ["git", "worktree", "add", "-q", "--orphan", "-b", "Vale", "../Vale"],
        cwd=root / "Ridge",
        check=True,
    )
    for tree, review in (("Ridge", RIDGE), ("Vale", VALE)):
        (root / tree / "review.json").write_text(json.dumps(review))
    return client


@contextmanager
def sender(root, log):
    with sp.Popen(
        [sys.executable, str(HERE / "sender.py"), str(root)],
        stdin=sp.PIPE,
        stdout=sp.PIPE,
        stderr=log,
        text=True,
    ) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=4)


def panel(title, heading, subtitle, rows, color):
    image = Image.new("RGBA", (560, 448), "#0b1411")
    pen = ImageDraw.Draw(image)
    body = ImageFont.truetype("DejaVuSans.ttf", 17)
    large = ImageFont.truetype("DejaVuSans.ttf", 24)
    mono = ImageFont.truetype("DejaVuSansMono.ttf", 15)
    pen.text((26, 24), title, color, mono)
    pen.text((24, 70), heading, "#eefaf4", large)
    pen.text((26, 115), subtitle, "#b2c8bd", body)
    for i, (left, right) in enumerate(rows):
        y = 167 + i * 65
        pen.line((24, y, 535, y), "#224139")
        pen.text((26, y + 21), left, "#edf9f5", body)
        pen.text((530, y + 22), right, color, mono, anchor="ra")
    return image


class Journey:
    def __init__(self, args, host, row, log):
        self.out, self.host, self.row, self.log = args.out, host, row, log
        self.root = Path.home() / row["client"]
        self.other = self.root.with_name(self.root.name + "-vale")
        self.client = setup(self.root, self.other, log)
        self.expected = {"Ridge": [], "Vale": []}

    def audit(self):
        # Compare every byte-bearing field with the submission fixture, not
        # just an ID or a count. Neither sender nor display performs this check.
        pending = {}
        for key, payload, state in self.db.execute("SELECT * FROM outbox ORDER BY id"):
            request = dict(json.loads(payload), id=key)
            tree = "Vale" if key == 2 else "Ridge"
            original = {1: RIDGE, 2: VALE}.get(key, EDIT)
            assert request == dict(original, id=key, place="Studio / " + tree)
            pending[key] = request, state
        seen = {}
        for tree, root in [("Ridge", self.root), ("Vale", self.other)]:
            seen[tree] = []
            with closing(store(root)) as db:
                for actor, key, payload in db.execute(
                    "SELECT * FROM inbox ORDER BY id"
                ):
                    envelope = json.loads(payload)
                    assert actor == "Gents" and envelope == pending[key][0]
                    assert envelope["place"] == "Studio / " + tree
                    seen[tree].append(key)
        assert seen == self.expected
        return pending, seen

    def show(self, label, key, expected, note):
        self.row["stage"] = label
        tree = selected(self.db)
        active = draft(self.root, tree)
        pending, seen = self.audit()
        request, state = pending[key] if key else (active, "ready")
        assert state == expected
        left = panel(
            f"ACTIVE    /    {tree}  →  {active['recipient']}",
            (f"#{key:02}    " if key else "")
            + {
                "unknown": "Delivery unknown",
                "held": "Review before retry",
                "ready": "Send a review?",
            }.get(state, state.capitalize()),
            note,
            [
                ("Original worktree", request["place"]),
                ("Recipient", request["recipient"]),
                (request["text"], ""),
                ("Outbox", f"{len(pending)} saved"),
            ],
            "#f4c689" if state in ("unknown", "held") else "#60e5aa",
        )
        rows = [
            (f"{tree}    /    {pending[i][0]['recipient']}", f"#{i:02} queued")
            for tree in seen
            for i in seen[tree]
        ]
        right = panel(
            "TEST OBSERVER    /    STUDIO",
            f"{len(rows)} inbox entries" if len(rows) != 1 else "1 inbox entry",
            "Direct database read · not a sender receipt",
            rows,
            "#9cc7fd",
        )
        fields = [
            "560",
            "Peer review",
            "Private TLS 1.3",
            "Gents",
            "Robin",
            "Jules",
            "Audit",
            *([""] * 22),
            "Gentrix    /    Outbox",
            "Private worktrees   ·   No live agent",
            *([""] * 13),
        ]
        self.host.paint(fields, [left.tobytes(), right.tobytes()])
        drift, reads = compare(self.host.screen, [left, right], [None, None], 560)
        self.row["frames"][label] = {
            "active": tree,
            "states": [s for _, s in pending.values()],
            "inbox": seen,
            "drift": drift,
            "reads": reads,
        }
        if self.row["client"] == "qt" or any(drift):
            self.host.screen.grab(224, 60, 1120, 448).save(
                self.out / f"{self.row['client']}-{label}.webp", lossless=True
            )

    def press(self, key):
        self.row["stage"] = f"#{self.case['id']} key {key}"
        self.case["keys"].append(self.host.press(key))

    def switch(self, tree):
        self.press("1" if tree == "Ridge" else "2")
        with self.db:
            self.db.execute("UPDATE workspace SET tree=?", (tree,))

    def action(self, key, port, expected, paused=None):
        self.press(key)
        message = [
            "send" if key == "Return" else "recover",
            {"Ridge": port, "Vale": self.vale},
        ]
        self.actor.stdin.write(json.dumps(message) + "\n")
        self.actor.stdin.flush()
        if paused:
            self.case["at_switch"] = receive(paused)
            assert self.case["at_switch"] == "eligible"
            self.switch("Vale")
            paused.stdin.write("continue\n")
            paused.stdin.flush()
        events = json.loads(receive(self.actor))
        self.case["calls"].extend(events)
        assert events == expected, events

    def restart(self):
        self.actor.kill()
        code = self.actor.wait(timeout=4)
        self.case["sender_exits"].append(code)
        assert code == -signal.SIGKILL
        self.actor = self.stack.enter_context(sender(self.root, self.log))

    def controls(self, port):
        # Separate, deliberate test injections using the same client identity.
        for target, body, expect in [
            (port, BASE, "recorded"),
            (port, dict(BASE, text="Changed"), "conflict"),
            (self.vale, BASE, "not granted"),
        ]:
            reply, _ = call(self.client, target, body)
            self.case["controls"].append(reply)
            assert reply == expect

    def trial(self, key, phase, grant):
        self.case = {
            "id": key,
            "phase": phase,
            "grant": grant,
            "keys": [],
            "calls": [],
            "sender_exits": [],
            "controls": [],
        }
        self.row["cases"].append(self.case)
        with closing(store(self.root)) as db, db:
            db.execute("UPDATE route SET allowed=1, until=unixepoch()+3600")
        with service(self.root, self.log, phase) as (receiver, closed_port):
            self.action("Return", closed_port, [[key, "Ridge", "deliver", "unknown"]])
            assert receive(receiver) == phase
            self.case["receiver_exit"] = receiver.wait(timeout=4)
            assert self.case["receiver_exit"] == -signal.SIGKILL
        if phase == "after":
            self.expected["Ridge"].append(key)
        self.restart()
        self.switch("Vale")
        if key == 1:
            # The original file has changed. Retrying must NOT reopen it.
            (self.root / "Ridge/review.json").write_text(json.dumps(EDIT))
        offline = [[key, "Ridge", "lookup", "offline"]]
        self.action("r", closed_port, offline)
        self.show(
            f"{key}-offline", key, "unknown", "Offline · no receipt · do not send again"
        )
        if grant == "disconnected":
            self.restart()
            self.action("r", closed_port, offline)
            # Prove the restored inbox answers independently. Do not hand its
            # new endpoint or this control receipt to the recovering sender.
            with service(self.root, self.log) as (_, port):
                receipt, _ = call(
                    self.client, port, dict(EDIT, place=BASE["place"], id=key), "lookup"
                )
                self.case["controls"].append(receipt)
                assert receipt == "recorded"
            self.show(
                f"{key}-unresolved",
                key,
                "unknown",
                "Restarted again · still no receipt",
            )
            return
        with closing(store(self.root)) as db, db:
            if grant == "revoked":
                db.execute("UPDATE route SET allowed=0")
            if grant == "expired":
                db.execute("UPDATE route SET until=0")
        with service(self.root, self.log) as (_, port):
            lookup = [
                key,
                "Ridge",
                "lookup",
                "recorded" if phase == "after" else "absent",
            ]
            self.action("r", port, [lookup])
            if phase == "after":
                self.show(
                    f"{key}-recorded",
                    key,
                    "recorded",
                    "Existing receipt · no new delivery",
                )
                self.switch("Ridge")
                return
            self.show(
                f"{key}-held",
                key,
                "held",
                "No receipt · return to the original worktree first",
            )
            if key == 1:
                self.action("Return", port, [[2, "Vale", "deliver", "queued"]])
                self.expected["Vale"].append(2)
                self.show(
                    "2-queued", 2, "queued", "Separate request · not a redirected retry"
                )
                self.switch("Ridge")
                with service(self.root, self.log, "pause") as (paused, temporary):
                    self.action("r", temporary, [lookup], paused)
                self.show("1-race", 1, "held", "Worktree switched during the lookup")
            self.switch("Ridge")
            reply = {"open": "queued", "revoked": "not granted", "expired": "expired"}[
                grant
            ]
            self.action("r", port, [lookup, [key, "Ridge", "deliver", reply]])
            if key == 1:
                self.expected["Ridge"].append(key)
                self.controls(port)
            self.show(
                f"{key}-result",
                key,
                reply,
                "Original text · original recipient"
                if key == 1
                else "Permission changed · no new inbox entry",
            )

    def run(self):
        with ExitStack() as self.stack:
            self.db = self.stack.enter_context(closing(connect(self.root)))
            initialize(self.db)
            self.actor = self.stack.enter_context(sender(self.root, self.log))
            _, self.vale = self.stack.enter_context(service(self.other, self.log))
            self.show("ready", 0, "ready", "Save the original review before connecting")
            for cut in CUTS:
                self.trial(*cut)


def run(args):
    screen = Surface()
    data = {}
    with closing(screen.conn), (args.out / "private.log").open("w") as log:
        for name in args.clients or CLIENTS:
            row = data[name] = {
                "client": name,
                "stage": "start",
                "frames": {},
                "cases": [],
            }
            try:
                with process(command(name, args.release), log) as proc:
                    Journey(args, Host(screen, proc), row, log).run()
                row["stage"] = "complete"
            except (
                OSError,
                RuntimeError,
                sp.SubprocessError,
                ValueError,
                AssertionError,
            ) as exc:
                row["error"] = type(exc).__name__
                traceback.print_exc(file=log)
            log.flush()
            print(
                name,
                row["stage"],
                row.get("error", ""),
                sum(not any(f["drift"]) for f in row["frames"].values()),
                flush=True,
            )
            (args.out / "results.json").write_text(
                json.dumps(data, separators=(",", ":")) + "\n"
            )
    return any(r["stage"] != "complete" for r in data.values())


if __name__ == "__main__":
    if not isolated():
        raise SystemExit("Use the private outbox launcher")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("clients", nargs="*")
    args = parser.parse_args()
    if set(args.clients) - set(CLIENTS):
        parser.error("unknown client")
    sys.exit(run(args))
