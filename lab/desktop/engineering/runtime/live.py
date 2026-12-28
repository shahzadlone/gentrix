"""Evidence from the on-demand runtime, native guests and field exercise."""

import json
from pathlib import Path
from statistics import median

from ..report import cards, page, panels, p95

SITE = "https://github.com/shahzadlone/gentrix/"
FIELD = "https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-handset.html"


def live_workspace(document, table, figure, bullets):
    data = json.loads(Path(__file__).with_name("live.json").read_text())
    run, guests, demand = (data[key] for key in ("journey", "guests", "demand"))
    ui, windows, phone = (run[key] for key in ("ui", "windows", "remote"))
    field = data["field"]
    assert run["model_requests"] == 2 and run["audit"] == "confirmed"
    assert (
        phone["question"] != ui["question"] and phone["sha"] == run["witness"]["sha256"]
    )
    assert run["witness"]["events"] == ["create", "modify", "close-write"]
    assert [event["op"] for event in phone["events"] if event["op"] != "state"] == [
        "decide",
        "lookup",
    ]
    assert (
        phone["controls"]["revoked_warm"] == phone["controls"]["revoked_fresh"] == 403
    )
    assert guests["same_epoch"] and guests["recovered_drafts"] and guests["park_hidden"]
    assert all(
        len({p["pid"] for p in guests[k]}) == 2 for k in ("desktops", "renderers")
    )
    assert (demand["initial"], demand["full"], len(demand["grow_ms"])) == (3, 18, 15)
    assert demand["unassigned"] == "offline" and field["network_requests"] == 0
    assert all(windows[k]["space"] == "alpha" for k in ("baseline", "review", "phone"))
    review = windows["review"]["enclosed_ms"]["review"]
    decision = windows["phone"]["enclosed_ms"]["decide"]
    assert review and decision

    def shot(item):
        name, caption = item
        return figure("engineering/runtime/captures/" + name + ".webp", caption)

    def tour(key, labels, shots):
        return panels(
            key,
            [(label, shot(item)) for label, item in zip(labels, shots, strict=True)],
        )

    def times(label, samples):
        return [
            label,
            len(samples),
            f"{median(samples):.2f}",
            f"{p95(samples):.2f}" if len(samples) >= 20 else "—",
            f"{max(samples):.2f}",
        ]

    latency = table(
        ["Ridgeline shell", "Commands", "Median ms", "p95 ms", "Max ms"],
        [
            times("No active agent turn", windows["baseline"]["roundtrips_ms"]),
            times("Preparing the proposal", review),
            times("Processing the decision", decision),
        ],
    )
    cold = data["cold"]
    assert [cold[k]["ptys"] for k in ("before", "offline", "restart")] == [6, 0, 4]
    assert (
        cold["before"]["layout"]
        == cold["offline"]["layout"]
        == cold["restart"]["layout"]
    )
    assert cold["before"]["file"] == cold["offline"]["file"] == cold["restart"]["file"]
    power = data["agentboot"]
    first, second = power["recovery"], power["reboot"]
    assert first["boot_id"] != second["boot_id"] and first["agent"] == second["agent"]
    assert first["agent"]["proposal"]["question"] == data["both"]["question"]
    assert (
        first["witness"]["sha256"]
        == second["witness"]["sha256"]
        == data["both"]["witness"]["sha256"]
    )
    assert (
        first["journal"]["reconcile"] == "saved"
        and second["journal"]["reconcile"] == "blocked"
    )
    assert (
        second["journal"]["audit"] == "confirmed"
        and second["journal"]["lookup"] == "saved"
    )
    assert first["journal"]["epoch"] == second["journal"]["prior_epoch"]
    boot_rows = []
    for b in (first, second):
        j = b["journal"]
        assert b["backend"]["inference_attempts"] == b["witness"]["work_events"] == 0
        assert (
            j["epoch"] != j["prior_epoch"]
            and j["stale"] == "stale"
            and j["redelivery"] == "unknown"
        )
        boot_rows.append(
            [
                b["boot_id"][:8],
                f"{b['agent_audit_ms']:.0f}",
                j["before"],
                f"{j['prior_records']} → {j['records']}",
                j["reconcile"],
                j.get("audit", "—"),
            ]
        )
    cuts = []
    for key, label in [
        ("pending", "Open question · lose Gents"),
        ("before", "Intent · lose Rust"),
        ("after", "Effect · lose Rust"),
        ("both", "Effect · lose both"),
    ]:
        item = data[key]
        assert item["before"] == "uncertain" and item["turns"] == 1
        assert item["after"] == (
            "verified" if key in ("both", "after") else "uncertain"
        )
        cuts.append(
            [
                label,
                item["witness"]["bytes"] or 0,
                " → ".join(map(str, item["records"])),
                item["after"],
            ]
        )
    sample = field["chromium"]["after_back"]["events"]
    assert sample["starts"] == sample["ends"] == 1 and sample["updates"]
    assert field["chromium"]["denied"]["storage"] == "denied"
    pictures = [
        ("editing", "Chromium · a committed accented phrase, not a hardware keyboard."),
        ("turned", "A wide, short viewport. This is a resize, not sensor rotation."),
        ("covered", "Firefox · return from browser history with the text covered."),
        ("receipt", "The receipt contains counters and choices, not the sample text."),
        (
            "reopened",
            "Chromium · new browser process, same local profile. Reveal requires a tap.",
        ),
        (
            "denied",
            "The same page on an opaque origin warns that only memory is available.",
        ),
    ]
    assert sorted(name + ".webp" for name, _ in pictures) == field["images"]
    body = {
        "workspace": (
            "Native tour",
            "The next command stays in the same tab.",
            "Gents is preparing a file proposal on the right. The expression on the left already returned 63. These are captured pixels from the Linux build, not a design mockup.",
            tour(
                "workspace-shot",
                [
                    "While generating",
                    "Find request",
                    "Resume draft",
                    "Deny",
                    "Split",
                    "Park",
                    "Recover",
                ],
                ui["shots"],
            )
            + f"""<p>The driver used the desktop keyboard shortcuts, typed a complete line, submitted it and observed the evaluated row in {ui["same_ms"]:.0f} ms, including automation and UI polling. It then worked in Notes and returned to the exact pending question. The denial produced no file. A second review, with a different question ID, ran the concurrency and phone tests below.</p>""",
        ),
        "latency": (
            "Command timing",
            "How much does the shell wait?",
            "Each measurement ends at computed output from the original Bash process. An input acknowledgment alone does not count.",
            latency
            + """<p>Each concurrent sample saw the same active operation at both ends. The review interval includes Gents, local constrained Qwen inference and native validation; the decision includes tool execution and persistence. These are not isolated GPU timings. Baseline runs back to back; the sampler pauses 23 ms between attempts. Nearest-rank p95 requires 20 samples. A single loaded Linux workstation cannot predict display latency on another device.</p>"""
            + cards(
                [
                    (
                        "Same tab",
                        "19 concurrent reads",
                        "All returned during the review. A split created a new shell that survived the decision and coordinator replacement.",
                        False,
                    ),
                    (
                        "Competing operations",
                        "Busy, not queued",
                        "A second review could not silently start later. Parking the review tab was refused while the operation or question was outstanding.",
                        False,
                    ),
                    (
                        "Ownership",
                        "One committer",
                        "The Gents worker waits independently. The space saves its current layout and decision history together; it never installs an old layout from the model worker.",
                        False,
                    ),
                ]
            )
            + "<p>The desktop uses a separate socket for model calls. Only the ordered input and polling path renders snapshots. Full-frame reads, allocation and DefraDB.rs sync still share the space thread. A stalled disk or slow terminal can still delay input.</p>",
        ),
        "demand": (
            "Shell growth",
            "Start with three shells, not twelve.",
            "The earlier prototype reserved four terminals per space. This one starts one per space and grows an existing keeper only for a new tab or split.",
            table(
                ["Operation", "Observed result"],
                [
                    ["Cold launch", "3 spaces · 3 distinct Bash processes and PTYs"],
                    [
                        "15 allocations",
                        f"{median(demand['grow_ms']):.2f} ms median · {max(demand['grow_ms']):.2f} ms slowest, including durable layout and reply",
                    ],
                    ["At capacity", "16 in Build + 2 elsewhere · overflow refused"],
                    [
                        "Admission replaced",
                        "All 16 writer generations advanced. Shell IDs and screens stayed the same.",
                    ],
                    [
                        "Coordinator replaced",
                        f"Shell {demand['retained']} expanded its original variable to 847 after recovery.",
                    ],
                    [
                        "Unassigned shell",
                        "Notes opened offline. Input refused. Build retained its keeper.",
                    ],
                ],
            )
            + """<p>Independent checks paired every Bash PID with a unique terminal. The keeper compares the generation, expected count and control role before allocating. An observer, old count and wrong keeper cannot grow it. The experiment limits each tab to four terminals and each space to sixteen. It does not recycle IDs.</p><p><strong>Unresolved boundary:</strong> a keeper can allocate before the catalog records the pane. We intentionally created this mismatch with the service stopped. Blocking input prevents accidental adoption but leaves a live orphan. Production needs a durable allocation ID, inventory repair and an explicit inspect, adopt or end decision.</p>""",
        ),
        "guests": (
            "Mixed panes",
            "One tab, three independent lifetimes.",
            "A real shell, a local two-page site and the unmodified Gents Desktop setup window. Look for “alpine” in Chromium and “trails” in Gents. Both return after parking. A crash is different.",
            tour(
                "mixed",
                [
                    "Edit both",
                    "Park",
                    "Recover",
                    "Browser lost",
                    "Gents lost",
                    "Start fresh",
                ],
                guests["shots"],
            )
            + table(
                ["View", "Original PID", "Replacement PID", "Evidence"],
                [
                    [
                        "Bash",
                        guests["shell"],
                        "None",
                        "Same epoch, PID, scrollback and shell variable",
                    ],
                    [
                        "Chromium",
                        *[x["pid"] for x in guests["renderers"]],
                        "New route note “summit” survives Gents loss",
                    ],
                    [
                        "Gents Desktop",
                        *[x["pid"] for x in guests["desktops"]],
                        "New setup field accepts “forest”",
                    ],
                ],
            )
            + f"""<p>Qt WebEngine {guests["webengine"]} · Chromium {guests["chromium"]} · Gents Desktop rc8, Tauri/WebKitGTK. The web viewport went from {guests["layouts"][0]["viewport"].split()[-1]} to {guests["layouts"][1]["viewport"].split()[-1]}. Parking hid the nested display; recovery restored the smaller bounds, original processes and both edits. The desktop driver read the visible text with OCR and checked each new process before sending more input.</p><p>The renderer ran with Linux filter mode and no-new-privileges. The vendor app saw its own nested X display, private home and separate namespaces, not the workspace socket. These checks are not a security review. There is no account or model in this setup screen. It is a separate trial from the live agent. X11 hosting is a feasibility result, not a portable embed API.</p>""",
        ),
        "power": (
            "Agent reboot",
            "Recover the result without running the tool again.",
            "A real Gents tool created five bytes. Rust died before storing its receipt. Gents was then killed. The two guests started from the stopped node and one-record journal, not a repaired host catalog.",
            table(
                [
                    "Linux boot",
                    "To agent check · ms",
                    "Prior state",
                    "Records",
                    "Reconcile",
                    "Audit",
                ],
                boot_rows,
            )
            + f"""<p><strong>First boot.</strong> Rust opened offline. An explicit fresh start changed the shell epoch without changing the historical decision fingerprint. The guest checked the same requester, session, policy scope, request, call, arguments, completed native trace and file hash. Reconciliation saved the second record. The host killed QEMU without guest shutdown after observing that reply.</p><p><strong>Second boot.</strong> A new kernel used the same ext4 disk. Lookup found the receipt; an independent audit confirmed it. Repeating reconciliation was blocked. Both boots rejected the prior epoch and treated redelivery as unknown, not a new grant. The boot times stop at the independent native trace check, before Rust recovery and reconciliation.</p><p>File SHA-256: <code>{first["witness"]["sha256"]}</code>. No model was installed. The observer returned 503 to {sum(b["backend"]["model_list_503"] for b in (first, second))} model-list probes. No inference attempts or work-directory mutations were observed on either boot. The node’s readiness label alone is not proof of a runnable backend.</p><h3>Independent process cuts</h3>"""
            + table(
                ["Cut", "File bytes", "Journal records", "Evidence after restart"], cuts
            )
            + """<p>The original action happened before the disk copy. This is not a power cut during that write, nor a process checkpoint. A separate terminal-only KVM cut preserved tab geometry and four saved lines: six live PTYs became zero, then four new ones after explicit restart. The old variables did not return. Local signatures cannot detect rollback of the entire disk.</p>""",
        ),
        "phone": (
            "Remote decision",
            "One approval. No reply. Check, don’t resend.",
            "This is the authenticated phone-sized browser, not the local handset exercise. The desktop had closed. The gateway was killed after verification but before returning a decision.",
            '<div class="phone">'
            + tour(
                "remote",
                ["320 px", "Review", "Lost reply", "Check receipt", "Revoked"],
                phone["shots"],
            )
            + "</div>"
            + f"""<p>With 240 ms of added round-trip delay the view became unconfirmed after {phone["decision_ms"]:.0f} ms. The original question ID survived. After gateway restart the receipt check took {phone["lookup_ms"]:.0f} ms. One decision, one delivered lookup, one observed file creation. Revocation rejected both an existing connection and a new one. The gateway offers no shell input.</p>"""
            + table(
                ["Added RTT · ms", "Settled Refresh · all ms"],
                [
                    [delay, " · ".join(f"{v:.1f}" for v in values)]
                    for delay, values in sorted(
                        phone["refresh_ms"].items(), key=lambda pair: int(pair[0])
                    )
                ],
            )
            + "<p>Loopback TLS with delayed stream delivery. Not a carrier network, packet-loss test or physical handheld.</p>",
        ),
        "field": (
            "Try your phone",
            "Does your draft come back?",
            "No handset was attached. These are browser exercises on Linux. The standalone page lets a person check the missing interactions without installing Gentrix or sharing a real draft.",
            f'''<p><a href="{FIELD}">Open the handset exercise ↗</a> · <a href="{SITE}blob/main/research/desktop-handset.html">Download the standalone HTML</a></p><p>Use an invented sample in a dedicated profile. Compose an accent, rotate, leave the browser and lock the phone. Check the cover before revealing the draft. Reopen the same saved file offline. Record only what you observed, copy the receipt and erase the run. Browser storage is plain text, not a vault. Use the same origin or file throughout.</p>'''
            + '<div class="phone">'
            + tour(
                "handset",
                ["Type", "Wide", "Return", "Receipt", "Relaunch", "No storage"],
                pictures,
            )
            + "</div>"
            + table(
                [
                    "Desktop engine",
                    "Narrowest CSS px",
                    "Min visible target · px",
                    "History returns · local reads",
                ],
                [
                    [
                        field[key]["version"] + " · " + key.title(),
                        min(x["width"] for x in field[key]["layouts"]),
                        min(x["minTarget"] for x in field[key]["layouts"]),
                        field[key]["after_back"]["events"]["reads"],
                    ]
                    for key in ("chromium", "firefox")
                ],
            )
            + """<p>Both engines kept the selection through a manual cover and returned covered after a history change. Chromium also exercised composition, a smaller editing viewport, a new process with the same profile, erase from another tab and memory-only behavior. No external requests. Automated Firefox kept both tabs visible, so a tab switch was not counted as a device background event. A browser’s hide event does not prove a lock or a private OS snapshot.</p>""",
        ),
        "next": (
            "Decisions",
            "Keep the runtime. Replace views independently.",
            "Keep Rust in control of sessions, admission and durable effects. Continue with Qt as the integration client, not an irreversible toolkit decision.",
            bullets(
                [
                    "Measure frame presentation under sustained output and storage pressure, not just command completion. Test cancellation and multiple simultaneous agents.",
                    "Give allocation and tool completion durable request IDs. Test power loss between checkpoints and a tool that cannot produce a reliable trace.",
                    "Prefer a cooperative Gents pane API for focus, resize, accessibility, draft ownership and restoration. Do not grant control of a shell to a graphical guest.",
                    "Require actual Android and iOS evidence for OS snapshots, keyboard behavior, assistive navigation, eviction and network crossover.",
                ]
            )
            + f'<p><a href="{SITE}blob/main/research/desktop-trial.md#keep-working-during-a-review">Replay the experiments</a> · <a href="{SITE}tree/main/lab/desktop/engineering/runtime">Code, captures and observations</a></p>',
        ),
    }

    def styled(*args, **kwargs):
        kwargs["css"] += (
            "article,article details{min-width:0}article code{overflow-wrap:anywhere}.phone figure{max-width:360px;margin:24px auto}.phone figure img{max-height:70vh;object-fit:contain}"
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "Keep working during a review",
        "Keep working during a review",
        'Type beside a running model. Park three different kinds of pane. Find out what really survives a reboot. <a href="#workspace">Start the tour ↓</a>',
        body,
        data,
        [
            (str(len(review)), "Shell replies during review"),
            ("15", "New terminals"),
            ("2", "Agent boots"),
            ("0", "Physical handsets"),
        ],
        shot(guests["shots"][0]),
    )
