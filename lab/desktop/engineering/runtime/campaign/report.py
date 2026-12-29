"""One decision per chapter. Keep the evidence next to each limit."""

from statistics import median

from ...report import cards, page, panels, p95, read
from ..conversation.report import chapter as conversation
from ..dispatch.report import chapter as dispatch
from ..visible.report import chapter as visible


def campaign(document, table, figure, bullets):
    d = read("runtime/campaign")

    def shot(pair):
        stem, caption = pair
        return figure("engineering/runtime/campaign/" + stem + ".webp", caption)

    def gallery(name, labels, source, phone=False):
        result = panels(
            name,
            [
                (label, shot(pair))
                for label, pair in zip(labels, source["shots"], strict=True)
            ],
        )
        return '<div class="hand">' + result + "</div>" if phone else result

    a = d["returning"]
    cases = a["cases"]
    manual = sum(r["manual"] for r in cases)
    cp = d["checkpoint"]
    bad = cp["rollback"]
    scales = d["scale"]
    warm = scales["warm_ms"]
    fresh, echo = zip(*scales["cold_ready_and_echo_ms"])
    earlier = d["fixed"]["groups"]["noise"]["p95"]
    now = d["visible"]["groups"]["noise"]["p95"]
    mobile = d["journey"]["remote"]
    seat = d["android"]
    b = d["bay"]
    boot = d["agentboot"]
    offline = d["cold"]["offline"]
    guest = d["guests"]
    routes = d["manifest"]["results"]
    assert all(status == "passed" for status in routes.values())
    assert len(cases) == 12 and manual == 4 and bad["expected"] != bad["observed"]
    assert guest["same_epoch"] and guest["recovered_drafts"] and guest["park_hidden"]
    assert seat["arrivals"] == seat["saved_rows"] == 1 and b["source_preserved"]
    assert not offline["shells"] and offline["run"] == "offline"
    assert (
        boot["recovery"]["journal"]["after"]
        == boot["reboot"]["journal"]["after"]
        == "verified"
    )
    assert all(
        d["roaming"][k]["interrupted"]["rows_after_commit"] == 1
        for k in ("firefox", "chromium")
    )
    chapters = {}
    chapters["decision"] = (
        "Decision",
        "Build one Linux client, not another comparison",
        "A window is replaceable. The terminal, the user’s work and the proof of what ran must not depend on it.",
        cards(
            [
                (
                    "Start here",
                    "Rust + Qt Widgets",
                    "Rust owns sessions and input. Qt supplies the window, text editor and accessibility surface. Start with one shell.",
                    False,
                ),
                (
                    "Keep replaceable",
                    "Storage & renderer",
                    "Keep DefraDB.rs behind a local catalog and libghostty-vt behind a terminal interface. Keep SQLite WAL as the control.",
                    False,
                ),
                (
                    "Do not ship yet",
                    "Recovery & mobile",
                    "A consistent old snapshot passed local checks. Physical phone and assistive technology behavior remain unqualified.",
                    True,
                ),
            ]
        )
        + "<p>The earlier 15-candidate comparison plus Qt Quick narrowed the desktop question. All three finalists could host the same workspace. Qt Widgets combined a fast motion tail with native range selection. egui + AccessKit remains the fallback if packaging or the C++ boundary becomes untenable. GPUI needs to demonstrate safe interrupted composition. None of those earlier tests measured hardware scan-out.</p>"
        "<p>This campaign tests the recommended combination rather than reranking every toolkit. The policy is to replace an adapter only for a failed requirement or a measured bottleneck. The first bottleneck here was the application’s polling strategy.</p>"
        + table(
            ["Question", "Evidence", "Disposition"],
            [
                [
                    "Can I keep typing?",
                    f"{earlier:.0f} → {now:.0f} ms under output, p95",
                    "Use notifications; separate saves",
                ],
                [
                    "Can I get my workspace back?",
                    f"{len(cases)} desktop deaths, {manual} explicit retries",
                    "Keep original request IDs",
                ],
                [
                    "Which layout is latest?",
                    f"{len(cp['refused'])} conflicts refused; matching rollback accepted",
                    "Require independent freshness",
                ],
                [
                    "Can other spaces make progress?",
                    "Third space started before an older queued turn",
                    "Bound admission; verify slot release",
                ],
                [
                    "Can a tool be a peer?",
                    "Two typed sends; no send on reconnect",
                    "Own edits; use native session APIs",
                ],
                [
                    "Can I work from abroad?",
                    "Delayed TLS and a separate Android VM",
                    "Local drafts now; hardware gate open",
                ],
                [
                    "Can a Bay move?",
                    "Independent fork booted and changed a file",
                    "Offer verified copy, not live migration",
                ],
            ],
        )
        + "<p>“Passed” in the data means the experiment ran and observed its asserted outcome, including negative controls. It does not turn a demonstrated limitation into a release pass.</p>",
    )
    chapters["visible"] = visible(d["visible"], table, figure, bullets, d["fixed"])

    def dist(values, label, target=None):
        value = p95(values)
        gate = (
            "Reference only"
            if target is None
            else f"{'Within' if value <= target else 'Above'} {target} ms"
        )
        return [
            label,
            len(values),
            f"{median(values):.1f}",
            f"{value:.1f}",
            f"{max(values):.1f}",
            gate,
        ]

    def mib(kib):
        return f"{kib / 1024:.1f}"

    start, last = scales["after_close"][0], scales["after_close"][-1]
    chapters["scale"] = (
        "Scale",
        "How much does one more view cost?",
        "A replacement viewer, a fresh runtime and a real machine boot are different operations.",
        table(
            ["Measured path", "Runs", "Median ms", "p95 ms", "Max ms", "Proxy budget"],
            [
                dist(warm, "Existing shell → Qt readback", 150),
                dist(fresh, "New runtime → ready"),
                dist(echo, "New runtime → Qt echo", 1000),
            ],
        )
        + "<p>The same display served 100 different Qt processes. Each exposed a marker from the original PID in its observed state and yielded a full X image. A final command checked the original shell variable. The observer requests a repaint; this is a launch proxy, not the unassisted pixel detector used for Return. Then 20 independent catalogs and sets of processes started with 100 other PTYs still present. Ready and echo share the same start. The OS file cache was not flushed. Quantiles use nearest rank.</p>"
        + f"<p>Across viewer replacements the same runtime and child inventory held {start['fds']} → {last['fds']} file descriptors and {mib(start['pss_kib'])} → {mib(last['pss_kib'])} MiB proportional memory. This short repetition cannot prove absence of leaks.</p>"
        + table(
            [
                "Selected PTYs",
                "Spaces",
                "Terminal group MiB",
                "Coordinator MiB",
                "Group FDs",
                "Coordinator FDs",
            ],
            [
                [
                    r["ptys"],
                    r["spaces"],
                    mib(r["terminals"]["pss_kib"]),
                    mib(r["coordinators"]["pss_kib"]),
                    r["terminals"]["fds"],
                    r["coordinators"]["fds"],
                ]
                for r in scales["footprint"]
            ],
        )
        + "<p>Linux /proc samples, not private allocations. The first two terminal groups include one space’s shells, keeper and node. Their single coordinator also serves two other spaces. At 100, the inventory covers three independent runtimes (48 + 48 + 4), nine spaces in total. It is not 100 tabs in one space. Each runtime answered an independent shell command.</p>"
        + table(
            [
                "Simultaneous windows",
                "Combined PSS MiB",
                "Private dirty MiB",
                "Open FDs",
            ],
            [
                [r["readers"], mib(r["pss_kib"]), mib(r["dirty_kib"]), r["fds"]]
                for r in scales["viewers"]
            ],
        )
        + "<p><strong>Decision:</strong> Open additional views on demand. Do not prelaunch a separate desktop for each tab. Test startup against the packaged client before claiming the Linux budget.</p>",
    )
    chapters["returning"] = (
        "Client loss",
        "Did the split already happen?",
        "The new desktop can check the old request without replaying it. Opening a second shell is a separate action.",
        gallery("return", ["Not found", "Already there", "Keeper changed"], a)
        + table(
            [
                "Cut for both New and Split",
                "Also killed coordinator",
                "Manual requests",
                "Already found",
            ],
            [
                [
                    label,
                    "Yes" if key not in ("saved", "received") else "No",
                    sum(r["manual"] for r in cases if r["point"] == key),
                    sum(not r["manual"] for r in cases if r["point"] == key),
                ]
                for key, label in [
                    ("saved", "Ticket saved locally"),
                    ("staged", "Next witness staged"),
                    ("catalog", "Catalog intent committed"),
                    ("grown", "PTY appended"),
                    ("committed", "Final layout published"),
                    ("received", "Reply reached old desktop"),
                ]
            ],
        )
        + f"<p>The window saves the space, operation, target, request ID and keeper generation, not command text. Startup only inspects. In {manual} cases a deliberate Finish request reused the same ID. In the other {len(cases) - manual}, the replacement found the result without resending. Every case ended with one additional shell, the old shell variable intact and the intervening selection respected. A changed generation permits dismissal only. A malformed local record pauses allocation.</p>"
        + f"<p>At the runtime boundary, {d['allocation']['concurrent_replies']} concurrent callers for one ticket produced {d['allocation']['concurrent_shells']} extra shell. The separate growth test went from {d['demand']['initial']} to {d['demand']['full']} shells and rejected stale, foreign, observer and over-limit requests. This is not yet general recovery for arbitrary tool commands.</p>",
    )
    chapters["storage"] = (
        "Storage",
        "A valid snapshot can still be old",
        "When both the saved layout and its local witness rolled back together, the runtime accepted an earlier tab selection.",
        cards(
            [
                (
                    "Partial inconsistency",
                    f"{len(cp['refused'])} refused",
                    "The runtime could detect a missing or inconsistent copy.",
                    False,
                ),
                (
                    "Complete rollback",
                    f"Tab {bad['observed']} opened",
                    f"Tab {bad['expected']} was the last selection. The older matching pair looked valid.",
                    True,
                ),
            ]
        )
        + bullets(cp["refused"])
        + "<p>After an interrupted commit, only the staged copy that matched the catalog could complete publication. It produced one new shell. A blocked staging path fenced new changes for its space; another space answered. These are deliberately manipulated lab snapshots, not a database corruption rate or a comparison of storage engines.</p>"
        + "<p><strong>Decision:</strong> Retain DefraDB.rs as the first implementation, not as the sole evidence that work is current. Keep terminal output independent of storage. Require a later generation witnessed outside the restore domain, or declare freshness unknown and reconcile with the keeper and recipient. Do not reissue side effects on that evidence alone. Changing databases would not solve the shared rollback.</p>"
        + "<h3>Different failure: the entire machine stopped</h3>"
        + f"<p>The Linux guest was killed after a park reply. On restart the catalog retained {len(offline['layout']['tabs'])} tabs, including the parked one, with {len(offline['shells'])} surviving shells. Input returned offline. Starting fresh required an explicit decision. A stale request could not reach the replacement shell.</p>"
        + table(
            ["Agent interruption", "Before reconciliation", "After", "Journal rows"],
            [
                [
                    label,
                    d[k]["before"],
                    d[k]["after"],
                    " → ".join(map(str, d[k]["records"])),
                ]
                for k, label in [
                    ("pending", "Question pending"),
                    ("before", "Before delivery"),
                    ("after", "Effect before reply"),
                    ("both", "Both services lost"),
                ]
            ],
        )
        + "<p>A separate two-boot Linux test used the interrupted agent disk. Native evidence and the independent file observation let the first recovery finish the journal, not rerun the write. The second boot confirmed that record without appending another. A missing receipt on its own remains uncertain.</p>",
    )
    chapters["dispatch"] = dispatch(d["dispatch"], table, figure, bullets)
    chapters["conversation"] = conversation(d["conversation"], table, figure, bullets)
    chapters["phone"] = (
        "Remote",
        "Keep the draft close, not the whole desktop",
        "The wide-area rehearsal and Android keyboard test use different recipients. Neither measures a real phone over a mobile network.",
        gallery(
            "review",
            ["Narrow", "Allow once", "Reply lost", "Receipt", "Revoked"],
            mobile,
            True,
        )
        + table(
            ["Added RTT", "Settled refresh · three runs (ms)", "Median ms"],
            [
                [
                    f"{delay} ms",
                    ", ".join(f"{v:.0f}" for v in times),
                    f"{median(times):.0f}",
                ]
                for delay, times in sorted(
                    mobile["refresh_ms"].items(), key=lambda t: int(t[0])
                )
            ],
        )
        + f"<p>Enrolled browser, real Rust gateway, actual Gents approval. The relay delays the TLS stream in both directions, not radio setup, packet loss or network handoff. At {mobile['delay_ms']} ms added RTT the gateway died after verification but before the response. A receipt lookup took {mobile['lookup_ms']:.0f} ms after restart. Revocation denied existing and fresh connections. The narrow review did not grant a general terminal.</p>"
        + "<h3>Can the keyboard and the request survive separately?</h3>"
        + gallery(
            "vm",
            ["Type", "Switch apps", "Lost reply", "Access removed", "Found once"],
            seat,
            True,
        )
        + f"<p>Android {seat['android']} x86-64 in QEMU, Lightning browser, LatinIME taps. A second browser process reopened the same reference, was refused, then read the receipt after authorization returned. {seat['arrivals']} arrival, {seat['saved_rows']} stored row. This lane uses a disposable note service and an isolated local bridge, not the Rust approval gateway.</p>"
        + "<p>Chromium and Firefox separately took the note service offline before and after commit. Only a definitive absence unlocked an explicit retry. The local handset worksheet checked cover, history, keyboard input and small layouts without network requests. Its observer waits for the outgoing document’s recorded pagehide before going back; a visibility change alone is not credited.</p>"
        + "<p><strong>Decision:</strong> Begin with a local composer and a narrow receipt reader. Keep pending text private, show last-confirmed state and do not guess whether a timeout meant success. Physical iPhone and Android lock screens, app snapshots, accessibility, keyboards, roaming, battery and thermal behavior are not qualified.</p>",
    )
    chapters["bay"] = (
        "Bay",
        "Transfer a copy, not a running process",
        "Detaching locally preserved the shell. Moving an archive created a different workspace. The UI should never call these the same operation.",
        f"<p>We enrolled an empty copy-mode project with networking off and a process barrier. In a real PTY, Ctrl+] left the preview in <strong>{b['detach']}</strong> state. Opening it again returned the same shell PID and a variable changed only in memory. That is the local operation a parked Bay terminal needs. It does not exercise the Gentrix timer or the last-job policy.</p>"
        + f"<p>After stopping, a fresh command created a marker and {b['payload_bytes']:,} random bytes. The trial verified {b['verified_points']} checkpoint entries and exported the stopped workspace. The table uses measured transfer counters, not estimated animation time.</p>"
        + table(
            [
                "Operation",
                "Verified bytes",
                "Progress",
                "Copied chunks",
                "Reused",
                "Remaining",
            ],
            [
                [
                    label,
                    f"{r['verified_bytes']:,}",
                    f"{100 * r['verified_bytes'] / r['total_bytes']:.1f}%",
                    r["copied_chunks"],
                    r["reused_chunks"],
                    r["missing_chunks"],
                ]
                for label, r in zip(
                    ["Pause", "Inspect", "Resume and pause", "Complete"],
                    b["progress"],
                    strict=True,
                )
            ],
        )
        + "<p>Inspecting with different transfer parameters failed. A partial destination was never offered as complete. A second private registry verified the final archive, previewed the fork and confirmed that exact plan. Its new identity had no host binding. A command inside the copy read both files, verified the large payload and changed the marker. A second command inside the original proved the original marker and bytes were intact.</p>"
        + "<p><strong>Decision:</strong> Keep the repairable source until the destination has booted and passed a workload check. Track copying, verification, opening and handoff separately. Copy mode was a test fixture, not a new default. Both registries ran on one host. There was no cross-host transport, live RAM, active network connection, private home or inherited agent authority transferred by this test.</p>",
    )
    chapters["finish"] = (
        "Stop rule",
        "What would reopen a decision?",
        "Close the architecture comparison. Carry each remaining product risk to the environment that can actually test it.",
        table(
            ["Owner", "Before enabling", "Evidence required"],
            [
                [
                    "Desktop",
                    "Default local use",
                    "Signed install, upgrade and rollback; physical input, text composition, scale, screen reader and display handoff on each OS",
                ],
                [
                    "Runtime",
                    "Unattended actions",
                    "Freshness across restores, old-client compatibility, full disk, bounded queues, stop during tool execution and permission revocation",
                ],
                [
                    "Terminal",
                    "Responsiveness claim",
                    "Real keyboard to display against a direct terminal, mixed monitor rates, sustained load, energy and suspend/resume",
                ],
                [
                    "Mobile",
                    "Remote writes",
                    "Enrolled iOS and Android devices, real handoff and lock, revoked sessions, privacy snapshots and reader navigation",
                ],
                [
                    "Bay",
                    "Move rather than copy",
                    "Independent machines, large worktrees, insufficient space, incompatible images, loss during cutover, rollback and single writer",
                ],
                [
                    "Providers",
                    "General tool hosting",
                    "Authorized accounts, stream interruption, independent scope and accessibility for every supported guest",
                ],
            ],
        )
        + "<p>Use a supported API before foreign-window capture. The mixed-pane control retained shell generation, hid parked guests and restored test drafts after explicit restarts. The separate two-model control verified one permitted effect and one denial. Neither establishes universal guest support.</p>"
        + f"<h3>Replay boundary</h3><p>{len(routes)} runner lanes, including an extra agent-boot result inside the dual-service failure. Results are from Linux {d['manifest']['kernel']}, not pooled with earlier builds. All data includes per-trial timings, unsuccessful attempts, binary digests and the exact execution groups. Raw profiles, private keys, models and working directories are excluded.</p>"
        + "<p>Use the repository’s <code>research/desktop-trial.md</code> → Architecture decision campaign. Change one decision only if the platform gate fails, a dependency changes materially or a reproducible issue invalidates its evidence.</p>",
    )

    def styled(*args, **kwargs):
        kwargs["css"] += (
            "article,article details{min-width:0}article code{overflow-wrap:anywhere}.hand figure{max-width:360px;margin:22px auto}.hand figure img{max-height:65vh;object-fit:contain}"
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "What to build",
        "One runtime, replaceable views",
        'Follow a keystroke to visible output, a split through a crash and a remote approval past a lost reply. <a href="#decision">Read the decision</a> or <a href="#finish">see what still blocks release</a>.',
        chapters,
        d,
        [
            (f"{now:.0f} ms", "Busy split · visible p95"),
            (str(len(warm)), "Window replacements"),
            (str(len(cases)), "Interrupted allocations"),
            ("2 registries", "Bay copy and boot"),
        ],
        shot(a["shots"][1]),
    )
