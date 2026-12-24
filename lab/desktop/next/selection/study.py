"""Replace five desktop presenters over one bounded row protocol on a private display."""

import csv
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from PIL import ImageChops
from presenter import CLIENTS, presenter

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
    def contents():
        return screen.grab(18, 64, 870, 528)

    trace = []
    with presenter(screen, app, catalog.viewport()) as view:
        if restore is not None:
            until(
                lambda: ImageChops.difference(restore, contents()).getbbox() is None,
                f"{app} restored header, rows and pinned footer",
            )
        for key in sequence:
            before = contents()
            start = monotonic()
            action = view.key(key)
            catalog.act(action)
            size = view.send(catalog.viewport())
            view.wait(max(0, catalog.position - (SIZE - ROWS)))
            until(
                lambda before=before: ImageChops.difference(
                    before, contents()
                ).getbbox(),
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
    clients = reversed(CLIENTS) if os.environ["GENTRIX_BACKEND"] == "xvfb" else CLIENTS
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
