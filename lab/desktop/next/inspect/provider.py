"""Disposable local resource process. A pin identifies one projection, not a read grant."""

import csv
import hashlib
import io
import json
import re
import sys
from array import array
from pathlib import Path

from fixtures import PREVIEW, git
from PIL import Image, ImageOps

NAMES = ("Files", "Git changes", "JSON", "CSV", "Image")
ROWS = 12


def digest(data):
    return hashlib.sha256(data).hexdigest()


def scalars(node, path=""):
    if isinstance(node, (dict, list)):
        items = node.items() if isinstance(node, dict) else enumerate(node)
        for key, value in items:
            token = str(key).replace("~", "~0").replace("/", "~1")
            yield from scalars(value, f"{path}/{token}")
    else:
        yield path, node


class Records:
    """Index logical records including embedded line breaks, never the entire table."""

    def __init__(self, path):
        self.path = path
        self.stamp = path.stat()
        self.offsets = array("Q")
        sha = hashlib.sha256()
        offset = 0

        def lines(stream):
            nonlocal offset
            for line in stream:
                offset += len(line)
                sha.update(line)
                yield line.decode()

        with path.open("rb") as stream:
            records = csv.reader(lines(stream), strict=True)
            self.columns = next(records)
            self.offsets.append(offset)
            for _ in records:
                self.offsets.append(offset)
        self.revision = sha.hexdigest()

    def current(self):
        now = self.path.stat()
        return (now.st_ino, now.st_size, now.st_ctime_ns) == (
            self.stamp.st_ino,
            self.stamp.st_size,
            self.stamp.st_ctime_ns,
        )

    def window(self, start, stop):
        with self.path.open("rb") as stream:
            stream.seek(self.offsets[start])
            data = stream.read(self.offsets[stop] - self.offsets[start])
        return csv.reader(io.StringIO(data.decode(), newline=""), strict=True)


class Provider:
    def __init__(self, root, epoch):
        self.root = root
        self.epoch = epoch
        self.records = None
        self.pending = None

    def page(self, kind, pos, alt, display=True):
        bitmap = None
        metrics = {}
        if kind == "Files":
            entries = sorted(
                p for p in self.root.iterdir() if not p.name.startswith(".")
            )
            pos = min(pos, len(entries) - 1)
            index = pos
            source = entries[pos].name
            selector = "name"
            header = "Survey   /   Name                       Bytes       Policy"
            rows = [
                f"{p.name:<30} {p.lstat().st_size:>9,}       "
                + ("Link · not followed" if p.is_symlink() else "Local file")
                for p in entries
            ]
            if entries[pos].is_symlink():
                value = None
                status = "link refused"
                revision = None
            elif alt and source == "brief.txt":
                data = entries[pos].read_bytes()
                revision = digest(data)
                selector = "line 1"
                value = data.decode().splitlines()[0]
                header = "brief.txt   /   First line only"
                rows = [value, "[remaining lines withheld]"]
            else:
                value = source
                revision = digest(rows[pos].encode())
        elif kind == "Git changes":
            source = "workplan.txt"
            flags = ["--cached"] if alt else []
            patch = git(
                self.root, "diff", "--no-color", "--unified=1", *flags, "--", source
            )
            revision = digest(patch)
            rows = patch.decode().splitlines()
            # Select an added line on the new side of the first hunk.
            hunk = next(i for i, row in enumerate(rows) if row.startswith("@@ "))
            start = int(re.search(r"\+(\d+)", rows[hunk])[1])
            additions = [
                i for i in range(hunk + 1, len(rows)) if rows[i].startswith("+")
            ]
            pos = min(pos, len(additions) - 1)
            index = additions[pos]
            number = start + sum(
                not line.startswith("-") for line in rows[hunk + 1 : index]
            )
            side = "HEAD → index" if alt else "index → working tree"
            header = f"{source}   /   {side}     ·     one line of context"
            selector = f"{side} · +{number}"
            value = rows[index][1:]
        elif kind == "JSON":
            source = "survey.json"
            data = (self.root / source).read_bytes()
            revision = digest(data)
            fields = list(scalars(json.loads(data)))
            pos = min(pos, len(fields) - 1)
            index = pos
            selector, value = fields[pos]
            rows = []
            header = (
                "survey.json   /   Serialized scalar values · private field masked"
                if alt
                else "survey.json   /   JSON Pointer                 Type        Value"
            )
            for pointer, item in fields:
                typename = {
                    str: "string",
                    int: "number",
                    bool: "boolean",
                    type(None): "null",
                }[type(item)]
                literal = "[withheld]" if pointer == "/operator" else json.dumps(item)
                rows.append(
                    f"{json.dumps(pointer)}: {literal}"
                    if alt
                    else f"{pointer:<44} {typename:<10}  {literal}"
                )
            if selector == "/operator":
                status = "private field"
                revision = None
        elif kind == "CSV":
            source = "routes.csv"
            if self.records is None or not self.records.current():
                self.records = Records(self.root / source)
            table = self.records
            revision = table.revision
            count = len(table.offsets) - 1
            pos = min(pos, count - 1)
            start = min(pos, count - ROWS)
            index = pos - start
            column = 3 if alt else 1
            selector = f"record {pos + 1:,} · {table.columns[column]}"
            header = f"{source}   /   {count:,} records     ·     {table.columns[column]} selected     ·     operator hidden"
            rows = []
            for i, record in enumerate(table.window(start, start + ROWS)):
                number, station, height, status, _ = record
                if i == index:
                    value = record[column]
                label = station.replace("\n", " ↵ ")
                rows.append(
                    f"{int(number):>7,}    {label:<33} {height} m      {status}"
                )
            assert table.current()
            metrics = {
                "records": count,
                "index_bytes": len(table.offsets) * table.offsets.itemsize,
                "file_bytes": table.offsets[-1],
                "window_bytes": table.offsets[start + ROWS] - table.offsets[start],
            }
        elif kind == "Image":
            source = "ridge.jpg"
            data = (self.root / source).read_bytes()
            revision = digest(data)
            with Image.open(io.BytesIO(data)) as image:
                exif = image.getexif()
                orientation = exif[274]
                selector = "EXIF Orientation"
                value = orientation
                index = 2
                w, h = image.size
                label = "Stored raster" if alt else "Upright preview"
                header = f"{source}   /   {label}   ·   JPEG   ·   {len(data):,} bytes"
                rows = [
                    f"Camera         {exif[271]} / {exif[272]}",
                    f"Stored size    {w} × {h} px",
                    f"Orientation    {orientation}   ·   rotate 90° clockwise",
                    "Artist         [withheld]",
                    "",
                    "V   Compare with the stored raster",
                    "",
                    "Ask can include the selected tag only.",
                    "The photo stays out of the message.",
                ]
                if display:
                    preview = image if alt else ImageOps.exif_transpose(image)
                    frame = ImageOps.pad(preview, PREVIEW, color="#17231e")
                    bitmap = frame.convert("RGBA").tobytes().hex()
                    metrics = {
                        "stored": [w, h],
                        "display": list(preview.size),
                        "orientation": orientation,
                    }
        else:
            raise ValueError(kind)
        ref = None
        if revision:
            ref = {
                "kind": kind,
                "source": source,
                "selector": selector,
                "revision": revision,
                "epoch": self.epoch,
                "pos": pos,
                "alt": alt,
            }
            status = "selected"
        return {
            "rows": rows,
            "header": header,
            "index": index,
            "pos": pos,
            "bitmap": bitmap,
            "metrics": metrics,
            "ref": ref,
            "status": status,
        }, value

    def resolve(self, ref):
        if ref["epoch"] != self.epoch:
            return "provider replaced", None
        page, value = self.page(ref["kind"], ref["pos"], ref["alt"], display=False)
        if page["ref"] != ref:
            return "source changed", None
        return "current", value

    def request(self, command, **args):
        if command == "page":
            # Leaving an Ask preview cancels the prepared share, even if the pin stays.
            self.pending = None
            return self.page(**args)[0]
        pin = args["pin"]
        grant, self.pending = self.pending, None
        if command in ("ask", "send"):
            recipient = args["recipient"]
            if command == "send" and grant != (pin, recipient):
                return {"status": "not approved"}
            if recipient != "local notebook":
                return {"status": "recipient refused"}
        if pin is None:
            return {"status": "no selection"}
        status, value = self.resolve(pin)
        if status != "current":
            return {"status": status}
        if command == "compare":
            right = args["current"]
            if not right:
                return {"status": "no selection"}
            status, other = self.resolve(right)
            if status != "current":
                return {"status": status}
            return {"status": "compared", "left": value, "right": other}
        if command == "ask":
            self.pending = (pin, recipient)
            return {"status": "preview only", "value": value}
        if command == "send":
            citation = {
                key: pin[key] for key in ("kind", "source", "selector", "revision")
            }
            return {
                "status": "shared once",
                "envelope": {"citation": citation, "value": value},
            }
        raise ValueError(command)


if __name__ == "__main__":
    provider = Provider(Path(sys.argv[1]), int(sys.argv[2]))
    for line in sys.stdin:
        print(
            json.dumps(provider.request(**json.loads(line)), ensure_ascii=False),
            flush=True,
        )
