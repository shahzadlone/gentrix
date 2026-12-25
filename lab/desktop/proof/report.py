"""Switching workspaces: preserve input, prove the next surface, survive loss."""

import json
from collections import Counter
from html import escape as h
from pathlib import Path
from statistics import median

from matrix.report import NAMES
from next.report import details, section, tabs

from .damage import report as damage
from .editor import report as editor
from .review import report as review
from .sessions import report as sessions

HERE = Path(__file__).resolve().parent
STUDIES = {"editor": editor, "review": review, "damage": damage, "sessions": sessions}
POLICIES = {
    "latest": "Current pane",
    "identity": "Pane ID",
    "generation": "Writer generation",
    "drain": "Finish first",
}


def score(row):
    return sum(not any(errors) for errors, _ in row["frames"].values())


def runs(data):
    return [row for seat in data.values() for row in seat.values()]


def compare(data, bullets):
    clients = []
    for name, label in NAMES.items():
        focus = data["focus"]
        pair = [batch[name] for batch in focus["checked"].values()]
        covers = [batch[name]["fenced"] for batch in focus["cover"].values()]
        frames = sum(map(score, pair))
        valid = sum(
            r["sink"] == 1
            and r["echo"] == ["v"]
            and all(r["neutral"])
            and r["first_reveal"]
            for r in covers
        )
        metrics = {
            "handoff": (
                f"{frames}/14",
                "Both composers visible · 7 states × 2 displays",
                frames != 14,
            ),
            "cover": (
                f"{valid}/2",
                "Covered · input withheld · both views returned",
                valid != 2,
            ),
        }
        metrics.update(
            {key: study.metric(data[key], name) for key, study in STUDIES.items()}
        )
        cards = "".join(
            f'<a href="#{key}" class="{"warn" if warn else ""}"><strong>{h(value)}</strong><small>{h(note)}</small></a>'
            for key, (value, note, warn) in metrics.items()
        )
        clients.append((label, f'<div class="vitals">{cards}</div>'))
    return tabs("client", clients) + bullets(
        [
            "Pick a client, then open a result. Counts have different units. Amber means inspect the primary run, not a disqualification. No score averages away a lost edit.",
            "Fifteen Linux release clients. Separate private X servers: accelerated Weston with Xwayland, and Xvfb with software requested. Seat names do not prove the rendering path of every layer. The accessible editor uses its own private X11 setup.",
            "Study tracks overlapped. Desks ran in sequence within each seat. These are functional probes with diagnostic timings, not isolated speed rankings. The original release numbers stand even where a second build passed.",
        ]
    )


def choices(kind, options):
    return "".join(
        f'<button data-{kind}="{key}" aria-pressed="{str(i == 0).lower()}">{text}</button>'
        for i, (key, text) in enumerate(options.items())
    )


def handoff(focus, table, bullets):
    checks = runs(focus["checked"])
    stats = []
    for policy, label in POLICIES.items():
        outcomes = Counter(
            result for row in checks for p, _, result, _ in row["keys"] if p == policy
        )
        ((left, right),) = {tuple(row["added"][policy]) for row in checks}
        stats.append(
            [
                label,
                left or "—",
                right,
                *[
                    outcomes[k]
                    for k in ("wrong pane", "old writer", "refused", "applied")
                ],
            ]
        )
    held = [ms for row in checks for p, _, _, ms in row["keys"] if p == "drain"]
    scenarios = {"x": "Other pane", "y": "Away & back", "z": "Park & recover"}
    return (
        f"""<div id="handoff-lab"><div class="count">01 / What happens next?</div>
    <div class="choose scenes" role="group" aria-label="Navigation">{choices("scenario", scenarios)}</div>
    <div class="count">02 / How should the broker route it?</div>
    <div class="choose" role="group" aria-label="Key routing">{choices("policy", POLICIES)}</div>
    <div class="sequence"></div><span class="packet" aria-hidden="true"></span>
    <div class="pairing"><div class="ridge">Ridge<small></small><b></b></div><div class="review">Review<small></small><b></b></div></div>
    <div role="status"><div class="agree"></div><p class="finding"></p></div><button>Replay</button></div>"""
        + "<p>Illustration from the checked runs, not a real-time recording. Each starts the pending letter in Ridge. The sample animates one letter, not the whole draft. Each policy also sends a fresh r into Review as a positive control.</p>"
        + table(
            [
                "Broker",
                "Ridge +",
                "Review +",
                "Wrong pane",
                "Old writer",
                "Refused",
                "Saved first",
            ],
            stats,
        )
        + bullets(
            [
                "Real keyboard input on each client. Hold x across a switch, y across a round trip, z across F8 twice. We deliberately reordered delivery in the common controller. This is not evidence that these clients spontaneously misroute keys. The policies run in sequence; the columns show only new text.",
                "A stable pane ID catches a different target, not a change in authority. A fresh writer generation on every handoff also stops old edits after returning to the same pane. It does not by itself preserve the pending input.",
                f"On deliberate switches finish the pending edit while its writer is valid. Median {median(held):.1f} ms from host echo through guest confirmation and image return here, including the injected replacement image on x. Not disk latency, a suggested timeout or a reason to wait indefinitely.",
                "On forced revocation, close the input route first. Keep uncertain edits with their original author for reconciliation. Never redirect one to the pane under the cursor. A new click, a new session and a new lease are different events.",
            ]
        )
    )


def journal(focus, table, figure, bullets):
    checked = runs(focus["checked"])
    rows = []
    for key, label in [
        ("sqlite", "SQLite · WAL / FULL"),
        ("defra", "DefraDB.rs · lean 0.20.0"),
    ]:
        dbs = [row["catalogs"][key] for row in checked]
        for db in dbs:
            assert [code for _, code, _ in db["cuts"]] == [-9, -9, 0]
            assert db["revision"] == db["receipts"] == 2 and db["retries"] == [
                "seen",
                "conflict",
                "stale",
            ]
        n = len(dbs)
        rows.append(
            [label, n, n, n, 2 * n, f"{median(db['open_us'] for db in dbs) / 1000:.2f}"]
        )
    gaps = Counter(phase for row in checked for phase, _, _ in row["withheld"])
    return (
        table(
            [
                "Adapter",
                "Rollback",
                "Committed",
                "Retry seen",
                "Conflicts¹",
                "Reopen ms",
            ],
            rows,
        )
        + "<p>¹ Two refusals per pair: changed payload with reused operation ID, then a new operation against the stale base. Both adapters returned the exact same two Unicode drafts. The first successful pair was used once for fresh renderers. A new q changed only Ridge.</p>"
        + bullets(
            [
                "Park, tear down both composers and use isolated catalog processes. Commit a seed, then SIGKILL the writer between draft and receipt inside a transaction. Reopen in a new process, verify only the seed, retry the retained request, then kill immediately after commit before replying. A third process reads before retry, checks conflicts and verifies the state is unchanged.",
                "Reopen is the median time to open and read both records on the last process, including binding setup, not interpreter launch. The parent keeps the request. No replicated writer, host power loss, secure storage, user data or exactly-once agent side effects. Keep receipts scoped to session and revision, with a bounded retry window.",
            ]
        )
        + "<h3>When the reference itself is blank</h3>"
        + tabs(
            "reference",
            [
                (label, figure("proof/" + key + ".webp", caption))
                for key, label, caption in [
                    (
                        "blank",
                        "Unchecked",
                        "Qt Widgets · GL. The restored right interior had one color. The client matched a blank source.",
                    ),
                    (
                        "restore",
                        "Checked",
                        "Same route in the checked run. Both editors visible after a fresh renderer pair.",
                    ),
                    ("next", "Next edit", "Ridge now ends in q. Review is unchanged."),
                ]
            ],
        )
        + f"<p>The separate unchecked batch is in the export, not pooled into the table. The checked batch withheld {gaps['guests']} natural first images at startup and {gaps['rebind']} on rebind. We also deliberately flattened {gaps['drain']} otherwise valid x replies after the edit. Request fresh pixels once from the same process, verify the draft and never resend the key. All returned usable replacements.</p><p>Uniform color is invalid for this known nonempty editor, not a universal rule for terminals. Require opaque coverage and content-specific readiness, then compare both visible interiors, excluding five edge pixels. A channel difference above 8 fails that sample; allow 450 ms to converge. Floem GL passed the initial pair but missed the next six in both batches. Logical acknowledgments and visible success stay separate.</p>"
    )


def cover(focus, table, figure):
    batch = runs(focus["cover"])
    rows = []
    for mode, label in [
        ("client", "Request only"),
        ("visual", "Cover only"),
        ("fenced", "Cover + keyboard"),
    ]:
        group = [r[mode] for r in batch]
        rows.append(
            [
                label,
                sum(all(r["old"]) for r in group),
                sum(all(r["neutral"]) for r in group),
                sum("k" in r["echo"] for r in group),
                sum(r["sink"] for r in group),
                sum(r["first_reveal"] for r in group),
                sum("v" in r["echo"] for r in group),
            ]
        )
    return (
        tabs(
            "curtain",
            [
                (label, figure("proof/" + key + ".webp", caption))
                for key, label, caption in [
                    (
                        "veil",
                        "Transition",
                        "Qt Widgets · GL. The independent cover is still responsive while the client is stopped.",
                    ),
                    (
                        "before",
                        "Origin",
                        "Calibrate the original draft and terminal crops independently of the workspace title.",
                    ),
                    (
                        "review",
                        "Revealed",
                        "The replacement pair matched behind the cover. Only then return keyboard focus.",
                    ),
                ]
            ],
        )
        + table(
            [
                "30 per arm",
                "Old pair",
                "Covered",
                "Client k",
                "Cover k",
                "Reveal¹",
                "Fresh v",
            ],
            rows,
        )
        + """<p>Pause the main release process with SIGSTOP, not the X server or the independent controller. Queue the replacement, inject k, sample the old draft and terminal regions immediately and again after at least 120 ms. Rotate arm order by host. “Covered” requires both crops to match the neutral background at both reads.</p><p>¹ Match both replacement crops in the redirected XComposite backing before removing the cover. Check the first root read, then use v as the fresh-input sentinel. The keyboard arm explicitly focuses a separate window and counts its KeyPress. A client echo is not a submitted message. Two samples are not proof of zero intermediate flashes, physical presentation, capture prevention or a secure OS lock.</p>"""
    )


def controls(data, table):
    rows = []
    for key, label in [
        ("control", "Instrumented stock"),
        ("slots", "Two reserved slots"),
    ]:
        run = data["diagnostic"][key]
        rows.append(
            [
                label,
                f"{score(run['checked'])}/7",
                f"{review.score(run['review'])}/14",
                *[
                    f"{len(r['events'])}/{30 if r['mode'] == 'damage' else 18}"
                    for r in run["damage"]
                ],
            ]
        )
    return (
        table(
            [
                "Floem GL",
                "Handoff",
                "Review",
                "Both full",
                "Active full",
                "Damage + faults",
            ],
            rows,
        )
        + """<p>Two scratch debug builds, same source and GPU. Instrument the stock atlas, then reserve a 688 × 448 region for each streaming pane and overwrite it in place. This keeps a stream distinct from cached icons or transient image IDs. The experiment changes both identity and allocation. It does not isolate their individual costs or qualify dynamic pane counts, memory pressure or a production renderer.</p>"""
    )


def endurance(data, table):
    events = data["long"]
    samples = [s for s in events if s["event"] == "sample"]
    rows = []
    for name, label in NAMES.items():
        batch = [s for s in samples if s["client"] == name]
        assert [r["epoch"] for r in batch] == list(range(len(batch)))
        first, last = batch[0], batch[-1]
        rows.append(
            [
                label,
                len(batch),
                f"{last['pss_mib'] - first['pss_mib']:+.1f}",
                f"{last['fds'] - first['fds']:+}",
                *[
                    f"{median(s[k] for s in batch):.1f} / {max(s[k] for s in batch):.1f}"
                    for k in ("remap_ms", "key_ms")
                ],
            ]
        )
    return (
        f"<p>{len(samples):,} complete client observations · {max(s['seconds'] for s in samples) / 3600:.2f} of 8 requested hours on the monitor clock · {sum(s['event'] == 'failure' for s in events)} recorded failures. The same long run as prior editions, not another independent trial. One sample every two minutes per presenter. Deltas are last minus first, not a leak test. These are the earlier resident presenters, not the full workspace clients.</p>"
        + table(
            [
                "Presenter",
                "Samples",
                "PSS Δ MiB",
                "FD Δ",
                "Remap ms · med / max",
                "Key ms · med / max",
            ],
            rows,
        )
    )


def proof(document, table, figure, bullets, caution):
    data = {
        key: json.loads((HERE / key / "results.json").read_text()) for key in STUDIES
    }
    focus = data["focus"] = json.loads((HERE / "results.json").read_text())
    chapters = {}
    parts = []

    def add(key, short, title, lead, body):
        chapters[key] = short
        parts.append(section(len(parts) + 1, key, title, lead, body))

    add(
        "compare",
        "By host",
        "Follow one desktop.",
        "Six different ways to lose work. Start with a client, then follow any result to its evidence.",
        compare(data, bullets),
    )
    add(
        "handoff",
        "Delayed key",
        "Who owns this letter?",
        "Type in Ridge and switch before delivery. Change the routing rule to see what each composer receives.",
        handoff(focus, table, bullets),
    )
    add(
        "cover",
        "Frozen client",
        "A cover is not a keyboard lock.",
        "The old view can disappear completely while its client still gets the next key.",
        cover(focus, table, figure),
    )
    add(
        "journal",
        "Draft recovery",
        "Did the save commit?",
        "Kill the catalog writer on each side of commit. Read before retrying. Then verify the pixels, not just the reply.",
        journal(focus, table, figure, bullets),
    )
    for key, short, title, lead in [
        (
            "editor",
            "Accessible edit",
            "Edit, don’t just announce.",
            "A label cannot restore a selection. Put an editable field in a working split and test the next key.",
        ),
        (
            "review",
            "Remote review",
            "Send exactly what you saw.",
            "Jump to the millionth row, reverse the replies and try handing a changed hunk to another agent.",
        ),
        (
            "damage",
            "Guest updates",
            "How far did the savings travel?",
            "Sending less to a broker is not enough if the receiver reconstructs two full panes.",
        ),
        (
            "sessions",
            "Terminal owner",
            "Lose the window, keep the job.",
            "Compare an abrupt exit with parking. Check the unfinished line, foreground jobs and numbered output independently.",
        ),
    ]:
        add(
            key,
            short,
            title,
            lead,
            STUDIES[key].section(data[key], table, bullets, details),
        )
    add(
        "atlas",
        "Floem controls",
        "One fix, three workloads.",
        "Rerun the GL failures without replacing the release results.",
        controls(focus, table),
    )
    add(
        "resident",
        "Endurance",
        "Still running.",
        "A partial checkpoint, not an overnight pass.",
        endurance(focus, table),
    )
    add(
        "decision",
        "Next gates",
        "What should Gentrix own?",
        "Keep session authority and accepted edits outside the lifetime of a window. Keep every toolkit in contention.",
        bullets(
            [
                "Prioritize a native editable surface with the same selection, assistive technology and routing checks. Add real IME preedit cancellation, candidate placement, modifier chords and cross-output focus loss.",
                "Test revocation with keys already in flight, a dropped confirmation and a crashed broker together. Fence presenter generations. Bound queue depth and make unresolved edits recoverable without replaying a command.",
                "Extend changed regions through texture upload under multiple outstanding frames and fractional scale. Force allocation failure. The renderer must explain rejected content without blanking a healthy sibling.",
                "Resume remote review over a real permissioned transport. Test renamed files, worktree switches, an expired recipient and disconnects around the receipt. A remote preview is not a write grant.",
            ]
        )
        + caution(
            "These are Linux experiments, not Gentrix runtime features or a toolkit selection. No native macOS, Windows or Wayland qualification. No live provider, Bay migration or whole-machine restart.",
            "Editor, catalog, renderer, controller and PTY failures were not all simultaneous. No trial establishes zero loss across arbitrary failures.",
        )
        + details(
            "Reproduce the handoff, veil and slot controls",
            (HERE / "replay.sh").read_text(),
        ),
    )
    return document(
        "Handoffs",
        "Switch safely.",
        "What if a key arrives late, a window freezes or a save succeeds without a reply? Replay the failure, then inspect the evidence across 15 desktops.",
        parts,
        chapters,
        data,
        [
            ("15", "Release clients"),
            ("360", "Delayed keys · checked batch"),
            ("90", "Frozen client trials"),
            ("60", "Terminal journeys"),
        ],
        figure(
            "proof/next.webp",
            "Two Gents composers after recovery. Ridge accepts the next letter; Review keeps its draft.",
        ),
        css=(HERE / "style.css").read_text(),
        script="\n" + (HERE / "replay.js").read_text(),
    )
