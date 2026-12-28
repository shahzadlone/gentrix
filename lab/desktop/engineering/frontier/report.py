"""Separate evidence for the next operation, not a composite benchmark score."""

import json
from pathlib import Path

from ..report import page, read
from .terminal import report as terminal
from .gents import report as gents
from .phone import report as phone
from .interaction import report as interaction
from .storage import report as storage


STYLE = """
article,article details,article [data-picker]+div{min-width:0}
article pre{max-width:100%;overflow:auto;padding:1rem;background:var(--card);border:1px solid var(--rule);border-radius:12px;font-size:13px;line-height:1.55}
article code{overflow-wrap:anywhere}article pre code{overflow-wrap:normal}
.devices,.lanes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;margin:18px auto}
.devices{max-width:680px}.devices figure{margin:0}
.lanes>div{padding:16px;background:var(--card);border:1px solid var(--rule);border-radius:15px;color:var(--gold)}
.lanes>div+div{color:var(--mint)}.lanes b{color:var(--ink);font:500 20px var(--display)}.lanes small{font:12px var(--mono)}
.position{display:grid;grid-template:repeat(2,22px)/repeat(var(--width),minmax(0,1fr));margin:12px 0;gap:2px 0;
 background:linear-gradient(#39564b 0 22px,transparent 22px 24px,#18261f 24px)}
.position span{background:currentColor;min-width:3px;box-shadow:0 0 10px currentColor}
@media(max-width:680px){.devices,.lanes{grid-template-columns:minmax(0,1fr)}.devices{max-width:300px}}
"""


def frontier(document, table, figure, bullets):
    studies = {
        "terminal": (
            "Terminal",
            "Where will the next character go?",
            "Watch the live input path under output pressure, then narrow a full terminal and compare three resize policies.",
            terminal,
        ),
        "gents": (
            "Gents GUI",
            "What belongs inside a pane?",
            "Move beyond a CLI check. Distinguish showing the application from preserving its editor, input ownership and lifecycle.",
            gents,
        ),
        "phone": (
            "Remote reader",
            "When one tap arrives twice",
            "Interrupt a read across two private network stacks. Reapprove exactly the same row, then try the previous approval in a second tab.",
            phone,
        ),
        "interaction": (
            "Input & GPU",
            "Can the user hear what the screen shows?",
            "Compare the visible candidate, draft, actual shell output and dispatched speech. Then change only the compositor renderer.",
            interaction,
        ),
        "storage": (
            "DefraDB",
            "Which history will reopen?",
            "Migrate a copy through two released engines. Interrupt a layout conversion and a history rotation on either side of the switch.",
            storage,
        ),
    }
    data = {key: read("frontier/" + key) for key in studies}
    cursor = json.loads((Path(__file__).parent / "terminal/cursor.json").read_text())
    data["terminal"]["cursor_cases"] = cursor
    chapters = {}
    for key, (name, title, lead, module) in studies.items():
        args = (table, figure, bullets)
        content = (
            module.chapter(*args, cursor)
            if key == "terminal"
            else module.chapter(*args)
        )
        chapters[key] = (name, title, lead, content)
    repo = "https://github.com/shahzadlone/gentrix/"
    chapters["decisions"] = (
        "Decisions",
        "Keep the host in charge",
        "Five focused Linux studies, not a single product run. Keep the native Rust runtime. Treat every handoff as a change in what the next action can do.",
        table(
            ["Boundary", "Carry forward", "Before release"],
            [
                [
                    "Terminal",
                    "Only the size owner changes geometry. Keep history separate from the active grid.",
                    "Verify both text and next write through real full-screen redraws. Expose truncation and test long-session memory.",
                ],
                [
                    "Gents",
                    "Give the guest a bounded view and a deliberate focus handoff. Gentrix retains tabs, splits and session identity.",
                    "Require the supported GUI to recover unsent input and expose accessibility on every platform. Do not rely on taking over unrelated windows.",
                ],
                [
                    "Phone",
                    "Authenticate the endpoint, name the recipient and grant each action separately. Suppress duplicate effects at the host.",
                    "Run real handsets over changing networks. Test enrollment, loss of the gateway itself and restart-safe receipts before allowing writes.",
                ],
                [
                    "Interaction",
                    "Preserve the local draft; translate ranges and distinguish preedit, acceptance and submission.",
                    "Require reliable candidate announcements and cursor review with a physical seat, not only matching pixels.",
                ],
                [
                    "Storage",
                    "Seal native history and test the new reader on a copy. Retain a verified rollback generation.",
                    "Handle power loss, disk exhaustion, old clients and subsequent edits. Do not treat a fresh document as its predecessor.",
                ],
            ],
        )
        + f'<p><a href="{repo}tree/main/lab/desktop/engineering/frontier">Source and receipts</a> · <a href="{repo}blob/main/research/desktop-trial.md#workspace-limits">Replay guide</a> · <a href="{repo}blob/main/PLAN.md#next-integrated-proofs">Engineering plan</a></p>'
        + "<p>The JSON download contains the measurements for all five chapters. Durations use different endpoints: application acknowledgements, captured pixels, TLS messages, compositor posts and storage reopen are not comparable frame times. No production toolkit selection follows from these numbers alone.</p>",
    )

    def styled(*args, **kwargs):
        kwargs["css"] += STYLE
        return document(*args, **kwargs)

    return page(
        styled,
        "Workspace limits",
        "The next action",
        "A terminal can look right and overwrite the next word. A phone can send one tap and the host can see two requests. Five experiments test what happens after the screen looks ready.",
        chapters,
        data,
        [
            (str(len(cursor) * 3), "Resize policy trials"),
            (str(data["phone"]["browser_posts"]), "Browser requests"),
            (
                str(
                    sum(
                        len(r["captures"])
                        for group in (
                            data["interaction"],
                            data["interaction"]["repeat"],
                        )
                        for r in group["graphics"]["runs"]
                    )
                ),
                "Compositor crops",
            ),
            (f"{data['storage']['control'][-1]['edits']:,}", "Layout edits per policy"),
        ],
        figure(
            "engineering/frontier/gents/images/moved.webp",
            "The separate-window control: Gents Desktop beside Gentrix after a side swap. In the Gents chapter, drag and park the same kind of guest inside the client. Select any image to enlarge it.",
        ),
    )
