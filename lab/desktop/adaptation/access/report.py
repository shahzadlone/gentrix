"""Dynamic AT-SPI: content, notification, focus and retired object handles."""

from matrix.report import NAMES

REPLAY = """# Linux, unpacked matrix owner + releases in M. Use the matrix environment:
# PATH and LD_LIBRARY_PATH for the native stacks, Codex CLI, Vim, Java, Xvfb,
# xauth, xdpyinfo, mcookie, gdbus and dbus-run-session. Set TRIAL_ELECTRON,
# TK_LIBRARY, HISTORY_LAVAPIPE (Mesa software ICD JSON) and staged PYTHONPATH.
# Python 3.11+, psutil, Pillow, Xlib, dbus-python, PyGObject, GTK 3/4 and
# AT-SPI 2 (launcher + registry in /usr/lib). Four free lab displays only.
s=lab/desktop/adaptation/access
r=$(mktemp -d)  # short, private, executable scratch
bash "$s/run.sh" "$M" 821 "$r/821" slint freya gpui iced egui floem vizia rune & a=$!
bash "$s/run.sh" "$M" 822 "$r/822" dioxus qt gtk electron swing imgui tk & b=$!
bash "$s/run.sh" "$M" 823 "$r/823" tk imgui swing electron gtk qt dioxus & c=$!
bash "$s/run.sh" "$M" 824 "$r/824" rune vizia floem egui iced gpui freya slint & d=$!
wait "$a" && wait "$b" && wait "$c" && wait "$d"
python3 -B "$s/collect.py" "$r"
# Review $r/results.json only; do not publish the private diagnostics."""

HOST = {
    "right": (1, {"plum", "quay"}),
    "append_right": (1, {"plum", "quayz"}),
    "left": (0, {"plum", "quayz"}),
    "append_left": (0, {"plumx", "quayz"}),
}
FIELD = {
    "at_range": "range",
    "replace": "text",
    "tab": "focused",
    "all": "range",
    "rewrite": "text",
}


def current(step, pane, tokens):
    return step["status"] == step["editing"] == [pane] and set(step["tokens"]) == tokens


def host_scores(pair):
    cases = [(r["steps"][k], expected) for r in pair for k, expected in HOST.items()]
    correct = sum(current(s, *expected) for s, expected in cases)
    notices = sum(bool(set(s["target_events"]) & {"name", "text"}) for s, _ in cases)
    marked = sum(bool(s["marked"]) for s, _ in cases)
    return correct, notices, marked


def metric(data, name):
    correct, notices, marked = host_scores(data[name])
    return (
        f"{correct}/8",
        f"Current pane + drafts · {notices} name/text notices · {marked} focused or selected targets",
        correct != 8 or notices != 8 or marked != 8,
    )


def count_results(pair):
    steps = [r["steps"] for r in pair]
    verified = sum(current(s["handoff"], 1, {"pjmx", "wrenk"}) for s in steps)
    stale = sum(bool({"plumx", "quayz"} & set(s["rewrite"]["tokens"])) for s in steps)
    notices = sum(
        bool(s[stage]["target_events"].get(kind)) and all(s[stage]["field"].values())
        for s in steps
        for stage, kind in FIELD.items()
    )
    attempts = [s["native_range"]["attempt"] for s in steps if "native_range" in s]
    selection = (
        f"{sum(bool(a.get('settled')) for a in attempts)}/{len(attempts)}"
        if attempts
        else "—"
    )
    return verified, stale, notices, selection


def distinct(values):
    return " / ".join(dict.fromkeys(map(str, values)))


def section(data, table, bullets, details):
    rows = []
    trace = []
    runs = [r for pair in data.values() for r in pair]
    steps = [r["steps"] for r in runs]
    n = len(runs)
    full = stale = field_notices = recovered = 0
    for name, title in NAMES.items():
        pair = data[name]
        correct, notices, marked = host_scores(pair)
        verified, old, hits, selection = count_results(pair)
        full += int(correct == 8)
        stale += old
        recovered += verified
        field_notices += hits
        panels = [r["steps"]["right"] for r in pair]
        rows.append(
            [
                title,
                distinct(p["nodes"] for p in panels),
                distinct(", ".join(p["focus"]) or "—" for p in panels),
                f"{correct}/8",
                f"{notices}/8",
                f"{marked}/8",
                selection,
                f"{verified}/2",
            ]
        )
    for stage, label in (
        ("append_left", "Both drafts in host"),
        ("overlap", "Map both fields"),
        ("rewrite", "Replace both values"),
        ("clear", "Blank covered rows"),
        ("commit", "Return to host"),
        ("park", "Park"),
        ("recover", "Recover"),
    ):
        panel = data["electron"][0]["steps"][stage]
        trace.append(
            [
                label,
                *(
                    panel["tokens"].get(t, 0)
                    for t in ("plumx", "quayz", "pjmx", "wren")
                ),
                ", ".join(panel["focus"]) or "—",
            ]
        )
    changes = [s[k] for s in steps for k in HOST]
    switched = [s[k] for s in steps for k in ("right", "left")]
    updates = sum(
        bool(s["target_events"].get("children"))
        for s in changes
        if not ({"name", "text"} & set(s["target_events"]))
    )
    signals = sum(
        bool({"focused", "selected", "selection", "descendant"} & set(s["events"]))
        for s in switched
    )
    exact = sum(
        all(step["field"].values())
        for s in steps
        for step in s.values()
        if "field" in step
    )
    clear = sum(s["clear"]["tokens"] == {"pjmx": 1, "wren": 1} for s in steps)
    parked = sum(not s["park"]["tokens"] for s in steps)
    empty = sum(not s["right"]["nodes"] for s in steps)
    repeated = sum(
        not s["repeat"]["paint"] and not s["repeat"]["events"] for s in steps
    )
    misses = sum(step["missing"] for s in steps for step in s.values())
    old_handles = sum(r.get("later_handles", {}).get("old", 0) for r in runs)
    return (
        f"<p><strong>The active pane changed on screen, not in accessibility focus.</strong> "
        f"The expected heading or draft crop changed on {sum(s['paint'] for s in changes)}/{len(changes)} actions. "
        f"{full} of {len(data)} releases also exposed the current status, editing heading and both drafts every time. "
        f"Yet only {signals}/{len(switched)} switches delivered a focus gain, selected gain, selection change or active-descendant change. "
        "A reader waiting for those signals would miss the move from Ridgeline to Review.</p>"
        "<h3>Could a reader follow the keys?</h3>"
        "<p>Two fresh launches per release. Start with <code>plum</code> and <code>quay</code>. Send 2 to choose Review, "
        "repeat 2 as a negative control, append z, send 1 and append x. The controller checks the focused X window, the returned keys, both draft values and a painted frame marker. "
        f"Repeating 2 left the heading crop unchanged and produced none of the counted events in {repeated}/{n} runs.</p>"
        + table(
            [
                "Release",
                "Nodes",
                "Focus after 2",
                "Current",
                "Notified",
                "Marked",
                "Range",
                "Return",
            ],
            rows,
        )
        + bullets(
            [
                "Nodes excludes the registry root. Focus lists every role with the focused state after the first switch. Current requires just the expected pane in both the status and Editing heading, and exactly the expected pair of draft tokens. Eight checks = two switches and two appends per launch, excluding the repeat.",
                "Notified counts actions with a name or text change from an object that now carries the requested status, heading or appended draft. Marked counts actions where the new target or active draft itself was focused or selected. Return checks the final pane and both drafts after editing outside the host, parking, restoring and pressing k.",
                "Range asks the first Text object containing plumx to select lu. A dash means no such object, not a rejected request. A pass requires reading the exact offsets and substring back after settling. This is text selection, not a test of editable host content.",
            ]
        )
        + f"<p>Slint, Freya, Vizia, Qt Widgets and GTK 4 paired current labels with notifications for all eight changes. "
        "GPUI exposed the changing heading but neither draft token nor the matching status. Dioxus Native exposed seven nodes without the tested labels. "
        f"{empty}/{n} launches had no readable host nodes after 2. Those are results for these release adapters and installed bridges, not verdicts on the toolkits.</p>"
        f"<p>Electron exposed both drafts, but its {updates} appends across the two launches signalled child replacement at the matching target instead of name or text changes. "
        "Its paragraph accepted the range twice: the immediate check missed it, then both the selection signal and settled range agreed. Neither paragraph was editable. GTK 4 exposed a Text label but refused selection both times. "
        "An accepted method call, an event and readable state are three different observations.</p>"
        "<h3>What survives when another editor takes focus?</h3>"
        "<p>Cover both draft rows with one separate GTK 3 window containing two named entries. "
        "On purpose, leave the original projection untouched. Set the left selection to [1, 3) over AT-SPI and type j. Tab to Review, collapse its selection with End, then Ctrl+A and type wren. "
        "Now the fields contain <code>pjmx</code> and <code>wren</code>. The stale copies below are a controlled integration error, not accidental edits by the hosts.</p>"
        + f"<p><strong>{field_notices}/{n * len(FIELD)} matched field transitions.</strong> "
        "For each selection, replacement and Tab, require a range, text or focus-gain event respectively from the actual destination object, plus agreement with GTK’s own state. "
        f"Across all eight field checkpoints per launch, {exact}/{n * 8} agreed on the two values, which entry had focus, and the active range and caret. "
        "This positive control uses the same editor everywhere. It does not make a host with no tree navigable.</p>"
        + f"<p>With the old rows still present, {stale}/{n} runs exposed an obsolete draft alongside live input. "
        f"Clearing both covered rows and updating the host’s active pane left exactly one copy of each new value in {clear}/{n} trees. "
        "After closing the fields, the controller projected both values, sent F8 twice via the host and routed k to Review. "
        f"All runs checked the resulting model; {recovered}/{n} made the final pane and values readable in the host tree.</p>"
        "<h3>Electron · what a fresh walk misses</h3>"
        "<p>Matching objects per token, first launch. A paragraph and its child can both carry the same text. Counts are not utterances. The web document kept its focused state alongside the GTK text entry, even though the X keyboard belonged to the editor.</p>"
        + table(
            ["Checkpoint", "plumx", "quayz", "pjmx", "wren", "Focused roles"], trace
        )
        + f"<p>Parking left no tracked draft in {parked}/{n} fresh walks. An empty tree is not evidence of successful redaction. "
        f"On the six releases exposing drafts, the probe also kept the original bus addresses and queried them directly. In each Electron run two paragraph objects still returned old text after blanking the covered rows. "
        f"After parking, {old_handles} paragraph handles across the two Electron runs still returned the just-committed drafts a further second later. "
        "They were neither showing nor marked defunct. The other five releases’ retained draft addresses no longer matched their old tokens. This is not a memory-erasure or cross-user test.</p>"
        "<p><strong>Practical rule:</strong> transfer actual focus to a named editor, remove superseded accessible text before covering it, and invalidate saved object references on replacement or park. Re-read selection after notification. Do not equate a changed heading with a focused control or rely on pixel occlusion to retire a label.</p>"
        "<h3>Observation boundary</h3>"
        f"<p>Four private 1344 × 900 Xvfb displays with software rendering requested, independent session and accessibility buses, two groups repeated in reverse order. Matrix releases used structured panes and live workspace owners. Qt accessibility and Electron renderer accessibility were explicitly enabled. XTest drove the real clients; the lab controller owns the draft model and applies F8 parking without a guest. "
        "A separate D-Bus connection subscribed at the AT-SPI registry before launch. Drain before each action, collect through a 240 ms wait after it, then read the tree directly. Match event sender and object path to the resulting nodes, not just the process. "
        f"{misses} unreadable branches across recorded walks. This window can miss late events. The probe counts signals, not their speech, ordering guarantees or latency. No Orca session, Wayland, embedded pages, non-Linux bridges or production privacy boundary tested.</p>"
        + details("Replay the two orders on private displays", REPLAY)
    )
