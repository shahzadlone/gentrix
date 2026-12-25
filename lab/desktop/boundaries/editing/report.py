"""Keyboard editing, Orca and the destination of the next keystroke."""

from base64 import b64encode
from pathlib import Path

from matrix.report import NAMES

HERE = Path(__file__).resolve().parent


def photo(stage, caption, width, height):
    image = b64encode((HERE / f"{stage}.webp").read_bytes()).decode("ascii")
    return (
        f'<figure style="margin:1em 0"><img loading="lazy" width="{width}" height="{height}" '
        f'style="max-width:100%;height:auto" alt="{caption}" src="data:image/webp;base64,{image}">'
        f"<figcaption>{caption}</figcaption></figure>"
    )


def joined(words):
    return " · ".join(words) or "—"


def section(data, table, bullets, details):
    assert data.keys() == NAMES.keys()
    checks, access = [], []
    diverted, moved, prelaunch = [], [], []
    for key, name in NAMES.items():
        row = data[key]
        route = row["route"]
        control = row["control"]
        steps = row["steps"]
        if row.get("prelaunch"):
            prelaunch.append(name)
        if route["stage"] == "pass":
            reply = route["keys"][0][1] or "—"
            destination = route["recipient"]
            if destination != "draft":
                diverted.append(name)
            if route["steps"]["review"]["split"] != 560:
                moved.append(name)
        else:
            reply, destination = route["stage"], route["failure"]
        if row["stage"] != "pass":
            checks.append(
                [name, row["stage"], row["failure"], "—", "—", reply, destination]
            )
            continue
        checks.append(
            [
                name,
                control["replace"][-1],
                joined(control["line"]),
                steps["overwrite"]["drafts"][0],
                steps["guest_replace"]["drafts"][1],
                reply,
                destination,
            ]
        )
        statuses = []
        for step, terms in (
            ("right", {"left", "right"}),
            ("guest_replace", {"left", "right"}),
            ("park", {"park"}),
            ("return", {"visual"}),
            ("change", {"edited"}),
        ):
            hits = terms.intersection(steps[step]["at"]["hits"])
            statuses.append("yes" if hits == terms else joined(sorted(hits)))
        access.append(
            [
                name,
                joined([role for role, _ in steps["return"]["at"]["focus"]]),
                *statuses,
                joined(steps["change"]["line"]),
            ]
        )
    done = [r for r in data.values() if r["stage"] == "pass"]
    samples = [s for r in done for s in r["steps"].values()]
    edits = sum(r["control"]["replace"][-1] == "mat" for r in data.values())
    errors = [v for r in done for pair in r["rgb"].values() for v in pair]
    preserved = sum(
        all(
            r[flag]
            for flag in ("visual", "park_guard", "retained", "replaced", "routed")
        )
        for r in done
    )
    return (
        f"<p><strong>Typing reached all {len(done)} workspaces. None gave the chat draft normal text selection.</strong> "
        f"The separate compose controls produced <code>mat</code> on {edits}/15 attempts to replace the last letter of <code>map</code>. "
        "In every release workspace, Shift+Left came back from the client as <code>left</code>. The controller narrowed the pane by 64 px. Typing t gave <code>mapt</code>.</p>"
        "<h3>When a review key changes the destination</h3>"
        f"<p>In a second fresh run we let the workspace process Orca’s current-line key instead of discarding the client reply. "
        f"On <strong>{', '.join(diverted)}</strong>, keypad Up became <code>up</code>. "
        "The controller switched from the left chat to the fourth Codex terminal. The next letter, r, appeared in that terminal’s unsent prompt; the draft stayed at <code>map</code>. "
        f"On {', '.join(moved)} the same key became <code>left</code>: the pane shrank but r still reached the draft. "
        "No turn was submitted. Global window focus alone cannot protect the destination.</p>"
        "<p><strong>Read across.</strong> Separate = final committed value and Orca flat-review line after the replacement in the earlier single-field trial. "
        "Desk = left draft after also trying Ctrl+A then sun. Guest = right Gents draft after trying to replace the s in bays with x. "
        "Last two columns are the independent keypad trial: command received and recipient of r. A dash means no reply within 220 ms.</p>"
        + table(
            [
                "Client",
                "Separate",
                "Separate review",
                "Desk",
                "Guest",
                "KP Up",
                "r reached",
            ],
            checks,
        )
        + bullets(
            [
                "The release desks draw structured rows. The Python controller appends letters; these are not the separate editor widgets. Fourteen clients reported Ctrl+A as a plain a. Rune sent no command for that chord or Tab. All reported Backspace; the controller had no action for it or Tab. Neither changed the active pane or draft. The harness recorded unhandled commands and continued.",
                "Pressing 2 routed bay to Review. Enter mounted two real offscreen Gents composers. The guest adapter inserts text through Electron and moves the caret to the end; it checks the draft returned from the renderer. A second Shift+Left narrowed the left pane again, from 496 to 432 px. The right composer got x, not a selection command. This tests the integration, not what a directly focused browser field can do.",
                f"Vim did have an editor. On {preserved}/15 clients, 3 then w v e selected Ridgeline in the live PTY. Right widened the split, F8 parked the views, z changed neither job nor draft, and F8 returned to Vim. Without reselecting, c fog replaced just that word. Then 1 y changed only the left chat. The selection belonged to Vim, not to a desktop text control.",
            ]
        )
        + "<details><summary>See the selection and replacement · Qt Widgets</summary>"
        + photo(
            "visual",
            "Before park: Vim reports VISUAL and 9 characters. The matrix text rows do not show the highlighted range. Both composers retain their drafts.",
            1344,
            900,
        )
        + photo(
            "changed",
            "After return: the first line now reads # fog / route planner. Terminal crop from the same window.",
            1120,
            322,
        )
        + "</details><h3>Can the reader find the edit?</h3>"
        f"<p>The X keyboard focus stayed with the workspace in {sum(s['x_focus'] for s in samples)}/{len(samples)} samples. "
        f"AT-SPI reported an editable state or EditableText interface in {sum(bool(s['at']['editable']) for s in samples)} samples and a text selection in {sum(bool(s['at']['selections']) for s in samples)}. "
        "Six clients exposed both structured drafts in accessible names or text. None exposed either current draft after the swap to pixels. "
        "Those same six exposed the changed Vim line, but Orca’s current-line command did not read the replacement back on any host.</p>"
        "<p>Focus = AT-SPI role after return. Desk and Guest look for both exact draft strings; Park for “Workspace parked”; Return for Vim’s VISUAL marker; Edit for the new first-line fragment. A dash means no match. Last column is Orca’s logged flat review after c fog; “blank” is literal output, not a missing observation.</p>"
        + table(
            [
                "Client",
                "Focus",
                "Desk",
                "Guest",
                "Park",
                "Return",
                "Edit",
                "Orca after edit",
            ],
            access,
        )
        + "<p><strong>Design consequence:</strong> separate workspace shortcuts from text and reader commands before routing. Preserve modifiers and the originating pane. Expose one focused editor, caret, selection and text through the accessibility bridge, then test them through park and return. A readable label, key echo or correct screenshot proves none of those.</p>"
        + details(
            "Evidence, limits and exact replay",
            (
                "Linux · 1344 × 900 private Weston GL + Xwayland/glamor. Each client got its own home, session bus, AT-SPI registry, PID-isolated Orca and silent counting dispatcher. XTEST sent real X events to the release window; no new widgets or input bindings. Four disposable Vim/Codex pairs. No live accounts. One editor journey and one independent routing journey per host.\n"
                "Keyboard trace: map → Shift+Left t → Ctrl+A sun → Backspace → Tab → 2 bay → Enter → s Shift+Left x → 3 w v e → Right → F8 z → F8 → c fog → 1 y. The controller verifies Vim grid changes and sibling isolation; returning to Vim compares the exact pre-park outputs and drafts. The first draft region changed after typing on "
                f"{sum(r['painted'] for r in done)}/15 hosts. Across {len(errors)} pane comparisons (open after s, replacement attempt, resize, return, finish), worst mean absolute RGB error {max(errors):g}/255 against the accepted guest frame, excluding 5 px at each edge.\n"
                "AT-SPI: fresh traversal per checkpoint, Name and Text.GetText, state, interfaces, GetNSelections and first selection when present. Searches are substrings across the private tree, not object identity or proof of useful navigation. "
                f"{sum(s['at']['missing'] for s in samples)} inaccessible branches; {sum(s['at']['errors'] for s in samples)} text query errors. Orca SPEECH OUTPUT log, not audio or usability. Flat review may be somewhere other than focus. The main journey drained keypad Up and Enter replies, never dispatched them. The second journey used map → keypad Up → r with normal dispatch and verified terminal echo when routed. 130 ms action settling before traversal; up to 220 ms for special-key replies, then 160 ms for reader output in the filtered journey. Late speech can cross windows. Not IME, mouse selection, Wayland-native or cross-OS testing.\n"
                f"Prior separate controls: effects/reader/results.json on Xvfb; different UI, rendering route and timings, not a performance comparison. Before the routing launches for {', '.join(prelaunch)}, the private dispatcher socket timed out. Prelaunch failures are retained; those clients ran in a fresh session.\n"
                'From lab/desktop/boundaries/editing. Use the matrix runtime environment with TRIAL_ELECTRON, Java, Vim, Codex, Python dbus/GI Atspi/Xlib/Pillow, Weston GL/kiosk, Xwayland, glxinfo, xauth, xdpyinfo, jq, Orca, bubblewrap and Speech Dispatcher with sd_generic. Use short absolute paths, a pre-existing private OUT directory and a free :764 (or EDITING_DISPLAY=765). BUILD is the matrix build containing owner, chat/dist, packed or release and sdk or sdk/bundle. If not already built, set GENTS_ROOT and IMGUI_ROOT and run bash ../../matrix/build.sh "$BUILD" first.\n'
                'bash run.sh "$BUILD" "$OUT/editor"\n'
                'EDITING_JOURNEY=route bash run.sh "$BUILD" "$OUT/routes"\n'
                'python3 collect.py "$OUT/editor" --routes "$OUT/routes" --output "$OUT/publish"\n'
                "Optional client lists follow the output path. For disjoint runs pass all editor paths first, then all route paths after --routes. Publish only the collected JSON and WebPs."
            ),
        )
    )
