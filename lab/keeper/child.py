"""Disposable shell workloads. The PTY owner never writes the witness log."""

import os
import select
import signal
import sys
import time
import tty
from pathlib import Path


def mark(value):
    with open("witness", "a", encoding="ascii") as out:
        print(value, file=out)


def wait(name):
    deadline = time.monotonic() + 12
    while not Path(name).exists():
        if time.monotonic() > deadline:
            sys.exit(90)
        time.sleep(0.003)


def hangup(*_):
    mark("hup")
    os._exit(0)


def send(data):
    view = memoryview(data)
    while view:
        view = view[os.write(1, view) :]


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "noise":
        block = b"pane output 0123456789abcdefghijklmnopqrstuvwxyz\r\n" * 40
        print("NOISE-READY", flush=True)
        wait("start")
        while not Path("stop").exists():
            send(block)
            time.sleep(0.002)
        print("NOISE-DONE", flush=True)
    elif mode == "exit-first":
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        if os.fork():
            os._exit(31)
        mark("holding")
        wait("release")
        send(b"LATE-OUTPUT\r\n")
    elif mode == "drain-first":
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        os.closerange(0, 3)
        mark("closed")
        wait("release")
        os._exit(32)
    elif mode == "background":
        wait("produce")
        print("PARKED-OUTPUT", flush=True)
        mark("background")
    else:
        signal.signal(signal.SIGHUP, hangup)
        tty.setraw(0)
        mark(f"start {os.getpid()} {os.getpgrp()} {os.tcgetpgrp(0)}")
        if mode == "blocked":
            send(b"READER-PAUSED")
            wait("resume")
            n = 0
            while select.select([0], [], [], 0.15)[0]:
                data = os.read(0, 4096)
                assert data == b"k" * len(data)
                n += len(data)
            mark(f"read {n}")
            send(b"READER-DONE")
        elif mode == "witness":
            # Deliberately leave a DSR half parsed while the control process dies.
            send(b"\x1b[2J\x1b[HFOREGROUND\x1b[6")
            mark("pending")
            wait("continue")
            send(b"n")
            reply = b""
            while not reply.endswith(b"R") and len(reply) < 64 and select.select([0], [], [], 1)[0]:
                reply += os.read(0, 64)
            if select.select([0], [], [], 0.08)[0]:
                reply += os.read(0, 64)
            mark("response " + reply.hex())
            block = (b"0123456789" * 6 + b"de\r\n") * 256
            for _ in range(64):
                send(block)
            send(b"OUTPUT-END\r\n")
            mark("tail")
            wait("finish")
            mark("complete")
            send(b"FINAL-EXIT\r\n")
            sys.exit(23)
        elif mode == "loss":
            send(b"LOSS-READY")
            wait("continue")
            send(b"LOSS-OUTPUT\r\n")
            mark("running")
            wait("end")
        else:
            sys.exit(91)
