"""Reader mode on another display must not leak the unsubmitted desktop composer."""

from contextlib import ExitStack
import json
from time import monotonic
from types import SimpleNamespace

from client import clipboard
from probe import ms
from keeper.trial import Stream
from engineering.specialization.roam.phone import handset
from engineering.specialization.roam.wire import connect, namespace


def handoff(c, root, log):
    with ExitStack() as scope:
        owner = c.owner
        rig = SimpleNamespace(root=owner.directory, stack=scope, epoch=owner.epoch)
        observer = Stream(rig, observer=True)
        writer = Stream(rig)
        first = observer.get()
        peer = owner.request("capture", 1)
        c.editor(0)
        c.keys("Control_L+a", *"unsent")

        def snapshot(send):
            now = observer.get()
            assert (first.cols, first.rows, first.size, first.shell) == (
                now.cols,
                now.rows,
                now.size,
                now.shell,
            )
            assert "unsent" not in now.text
            send(
                json.dumps(
                    dict(
                        text="\n".join(now.text.rstrip().splitlines()[-4:]),
                        cols=now.cols,
                        rows=now.rows,
                    )
                ).encode()
                + b"\n"
            )

        def remote(rx, send):
            assert rx.readline() == b"Open as reader\n"
            assert observer.ask("key 0 1 0d") == "observer"
            snapshot(send)
            assert rx.readline() == b"Take control\n"
            writer.grant()
            writer.key("echo mobile")
            observer.expect("lab $ echo mobile")
            snapshot(send)
            assert rx.readline() == b"Submit once\n"
            writer.key("\r")
            observer.expect("\nmobile\nlab $")
            # Drop the reply deliberately, not the owner's session.

        def rejoin(rx, send):
            assert rx.readline() == b"Read latest\n"
            assert observer.ask("resize 0 36 12") == "observer"
            snapshot(send)

        phone = scope.enter_context(handset(log))
        wire = scope.enter_context(namespace())
        phone.show(
            None,
            "Desk connected",
            "Open as reader",
            "The composer stays on your desktop.",
        )
        with connect(wire, remote) as (send, rx):
            start = monotonic()
            send(phone.tap())
            snap = json.loads(rx.readline())
            phone.show(snap, "Reading", "Take control", "Only the shell is shared.")
            read = ms(start)
            start = monotonic()
            send(phone.tap())
            snap = json.loads(rx.readline())
            c.load(0)
            assert "lab $ echo mobile" in c.text[0]
            phone.show(
                snap, "Phone typing", "Submit once", "Desktop draft still private."
            )
            edited = ms(start)
            send(phone.tap())
            assert rx.read(1) == b""
            phone.show(
                snap,
                "Delivery unknown",
                "Read latest",
                "This screen is cached. Do not repeat.",
                True,
            )
        start = monotonic()
        with connect(wire, rejoin) as (send, rx):
            send(phone.tap())
            snap = json.loads(rx.readline())
            assert snap["text"].splitlines().count("mobile") == 1
            image = phone.show(
                snap,
                "Reconnected · reading",
                None,
                "Command completed once. No resend.",
            )
            rejoin_ms = ms(start)
            image.save(root / "phone.webp", lossless=True)
        c.load(0)
        assert owner.request("capture", 1) == peer
        c.keys("Control_L+a", "Control_L+c")
        return dict(
            read_ms=read,
            edit_ms=edited,
            rejoin_ms=rejoin_ms,
            draft=clipboard() == "unsent",
            grid=[first.cols, first.rows],
        )
