"""Physical lab helper for manual.sh. No automated user input after the trial starts."""

import json
import os
import sys
from queue import Empty

import run
from probe import PAGE, adapter, processes, summary


def main(client):
    if not os.environ.get("WAYLAND_DISPLAY", "").startswith("/") or "DISPLAY" in os.environ:
        raise SystemExit("Use manual.sh from the dedicated lab session")
    adapter(client)
    print("Real local shells. Edit drafts only, do not submit. Ctrl+C here to end.", flush=True)
    with (
        run.site(record=True, page=PAGE) as server,
        open(os.devnull, "w") as log,
        run.workspace(server, log) as desk,
    ):
        desk.attach(client)
        initial = processes(desk)
        pages = {}
        last = {}
        while desk.process.poll() is None:
            try:
                row = server.events.get(timeout=0.5)
            except Empty:
                continue
            role = row["role"]
            pages.setdefault(role, row)
            state = summary(row, pages[role], role[0] * len(row["draft"]))
            state.update(
                same_processes=processes(desk) == initial,
                vim_marker=desk.output[0].startswith("abc# Ridgeline"),
                codex_marker="xxa" in desk.output[1],
            )
            if row["event"] in ("ready", "check") or state != last.get(role):
                print(role, row["event"], json.dumps(state), flush=True)
                last[role] = state


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
