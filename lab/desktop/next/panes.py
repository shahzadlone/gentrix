"""Rex review, design proposals and measured semantic-pane experiment."""

import json
from pathlib import Path
from statistics import median

from .report import details, section, tabs

HERE = Path(__file__).resolve().parent / "selection"
VIDEO = "https://x.com/mitchellh/status/2135139540893577598/video/1"
RELEASES = "https://www.superlogical.com/rex/changelog"
SCENES = [
    [
        "00:00–01:39",
        "Launch",
        "Mac preview. He uses rex block new with com.superlogical.fs.browser and a working directory. The GUI did not yet have this launcher. He describes a runtime-registered plugin, not a special client build.",
    ],
    [
        "01:40–03:05",
        "Presentation",
        "The list looks like a terminal. It is a grid with no shell or PTY behind it. The author describes future graphical alternatives and switching. That switch is not performed.",
    ],
    [
        "03:06–03:54",
        "Browse",
        "Keyboard and mouse navigate folders. Enter on cities.csv opens a second viewer. The viewer has its own sibling list. He pages through big.csv, described as 150,000 rows. No instrumented latency.",
    ],
    [
        "03:55–04:56",
        "Arrange",
        "Minified JSON becomes a colored, indented preview. He moves the viewer between split positions independently of Files. Promotion to its own tab is described, not performed.",
    ],
    [
        "04:57–05:38",
        "Resolve",
        "The opener asks the server for a compatible file handler. Files need not know the viewer. Per-type associations can change without modifying the originating block.",
    ],
    [
        "05:39–06:40",
        "Inspect",
        "Portrait orientation follows image metadata. An archive is browsed without a separate unpack step. Tab exposes escaped control sequences. Safety and archive limits are author claims, not audited guarantees.",
    ],
    [
        "06:41–07:18",
        "Transfer",
        "A native drag crosses into Demo Remote / MBP. The shell gets ./dunes.jpg; the directory is initially empty on screen. Refresh shows the copy. The source is not migrated.",
    ],
    [
        "07:19–07:48",
        "Round trip",
        "He drops into Finder, renames the image and drops it back. Source and target are separate capabilities.",
    ],
    [
        "07:49–08:21",
        "Refer",
        "He selects cities.csv and asks Claude Code about the selected file. Claude loads the Rex skill and lists panes with rex block ls --json. The request names no path.",
    ],
    [
        "08:22–09:11",
        "Resolve again",
        "rex block call -b block:… selected identifies the file. Its 651-byte metadata precedes a separate read and a summary of 16 cities. This is not OCR, an implicit screenshot or proof that every agent has access.",
    ],
    [
        "09:12–09:52.85",
        "Roadmap",
        "The presenter returns to a shell. Full GUI blocks and browsers are future directions in this recording. The post also discusses native menus, multiple windows and streaming.",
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
        "CLI, TUI, desktop, phone",
        "Same resource, different presentation. A phone can inspect a single row and a screen reader can move by column without interpreting glyphs.",
        "If no presenter can preserve semantics, offer a read-only summary or open on another device. Never paint invisible clickable text.",
    ],
]


def selections(document, table, figure, bullets, caution):
    data = json.loads((HERE / "results.json").read_text())
    chapters = {
        "walk": "The recording",
        "selection": "Try the handoff",
        "native-trial": "Two native clients",
        "flow": "Across Gentrix",
        "contract": "Runtime contract",
        "choice": "Toolkit decision",
    }
    body = f'<p><a href="{VIDEO}">Original video and author post</a> · <a href="{RELEASES}">Versioned release notes</a>. Source review: full English timed captions and decoded frames at five-second intervals through the end, with additional close-ups of commands and host names. The video itself is not bundled.</p>'
    body += table(["Time", "Interaction", "Observed or explained"], SCENES)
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
            "The request should not change because you moved to the next file while an agent was thinking. This interactive model runs in the report. The next section shows actual native executions.",
            body,
        )
    )
    rows = []
    for backend in ("gpu", "xvfb"):
        assert {v["client"] for v in data[backend]} == {"gpui", "qt"}
        for run in data[backend]:
            trace = run["trace"]
            assert (
                len(trace) == 13
                and run["pinned"] == 149999
                and run["current"] == 1
                and run["field"] == "Summit, 149999"
            )
            assert (
                run["ungranted"] == run["revoked"] == "denied"
                and run["modified"] == "changed"
            )
            rows.append(
                [
                    run["client"].upper(),
                    backend,
                    round(median(t["ms"] for t in trace), 1),
                    max(t["bytes"] for t in trace),
                    run["current"],
                    run["field"],
                    run["modified"],
                ]
            )
    body = tabs(
        "native",
        [
            (
                f"{client.upper()} · {view}",
                figure(
                    f"next/selection/{client}-{view}.webp",
                    f"{client.upper()} · "
                    + (
                        "Row 149,999 pinned before navigation."
                        if view == "table"
                        else "Row 1 visible in raw CSV. The request still references row 149,999."
                    ),
                ),
            )
            for client in ("gpui", "qt")
            for view in ("table", "raw")
        ],
    )
    body += table(
        [
            "Presenter",
            "Path",
            "Median ms",
            "Max view bytes",
            "Now",
            "Allowed read",
            "After edit",
        ],
        rows,
    )
    body += "<p>One generated CSV per client. The shared Python provider indexes row offsets and serves 12 visible rows to Rust GPUI or C++/QML Qt Quick. On each private X server, 13 XTEST inputs including page jumps, End, Return, Home and view changes had to reach the provider and change the actual framebuffer. A denied read, an allowed read of exactly one station, an unrelated row, revocation and an appended record were checked separately. Neither frontend starts a terminal or web engine.</p>"
    body += caution(
        "One run per frontend and path, Qt first. Timings include the test driver and pixel polling, not scan-out or sustained scrolling. A color and region change are not proof of every glyph. Local one-record-per-line fixture, offsets in RAM; file modification time only models a revision. No real model, network, general CSV parser contract, sandbox, plugin discovery, user identity or atomic version isolation."
    )
    body += details("Reproduce both native surfaces", (HERE / "run.sh").read_text())
    parts.append(
        section(
            3,
            "native-trial",
            "One provider. Two real windows.",
            "The test holds the selection constant as the person jumps back to row 1 and changes from a table to raw text. Both clients receive a bounded viewport, not the full dataset.",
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
    body += "<p>Advance Qt Quick with the Rust runtime. Retain GPUI as the native Rust challenger. Both can present the same resource without CEF. Neither has passed this complete matrix. Electron remains useful as a browser comparison; Rune tests the cost of sharing the CEF path. Do not use a webview or terminal escape stream as the extension protocol.</p>"
    parts.append(
        section(
            6,
            "choice",
            "Change the test, not the winner",
            "A browser benchmark alone cannot select this desktop. The contract must outlast the frontend. Require native data views, accessibility and cross-app handoffs alongside the integrated browser.",
            body,
        )
    )
    return document(
        "Semantic panes",
        "Beyond the terminal",
        "What should “this” mean after you switch panes? Follow Mitchell Hashimoto’s Rex demonstration, try a selection race and inspect the same real data in Qt and GPUI.",
        parts,
        chapters,
        {
            "video": VIDEO,
            "releases": RELEASES,
            "timeline": SCENES,
            "proposals": FLOWS,
            "trials": data,
        },
        [
            ("9:53", "Source video"),
            ("150,000", "Rows per file"),
            ("12", "Visible rows"),
            ("52", "Native key actions"),
        ],
        figure(
            "next/selection/gpui-table.webp",
            "Real GPUI capture · the pinned station is independent of later navigation.",
        ),
        css=CSS,
        script=SCRIPT,
    )


CSS = """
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
