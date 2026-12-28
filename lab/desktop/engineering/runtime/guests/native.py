"""Host helper: fit the unmodified Gents window to its own nested X screen.

The lab supplies a private Xephyr server. Only the host sees both displays;
the vendor app runs under the same restricted mounts as the frontier trial.
"""

import os
from pathlib import Path
from select import select
import subprocess as sp
import sys
from time import monotonic

from Xlib import X, display

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from frontier.gents.trial import mapped, size


def manage(conn, proc, death):
    root = conn.screen().root
    root.change_attributes(event_mask=X.StructureNotifyMask)
    deadline = monotonic() + 20
    while not (gui := mapped(root, "Gents")):
        if monotonic() > deadline:
            raise TimeoutError("Gents Desktop did not map")
        if select([death, sys.stdin], [], [], 0.04)[0]:
            return

    def fit():
        width, height = size(root)
        gui.configure(x=0, y=0, width=width, height=height)
        conn.sync()

    fit()
    gui.set_input_focus(X.RevertToParent, X.CurrentTime)
    conn.sync()
    print("mapped", flush=True)
    while proc.poll() is None:
        while conn.pending_events():
            if conn.next_event().type == X.ConfigureNotify:
                fit()
        if conn not in select([death, sys.stdin, conn], [], [])[0]:
            return


def main():
    seat = Path(os.environ["GUEST_SEAT"])
    name = os.environ["GUEST_DISPLAY"]
    os.environ["XAUTHORITY"] = str(seat / "auth")
    conn = display.Display(name)
    # The display survives an app crash; its AT-SPI address does not. A new
    # guest has its own session bus and cannot use the old guest's /run.
    root = conn.screen().root
    address = conn.intern_atom("AT_SPI_BUS", only_if_exists=True)
    if address:
        root.delete_property(address)
        conn.sync()
    launch = HERE.parents[1] / "frontier/gents/desktop.sh"
    with sp.Popen(
        ["bash", launch, os.environ["GENTS_GUI"], seat, name, "local"],
        stdin=sp.DEVNULL,
        stdout=sys.stderr,
    ) as proc:
        death = os.pidfd_open(proc.pid)
        try:
            manage(conn, proc, death)
        finally:
            conn.close()
            os.close(death)
            if proc.poll() is None:
                proc.terminate()
            code = proc.wait(timeout=4)
            print(f"Gents seat exited: {code}", file=sys.stderr)


if __name__ == "__main__":
    main()
