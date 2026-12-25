"""Export measurements, never local logs, IDs, input or home contents."""

import argparse
import json
from pathlib import Path


def load(root):
    order = json.loads((root / "order.json").read_text())
    return {
        name: json.loads((root / name / "result.json").read_text()) for name in order
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("keep", type=Path)
    p.add_argument("evict", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--pilots", type=Path, nargs=2)
    p.add_argument("snapshot", type=Path)
    p.add_argument("redraw", type=Path)
    p.add_argument("--controls", type=Path, nargs=2)
    p.add_argument("--witness", type=Path, nargs=2)
    p.add_argument(
        "--captures",
        type=Path,
        help="New directory for cropped egui evidence (requires Pillow)",
    )
    args = p.parse_args()
    if args.captures and not args.controls:
        p.error("captures require --controls")
    keep, evict = load(args.keep), load(args.evict)
    if list(keep) != list(reversed(evict)):
        p.error("expected reversed presentation order")
    result = {
        "platform": "Linux Xvfb 1344x900 software requested; two simultaneous seats; independent processes and homes",
        "schema": {
            "samples": "[elapsed_ms, resident_pair_slots, desktop_tree, controller, guest_tree, Xvfb]; elapsed is before sampling",
            "memory": "[PSS_KiB, private_clean_plus_dirty_KiB, RSS_KiB, SwapPss_KiB, processes_sampled, access_denied]; exited processes skipped",
            "exits": "[descendants seen before EOF, still live after grace, elapsed_ms]",
            "frames": "width=left px; peak and first=max RGB difference per interior at last and initial observation. ms to last observation, guest_ms to fresh pair or recovery ACK. bytes includes presenter wire header. crc32 on whole raw RGBA pair members.",
            "cycles": "open; 3 x [resize widths 432,688,496,560 with consecutive letters a..l to both, park, resume, append z to both]; final park and release",
            "checkpoints": "[draft lengths after post-resume edit, renderer identities unchanged]",
            "cache": "4 anonymous private 1120x448 RGBA pairs, oldest slot reused. reused counts overwrites.",
            "controls": "Separate arms, not replacements.",
        },
        "keep": keep,
        "evict": evict,
        "snapshot": load(args.snapshot),
        "redraw": load(args.redraw),
    }
    if args.witness:
        result["witness"] = {
            "snapshot": load(args.witness[0]),
            "redraw": load(args.witness[1]),
        }
        result["schema"]["witness"] = (
            "Two extra fresh draws a,b without changes after resize3 and edit. rgb_span: maximum channel range within each guest interior."
        )
    if args.controls:
        result["controls"] = {
            "keep": load(args.controls[0]),
            "evict": load(args.controls[1]),
        }
    if args.pilots:
        result["pilots"] = {
            "startup": "Both initial controllers missing Pillow before launch; add Python packages from extracted Xvfb prefix. Second pilots predate CRCs.",
            "keep": load(args.pilots[0]),
            "evict": load(args.pilots[1]),
        }
    if args.captures:
        from PIL import Image

        args.captures.mkdir()
        for name, root, label in (
            ("before", args.controls[1], "resize3"),
            ("rebuilt", args.controls[1], "resume"),
            ("edit", args.snapshot, "edit"),
        ):
            with Image.open(root / "egui" / f"1.{label}.webp") as img:
                img.crop((224, 60, 1344, 508)).save(
                    args.captures / f"{name}.webp", lossless=True
                )
    with args.output.open("x") as out:
        out.write(json.dumps(result, separators=(",", ":")) + "\n")
