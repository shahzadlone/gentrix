"""Replace five desktop presenters over one bounded row protocol on a private display."""

import csv
import json
import os
import selectors
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from PIL import ImageChops
from Xlib import XK, X
from Xlib.ext import xtest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "integrated"))
from measure import Surface
from trial import until

SIZE = 150_000
ROWS = 12


@dataclass(frozen=True)
class Selection:
    resource: str
    revision: int
    row: int
    field: str


class Catalog:
    def __init__(self, path):
        self.path = path
        self.position = 0
        self.raw = False
        self.pinned = None
        self.grants = set()
        self.revision = self.version()
        # This fixture deliberately has one record per line. Store offsets, not the data.
        self.offsets = []
        with path.open("rb") as stream:
            while True:
                start = stream.tell()
                if not stream.readline():
                    break
                self.offsets.append(start)
        assert len(self.offsets) == SIZE

    def version(self):
        return self.path.stat().st_mtime_ns

    def selected(self):
        return Selection("routes.csv", self.revision, self.position + 1, "station")

    def act(self, key):
        if key == "v":
            self.raw = not self.raw
        elif key == "enter":
            self.pinned = self.selected()
        else:
            delta = {
                "home": -SIZE,
                "end": SIZE,
                "up": -1,
                "down": 1,
                "pagedown": ROWS,
                "pageup": -ROWS,
            }[key]
            self.position = max(0, min(SIZE - 1, self.position + delta))

    def read(self, ref):
        if ref not in self.grants:
            return "denied"
        if ref.revision != self.version():
            return "changed"
        with self.path.open("rb") as f:
            f.seek(self.offsets[ref.row - 1])
            record = next(csv.reader([f.readline().decode()]))
        if self.version() != ref.revision:
            return "changed"
        return record[1]

    def viewport(self):
        start = min(self.position, SIZE - ROWS)
        pin = self.pinned
        cells = [
            str(self.position - start),
            "Gentrix   /   Studio   /   routes.csv                            150,000 rows",
            "Raw CSV    ·    read only"
            if self.raw
            else "Row          Station                           Elevation       Status",
            f"Pinned    routes.csv   /   row {pin.row:,}   /   station     ·     original revision"
            if pin
            else "No context shared   ·   Pin a row to keep browsing independently",
        ]
        with self.path.open("rb") as f:
            f.seek(self.offsets[start])
            for _ in range(ROWS):
                line = f.readline().decode().rstrip()
                row, station, altitude, status = next(csv.reader([line]))
                cells.append(
                    line
                    if self.raw
                    else f"{int(row):>6,}       {station:<34}{altitude} m        {status}"
                )
        return "\t".join(cells) + "\n"


def present(screen, app, catalog, out, sequence, restore=None):
    if app == "electron":
        argv = [
            os.environ["TRIAL_ELECTRON"],
            "--ozone-platform=x11",
            str(HERE / "electron.cjs"),
        ]
    elif app == "gtk":
        argv = [sys.executable, str(HERE / "gtk.py")]
    else:
        argv = [os.environ["TRIAL_PICK_" + app.upper()]]
        if app == "qt":
            argv.append(str(HERE / "Pick.qml"))
    with (
        subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        ) as proc,
        selectors.DefaultSelector() as poll,
    ):

        def send():
            payload = catalog.viewport()
            proc.stdin.write(payload)
            proc.stdin.flush()
            return len(payload.encode())

        def setup():
            if proc.poll() is not None:
                raise RuntimeError(f"{app} exited")
            for win in reversed(screen.root.query_tree().children):
                if (
                    win.get_attributes().map_state == X.IsViewable
                    and win.get_geometry().width == 960
                ):
                    win.configure(x=0, y=0, border_width=0)
                    win.set_input_focus(X.RevertToPointerRoot, X.CurrentTime)
                    screen.conn.sync()
                    return True
            return False

        def selected(index):
            return screen.grab(5, 106 + 36 * index + 10, 1, 1).getpixel((0, 0)) == (
                65,
                229,
                140,
            )

        def contents():
            return screen.grab(18, 64, 870, 528)

        trace = []
        try:
            send()
            until(setup, f"{app} presenter")
            until(lambda: selected(0), f"{app} first row")
            if restore is not None:
                until(
                    lambda: (
                        ImageChops.difference(restore, contents()).getbbox() is None
                    ),
                    f"{app} restored header, rows and pinned footer",
                )
            poll.register(proc.stdout, selectors.EVENT_READ)
            for key in sequence:
                before = contents()
                code = screen.conn.keysym_to_keycode(XK.string_to_keysym(key))
                start = monotonic()
                for kind in (X.KeyPress, X.KeyRelease):
                    xtest.fake_input(screen.conn, kind, code)
                screen.conn.sync()
                assert poll.select(3), (app, key, "no command")
                action = proc.stdout.readline().strip()
                assert action == (
                    "enter" if key == "Return" else key.lower().replace("_", "")
                ), (key, action)
                catalog.act(action)
                size = send()
                visible = max(0, catalog.position - (SIZE - ROWS))
                until(
                    lambda visible=visible, before=before: (
                        selected(visible)
                        and ImageChops.difference(before, contents()).getbbox()
                    ),
                    f"{app} {key} repaint",
                )
                trace.append(
                    {
                        "action": action,
                        "row": catalog.position + 1,
                        "bytes": size,
                        "ms": round((monotonic() - start) * 1000, 2),
                    }
                )
                if restore is None and key in ("Return", "v"):
                    capture = "raw" if catalog.raw else "table"
                    screen.grab(0, 0, 960, 644).save(
                        out / f"{app}-{capture}.webp", lossless=True
                    )
            return trace, contents()
        finally:
            proc.stdin.close()
            if proc.wait(timeout=5):
                raise RuntimeError(f"{app} exit {proc.returncode}")


def run(screen, app, catalog, out):
    # The provider survives. Replace the entire presenter after moving away from the pin.
    trace, raw = present(
        screen,
        app,
        catalog,
        out,
        ["Down", "Page_Down", "Page_Down", "End", "Up", "Return", "Home", "v"],
    )
    pin = catalog.pinned
    assert catalog.raw and pin.row == 149999 and catalog.read(pin) == "denied"
    catalog.grants.add(pin)
    evidence = catalog.read(pin)
    assert evidence == "Summit, 149999" and catalog.read(catalog.selected()) == "denied"
    catalog.grants.clear()
    more, _ = present(
        screen,
        app,
        catalog,
        out,
        ["Page_Down", "Page_Up", "v", "End", "Home"],
        restore=raw,
    )
    trace.extend(more)
    assert [t["row"] for t in trace] == [
        2,
        14,
        26,
        150000,
        149999,
        149999,
        1,
        1,
        13,
        1,
        1,
        150000,
        1,
    ]
    assert catalog.pinned == pin and catalog.read(pin) == "denied"
    catalog.grants.add(pin)
    with catalog.path.open("ab") as f:
        f.write(b"150001,revised,0,hold\n")
    assert catalog.read(pin) == "changed"
    return {
        "client": app,
        "trace": trace,
        "pinned": pin.row,
        "current": catalog.selected().row,
        "field": evidence,
        "ungranted": "denied",
        "revoked": "denied",
        "modified": "changed",
        "replacement": "matched",
    }


if __name__ == "__main__":
    if (
        not __debug__
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]
    ):
        sys.exit("use integrated/measure.sh --selection")
    out = Path(sys.argv[1])
    path = out / "routes.csv"
    screen = Surface()
    results = []
    clients = ["electron", "gpui", "gtk", "qt", "rune"]
    if os.environ["GENTRIX_BACKEND"] == "xvfb":
        clients.reverse()
    for app in clients:
        with path.open("w", newline="") as f:
            csv.writer(f).writerows(
                (i, f"Summit, {i}", 1000 + i % 2500, "Reviewed" if i % 5 else "Pending")
                for i in range(1, SIZE + 1)
            )
        results.append(run(screen, app, Catalog(path), out))
    screen.conn.close()
    path.unlink()
    (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(
        [
            (r["client"], len(r["trace"]), r["field"], r["current"], r["modified"])
            for r in results
        ]
    )
