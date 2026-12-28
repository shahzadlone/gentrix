"""Read the five independent integration receipts as one engineering decision."""

from ..report import page, read
from .sdk import report as sdk
from .surface import report as surface
from .guests import report as guests
from .roam import report as roam
from .catalog import report as catalog


def advance(document, table, figure, bullets):
    studies = {
        "sdk": (
            "Pane SDK",
            "What can a new tool see?",
            "Install two providers while the workspace runs. Approve only one of them, then replace it or move the selection while it works.",
            sdk,
        ),
        "surface": (
            "Terminal",
            "One map for paint, copy and access",
            "One cluster can occupy two cells or two UTF-16 units. Those are not the same measurement.",
            surface,
        ),
        "guests": (
            "Gents & browser",
            "Keep the command outside the page",
            "A sandboxed browser requests a specific offline validation. A trusted host runs the packaged Gents CLI in an existing shell.",
            guests,
        ),
        "roam": (
            "Phone",
            "The row that never arrived",
            "Move the phone reader onto a delayed TCP connection. Cut a reply after the host consumes approval and see what the user can safely do.",
            roam,
        ),
        "catalog": (
            "DefraDB",
            "What does moving a divider cost?",
            "A small layout can leave a long history. Stop the coordinator on each side of a commit and compare two recovery paths.",
            catalog,
        ),
    }
    data = {key: read("advance/" + key) for key in studies}
    chapters = {
        key: (label, title, lead, module.chapter(table, figure, bullets))
        for key, (label, title, lead, module) in studies.items()
    }
    chapters["direction"] = (
        "Decisions",
        "What stays in Gentrix?",
        "Keep one Rust multiplexer and replace individual presentation components only after a measured failure.",
        "<p>These are five focused experiments, not one shipping desktop. The SDK, guest, phone and catalog trials use separate instances of the workbench. The terminal trial is a single native widget using a synthetic Ghostty viewport. No experiment requires a model subscription.</p>"
        + table(
            ["Decision", "Evidence for it", "Next acceptance test"],
            [
                (
                    "Own the provider protocol, not each tool’s language.",
                    "A Python lens supplied a second presentation without another PTY. A stalled worker did not block a shell command.",
                    "Authenticate provider installations, revoke a running reader, enforce a process-tree budget and keep discovery useful when a package is broken.",
                ),
                (
                    "Use one cell model with native accessibility.",
                    "A color-only update stayed local. Copy matched drag and toolkit selection. Raw offsets can still split a cluster.",
                    "Test a live PTY, bidirectional text, reflow, candidate placement, external assistive clients and speech. Compare partial and full paint.",
                ),
                (
                    "Treat a page as a client, not a command interpreter.",
                    "The actual Gents validator rejected an obsolete field. A replacement Chromium process had no approved row.",
                    "Integrate a cooperative Gents GUI and real page inside the native window. Preserve profile isolation, unsent drafts and exact action targets.",
                ),
                (
                    "Rejoin as a reader, never replay a lost effect.",
                    "A dropped reply spent a read. Asking for current metadata did not repeat it.",
                    "Use authenticated devices and an actual phone. Test real keyboard, radio transitions and interrupted cross-machine transfers.",
                ),
                (
                    "Commit layout intent on release, not on every motion sample.",
                    "An unchanged document identity accumulated history. A native backup preserved it; a JSON rebuild did not.",
                    "Budget long-term history, test disk exhaustion, isolated power loss, upgrades, native permissions and controlled peer replication.",
                ),
            ],
        )
        + '<p><a href="https://github.com/shahzadlone/gentrix/blob/main/PLAN.md#technical-planning-baseline">Engineering direction</a> · <a href="https://github.com/shahzadlone/gentrix/blob/main/research/gui-toolkit.md">Toolkit checklist</a> · <a href="https://github.com/shahzadlone/gentrix/tree/main/lab/desktop/engineering/advance">Sources and measurements</a>. Each chapter contains its own replay notes. The JSON download contains all five receipts.</p>',
    )

    def styled(*args, **kwargs):
        kwargs["css"] += (
            """article,article details,article [data-picker]+div{min-width:0}article pre{max-width:100%;overflow:auto;line-height:1.55;padding:14px;border:1px solid #40574e;border-radius:10px;font-size:13px}article code{overflow-wrap:anywhere}article pre code{overflow-wrap:normal}#roam .gallery{grid-template-columns:repeat(2,minmax(0,1fr));max-width:790px;margin:auto}@media(max-width:600px){#roam .gallery{grid-template-columns:1fr}}"""
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "Integration trials",
        "Integration trials",
        "Give a tool one row. Change the selection, interrupt a guest, lose a reply and kill a coordinator. Which parts of the workspace can still be trusted?",
        chapters,
        data,
        [
            (str(len(data["sdk"]["choices"])), "Installed lenses"),
            (str(len(data["surface"]["clusters"])), "Unicode boundaries"),
            (str(len(data["roam"]["events"])), "Phone requests"),
            (str(data["catalog"]["growth"][-1]["edits"]), "DefraDB split edits"),
        ],
        figure(
            "engineering/advance/surface/selected.png",
            "Native Qt cell inspector · mouse selection, clipboard and QAccessible use the same Ghostty spans.",
        ),
    )
