"""A content fence at the matrix guest/presenter boundary. Only via run.sh."""

import argparse
import json
import os
import struct
import subprocess
import sys
import traceback
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep
from zlib import crc32

from PIL import Image, ImageChops

HERE = Path(__file__).resolve().parent
MATRIX = HERE.parents[1] / "matrix"
sys.path[:0] = [str(MATRIX), str(HERE.parents[1] / "resilience")]
from budget.probe import ORDER, model, ms
from study import CLIENTS, Guests, Host, Surface, command, process

STAGES = [
    ("resize", 560, ("a", "b")),
    ("same", 560, ("c", "d")),
    ("cold", 560, ("", "")),
]
SEED = ("ridge", "valley")
STRIP = (16, 436, 400, 440)
FIELD = (32, 276, 246, 305)


def widths(split):
    return split, 1120 - split


def advance(drafts, keys):
    return tuple(d + k for d, k in zip(drafts, keys, strict=True))


def launch(stack, log, epoch):
    os.environ["FIXTURE_EPOCH"] = str(epoch)
    script = HERE / "witness.cjs" if epoch else MATRIX / "guests.cjs"
    return Guests(
        stack.enter_context(
            process(
                [os.environ["TRIAL_ELECTRON"], "--ozone-platform=x11", str(script)], log
            )
        )
    )


def request(guest, split, drafts, keys=("", "")):
    queries = [
        {"index": i, "width": w, "initial": drafts[i], "key": keys[i]}
        for i, w in enumerate(widths(split))
    ]
    for i, (response, pixels) in enumerate(guest.images(queries)):
        assert response["draft"] == drafts[i] + keys[i]
        assert guest.pids[i] in (None, response["pid"])
        guest.pids[i] = response["pid"]
        guest.pixels[i] = pixels
    assert guest.pids[0] != guest.pids[1]
    return tuple(guest.pixels)


def rgb(data, width):
    return Image.frombytes("RGBA", (width, 448), data).convert("RGB")


def difference(a, b):
    return max(high for _, high in ImageChops.difference(a, b).getextrema())


def references(out):
    """Use independent, uninstrumented processes born at the exact target size/value."""
    drafts = SEED
    states = [(496, drafts)]
    for _, split, keys in STAGES:
        for step in (keys, ("x", ""), ("", "y")):
            drafts = advance(drafts, step)
            if any(step):
                states.append((split, drafts))
    evidence = []
    seen = {}
    with (out / "private.log").open("w") as log:
        for split, drafts in states:
            with ExitStack() as stack:
                guest = launch(stack, log, 0)
                for attempt in range(1, 6):
                    images = [
                        rgb(data, w)
                        for data, w in zip(
                            request(guest, split, drafts), widths(split), strict=True
                        )
                    ]
                    if all(
                        high - low > 120
                        for im in images
                        for low, high in im.crop(FIELD).getextrema()
                    ):
                        break
                else:
                    raise RuntimeError("cold fixture missing composer ink")
            checksums = []
            for draft, image in zip(drafts, images, strict=True):
                checksums.append(crc32(image.tobytes()))
                if draft in seen:
                    assert seen[draft] == checksums[-1]
                else:
                    seen[draft] = checksums[-1]
                    image.save(out / f"{draft}.webp", lossless=True)
            evidence.append({"split": split, "attempts": attempt, "rgb_crc": checksums})
    (out / "refs.json").write_text(json.dumps(evidence))


def stamp(epoch, index, width, draft):
    raw = struct.pack(
        ">BBBHHB16s", 0xA5, epoch, index, width, 448, len(draft), draft.encode("ascii")
    )
    return (
        Image.frombytes("1", (192, 1), raw)
        .resize((384, 4), Image.Resampling.NEAREST)
        .convert("RGB")
    )


def interior(image):
    return image.crop((5, 5, image.width - 5, 443))


def classify(image, reference, marker):
    delta = ImageChops.difference(image, reference)
    witness = (
        "reject"
        if ImageChops.difference(image.crop(STRIP), marker).getbbox()
        else "pass"
    )
    delta.paste(0, STRIP)
    if delta.getbbox() is None:
        return "current", witness
    if interior(image).getcolors(1):
        return "blank", witness
    if delta.crop(FIELD).getbbox():
        return "draft", witness
    return "body", witness


def observe(host, split, images, row):
    target = [interior(im) for im in images]
    until = monotonic() + 0.9
    while True:
        actual = host.screen.grab(224, 60, 1120, 448)
        panes = [actual.crop((0, 0, split, 448)), actual.crop((split, 0, 1120, 448))]
        errors = [
            difference(interior(im), ref) for im, ref in zip(panes, target, strict=True)
        ]
        row.setdefault("first_error", errors)
        if max(errors) <= 3 or monotonic() >= until:
            row["error"] = errors
            return actual
        sleep(0.006)


def trial(args, host, log, row, captures):
    plain = args.policy == "plain"
    epoch = 0 if plain else 1
    split = 496
    drafts = SEED
    refs = {}
    evidence = {}

    def target():
        for d in drafts:
            if d not in refs:
                with Image.open(args.out / f"{d}.webp") as im:
                    refs[d] = im.convert("RGB")
        return [refs[d] for d in drafts], [
            stamp(epoch, i, w, drafts[i]) for i, w in enumerate(widths(split))
        ]

    def offer(data, event, start, expected, force_guard=False):
        images = [rgb(p, w) for p, w in zip(data, widths(split), strict=True)]
        checks = [classify(*item) for item in zip(images, *expected, strict=True)]
        tagged = all(tag == "pass" for _, tag in checks)
        fresh = (plain or tagged) and all(p == "current" for p, _ in checks)
        if force_guard or args.policy == "guarded":
            accepted = fresh
        elif args.policy == "marker":
            accepted = tagged
        else:
            accepted = True
        sample = {
            "at": ms(start),
            "pixels": [p for p, _ in checks],
            "tags": [t == "pass" for _, t in checks],
            "sent": accepted,
        }
        event["samples"].append(sample)
        if accepted:
            host.paint(model(split, False), data)
            image = observe(host, split, images, sample)
            sample["visible"] = ms(start)
            if args.app == "egui":
                evidence.setdefault(row["stage"], image)
            if max(sample["error"]) > 3:
                raise RuntimeError("presenter mismatch")
        return fresh

    def current(data, event, start, expected, force_guard=False):
        for attempt in range(6):
            if attempt:
                data = request(guest, split, drafts)
            if offer(data, event, start, expected, force_guard):
                event["current"] = ms(start)
                return data
        for i, w in enumerate(widths(split)):
            rgb(data[i], w).save(captures / f"failed{i}.webp", lossless=True)
        raise RuntimeError("content deadline")

    def begin(name):
        row["stage"] = name
        event = row["events"][name] = {"samples": []}
        return event

    with ExitStack() as lifetime:
        renderer = lifetime.enter_context(ExitStack())
        host.paint(model(split, True), (b"", b""))
        guest = launch(renderer, log, epoch)
        event = begin("seed")
        expected = target()
        start = monotonic()
        latest = current(request(guest, split, drafts), event, start, expected, True)
        for cycle, split, hidden in STAGES:
            row["stage"] = cycle + ".park"
            previous = latest
            old_pids = guest.pids.copy()
            guest.park(True)
            host.paint(model(split, True), (b"", b""))
            assert (
                host.press("q") == "q"
            )  # Presenter can see the key; do not forward while parked.
            if cycle == "cold":
                renderer.close()
                if not plain:
                    epoch += 1
            else:
                # The desktop stays parked. Temporarily reclaim the actual SDK writers,
                # edit and capture offscreen, then detach them again before returning.
                guest.park(False)
                queued = request(guest, split, drafts, hidden)
                drafts = advance(drafts, hidden)
                guest.park(True)
            expected = target()
            event = begin(cycle + ".return")
            start = monotonic()
            if cycle == "cold":
                guest = launch(renderer, log, epoch)
                queued = request(guest, split, drafts)
            else:
                guest.park(False)
            event["attached"] = ms(start)
            returned = current(queued, event, start, expected)
            event["replaced"] = [
                a != b for a, b in zip(old_pids, guest.pids, strict=True)
            ]
            assert all(v == (cycle == "cold") for v in event["replaced"])
            if cycle == "cold":
                late = begin("cold.old_process")
                late_start = monotonic()
                offer(previous, late, late_start, expected)
                if late["samples"][0]["sent"]:
                    current(returned, late, late_start, expected)
                start += monotonic() - late_start
            for slot, key in enumerate("xy"):
                event = begin(cycle + "." + key)
                index = int(host.press(str(slot + 1))) - 1
                keys = (key, "") if index == 0 else ("", key)
                before = drafts
                drafts = advance(drafts, keys)
                expected = target()
                then = monotonic()
                assert host.press(key) == key
                candidate = request(guest, split, before, keys)
                event["ack"] = ms(then)
                latest = current(candidate, event, then, expected)
                event["from_return"] = ms(start)
            # Deliberately delayed genuine images, not an inferred async race.
            late = begin(cycle + ".late")
            late_start = monotonic()
            offer(returned, late, late_start, expected)
            if late["samples"][0]["sent"]:
                current(latest, late, late_start, expected)
            else:
                observe(
                    host,
                    split,
                    [rgb(p, w) for p, w in zip(latest, widths(split), strict=True)],
                    late,
                )
                assert max(late["error"]) <= 3
            # Offline negative controls; never send these composites to the presenter.
            prior = rgb(returned[0], split)
            prior.paste(expected[1][0], STRIP)
            row["controls"][cycle] = [
                classify(im, expected[0][0], expected[1][0])
                for im in (Image.new("RGB", (split, 448)), rgb(latest[1], split), prior)
            ]
        guest.park(True)
    for key, image in evidence.items():
        image.save(captures / f"{key}.webp", lossless=True)
    row["stage"] = "complete"


def run(args):
    dest = args.out / args.app
    dest.mkdir()
    home = Path(os.environ["HOME"]) / args.app
    home.mkdir()
    os.environ["HOME"] = os.environ["TMPDIR"] = str(home)
    row = {"stage": "launch", "events": {}, "controls": {}}
    screen = Surface()
    try:
        with (
            (dest / "private.log").open("w") as log,
            process(command(args.app, args.release), log) as proc,
        ):
            trial(args, Host(screen, proc), log, row, dest)
    except (
        AssertionError,
        RuntimeError,
        OSError,
        ValueError,
        subprocess.SubprocessError,
    ) as exc:
        row["error"] = type(exc).__name__
        traceback.print_exc()
    finally:
        screen.conn.close()
        (dest / "result.json").write_text(json.dumps(row) + "\n")
    print(
        args.app,
        row["stage"],
        [k for k, e in row["events"].items() if len(e["samples"]) > 1],
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("policy", choices=("immediate", "guarded", "plain", "marker"))
    parser.add_argument("out", type=Path)
    parser.add_argument("clients", nargs="*")
    parser.add_argument("--app", choices=CLIENTS)
    args = parser.parse_args()
    display = ":803" if args.policy in ("immediate", "plain") else ":804"
    if (
        not __debug__
        or set(args.clients) - set(CLIENTS)
        or os.environ.get("DISPLAY") != display
        or os.environ.get("GENTRIX_PRIVATE_DISPLAY") != display
    ):
        parser.error("use run.sh on a private seat")
    if args.app:
        run(args)
    else:
        references(args.out)
        order = args.clients or (ORDER if display == ":803" else ORDER[::-1])
        for name in order:
            subprocess.run([sys.executable, *sys.argv[:4], "--app", name], check=True)
        (args.out / "order.json").write_text(json.dumps(order) + "\n")
