"""Rex design notes, Gentrix requirements and measured semantic-pane experiment."""

import json
from pathlib import Path
from statistics import median

from .report import details, section, tabs

HERE = Path(__file__).resolve().parent / "selection"
RELEASES = "https://www.superlogical.com/rex/changelog"
CLIENTS = {
    "electron": "Electron",
    "gpui": "GPUI",
    "gtk": "GTK 4",
    "qt": "Qt Quick",
    "rune": "Rune",
}
NOTES = [
    [
        "A block can be a tool",
        "A file tree can occupy a split without allocating a terminal. Its provider can run separately.",
        "Give every pane a place in the layout, not a mandatory process.",
    ],
    [
        "Open by type",
        "The file browser can ask for an appropriate viewer instead of knowing every file format.",
        "Keep handler choice scoped. Allow a safe raw view and disclose active content.",
    ],
    [
        "Inspect in place",
        "Tables, formatted JSON, oriented photos and archive listings call for different views.",
        "Bound the bytes read, preserve a stable selection and never extract or execute on preview.",
    ],
    [
        "Cross a boundary",
        "OS file offers and cross-machine copying are different from moving the live session.",
        "Show whether a drop will reference, stage or export data. Never execute the resulting path.",
    ],
    [
        "Ask about a selection",
        "A caller can discover a block and query the selected item separately from reading its contents.",
        "Bind the reference at Send. Check the revision and recipient before disclosing the field.",
    ],
]
FLOWS = [
    [
        "Files → Preview",
        "Enter opens one reusable preview. Moving the cursor in Files does not replace kept or dirty work. Keep turns the preview into an ordinary movable pane with its own live map.",
        "Type association is per trust scope. Resolve deterministically, Ask if ambiguous. External opening is explicit.",
    ],
    [
        "Changes → Review",
        "Pick a hunk and ask “why this change?” A small chip names the checkout, before/after revisions and lines. Follow the reply back to that hunk.",
        "If HEAD, index or dirty buffer changed, compare revisions. Viewing cannot authorize staging or writing.",
    ],
    [
        "Browser → Present",
        "Point to an element or range on the visible page. Share a redacted excerpt; a guided walkthrough can put the same reference beside a live tab.",
        "Navigation invalidates the document handle. Cookies, form values, voice and control stay separate. Closing the walkthrough removes only views it created.",
    ],
    [
        "Terminal → Diagnose",
        "Select the failed command and its output interval. Open the corresponding test file with the configured handler.",
        "Anchor to the run and output sequence, not a screen row. A gap or scrubbed secret is an omission, never a reason to read the entire session.",
    ],
    [
        "Gents → Delegates",
        "One prompt can fan out the same pinned evidence to named harnesses and exact model choices. Show the source once, then receipts in Nested or Inbox.",
        "Evaluate access per recipient, model destination and purpose. A missing grant does not grant access to a sibling. No hidden resubmission.",
    ],
    [
        "Focus → Return",
        "A mirror can scroll locally, select another row or change its presentation independently. Return jumps to the original tab and pane.",
        "An explicit selection carries view identity. Reading does not acquire the writer. Clearing Focus releases only its views.",
    ],
    [
        "Bay → Machines",
        "Drag to a shell to insert a quoted path, to a folder to copy, or to a composer to attach. Show the resolved machine and Bay at the pointer.",
        "If bytes are needed, show route, size, collision and progress. Verify before insertion, never press Return. Host copy is not a Bay move or permission to export Draft data.",
    ],
    [
        "Park → Recover",
        "Stop rendering hidden views. Keep the cursor, filters and revision. On restore, a missing provider shows a recovery card with alternate viewers.",
        "A restored reference confers no grant. Disclose live, reopened and changed separately. Never run a command just to rebuild a preview.",
    ],
    [
        "Investigate → Keep or dismiss",
        "Ask for a regression investigation. Review the proposed diff, benchmark in Bay, table and browser together in one temporary tab. Keep a result or the entire tab.",
        "Reuse authorized read-only views. Separate permission to arrange from permission to start work. Dismiss only disposable views; protect every draft and live job.",
    ],
    [
        "Compare → Follow",
        "Pick two versions across machines. Swap the left and right sides without losing either identity. Follow a changing selection only when you choose to.",
        "A Follow badge names the source and audience. Stop on revocation or lost identity. Never send a replacement row just because it occupies the same position.",
    ],
    [
        "CLI, TUI, desktop, phone",
        "Same resource, different presentation. A phone can inspect a single row and a screen reader can move by column without interpreting glyphs.",
        "If no presenter can preserve semantics, offer a read-only summary or open on another device. Never paint invisible clickable text.",
    ],
]


def selections(document, table, figure, bullets, caution):
    data = json.loads((HERE / "results.json").read_text())
    chapters = {
        "walk": "Rex design notes",
        "selection": "Try the handoff",
        "native-trial": "Five clients",
        "flow": "Across Gentrix",
        "contract": "Runtime contract",
        "choice": "Open questions",
    }
    body = table(["Rex notes", "Useful distinction", "Gentrix requirement"], NOTES)
    body += f'<p><a href="{RELEASES}">Rex release notes</a> · Platform and server capabilities vary independently. These design notes are not a benchmark of Rex.</p>'
    body += "<h3>Which parts shipped?</h3><p>The Mac 1.0.2 notes describe plugin display and relayed drops, but bundle server 1.0.1. Server 1.1.0-preview.1–4 separately describe external plugins, Lua blocks, type handlers, persistence, callable viewer actions and per-client shortcuts. A grid without a shell does not imply that the provider runs in-process or that an SDK is stable.</p>"
    parts = [
        section(
            1,
            "walk",
            "The selection is the interface",
            "The interesting part is not that a table can look like a terminal. Another pane can ask what the user meant without reading pixels or learning the layout.",
            body,
        )
    ]
    body = """<div class="pinlab"><div class="count">Interaction model · local example</div><h3>Explain the selected station.</h3><p>Pin a request, change rows, then resolve it. Try changing the source or revoking access before the read.</p>
<div class="pickgrid"><div><div class="tag">Files / routes.csv</div><div id="picks"></div></div><div><div class="tag">Request context</div><p id="attachment"></p><p id="receipt" role="status"></p></div></div>
<div class="pinbuttons"><button id="pin">Pin request</button><button id="grant">Allow pinned field</button><button id="resolve">Read field</button><button id="alter">Change file</button><button id="revoke">Revoke</button><button id="reset">Start over</button></div></div>"""
    body += bullets(
        [
            "Ordinary asking should resolve the unique selection when the user submits. This exercise separates those steps so the race is visible. Show a small editable chip, not a second messaging form.",
            "A one-time reference is the default. Following a changing selection is a distinct, visible subscription with a stop control. Access to metadata, reading content and acting on a resource are separate.",
        ]
    )
    parts.append(
        section(
            2,
            "selection",
            "Keep working after you ask",
            "The request should not change because you moved to the next file while an agent was thinking. This local exercise is illustrative. The next section shows measured desktop runs.",
            body,
        )
    )
    rows = []
    for backend in ("gpu", "xvfb"):
        assert (
            len(data[backend]) == len(CLIENTS)
            and {v["client"] for v in data[backend]} == CLIENTS.keys()
        )
        for run in data[backend]:
            trace = run["trace"]
            assert (
                len(trace) == 13
                and run["pinned"] == 149999
                and run["current"] == 1
                and run["field"] == "Summit, 149999"
                and run["replacement"] == "matched"
            )
            assert (
                run["ungranted"] == run["revoked"] == "denied"
                and run["modified"] == "changed"
            )
            rows.append(
                [
                    CLIENTS[run["client"]],
                    backend,
                    round(median(t["ms"] for t in trace), 1),
                    max(t["bytes"] for t in trace),
                    run["replacement"],
                    run["field"],
                    run["modified"],
                ]
            )
    body = tabs(
        "native",
        [
            (
                f"{name} · {view}",
                figure(
                    f"next/selection/{client}-{view}.webp",
                    f"{name} · "
                    + (
                        "Row 149,999 pinned before navigation."
                        if view == "table"
                        else "Row 1 visible in raw CSV. The request still references row 149,999."
                    ),
                ),
            )
            for client, name in CLIENTS.items()
            for view in ("table", "raw")
        ],
    )
    body += table(
        [
            "Presenter",
            "Path",
            "Median ms",
            "Max view bytes",
            "New window",
            "Allowed read",
            "After edit",
        ],
        rows,
    )
    body += "<h3>What had to survive?</h3>" + bullets(
        [
            "Pin station 149,999. Jump home to row 1 and switch to raw CSV. Only the shared Python provider opens the fixture. It indexes row offsets and supplies 12 visible rows per update.",
            "Close the first presenter cleanly. The provider checks a denied read, grants the exact pinned field, refuses an unrelated row and clears the grant. Replace the presenter process. Compare the header, row and pinned-footer crop pixel for pixel within that client.",
            "Continue navigating in the new window. Verify revoked access still fails. Grant again, append a record and require a changed-source result instead of silently reading newer bytes.",
        ]
    )
    body += "<p>GPU: private XWayland on headless Weston GL. Xvfb: software requested. Client order reverses between paths. Each run uses 13 XTEST inputs and two client processes. Electron renders local HTML in sandboxed Chromium; GPUI, GTK 4, Qt Quick and Rune use their own widgets or drawing primitives. No shell, CEF, WebKit or WebEngine is required for these views.</p>"
    body += caution(
        "One run per path and client. Median milliseconds include input, the provider and polling for changed pixels, not display scan-out or startup. Matching a crop after replacement does not prove every glyph, accessibility or crash recovery. The provider stayed alive. Permission and revision checks belong to that provider, not the toolkits. Single-line CSV records, offsets in RAM and modification time as a revision proxy. No real agent, remote host, production isolation or atomic version guarantee."
    )
    body += "<h3>What the first runs caught</h3><p>With default Qt Quick text rendering, the restored labels were legible but 4,379 pixels differed in one accelerated crop. The comparison now uses Qt’s native text rendering. Rune’s first frame could show a temporary font. Once settled, a three-pixel keyboard focus stripe was missing (2,610 pixels). The keyboard-only viewer now requests a visible focus ring on attach. The driver still requires an exact match within six seconds, not necessarily on the first frame.</p>"
    body += "<p>On this private display Electron logged a GLib context assertion at shutdown and GTK could not reach an accessibility bus. Clean exit codes do not resolve those diagnostics. This trial measures neither assistive technology nor a production install.</p>"
    body += details("Reproduce all five clients", (HERE / "run.sh").read_text()) + details("Shared presenter build", (HERE / "build.sh").read_text())
    parts.append(
        section(
            3,
            "native-trial",
            "Five clients. One selection.",
            "Compare the actual windows below. Table shows the pin; raw shows the new cursor. The provider must restore both in a fresh process without restoring permission.",
            body,
        )
    )
    parts.append(
        section(
            4,
            "flow",
            "One gesture, a predictable result",
            "Proposed behavior, not implementation claims. No new permanent rail, no mandatory plugin setup and no second agent inbox.",
            table(["Surface", "Human flow", "Boundary"], FLOWS),
        )
    )
    body = table(
        ["Contract", "Owns", "Must not imply"],
        [
            [
                "Resource",
                "Place, namespace, object, generation, revision, typed selector and provenance.",
                "A path alone is sufficient, or a historic version is still available.",
            ],
            [
                "Provider",
                "Register versioned types, verbs, costs, side effects, snapshots and events. Publish a scoped open intent.",
                "A plugin is trusted to run arbitrary UI code in the desktop.",
            ],
            [
                "Presenter",
                "Projection, density, visible rows, semantic labels and native interaction.",
                "Every pane has a PTY, or each view owns a new process.",
            ],
            [
                "Layout",
                "Placement and return address. Open beside, promote, move, swap, park.",
                "Moving a view transfers data or takes the writer.",
            ],
            [
                "Broker",
                "Validate authority, pin an exact reference, deduplicate effects, return partial receipts.",
                "The current cursor can replace a missing reference.",
            ],
            [
                "Host",
                "Native drag offers, accessibility, focus, IME, permissions, window and menu integration.",
                "External drops are already local paths or a safe command.",
            ],
        ],
    )
    body += bullets(
        [
            "Register Files and the viewer through the same contracts before exposing third-party execution. Keep typed snapshots local to the data, bound requests and coalesce obsolete viewport reads. Let each client pick an accessible native, grid or read-only presentation.",
            "One verb definition drives palette, menu, teaching overlay, keymap, CLI and agent schema. Never invoke a command merely because content advertises a name. Retry read-only requests against the same revision; reconcile receipts for effects.",
            "Track selection per originating view. A subscription gaps into a fresh snapshot, not a replay of guesses. Bookmarks preserve addresses, not permissions. A frozen reference is not a durable copy of its bytes.",
        ]
    )
    parts.append(
        section(
            5,
            "contract",
            "A pane is a place to look",
            "Separate where something runs, what it represents, how it is shown and who may act on it. A browser still needs a browser engine. A terminal still needs a real terminal owner.",
            body,
        )
    )
    body = table(
        ["Gate", "Evidence to require next"],
        [
            [
                "Usable input",
                "Change panes during Pinyin preedit, drag into an editable field and use a screen reader to inspect a named cell. Never deliver text to another recipient.",
            ],
            [
                "Real native offers",
                "File manager ↔ two windows ↔ remote host, including promises, slow staging, cancellation and blocked destinations. Equal keyboard path.",
            ],
            [
                "Responsive views",
                "150k rows at 80 ms RTT. Page while resizing; cancel stale reads. Compare first useful row, dropped frames, bytes, CPU and memory.",
            ],
            [
                "Survival",
                "Kill only the viewer, restart the provider, downgrade its schema, park and reattach. No duplicate work or revived grants.",
            ],
            [
                "Distribution",
                "Measure the terminal-only build separately from the browser package. Audit notices, accessibility ABI and platform portals before release.",
            ],
        ],
    )
    body += "<p>Electron, GPUI, GTK 4, Qt Quick and Rune remain active candidates. Run the same inspection, mixed-workspace and remote-resource tasks on each. Record missing paths as gaps, never as another client’s measurements. A fast local table cannot settle the desktop decision.</p>"
    parts.append(
        section(
            6,
            "choice",
            "What still needs testing?",
            "A browser benchmark alone cannot select this desktop. The contract must outlast the frontend. Require native data views, accessibility and cross-app handoffs alongside the integrated browser.",
            body,
        )
    )
    return document(
        "Semantic panes",
        "Beyond the terminal",
        "What should “this” mean after you switch panes? Explore the Rex design notes, try a selection race and compare five desktop clients against one provider.",
        parts,
        chapters,
        {
            "notes": NOTES,
            "releases": RELEASES,
            "proposals": FLOWS,
            "trials": data,
        },
        [
            (str(len(CLIENTS)), "Desktop clients"),
            ("150,000", "Rows per file"),
            ("12", "Visible rows"),
            (
                str(sum(len(run["trace"]) for runs in data.values() for run in runs)),
                "Key actions",
            ),
        ],
        figure(
            "next/selection/gpui-table.webp",
            "Real GPUI capture · the pinned station is independent of later navigation.",
        ),
        css=CSS,
        script=SCRIPT,
    )


CSS = """
#native-trial .toggle{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));width:100%;gap:4px}
@media(min-width:960px){#native-trial .toggle{grid-template-columns:repeat(5,minmax(0,1fr));grid-template-rows:auto auto;grid-auto-flow:column}}
.pinlab {border:1px solid var(--rule);border-radius:18px;padding:clamp(14px,3vw,30px);background:linear-gradient(135deg,#123023,#101613 68%)}
.pickgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(235px,100%),1fr));gap:20px;margin:24px 0}
.pickgrid>div{background:var(--paper);padding:16px;border:1px solid var(--rule);border-radius:12px}
.pinbuttons{display:flex;gap:8px;flex-wrap:wrap}.pinlab button{padding:10px 14px;border:1px solid var(--rule);border-radius:9px;color:var(--ink);background:#17241e}
#picks button{display:block;width:100%;margin-top:8px;text-align:left;font:13px var(--mono)}
.pinlab button:hover{border-color:var(--soft)}
#picks button[aria-pressed=true]{background:#133c29;color:var(--mint);border-color:var(--mint)}
#picks button[aria-pressed=true]:after{content:'Selected';float:right;font-size:11px}
#pin{background:var(--mint);color:var(--paper)}#attachment{color:var(--gold)}#receipt{color:var(--ink);min-height:4em}
"""
SCRIPT = """
const stations = ['Summit, 149999','Summit, 150000','Summit, 1'];
let choice, revision, pinned, allowed;
function refresh(message){
  all('#picks button').forEach((b,i)=>b.setAttribute('aria-pressed',i===choice));
  $('#attachment').textContent=pinned?`routes.csv · ${stations[pinned.index]} · v${pinned.version}`:'No request pinned';
  $('#receipt').textContent=message;
}
stations.forEach((text,i)=>{const b=document.createElement('button'); b.textContent=text; b.onclick=()=>{choice=i;refresh(`Browsing v${revision}. ${pinned?'Your request did not move.':'Pin a request to continue.'}`)};$('#picks').append(b)});
$('#reset').onclick=()=>{choice=0;revision=1;pinned=null;allowed=false;refresh('Select a row and pin a request.')};
$('#pin').onclick=()=>{pinned={index:choice,version:revision};allowed=false;refresh('Pinned. No content shared. Choose another row or allow one read.')};
$('#grant').onclick=()=>{allowed=!!pinned;refresh(allowed?'One read of the pinned station allowed.':'Pin a request first.')};
$('#alter').onclick=()=>{revision++;refresh(`Now at v${revision}. Any older reference needs review.`)};
$('#revoke').onclick=()=>{allowed=false;refresh('Read access revoked. Already delivered data cannot be recalled.')};
$('#resolve').onclick=()=>{const result=!pinned?'Pin a request first.':!allowed?'Denied. The field requires access.':revision!==pinned.version?'Source changed. Review and pin again.':`Read ${stations[pinned.index]} · v${pinned.version}. Grant consumed.`;allowed=false;refresh(result)};
$('#reset').click();
"""
