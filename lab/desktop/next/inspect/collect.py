"""Publish only typed observations and cropped windows from the private runs."""

import json
import sys
from pathlib import Path
from statistics import median

LABEL = {
    "electron": "Electron",
    "gpui": "GPUI",
    "gtk": "GTK 4",
    "qt": "Qt Quick",
    "rune": "Rune",
}
BACKEND = {"gpu": "XWayland", "xvfb": "Xvfb"}


def publish(out):
    data = {
        key: json.loads((out / key / "results.json").read_text()) for key in BACKEND
    }
    runs = []
    matrix = []
    for path, group in data.items():
        assert [run["client"] for run in group] == (
            list(LABEL) if path == "gpu" else list(reversed(LABEL))
        )
        for run in group:
            trace = run["trace"]
            photos = run["photos"].values()
            matrix.append(
                [
                    LABEL[run["client"]],
                    BACKEND[path],
                    len(trace),
                    len(run["messages"]),
                    sum(
                        t["action"] == "s" and t["status"] != "shared once"
                        for t in trace
                    ),
                    f"{sum(p['exact'] for p in photos)}/{len(photos)}",
                ]
            )
            runs.append(run)
    first = runs[0]
    samples = first["trace"]
    for run in runs[1:]:
        assert run["messages"] == first["messages"]
        assert [
            {k: v for k, v in step.items() if k != "ms"} for step in run["trace"]
        ] == [{k: v for k, v in step.items() if k != "ms"} for step in samples]
    table = next(t["resource"] for t in samples if t["pane"] == "CSV")
    windows = [
        t["resource"]["window_bytes"]
        for t in samples
        if t["pane"] == "CSV" and "resource" in t
    ]
    bytes_csv = max(t["bytes"] for t in samples if t["pane"] == "CSV")
    bytes_img = max(t["bytes"] for t in samples if t["pane"] == "Image")
    count = len(runs)
    photos = [p for run in runs for p in run["photos"].values()]
    exact = sum(p["exact"] for p in photos)
    readings = []
    for pane, action, label in (
        ("CSV", "pagedown", "CSV · open and index"),
        ("CSV", "end", "CSV · jump to end"),
        ("Image", "pagedown", "JPEG · open upright"),
    ):
        row = [label]
        for group in data.values():
            times = [
                t["ms"]
                for run in group
                for t in run["trace"]
                if t["pane"] == pane and t["action"] == action
            ]
            assert len(times) == len(group)
            row.append(f"{median(times):.1f} ms ({min(times):.1f}–{max(times):.1f})")
        readings.append(row)
    report = {
        "title": "Universal inspection · from a highlighted row to attributed evidence",
        "lead": (
            f"All five clients completed the same five-pane investigation on both displays: {count * len(samples):,} "
            f"keyboard actions, {count * len(first['messages'])} local context messages and {exact}/{len(photos)} "
            "pixel-exact image checks. Browsing never changed a pin. Rewriting the source or killing the resource "
            "process between review and sharing blocked delivery."
        ),
        "tables": [
            {
                "title": "One keyboard journey per client and display",
                "columns": [
                    "Client",
                    "Display",
                    "Keys",
                    "Shared",
                    "S blocked",
                    "Exact crops",
                ],
                "rows": matrix,
                "caption": (
                    "XTEST sent every key to a focused application window. The driver checked its command, expected "
                    "provider result, highlighted row and changed pixels. The static text was not OCR-tested. Each "
                    "image check compared all 320 × 400 RGB pixels with a Pillow reference computed using the known "
                    "storage rotation: upright, stored, upright again, then upright after reconnect."
                ),
            },
            {
                "title": "What the notebook received",
                "columns": ["Pane", "Source", "Scope", "Only value sent"],
                "rows": [
                    [
                        m["citation"]["kind"],
                        m["citation"]["source"],
                        m["citation"]["selector"],
                        json.dumps(m["value"], ensure_ascii=False),
                    ]
                    for m in first["messages"]
                ],
                "caption": (
                    f"Same ordered set on all {count} runs, {first['disclosed_bytes']:,} UTF-8 bytes per run including "
                    "the kind, source, selector and SHA-256 revision. The final repeated tag required a new pin and "
                    "review after restart. A opened a local preview; S used a single matching approval. Every "
                    "decoded envelope was checked for exact keys and values. No model, prompt or network delivery."
                ),
            },
            {
                "title": "Can an accessibility client find the pinned row?",
                "columns": ["Presenter", "Display", *first["reader"]],
                "rows": [
                    [
                        LABEL[run["client"]],
                        BACKEND[path],
                        *[
                            "Found" if run["reader"][pane]["row"] else "Not found"
                            for pane in first["reader"]
                        ],
                    ]
                    for path, group in data.items()
                    for run in group
                ],
                "caption": "After the first pin in each pane, walk the private AT-SPI tree for up to 600 ms looking for the exact row as a name or text, ignoring whitespace. Not found can mean different segmentation or an absent bridge. Finding text proves neither focus nor speech. The private marker was absent from the observed labels.",
            },
            {
                "title": "Where selection and permission diverged",
                "columns": ["Challenge", "Observed outcome"],
                "rows": [
                    [
                        "Files · leave the survey directory",
                        "A real symlink was listed but refused as a pin. The brief exposed one line only.",
                    ],
                    [
                        "Git · switch sides of the index",
                        "Real temporary commit, staged edit and later working edit. Compare showed Gate: open against Gate: scout; Ask kept the working edit.",
                    ],
                    [
                        "JSON · move or replace the pin",
                        "Leaving review canceled the grant. Re-pinning the Boolean ice~0risk instead of the height also blocked S. The operator field could not be pinned.",
                    ],
                    [
                        "JSON · rewrite after review",
                        "2140 → 2190 with the same byte length and restored modification time. S refused the old revision. A fresh pin delivered 2190 as a number.",
                    ],
                    [
                        "CSV · quoted newline at the tail",
                        "The station in logical record 149,999 retained quotes, comma and newline after moving to record 150,000 and switching to status. Compare showed both stations.",
                    ],
                    [
                        "Image · change orientation",
                        "A 1200 × 960 JPEG with EXIF 6 became 960 × 1200 before scaling. The artist was masked. Neither the bitmap nor the rest of EXIF entered Ask.",
                    ],
                    [
                        "Change the recipient",
                        "The provider rejected a send redirected from the local notebook to a second worker, consumed the stale grant and refused a new preview for that worker. No envelope returned.",
                    ],
                    [
                        "Kill between A and S",
                        "SIGKILL stopped the resource subprocess. S delivered nothing. V reopened it in the same viewer; identical bytes did not revive the old pin or approval.",
                    ],
                ],
                "caption": "S also failed before review and on immediate replay. The provider returned no private fixture marker to the driver. These are bounded lab policies enforced by a common provider, not toolkit security features.",
            },
            {
                "title": "Cost of opening versus moving",
                "columns": [
                    "Action",
                    "XWayland · median (range)",
                    "Xvfb · median (range)",
                ],
                "rows": readings,
                "caption": (
                    "Five observations per cell, one per client. Key to highlighted row and changed pixels, not full "
                    "frame settlement; excludes the later photo comparison. Includes provider work, pipes, rendering "
                    "and capture. The files had just been generated. These are path observations, not toolkit rankings."
                ),
            },
            {
                "title": "Boundaries matter more than row count",
                "columns": ["Resource", "Observed size", "What crossed the boundary"],
                "rows": [
                    [
                        "CSV source",
                        f"{table['file_bytes']:,} B",
                        f"{table['records']:,} logical records; one full parse for offsets and revision",
                    ],
                    [
                        "Offset array",
                        f"{table['index_bytes']:,} B",
                        "Provider only; one 64-bit offset per record plus end, not total process memory",
                    ],
                    [
                        "CSV window",
                        f"{min(windows):,}–{max(windows):,} B",
                        f"12 records read by offset; at most {bytes_csv:,} B per CSV presenter update",
                    ],
                    [
                        "Image frame",
                        f"{bytes_img:,} B peak",
                        "One fixed RGBA preview in hex plus labels; no filename to resolve and no JPEG decoder in the presenter",
                    ],
                ],
                "caption": "The image protocol is deliberately simple but expensive: 512,000 raw bytes become 1,024,000 hex characters on each preview update. This probe does not establish a production image transport.",
            },
        ],
        "images": [
            {
                "file": "electron-files-link.webp",
                "caption": "Electron · The out-of-directory link is visible but cannot become evidence.",
            },
            {
                "file": "gpui-git-compare.webp",
                "caption": "GPUI · A pinned working edit beside the current staged edit.",
            },
            {
                "file": "gtk-json-stale.webp",
                "caption": "GTK 4 · The selected JSON Pointer still exists, but its revision changed.",
            },
            {
                "file": "qt-csv-compare.webp",
                "caption": "Qt Quick · Two station values; the escaped newline belongs to one logical record.",
            },
            {
                "file": "rune-image-upright.webp",
                "caption": "Rune · Actual oriented JPEG pixels, with only the orientation tag selected.",
            },
        ],
        "limits": [
            "These are keyboard-driven, read-only prototype views over the same external provider. Each toolkit drew the text, selection and bitmap itself. No production Files or Git browser, free-form questions, editing, live Follow, persistence across workspace failure or AI answer quality was tested.",
            "The source is a generated survey, including an original illustration encoded as JPEG. Fixed inputs: one Git hunk per side, a small nested JSON document, a trusted CSV schema and one EXIF rotation. Not an adversarial parser, symlink race, concurrent-write or color-management test. The revision is itself disclosed metadata.",
            "XWayland used a private headless Weston display with acceleration checked; Xvfb requested software rendering. All five crops are from XWayland. No physical monitor, native Wayland client, spoken screen reader, production sandbox or user data. Timings may overlap other lab activity.",
        ],
        "commands": (
            "From the checkout root with private GENTRIX_WESTON_SOCKET, HISTORY_LAVAPIPE, TRIAL_ELECTRON and "
            "external CARGO_TARGET_DIR set. Requires Git, Python with Pillow, Xlib, dbus and GTK 4 GI, Rust, Qt 6 Quick, "
            "Electron, Xvfb, XWayland and the integrated display harness dependencies. Leave :193 and :194 free.\n\n"
            'source lab/desktop/next/selection/build.sh\nbash lab/desktop/next/inspect/run.sh "$NEW_PRIVATE_DIRECTORY"\n\n'
            "Publish only the top-level results.json, report.json and five WebP crops. Keep display logs private."
        ),
    }
    for name, body in (("results", data), ("report", report)):
        (out / f"{name}.json").write_text(
            json.dumps(body, indent=2, ensure_ascii=False) + "\n"
        )


if __name__ == "__main__":
    publish(Path(sys.argv[1]))
