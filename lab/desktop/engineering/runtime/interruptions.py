"""What a replacement can prove before resuming a user's work."""

from html import escape
import json
from pathlib import Path
from statistics import median

from ..report import cards, page, panels, p95


REPLAY = "https://github.com/shahzadlone/gentrix/blob/main/research/desktop-trial.md#did-it-happen-twice"


def interrupted_work(document, table, figure, bullets):
    data = json.loads(Path(__file__).with_name("interruptions.json").read_text())
    allocation, pressure, coop, link, android = (
        data[k] for k in ("allocation", "pressure", "coop", "roaming", "android")
    )
    demand = data["demand"]
    assert (demand["initial"], demand["full"], demand["unassigned"]) == (
        3,
        18,
        "offline",
    )
    assert (
        allocation["concurrent_replies"],
        allocation["concurrent_shells"],
        allocation["replayed"],
    ) == (6, 1, 10)
    assert (
        allocation["wrong_ticket"] == "offline" and allocation["old_epoch"] == "stale"
    )
    assert (
        coop["offline_undo_redo"]
        and not coop["draft_on_wire"]
        and coop["concurrent_peer_refused"]
    )
    assert (
        coop["selection_after_kill"] == [12, 17]
        and coop["cursor_after_reconnect"] == 23
    )
    assert (
        all(n >= 1 for n in coop["rejected"].values())
        and len(set(coop["generations"])) == 3
    )
    assert (
        android["arrivals"] == android["saved_rows"] == 1
        and len(set(android["browser_pids"])) == 2
    )
    assert android["hardware"] == "android_x86_64"

    def shot(item):
        name, caption = item
        return figure("engineering/runtime/interruptions/" + name + ".webp", caption)

    def tour(name, source, titles):
        return panels(
            name,
            [
                (title, shot(item))
                for title, item in zip(titles, source["shots"], strict=True)
            ],
        )

    boundaries = {
        "staged": (
            "Witness staged",
            "The new signature was on disk but the catalog still held the old layout. Reopening kept it unchanged. Only the caller’s explicit retry started a shell.",
        ),
        "catalog": (
            "Catalog committed",
            "The catalog held the new intent. The staged signature matched this exact space, revision and payload, so startup finished publishing it and started the missing shell.",
        ),
        "intent": (
            "Intent published",
            "The operation was durable. No shell existed yet. The same keeper accepted the outstanding ticket once.",
        ),
        "grown": (
            "Shell alive",
            "The keeper had appended the PTY. We also killed the admission process. A new admission path found the same slot and ticket, not just the same number of panes.",
        ),
        "committed": (
            "Reply lost",
            "The new layout was already durable. Returning the original request ID succeeded without allocating a second shell or reselecting an older tab.",
        ),
    }
    cuts = allocation["cuts"]
    assert len(cuts) == len({row["pid"] for row in cuts}) == 10
    rows = []
    explain = []
    for name, (label, detail) in boundaries.items():
        pair = [r for r in cuts if r["point"] == name]
        assert [r["op"] for r in pair] == ["new", "split"]
        for r in pair:
            total = r["slot"] + 3
            assert (
                r["at_cut"] == total - (name not in ("grown", "committed"))
                and r["boot"] == total - (name == "staged")
                and r["final"] == total
            )
        rows.append(
            [
                label,
                *[f"{r['at_cut']} → {r['boot']} → {r['final']}" for r in pair],
                *[r["reopen_ms"] for r in pair],
            ]
        )
        explain.append((label, f"<p>{detail}</p>"))

    west, east = pressure["west"], pressure["east"]
    assert west["simultaneous_ms"] == east["simultaneous_ms"] > 0
    assert (
        west["witness"]["events"] == ["create", "modify", "close-write"]
        and east["witness"]["events"] == []
    )
    assert west["outcome"] == "verified" and east["outcome"] == "denied"
    overlap = west["simultaneous_ms"] / 1000
    timing = []
    volume = []
    for name, run in [("West", west), ("East", east)]:
        assert (
            run["crossed_decisions"] == ["stale", "stale"]
            and run["foreign_epoch"] == "stale"
        )
        assert (
            run["duplicate"] == run["foreign_lookup"] == "unknown"
            and run["lookup"] == "saved"
        )
        assert (
            run["audit"] == "confirmed"
            and run["tool_requests"] == 1
            and run["simultaneous_pty_bytes"] > 0
        )
        volume.append(
            [
                name,
                run["active_observations"],
                f"{run['rows']:,}",
                f"{run['pty_bytes']:,}",
                f"{run['simultaneous_pty_bytes']:,}",
            ]
        )
        for key, label in [
            ("baseline", "Quiet"),
            ("review", "Own review"),
            ("simultaneous", "Both models"),
        ]:
            v = run["command_ms"][key]
            times = v["ordered_ms"]
            assert (
                len(times) == v["n"]
                and p95(times) == v["p95"]
                and max(times) == v["max"]
            )
            timing.append([name, label, v["n"], v["p50"], v["p95"], v["max"]])
    simultaneous = sum(r["command_ms"]["simultaneous"]["n"] for r in (west, east))
    connections = []
    for engine in ("chromium", "firefox"):
        r = link[engine]
        a = r["interrupted"]
        assert (
            a["browser_posts"],
            a["distinct_keys"],
            a["rows_before_commit"],
            a["rows_after_commit"],
            a["recovered_by"],
        ) == (2, 1, 0, 1, "GET")
        assert (
            r["separate_api_replays"] == [200, 409]
            and r["revoked_lookup"] == r["stale_write"] == 403
        )
        assert all(w == content and edge >= 44 for w, h, content, edge in r["layouts"])
        connections.append(
            [
                engine.title() + " " + r["version"],
                r["offline_tab_reopens"],
                a["browser_posts"],
                a["distinct_keys"],
                a["rows_after_commit"],
                a["recovered_by"],
            ]
        )

    chapters = {
        "workspace": (
            "Cooperative pane",
            "The reader died. The editor stayed.",
            "Watch the arrival time and the word “south”. The route calculator can revise a prediction but cannot replace a character in the meeting note.",
            tour("workspace-shot", coop, ["Write", "Resize", "Disconnect", "Resume"])
            + f"""<p>Qt {coop["qt"]} drew both columns. A separate process with no display calculated the arrival time. At 20 minutes per kilometre, the 9 km walk plus a 15-minute stop ends at {coop["arrivals"][0]}. Changing the pace and shrinking the pane shortened the explanation. After the reader died we changed “south” to “north”, undid and redid that edit and adjusted the pace again. The replacement calculated {coop["arrivals"][-1]} from the current plan.</p>"""
            + cards(
                [
                    (
                        "Input",
                        "Host-owned",
                        "The selection survived SIGKILL. The caret returned at offset 23. The draft never appeared on the reader socket.",
                        False,
                    ),
                    (
                        "Stale replies",
                        "No overwrite",
                        "An earlier connection and a superseded resize could not paint. A reply containing an extra draft field disconnected its sender.",
                        False,
                    ),
                    (
                        "Limits",
                        "Same desktop process",
                        "The editor survived a provider crash, not a host crash. An in-process accessibility query is not a screen-reader test.",
                        True,
                    ),
                ]
            )
            + table(
                ["Exchange", "Who owns it", "What crosses the boundary"],
                [
                    [
                        "route.v1",
                        "Host",
                        "Generation, revision, bounds, focus flag, distance, start, break and pace",
                    ],
                    [
                        "brief.v1",
                        "Provider",
                        "Matching generation and revision, arrival minute, explanation and focus hint",
                    ],
                    [
                        "Local only",
                        "Host",
                        "Text, selection, undo, keyboard events and the actual widgets",
                    ],
                ],
            )
            + """<p><strong>Why this matters for Gents.</strong> A cooperating reader could supply a task summary or structured change list while Gentrix keeps an unsent reply. This calculator demonstrates the contract, not a Gents adapter. The previous study hosted an actual Gents setup window. Keep those two results separate. Neither a same-user socket nor a private test display is an application sandbox.</p>""",
        ),
        "allocation": (
            "New tab or split",
            "A ticket, not a pane count.",
            "One request should create one terminal. Stop the Rust coordinator at five points, once for a new tab and once for a split. Choose a point to see what the replacement knew.",
            panels("boundary", explain)
            + table(
                ["Cut", "New tab · shells", "Split · shells", "Tab ms", "Split ms"],
                rows,
            )
            + f"""<p>Read each triplet as <strong>at the cut → after reopening → after the same request</strong>. Counts include all three spaces and accumulate across the ten cases. The last two columns measure starting a new coordinator through its first state reply, not the duration of a new tab. PID and terminal checks came from Linux, not just the catalog.</p>
            <p>The original shell still evaluated its saved variable after all ten cuts. Six concurrent copies of a new request started one Bash process. Replaying all older tickets left tab 1 selected. Changing the target under an existing ticket was refused. The independent capacity test grew from three to eighteen shells, with a {median(demand["grow_ms"]):.2f} ms median over fifteen additions, including both saves.</p>"""
            + f"""<p><strong>Watch the tail.</strong> In another run alongside five model lanes, browser tests and an Android VM, the median addition took {median(data["loaded"]["grow_ms"]):.2f} ms and the slowest took {max(data["loaded"]["grow_ms"]):.2f} ms. A Gents startup request in that batch exceeded its deadline before the planned failure. The affected case and its dependent VM boot passed in isolation. These are two different workloads, not an estimate of the cost of a catalog save. Keep the UI responsive during both commits and measure storage contention separately.</p>"""
            + cards(
                [
                    (
                        "Keeper still alive",
                        "Complete the intent",
                        "The space is the only catalog writer. It saves intent before growth, then publishes the final layout. The keeper checks its epoch, the expected next slot and the ticket as a single operation.",
                        False,
                    ),
                    (
                        "Right count, wrong ticket",
                        "Leave offline",
                        "A different allocation occupied the expected slot. No input was allowed. Other spaces still worked. A missing keeper required an explicit fresh start and rejected the old epoch.",
                        True,
                    ),
                ]
            )
            + """<p>The pinned DefraDB.rs head and its local witness are not a distributed transaction. The next signature is synced before the compare-and-save. If the current signature no longer matches after a cut, recovery accepts the staged one only for the exact persisted head. These are coordinator crashes, not disk rollback, corruption, or machine power failure. Tickets are bounded by append-only slots. The desktop generates an ID per action; restoring the client’s own outstanding request after losing the entire UI is separate work.</p>""",
        ),
        "pressure": (
            "Two models",
            "Two reviews, two streams of output.",
            f"Both local llama.cpp servers reported processing for an overlapping interval of {overlap:.3f} seconds. Within it, the original shells returned {simultaneous} independently evaluated expressions.",
            table(
                ["Instance", "Window", "Replies", "p50 ms", "p95 ms", "Max ms"], timing
            )
            + """<p>Two isolated Gentrix runtimes on the same Linux machine, each with its own Gents rc8 session, Qwen model server, work directory, catalog and keeper. In each review tab, one shell printed 256 rows per burst while the other evaluated arithmetic. Timing starts before sending the command and stops when the computed result appears in that same shell. This is not a key-to-display measurement.</p>"""
            + table(
                [
                    "Instance",
                    "Active polls",
                    "Rows total",
                    "PTY bytes total",
                    "PTY bytes in overlap¹",
                ],
                volume,
            )
            + """<p>¹ A lower bound: subtract the noisy pane’s output offsets at the first and last enclosed replies. Full-run volume includes the decision and terminal echo. A tight 20-command quiet baseline precedes the writer. During review, samples are spaced by a 25 ms pause plus the observation work. The overlap subset is already in the review row. The 95th percentile uses nearest rank. The embedded observations include the sorted latencies.</p>
            <details><summary>How do we know the models were running?</summary><p>Each instance polled the server’s slots endpoint and checked that the same task made progress. The interval runs from after its first active observation to before its last active poll. Intersect both intervals using a shared monotonic clock. Require both ends of each command inside that intersection and the same review active at both snapshots. These are sampled processing windows, not proof of uninterrupted GPU execution.</p></details>
            <h3>Do not mix the decisions</h3><p>Each runtime refused a foreign shell epoch, the other question and a mismatched fingerprint. West allowed one five-byte creation. East denied its own request and recorded no filesystem event. Both journals passed independent audits; redelivery returned unknown, while looking up the original question returned saved. Neither model was asked again.</p>
            <p><strong>Limit:</strong> independent queues can compete for CPU and disk, but this does not demonstrate two reviewers sharing one scheduler or one prompt launching a team.</p>""",
        ),
        "roaming": (
            "Connection loss",
            "The same timeout can mean opposite things.",
            "First the service dies before committing the note. Then it dies after committing, before replying. Only a live lookup can distinguish those outcomes.",
            '<div class="hand">'
            + tour(
                "link-shot",
                link,
                [
                    "Write offline",
                    "Absent",
                    "Reply lost",
                    "Confirmed",
                    "Unreachable",
                    "Revoked",
                ],
            )
            + "</div>"
            + table(
                [
                    "Desktop browser",
                    "Offline reopens",
                    "POSTs¹",
                    "IDs¹",
                    "Rows¹",
                    "Recovery",
                ],
                connections,
            )
            + """<p>¹ For the interrupted note only. The first send left no row. A live negative receipt allowed a deliberate retry of the same text and ID. That retry committed. A lookup, not a third send, recovered it. The test also created a second ordinary note and refused an already-open writer after revocation. Separate API checks returned the original receipt for an identical request and a conflict for changed text.</p>
            <p>Each browser had a fresh profile. Linux took down the only network link inside its private namespace. A service worker cached the page but not permissions, receipts or writes. Returning online did not send anything. Local storage is plain text. This single-writer HTTP/SQLite desk isolates the retry policy. It is not the Rust gateway, DefraDB choice or a test of real carrier handover.</p>""",
        ),
        "android": (
            "Android VM",
            "Replace the browser before checking the receipt.",
            "An Android guest used its own on-screen keyboard. The host driver tapped visible controls, switched apps, stopped the browser and reopened it. No physical phone was connected.",
            '<div class="hand">'
            + tour(
                "android-shot",
                android,
                ["Type", "Switch apps", "Lose reply", "Deny lookup", "Recover"],
            )
            + "</div>"
            + f"""<p>Android {android["android"]} x86-64 under KVM · Lightning · WebView {escape(android["webview"])} · {escape(android["ime"])}. The three taps produced M, Ma and Map. Returning from Settings hid the note. After the recipient committed and stopped, the browser showed a request reference. Process {android["browser_pids"][0]} was force-stopped. Process {android["browser_pids"][1]} retained that reference without displaying the note. The first lookup was refused. Restoring access let a second lookup find receipt 0001. One POST reached the desk; one row remained.</p>
            <p>This old WebView needed a short header when the keyboard opened. Its text field did not surface the placeholder as a tappable label. The trial now uses the visible label and checks each character. A combined three-tap command exceeded the driver timeout during a separate heavy run; do not infer smooth typing from these snapshots.</p>
            <p>The isolated guest used a private ADB reverse to the desk’s Unix socket. No external network, handset credentials, Wi-Fi switch, iOS device or physical lock was involved. Covering a field on return is not proof the OS hid its app preview.</p>""",
        ),
        "decision": (
            "What to build",
            "Keep the editor local. Verify remote effects.",
            "Use these results to choose who owns the next action, not to declare a final toolkit winner.",
            bullets(
                [
                    "Keep session and allocation authority in Rust. Persist unresolved request IDs on the client too. Never retry arbitrary shell input as if it were a ticketed allocation.",
                    "Run two reviewers under one scheduler next. Measure visible frame latency and cancellation under slow storage. The two-agent timing is not a capacity guarantee.",
                    "Try the typed provider boundary with a real Gents conversation, including composition, accessibility and restore after the host itself dies. Keep a browser available for genuinely web-native content.",
                    "Qualify a dedicated Android handset and an iPhone on the enrolled gateway. Require real keyboard, accessibility, lock, eviction, network crossover and revoked-access observations.",
                ]
            )
            + f'<p><a href="{REPLAY}">Reproduce the experiments ↗</a> · <a href="https://github.com/shahzadlone/gentrix/tree/main/lab/desktop/engineering/runtime">Source and observations ↗</a></p>',
        ),
    }

    def styled(*args, **kwargs):
        kwargs["css"] += (
            "article,article details{min-width:0}.hand figure{max-width:370px;margin:22px auto}.hand figure img{max-height:68vh;object-fit:contain}.switch button{min-height:44px}"
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "Did it happen twice?",
        "Did it happen twice?",
        'Recover a split, keep editing through a crash, and find a missing receipt on Android. <a href="#workspace">Start with the pane ↓</a>',
        chapters,
        data,
        [
            (str(len(cuts)), "Coordinator cuts"),
            (f"{overlap:.2f} s", "Model overlap"),
            (str(simultaneous), "Shell replies in overlap"),
            ("0", "Physical phones"),
        ],
        shot(coop["shots"][-1]),
    )
