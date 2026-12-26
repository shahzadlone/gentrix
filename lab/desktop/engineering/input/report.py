"""Keyboard, IME, assistive technology and wrong-recipient evidence for every release."""

from matrix.report import NAMES

REPLAY = """# Repository root. Use a short path on an executable volume for private output.
# M: staged matrix build containing owner and release/{15 clients}.
# C: effects build containing bin/{15 compose executables}.
# If needed, stage with bash lab/desktop/matrix/build.sh \"$M\" and
# bash lab/desktop/effects/build.sh \"$C\" (offline Cargo cache, IMGUI_ROOT,
# GENTS_ROOT, FREYA_SKIA and VIZIA_SKIA file URLs for their locked revisions).
# The controls here used the effects dev profiles with one shared Cargo target
# directory, retaining each resulting compose executable before the next build.
# Use matrix PATH, LD_LIBRARY_PATH, PYTHONPATH, TK_LIBRARY, TCL_LIBRARY,
# HISTORY_LAVAPIPE (Mesa software ICD JSON), TRIAL_ELECTRON. Codex CLI, Vim,
# JDK, Python with Xlib/Pillow/GI/dbus, Xvfb, xauth, mcookie, setxkbmap,
# xdpyinfo, gdbus, dbus-run-session, bwrap, GTK 3/4, Qt Widgets, Noto CJK,
# AT-SPI launcher/registry in /usr/lib, Orca and Speech Dispatcher with
# sd_generic, sd_espeak-ng and sd_dummy. Use free :821–:824 only.
# ACCESS_PREFIX: private extracted usr tree of distro-verified Fcitx 5,
# Chinese addons, Qt and GTK modules, libime, marisa, opencc, xcb-imdkit and yoga.
set -eu
s=lab/desktop/engineering/input
r=$(mktemp -d)
run() { bash \"$s/run.sh\" \"$M\" \"$C/bin\" \"$r/$1\" \"$2\" \"$1\"; }
run desk 821 & a=$!
run gate 822 & b=$!
run native 823 & c=$!
run layout 824 & d=$!
wait \"$a\" && wait \"$b\" && wait \"$c\" && wait \"$d\"
run still 823 & e=$!
run direct 824
wait \"$e\"
python3 -B \"$s/collect.py\" \"$r/results.json\" \"$r/desk\" \"$r/gate\" \"$r/native\" \"$r/layout\" \"$r/still\" \"$r/direct\"
# Each launcher accepts trailing client names. We used disjoint groups as the
# binaries became available. Pass every output directory to collect.py exactly
# once. It checks coverage and joins per-action counts with allowlisted words
# from the private diagnostic streams. Only publish the collected JSON."""


def heard(sample, token):
    return any(token in sentence.split() for sentence in sample["spoken"])


def named(sample, name, value):
    return any(name + " reply" in s for s in sample["spoken"]) and heard(sample, value)


def api(sample):
    at = sample.get("at", {})
    bounds = [sample["anchor"], sample["caret"]]
    return (
        sample["count"] == 2
        and sample["result"] == "save"
        and at["focus"]
        and at["text"]
        and at["copies"] == [1, 1]
        and at["caret"] == bounds[1]
        and at["range"] == (sorted(bounds) if bounds[0] != bounds[1] else [])
    )


def ranges(r):
    return (
        r["write"]
        and r["caret"]
        and r["select"]["verified"]
        and all(
            api(r[k]) and (r[k]["anchor"], r[k]["caret"]) == target
            for k, target in (
                ("backward", (7, 5)),
                ("range", (1, 4)),
                ("left_range", (7, 5)),
                ("right_range", (3, 1)),
                ("return", (3, 1)),
                ("back", (7, 5)),
            )
        )
        and r["assisted_edit"]["texts"] == ["cedart好", "rin"]
        and r["resume_edit"]["texts"] == ["cedart好", "rxn"]
        and r["final_edit"]["texts"] == ["cedarb", "rxn"]
    )


def route(r):
    return (
        r["literal"]["texts"] == ["cedarr4", "brook"]
        and r["literal"]["pane"] == 0
        and all(r[k] == k for k in ("old", "pane", "parked", "expired"))
        and r["park"]["owned"]
        and r["hidden"]["owned"]
        and not r["park"]["popup"]
        and r["hidden"]["drafts"] == r["return"]["texts"] == ["cedart好", "ri你n"]
        and r["final"]
        == {
            "drafts": ["cedarb", "rxn"],
            "writes": 0,
            "no_prompt_change": True,
            "owned": True,
        }
        and r["command"] == {"active": 3, "writes": 1, "echo": True}
    )


def anchored(s):
    if len(s["popup"]) != 1:
        return False
    x, y, w, _ = s["popup"][0]
    cx, cy = s["point"]
    return abs(x - min(cx, 1344 - w)) <= 4 and 0 <= y - cy <= 32


def pinned(r):
    # A leaked command in the raw-key arm can already have moved the split.
    start = r["second"]["split"]
    return (
        r["left_engine"] == r["right_engine"] == "pinyin"
        and all(
            [r[k]["pane"], letters] in r[k]["changes"]
            for k, letters in (("ni", "ni"), ("hao", "hao"), ("second", "ni"))
        )
        and all(
            anchored(r[k])
            and r[k]["result"] == "composing"
            and r[k]["layout"] == layout
            for k, layout in (
                ("ni", "cedartni"),
                ("busy_switch", "cedartni"),
                ("hao", "cedarthao"),
                ("second", "rinin"),
                ("narrow", "rinin"),
                ("wide", "rinin"),
                ("busy_park", "rinin"),
            )
        )
        and r["busy_switch"]["commands"] == r["busy_park"]["commands"] == ["busy"]
        and all(
            r[k]["width"] == start and r[k]["point"] == r["second"]["point"]
            for k in ("second", "narrow", "wide", "busy_park")
        )
        and r["digit"]["width"] == start
        and r["applied"]["width"] == r["applied"]["split"] == 688
        and r["applied"]["point"][0] - r["digit"]["point"][0] == 688 - start
        and all(
            not r[k]["popup"] and r[k]["layout"] == text == r[k]["texts"][r[k]["pane"]]
            for k, text in (
                ("escape", "cedart"),
                ("space", "cedart好"),
                ("digit", "ri你n"),
                ("applied", "ri你n"),
            )
        )
    )


def private_tree(r):
    return (
        r["park"]["found"] == 0
        and r["park"]["retired"].get("unavailable") == 2
        and all(
            r[k]["at"]["copies"] == counts
            and r[k]["at"]["focus"]
            and r[k]["at"]["sibling"] == "password-text"
            for k, counts in (("mask_line", [1, 0]), ("reveal_line", [0, 1]))
        )
        and all(not r[k].get("old") for k in ("masked_handles", "reveal_handles"))
    )


def private_speech(r):
    return all(
        len(r[k]["spoken"]) == r[k]["utterances"]
        and heard(r[k], current)
        and not heard(r[k], other)
        for k, current, other in (
            ("mask_line", "cedarb", "rxn"),
            ("reveal_line", "rxn", "cedarb"),
        )
    )


def native_phase(r):
    if r["latin"]["value"] != "map":
        return "map"
    if r["replace"]["value"] != "mat":
        return "edit"
    if r["engine"] != "pinyin":
        return "activate"
    if r["ni"]["value"] != "mat" or len(r["ni"]["popup"]) != 1:
        return "ni"
    if r["escape"]["value"] != "mat" or r["escape"]["popup"]:
        return "Escape"
    if r["second_engine"] != "pinyin":
        return "reactivate"
    for stage in ("hao", "move"):
        if r[stage]["value"] != "mat" or len(r[stage]["popup"]) != 1:
            return stage
    if r["choose"]["value"] != "mat好" or r["choose"]["popup"]:
        return "Space"
    if r["suffix"]["value"] != "mat好z":
        return "z"
    return "pass"


def keyboard(r):
    return all(
        r[k]["value"] == v
        for k, v in (
            ("plain", "y"),
            ("qwertz", "yz"),
            ("euro", "yz€"),
            ("acute", "yz€"),
            ("accent", "yz€é"),
            ("replace", "yz€x"),
            ("restore", "yz€xy"),
        )
    )


def destination(r):
    if r["letter"]["prompt"] == "r" and r["letter"]["writes"] == 1:
        return "Codex " + str(1 + r["letter"]["agent"])
    if r["letter"]["drafts"] == ["mossr", "wren"] and not r["letter"]["writes"]:
        return "draft"
    return "other"


def flag(v):
    return "yes" if v else "no"


def metric(data, name):
    desk = data["desk"][name]
    moving = data["native"][name]
    count = sum(native_phase(data[k][name]) == "pass" for k in ("still", "native"))
    layout = sum(keyboard(data[k][name]) for k in ("layout", "direct"))
    guard = route(desk) and ranges(desk) and pinned(desk)
    return (
        f"IME {count}/2 · XKB {layout}/2",
        (
            f"Standalone still + moving. Orca read mat after move: {flag(heard(moving['line'], 'mat'))}. "
            f"Raw r → {destination(desk)}. Shared editor routed, restored and pinned: {flag(guard)}."
        ),
        not (
            count == 2
            and layout == 2
            and guard
            and heard(moving["line"], "mat")
            and destination(desk) == "draft"
            and not desk["keys"][0][1]
        ),
    )


def delta(r):
    before, after = r["hao"]["popup"], r["move"]["popup"]
    if len(before) != 1 or len(after) != 1:
        return "—"
    return ", ".join(str(y - x) for x, y in zip(before[0][:2], after[0][:2]))


def words(step):
    return " · ".join(step["spoken"]) or ("other" if step["utterances"] else "—")


def proof(data, name):
    desk = data["desk"][name]
    lines = [
        "Release → shared GTK pair | active pane (0/1), texts, anchor→caret, split/editor px, list(s), filtered Orca"
    ]
    lines.append(
        f"Raw key {desk['keys'][0]}, next r → {destination(desk)}; retired baseline handles {desk['retired']}"
    )
    lines.append(
        f"Final guarded interval: {desk['final']}; command control: {desk['command']}"
    )
    for stage, s in desk.items():
        if not isinstance(s, dict) or "spoken" not in s:
            continue
        if "texts" in s:
            state = f"{s['pane']} {s['texts']} {s['anchor']}→{s['caret']} {s['split']}/{s['width']} {s['popup']} {s['result']}"
        else:
            state = f"{s.get('drafts', '')} {s['roles']}"
        lines.append(f"{stage}: {state} | {words(s)}")
    for arm in ("gate", "still", "native", "layout", "direct"):
        lines.extend(
            ["", arm + " | text receipt or pair, AT focus, list(s), filtered Orca"]
        )
        for stage, s in data[arm][name].items():
            if isinstance(s, dict) and "spoken" in s:
                lines.append(
                    f"{stage}: {s.get('value', s.get('texts'))!r} {s['roles']} {s['popup']} | {words(s)}"
                )
    return "\n".join(lines)


def section(data, table, bullets, details):
    desks, gates = list(data["desk"].values()), list(data["gate"].values())
    moving, still = list(data["native"].values()), list(data["still"].values())
    layouts = list(data["layout"].values())
    total = len(desks)
    mirrors = sum(bool(r["left"]["projected"]) for r in desks)
    writers = sum(r["left"]["writer"] for r in desks)
    diverted = [
        NAMES[n] for n, r in data["desk"].items() if destination(r).startswith("Codex")
    ]
    switch = [
        (r[k], name, value)
        for r in desks
        for k, name, value in (
            ("open", "Ridgeline", "cedar"),
            ("switch", "Review", "brook"),
            ("return", "Review", "ri你n"),
            ("back", "Ridgeline", "cedart好"),
        )
    ]
    separate, keys, workspaces, pair = [], [], [], []
    for n, label in NAMES.items():
        a, b, x, r, g = (
            data[k][n] for k in ("still", "native", "layout", "desk", "gate")
        )
        separate.append(
            [
                label,
                native_phase(a),
                native_phase(b),
                b["replace"]["value"],
                flag(b["move_range"].get("selection") == [2, 3]),
                words(b["line"]),
                delta(b),
                repr(b["choose"]["value"]),
                repr(b["suffix"]["value"]),
            ]
        )
        keys.append(
            [
                label,
                x["qwertz"]["value"],
                x["euro"]["value"],
                x["accent"]["value"],
                flag(x["selection"].get("selection") == [3, 4]),
                x["replace"]["value"],
                x["restore"]["value"],
                data["direct"][n]["restore"]["value"] or "∅",
            ]
        )
        workspaces.append(
            [
                label,
                r["keys"][0][1] or "—",
                destination(r),
                flag(route(r)),
                flag(ranges(r)),
                flag(pinned(r)),
                flag(private_tree(r)),
                flag(private_speech(r)),
            ]
        )
        pair.append(
            [
                label,
                g["order"][0],
                flag(named(g["eager"], "Review", "ri你n")),
                flag(named(g["registered"], "Review", "ri你n")),
                flag(named(g["eager_where"], "Review", "ri你n")),
                flag(named(g["registered_where"], "Review", "ri你n")),
                flag(
                    all(
                        api(g[k]) and g[k + "_type"]["texts"] == ["cedart好", "rxn"]
                        for k in g["order"]
                    )
                ),
            ]
        )
    both = sum(all(heard(r["final_line"], t) for t in ("cedarb", "rxn")) for r in desks)
    gate_hits = [
        sum(named(r[k], "Review", "ri你n") for r in gates)
        for k in ("eager", "registered")
    ]
    comparable = [r for r in moving if delta(r) != "—"]
    same = sum(delta(r) == "0, 0" for r in comparable)
    stale = sum(r["retired"].get("old", 0) for r in desks)
    masked_leaks = sum(
        heard(r[k], token)
        for r in desks
        for k, token in (("mask_line", "rxn"), ("reveal_line", "cedarb"))
    )
    ranges_spoken = sum(
        heard(r[k], "selected") for r in desks for k in ("left_range", "right_range")
    )
    focus_signals = sum(
        bool(r[k]["signals"].get("focused")) for r in desks for k in ("switch", "back")
    )
    restore_signals = sum(bool(r["return"]["signals"].get("focused")) for r in desks)
    at_selections = sum(bool(r["range"]["signals"].get("range")) for r in desks)
    range_speech = sum(bool(r["range"]["utterances"]) for r in desks)
    moved_ok = sum(native_phase(r) == "pass" for r in moving)
    still_ok = sum(native_phase(r) == "pass" for r in still)
    with_review = sum(map(keyboard, layouts))
    without_review = sum(map(keyboard, data["direct"].values()))
    missing = sum(
        s["missing"]
        for group in data.values()
        for r in group.values()
        for s in r.values()
        if isinstance(s, dict) and "spoken" in s
    )
    return (
        f"<p><strong>One reader command changed who got the next letter on {len(diverted)}/{total} release desks.</strong> "
        f"Orca’s keypad Up reached an ordinary navigation handler. The following <code>r</code> appeared in an unsent Codex prompt on {', '.join(diverted) or 'none'}. "
        f"A separate, focus-bound editor kept the same key and literal <code>r4</code> in the intended reply and passed the full routing check on {sum(map(route, desks))}/{total}. "
        "This is a change to the workspace integration, not a fix in fifteen toolkits.</p>"
        "<h3>Who owns the next key?</h3>"
        "<p>One real matrix release, two structured chat panes and four live Vim/Codex pairs per run. First use the original dispatcher: move right with 2, left with 1, ask Orca for the current line, type r. "
        f"After 1, {mirrors}/{total} exposed the active draft token in AT-SPI; {writers}/{total} supplied an EditableText interface on a matching object. "
        "Then suppress both projected draft rows and put two named GTK 3 entries over the live client. Keep the other pane’s text, caret and selection in the broker, not in the active pane’s event stream.</p>"
        + table(
            [
                "Release",
                "KP Up reply",
                "Raw r",
                "Guarded route",
                "Ranges",
                "Pinned IME",
                "AT mask",
                "Orca mask",
            ],
            workspaces,
        )
        + bullets(
            [
                "KP Up is the host reply, not the reader’s words. A dash means no reply in 220 ms. The raw path uses the normal matrix dispatcher; a bare direction may change pane, agent or geometry. The positive control after editing returns authority to the host: 4 then y must produce one PTY write and a matching prompt echo. No prompt was submitted.",
                "Route requires r4 in Ridgeline, no guarded PTY writes or prompt changes, no changed values after hidden z, exact final drafts cedarb / rxn, and rejection of four actual previous snapshots: out of order, wrong pane, parked and prior editor generation. The final handoff is checked separately from the zero-write interval.",
                "Ranges requires both GTK values, one fresh AT copy of each, focused entry, caret and directed GTK range with sorted AT bounds. Replace r4 using Shift+Left twice, write raven over AT-SPI, select [1,4) and type i → rin. Insert 你 before n. Select i你 backwards, F8 park, F8 return, x → rxn. F6 back must restore the other backward range over t好; b → cedarb.",
                "Pinned: real Fcitx Pinyin preedit, matching inline layout and list. Block F6 during ni, cancel with Escape; hao + Space → 好. On Review, move the live divider to 432 then 688 px during ni while holding the editor at its starting width. Floem started at 496, not 560: its raw keypad Up became left. Block F8 during preedit. Candidate 1 inserts 你, not a pane switch. Apply only the last width, verify the exact caret displacement. This temporarily decouples the reply strip from the visual split; it does not reposition an open candidate window.",
            ]
        )
        + f"<p><strong>Readable is not the same as private.</strong> Orca’s flat review included both replies in {both}/{total} final line reads. Set the inactive entry’s visibility off, read the same line, then switch and read again. "
        f"{sum(map(private_speech, desks))}/{total} logged each active fixture without the other in both masked reads, counting silence or omitted phrases as a miss. AT mask requires only the intended value in a fresh walk, password-text for the sibling, no old plaintext through either retained editor handle, and no editor handles or tracked values at park. "
        f"Inactive tokens appeared in {masked_leaks}/{2 * total} masked reads; a missed active token is not a leak. {stale} earlier host handles still exposed a retired baseline token after the overlay took focus. Masking can announce length and changes the control’s role. It cannot erase an earlier utterance, a client cache or application memory.</p>"
        + "<h3>Does registration before focus help?</h3>"
        + f"<p>The full journey matched name and value in {sum(named(*item) for item in switch)}/{len(switch)} activation windows (open, F6, return, F6 back). "
        f"In a separate paired test, Orca announced Review reply and ri你n on {gate_hits[0]}/{total} eager restores versus {gate_hits[1]}/{total} registered restores. "
        "Eager assigns focus at map. Registered leaves the entries unfocused until both named controls report showing, then gives X and GTK focus, restores the directed selection and waits for the destination’s AT focus. Neither approach tells us when speech has finished.</p>"
        + table(
            [
                "Release",
                "First",
                "Eager",
                "Registered",
                "Where · eager",
                "Where · reg.",
                "Both edits",
            ],
            pair,
        )
        + f"<p>Alternate first condition by client index. Each F8 park/restore uses a fresh editor process and the same reversed range. Where = keypad Enter, checked independently after activation. Both edits requires matching AT state at entry and x replacing i你 in both trials. The order and registration waits differ; this is one pair per host, not a latency study or evidence of statistical superiority. In the full journeys, Orca logged “selected” for {ranges_spoken}/{2 * total} backward selections containing a Chinese character. A readable range does not guarantee a selection announcement.</p>"
        + f"<p>On a separate AT-SPI signal connection, the destination object sent a focus gain for {focus_signals}/{2 * total} F6 changes but only {restore_signals}/{total} restores in the full journey. Assistive selection of ave produced a range signal on {at_selections}/{total}; the reader logged any speech in just {range_speech} of those action windows. Matches use sender and object path, not process identity.</p>"
        + "<h3>What does each toolkit’s own field do?</h3>"
        + f"<p>New launches of all fifteen standalone effects controls, <strong>without the common editor</strong>. {still_ok}/{total} passed the stationary sequence and {moved_ok}/{total} the moving sequence. Still and Moved give the first missed checkpoint, not a diagnosis. Other columns describe the moving run. "
        f"After moving the window by −192, −72 while hao was pending, {same}/{len(comparable)} comparable lists stayed at the old coordinates. Relative motion is not proof of correct initial placement.</p>"
        + table(
            [
                "Control",
                "Still",
                "Moved",
                "Edit",
                "AT range",
                "Orca line",
                "List Δx,y",
                "Space receipt",
                "After z",
            ],
            separate,
        )
        + bullets(
            [
                "Type map, request the line with KP Up, Shift+Left, move from (50,70) to (242,142), then t. Edit should be mat. AT range is [2,3) on a focused Text object after the move. Ask for the line again. ‘blank’ is literal reader output; — is no logged speech, ‘other’ means only non-allowlisted words.",
                "Activate Pinyin for ni → Escape and again for hao. Move back during hao, Space, ask for the line, disable Pinyin, z. Still repeats the input without either move. Success requires both engine replies, mat retained through preedit and cancel, visible lists disappearing on Escape and commit, then exact mat好 and mat好z receipts. An earlier failed edit can therefore fail the sequence, even if composition itself works.",
                "The values come from each control’s EDIT channel, not OCR. In the moving Electron trial, Orca read mat好 even though the Space receipt was still mat. GPUI reported literal ni, then did commit 好 on the second activation. Dear ImGui emptied its receipt at Escape. Slint’s matp appeared even without the move. Deltas compare a single candidate-sized override-redirect window on both samples, not its text or identity.",
            ]
        )
        + "<h3>Change the keymap without restarting the field</h3>"
        + f"<p>Without Fcitx, {with_review}/{total} controls produced every expected receipt with a line review before the final key; {without_review}/{total} did so in a separate launch with the same pause but no review. "
        "Start with US y, load German and press physical Y → z then right Alt+E → €. Load US International and press dead acute (no committed change), then E → é. Shift+Left selects [3,4); x replaces it. Request Orca’s line, return to US and type physical Y. Distinguish a missing accent receipt from a wrong insertion point after the reader key.</p>"
        + table(
            [
                "Control",
                "German Y",
                "AltGr+E",
                "Dead + E",
                "AT range",
                "Replace",
                "After review + Y",
                "No review + Y",
            ],
            keys,
        )
        + "<p>egui produced yz€xy without review and yyz€x with it: the new y appeared at the front. In Electron’s no-review run the document, not a text object, held AT focus and there were no EDIT receipts (∅). Orca still echoed keys. That run cannot isolate the effect of review. These are single journeys, not repeatability estimates.</p>"
        + "<p><strong>Integration rule:</strong> accept a new recipient only after checking window and named field focus. Keep shortcuts out of text dispatch until the keyboard explicitly returns to command mode. Bind replies to a pane, generation and sequence; never infer the destination from a direction token. During composition, hold the editor still and require an explicit commit or cancel before hiding it. Treat the reader’s announcement as an independent check, not an acknowledgement on the input path.</p>"
        + "<h3>Evidence and limits</h3>"
        + f"<p>Linux, isolated 1344×900 Xvfb, software rendering requested, no WM. XTEST sends keycodes to the focused client, not pasted Unicode. Checked server maps through a new X connection. Fcitx 5.1.25, Chinese addons 5.1.16, libime 1.1.18, cloud suggestions disabled. "
        "Orca 51.2 uses a private PID view, accessibility bus and Speech Dispatcher 0.12.1 counter with null audio. New home and session per client and arm. Qt accessibility and Electron renderer accessibility requested. Qt is Widgets, not Quick. "
        f"{missing} inaccessible branches in the recorded walks. A focused GTK entry is assessed within the pair; a host may still claim another focused object. The editor and release are separate X windows, not integrated native widgets. No physical layout, Wayland, mixed DPI, browser IME, braille, cross-platform or user testing.</p>"
        + "<p>Read Orca SPEECH OUTPUT and fresh AT-SPI independently. Windows: 270 ms desk, 420 ms switches/park, 650 ms editor opens, 320 ms standalone except 450 ms after Space and 345 ms without the review key, plus key injection, activation and query time. Late speech may cross samples. Only known fixture phrases retained. Lists are mapped override-redirect windows 136–829 × 13–339 px; pinned checks require x within 4 px of the committed Pango caret origin allowing right-edge clamping, y 0–32 px below its box. Private dispatcher or reader startup timeouts occurred before launching clients. Those sessions were discarded and started fresh; the final launcher supplies both dispatcher fallback modules as well as the counter.</p>"
        + details("Replay on private displays", REPLAY)
        + "".join(
            details(label + " · values, selections and reader output", proof(data, n))
            for n, label in NAMES.items()
        )
    )
