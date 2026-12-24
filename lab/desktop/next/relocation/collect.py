"""Merge two presenter runs and the independent, scoped offline VM drill."""

import json
import shutil
import sys
from pathlib import Path
from statistics import median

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


def span(values):
    low, high = min(values), max(values)
    return f"{low:,}" if low == high else f"{low:,}–{high:,}"


def collect(out):
    runs = {
        key: json.loads((out / key / "results.json").read_text()) for key in DISPLAYS
    }
    guest = json.loads((out / "guest.json").read_text())
    sources = [run["source"] for run in runs.values()]
    for source in sources:
        assert source["bay"] == guest["bay"]
        assert (
            source["live"]["inspect"] == "capacity"
            and source["live"]["phase_after_checkpoint"] == "running"
        )
        assert source["sample_sha256"] == sources[0]["sample_sha256"]
    rows, killed, kept, tails = [], [], [], []
    for app, label in LABELS.items():
        for key, display in DISPLAYS.items():
            row = runs[key]["clients"][app]
            source = runs[key]["source"]
            events = row["events"]
            assert len(events) == 11 and row["start_intent"] == "enter"
            assert all(item["intent"] == "enter" for item in events[:-1])
            assert row["ancestry_points"] == source["source_points"]
            assert row["repair"]["verified_bytes"] == source["bytes"]
            killed.append(row["killed_at"])
            kept.append(row["restart"]["verified_bytes"])
            tails.append(row["repair"].get("reused_tail_bytes", 0))
            rows.append(
                [
                    label,
                    display,
                    median(item["highlight_ms"] for item in events),
                    row["transfer_path_ms"],
                    row["fork_ms"],
                    row["cold_exec_ms"],
                    row["restart_exec_ms"],
                ]
            )
    sizes = span([src["bytes"] for src in sources])
    points = span([src["source_points"] for src in sources])
    images = []
    for name, caption in [
        (
            "qt-refusal.webp",
            "Qt Quick · XWayland. A damaged staged chunk blocks normal resume. No destination archive was published.",
        ),
        (
            "gpui-recovery.webp",
            "GPUI · XWayland. The new Draft kept its own edit on the next launch. The original Draft still returned the old ledger.",
        ),
    ]:
        shutil.copyfile(out / "gpu" / name, out / name)
        images.append({"file": name, "caption": caption})
    report = {
        "title": "Relocation · a clone and a change of owner",
        "lead": "All five presenters guided a real Bay Draft through receiver loss, repair and cold relaunch on both displays. The original remained usable. A separate KVM handoff behaved differently: the source refused to start even when the receiver had only the first MiB. Recovery depended on the intended owner, not on retrying the old machine.",
        "tables": [
            table(
                "Can the source still run?",
                ["Operation", "Interruption or control", "Observed outcome"],
                [
                    [
                        "Process Draft fork",
                        "Kill the copy process group during a write, then corrupt a previously verified chunk.",
                        "Source checkpoint, ledger and archive still matched immediately after loss and after each clone restarted. The final source command also checked the private home and sample hash.",
                    ],
                    [
                        "VM backup and fork",
                        f"Restore a {guest['backup_bytes']:,} B encrypted backup under a new name. Edit inside the cold clone, stop and reopen.",
                        "The edit persisted there only. Restarting the original returned its staged Git bytes, different working copy, untracked file and private note intact.",
                    ],
                    [
                        "VM move",
                        f"Retire for a pinned owner, deliver only {guest['partial_bytes']:,} of {guest['move_bytes']:,} B and attempt import.",
                        "Incomplete read, no destination registration. Starting the retired source and redirecting the move to another owner were both refused. The earlier backup still verified.",
                    ],
                    [
                        "Who may recover?",
                        "Offer the full move to an empty third registry, then request a normal fork at the right registry.",
                        "Both refused with the same owner-bound error. Reissuing to the original destination succeeded and verified. The intended owner imported the complete original archive.",
                    ],
                    [
                        "Successor",
                        "Check generation, write a successor-only value, replay the handoff and reboot the guest.",
                        f"Generation {guest['generation'][0]} → {guest['generation'][1]}, new VM identity, network off and no binding. Replay refused; the new value survived.",
                    ],
                ],
                "Fork and Move are not interchangeable. Only the independent VM used Bay’s owner-bound move. The Draft had two independent writable copies, not an ownership transfer. The empty registry isolated the wrong-owner test from a name collision.",
            ),
            table(
                "The same interrupted copy in ten windows",
                [
                    "Presenter",
                    "Display",
                    "Row ms",
                    "Copy drill ms",
                    "Fork ms",
                    "Exec ms",
                    "Reopen ms",
                ],
                rows,
                f"Each window returned eleven scripted Enter commands and showed eleven corresponding highlights. Row = median frame send to selected-pixel observation, not physical presentation. Copy drill = low-space attempt through verified replay, including key turns, fault injection and source checks. Fork = confirmation only. Exec and Reopen = separate cold Process commands through exit. One run per pair; these are not toolkit rankings. Encrypted size {sizes} B.",
            ),
            table(
                "What was safe to reuse?",
                ["Test", "Failure", "Discriminating control"],
                [
                    [
                        "Disk versus history limit",
                        "64 MiB tmpfs refused before copying: Bay requires a 256 MiB reserve. A separate 1 KiB checkpoint budget later blocked fork confirmation.",
                        "Normal volume accepted the transfer. Removing the history cap and reviewing again allowed the clone. No host filesystem was filled.",
                    ],
                    [
                        "Lost receiver",
                        f"Pause at 1 MiB, resume at 4 MiB/s and send SIGKILL on the first new write. Staging held {span(killed)} B. Inspection without the original digest was refused.",
                        f"Restart with the pin: {span(kept)} B counted as verified. Inspection copied nothing. Repair later reused {span(tails)} B from the incomplete tail.",
                    ],
                    [
                        "Damaged bytes",
                        "Flip a bit in the first staged chunk. Ordinary resume refused; no published file or clone.",
                        "Explicit repair replaced 1 MiB. Whole ciphertext hash matched the independent pin. Replaying the completed transfer copied zero bytes.",
                    ],
                    [
                        "Right workspace, wrong revision",
                        "An earlier valid backup from the same source and key verified on its own but failed with the handover digest.",
                        "The selected archive passed the same digest check. A key and a workspace ID alone did not identify the reviewed backup.",
                    ],
                    [
                        "Wrong registry",
                        "A fork plan produced on the source was rejected at the target. A source adapter handle at the target returned setup_failed and no bytes.",
                        "Local review succeeded with a fresh UUID and offline shell. A locally inspected handle then returned the expected ledger.",
                    ],
                    [
                        "History versus working files",
                        f"The clone listed all {points} source points. A list alone does not prove that a checkpoint is readable.",
                        "Verified source points individually, extracted the handover point from target ancestry and checked the ledger and sample hash. Verified the clone’s own Beginning separately.",
                    ],
                ],
                "Bay performed the encrypted copy, inspection, repair, review and fork. The controller injected the faults and checked the receipts. A readonly mount presented the carrier and a separate key to an isolated receiver; neither was sent through the viewport.",
            ),
            table(
                "What can be read before Stop?",
                ["Runtime", "While running", "After stopping"],
                [
                    [
                        "Process Draft",
                        "Adapter inspect and previously bound download returned capacity, no payload. CLI exec and export returned busy. A manual checkpoint succeeded while status remained running; extracting it returned busy.",
                        "The same download returned the Draft ledger. The saved point verified and extracted with identical samples. Full export succeeded.",
                    ],
                    [
                        "Independent VM",
                        "A second CLI exec read the guest’s dirty file while runtime status was running. Full export required Stop.",
                        "Cold backup and restore preserved both Git index and working tree, plus files outside Git and in the private home.",
                    ],
                ],
                "Live command access is not live migration. No terminal, process memory, network session or active account was transferred. The Draft test concerns a running copy, not Bay’s Live Mode for editing a host directory.",
            ),
            table(
                "Separate KVM drill · native launches",
                ["Guest", "Import ms", "First exec ms", "Restart ms"],
                [
                    [
                        "Original",
                        "Enrolled",
                        guest["source_exec_ms"],
                        guest["source_restart_ms"],
                    ],
                    [
                        "Backup fork",
                        guest["clone_import_ms"],
                        guest["clone_exec_ms"],
                        guest["clone_restart_ms"],
                    ],
                    [
                        "Successor",
                        guest["import_ms"],
                        guest["handoff_exec_ms"],
                        guest["handoff_restart_ms"],
                    ],
                ],
                f"One 384 MiB offline shell guest at a time. Exec and restart measure a cold command through its reply, excluding the subsequent Stop. Commands differed. The source move command took {guest['retire_ms']} ms. No desktop client controlled these VMs.",
            ),
        ],
        "images": images,
        "limits": [
            "One Linux host, separate private homes, registries and owners. The transfer receiver used separate mount, PID and network namespaces. Trusted Bay controllers shared the host UID, kernel and storage. The VM drill used local archives, not a network or a second physical computer.",
            "Two private displays, one synthetic source per display and a fresh target per presenter. The shared controller drove Bay and scripted the approvals. The five clients rendered bounded status rows and returned commands, not native migration or key-management interfaces.",
            "Receiver death was real. VM delivery loss was a deliberately shortened archive, not a killed hypervisor or interrupted disk install. No evidence for a host outage, independent backup survival, distributed fencing, key exchange, WAN throughput or split-brain recovery. Do not restart a retired registration.",
            "Requires a trusted Rust Bay binary, its paired shell image and MSB, KVM, a user systemd scope, delegated Process cgroups, bubblewrap and an isolated Weston socket. The VM launcher checks host reserves and runs in a 6 GiB scope with swap disabled. Stage the selection tools, Electron and lavapipe first.",
        ],
        "commands": "source lab/desktop/next/selection/build.sh\nbash lab/desktop/next/relocation/run.sh NEW_OUTPUT_DIR",
    }
    runs["guest"] = guest
    for name, value in (("results", runs), ("report", report)):
        (out / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
