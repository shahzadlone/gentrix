"""Publish only verified observations, from one actual workspace run."""

from html import escape
from ..report import cards, page, panels, read

SITE = "https://github.com/shahzadlone/gentrix/"


def slice_report(document, table, figure, bullets):
    d = read("slice")
    terminal = d["terminal"]
    first, second = d["native"]["rows"]
    decision, denial, allowed, verified = d["journal"]
    assert d["native"]["choices"] == ["deny", "once"] and first["events"] == []
    assert second["events"] == ["create", "modify", "close-write"]
    assert (
        first["digest"] == second["digest"] and first["question"] != second["question"]
    )
    assert (
        decision["event"]["proposal"]["question"]
        == denial["event"]["question"]
        == first["question"]
    )
    assert (
        allowed["event"]["proposal"]["question"]
        == verified["event"]["question"]
        == second["question"]
    )
    assert second["sha"] == verified["event"]["sha"] == terminal["terminal_sha"]
    assert [o["phase"] for o in d["owners"]] == ["ready", "uncertain", "verified"]
    assert [e["result"] for e in d["mobile"] if e["op"] == "lookup"] == [
        "unknown",
        "saved",
    ]
    assert (
        terminal["same_grid"]
        and terminal["same_copy"]
        and terminal["old_writer"] == "stale"
    )

    def shot(name, caption):
        return figure("engineering/slice/images/" + name + ".webp", caption)

    def pair(wide, small, caption, detail):
        return (
            '<div class="pair">' + shot(wide, caption) + shot(small, detail) + "</div>"
        )

    review = panels(
        "review-step",
        [
            (
                "01 · Open",
                shot(
                    "start",
                    "The shell has entered the same directory Gents sees as /work. The desktop has not granted permission.",
                ),
            ),
            (
                "02 · Deny",
                pair(
                    "deny",
                    "small",
                    "The first desktop decision is Deny. Its outcome is a separate durable row.",
                    "Before denial: the same pending request on a 320 px viewport.",
                ),
            ),
            (
                "03 · Late tap",
                '<div class="pair"><div><h3>A real tap, no new call</h3><p>The phone still showed the first review. Tapping Allow once after the desktop denied it had to do nothing. Rust rejected the stale decision. No file event, no second model turn, no journal growth.</p><p>The next turn started only because the operator explicitly requested it on the desktop.</p></div>'
                + shot("stale", "A superseded review cannot be reused.")
                + "</div>",
            ),
            (
                "04 · Review again",
                pair(
                    "review",
                    "inspect",
                    "Same five bytes, different question. Check the identifiers on both devices.",
                    "The pending fingerprint matches Qt. The phone has no terminal input route.",
                ),
            ),
        ],
    )
    identity = table(
        ["Identity", "First turn", "Second turn"],
        [
            [key, first[key][:15], second[key][:15]]
            for key in ("request", "call", "question", "scope", "digest")
        ],
    )
    gap = panels(
        "cut-step",
        [
            (
                "01 · Lose the reply",
                '<div class="pair"><div><h3>Stop before the fourth record</h3><p>The desktop is gone. The phone approves. The controller stores the decision, then Gents creates the file. Kill the waiting Rust decision owner and the storage VM before passing the observed result back to Rust. Close the TLS response without a reply.</p><p>Reload the phone page. Its session storage contains only the question ID, not the word, permission or a retryable request.</p></div>'
                + shot(
                    "lost",
                    "Delivery is uncertain. Check receipt is the only recovery action.",
                )
                + "</div>",
            ),
            (
                "02 · Reopen",
                pair(
                    "uncertain",
                    "unknown",
                    "The new owner found the intent but no outcome. Starting another review was blocked.",
                    "A signed decision alone cannot confirm that a tool finished.",
                ),
            ),
            (
                "03 · Reconcile",
                pair(
                    "verified",
                    "receipt",
                    "After recovery the user asked the original shell to hash and print the file independently.",
                    "After a second guest reboot, the same phone recovered its receipt without resending the action.",
                ),
            ),
        ],
    )
    journal = table(
        ["Revision", "Operation", "Origin", "Durable document · prefix"],
        [
            [row["revision"], meaning, source, row["doc"][:18]]
            for row, meaning, source in zip(
                d["journal"],
                ["Deny", "Policy denied", "Allow once", "Verified file"],
                [
                    "Qt",
                    "Gents trace + empty directory",
                    "Phone",
                    "New trace read + disk bytes",
                ],
                strict=True,
            )
        ],
    )
    boots = table(
        ["Owner", "Storage boot · ms", "Durable events", "First view"],
        [
            [i, t, b["records"], b["phase"]]
            for i, (t, b) in enumerate(zip(d["boots"], d["owners"], strict=True), 1)
        ],
    )
    journey = table(
        ["Elapsed · ms", "Observed checkpoint", "Rows"],
        [[m["ms"], m["label"], m["records"]] for m in d["timeline"]],
    )
    events = table(
        ["Channel", "Command", "Result", "Rows", "Time · ms"],
        [
            [e[k] for k in ("client", "op", "result", "records", "ms")]
            for e in d["events"]
        ],
    )
    deliveries = [
        r
        for r in d["mobile"]
        if r["op"] == "decide" and r["question"] == second["question"]
    ]
    assert len({r["fetch"] for r in deliveries}) == 1
    transport = table(
        ["Request", "Fetch ID · prefix", "TLS channel", "Question · prefix", "Result"],
        [
            [
                r["op"],
                r["fetch"][:10],
                r["channel"],
                (r["question"] or "—")[:10],
                r["result"],
            ]
            for r in d["mobile"]
        ],
    )
    history = panels(
        "shell-step",
        [
            (
                "01 · Freeze",
                shot(
                    "history",
                    "One primary-screen copy, then 120 → 17 columns. The upper digest stays contiguous; the live PTY wraps below it.",
                ),
            ),
            (
                "02 · Park",
                shot(
                    "parked",
                    "The tab drops its writer. Terminal text is withheld from this response. The phone independently sees Parked.",
                ),
            ),
            (
                "03 · Recover",
                shot(
                    "restored",
                    "A replacement Qt window recovers the same shell and text. The previous input grant failed before acquiring a new one.",
                ),
            ),
        ],
    )
    copy = terminal["copy"]
    chapters = {
        "review": (
            "Two reviewers",
            "Which decision wins?",
            "Two people can see a question. Only one answer may reach Gents. Use the steps to follow the actual windows. Tap a capture to enlarge it.",
            review
            + f"""<details><summary>Why the same file needs a new decision</summary>{identity}<p>Prefixes only. The same tool input digest and scope recur. The session, native request, tool call, scope digest, action digest, exact contents and question are bound to the target and keeper epoch. Rust compares the complete fingerprint. Mixing the earlier question or fingerprint into the new review failed. TLS identifies the enrolled endpoint separately; a fingerprint is not a credential.</p></details>""",
        ),
        "cut": (
            "Lost reply",
            "The file exists. Can we say so?",
            "Not yet. The first return must look different from both success and failure. Compare the desktop and phone at the gap and after evidence arrives.",
            gap
            + f"""<h3>What resolved the ambiguity</h3><p>The replacement owner requested a fresh native ATIF projection by the stored request ID. The adapter checked the original session, call, path, no-overwrite result and content hash against the file, not the prior reply. The Rust owner matched the call, word and SHA-256 before appending the observation. A second reconciliation was refused.</p><p>File SHA-256 · <code>{escape(second["sha"])}</code></p><p>One inotify sequence: create → modify → close-write. No replay of the prompt, approval or shell input was needed to restore the outcome.</p>""",
        ),
        "journal": (
            "Journal",
            "Permission is not completion",
            "One DefraDB.rs document per event. The row count is not a count of files or model calls.",
            journal
            + f"""<h3>What each new owner knew</h3>{boots}<p>Each storage start uses the same ext4 volume and fresh guest RAM. The outside controller keeps a count and ordered document digest. It admits the prefix before a replacement decision owner reads the records. Reversing the records, changing the session or changing the keeper epoch each failed restoration in an isolated owner process.</p><p>The gateway checks TLS 1.3 and the enrolled test certificate. A local service key signs requests to the guest; the phone does not hold the database key. The final receipt checks both document IDs and revisions. Removing the enrollment returned HTTP {d["revoked"]} on the next page request.</p>""",
        ),
        "wire": (
            "Wire evidence",
            "One tap, two deliveries",
            "The first journey failed a check that counted one inbound request per tap. We added a fresh identifier at the JavaScript fetch call, before the browser took over.",
            f"""<p><strong>One Allow once tap on the second question reached the gateway {len(deliveries)} times.</strong> Compare the repeated fetch ID with the different TLS channel numbers. The first arrival caused the cut. The next reached an offline owner. Neither returned an HTTP response. This measures the Chromium and Playwright certificate path together, not which transport component retried.</p>{transport}
            <p>The fetch ID is diagnostic only. The decision belongs to the exact native question and fingerprint. The page never loops on a POST. Reload offers only a lookup. An explicit repeat of the same decision against the restarted owner returned unknown, not a misleading rejection or another approval. A competing choice against the earlier denied question was stale.</p>
            <p>Do not count packets as user gestures. Record a stable operation identity before sending, preserve it across ambiguous delivery, and make the receiver responsible for duplicate handling. A future production gateway must enforce this even if packets race while the owner is alive.</p>""",
        ),
        "terminal": (
            "Original shell",
            "Return to the same shell",
            "A second view must not retype a command or silently become the terminal’s writer. Here the only shell check is an explicit, fixed, read-only command.",
            history
            + cards(
                [
                    (
                        "Shell PID",
                        str(terminal["shell"]),
                        "Unchanged through desktop and admission-process replacement.",
                        False,
                    ),
                    (
                        "Retained bytes",
                        str(copy["bytes"]),
                        f"One in-memory copy at PTY offset {copy['offset']}. Not a durable backup.",
                        False,
                    ),
                    (
                        "Old writer",
                        terminal["old_writer"],
                        "Rejected after recovery, before the next grant.",
                        False,
                    ),
                ]
            )
            + """<p>The keeper kept the shell alive. The test compared the pre- and post-replacement grid, byte offset, PID and frozen copy digest. It then widened the shell, parked, killed the window, reopened and recovered the tab. The visible text matched the pre-resize view. This is not a test of keeper death, arbitrary shell entry, long scrollback or full-screen applications.</p>""",
        ),
        "measurements": (
            "Measurements",
            "One instrumented journey",
            "The timer starts with the clients and services already running. It includes screenshots, X11 input, native inference, multiple process replacements and local VM boots. These samples are not a latency benchmark.",
            journey
            + f"""<details><summary>Commands and handler times</summary>{events}<p>Elapsed on the local adapter after acquiring its serialization lock. Includes the synchronous downstream calls, not queue delay or presentation. Entries include explicit negative controls sent directly to the owner via the test adapter. The TLS log separately lists only real browser traffic.</p></details><p>One synthetic target: <code>{escape(d["target"])}</code><br>Gents session: <code>{escape(d["session"])}</code><br>Keeper epoch: <code>{escape(d["epoch"])}</code></p>""",
        ),
        "limits": (
            "Limits & replay",
            "Where the proof stops",
            "This is an engineering prototype, not a shipped remote authorization service.",
            bullets(
                [
                    "Qt Widgets on a private X11 display and Playwright Chromium with a small touch viewport. No physical phone, cellular handoff, production credentials or live repository.",
                    "Real Gents rc8, llama.cpp and local Qwen2.5 0.5B. A tool-free seed establishes the session. The subsequent turns are constrained to write, a single path and two possible five-byte strings. No general reasoning or model-quality claim.",
                    "The single trusted Python host serializes adapter calls and retains the native node, journal witness and keeper connections. Rust decides which actions can proceed. The private v3 queue and guest serial controller are lab interfaces, not deployment APIs.",
                    "This study resolves a known, observable creation. A write-only external API, missing trace or conflicting evidence needs manual inspection. A saved decision never implies a safe retry. Latest decision pair only; no indefinite receipt service.",
                    "No host power failure, simultaneous loss of all authorities, distributed consensus, or guarantee of exactly-once external effects. The admission process can die here because the keeper remains alive.",
                ]
            )
            + f'''<h3>Next engineering gate</h3><p>Remove the surviving adapter as a dependency. Restart the gateway and Gents node independently; test a cut before dispatch as well as one after it. Let unrelated panes keep responding while a tool is slow. Require authoritative reconciliation or stay uncertain.</p><p><a href="{SITE}tree/main/lab/desktop/engineering/slice">Source, captures and JSON</a> · <a href="{SITE}blob/main/research/desktop-trial.md#one-workspace">Build and replay</a> · <a href="{SITE}blob/main/PLAN.md#next-integrated-proofs">Plan</a></p>''',
        ),
    }

    def styled(*args, **kwargs):
        kwargs["css"] += (
            """article,article details,.pair>*{min-width:0}article code{overflow-wrap:anywhere}.pair{display:grid;grid-template-columns:minmax(0,2.55fr) minmax(0,1fr);align-items:center;gap:22px;margin-block:24px}.pair figure{margin:0}.pair figure:last-child{max-width:310px;margin:auto}@media(max-width:760px){.pair{grid-template-columns:minmax(0,1fr)}.pair figure:last-child{max-width:265px}}"""
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "One workspace",
        "One workspace",
        'A phone approves a Gents write. The reply disappears. Follow one real file across the desktop, two process failures and the original shell. <a href="#cut">Jump to the interruption ↓</a>',
        chapters,
        d,
        [
            (str(d["native"]["requests"]), "Native write requests"),
            ("1", "File created"),
            (str(len(d["journal"])), "Journal events"),
            (str(len(d["boots"])), "Storage boots"),
        ],
        shot(
            "review",
            "A real native review in Qt, not a recreation. The same question is open on the phone.",
        ),
    )
