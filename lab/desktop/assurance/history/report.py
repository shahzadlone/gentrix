"""Durable terminal-row capture and recovery around the release desktop presenters."""

from base64 import b64encode
from html import escape
from pathlib import Path
from statistics import median

from matrix.report import NAMES

REPLAY = """# Linux; M is the staged matrix build (owner, release/<client>, release/*.json).
# Use the matrix PATH and LD_LIBRARY_PATH. Export HISTORY_LAVAPIPE,
# TK_LIBRARY and TRIAL_ELECTRON. Include staged Python libraries on PYTHONPATH.
# Python 3.11+, sqlite3, Pillow/WebP, psutil, python-xlib, dbus-python, PyGObject,
# Xvfb, Mesa software ICD, xauth, mcookie, xdpyinfo, glxinfo, dbus-run-session.
s=lab/desktop/assurance/history
r=$(mktemp -d)  # short private executable filesystem; keep the raw data private
pair() {
    batch=$1; shift
    bash "$s/run.sh" "$M" 807 "$r/$batch-complete" "$@" & a=$!
    bash "$s/run.sh" "$M" 808 "$r/$batch-wrap" "$@" & b=$!
    wait "$a" || echo 'inspect complete arm and private.log'
    wait "$b" || echo 'inspect wrapped arm and private.log'
}
pair pilot slint
pair primary
bash "$s/run.sh" "$M" 807 "$r/controls" --controls
python3 -B "$s/collect.py" "$M" "$r" "$r/export"
# Publish only reviewed results.json and the three WebP crops. Remove private
# scratch after review; it contains the test payloads, SQLite files and oracle."""


def pair(data, name):
    return tuple(
        next(r for r in s["runs"] if r["name"] == name) for s in data["primary"]
    )


def metric(data, name):
    full, wrap = pair(data, name)
    passed = sum(r["phase"] == "complete" for r in (full, wrap))
    if passed != 2:
        return f"{passed}/2", "Incomplete history or live-input check", True
    return (
        f"{full['replay']['rows']:,} / {wrap['replay']['rows']:,}",
        "Rows replayed · larger / wrapped journal. Wrapped view marked the gap.",
        bool(full["replay"]["missing"] or wrap["replay"]["missing"]),
    )


def picture(stage, caption):
    raw = Path(__file__).with_name(stage + ".webp").read_bytes()
    image = b64encode(raw).decode("ascii")
    text = escape(caption)
    return (
        f'<figure style="margin:0"><img loading="lazy" width="1120" height="448" '
        f'style="max-width:100%;height:auto" alt="{text}" src="data:image/webp;base64,{image}">'
        f"<figcaption>{text}</figcaption></figure>"
    )


def span(values):
    lo, hi = min(values), max(values)
    return f"{lo:,}" if lo == hi else f"{lo:,}–{hi:,}"


def missing(row):
    return (
        ", ".join(f"{a:,}" if a == b else f"{a:,}–{b:,}" for a, b in row["missing"])
        or "None"
    )


def timing(row):
    if row["phase"] != "complete":
        return row["phase"]
    return f"{row['review_ms']:,.0f} / {row['live_ms']:,.0f}"


def section(data, table, bullets, details):
    full, wrap = [seat["runs"] for seat in data["primary"]]
    rows = full + wrap
    controls = data["controls"]["runs"]
    elapsed = [r["blocked_ms"] for r in rows]
    replayed = [r["replay"] for r in rows]
    retained = []
    for group in (full, wrap):
        views = [r["replay"] for r in group]
        retained.append(
            [
                span([v["capacity"] for v in views]),
                span([v["stored"] for v in views]),
                span([v["backfill"] for v in views]),
                span([v["rows"] for v in views]),
                missing(views[0]),
                span([r["live"]["persisted"]["rows"] for r in group]),
                f"{median(v['ms'] for v in views):.1f}",
            ]
        )
    labels = {
        "hole": "Delete 1,024",
        "overlap": "Delete 12,000",
        "damage": "Alter payload 1,024",
    }
    faults = []
    for r in controls:
        v = r["replay"]
        faults.append(
            [
                labels[r["control"]],
                f"{v['overlap']:,}",
                str(len(v["rejected"])),
                f"{v['rows']:,}",
                missing(v),
                "Yes" if r["review"]["marker"] else "No",
                timing(r),
            ]
        )
    grid = []
    for name, label in NAMES.items():
        a, b = pair(data, name)
        grid.append(
            [
                label,
                timing(a),
                timing(b),
                f"{a['blocked_ms']:.0f} / {b['blocked_ms']:.0f}",
                f"{sum(r.get('source_match', False) for r in (a, b))}/2",
            ]
        )
    large = sum(not r["replay"]["missing"] and r.get("source_match") for r in full)
    marked = sum(bool(r["replay"]["missing"]) and r["review"]["marker"] for r in wrap)
    pilots = [r for seat in data["pilots"] for r in seat["runs"]]
    return "".join(
        (
            "<h3>What can the new window read?</h3>",
            f"<p><strong>{large}/{len(full)} larger journals recovered all 14,024 records.</strong> The live terminal alone started at record {span([v['owner_first'] for v in replayed])}. In the smaller ring the new window still read {span([r['replay']['rows'] for r in wrap])} records, but the first 2,008 were gone. <strong>{marked}/{len(wrap)} wrapped views marked the gap</strong> instead of joining the remaining lines into a misleading history.</p>",
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,390px),1fr));gap:1em">',
            picture(
                "complete",
                "Slint · larger journal. The recovered view starts at record 1.",
            ),
            picture(
                "wrap",
                "Slint · wrapped journal. A missing range precedes the first readable line.",
            ),
            "</div>",
            "<h3>Recover the prefix from disk, the tail from the PTY</h3>",
            "<p>The earlier interruption experiment lost 4,028 records in its overflow control. This run used the same default Rust owner, not its enlarged history option. The checkpoint layout differs: here 4,027 numbered lines were absent from the owner at reconnect. We measured the first retained ID rather than assuming the earlier loss.</p>",
            table(
                [
                    "Journal slots",
                    "Committed rows",
                    "Older than PTY",
                    "Readable at restart",
                    "Missing IDs",
                    "On disk after live",
                    "Merge ms · median",
                ],
                retained,
            ),
            f"<p>The two sources agreed on {span([v['overlap'] for v in replayed])} overlapping records per run. The owner supplied the last 752 rows of the interrupted transaction. The broker kept the reconstructed page set in memory while repairing the database. That snapshot can exceed the ring capacity: on reopening after 32 new live records, the smaller database had already evicted IDs {missing(wrap[0]['live']['persisted'])}. Merge time includes opening SQLite, checking integrity, paging the stationary owner, comparing rows and writing repairs, not application startup.</p>",
            "<h3>Three processes lost, one owner retained</h3>",
            bullets(
                [
                    "The stock release window displays an input PTY and a second PTY producing 100-column ASCII lines: a sequence, a fresh random token and padding. Stop the broker and presenter with SIGSTOP after 24 records. A separate reader acquires the owner pipes, captures those rows and commits another 2,048 while both readers of the desktop event path remain stopped. No per-window output queue is required.",
                    f"The stopped interval measured {span(elapsed)} ms, including recorder startup. Kill the broker and presenter with SIGKILL and require the X window to disappear before releasing two further batches of 5,600. Hold independent owner descriptors across handoffs. Page in 12-row slices while each stream checkpoint is stationary, excluding overlap at the clamped tail. This is cooperative pacing, not arbitrary-speed continuous recording.",
                    f"Store rows in numbered modulo slots with unique sequence IDs, SQLite FULL synchronization and DELETE rollback journaling. Commit through 13,272; stop and kill the recorder inside the next transaction, after all 752 inserts and before commit. Rollback sidecars measured {span([r['dirty']['sidecar'] for r in rows])} bytes. The main database at the last clean checkpoint occupied {span([r['checkpoints'][-1]['bytes'] for r in rows])} bytes. The cap is in records, not a disk-space guarantee.",
                    "The fresh broker opens the original database with its rollback file, verifies SQLite structure, committed tail, slot mapping, sequence and per-line SHA-256. Reject damaged payloads. Compare every shared line against the owner; never add overlaps twice. Verify ascending IDs and gaps. An independent observer hashes the producer’s ordered per-line SHA-256 values over the expected retained ranges, then compares against both the merged replay and a fresh database read after live output. The recovery path never reads this oracle.",
                ]
            ),
            "<h3>One missing line is enough</h3>",
            table(
                [
                    "Slint fault",
                    "Shared rows",
                    "Bad hashes",
                    "Readable",
                    "Missing IDs",
                    "Gap shown",
                    "Review / live ms",
                ],
                faults,
            ),
            "<p>Delete a single committed row before the crash. ID 1,024 is outside owner retention: its neighbours must not touch. ID 12,000 is still in the terminal and can be written back. In the third run change one hex character without changing its digest. SQLite structure still passes, but the broker excludes that record. These are local consistency checks, not authentication against an attacker.</p>",
            picture(
                "hole",
                "Slint · deleted record 1,024. The review page keeps both neighbouring records visible.",
            ),
            "<h3>From review to new input</h3>",
            f"<p><strong>{sum(r['phase'] == 'complete' for r in rows)}/{len(rows)} journeys completed.</strong> Send Up through XTEST to review the beginning or first gap, then Down to return. Require changed output pixels and the same latest-page fingerprint on return. Type a fresh ridgeb through the replacement presenter, check each PTY echo, press Return once and require exactly one matching receiver attempt and local commit. Resume 32 more stream rows. Check both original shells and foreground jobs by process identity. <strong>Output replay never writes old input.</strong> The receiver log audits this new submission only; visible text is not a receipt for any earlier effect.</p>",
            table(
                [
                    "Release",
                    "Larger · review / live ms",
                    "Wrap · review / live ms",
                    "Stopped ms · larger / wrap",
                    "Source matches",
                ],
                grid,
            ),
            "<p>Both elapsed times start at replacement broker launch. Review includes application startup, redraw and the Up/Down round trip; live includes typing, fresh output and the database readback. Stable X root crops and presenter frame acknowledgments are not OCR or scanout. Only selected ten-row previews are shown, without padding. Ordering and payload checks cover every available numbered row, not just the previews.</p>",
            bullets(
                [
                    f"Two concurrent 1344×900 Xvfb seats with llvmpipe; :807 larger, :808 wrapped in reverse release order. SQLite {escape(data['primary'][0]['sqlite'])}. One observation per host and budget, with other workloads active. No toolkit ranking: PTYs, checkpoint gates, journal, key routing and gap policy are shared lab code. The unmodified presenters draw the frames and return key events.",
                    f"{sum(r['phase'] == 'complete' for r in pilots)}/{len(pilots)} separate Slint pilot journeys completed, excluded above. {sum(r['cleanup']['forced'] for r in rows + controls + pilots)} forced descendant kills during cleanup. Collection verifies release manifests and fingerprints the owner. Private logs, source data and databases are not exported.",
                    "This is projected terminal text for one controlled stream, not a raw byte log or a full terminal emulator restore. It does not preserve cursor edits, alternate screens, styles or arbitrary Unicode. No owner loss, disk exhaustion, power cut, simultaneous writers or crash between checkpoints beyond owner retention was tested. A wrapped journal cannot recover rows both sources have discarded.",
                ]
            ),
            details("Replay history capture, crash and controls", REPLAY),
        )
    )
