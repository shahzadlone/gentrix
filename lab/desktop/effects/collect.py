"""Publish only synthetic study pixels and scoped numeric/keyboard observations."""

import argparse
import json
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
IDS = [
    r["id"] for r in json.loads((HERE.parent / "wide/platforms.json").read_text())[:15]
]


def read(path):
    return json.loads(path.read_text())


def dump(path, data):
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if any(private in text for private in ("/tmp/", "/run/", "/home/", "://")):
        raise ValueError("Unreviewed private address")
    path.write_text(text + "\n")


def one(paths, name):
    choices = [d / name for d in paths if (d / name).exists()]
    if len(choices) != 1:
        raise ValueError((name, choices))
    return choices[0]


def main():
    p = argparse.ArgumentParser()
    for key in ["gpu", "xvfb", "reader"]:
        p.add_argument("--" + key, type=Path, nargs="+", required=True)
    p.add_argument(
        "--replays",
        type=Path,
        nargs=6,
        required=True,
        metavar=(
            "COLD_GPU",
            "COLD_XVFB",
            "WARM_GPU",
            "WARM_XVFB",
            "MOVING_GPU",
            "MOVING_XVFB",
        ),
    )
    p.add_argument("--shared-seat", type=Path, nargs="+")
    args = p.parse_args()
    gallery = HERE / "shots"
    gallery.mkdir(exist_ok=True)
    edits, reader, films = {}, {}, {}
    for mode, paths in [
        ("gpu", args.gpu),
        ("xvfb", args.xvfb),
        ("contention", args.shared_seat),
    ]:
        if not paths:
            continue
        edits[mode] = {}
        for name in IDS:
            if mode == "contention" and not any((d / name).is_dir() for d in paths):
                continue
            root = one(paths, name)
            row = read(root / "input.json")
            for profile in ["normal", "reduced"]:
                for direction in ["forward", "reverse"]:
                    points = row[profile][direction]
                    assert points[0][0] == 0 and points[-1][0] >= 740
            edits[mode][name] = row
            if mode == "gpu":
                for stage in ["field", "preedit"]:
                    with Image.open(root / (stage + ".webp")) as im:
                        if stage == "preedit":
                            im = im.crop((50, 70, 890, 560))
                        assert im.width == 840
                        im.save(
                            gallery / f"{name}-{stage}.webp", lossless=True, method=5
                        )
    for folder in args.reader:
        # Each file is one fresh reader. No raw logs or desktop handles.
        for name in IDS:
            file = folder / f"{name}.json"
            if file.exists():
                assert name not in reader
                reader[name] = read(file)[name]
    assert set(reader) == set(IDS)
    for label, folder in zip(
        ["cold_gpu", "cold_xvfb", "warm_gpu", "warm_xvfb", "moving_gpu", "moving_xvfb"],
        args.replays,
        strict=True,
    ):
        films[label] = {name: read(folder / f"{name}.json") for name in IDS}
        for frames in films[label].values():
            assert len(frames) == 56 and len({(s, i) for s, i, *_ in frames}) == 56
    for name in ["park-3", "space-6", "window-3", "trace-2", "pane-3"]:
        with Image.open(args.replays[0] / "frames" / (name + ".png")) as im:
            im.save(gallery / (name + ".webp"), lossless=True, method=5)
    mismatch = args.replays[0] / "mismatch.png"
    if mismatch.exists():
        with Image.open(mismatch) as im:
            im.save(gallery / "mismatch.webp", lossless=True, method=5)
    dump(HERE / "reader/results.json", reader)
    dump(
        HERE / "results.json",
        {
            "controls": edits,
            "frames": films,
            "columns": [
                "scene",
                "sample",
                "marker_ms",
                "checked_ms",
                "worst_interior_channel_mean",
                "bytes",
            ],
        },
    )
    for path, rows in films.items():
        print(
            path,
            {
                name: sum(r[4] >= 1.5 for r in frames)
                for name, frames in rows.items()
                if any(r[4] >= 1.5 for r in frames)
            },
        )


if __name__ == "__main__":
    main()
