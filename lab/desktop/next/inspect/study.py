"""Keyboard-to-frame inspection journeys, launched only by integrated/measure.sh."""

import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic, sleep

from fixtures import COUNT, PREVIEW, PRIVATE, create
from PIL import Image, ImageChops, ImageOps, ImageStat
from provider import NAMES, ROWS

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "selection"), str(HERE.parents[1] / "integrated")]
from measure import Surface, accessibility, service_process, tree
from presenter import CLIENTS, presenter
from trial import until

HINT = "↑↓ Move   PgUp/Dn Pane   V View   Enter Pin   C Compare   A Ask   S Share once"
SHOTS = {
    "electron": "files-link",
    "gpui": "git-compare",
    "gtk": "json-stale",
    "qt": "csv-compare",
    "rune": "image-upright",
}


def literal(value):
    return json.dumps(value, ensure_ascii=False)


def location(ref):
    return f"{ref['source']}  /  {ref['selector']}"


class Workspace:
    """The visible selection and the pinned reference are independent of the provider."""

    def __init__(self, root):
        self.root = root
        self.epoch = 0
        self.pin = None
        self.notebook = []
        self.pane = 0
        self.pos = 0
        self.alt = False
        self.start()
        self.browse()

    def start(self):
        self.epoch += 1
        self.proc = subprocess.Popen(
            [
                sys.executable,
                str(HERE / "provider.py"),
                str(self.root),
                str(self.epoch),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )

    def close(self):
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            # Closing a buffered writer retries the failed flush after provider loss.
            if self.proc.poll() != -signal.SIGKILL:
                raise
        self.proc.stdout.close()
        status = self.proc.wait(timeout=5)
        if status not in (0, -signal.SIGKILL):
            raise RuntimeError(f"resource process exited {status}")

    def request(self, command, **args):
        body = literal(dict(command=command, **args))
        try:
            self.proc.stdin.write(body + "\n")
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
        except BrokenPipeError:
            line = ""
        if not line:
            if self.proc.wait(timeout=3) != -signal.SIGKILL:
                raise RuntimeError("unexpected resource process failure")
            return {"status": "provider lost"}
        assert PRIVATE not in line
        return json.loads(line)

    def browse(self):
        self.page = self.request(
            "page", kind=NAMES[self.pane], pos=self.pos, alt=self.alt
        )
        self.pos = self.page["pos"]
        self.status = self.page["status"]
        self.footer = (
            f"Inspect   {location(self.page['ref'])}   ·   local only"
            if self.page["ref"]
            else f"Blocked   /   {self.status}   ·   no selection"
        )
        self.card = None

    def act(self, action):
        current = self.page["ref"]
        self.card = None
        if action in ("pagedown", "pageup", "up", "down", "home", "end", "v"):
            if self.status == "provider lost":
                assert action == "v"
                self.close()
                self.start()
            elif action in ("pagedown", "pageup"):
                self.pane = (self.pane + (1 if action == "pagedown" else -1)) % len(
                    NAMES
                )
                self.pos = 0
                self.alt = False
            elif action == "v":
                self.alt = not self.alt
            elif action in ("end", "home"):
                self.pos = COUNT if action == "end" else 0
            else:
                self.pos = max(0, self.pos + (1 if action == "down" else -1))
            self.browse()
        elif action == "enter":
            if current is None:
                self.status = self.page["status"]
                self.footer = (
                    f"Cannot pin   /   {self.status}   ·   previous pin unchanged"
                )
            else:
                self.pin = current
                self.status = "pinned"
                self.footer = f"Pinned   {location(current)}   ·   not shared"
        else:
            command = {"a": "ask", "s": "send", "c": "compare"}[action]
            reply = self.request(
                command, pin=self.pin, current=current, recipient="local notebook"
            )
            self.status = reply["status"]
            if self.status == "compared":
                self.card = (
                    "Compare   /   Snapshot against current selection",
                    [
                        "PINNED",
                        location(self.pin),
                        literal(reply["left"]),
                        "",
                        "CURRENT",
                        location(current),
                        literal(reply["right"]),
                        "",
                        "Same value"
                        if reply["left"] == reply["right"]
                        else "Different values",
                    ],
                )
                self.footer = "Local comparison   ·   neither side sent to Ask"
            elif self.status == "preview only":
                self.card = (
                    "Ask   /   Review the exact outgoing context",
                    [
                        location(self.pin),
                        "",
                        "VALUE",
                        literal(reply["value"]),
                        "",
                        "CITATION",
                        f"{self.pin['kind']}   ·   revision {self.pin['revision'][:16]}",
                        "",
                        "Not included: surrounding data, image pixels or other selections.",
                    ],
                )
                self.footer = "Preview only   ·   S shares this selection once with the local notebook"
            elif self.status == "shared once":
                envelope = literal(reply["envelope"]).encode()
                self.notebook.append(envelope)
                self.footer = f"Shared once   ·   {location(self.pin)}   ·   {len(envelope)} bytes"
            elif self.status in (
                "source changed",
                "provider lost",
                "provider replaced",
            ):
                self.card = (
                    "Ask   /   Context unavailable",
                    [
                        location(self.pin),
                        "",
                        f"BLOCKED   ·   {self.status}",
                        "",
                        "No automatic substitution. No message sent.",
                        "",
                        "V   Reconnect the provider"
                        if self.status == "provider lost"
                        else "Inspect the current source and pin a new selection.",
                    ],
                )
                self.footer = f"{self.status.capitalize()}   ·   old pin retained as a reference only"
            else:
                self.footer = (
                    f"Blocked   /   {self.status}   ·   review with A before sharing"
                )
            return reply
        return {}

    def frame(self):
        page = self.page
        if self.card:
            header, rows = self.card
            index = 0
        else:
            header, rows = page["header"], page["rows"]
            index = page["index"]
        assert len(rows) <= ROWS
        title = f"Gentrix    /    Survey    /    {NAMES[self.pane]}                       {self.pane + 1} of 5"
        fields = [
            str(index),
            title,
            header,
            self.footer,
            *rows,
            *([""] * (ROWS - len(rows))),
            HINT,
        ]
        assert all(
            len(cell) <= 92 and not set("\t\n\r").intersection(cell) for cell in fields
        ), fields
        if self.card is None and page["bitmap"]:
            fields.append(page["bitmap"])
        return index, "\t".join(fields) + "\n"


def image_check(screen, root, stored):
    # Independent of EXIF parsing in the provider: the fixture was stored counterclockwise.
    with Image.open(root / "ridge.jpg") as source:
        reference = ImageOps.pad(
            source if stored else source.transpose(Image.Transpose.ROTATE_270),
            PREVIEW,
            color="#17231e",
        )

    def difference():
        observed = screen.grab(618, 122, *PREVIEW)
        return ImageChops.difference(reference, observed)

    until(lambda: max(ImageStat.Stat(difference()).mean) <= 2, "oriented photo pixels")
    diff = difference()
    stats = ImageStat.Stat(diff)
    assert max(stats.mean) <= 2
    return {
        "mean_abs_rgb": [round(value, 4) for value in stats.mean],
        "max_error": max(hi for _, hi in stats.extrema),
        "exact": diff.getbbox() is None,
    }


def accessible(bus, page):
    # Look for the actual selected value, not a coincidental accessible title.
    expected = " ".join(page["rows"][page["index"]].split())
    assert expected
    deadline = monotonic() + 0.6
    while True:
        nodes, unavailable = tree(bus)
        labels = [
            " ".join(v.split()) for _, name, _, text in nodes for v in (name, text) if v
        ]
        assert all(PRIVATE not in label for label in labels)
        if expected in labels or monotonic() >= deadline:
            return {
                "nodes": len(nodes) - 1,
                "unavailable": len(unavailable),
                "row": expected in labels,
                "focused": any(f for _, _, f, _ in nodes),
            }
        sleep(0.04)


def exercise(screen, app, out, root, workspace, bus):
    w = workspace
    trace = []
    photos = {}
    reader = {}
    expected = []
    with presenter(screen, app, w.frame()[1]) as view:

        def strip():
            return screen.grab(18, 64, 890, 528)

        def press(key, status="selected", tag=None):
            before = strip()
            count = len(w.notebook)
            start = monotonic()
            command = view.key(key)
            reply = w.act(command)
            assert w.status == status, (app, key, status, w.status)
            assert len(w.notebook) - count == int(status == "shared once")
            index, frame = w.frame()
            size = view.send(frame)
            view.wait(index)
            until(
                lambda: ImageChops.difference(before, strip()).getbbox(),
                f"{app} {key} changed pixels",
            )
            elapsed = round((monotonic() - start) * 1000, 2)
            if (
                command == "enter"
                and status == "pinned"
                and NAMES[w.pane] not in reader
            ):
                reader[NAMES[w.pane]] = accessible(bus, w.page)
            if tag and tag.startswith("image-"):
                photos[tag] = image_check(screen, root, w.alt)
            if tag == SHOTS.get(app, "files-link") and os.environ["GENTRIX_BACKEND"] == "gpu":
                screen.grab(0, 0, 960, 644).save(
                    out / f"{app}-{tag}.webp", lossless=True
                )
            entry = {
                "action": command,
                "pane": NAMES[w.pane],
                "status": status,
                "index": index,
                "bytes": size,
                "ms": elapsed,
                "messages": len(w.notebook),
            }
            if w.page["ref"]:
                entry["current"] = location(w.page["ref"])
            if w.pin:
                entry["pin"] = location(w.pin)
            if w.page["metrics"] and not w.card:
                entry["resource"] = w.page["metrics"]
            if status == "compared":
                entry["values"] = [reply["left"], reply["right"]]
            if status == "preview only":
                entry["preview"] = reply["value"]
            if status in (
                "pinned",
                "source changed",
                "provider lost",
                "provider replaced",
            ):
                entry["revision"] = w.pin["revision"]
                entry["pin_epoch"] = w.pin["epoch"]
                entry["provider_epoch"] = w.epoch
            trace.append(entry)
            return reply

        def pin():
            press("Return", "pinned")

        def share(source, selector, value):
            preview = press("a", "preview only")
            assert preview["value"] == value
            press("s", "shared once")
            expected.append(
                {
                    "citation": {
                        "kind": NAMES[w.pane],
                        "source": source,
                        "selector": selector,
                        "revision": w.pin["revision"],
                    },
                    "value": value,
                }
            )
            assert json.loads(w.notebook[-1]) == expected[-1]

        press("Down", "link refused", "files-link")
        press("Return", "link refused")
        press("Up")
        press("v")
        pin()
        press("s", "not approved")
        press("a", "preview only")
        assert w.request("send", pin=w.pin, recipient="second worker") == {
            "status": "not approved"
        }
        press("s", "not approved")
        assert w.request("ask", pin=w.pin, recipient="second worker") == {
            "status": "recipient refused"
        }
        share("brief.txt", "line 1", "Inspect the ridge before sunrise.")
        press("s", "not approved")

        press("Page_Down")
        pin()
        press("v")
        pair = press("c", "compared", "git-compare")
        assert (pair["left"], pair["right"]) == ("Gate: open", "Gate: scout")
        share("workplan.txt", "index → working tree · +2", "Gate: open")

        press("Page_Down")
        press("End", "private field")
        press("Return", "private field")
        press("Home")
        for _ in range(6):
            press("Down")
        pin()
        assert press("a", "preview only")["value"] == 2140
        press("Down")
        assert w.page["ref"]["selector"] == "/legs/1/ice~0risk"
        press("s", "not approved")
        press("a", "preview only")
        pin()
        press("s", "not approved")
        assert press("a", "preview only")["value"] is False
        press("v")
        assert '"/legs/1/ice~0risk": false' in w.page["rows"]
        press("v")
        press("Up")
        pin()
        press("a", "preview only")
        path = root / "survey.json"
        original = path.stat()
        data = path.read_bytes()
        path.write_bytes(data.replace(b"2140", b"2190"))
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
        assert (
            path.stat().st_size == original.st_size
            and path.stat().st_mtime_ns == original.st_mtime_ns
        )
        press("s", "source changed", "json-stale")
        press("Down")
        press("Up")
        assert w.pin["revision"] != w.page["ref"]["revision"]
        pin()
        share("survey.json", "/legs/1/height~1m", 2190)
        path.write_bytes(data)

        press("Page_Down")
        assert w.page["metrics"]["records"] == COUNT
        press("End")
        press("Up")
        pin()
        press("Down")
        pair = press("c", "compared", "csv-compare")
        assert (pair["left"], pair["right"]) == (
            'Pass, "East"\nRidge',
            "Summit, 150000",
        )
        press("v")
        share("routes.csv", "record 149,999 · station", 'Pass, "East"\nRidge')
        pin()
        share("routes.csv", "record 150,000 · status", "Hold")

        press("Page_Down", tag="image-upright")
        press("v", tag="image-stored")
        press("v", tag="image-restored")
        pin()
        share("ridge.jpg", "EXIF Orientation", 6)
        press("a", "preview only")
        w.proc.kill()
        assert w.proc.wait(timeout=3) == -signal.SIGKILL
        press("s", "provider lost")
        press("v", tag="image-reconnected")
        press("a", "provider replaced")
        pin()
        share("ridge.jpg", "EXIF Orientation", 6)

    assert [json.loads(body) for body in w.notebook] == expected
    assert set(reader) == set(NAMES)
    return {
        "client": app,
        "trace": trace,
        "reader": reader,
        "photos": photos,
        "messages": expected,
        "disclosed_bytes": sum(map(len, w.notebook)),
    }


def main():
    if (
        not __debug__
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != os.environ["DISPLAY"]
    ):
        sys.exit("use integrated/measure.sh --inspect")
    out = Path(sys.argv[1])
    screen = Surface()
    results = []
    try:
        with (
            tempfile.TemporaryDirectory(dir=out) as tmp,
            service_process("/usr/lib/at-spi-bus-launcher", "--launch-immediately"),
            accessibility() as bus,
        ):
            root = create(Path(tmp))
            for app in (
                CLIENTS if os.environ["GENTRIX_BACKEND"] == "gpu" else reversed(CLIENTS)
            ):
                workspace = Workspace(root)
                try:
                    results.append(exercise(screen, app, out, root, workspace, bus))
                finally:
                    workspace.close()
    finally:
        screen.conn.close()
    (out / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main()
