"""Report process losses, sender knowledge and visible frames separately."""

from base64 import b64encode
from collections import Counter
from html import escape
from pathlib import Path

from matrix.report import NAMES

REPLAY = """# Linux, packaged matrix build $M including release/<name>.json.
# Use the matrix runtime environment (including TRIAL_ELECTRON, TK_LIBRARY,
# HISTORY_LAVAPIPE and any extracted library paths). Python 3.14 with the
# matrix dependencies, Pillow/WebP and SQLite; Git with worktree --orphan;
# OpenSSL 3, util-linux unshare --keep-caps and setpriv, iproute2,
# dbus-run-session, Xvfb, xauth, xdpyinfo, glxinfo, Mesa software drivers.
s=lab/desktop/assurance/outbox
r=$(mktemp -d)
bash "$s/run.sh" "$M" 805 "$r/pilot" qt
bash "$s/run.sh" "$M" 805 "$r/group-a" slint freya gpui iced egui floem vizia rune & a=$!
bash "$s/run.sh" "$M" 806 "$r/group-b" dioxus qt gtk electron swing imgui tk & b=$!
wait "$a" || echo 'inspect group-a private.log'
wait "$b" || echo 'inspect group-b private.log'
python3 -B "$s/collect.py" "$M" "$r" "$r/export"
# Retain only reviewed results.json and the two synthetic WebP crops."""


def cuts(row):
    return sum(
        case.get("receiver_exit") == -9 and -9 in case["sender_exits"]
        for case in row["cases"]
    )


def visible(row):
    return sum(not any(f["drift"]) for f in row["frames"].values())


def metric(data, name):
    row = data["primary"][name]
    n = cuts(row)
    frames = visible(row)
    return (
        f"{n}/5",
        f"Both peers lost · {frames}/16 screen pairs · last receipt withheld",
        n != 5 or frames != 16 or row["stage"] != "complete",
    )


def picture(key, caption):
    image = Path(__file__).with_name(f"qt-{key}.webp").read_bytes()
    text = escape(caption)
    return (
        '<figure style="margin:0"><img loading="lazy" width="1120" height="448" '
        f'style="max-width:100%;height:auto" alt="{text}" '
        f'src="data:image/webp;base64,{b64encode(image).decode()}">'
        f"<figcaption>{text}</figcaption></figure>"
    )


def section(data, table, bullets, details):
    primary = data["primary"]
    rows = list(primary.values())
    cases = [c for r in rows for c in r["cases"]]
    calls = Counter((op, reply) for c in cases for _, _, op, reply in c["calls"])
    final = [r["frames"]["6-unresolved"] for r in rows if r["stage"] == "complete"]
    lost = calls["deliver", "unknown"]
    before = sum(c["phase"] == "before" and c.get("receiver_exit") == -9 for c in cases)
    after = sum(c["phase"] == "after" and c.get("receiver_exit") == -9 for c in cases)
    kills = sum(c["sender_exits"].count(-9) for c in cases)
    controls = Counter(tuple(c["controls"]) for c in cases if c["id"] == 1)
    held = sum(
        r["frames"].get("1-race", {}).get("states") == ["held", "queued"] for r in rows
    )
    deliveries = sum(len(ids) for f in final for ids in f["inbox"].values())
    valid = sum(f["inbox"] == {"Ridge": [1, 3, 6], "Vale": [2]} for f in final)
    matrix = []
    for name, title in NAMES.items():
        row = primary[name]
        last = row["frames"].get("6-unresolved")
        matrix.append(
            [
                title,
                f"{cuts(row)}/5",
                sum(len(c["keys"]) for c in row["cases"]),
                f"{visible(row)}/16",
                *[
                    ", ".join(map(str, last["inbox"][tree])) if last else "—"
                    for tree in ("Ridge", "Vale")
                ],
                last["states"][-1] if last else row["stage"],
            ]
        )
    outcomes = []
    for key, cut, explanation, state in [
        (
            1,
            "Before commit",
            "Absent. Hold the original until back on Ridge, then retry.",
            "queued",
        ),
        (2, "No fault · control", "A new review from Vale reaches Jules.", "queued"),
        (
            3,
            "After commit",
            "Grant revoked. Read the old receipt; do not send again.",
            "recorded",
        ),
        (4, "Before commit", "Grant expired before retry.", "expired"),
        (5, "Before commit", "Grant revoked before retry.", "not granted"),
        (6, "After commit", "Only the observer gets the new endpoint.", "unknown"),
    ]:
        outcomes.append(
            [
                f"#{key:02}",
                cut,
                explanation,
                f"{sum(f['states'][key - 1] == state for f in final)} {state}",
                sum(key in ids for f in final for ids in f["inbox"].values()),
            ]
        )
    return (
        f"<p><strong>{lost} lost replies. {before} cuts before the inbox committed, {after} after.</strong> "
        "In both cases the sender lost its process too. Switching to Jules on Vale did not make Jules the recipient of Robin’s pending review. An unanswered request was never treated as permission to send another copy.</p>"
        + picture(
            "1-held",
            "Qt Widgets · The active checkout is Vale. The saved request still says Ridge and Robin. The restored inbox has no copy yet.",
        )
        + table(
            [
                "ID",
                "Receiver cut",
                "What happened next",
                "Final sender state",
                "Inbox rows",
            ],
            outcomes,
        )
        + f"<p>Across the {len(final)} completed journeys, {valid} had exactly the intended ID sets in both stores: {deliveries} rows in total. The observer checked the authenticated sender and every field of every stored envelope, including text, recipient, worktree, run and revision. A row means queued, not read or executed.</p>"
        + picture(
            "6-unresolved",
            "Qt Widgets · A second sender restart still leaves #06 unknown. The observer can see Robin’s copy. The disconnected sender cannot.",
        )
        + "<h3>Could a retry follow focus?</h3>"
        + bullets(
            [
                "Each run used two linked Git worktrees and two independently writable inboxes. The sender saved the ID and original envelope in SQLite WAL with synchronous FULL before opening a connection. After #01 failed we edited its source file. The retry delivered the old sunrise text, not the new forest text.",
                f"The real release windows returned the test keys. Return submitted the current draft; 1 and 2 changed selection; R requested recovery. After a lost reply the harness killed the sender and reopened it without passing a request ID or body. {calls['lookup', 'offline']} lookups hit a closed loopback port. No new delivery followed an offline result.",
                f"For #01 we also paused the receiver during a lookup initiated from Ridge, changed to Vale and released the reply. In {held} journeys the sender rechecked selection and held the request. The test does not cover a later switch after this check. A retry always addresses the saved destination.",
                f"In {controls['recorded', 'conflict', 'not granted']} journeys three extra authenticated probes got the expected sequence: an exact duplicate was already recorded, changed text under that ID conflicted, and the Ridge envelope sent to the Vale service was denied. These were diagnostic injections, not automatic retries.",
                "Expiry set the receiver’s grant deadline in the past; revocation removed permission. This policy still returns a status-only receipt for the original sender and exact envelope. For #06 the observer checked the restarted service directly, withholding the new port from the sender. Unknown is the correct result, not a failed delivery.",
            ]
        )
        + "<h3>What reached the screen?</h3>"
        + table(
            [
                "Release",
                "Double losses",
                "Keys",
                "Visible pairs",
                "Robin IDs",
                "Jules IDs",
                "#06",
            ],
            matrix,
        )
        + f"<p>{sum(visible(r) for r in rows)} matching pairs from {sum(len(r['frames']) for r in rows)} comparisons. Read both pane interiors on private Xvfb, excluding a five-pixel border. Require every channel within 8 of the shared reference within 450 ms. GL reported {escape(data['renderer'])}. A separate Qt pilot ({visible(data['pilot']['qt'])}/16) is excluded from all totals. Package files were checked against their release manifests.</p>"
        + f"<p>Shared Python sender and receiver processes, not toolkit delivery APIs. Each connection used mutual TLS 1.3 and a disposable authority in a loopback-only network namespace. The receiver died first, then the sender after observing the lost reply ({kills} sender kills, including the extra #06 restarts). The window, observer and local storage stayed up. These are process failures, not power cuts, concurrent recovery workers or a network migration. One unresolved review at a time; no live agent, model, user repository or real credentials.</p>"
        + details("Replay both private seats and export the evidence", REPLAY)
    )
