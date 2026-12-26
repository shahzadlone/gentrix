"""Separate the loss of a window, access service, process owner and physical machine."""

from statistics import median
import json
from .report import (
    ARMS,
    ROOT,
    ROUTES,
    IMAGE,
    read,
    page,
    cards,
    panels,
    details,
    tabs,
    p95,
)
from .catalog import report as store
from .runtime import report as owner
from .terminals import report as vt

LAUNCH = """# Continue after building the keeper and hosts. Choose any client key:
# egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk quick.
# $B is the hosts/build.sh output; $K the absolute keeper executable.
# Use a throwaway project. Real commands run under your account. NOT isolation.
set -eu; umask 077
project=$(mktemp -d); session=$(mktemp -d)
run() { python3 -B lab/desktop/engineering/workspace/launch.py \\
    --build "$B" --keeper "$K" --client "$client" --session "$session" "$@"; }
client=quick
run --project "$project"
# Type echo ridge and press Return. Type a draft. Park with F8. Click Leave desktop.
client=gtk
run --reduced-motion
# F9 restores the draft. Use Backspace rather than submitting it. Leave desktop.
run --end-sessions
# Type end ONLY to end this pair. Anything else cancels. The epoch stays retired.
# To inspect another project, create a different private session directory."""

BOOT = """# Linux x86-64. No host disk or network passed through. Guest PID 1 only.
# QEMU 11.1.4, /dev/kvm, SeaBIOS, static BusyBox, cpio, e2fsprogs, bash,
# sqlite3 CLI and glibc. Supply GUEST_KERNEL if not using the local boot kernel.
# Requires built-in virtio-pci, virtio-blk, devtmpfs, devpts, ext4, UART, initrd.
# QEMU_FIRMWARE can point to a privately extracted usr/share/qemu.
# Use a nonexistent output directory on a filesystem with O_DIRECT support.
bash lab/desktop/engineering/reboot/run.sh "$K" "$R/fresh-boot"
# Watch for JOBS, COMMIT, CUT, RECONCILED and SAFE, in order.
# Do not run the guest init script on the host. Never use an existing disk image."""


def cold(data, table, bullets, caution):
    options = [
        (
            "Desktop dies",
            "Keep the same owner",
            "Two terminal processes and their unsent input remain with the keeper. Reopening the saved layout does not run the command again.",
        ),
        (
            "Half parked",
            "Keep both parked",
            "One shell had already revoked input before the controller failed. Reconcile both sides first. Only explicit recovery reopens input.",
        ),
        (
            "Admission dies",
            "Reopen the door",
            "Replace the failed admission process against the original epoch. Check the job and output independently. The keeper did not restart.",
        ),
        (
            "Keeper dies",
            "Report unknown",
            "The PTY owner died. Do not infer completion or launch another job. Show history, verify effects and require an explicit fresh start.",
        ),
        (
            "Machine restarts",
            "Restore the view, not a running job",
            "Reopen the committed split and pane identifiers. Old endpoints cannot resurrect processes. Never submit the previous command to an empty prompt.",
        ),
    ]
    return (
        panels(
            "fault",
            [
                (name, cards([("Recovery rule", title, text, i >= 3)]))
                for i, (name, title, text) in enumerate(options)
            ],
        )
        + table(
            ["First kernel", "ms from start", "Second kernel", "ms from start"],
            [
                [a[0], a[1], b[0], b[1]]
                for a, b in zip(
                    data["before"], [*data["after"], ["—", "—"]], strict=True
                )
            ],
        )
        + bullets(
            [
                "Start 15 Bash shells under the actual Rust owner. Each records a unique effect, prints its own receipt and becomes a long-running foreground sleep. Park eight and leave seven attached to the service. Flush the effects before the database trial.",
                "Commit 15 saved views to SQLite WAL with FULL synchronization and automatic checkpointing off. In the next transaction zero every split and spill 8 MiB of blobs through a four-page cache. On the serial CUT marker, kill QEMU without guest shutdown or rollback.",
                "Boot a second kernel from the same new 128 MiB ext4 image. Require integrity_check = ok, zero blob rows, all original view identities and ratios, 15 distinct receipts, no attachment or daemon recovery against the old epoch. RECONCILED marks this boundary.",
                "Only then request a new owner. All 15 old-epoch sends must fail and all fresh prompts must be empty of replayed commands. Require no extra receipt, unmount the guest disk and emit SAFE. The read-only screen in this report is rendered later from these records.",
                f"{data['qemu']} · Linux {data['kernel']} · SQLite {data['sqlite']} · KVM, 2 vCPUs, 640 MiB RAM, raw virtio block with cache=none, no networking or host shares.",
            ]
        )
        + caution(
            "The host and its storage remained powered. This is a virtual power cut, not a power-loss certification for a disk or firmware. It covers one controlled crash boundary and a subset of the catalog, not a reboot test of DefraDB.rs.",
            "The guest kept 15 representative views, not 15 desktop programs. Every presenter later checked its saved geometry independently. No model process, browser profile or remote credential was restored.",
        )
        + details("Replay the abrupt reboot", BOOT)
    )


def projections(data, table, figure, bullets):
    cuts = data["cuts"]
    index = {}
    for app, engine, label, marked in cuts:
        index.setdefault(app, []).append((engine, label, marked))

    def results(arms):
        lines = []
        for name, label in ARMS.items():
            record = arms[name]["history"]
            samples = record["cuts"]
            values = [
                [s[0] for s, cut in zip(samples, cuts, strict=True) if cut[1] == e]
                for e in ("Ghostty", "Alacritty", "WezTerm")
            ]
            lines.append(
                [
                    label,
                    f"{record['sqlite'][0]:.1f} / {record['defra'][0]:.1f}",
                    *[f"{median(v):.1f} / {p95(v):.1f}" for v in values],
                    f"{max(s[1] for s in samples):.4f}",
                    max(s[2] for s in samples),
                ]
            )
        return table(
            [
                "Client",
                "SQLite / Defra",
                "Ghostty",
                "Alacritty",
                "WezTerm",
                "Worst MAE",
                "Outliers",
            ],
            lines,
            True,
        )

    return (
        figure(
            IMAGE + "layout.webp",
            "A Qt Widgets readback after both stores and the virtual machine agreed on view identity. No shell was restarted by displaying it.",
        )
        + tabs("cut", [(title, results(data[key])) for key, title in ROUTES.items()])
        + bullets(
            [
                "Left pair: milliseconds to the first SQLite projection including startup, then a warm DefraDB.rs projection. These are not database latency comparisons. Check their content regions for exact equality and match both pane IDs and split to the reboot evidence before advancing.",
                "Next three columns: p50 / p95 milliseconds from send to observing a distinct marker. Different text from each emulator is drawn ahead of time. This is presentation latency, not engine execution. Quick uses the Qt view identity for a separate presenter run.",
                "Every frame requires mean channel error ≤ 1/255 over the full screen. Independently allow at most 100 channel samples differing by more than eight levels in the pane region. A visible token alone does not qualify. Correct delivery does not validate glyph shaping or prove the underlying emulators agree.",
            ]
        )
        + table(
            ["Source", "Views per engine", "Anchor checks per engine", "Stages"],
            [
                [
                    name,
                    len(v) // 3,
                    sum(x[2] for x in v) // 3,
                    " → ".join(x[1] for x in v if x[0] == "Ghostty"),
                ]
                for name, v in index.items()
            ],
        )
        + details(
            "Replay the 96 projected frames after the two catalogs",
            """# Run the workspace replay first to prepare B, R and the private views.json equivalent.
D=lab/desktop
LIVE_PATH=gpu bash "$D/composition/live/run.sh" "$B" "$R/readbacks" --exchange "$R/terminal-views.json"
# Repeat on xvfb with a fresh output directory. Never publish the private corpus.""",
        )
    )


def relay(data, table, bullets):
    def route(records):
        entries = {(r["from"], r["to"]): r for r in records[1:]}
        assert len(entries) == len(ARMS) ** 2 == len(records) - 1
        assert records[0]["from"] is None
        assert all(
            a["to"] == b["from"] and a["job"] <= b["job"]
            for a, b in zip(records, records[1:])
        )
        choices = []
        for source, label in ARMS.items():
            rows = []
            for target, destination in ARMS.items():
                entry = entries[source, target]
                rows.append(
                    [destination, entry["open_ms"], entry["recover_ms"], entry["job"]]
                )
            choices.append(
                (
                    label,
                    table(
                        ["Reopen with", "Open ms", "Recover ms", "Job counter"],
                        rows,
                        True,
                    ),
                )
            )
        return panels("source-" + records[0]["to"], choices)

    return (
        tabs("relay", [(label, route(data[k])) for k, label in ROUTES.items()])
        + bullets(
            [
                "Select the outgoing client. Each row is a different incoming desktop, including the same client. Each pair ran once on each seat. A single walk visits all 256 directed pairs per display, with the software order reversed. The job counter follows that walk, not table order.",
                "Leave a command unsent with the caret before its last three letters. Park both shells. On every launch verify the keeper epoch, Inbox, Iris, divider and swapped slots. Attempt a denied x, recover both PTYs, compare the prompt pixels, then replace one letter at the original insertion point. Check the other shell’s foreground counter before parking again. End the keeper only after the walk.",
                "Open stops at a nonblank window. Recover starts before the denied key and includes F9, processing and pixel verification. These are one-off integration checks on two local displays, not live process migration or independent startup rankings.",
            ]
        )
        + details(
            "Reproduce both walks",
            """# Same Linux sandbox environment, B, K, R and D as the workspace trial.
LIVE_PATH=gpu bash "$D/composition/live/run.sh" "$B" "$R/relayA" --relay "$K"
LIVE_PATH=xvfb bash "$D/composition/live/run.sh" "$B" "$R/relayB" --relay "$K"
# Each result has the first launch and 256 subsequent handoffs. Do not publish private logs.""",
        )
    )


def network(data, table, bullets):
    steps = [
        "Isolated writes",
        "Connect and replay",
        "Decide on one node",
        "Reconnect and replay",
        "Cold, no network",
    ]
    rows = []
    for label, step in zip(steps, data.values(), strict=True):
        a, b = step["nodes"]
        assert all(len({e["hash"] for e in node}) == 1 for node in (a, b))
        rows.append(
            [
                label,
                "Cable" if step["connected"] else "No NIC",
                f"{a[0]['intents']} / {b[0]['intents']}",
                f"{a[0]['conflicts']} / {b[0]['conflicts']}",
                "Equal" if a[0]["hash"] == b[0]["hash"] else "Different",
            ]
        )
    return (
        table(
            ["Boot pair", "Link", "Intents A / B", "Conflicts A / B", "Log contents"],
            rows,
        )
        + bullets(
            [
                "Ten KVM boots on one physical computer. Each guest has its own kernel, ext4 disk and both engines. No shared filesystem or host network. When present, the cable is a pair of virtio NICs linked only to each other. Each phase ends with clean unmounts. The separate power-cut experiment tests abrupt interruption.",
                "Four proposals per workspace: two independent edits and competing 30% and 70% splits. After exchange the complete logs match, but all 15 conflicts still require a decision. Remove both NICs. Record 55% on A with both parent IDs. B must still show the conflict until reconnection.",
                "SQL uses the application’s direct TCP copy and deduplication; Defra uses native peer sync. The separate control link exchanges addresses, document IDs, barriers and digests, not rows. Deliver twice, then reboot without NICs. Both databases on both machines must retain exactly 75 intents and the same resolved views. Defra’s separate mutable scalar is checked for agreement, not used as a vote.",
                "The initial minimal image lacked the resolver file needed by the native peer transport even for IP addresses. A loopback-only resolver configuration sufficed. No external DNS, discovery, WAN throughput, remote authentication or long physical partition is established here.",
            ]
        )
        + details(
            "Replay with disposable disks",
            """# Start at the repository root with the reboot prerequisites and matching kernel modules.
# Requires Python 3.14, zstd, rsync, modprobe, a static BusyBox with insmod and ip.
bash lab/storage/fetch.sh "$R/kit"
bash lab/desktop/engineering/network/run.sh "$R/kit" "$R/replicas"
# Retain results.json, not the disks, boot images, addresses or raw guest logs.""",
        )
    )


def foundations(document, table, figure, bullets, caution):
    data = {
        key: read(key)
        for key in ("runtime", "catalog", "terminals", "reboot", "network")
    }
    data["relay"] = json.loads((ROOT / "workspace/relay.json").read_text())
    workspace = read("workspace")
    data["cuts"] = workspace["cuts"]
    for route in ROUTES:
        data[route] = {
            k: {"history": v["history"], "attach": v["attach"]}
            for k, v in workspace[route].items()
        }
    stores = data["catalog"]
    assert stores["restored_views"]["sqlite"] == stores["restored_views"]["defra"]
    native = [stores[name]["restore"]["native"] for name in ("sqlite", "defra")]
    assert native[0]["rows"] == native[1]["rows"] == 14796

    def attach(rows):
        return table(
            [
                "Desktop",
                "Open",
                "Rejoin parked",
                "Reject x + recover",
                "Return after shell exit",
            ],
            [
                [
                    label,
                    *rows[name]["attach"]["open_ms"],
                    rows[name]["attach"]["return_ms"],
                    "Other draft intact",
                ]
                for name, label in ARMS.items()
            ],
            True,
        )

    chapters = {
        "run": (
            "Try the build",
            "Leave a draft behind",
            "Start two real shells on Linux. Drag the seam or a pane header. Leave the desktop and open the same session with a different client. Ending both shells requires a separate, confirmed action.",
            details("Run the engineering client on X11", LAUNCH)
            + bullets(
                [
                    "Use the keeper build commands in the Runtime chapter and hosts/build.sh from the workspace workbook. The default client here is a convenient control, not a framework decision. A full installation kit is not required to build one adapter: pass its key after the output directory.",
                    "A single controller locks the private session folder. The compact SQLite row remembers the owner epoch, project, theme, Inbox, slots, width, active pane and park state. On reconnect the PTY owner still decides what can be written. The large catalog comparison is separate.",
                    "Desktop launch is an X11, fixed-size, two-shell engineering client. It accepts a subset of terminal keys; use the CLI attachment for raw input and job control. The interactive shell is not a sandbox. Guest demos run only on private displays. Neither model calls nor production timed expiry are part of this launch.",
                ]
            )
            + tabs(
                "open", [(title, attach(data[key])) for key, title in ROUTES.items()]
            )
            + "<p>One trial per row and seat, milliseconds. Open a real desktop, reject a second controller, run echo, leave an unsent draft, drag both the divider and a pane, select Iris and Inbox. Kill the controller. Park one of two PTYs directly. Relaunch with reduced motion and require both parked. Reject x and recover. Immediately follow eight alternating clicks with letters, check both prompts, undo each draft edit and exit one shell. Park and recover the survivor, leave normally, cancel termination, confirm it and reject a stale launch. The recovery interval includes deliberate key spacing, not startup.</p>",
        ),
        "handoff": (
            "Handoffs",
            "Replace the desktop without replacing the job",
            "One keeper per seat. Two shells per keeper. Every possible pair of presenters, including Qt Quick as a separate control.",
            relay(data["relay"], table, bullets),
        ),
        "fault": (
            "Faults",
            "What survived the power cut?",
            "A saved layout, an available terminal and a completed command are three different facts. Choose the failure you want to inspect.",
            cold(data["reboot"], table, bullets, caution),
        ),
        "runtime": (
            "Runtime",
            "Who owns a shell?",
            "Compare the same PTY workloads with one combined service and with replaceable admission in front of an independent keeper.",
            owner.section(data["runtime"], table, bullets, details),
        ),
        "terminal": (
            "Terminal engines",
            "Keep the grid with the session",
            "Compare ingestion, state, selection boundaries, graphics and interrupted sessions. Real programs run locally without model credentials.",
            vt.section(data["terminals"], table, bullets, details),
        ),
        "storage": (
            "Storage",
            "Two catalogs, one recovery contract",
            f"The optimized native restore took {native[0]['restore_ms']:.2f} ms on SQLite and {native[1]['restore_ms'] / 1000:.2f} s on DefraDB.rs. Those are full-store restore paths, not the cost of opening a tab.",
            store.section(stores, table, bullets, details),
        ),
        "network": (
            "Two machines",
            "Agreement is not permission",
            "What happens if we disconnect the machines after they receive both edits, resolve on only one, then reconnect? Both stores face the same decisions.",
            network(data["network"], table, bullets),
        ),
        "readbacks": (
            "Readbacks",
            "Did the client actually show the result?",
            "Send both recovered views and the three sets of real application rows to every desktop. These checks cross the process boundary; they do not rerun the parser for each toolkit.",
            projections(data, table, figure, bullets),
        ),
    }
    return page(
        document,
        "Session engineering",
        "After the window closes",
        "The Rust keeper owns the terminal. The window can disappear. Test when to reconnect, when to restore a view and when to stop rather than risk executing something twice.",
        chapters,
        data,
        [
            ("30", "PTYs per runtime architecture"),
            ("3", "Terminal emulators"),
            ("14,796", "Catalog records"),
            ("3,072", "History readbacks"),
        ],
        figure(
            IMAGE + "editor.webp",
            "Neovim · alternate screen after editing, read back from Qt Widgets",
        ),
    )
