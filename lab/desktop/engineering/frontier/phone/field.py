"""Manual companion to run.sh. No external bind, key generation or real workspace."""

import argparse
import json
import os
from pathlib import Path
import sys

from host import gateway, select_data, share, workspace


MENU = "1–5: share row · park · recover · drop next reply: drop · revoke device: revoke · stop: quit"


def drive(t, certs):
    host = t.start()
    pane = select_data(host)
    with gateway(t, "127.0.0.1", certs, ("phone",), "nodelay") as (s, ids):
        print(f"https://{s.authority}/", flush=True)
        print(MENU, flush=True)
        for line in sys.stdin:
            cmd = line.strip().lower()
            if cmd == "quit":
                break
            with s.guard:
                if cmd == "revoke":
                    s.enrolled.clear()
                    s.offer = (None, None, None)
                    answer = "Device removed. Restart the fixture to enroll again."
                elif cmd == "drop":
                    s.drop = True
                    answer = "Next successful read will end without returning its row."
                elif cmd in ("park", "recover"):
                    if host.state()["parked"] != (cmd == "park"):
                        host.act(cmd)
                    answer = "Parked" if cmd == "park" else "Recovered without a grant"
                elif cmd in ("1", "2", "3", "4", "5"):
                    if not s.enrolled or host.state()["parked"]:
                        answer = "No active device or tab."
                    else:
                        share(s, host, ids["phone"], pane, int(cmd) - 1)
                        answer = (
                            f"Row {cmd} · one read for this device within 30 seconds"
                        )
                else:
                    answer = MENU
            print(answer, flush=True)
        with s.guard:
            s.enrolled.clear()
            return list(s.events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bin", "scratch", "certs", "receipt"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if not __debug__ or not os.getuid():
        parser.error("Run unprivileged with assertions enabled.")
    os.umask(0o077)
    with args.receipt.open("x") as stream:
        with workspace(args.bin.resolve(), args.scratch.resolve(), 5) as t:
            events = drive(t, args.certs)
        json.dump({"endpoint": "loopback", "events": events}, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
