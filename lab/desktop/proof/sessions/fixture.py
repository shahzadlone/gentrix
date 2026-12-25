"""Run only as a foreground job inside each disposable shell."""

import sys
from pathlib import Path
from time import sleep

BURST = 1536


def prompt():
    # No readline: use the kernel's canonical line buffer, echo and erase.
    print("\033[2J\033[H", end="")
    while True:
        line = input("pending > ")
        with open("commits", "a") as f:
            print(line, file=f)
        print("accepted > " + line)


def stream():
    sent = 0
    burst = Path("burst")
    hold = Path("hold")
    while True:
        count = 4
        if burst.exists():
            burst.unlink()
            count += BURST
        print(
            "".join(f"ridge {i:06}\n" for i in range(sent + 1, sent + count + 1)),
            end="",
            flush=True,
        )
        sent += count
        if hold.exists():
            print(f"held {sent}", flush=True)
            while hold.exists():
                sleep(0.01)
        sleep(0.016)


if __name__ == "__main__":
    {"prompt": prompt, "stream": stream}[sys.argv[1]]()
