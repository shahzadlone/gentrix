"""Offline comparison of projected labels and one shared accessible editor."""

from base64 import b64encode
from pathlib import Path

from matrix.report import NAMES

HERE = Path(__file__).resolve().parent
STATES = (
    "open",
    "select",
    "replace",
    "caret",
    "assist",
    "assisted_edit",
    "paste",
    "route",
    "backward",
    "resize",
    "restore",
    "restored_replace",
    "sibling",
    "right_edit",
)


def hit(row):
    control = row["hit"]
    if (
        control["stage"] != "complete"
        or control["baseline"] != [0, 0]
        or not control["projection"]
    ):
        return False
    return all(
        item["inside"]
        and item["caret"]["ok"]
        and item["typed"]["ok"]
        and item["accepted"] == "accepted"
        and min(item["selected"]) > 0
        and item["after_click"] == [item["selected"][0], 0]
        and item["withdrawn"] == [0, 0]
        for item in (control["left"], control["right"])
    )


def guarded(row):
    guards = row["guards"]
    return (
        all(
            guards[key] == value
            for key, value in {
                "blur": "focus",
                "parked": "closed",
                "dead_at": "ServiceUnknown",
                "reopen": "stale",
                "wrong_pane": "recipient",
                "old_pane": "stale",
                "password": "closed",
                "wire": "wire",
            }.items()
        )
        and all(
            guards[key]
            for key in (
                "unchanged",
                "preserved",
                "park_focus",
                "dismissed",
                "separate",
                "targets",
                "quiet",
                "intentional",
            )
        )
        and not row["covered"]["matches"]
        and not row["park"]["matches"]
    )


def masked(row):
    sample = row["password"]
    return (
        sample["role"] == "password-text"
        and sample["entered"]
        and sample["copy_blocked"]
        and sample["mask_only"]
        and not sample["plaintext"]
        and sample["offsets"] == "masked"
    )


def metric(data, name):
    row = data[name]
    passed = sum(row.get("states", {}).get(k, {}).get("ok", False) for k in STATES)
    gap = (
        row["stage"] != "complete"
        or passed != len(STATES)
        or not all(v is True for v in row["assist"].values())
        or not all(row["entry"][key] for key in ("focused", "editable", "writer"))
        or not hit(row)
        or not guarded(row)
        or not masked(row)
    )
    return f"{passed}/{len(STATES)}", "Shared GTK field · keyboard and AT-SPI", gap


def label(snapshot):
    return " + ".join(item["role"] for item in snapshot["matches"]) or "not found"


def section(data, table, bullets, details):
    assert data.keys() == NAMES.keys()
    rows = []
    labels = writers = editable = passed = pointer = privacy = 0
    changed = []
    for key, name in NAMES.items():
        row = data[key]
        if row["stage"] != "complete":
            rows.append([name, row["stage"], row["failure"], "—", "—", "—", "—", "—"])
            continue
        labels += bool(row["label"]["matches"])
        writers += any(item["writer"] for item in row["label"]["matches"])
        editable += all(row["entry"][key] for key in ("focused", "editable", "writer"))
        states, _, gap = metric(data, key)
        passed += not gap
        pointer += hit(row)
        privacy += masked(row)
        if any(row["changed_grids"]):
            changed.append(name)
        rows.append(
            [
                name + (" *" if row.get("prelaunch") else ""),
                label(row["label"]),
                label(row["return_label"]),
                states,
                "both" if hit(row) else "miss",
                "held" if guarded(row) else "miss",
                f"{row['pty_writes']} / {int(row['guards']['intentional'])}",
                f"{row['password']['text_length']} masks" if masked(row) else "check",
            ]
        )
    photo = b64encode((HERE / "selected.webp").read_bytes()).decode("ascii")
    return (
        f"<p><strong>{passed}/{len(data)} completed the edit and controls.</strong> The initial draft was discoverable by name or text in {labels} hosts, writable through AT-SPI in {writers}. A focused, editable writer appeared in {editable} with a shared GTK 3 entry. This is one adapter over 15 live workspaces, not 15 native editing implementations.</p>"
        + table(
            [
                "Release host",
                "Label · open",
                "Label · back",
                "Edit states",
                "AT click",
                "Routing",
                "PTY · during / Vim",
                "Password",
            ],
            rows,
        )
        + f'<figure><img loading="lazy" width="1344" height="900" style="max-width:100%;height:auto" alt="Shared Ridgeline reply editor with trail4r selected beside Review and above Vim" src="data:image/webp;base64,{photo}"><figcaption>Qt Widgets host, GTK entry. Backward selection after moving the divider; Review retains its own draft.</figcaption></figure>'
        + bullets(
            [
                "Projection control: type maple and bay through the actual clients. The left label region changed on all 15. Search the desktop registry for maple, then trail4r on return. ‘Not found’ means no match at sampling, not proof that the toolkit lacks accessibility. A changed crop is not a glyph check.",
                "On edit, blank the covered wire label, put a workspace-owned undecorated window over that pane and focus it on private X11. No foreign window adoption. Map one entry per lease, not a field in each client tree. Save text and both selection endpoints at checkpoints, not on every keystroke. No offscreen Gents page, submission or remote account.",
                "Each state checks the GTK snapshot and AT-SPI Text against the expected string, character count, caret and selection. Shift+Left and y replace the last letter; an external EditableText writer sets riverbend, moves to 5 and selects 5–9. A real s must produce rivers. Ctrl+A and Ctrl+V paste decomposed Latin, Hebrew, Chinese and a non-BMP clef (21 code points). Keypad Up, End, 4 and r stay in text mode.",
                "Keep a backward selection (anchor 23, caret 16) through a 560→688 px split. F8 checkpoints and removes the field. Type z while parked, recover via host F8, recreate the selection and replace it with hi. Escape dismisses; then switch through the host to the 432 px sibling and overwrite bay with shore.",
                f"Independent pointer pass: {pointer}/{len(data)} hit both panes. Query AT-SPI screen extents of character 1, click one-quarter into that box with XTEST and type x. Require caret 1 then 2, mxaple and bxay. Count exact border and selection colors on the X root: both while selected, border only after editing, neither after removal. This checks visibility, not every pixel.",
                "Reject a snapshot with focus on the host, a parked write, the old AT object, the previous generation on return and in the sibling, a current generation carrying the wrong pane and a tab that could split the wire. No old label token after replacement or parked draft suffix in the tree. These are routing checks, not authentication or erasure of prior observations.",
                "PTY columns count broker writes during editing, then a deliberate host 3 and x into Vim (one write, observed in the grid). Four Vim/Codex pairs were live; no Codex prompt changed through the broker. Terminal output changed without broker input on: "
                + (", ".join(changed) or "none")
                + ". Output drift alone is not evidence of diverted input.",
                f"{privacy}/{len(data)} separate GTK password controls accepted a synthetic six-letter value, returned masks via Text and character offsets, left the clipboard sentinel unchanged after Ctrl+C and exposed no full token in names or text. Length remained readable. The role still advertised a writer. This does not test accessibility events, screenshots, memory, clipboard history or confidentiality from a hostile desktop.",
                "* Tk initially exited before drawing: tk.tcl was outside the standard search path. Its separate run supplied the staged Tcl/Tk runtime paths. The first pointer harness used a signed coordinate-type argument; all 15 stopped at InvalidArgs before any click. Retain those diagnostics alongside the corrected unsigned calls. A Qt development pilot also timed out waiting for an entire Vim grid to reset; the measured control keeps insert mode active and checks the modified line and broker writes separately.",
                "Single journeys on Xvfb, synthetic fixtures, private D-Bus and AT-SPI. Direct assistive API interaction, not Orca speech, IME preedit, multicaret editing, reading order, a real window manager, Wayland, other operating systems or secure input certification.",
            ]
        )
        + details(
            "Replay the editor and separate pointer control",
            """From Gentrix root, use the matrix staging directory M (release/ plus owner) and runtime environment including HISTORY_LAVAPIPE, TRIAL_ELECTRON and the JDK. Add GTK 3, PyGObject, dbus-python, AT-SPI, Pillow, python-xlib, Xauth, Xvfb and jq. Use a short new private directory r. Leave :771 free (or set EDITOR_DISPLAY=772). If Tcl/Tk are extracted export TCL_LIBRARY and TK_LIBRARY pointing to the staged tcl8.6 and tk8.6 library directories.

p=lab/desktop/proof/editor
clients=(egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk)
bash "$p/run.sh" "$M" "$r/editor" "${clients[@]}"
bash "$p/run.sh" "$M" "$r/targets" tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui --hit
jq -s '.[1] as $h | .[0] | with_entries(.value.hit = $h[.key])' "$r/editor/results.json" "$r/targets/results.json" > "$r/combined.json"

Append only a client name instead of the list for a targeted replay. Keep failed attempts distinct. Review the Qt capture selected.webp before sharing. Do not publish private.log or temporary homes.""",
        )
    )
