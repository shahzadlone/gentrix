"""One reading path through the desktop experiments, using their original receipts."""

from html import escape

from .controls.report import gates, seen
from .report import ARMS, cards, p95, page, panels, read


# Point to the published edition so links work from a downloaded copy, too.
QUESTIONS = {
    "campaign": "What do we build, what failed, and when should we reopen the decision? Follow the shared scheduler, visible terminal, returning desktop, mobile and Bay evidence.",
    "interruptions": "After a lost reply, did I create two shells or send the note twice? Compare simultaneous model turns, a disconnected pane and an Android browser restart.",
    "live": "Can I type and split beside a running model? Watch browser and Gents panes fail separately, then recover an agent receipt after a cold boot.",
    "runtime": "Can I keep typing in another space during inference and recovery? What returns after actual machine loss?",
    "slice": "One workspace: can a phone approve a real Gents file creation and recover its receipt after the desktop disappears and both Rust owners stop?",
    "ownership": "Who can act after a disconnect? Inspect native tool decisions, competing writes, terminal history and a mobile draft. Try the local handset check.",
    "resumption": "What survives when both ends go away? Reopen a note after a cold boot, compare Unicode copies and check the scope of an agent action.",
    "session": "Does the next character land correctly after Vim exits? Can Gents recover without taking shell control? What if Android loses a note’s receipt?",
    "frontier": "What happens on the next terminal write, after losing a phone reply or after a catalog upgrade? Test the Gents GUI, Pinyin, screen reader speech and actual GPU composition too.",
    "joined": "Can the native grid, row tools, embedded Gents review, phone reader and DefraDB recover together around one live shell?",
    "advance": "What happens when a tool changes, a browser disappears or a reply is lost? Test one-row providers, native Unicode selection, Gents, phone handoff and DefraDB history.",
    "workbench": "Can Files, Data, a terminal and a phone reader share one Rust-owned workspace? Follow the selected row through provider loss and DefraDB recovery.",
    "dress": "Can all three windows feel like Gentrix? Compare Source, docking, parking, update sizes, lost monitors and phone keyboards.",
    "surface": "Why consider Qt Widgets for the desktop? Compare native text, interrupted composition, guest recovery and software rendering against egui and GPUI.",
    "specialization": "Which parts should Gentrix own? Compare 34 PTYs, interrupted input, phone handoff and changing just one terminal row.",
    "gpui": "Can we fix a missed click without a fork? Try the phone handoff and compare native controls with full scenes.",
    "controls": "Which controls actually respond during motion? Compare the five captured states.",
    "engineering": "What did the live Rust-owned workspace draw under input and guest load?",
    "crossing": "Which hosted Windows and macOS windows fit? What did assistive tools see?",
    "endurance": "Which clients kept returning to two shells for nine hours? What failed?",
    "foundations": "What survives loss of a controller, a process or a machine?",
    "adaptation": "What happens when a window changes scale or an accessible name collides?",
    "assurance": "Can a user reverse an animation without reversing an already committed action?",
    "resilience": "Can a click land on the wrong pane during a split?",
    "proof": "What happens to a delayed key when the writer changes?",
    "continuity": "Can a guest, selection and draft return together?",
    "composition": "Which frames met deadlines while the divider moved and the user typed?",
    "effects": "What should parking, cursor trails and reduced motion look like?",
    "matrix": "What does structured text cost compared with transmitting whole surfaces?",
    "wide": "What does a real Gents composer add to a workspace?",
    "fieldwork": "What breaks first under input, display loss and application load?",
    "workflows": "What survives a workspace transfer, delayed read or interrupted copy?",
    "panes": "Can a reference retain its meaning after the view is replaced?",
    "next": "Can a controller restart while jobs run? What does the catalog remember?",
    "qualification": "Can the early clients handle virtual Wayland changes, input and rollback?",
    "boundaries": "Does a browser reflow while dragging or scale a retained preview?",
    "prototypes": "Can Qt Quick, Electron and Rune keep two browser drafts and live terminals?",
    "lab": "How did the original browser, terminal and input measurements work?",
    "brief": "What did the first shortlist suggest before the larger comparison?",
}


def library(reports):
    links = {}
    for name, (topic, slug, title) in reports.items():
        if name == "desktop-guide":
            continue
        key = name.removeprefix("desktop-")
        url = (
            f"https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/{topic}/"
            f"gentrix-desktop-{topic}-{slug}.html"
        )
        links[key] = {
            "url": url,
            "title": title,
            "topic": topic,
            "question": QUESTIONS[key],
        }
    if links.keys() != QUESTIONS.keys():
        raise ValueError("Keep the guide and published report list in sync")
    return {key: links[key] for key in QUESTIONS}


def link(url, label):
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


def peers():
    gh = "https://github.com/"
    herdr = gh + "herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/"
    t3 = gh + "pingdotgg/t3code/blob/14b4a6af3395806e3aafe980e60cb37e4667074c/"
    orca = gh + "stablyai/orca/blob/dc14efad47b2146dd09467226857b7cab6a926e7/"
    return f"""
    <h3>Herdr · a terminal workspace</h3>
    <p>The {link(herdr + "Cargo.toml", "Rust desktop")} uses GPUI with local framework patches and Ghostty bindings. A separate core talks to a {link(gh + "herdrdev/herdr-core/blob/d21484342a1431b018f41e753b328ad049983649/crates/herdr-core/src/holder_proto.rs", "PTY holder")}. Its {link(gh + "herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/Cargo.toml", "Ratatui / Crossterm TUI")} has its own server. It is not another view of those same desktop sessions.</p>
    <p><strong>Borrow:</strong> allow the window to disappear without killing a job. Prefer one Gentrix runtime for desktop, terminal UI and CLI. Herdr’s patched gpui-pre 0.3.14 is not our GPUI 0.3.0 test program.</p>
    <h3>Rex · the session outlives the device</h3>
    <p>{link("https://www.superlogical.com/rex/docs/what-is-rex", "Superlogical describes")} native clients, libghostty and server-held terminals, screens and history. The {link("https://x.com/mitchellh/status/2122731286175580550", "Windows announcement")} specifies Odin, a custom GUI using some native widgets, and a DirectX renderer. That is evidence about Windows, not the Mac toolkit or the server language.</p>
    <p><strong>Borrow:</strong> let each device present the same running session differently. Keep stable addresses and distinguish a reconnect from restarting a supported program. Do not budget for three independent desktop implementations before testing a shared one.</p>
    <h3>T3 Code · the agent thread is central</h3>
    <p>Electron hosts the web UI. The {link(t3 + "docs/internals/01_architecture.md", "environment server")} owns the providers, files, Git, terminals and durable intent. The reviewed {link(t3 + "apps/web/src/terminal/ghostty/README.md", "web terminal")} runs libghostty-vt via WebAssembly and draws Canvas 2D outside React state. {link(t3 + "apps/server/src/terminal/NodePtyAdapter.ts", "node-pty")} is a server adapter, not the renderer.</p>
    <p><strong>Borrow:</strong> link one prompt to independently addressable delegates. Record whether a request was accepted, actually started or finished. Keep scrolling terminal output off the general application state path.</p>
    <h3>Orca · the checkout is central</h3>
    <p>The {link(gh + "stablyai/orca/blob/4635d0380ebfe59b89be9e277c8051aacf12f4a5/package.json", "Electron / React workbench")} includes Monaco and xterm.js. Its {link(orca + "src/main/daemon/terminal-host/terminal-host-handover.ts", "handover code")} supports a detached Rust terminal host under specific conditions. Not every terminal uses that route. This is Stably AI’s product, not the Orca screen reader used in our tests.</p>
    <p><strong>Borrow:</strong> keep the worktree, files, diff and review connected. Make that context available from any relevant pane, without requiring a Git repository to open a shell.</p>
    <p>These are source snapshots and published contracts, not benchmarks of the four products. See the {link(gh + "shahzadlone/gentrix/blob/main/research/workbenches.md", "ownership and failure analysis")} for the exact revisions and limits.</p>"""


def evidence(data, table):
    rows = []
    for name, title in ARMS.items():
        a, b = (data[k][name] for k in ("forward", "reverse"))
        total = sum(
            len(t["sent"]) for run in (a, b) for t in run["bursts"] if t["rate"] == 120
        )
        prior = data["prior"][name]
        rows.append(
            [
                title,
                f"{p95(a['keys'] + b['keys']):.2f}",
                f"{seen([a, b], 120)}/{total}",
                f"{prior['visible']}/120",
                "both"
                if all(v == "pass" for v in prior["fit"].values())
                else " · ".join(
                    k.split("-")[0] for k, v in prior["fit"].items() if v == "pass"
                )
                or "neither",
                "finished" if prior["endurance"]["event"] == "finish" else "stopped",
            ]
        )
    return rows, table(
        [
            "Reference client",
            "Key p95 ms",
            "Cursor at 120/s",
            "Scene at 60/s",
            "Hosted fit",
            "9 h",
        ],
        rows,
    )


def guide(document, table, figure, bullets, reports):
    data = read("controls")
    links = library(reports)
    rows, measurements = evidence(data, table)
    screens = {n: gates(data, n) for n in ARMS}

    def matches(*omit):
        return ", ".join(
            ARMS[n]
            for n, row in screens.items()
            if all(v for k, v in row.items() if k not in omit)
        )

    def report(key, label, anchor=""):
        return link(links[key]["url"] + anchor, label)

    def archive(topic):
        return (
            "<ul>"
            + "".join(
                f"<li>{link(item['url'], item['title'])} — {item['question']}</li>"
                for item in links.values()
                if item["topic"] == topic
            )
            + "</ul>"
        )

    comparison = panels(
        "priority",
        [
            (
                "Strict controls",
                f"<h3>{matches('rust')}</h3><p>Require the hosted fit tests, direct Wayland scale samples, isolated endurance, complete rich scene, usable keyboard and active controls, no toolkit fork, and every 120/s cursor observation. This is a demanding prototype screen, not a release standard.</p>",
            ),
            (
                "Prefer Rust",
                f"<h3>{matches()}</h3><p>Keep the same requirements and add a Rust client. AccessKit is part of this recommendation. Plain egui exposed no usable Park control in this build. Compiling a feature is not the same as maintaining a private framework fork.</p>",
            ),
            (
                "Relax cursor rate",
                f"<h3>{matches('rust', 'fast')}</h3><p>Remove only the 120/s cursor requirement. This does not certify a slower target: Rune had an incomplete motion run and a separate stalled key. Freya is especially interesting for software rendering. Retest under representative load before deciding.</p>",
            ),
        ],
    )
    first = (
        cards(
            [
                (
                    "Selected architecture",
                    "Rust owns sessions",
                    "A desktop can be replaced without reissuing commands. The terminal, CLI and graphical clients share one execution model.",
                    False,
                ),
                (
                    "Next integrated desktop",
                    "Qt Widgets",
                    "Native selection, quick window readback and inexpensive software fallback. Still needs a release-grade C++ boundary and physical qualification.",
                    False,
                ),
                (
                    "Rust-native alternative",
                    "egui + AccessKit",
                    "Resolve assistive range selection. GPUI needs composition ownership on focus changes. Keep Qt Quick + WebEngine as a separate browser experiment.",
                    False,
                ),
                (
                    "Not decided",
                    "Browser delivery",
                    "An integrated browser is required. Its engine, composition path and update model still need a combined proof.",
                    True,
                ),
            ]
        )
        + "<h3>Change the priority</h3>"
        + comparison
        + "<p>"
        + report(
            "controls", "Inspect every filter and the optional builds", "#decision"
        )
        + ". These are intersections across experiments, not claims about a single shipping binary.</p>"
    )
    first += (
        "<h3>What changed after the initial comparison</h3><p>"
        + report("campaign", "What to build")
        + " closes the pre-build comparison. Start here for the selected architecture, shared Gents scheduling, actual output pixels, desktop recovery, transfer and release limits.</p><p>"
        + report("interruptions", "Did it happen twice?")
        + " follows a new tab across coordinator loss, measures two live model servers under output pressure, and tests which edits survive replacing a graphical provider or an Android browser.</p><p>"
        + report("live", "Keep working during a review")
        + " tests the same tab during inference, grows terminals on demand and checks an actual agent receipt across two Linux boots. The guest tour and phone exercise show which state belongs to each view.</p><p>"
        + report("runtime", "Three spaces, one runtime")
        + " takes the coordinator out of Python. Compare a live shell with a restored layout, cut a phone approval and follow the next command through a second Linux boot.</p><p>"
        + report("slice", "One workspace")
        + " connects a native review, a phone, a signed journal and a surviving terminal. Inspect the repeated delivery of a single decision.</p><p>"
        + report("ownership", "Who can act?")
        + " separates permission, persistent effects, terminal history and unsent drafts. Try the offline handset check without a Gentrix account.</p><p>"
        + report("resumption", "After a restart")
        + " follows an operation past the loss of the receiving machine. Compare visible and durable writes, and see why putting a character in the right cell does not guarantee a faithful copy.</p><p>"
        + report("session", "Session continuity")
        + " compares the saved cursor fix with two published libraries. Follow a Gents reader through failure on X11 and Wayland, then a note from an Android keyboard through a lost reply and a new coordinator.</p><p>"
        + report("frontier", "Workspace limits")
        + " shows why a matching frame is not enough. A resize moved the cursor, Pinyin changed an unsent draft and a lost phone response produced an extra request. Compare the actual Gents GUI experiment, graphics controls and two DefraDB.rs releases.</p><p>"
        + report("joined", "Joined workspace")
        + " puts five previously separate experiments on the same live session. Follow one row through the native desktop, an embedded Gents review and a phone reader, then distinguish a replaced client from a restored layout.</p><p>"
        + report("advance", "Integration trials")
        + " tests one-row extensions, a shared map for terminal paint and accessible selection, Gents CLI validation from Chromium, a lost phone reply and DefraDB restore. These independent checks identify which responsibilities must stay with the host.</p><p>"
        + report("workbench", "Native workbench")
        + " integrates the Rust keeper, native Qt Widgets, a separate file and data provider and a private DefraDB.rs catalog. A replacement window recovered the split and selection, but not shell control. A separate phone-sized reader rejected a tap on a stale selection.</p><p>"
        + report("dress", "Workspace rehearsal")
        + " compares the same four-pane workspace in three toolkits. All kept both jobs and recovered both guests. Qt had the shortest 95th-percentile motion readback; egui had the smallest initial Linux download. All three could stay focused on a hidden workspace after an output disappeared. Visibility must be verified separately from focus.</p><p>"
        + report("surface", "One terminal, three windows")
        + " puts the same Rust projection behind Qt Widgets, egui and GPUI. All three composed Chinese text into a shell. Changing panes mid-word separated them: GPUI sent the candidate to the other editor, Qt retained the original letters and egui dropped the preedit. Explicit cancellation prevented carryover. Only Qt verified the requested transcript range immediately. This is a reason to lead with Qt, not a production commitment.</p><p>"
        + report("specialization", "Workspace specialization")
        + " compares 15 candidates plus Qt Quick. Four modified readers updated a single strip without replacing the whole frame. egui led the Rust median, GPUI the Rust tail. Neither bitmap path proved native terminal input.</p><p>"
        + report("gpui", "GPUI revisited")
        + " separates a missed mouse release from slow presentation. The application-level fix passed 26/26 release sequences without a fork. An egui guard also prevented an assistive action being undone by mouse-up. The filters below retain the original builds; neither fix alone qualifies a desktop.</p><p>"
        + report("gpui", "Try a phone-to-home handoff", "#phone")
        + ". A local composer can remain responsive while a remote shell is hundreds of milliseconds away. Never replay uncertain input.</p>"
    )
    measured = (
        measurements
        + """<p>Read across a row, not down a scoreboard. The first two columns of measurements use the original native controls on accelerated Xwayland: 48 isolated key-to-marker observations and distinct cursor positions at 120 offers/s. Rune timed out resetting the cursor in one order. The denominator counts completed bursts only. This is not 120 full scenes per second.</p>
    <p>The other columns come from separate programs: a shared rich scene with stale frames dropped, an 896 × 600 fitted-window test on hosted Windows and macOS, and an isolated two-shell run with three minutes between cycles. Fit does not certify text input. Electron stopped waiting for F9 after 8:21:02; that is not evidence of a lost job.</p>"""
    )
    measured += (
        "<h3>Why the fastest row is not the answer</h3>"
        + bullets(
            [
                "The AccessKit-enabled egui variant measured 2.62 ms p95, versus 3.33 ms for the reference. Both showed all 60 positions. The runs are too small to attribute the difference to enabling AccessKit. With software GL, the enabled build used 2,140 ms of process CPU over the six bursts versus 110 ms for reference Freya in its software pass.",
                "Qt Widgets used 30 ms of CPU in the first accelerated-seat burst sequence versus 130 ms for reference egui. That does not price Chromium, a terminal grid or the rest of a real workspace. Qt Quick is an independent client with different results.",
                "GPUI completed the cursor movement without visibly parking on an overlapping pointer action. Swing parked but stopped one position short. A repaint change helped isolated Swing latency, not the overlapping case. The tests qualify the implementations we wrote, not the frameworks in perpetuity.",
                "Vizia and Dioxus Native needed toolkit edits for our accessible actions. Slint and GPUI needed explicit keyboard wiring. A visible button, a keyboard target and a working assistive action are separate requirements.",
            ]
        )
        + "<p>"
        + report("controls", "Compare the actual screenshots", "#studio")
        + " · "
        + report("controls", "Read the variant results", "#operate")
        + " · "
        + report("crossing", "Inspect the hosted seats", "#native")
        + "</p>"
    )
    findings = f"""<h3>What changed our minds?</h3>
    <p><strong>Browser experiments favored different things.</strong> Rune made an attractive cold shell. Qt Quick + WebEngine handled the early virtual scale and input sequence. Electron reflowed a page during drag; the Qt preview scaled the old page until release. In the {report("boundaries", "paired drag study")} the median post-release wait was 8.6 ms for Electron and 58.7 ms for Qt preview. Those are different interactions, not a whole-app ranking.</p>
    <p><strong>Pay for rich surfaces only when needed.</strong> In the {report("matrix", "workspace matrix")}, eight split moves took a median 15.8 ms with structured text versus 49.6 ms with full offscreen images. Two isolated Gents pages added about 362 MiB PSS. Use typed data for Files, Changes and review. Open a real page or cooperative GUI when its interaction is the point. A texture alone carries no editable text semantics.</p>
    <p><strong>Animation must not own input.</strong> The {report("composition", "composition study")} measured high update rates with prepared content. The {report("controls", "ownership follow-up", "#ownership")} found inherited keys even after a redraw. The guarded run passed 32 transfers and 96 intentional double edits. Bind the original press to its writer and window. Drop superseded animation, never ordered input.</p>
    <p><strong>Readiness needs evidence.</strong> After broker loss, all 64 acknowledged saves returned. The {report("controls", "guest experiment", "#guests")} matched all restored composer images on only 8/16 first paints versus 16/16 after two identical paints. Use an explicit ready signal for animated panes. Unacknowledged edits were not durable. A {report("controls", "spoken preedit", "#speech")} could announce a different character from the one actually committed.</p>
    <p><strong>Keep storage independent.</strong> The {report("controls", "catalog experiments", "#storage")} favored SQLite WAL locally. A packed 14,796-record DefraDB.rs rebuild took 126.9 ms versus 42,389.3 ms for the earlier native import. Different formats: the rebuild did not restore native history or permissions. The {report("workbench", "integrated build", "#catalog")} uses DefraDB.rs alone for durable workspace intent. Keep SQLite as the comparison, not a fallback. Test peer replication separately. Neither moves a live process.</p>"""
    choices = panels(
        "direction",
        [
            (
                "A · Shared desktop",
                "<h3>One desktop, native where it matters</h3><p>Start here. Rust owns the jobs, terminal projection and input policy. Use Qt Widgets for the next window and compare against egui if packaging or custom interaction becomes a constraint. Render terminal damage independently; start the browser only on demand. Test platform text services, accessibility, native conventions and motion together.</p>",
            ),
            (
                "B · Platform clients",
                "<h3>Keep one protocol, specialize the window</h3><p>Follow the Rex pattern if native conventions or accessibility cannot be delivered well enough through adapters. Start with the failing platform. Independent clients bring their own interaction tests, release pipelines and feature parity costs. Do not fork the session model.</p>",
            ),
            (
                "C · Web workbench",
                "<h3>Put the workbench in Chromium</h3><p>Use Electron and React if integrated pages, editor reuse and rapid UI iteration outweigh a light terminal launch. Keep terminal paint outside React and the same Rust runtime underneath. Re-test renderer loss, baseline memory, isolation and parked accessibility before switching.</p>",
            ),
        ],
    )
    path = (
        choices
        + "<h3>One scenario should decide the next step</h3>"
        + bullets(
            [
                "Start offline in Source with one local shell and no browser process. Type an unfinished command. Open a second Space on another host and bring one agent into Focus read-only.",
                "Open two isolated browser profiles, Files, Changes and a Gents view. Hand an agent one visible page, revoke it and verify the original document, profile and writer. No invisible substitute page.",
                "Drag a divider while output streams and a user composes text. Switch focus, park during motion, reverse and recover. Verify the precise draft, speech, selection and destination. Repeat with reduced motion and GPU acceleration unavailable.",
                "Kill the renderer, then the desktop. The job must advance, the old writer must lose access, and each pane must distinguish live, restored and reload-required states. Run on physical mixed-density displays before a release decision.",
            ]
        )
        + "<p><strong>Decision rule:</strong> wrong-target input, silent draft loss or unreadable controls block adoption regardless of speed. If only the page bridge fails, change that bridge first. If the same problem follows the shell across engines, compare a different window adapter. Before shipping, clear dependency licenses, packaging and updates on every supported platform.</p>"
    )
    index = (
        "<p>The guide and its comparison controls work offline. The individual studies and source citations are optional online links. Download a study to keep its captures and raw data locally.</p>"
        + "".join(
            "<h3>" + label + "</h3>" + archive(topic)
            for topic, label in [
                ("evaluation", "Choosing a client"),
                ("interaction", "Interaction and composition"),
                ("recovery", "Runtime and recovery"),
            ]
        )
    )
    chapters = {
        "choice": (
            "Decision",
            "Choose the next build",
            "Keep the terminal useful without a browser. Make rich panes first-class without making them own the session.",
            first,
        ),
        "peers": (
            "Four products",
            "Four ways to divide the work",
            "The UI toolkit, terminal renderer and owner of a running command are three different choices.",
            peers(),
        ),
        "clients": (
            "All candidates",
            "What we measured",
            "Fifteen candidates, with Qt Quick measured separately from Qt Widgets. Never add these columns into a single score.",
            measured,
        ),
        "lessons": (
            "Findings",
            "What survived integration",
            "Earlier winners answered narrower questions. Keep the useful results without treating them as permanent commitments.",
            findings,
        ),
        "directions": (
            "Directions",
            "Which experience matters most?",
            "These are alternatives for the desktop. They leave the Rust multiplexer and ordinary shell intact.",
            path,
        ),
        "library": (
            "Research library",
            "Find the original experiment",
            "Use the question, not the order of publication, to find a study.",
            index,
        ),
    }
    return page(
        document,
        "GUI field guide",
        "GUI field guide",
        "A decision guide to the desktop research. Compare the native and web routes, inspect the evidence and see what could change the recommendation.",
        chapters,
        {
            "columns": [
                "reference",
                "quiet_p95_ms",
                "cursor_120",
                "scene_60",
                "hosted_fit",
                "isolated_9h",
            ],
            "rows": rows,
            "criteria": screens,
            "reports": links,
        },
        [
            ("15 + 1", "Desktop implementations"),
            ("4", "Product architectures"),
            ("3", "Directions to compare"),
            (str(len(links)), "Original workbooks"),
        ],
        figure(
            "workspace/inbox.webp",
            "The original Gentrix design study in WebKitGTK. A visual target, not the measured egui implementation.",
        ),
    )
