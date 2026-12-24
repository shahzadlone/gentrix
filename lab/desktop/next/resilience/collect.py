"""Collect the two private displays without publishing profiles, drafts or process IDs."""

import json
import shutil
import sys
from pathlib import Path

LABELS = {
    "electron": "Electron",
    "gpui": "GPUI",
    "gtk": "GTK 4",
    "qt": "Qt Quick",
    "rune": "Rune",
}
DISPLAYS = {"gpu": "XWayland", "xvfb": "Xvfb"}


def table(title, columns, rows, caption):
    return {"title": title, "columns": columns, "rows": rows, "caption": caption}


def answer(value):
    return "Yes" if value else "No"


def outcome(value):
    return "Saved copy" if value == "committed only" else "Blocked"


def collect(root):
    runs, drafts, renderers, repairs, sessions, images = [], [], [], [], [], []
    for client, label in LABELS.items():
        for backend, display in DISPLAYS.items():
            row = json.loads((root / backend / client / "record.json").read_bytes())
            assert (row["client"], row["backend"]) == (client, backend)
            assert len(row["focus"]) == 7 and row["revoked_after_loss"]
            assert {row["journal"], row["established_journal"]} <= {
                "profile changed",
                "committed only",
            }
            repair = json.loads(
                (root / f"repair-{backend}" / client / "record.json").read_bytes()
            )
            assert (repair["client"], repair["backend"]) == (client, backend)
            assert not repair["cleanup"]["end"]["remaining"]
            row["repair"] = repair
            repairs.append(
                [
                    label,
                    display,
                    answer(repair["renderer"]["work_reply"]),
                    answer(repair["after_park_pixels"]),
                    answer(repair["after_park_reply"]),
                    answer(repair["work_edited"]),
                    answer(repair["review_restored"]),
                    answer(repair["same_owner"]),
                ]
            )
            runs.append(row)
            drafts.append(
                [
                    label,
                    display,
                    " / ".join(
                        str(len(row[k]))
                        for k in ("profiles", "clean_profiles", "established_profiles")
                    ),
                    len(row["forms"]) + row["established_forms"],
                    outcome(row["journal"]),
                    outcome(row["established_journal"]),
                    answer(row["owner_journal"]),
                ]
            )
            loss = row["renderer"]
            renderers.append(
                [
                    label,
                    display,
                    " / ".join(
                        str(v[0]) for v in (loss["work_cpu_ms"], loss["review_cpu_ms"])
                    ),
                    answer(loss["work_header"]),
                    answer(loss["same_field_pixels"]),
                    answer(loss["replacement_ready"]),
                    answer(loss["work_reply"]),
                    answer(loss["review_edited"] and loss["vim_edited"]),
                ]
            )
            cleanup = list(row["cleanup"].values())
            assert all(not stage["remaining"] for stage in cleanup)
            sessions.append(
                [
                    label,
                    display,
                    row["reopen_ms"],
                    row["verified_ms"],
                    row["pty_drafts"],
                    row["cold_pty_drafts"],
                    answer(row["swap_recovered"]),
                    sum(stage["adopted"] for stage in cleanup),
                    sum(stage["forced"] for stage in cleanup),
                ]
            )
    n = len(runs)
    stale = sum(
        row["renderer"]["same_field_pixels"] and not row["renderer"]["work_reply"]
        for row in runs
    )
    survivors = sum(row["surviving_writer"] for row in runs)
    revoked = sum(row["revoked_after_loss"] for row in runs)
    automatic = sum(len(row["forms"]) + row["established_forms"] for row in runs)
    live = sum(row["pty_drafts"] for row in runs)
    cold = sum(row["cold_pty_drafts"] for row in runs)
    copies = sum(
        row[key] == "committed only"
        for row in runs
        for key in ("journal", "established_journal")
    )
    for client, shot, caption in [
        (
            "electron",
            "renderer",
            "The Work renderer is dead. Review is still the original live page. The Vim buffer below has already survived two desktop kills.",
        ),
        (
            "gpui",
            "approval",
            "A separate lab recovery window asks before Vim reads its swap file. The highlighted command runs only after Enter.",
        ),
        (
            "gtk",
            "renderer",
            "After killing the Work process. The pixels alone cannot tell you whether typing is safe; Check note probes the page.",
        ),
        (
            "qt",
            "restored",
            "An explicit restore returned north ridge, not the interrupted edit at dusk. Review had no permission to keep a copy.",
        ),
        (
            "rune",
            "vim",
            "Fresh PTYs, original file unchanged. Vim recovered high pass from swap, then accepted open in the recovered buffer.",
        ),
    ]:
        name = f"{client}-{shot}.webp"
        shutil.copyfile(root / "gpu" / client / f"{shot}.webp", root / name)
        images.append(
            {"file": name, "caption": f"{LABELS[client]} · XWayland. {caption}"}
        )
    report = {
        "title": "After a crash, what can you safely reopen?",
        "lead": f"Killing the desktop left {live}/{n * 2} terminal drafts with the running PTY owner. Killing that owner left {cold}/{n * 2} in fresh sessions. Across two desktop kills per desk, {automatic}/{n * 4} browser fields came back on their own. An opt-in site journal restored {copies}/{n * 2} approved copies and refused the rest.",
        "tables": [
            table(
                "Same profile, different document",
                [
                    "Client",
                    "Display",
                    "Profile IDs",
                    "Auto / 4",
                    "First kill",
                    "Later kill",
                    "New owner",
                ],
                drafts,
                "Each row uses a fresh home. Profile IDs count matching localStorage tokens and role markers out of two after the first SIGKILL, a clean exit, then another SIGKILL. Auto counts form values across the two crashes, before any restore. The next columns show explicit Work restores. The last tests the approved copy again after renderer and detached owner loss. A fresh token is not authorized just because the URL looks the same. The clean exit separates first-use profiles from established ones; it does not isolate a specific storage flush policy.",
            ),
            table(
                "What the recovery button allows",
                ["Challenge", "Observed result"],
                [
                    [
                        "No permission",
                        "Type both notes. No journal exists. Only Work gets a Keep copy click; Review and the terminal prompt do not enter the record.",
                    ],
                    [
                        "Interrupted write",
                        "Commit north ridge. Append at dusk and request another copy. SIGKILL the writer after syncing the staging file and before rename. Reopen from disk, discard the uncommitted file and check the original record.",
                    ],
                    [
                        "Wrong destination",
                        "First authorize only the dead document, then try the live Review profile. Both requests fail without changing either field. A changed Work token also stops here.",
                    ],
                    [
                        "Stale or busy",
                        "With matching identity, switch revision 8 to 9, then return to 8 but type x. Restoration must refuse each request and leave the current field untouched.",
                    ],
                    [
                        "Exact destination",
                        "Clear the local edit, then click Restore in the approved new page. Check the complete Work value and empty Review. The uncommitted suffix never returns.",
                    ],
                ],
                "A cooperative loopback page and a private, per-workspace journal, not browser-wide form capture. Scope is origin, random profile token, route, field and revision, with a separate list of current document IDs. The fixture records synthetic field events in memory for checks. Only the explicit copy is journaled in a mode-0600 file. This is not authentication or a secrets vault.",
            ),
            table(
                "Can a dead page still look live?",
                [
                    "Client",
                    "Display",
                    "CPU ms",
                    "Headers",
                    "Same pixels",
                    "New page",
                    "Reply",
                    "Peers live",
                ],
                renderers,
                f"Pulse Work and Review separately for 400 ms. CPU shows the busiest candidate in each pulse; require two distinct process IDs and a clear lead over the runner-up. Kill only Work using a pinned Linux process descriptor. After 650 ms sample the two header colors and compare the Work input crop byte for byte. Click Check note and listen for another 650 ms for a new document or reply. {stale}/{n} fields kept their pixels without replying. Peers live requires another edit to both the original Review document and Vim.",
            ),
            table(
                "Does hiding and showing the page repair it?",
                [
                    "Client",
                    "Display",
                    "Reply",
                    "Old pixels",
                    "Reply after Park",
                    "New Work",
                    "Review copy",
                    "Same PTYs",
                ],
                repairs,
                "An independent renderer kill in a fresh workspace. Probe Work before and after Park → return, comparing its field to the pre-crash crop. Then click Keep copy in the surviving Review page, replace just the desktop and check both new pages are empty. New Work requires a real edit. Review copy requires explicit restore of the exact sibling edit. Same PTYs requires matched shell and foreground IDs and another edit in the live Vim buffer. No owner restart in this control.",
            ),
            table(
                "A writer outlives its window",
                ["Transition", "Evidence"],
                [
                    [
                        "Take input",
                        f"In {n} runs Enter in Focus acquired Vim. X from the source reached the relay but was refused. V from Focus reached Vim.",
                    ],
                    [
                        "Kill the holder",
                        "Hold the next real V before forwarding. SIGKILL Focus without release. A from the desktop worked; delivering the delayed V under a replacement grant failed.",
                    ],
                    [
                        "Kill the source",
                        f"{survivors}/{n} surviving Focus windows could still type into Vim after the desktop died. The relay follows the holder, not the source. Another pending V failed after killing the holder.",
                    ],
                    [
                        "Explicit withdrawal",
                        f"On the second desktop kill the supervisor withdrew the grant before dispatch. {revoked}/{n} rejected both a queued V and a new V from the still-running holder.",
                    ],
                ],
                "These are lab relay policies, not toolkit features. The test holds commands at a known dispatch boundary; it does not cover every concurrent delivery race. Loss of the desktop must have an explicit policy distinct from loss of the current writer.",
            ),
            table(
                "Live owner, lost owner, editor recovery",
                [
                    "Client",
                    "Display",
                    "Headers ms",
                    "Verified ms",
                    "Live / 2",
                    "Cold / 2",
                    "Swap",
                    "Adopted",
                    "Forced",
                ],
                sessions,
                "First relaunch: elapsed from attach to visible browser headers, then to checked pages and a new Vim edit. Live requires the original shell and foreground IDs, an unsaved Vim line and an unsent Codex prompt. Detach the desktop, SIGKILL the Rust owner and start fresh PTYs on the same files. Cold counts unsaved states found without recovery. Then enable Vim swap, preserve another unsaved edit, lose the owner again, approve recovery with Enter and edit the restored buffer without modifying the file. Adopted counts direct children seen by a Linux subreaper across cleanup stages, including zombies. Forced counts extra kills after a one-second grace period. Final waitpid found no children in every run.",
            ),
        ],
        "images": images,
        "limits": [
            "One full journey and a separate renderer control per client and display. Private XWayland and Xvfb ran concurrently, in opposite orders. Short timings include polling and test input; they are not performance rankings.",
            "GTK reported no accessibility bus in this isolated setup. Electron logged a GLib assertion on presenter exit and Qt logged graphics warnings. This study checks recovery, not accessibility or clean diagnostics.",
            "Desktop loss targets the launched process, including the Bubblewrap wrapper for staged GTK. GPUI and Rune use the shared CEF host. A surviving sidecar may shut down differently from an embedded engine. Renderer loss is a separate process kill.",
            "These are isolated fixtures on one machine. No host reboot, power loss, model request, real account, remote session or user file. The Python relay and local site stay up. Writer restart reads a new journal object from disk; no terminal transcript is replayed.",
            "The original Vim fixture disables swap. The positive control opts into swap and explicitly preserves an edit. Recovery information comes from the harness and known fixture state, not generic detection of dirty terminal programs. Native application behavior may differ.",
        ],
        "commands": "source lab/desktop/next/selection/build.sh\nbash lab/desktop/next/resilience/run.sh NEW_OUTPUT_DIR",
    }
    for name, value in [("results", runs), ("report", report)]:
        (root / f"{name}.json").write_text(
            json.dumps(value, indent=2, ensure_ascii=False) + "\n"
        )


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
