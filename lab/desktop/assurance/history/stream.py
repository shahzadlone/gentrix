"""Synthetic payloads inside the stream PTY. Only the test observer reads the oracle."""

import hashlib
import os
from pathlib import Path
from time import sleep

WARM = 24
BLOCKED = WARM + 2048
CHECKPOINTS = (WARM, BLOCKED, BLOCKED + 5600, BLOCKED + 11200)
COMMITTED = CHECKPOINTS[-1]
END = WARM + 14000
LIVE = END + 32
CAPACITY = {"complete": 16384, "wrap": 11264}


def fingerprint(text):
    return hashlib.sha256(text.encode("ascii")).digest()


def stream():
    n = 0
    with open("oracle", "wb") as oracle:
        for target in (*CHECKPOINTS, END, LIVE):
            while n < target:
                n += 1
                line = f"ridge {n:06}   {os.urandom(5).hex()}".ljust(100, "-")
                print(line, flush=True)
                oracle.write(fingerprint(line))
            oracle.flush()
            print(f"held {n}", flush=True)
            gate = Path(f"after-{n}")
            while not gate.exists():
                sleep(0.005)


if __name__ == "__main__":
    stream()
