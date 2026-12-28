"""Native workbench: published captures and evidence from three independent journeys."""

from html import escape
from pathlib import Path
import json
from ..report import cards, page, panels, read


def workbench(document, table, figure, bullets):
    data = read("workbench")
    phone = json.loads(Path(__file__).with_name("reader.json").read_text())
    data["reader"] = phone
    race = data["race"]
    route = "https://github.com/shahzadlone/gentrix/blob/main/"

    def shot(name, caption):
        return figure("engineering/workbench/images/" + name + ".webp", caption)

    walkthrough = panels(
        "scene",
        [
            (
                "1 · Shell",
                shot(
                    "shell",
                    "Start with only a shell. The Files provider has not registered. No viewer, browser engine or project is required.",
                ),
            ),
            (
                "2 · Files",
                shot(
                    "files",
                    "Register the provider while the window is open. Alt+N launches Files. The root choice is for new views, not a transfer of the running shell.",
                ),
            ),
            (
                "3 · Table",
                shot(
                    "table",
                    "Enter opens routes.csv beside its source. Down selects Maple Pass. Ctrl+Shift+T takes control. The shell printed ready.",
                ),
            ),
            (
                "4 · Cards",
                shot(
                    "grid",
                    "Ctrl+J returns to the data pane. Ctrl+G switches representations, keeping the selection. Share once authorizes one read, not a live feed.",
                ),
            ),
            (
                "5 · Park",
                shot(
                    "parked",
                    "Ctrl+P parks the whole tab. The shell stays alive without an input owner. No data panes are returned to a parked client.",
                ),
            ),
        ],
    )
    walkthrough += """<h3>What actually ran?</h3><p>These are captures from a native Qt Widgets window on a private Linux display, not a browser rendering of the desktop. A real Bash process sits behind libghostty-vt. The smaller fixture above has five routes. The stress run below used 150,000. The picture at the top is a different window, attached after recovery.</p>
    <p>Visual checks caught a blank transcript and a divider that reported 40:60 but drew at 50:50 after replacement. The adapter now omits unused trailing grid space from the transcript and applies the ratio at the laid-out size. The trial measures ink in the transcript and the divider’s actual horizontal position before and after replacement.</p>"""
    model = table(
        ["What you do", "Gentrix owns", "Replaceable part"],
        [
            (
                "Open Files",
                "Discover the provider, assign a stable pane ID and a root. No terminal gets created.",
                "A separate Rust process enumerates resources. The supervisor, not a pane, chooses its executable.",
            ),
            (
                "Press Enter",
                "Check the selection and resolve one handler by advertised media type. Reject ambiguity. A folder stays in Files.",
                "Data decodes the requested file. Types here come from extensions, not content recognition.",
            ),
            (
                "Change the view",
                "Keep one logical page, query, selection and revision. A view change does not create a second file or provider.",
                "Qt table and card delegates share a model. A text client can render the same rows without Qt.",
            ),
            (
                "Use the shell",
                "The Rust keeper owns the PTY, parser state, writer generation and process. The coordinator checks the client connection too.",
                "Qt shows a selectable transcript and sends explicit single lines. Not a full terminal renderer.",
            ),
            (
                "Return later",
                "Reconcile the live keeper with private DefraDB intent. Recheck saved pins before displaying rows.",
                "Replace the provider, coordinator or desktop separately. None can recreate a dead job from its screenshot.",
            ),
        ],
    )
    model += "<h3>One selection, three readers</h3>" + panels(
        "projection",
        [
            (
                "Text client",
                "<p>Trusted workspace client · <code>show p3</code> renders the current page. The marker comes from the same selected index as the native table.</p><pre>"
                + escape(data["selected_text"])
                + "</pre>",
            ),
            (
                "Structured read",
                "<p>After approval, the inspector received this one row and column names. Nothing had to infer the current selection from pixels or terminal output.</p><pre>"
                + escape(json.dumps(data["shared_row"], indent=2))
                + "</pre>",
            ),
            (
                "Reader contract",
                "<p><code>list</code> gives data pane IDs and the revision. <code>selected</code> checks that revision, then returns metadata and an opaque pin, not values. <code>read</code> requires the same pane, pin, revision and a live one-use approval. The provider checks the source again. A pin identifies a selection; it does not confer permission.</p>",
            ),
        ],
    )
    model += """<p>A selection binds the pane’s resource, file identity and digest, query, offset, selected position and displayed values. Changing a selection invalidates approval, as do layout commits, provider replacement and parking. The one-use approval is for the next matching local inspector, not a named agent. It has no wall-clock expiry. The local socket is a method boundary, not isolation from programs running as the same user.</p>"""
    measurements = cards(
        [
            (
                "Open · one sample",
                f"{data['first_page_ms']:.2f} ms",
                "From the client request, including the base read, source check, CSV index, layout commit and decoded first page. Not time to first pixel.",
                False,
            ),
            (
                "Split · median",
                f"{data['median_ms']:.3f} ms",
                "Twenty sequential revision-checked ratio changes, each through the workspace socket and DefraDB transaction.",
                False,
            ),
            (
                "Rejoin · one sample",
                f"{data['reopen_ms']:.2f} ms",
                "Start a new coordinator and provider, reopen DefraDB, validate both selections and read state. The original keeper never stopped.",
                False,
            ),
        ]
    )
    measurements += "<h3>The catalog is not the session</h3><p>One private embedded DefraDB.rs 0.20.0 lean node, one Workspace document, one serialized writer. A transaction checks the expected revision before replacing the payload. No SQLite fallback or parallel writer. A file lock prevents a second coordinator. This is not a distributed compare-and-swap experiment.</p>"
    measurements += table(
        ["Boundary", "What crossed it"],
        [
            (
                "Saved",
                "Schema and owner epoch, parked state, horizontal ratio, next pane number, ordered tool IDs, pane IDs, root-relative paths, offsets, filters, selected positions, pins and table/card choices.",
            ),
            (
                "Never restored as authority",
                "Shell input grants, inspector approvals, drafts, PID, terminal screen, raw table rows and running code. File names and query strings are still sensitive; use only test fixtures.",
            ),
            (
                "Simultaneous change",
                f"Two connections submitted different ratios at revision {race['base']}. One reached {race['committed']}; the other saw “{race['refused']}”. A separate store test rejected a stale base, rolled back a staged update and refused duplicate heads.",
            ),
            (
                "Observed footprint",
                f"{data['catalog_bytes']:,} bytes summed over regular catalog files while open, after the journey. Not allocated disk blocks, retained-history growth or a storage forecast.",
            ),
        ],
    )
    measurements += (
        "<details><summary>Individual split round trips in order · milliseconds</summary><p>"
        + ", ".join(f"{v:.3f}" for v in data["layout_ms"])
        + "</p></details><p>Local Linux x86-64, release Rust binaries, synthetic data, warm filesystem possible. The GUI and phone tests ran in parallel. This is an integration check, not a speed comparison with SQLite. Earlier local WAL results remain the control for a production decision.</p>"
    )
    failures = table(
        ["Interruption or mistake", "Observed outcome"],
        [
            (
                "Second writer takes control",
                "A foreign connection cannot use the first grant. After takeover the previous owner cannot send even with its own old grant. The new client completed a live Bash read.",
            ),
            (
                "Kill Files and Data provider",
                "Launchers disappeared. The writer completed the waiting shell command. Registering a fresh provider restored Cascade Pass without another shell.",
            ),
            (
                "Kill the workspace coordinator",
                "The new coordinator recovered the committed ratio, revision, pane identities, selected row and grid view. Same Bash PID. Neither a writer nor the earlier read approval returned.",
            ),
            (
                "Park in keeper only, then reconnect",
                "Recreated the gap between two writes. The coordinator resolved the mismatch as parked, hid panes and denied control. Explicit recovery returned the row as a reader.",
            ),
            (
                "Replace the source after approval",
                "Old read and open failed. After park and restart the view was unavailable, not silently rebound to another row. Explicit refresh loaded replacement data.",
            ),
            (
                "Copy without confirmation, then twice with confirmation",
                f"First request refused. Exactly {data['copied']:,} bytes compared equal in the second root. A second publish to the same name failed without replacement.",
            ),
            (
                "Empty filter and provider reload",
                "The empty result stayed filterable. Navigating into a folder, opening text, closing just its viewer and going up did not end the shell.",
            ),
        ],
    )
    failures += """<h3>Copy, not move</h3><p>Home and Peer here are two directories on one Linux machine. An unnamed temporary file is written on the destination filesystem, checked against the source digest, synced and linked under a new name without overwrite. The destination needs O_TMPFILE and linkat. No remote transport, source deletion, directory fsync guarantee, interrupted-copy resume or live Bay migration was tested.</p>"""
    reader = (
        '<div class="reader">'
        + figure(
            "engineering/workbench/images/phone.png",
            "Independent read-only client · one approved record. No desktop process is required.",
        )
        + "<div><h3>A tap belongs to the row you saw</h3><p>The reader saw an approval for Maple Pass. The host then switched to Cascade Pass and approved it too. The old tap was rejected. Only after refreshing and tapping again did Cascade Pass appear. Another refresh cleared the snapshot and required permission again.</p><p>Parking removed the pane list. After recovery and coordinator replacement the reader reconnected at <strong>"
        + escape(phone["restored"])
        + "</strong>, with no new approval. This checks an explicit refresh, not automatic redaction of an already disclosed snapshot.</p></div></div>"
    )
    reader += (
        "<p>Chromium "
        + escape(phone["chromium"])
        + " · Playwright "
        + escape(phone["playwright"])
        + " · "
        + ", ".join(f"{w} × {h}" for w, h in phone["sizes"])
        + ". Trusted touch events, no horizontal overflow, controls at least 44 CSS pixels tall. An offline test binding passes requests directly to the Rust inspection socket. No HTTP shell endpoint, physical phone, external model, WAN latency or remote authentication is involved.</p>"
    )
    limits = table(
        ["Decision", "Why now", "What still needs proof"],
        [
            (
                "Own the pane contract in Rust",
                "The same row survived graphical, text and structured presentations. Provider loss did not interrupt a blocked shell.",
                "Versioned capability negotiation, provider isolation, per-reader expiry and revocation, independent queues, cancellation and fair scheduling.",
            ),
            (
                "Use DefraDB in the integrated build",
                "One real durable path avoids a second source of truth. Store intent, not every PTY update.",
                "Measure history growth and compaction, disk full, crash during commit, power loss, backup with native history and permissions, schema upgrades and peer policy.",
            ),
            (
                "Keep Qt replaceable",
                "The native widget model provides focus, table selection, keyboard actions and resizing without a browser dependency.",
                "Unify color, grapheme positions, accessible text and input; replace polling with bounded deltas. Verify hidden windows, IME, Windows and macOS.",
            ),
            (
                "Separate execution and presentation",
                "A phone needs selected values, not a streamed desktop. A Gents pane should be able to expose typed context independently of its renderer.",
                "Integrate a real consenting harness and authenticated device, then test delayed ownership changes. Add actual cross-host transfer with staged manifests before considering relocation.",
            ),
        ],
    )
    limits += """<h3>Deliberate limits</h3><p>One tab, one shell, up to eight data panes and two visible data positions. Parking here lasts until explicit recovery or shutdown, not the product’s expiry policy. Desktop polling is 150 ms. A provider call can occupy the coordinator for up to four seconds; the keeper still drains the PTY. Trusted lab participants only.</p>
    <p>24 rows per page. At most 16,384 directory entries and 64 MiB per file. CSV/TSV: one active logical-record index, up to one million records, 32 columns and 64 KiB per record. The trial paged beyond the first buffer and filtered to row 150,000. JSON Pointer, text and filtered hex use a 2 MiB bound. Display values are escaped and clipped; a shared display row is not raw file access. No image decoder or archive extraction.</p>"""
    limits += f'<p><a href="{route}research/desktop-trial.md#native-workbench">Build and reproduce</a> · <a href="{route}lab/workbench/journey.py">Assertions</a> · <a href="{route}design/architecture.md#typed-panes-and-point-in-time-context">Pane contract</a>. The evidence download includes timings and the reader method sequence, not session content.</p>'
    chapters = {
        "studio": (
            "Walkthrough",
            "A shell gains two new tools",
            "Choose a step to see the actual window. Enlarge any frame to inspect the data and controls.",
            walkthrough,
        ),
        "panes": (
            "Pane model",
            "One selected row, no screen scraping",
            "The Rex non-terminal pane idea becomes a concrete Gentrix contract: discover a tool, request an open and ask about a specific selection.",
            model,
        ),
        "catalog": (
            "DefraDB",
            "What should survive a crash?",
            "Separate durable choices from the authority to act on them.",
            measurements,
        ),
        "recovery": (
            "Interruptions",
            "Break one process at a time",
            "The failure tests check the surviving session, not just whether a replacement window appears.",
            failures,
        ),
        "phone": (
            "Phone reader",
            "Too late for the old tap",
            "A narrow interface can be a different view of the same operation, not a scaled-down desktop.",
            reader,
        ),
        "limits": (
            "Decisions",
            "Keep the contract. Qualify the implementation.",
            "These Linux prototypes are evidence for a direction, not a release or an SDK guarantee.",
            limits,
        ),
    }

    def styled(*args, **kwargs):
        kwargs["css"] += (
            ".reader{display:grid;grid-template-columns:minmax(180px,280px) 1fr;gap:28px;align-items:center}.reader figure{margin:0}.reader img{width:100%}article pre{overflow:auto;max-width:100%}@media(max-width:680px){.reader{display:flex;flex-direction:column}.reader figure{max-width:270px}}"
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "Native workbench",
        "Native workbench",
        "Launch Files beside a real shell, open a table, share one row and recover the workspace. Rust owns the session. DefraDB remembers the layout. Qt draws the desktop.",
        chapters,
        data,
        [
            ("3", "Visible panes"),
            (str(data["ptys"]), "Live PTY"),
            ("150,000", "CSV rows"),
            ("24", "Rows per page"),
        ],
        shot(
            "restored",
            "A new Qt window after parking and recovery. The selected card, 40:60 split and shell output returned. Input remains read-only.",
        ),
    )
