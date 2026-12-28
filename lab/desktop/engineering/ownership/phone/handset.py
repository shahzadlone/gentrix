"""Enrolled device test. No relay. Bind only loopback, never a real workspace."""

import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from measure import appliance, client_page
from return_test import gateway, Receiver

MENU = "grant · withdraw · cut (grant and interrupt after save) · boot · count · revoke · quit"


def decide(server, device, action):
    owner = server.owner
    if action == "revoke":
        server.enrolled.clear()
        server.arm = False
        if owner.vm:
            owner.ask("withdraw", device)
        return "Access ended"
    if not owner.vm:
        if action != "boot":
            return "Home offline"
        owner.start()
        return "Booted read-only"
    if action == "count":
        return f"Notes: {owner.ask('audit')['count']}"
    if device not in server.enrolled:
        return "Access ended"
    if action == "withdraw":
        owner.ask("withdraw", device)
        server.arm = False
        return "Read only"
    if action in ("grant", "cut"):
        server.arm = action == "cut"
        assert owner.ask("offer", device, ms=90000)["result"] == "offered"
        return "Interrupt after save" if server.arm else "One note"
    return MENU


def run(root, certs):
    with (
        appliance(root, "defra") as owner,
        gateway(
            SimpleNamespace(root=root),
            "127.0.0.1",
            certs,
            ("phone",),
            "nodelay",
            handler=Receiver,
        ) as (server, ids),
    ):
        server.page = client_page()
        server.owner = owner
        server.arm = False
        print("https://" + server.authority + "/", flush=True)
        print(MENU, flush=True)
        steps = []
        for line in sys.stdin:
            action = line.strip().lower()
            if action == "quit":
                break
            with server.guard:
                answer = decide(server, ids["phone"], action)
            steps.append(answer)
            print(answer, flush=True)
        with server.guard:
            server.enrolled.clear()
            return dict(
                steps=steps,
                events=list(server.events),
                bindings="loopback",
                boots=len(owner.boots),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("scratch", "certs", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if not __debug__ or not os.getuid():
        parser.error("Use an unprivileged, assertion-enabled interpreter")
    os.umask(0o077)
    with args.output.open("x") as result, TemporaryDirectory(dir=args.scratch) as temp:
        json.dump(run(Path(temp).resolve(), args.certs.resolve()), result, indent=2)
        result.write("\n")
