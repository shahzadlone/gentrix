"""TCP under private netem, with a real keeper and only fixed, disposable shell input."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "keeper"))
import trial
from trial import NOW, Stream, elapsed, until

sys.path.insert(0, str(HERE.parent))
from runtime.run import Lab


@contextmanager
def link(worker):
    # Start the listener only inside a newly created network namespace. There is no
    # network-facing command interpreter. The worker performs a fixed test script.
    with socket.socket() as listener, ThreadPoolExecutor(max_workers=1) as pool:
        listener.settimeout(5)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        start = NOW()
        with socket.create_connection(listener.getsockname(), timeout=5) as client:
            server, _ = listener.accept()
            with server, client.makefile("rb") as replies:
                for sock in (server, client):
                    sock.settimeout(5)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

                def run():
                    with server.makefile("rb") as rx:
                        worker(rx, server.sendall)
                    server.shutdown(socket.SHUT_WR)

                done = pool.submit(run)
                try:
                    yield client.sendall, replies, start
                finally:
                    client.shutdown(socket.SHUT_WR)
                    done.result(timeout=5)


def sample(delay):
    sp.run(
        ["tc", "qdisc", "replace", "dev", "lo", "root", "netem", "delay", f"{delay}ms"],
        check=True,
    )
    with ExitStack() as stack:
        rig = Lab(stack, "keeper", 1)
        watch = Stream(rig, observer=True)
        desktop = Stream(rig)
        size = desktop.grant("size")
        assert desktop.ask(f"resize {size} 132 40") == "resized"
        desktop.grant()
        original = watch.expect("lab $")
        assert watch.ask("resize 0 36 12") == watch.ask("key 0 1 0d") == "observer"
        row = {"one_way_ms": delay, "echo_ms": []}
        phone = Stream(rig)
        old = phone.grant()
        text = b"printf X >> receipt"
        # Compare synchronous per-key echo with an entire locally composed line.
        prefix = text[:6]

        def type_keys(rx, tx):
            for i, key in enumerate(prefix, 1):
                assert rx.read(1) == bytes([key])
                phone.key(bytes([key]))
                screen = watch.expect("lab $ " + prefix[:i].decode())
                tx(screen.text.strip().encode() + b"\n")
            assert rx.read(1) == b"\r"
            tx((phone.ask(f"key {old} {len(prefix) + 1} 0d") + "\n").encode())

        with link(type_keys) as (send, rx, start):
            for i, key in enumerate(prefix, 1):
                sent = NOW()
                send(bytes([key]))
                assert rx.readline().strip().endswith(prefix[:i])
                row["echo_ms"].append(elapsed(sent))
            # The old Return crosses the new desktop writer grant in flight.
            send(b"\r")
            desktop.grant()
            assert rx.readline() == b"stale\n"
        phone.close()
        interrupted = watch.get()
        receipt = rig.project / "receipt"
        assert "lab $ printf" in interrupted.text and not receipt.exists()
        assert (interrupted.cols, interrupted.rows, interrupted.shell) == (
            132,
            40,
            original.shell,
        )
        desktop.key(b"\x15")  # Explicitly clear the unfinished line on the desktop.
        watch.expect("lab $", lambda s: "printf" not in s.text)
        writer = Stream(rig)
        writer.grant()

        def submit(rx, tx):
            assert rx.readline() == text + b"\n"
            writer.key(text + b"\r")
            until(
                lambda: receipt.exists() and receipt.read_bytes() == b"X", "one effect"
            )
            writer.close()
            # Lose the response AFTER execution; no synthetic acknowledgement.

        with link(submit) as (send, rx, _):
            sent = NOW()
            send(text + b"\n")
            assert rx.read(1) == b""
            row["unknown_ms"] = elapsed(sent)

        def reconnect(rx, tx):
            assert rx.readline() == b"view\n"
            reader = Stream(rig, observer=True)
            snap = reader.get()
            assert (snap.cols, snap.rows, snap.shell, snap.epoch) == (
                132,
                40,
                original.shell,
                original.epoch,
            )
            assert reader.ask("writer 0") == "observer"
            tx(json.dumps([snap.cols, snap.rows, snap.text]).encode() + b"\n")
            reader.close()

        with link(reconnect) as (send, rx, start):
            send(b"view\n")
            cols, rows, screen = json.loads(rx.readline())
            row["reconnect_ms"] = elapsed(start)
            assert (cols, rows) == (132, 40) and text.decode() in screen
        assert receipt.read_bytes() == b"X"
        row.update(
            stale_return="refused",
            side_effects=receipt.stat().st_size,
            reader=[cols, rows],
        )
        rig.stop()
        return row


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    if len(sys.argv) == 2:
        sp.run(
            [
                "unshare",
                "--user",
                "--map-root-user",
                "--net",
                sys.executable,
                "-B",
                __file__,
                sys.argv[1],
                os.readlink("/proc/self/ns/net"),
            ],
            check=True,
        )
    else:
        assert os.readlink("/proc/self/ns/net") != sys.argv[
            2
        ] and socket.if_nameindex() == [(1, "lo")]
        sp.run(["ip", "link", "set", "lo", "up"], check=True)
        trial.BIN = Path(sys.argv[1]).resolve(strict=True)
        measurements = [sample(delay) for delay in (1, 45, 110, 180)]
        print(json.dumps(measurements, indent=2))
