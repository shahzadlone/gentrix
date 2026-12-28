"""Authority, effects and retained views in four independent engineering studies."""

from pathlib import Path

from ..report import page, read
from .gents import report as gents
from .receipt import report as receipt
from .phone import report as phone
from .terminal import report as terminal

HERE = Path(__file__).parent
SITE = "https://github.com/shahzadlone/gentrix/"


def ownership(document, table, figure, bullets):
    data = {key: read("ownership/" + key) for key in ("gents", "receipt", "terminal")}
    data["phone"] = phone.measurements()
    questions = data["gents"]["rows"]
    writes = sum(row["outcome"]["extra"]["status"] == "completed" for row in questions)
    races = data["receipt"]["admission"]["races"]
    submissions = sum(sum(race["counts"].values()) for race in races)
    browser_count = len(data["phone"]["browsers"]["browsers"])
    studies = {
        "gents": (
            "Tool approvals",
            "The reviewer disappeared",
            "A real Gents tool wants to write a file. Kill the reviewer before it decides. Does a replacement get the original question, a second attempt, or no question at all?",
            gents,
        ),
        "receipt": (
            "Concurrent writes",
            "One command, two documents",
            "Race actual DefraDB.rs transactions. Then put one Rust owner in charge, take the disk back in time and run out of space while writing.",
            receipt,
        ),
        "terminal": (
            "Terminal history",
            "When the grid gets smaller",
            "A user expects yesterday’s output to be searchable after moving to a smaller screen. Check the actual bytes and the next interaction, not just the visible rows.",
            terminal,
        ),
        "phone": (
            "Mobile",
            "A draft is not a delivery",
            "Follow an Android app through display sleep, a lost response and a restart. Compare three other rendering engines and a client with its own test certificate.",
            phone,
        ),
    }
    chapters = {
        key: (label, title, intro, study.chapter(table, figure, bullets))
        for key, (label, title, intro, study) in studies.items()
    }
    chapters["field"] = (
        "Try on a phone",
        "Check your own screen",
        "A local exercise, not a remote session. Type sample text, switch apps, come back and record what you observed. Copy a text summary to share manually.",
        (HERE / "phone/field.html").read_text(),
    )
    chapters["decisions"] = (
        "Decisions",
        "What should Gentrix restore?",
        "Restore a view from evidence. Recheck authority with its owner. A new screen is never enough reason to repeat an action.",
        table(
            ["Boundary", "On return", "Do not infer"],
            [
                [
                    "Gents",
                    "Fetch the pending question again. Bind a new review to the original request, scope and effect. Verify the native result after answering.",
                    "A lost reviewer canceled the tool, or an Allow click means the file was written.",
                ],
                [
                    "Operation journal",
                    "Read the receipt under the original operation ID. Reconcile the ordered prefix against an independent checkpoint before accepting new writes.",
                    "A conflict is safe to retry, or a restored database proves it is current.",
                ],
                [
                    "Terminal",
                    "Keep retained output separate from the visible grid. Make truncation explicit and keep one PTY size owner.",
                    "Screen content is a full log or a restartable process.",
                ],
                [
                    "Mobile",
                    "Hide private drafts on backgrounding. Recover unresolved references separately. Keep receipt lookup available without write access.",
                    "A restored browser tab can send, or WebKit on Linux qualifies an iPhone.",
                ],
            ],
        )
        + "<p><strong>Architecture:</strong> keep the Rust runtime in charge. Use DefraDB.rs as a private store under evaluation, not as the arbiter of input. The native queue client is a test instrument. The journal, mobile recipient, terminal and Gents node are independent studies; no experiment establishes exactly-once behavior for an arbitrary external tool.</p>"
        + f'<p><a href="{SITE}tree/main/lab/desktop/engineering/ownership">Source and raw measurements</a> · <a href="{SITE}blob/main/research/desktop-trial.md#who-can-act">Replay and hardware setup</a> · <a href="{SITE}blob/main/PLAN.md#next-integrated-proofs">Engineering decisions</a></p>',
    )

    def styled(*args, **kwargs):
        kwargs["css"] += (HERE / "study.css").read_text()
        kwargs["script"] += "\n" + "\n".join(
            (HERE / "phone" / name).read_text() for name in ("probe.js", "field.js")
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "Who can act?",
        "Who can act?",
        'A tool waits for approval, two requests compete to write, a terminal shrinks and a phone goes dark. See what survives each interruption. <a href="#field">Try the phone check ↓</a>',
        chapters,
        data,
        [
            (str(len(questions)), "Native tool questions"),
            (str(writes), "Verified file creation"),
            (str(submissions), "Signed submissions"),
            (str(browser_count), "Linux browser engines"),
        ],
        figure(
            "engineering/ownership/gents/images/once-before.webp",
            "One real pending write, shown by a disposable queue client. Deny has focus. The next reviewer will see the same question.",
        ),
    )
