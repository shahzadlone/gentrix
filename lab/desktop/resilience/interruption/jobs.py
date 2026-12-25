"""Synthetic request IDs and numbered output, inside real foreground PTY jobs."""

import os
import sys
from pathlib import Path
from select import select
from time import sleep

FIRST = "ridgea"
NEXT = "ridgeb"
WARM = 24
BURST = 8192
AFTER = 32
PAD = "  " + "-" * 86


def record(file, value):
    with open(file, "a") as out:
        print(value, file=out, flush=True)
        os.fsync(out.fileno())


def prompt(text=""):
    print("\033[2J\033[Hpending > " + text, end="", flush=True)


def receiver():
    # One participant serializes commits with status-or-cancel. The intent ID is
    # also the entire payload. This is not a generic shell or an atomic RPC.
    request = Path("resolve")
    committed = set()
    fenced = False
    prompt()
    while True:
        if not fenced and request.exists():
            token = request.read_text().strip()
            if token != FIRST:
                raise ValueError("unknown intent")
            fenced = True
            applied = token in committed
            if not Path("withhold").exists():
                if applied:
                    prompt()
                answer = Path("answer.tmp")
                record(answer, token + (" applied" if applied else " cancelled"))
                answer.rename("answer")
        if not select([sys.stdin], [], [], 0.005)[0]:
            continue
        token = input()
        record("attempts", token)
        if token in committed or (token == FIRST and fenced):
            record("rejected", token)
            print("rejected > " + token, flush=True)
            continue
        record("commits", token)
        committed.add(token)
        if token == FIRST:
            # The effect happened, but a redraw can still look like an edit.
            # No receipt is emitted on this channel until explicit resolution.
            prompt(token)
            Path("redrawn").touch()
        else:
            print("accepted > " + token, flush=True)


def stream(burst):
    sent = 0
    with open("progress", "ab", buffering=0) as progress:
        for count, gate in [(WARM, "burst"), (burst, "resume"), (AFTER, "end")]:
            for i in range(sent + 1, sent + count + 1):
                print(f"ridge {i:06}" + PAD, flush=True)
                progress.write(b".")
            sent += count
            print(f"held {sent}", flush=True)
            marker = Path(gate)
            while not marker.exists():
                sleep(0.005)


if __name__ == "__main__":
    if sys.argv[1] == "stream":
        stream(int(sys.argv[2]))
    else:
        receiver()
