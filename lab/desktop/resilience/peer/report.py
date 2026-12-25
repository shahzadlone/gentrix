"""The inbox can confirm queueing, never model acceptance."""

from collections import Counter
from statistics import median

from matrix.report import NAMES
from next.report import tabs

REPLAY = """# Linux, packaged matrix build M and a private short scratch path R.
# Use the workspace handoff environment, plus iproute2, util-linux with
# unshare --keep-caps, setpriv and OpenSSL 3. Test uses Python 3.14.
runner=lab/desktop/proof/review/run.sh
reverse=(tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui)
REVIEW_PATH=xvfb bash "$runner" "$M/release" "$R/peerx" --peer "${reverse[@]}" & soft=$!
REVIEW_PATH=gpu bash "$runner" "$M/release" "$R/peer" --peer
wait "$soft"
# Matched diagnostic source builds (requires the offline Cargo cache).
mkdir "$R/bench"
bash lab/desktop/composition/prism/atlas.sh "$R/bench"
bash lab/desktop/boundaries/checkpoint/slots.sh "$R/bench" "$M"
for kind in control slots; do
    REVIEW_PATH=gpu bash "$runner" "$R/bench/$kind/release" "$R/peer-$kind" --peer floem
done"""


def score(row):
    return sum(not any(diff) for diff, _ in row["frames"].values())


def metric(data, name):
    visible = sum(score(data[seat][name]) for seat in ("gpu", "xvfb"))
    return f"{visible}/16", "Peer review · paired frames", visible != 16


def section(data, table, bullets, details, figure):
    trials = [data[s][name] for s in ("gpu", "xvfb") for name in NAMES]
    results = Counter((op, reply) for r in trials for _, _, op, reply, _ in r["events"])
    audit = []
    for name, label in NAMES.items():
        arms = [data[s][name] for s in ("gpu", "xvfb")]
        audit.append(
            [
                label,
                *[f"{score(r)}/8" for r in arms],
                *[f"{median(ms for _, _, _, _, ms in r['events']):.2f}" for r in arms],
                sum(len(r["observed"]["blocked"]) for r in arms),
            ]
        )
    control = data["diagnostics"]
    return (
        f"""<p><strong>{results["deliver", "unknown"]} lost replies. Two different outcomes.</strong> The left pane shows what the sender knows. The right is an independent database read by the test observer, not information available to a disconnected sender. Follow the same request ID through each restart.</p>"""
        + tabs(
            "delivery",
            [
                (title, figure("resilience/peer/qt-" + file + ".webp", caption))
                for title, file, caption in [
                    (
                        "Before save",
                        "before",
                        "Qt Widgets · GL. The receiver died inside the transaction. No message survived.",
                    ),
                    (
                        "Retry #01",
                        "before-recovered",
                        "The lookup found no row. Delivering the retained original queued it once. Changing its text under the same ID conflicted.",
                    ),
                    (
                        "After save",
                        "after",
                        "Same symptom for #02. This time the transaction had committed. Both messages are already in the inbox.",
                    ),
                    (
                        "Retry #02",
                        "after-recovered",
                        "The sender reconnected, checked its receipt, then deliberately retried to test deduplication. No second copy.",
                    ),
                    (
                        "Race",
                        "race",
                        "Four concurrent connections for #03. One insert, three acknowledgments of the existing row.",
                    ),
                    (
                        "Revoked",
                        "blocked",
                        "The old receipt remains visible to its sender. The new message is not authorized.",
                    ),
                ]
            ],
        )
        + table(
            ["Delivery boundary", "Observation", "Count"],
            [
                [
                    "Before commit",
                    "Absent after restart · retry queued",
                    sum(r["events"][1][3] == "absent" for r in trials),
                ],
                [
                    "After commit",
                    "Recorded after restart · retry suppressed",
                    sum(r["events"][5][3] == "recorded" for r in trials),
                ],
                ["Same ID, different text", "Conflict", results["deliver", "conflict"]],
                [
                    "Four simultaneous requests",
                    "Queued / already recorded",
                    f"{results['race', 'queued']} / {results['race', 'recorded']}",
                ],
                [
                    "Grant changed after admission",
                    "Rechecked and refused",
                    sum(len(r["interleavings"]) for r in trials),
                ],
                [
                    "Final audit",
                    "Durable rows across isolated stores",
                    sum(len(r["observed"]["blocked"]) for r in trials),
                ],
            ],
        )
        + bullets(
            [
                "Real package keys drive a shared Python controller. Each fresh TLS 1.3 connection verifies both peers using an ephemeral test authority. The receiver derives the sender from its certificate, not the message. A second enrolled client, Pi, has no grant. It cannot deliver or look up the other sender’s receipt.",
                "For each display and host, start an independent SQLite WAL / FULL inbox. Kill only the receiver process immediately before or after commit. Preserve the outbox separately. The durable key is sender plus ID; require the same envelope on retry. An acknowledgment is not proof that Robin read, accepted or acted on it.",
                "Reject a different recipient and a different place. Then pause after a successful eligibility read. In turn replace the run, advance the revision, expire the grant and revoke it. Recheck in the insert transaction. A status-only receipt on the original envelope is still allowed after revocation in this policy; it grants no new access.",
                "The four-way race waits for all requests before opening the write transaction. Each contender uses a new database connection. The recorded order is submission order, not completion order. No command was sent to a shell or model.",
            ]
        )
        + "<h3>Was the receipt visible?</h3>"
        + table(
            ["Release", "GL frames", "Xvfb frames", "GL ms", "Xvfb ms", "Rows · both"],
            audit,
        )
        + f"""<p>Median of 22 calls per journey, including TCP, TLS and waits at injected barriers, excluding service startup. This is loopback inside a private network namespace, not WAN latency. The identity labels are fixtures, not product credentials. No physical host move, certificate rotation, controller crash, established session revocation or concurrent outbox recovery.</p><p>Compare both pane interiors with a five-pixel inset, channel tolerance 8, within 450 ms. Floem GL matched only the initial pair despite the correct inbox. The matched instrumented build scored {score(control["control"])}/8. Reusing two bounded image slots scored {score(control["slots"])}/8. Do not substitute that build for the release.</p>"""
        + details("Run the private receiver and renderer controls", REPLAY)
    )
