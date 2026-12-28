"""The native service study, separate from the original keeper-only report."""

import json
from pathlib import Path
from statistics import median

from ..report import cards, page, panels, p95

SITE = "https://github.com/shahzadlone/gentrix/"


def native_runtime(document, table, figure, bullets):
    evidence = json.loads(Path(__file__).with_name("service.json").read_text())
    live = evidence["journey"]
    ui = live["ui"]
    phone = live["remote"]
    cold = evidence["cold"]
    old, offline, new = [cold[k] for k in ("before", "offline", "restart")]
    assert old["boot_id"] != offline["boot_id"] == new["boot_id"]
    assert old["epoch"] == offline["epoch"] != new["epoch"]
    assert old["file"] == offline["file"] == new["file"]
    assert old["layout"] == offline["layout"] == new["layout"]
    assert [s["ptys"] for s in (old, offline, new)] == [12, 0, 4]
    assert live["model_requests"] == 2 and ui["question"] != phone["question"]
    assert phone["sha"] == live["witness"]["sha256"] and live["witness"]["events"] == [
        "create",
        "modify",
        "close-write",
    ]
    assert [e["op"] for e in phone["events"] if e["op"] != "state"] == [
        "decide",
        "lookup",
    ]
    assert (
        phone["controls"]["revoked_warm"] == phone["controls"]["revoked_fresh"] == 403
    )
    assert live["keeper"]["old"] != live["keeper"]["new"]
    assert live["keeper"]["old_shell"] != live["keeper"]["new_shell"]

    def shot(item):
        name, caption = item
        return figure("engineering/runtime/images/" + name + ".webp", caption)

    def sequence(key, labels, items):
        return panels(
            key,
            [(label, shot(item)) for label, item in zip(labels, items, strict=True)],
        )

    assert live["audit"] == "confirmed" and evidence["both"]["after"] == "verified"
    explanations = [
        "Review exactly one write, not the next command. The request fingerprint identifies the proposed action in this session.",
        "Only the view changes. A partly typed line is still in Notes. The test completes the expression, then checks the evaluated result.",
        "A policy denial gets its own receipt. The watcher saw no creation, temporary write or removal. A later identical prompt must get a new question.",
        "Build has two shells on its first tab. The second tab has a third shell. Switching the active pane updates the little layout map.",
        "The two-shell tab moves to the shelf together. Its PTYs keep running. A hidden pane cannot receive another command here.",
        "The old loop variable still evaluates to 32. Both shell PIDs and the keeper generation agree. This is reattachment, not replay.",
    ]
    tour = panels(
        "workspace-shot",
        [
            (name, shot(item) + "<p>" + text + "</p>")
            for name, item, text in zip(
                ["Jump to Gents", "Back to Notes", "Deny", "Split", "Park", "Recover"],
                ui["shots"],
                explanations,
                strict=True,
            )
        ],
    )
    labels = {
        "baseline": "Baseline · no imposed delay",
        "review": "Review + 19 state requests",
        "phone": "Remote exercise, including restart",
        "gents": "Gents restart",
        "keeper": "Build keeper loss + replacement",
    }
    rows = []
    for key, label in labels.items():
        window = live["windows"][key]
        samples = window["roundtrips_ms"]
        rows.append(
            [
                label,
                len(samples),
                f"{median(samples):.2f}",
                f"{p95(samples):.2f}" if len(samples) >= 20 else "—",
                f"{max(samples):.2f}",
                round(window["window_ms"], 1) if "window_ms" in window else "—",
            ]
        )
    latencies = table(
        [
            "While Notes was running",
            "Samples",
            "Median ms",
            "p95 ms",
            "Max ms",
            "Window ms",
        ],
        rows,
    )
    cuts = []
    for name, title in [
        ("pending", "Gents lost with question open"),
        ("before", "Rust lost before dispatch"),
        ("after", "Rust lost after the effect"),
        ("both", "Same cut, then Gents lost too"),
    ]:
        case = evidence[name]
        assert case["turns"] == 1 and case["before"] == "uncertain"
        assert case["witness"]["events"] == (
            ["create", "modify", "close-write"] if name in ("after", "both") else []
        )
        assert case["records"] == [
            int(name != "pending"),
            (2 if case["after"] == "verified" else int(name != "pending")),
        ]
        cuts.append(
            [
                title,
                case["witness"]["bytes"] or 0,
                " → ".join(map(str, case["records"])),
                case["after"].title(),
                case["restart_ms"],
            ]
        )
    assert (
        evidence["before"]["after"] == "uncertain"
        and evidence["after"]["after"] == "verified"
    )
    result = table(
        [
            "Separate fault injection",
            "Observed bytes",
            "Events before → after check",
            "Last proven state",
            "Rust restart ms",
        ],
        cuts,
    )
    mobile = sequence(
        "touch",
        ["320 px", "390 px", "Lost reply", "Receipt", "Revoked"],
        phone["shots"],
    )
    link = table(
        ["Added RTT", "Touch → settled Refresh · all ms", "Median ms"],
        [
            [
                f"{delay} ms",
                " · ".join(f"{x:.1f}" for x in times),
                f"{median(times):.1f}",
            ]
            for delay, times in sorted(
                phone["refresh_ms"].items(), key=lambda x: int(x[0])
            )
        ],
    )
    boots = table(
        [
            "Stage",
            "Boot ID prefix",
            "Notes keeper prefix",
            "Machine PTYs",
            "Lines on disk",
        ],
        [
            [label, s["boot_id"][:8], s["epoch"][:8], s["ptys"], len(s["file"])]
            for label, s in zip(
                ("Working", "Cold open", "Start Notes"),
                (old, offline, new),
                strict=True,
            )
        ],
    )
    timeout = phone["delay_ms"]
    body = {
        "workspace": (
            "Native tour",
            "Leave a question open. Get something else done.",
            "Six captures of the running Qt client. Choose a step, then enlarge the image to inspect it.",
            tour
            + f"""<h3>What was live?</h3><p>A local Qwen turn in Gents rc8, Bash on real PTYs, the candidate libghostty-vt build and a desktop on a private X server. XTest drove the same shortcuts as a person. Switching to Notes, typing a calculation and observing 84 took {ui["beta_ms"]} ms including automation. The review was {"still in flight" if ui["review_in_flight_at_first_output"] else "already available"} at that point.</p><p>The three spaces are fixed. Each owns four prestarted PTYs; opening a tab or split assigns an unused one. Parking here tests preservation, not timeout or destruction. The client is a line-entry engineering build, with one Gents session, not a general TUI renderer or a full agent tree.</p>""",
        ),
        "owner": (
            "Ownership",
            "Who can change what?",
            "The desktop and phone can disconnect. Neither owns the PTY, the approval decision or the stored outcome.",
            cards(
                [
                    (
                        "Desktop",
                        "Qt Widgets",
                        "A separate request in flight per space. Replies update their own view. No automatic command retry.",
                        False,
                    ),
                    (
                        "Runtime",
                        "Rust",
                        "A private worker, bounded mailbox and DefraDB.rs head per space. The Rust decision reducer runs behind a private pipe.",
                        False,
                    ),
                    (
                        "Terminal",
                        "Keeper",
                        "One keeper per space. A replaceable admission process grants input. A new keeper requires a new generation.",
                        False,
                    ),
                    (
                        "Remote",
                        "TLS 1.3",
                        "Rust gateway, enrolled client certificate and one fixed target. Only state, decide and lookup. No terminal route.",
                        False,
                    ),
                ]
            )
            + """<p>The previous Python coordinator is gone. Python launches disposable appliances, constrains the test model and observes outcomes. It does not route a command or approval. The Rust adapter checks native queue identity, policy revision, supervisor lifetime, workspace mutation events, exact arguments and the completed action. It talks to a private rc8 interface, not a supported public approval API.</p><p>Each layout or decision update uses compare-and-save, file and directory sync, readback and a signed local checkpoint. A mismatched checkpoint stops startup. The signing key and checkpoint are on the same disk: they do not prove freshness after total rollback. Rewriting the bounded head (64 events) is a lab expedient, not a production journal design.</p>""",
        ),
        "latency": (
            "Concurrent work",
            "Did Notes get blocked?",
            "The probe submits an expression and waits for a new computed row in the original shell. A response acknowledging input is not enough.",
            latencies
            + """<p>All rows use the same Notes PTY. Samples must start and finish within each experiment window. The remote window includes test setup, fresh browser instances and the gateway interruption. The baseline is a tight loop; during the other windows the probe pauses between attempts. These are observations under load, not a controlled toolkit ranking. Nearest-rank p95 is omitted below 20 samples.</p><p>Separate workers prevent one space from waiting for another’s model. The agent’s own worker still waits synchronously. The build does not yet prove same-space responsiveness or key-to-screen presentation latency.</p>""",
        ),
        "cuts": (
            "Crash matrix",
            "A file can exist without a recoverable receipt.",
            "Each row begins with a different isolated Gents node and one actual constrained tool request. All four restarts begin uncertain. No case prompts the model again.",
            result
            + f"""<p><strong>Pending:</strong> a new process cannot inherit the old question’s authority. <strong>Before:</strong> intent exists, but the runtime does not know whether it reached the recipient. <strong>After:</strong> the original node supplies a completed ATIF projection; its tool call and content hash must match the actual file. <strong>Both:</strong> after losing the native process as well, the final state was <strong>{evidence["both"]["after"]}</strong>. Presence of matching bytes alone is not provenance.</p><h3>What if the receipt was already saved?</h3><p>In the desktop journey, a fresh audit matched before the node was killed. Session identity returned in {live["gents_ms"]:.0f} ms. The independent repeat audit reported <strong>{live["audit"]}</strong>. The earlier stored decision and observed hash remained available. Keep historical evidence distinct from a new verification.</p><p>One desktop denial and one phone grant produced four events. The directory watcher saw create → modify → close-write for the grant only. Bash independently printed the phone’s hash: <code>{phone["sha"]}</code>.</p>""",
        ),
        "phone": (
            "Away from home",
            "The gateway died after the write.",
            f"The desktop was closed. At {timeout} ms of added round-trip delay, a touch client approved one creation. Rust verified it, then the gateway died before returning the reply.",
            '<div class="handset">'
            + mobile
            + "</div>"
            + f"""<p>The client reached “unconfirmed” after {phone["decision_ms"]:.0f} ms, including model completion and the forced disconnection. It stored only the question ID. A check during the outage stayed interrupted. The new listener bound the same port in {phone["restart_ms"]:.1f} ms. After a reload the receipt took {phone["lookup_ms"]:.0f} ms to retrieve. The gateway log contains one decision and one delivered lookup.</p>"""
            + link
            + """<p>Three refreshes per condition. A loopback relay delays encrypted stream chunks in both directions, including handshake traffic. This is not a real international route, TCP packet simulator, bandwidth cap, loss model or radio. Allow time for more than one delayed exchange.</p><details><summary>Identity and request checks</summary>"""
            + table(
                ["Probe", "Observed"],
                [[k.replace("_", " "), v] for k, v in phone["controls"].items()],
            )
            + """<p>Both viewport widths fit without horizontal scrolling. Visible targets measured at least 44 CSS pixels. These were Playwright Chromium sessions, not physical phones. Device trust, sleep, keyboard, system snapshots and handoff still need field tests.</p></details>""",
        ),
        "cold": (
            "Cold boot",
            "The layout came back. The jobs did not.",
            f"{cold['qemu']} · Linux {cold['kernel']}. Two KVM boots, the same ext4 disk, no network or host mounts.",
            boots
            + f"""<p>Four shells appended distinct lines. The guest synced the file <em>before</em> the final park. As soon as Rust acknowledged parking the split, the host killed QEMU without guest shutdown. The next kernel reached its offline view in {offline["ready_ms"]} ms from launch. Both tab maps, the selected tab, the parked pair and the four file lines matched. Independent checks found no old Bash, keepers or PTYs.</p><p>The old generation was only a reference. Offline input and a different generation were refused. Explicitly starting Notes created four fresh PTYs. All old shell variables were unset. No line was appended twice. This is an abrupt virtual power loss on one filesystem, not a guarantee about every disk. The cold guest excludes the agent and clients.</p><h3>Compare three smaller failures</h3>"""
            + table(
                ["Lost component", "Observed next operation"],
                [
                    [
                        "Admission node",
                        f"Reattached in {live['admission_ms']:.1f} ms; same shell. stty returned 28 rows × 93 columns.",
                    ],
                    [
                        "Rust coordinator",
                        f"Reopened in {live['restore_ms']:.1f} ms. Same parked split and {live['frozen_bytes']} frozen bytes at the same offset.",
                    ],
                    [
                        "Build keeper",
                        f"Offline first. Explicit restart moved shell {live['keeper']['old_shell']} to a new process ({live['keeper']['new_shell']}) and generation. Old input rejected.",
                    ],
                ],
            ),
        ),
        "next": (
            "Decision & replay",
            "Keep Rust in charge. Make recovery explicit.",
            "Keep Qt as the integration client, not a final toolkit commitment. Require the next operation to prove recovery.",
            bullets(
                [
                    "Separate the model wait from terminal work inside the same space. Keep the routing keys, remove the preallocated four-PTY limit and measure actual display latency.",
                    "Ask Gents for a durable, recipient-owned operation record queryable by request and tool-call ID. Capture proof before replying; do not authorize from a saved layout, fingerprint or matching file.",
                    "Keep the phone client narrow. Qualify physical Android and iPhone over an authorized long-distance connection, including revocation and cellular handoff. No automated viewport run closes that gate.",
                    "Keep DefraDB.rs private. Replace whole-head saves with bounded typed events and an independently protected freshness checkpoint. Test a cut between commit and checkpoint.",
                ]
            )
            + f'''<p><a href="{SITE}tree/main/lab/desktop/engineering/runtime">Source and captures</a> · <a href="{SITE}blob/main/research/desktop-trial.md#three-spaces-one-runtime">Reproduce all lanes</a> · <a href="{SITE}blob/main/PLAN.md#next-integrated-proofs">Design decisions</a></p>''',
        ),
    }

    def styled(*args, **kwargs):
        kwargs["css"] += (
            "article,article details{min-width:0}article code{overflow-wrap:anywhere}.handset figure{max-width:320px;margin:24px auto}.handset figure img{max-height:68vh;object-fit:contain}"
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "Three spaces, one runtime",
        "Three spaces, one runtime",
        'A live native desktop, a phone approval with no reply and a hard power cut. <a href="#workspace">Walk through the tested build ↓</a>',
        body,
        evidence,
        [
            ("3", "Concurrent spaces"),
            ("12", "Live shells"),
            ("4", "Decision cuts"),
            ("2", "Linux boots"),
        ],
        shot(ui["shots"][3]),
    )
