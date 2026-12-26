"""Keep host transport separate from what the purpose-built companion supplied."""

from matrix.report import NAMES

HOSTS = {**NAMES, "quick": "Qt Quick"}
PANES = ("Shell draft", "Build draft")

REPLAY = """# Repository root. B: staging root with release/{egui,...,quick}; K: Rust keeper executable.
# Use the engineering PATH (incl. java), LD_LIBRARY_PATH, PYTHONPATH, TCL_LIBRARY,
# TK_LIBRARY, HISTORY_LAVAPIPE and TRIAL_ELECTRON. Set ACCESS_PREFIX to the private
# usr prefix containing Fcitx 5, GTK and Qt modules, Chinese addons, libime, opencc,
# xcb-imdkit, yoga and marisa. Also: Xvfb, xdpyinfo, xauth, mcookie, setxkbmap,
# Python Xlib, Pillow, GI, dbus, GTK 3, libghostty-vt, Noto CJK, workspace fonts,
# rsvg-convert, bwrap, gdbus, dbus-run-session, AT-SPI launcher and registry in
# /usr/lib, Orca, Speech Dispatcher with generic, dummy and espeak-ng modules.
# Keep the scratch path short for Unix sockets. Free private displays :872–875 only.
set -eu
s=lab/desktop/engineering/composed
r=$(mktemp -d)
bash "$s/run.sh" "$B" "$K" "$r/all" 872
python3 -B "$s/collect.py" "$r/results.json" "$r/all"
# To split the run, append disjoint client names after the seat argument.
# Use a fresh directory per batch and separate displays for simultaneous runs.
# Pass all batch directories to collect.py. Keep private logs out of publication."""


def flag(ok):
    return "yes" if ok else "no"


def heard(step):
    return step["included"] and not step["other"] and step["dispatches"] > 0


def read_pair(row, phase):
    return sum(heard(row[tag][phase]) and row[tag][phase]["named"] for tag in PANES)


def sequence(row):
    return "".join(
        letter if row["layout"][key] else "·"
        for letter, key in zip("YZ€´É", ("us", "de", "euro", "dead", "accent"))
    )


def assisted(row):
    return all(
        row[PANES[0]][key]
        for key in ("assist", "edit", "pinyin", "preedit", "blocked", "cancel", "held", "popup")
    )


def continuity(row):
    return all(
        row[key]
        for key in ("moved", "park_unchanged", "same_owner", "same_shells",
                    "reopened_parked", "recovered", "no_change")
    )


def guards(row):
    return (
        row["wrong_pane"] == "pane" and row["parked"] == "parked" and row["keeper_denied"]
        and all(row[tag]["repeated"] == "closed" and row[tag]["restored"]["locked"] for tag in PANES)
    )


def observations(data):
    rows = [
        "Each pair = Orca utterances/dispatcher counter increments in a review window.",
        "Order: direct host, both drafts, moved host, Build then Shell on restore.",
        "AT = missing branches across those six tree walks.",
        "Pixels = worst mean channel error ×1000, empty/staged/swapped/restored.",
    ]
    for name, title in HOSTS.items():
        n, g = data[name]["native"], data[name]["companion"]
        reviews = [
            n["review"],
            *(g[t]["draft"] for t in PANES),
            g["host_line"],
            *(g[t]["restored"] for t in reversed(PANES)),
        ]
        activity = "  ".join(f"{r['speech']}/{r['dispatches']}" for r in reviews)
        missed = sum(r["missing"] for r in reviews)
        pixels = "/".join(
            str(g[step + "_error"]) for step in ("empty", "staged", "swap", "restore")
        )
        rows.append(f"{title:15}  {activity}   AT {missed}   Pixels {pixels}")
    return "\n".join(rows)


def section(data, table, bullets, details):
    total = len(data)
    native = [d["native"] for d in data.values()]
    trials = [d["companion"] for d in data.values()]
    direct, guarded = [], []
    for name, title in HOSTS.items():
        n = data[name]["native"]
        g = data[name]["companion"]
        direct.append([
            title, flag(n["latin"] and n["second_latin"]), flag(n["pinyin"]),
            "held" if n["held"] else "raw" if n["raw_pending"] else "other",
            "好" if n["cjk"] else "raw" if n["raw_hao"] else "other",
            sequence(n), flag(n["euro"]), flag(n["acute"]), flag(heard(n["review"])),
        ])
        views = [g[t][phase] for t in PANES for phase in ("draft", "restored")]
        guarded.append([
            title, flag(assisted(g)), sequence(g[PANES[1]]),
            f"{sum(v['at'] and v['entry'] and v['focus'] for v in views)}/4",
            f"{read_pair(g, 'draft')}/2", flag(guards(g)), flag(continuity(g)),
            flag(heard(g["host_line"])), f"{read_pair(g, 'restored')}/2",
        ])
    count = sum(continuity(g) for g in trials)
    returned = sum(read_pair(g, "restored") for g in trials)
    missing = sum(g["park_at"]["missing"] for g in trials)
    worst = max(
        g[step + "_error"]
        for g in trials
        for step in ("empty", "staged", "swap", "restore")
    )
    return (
        f"<p><strong>{count}/{total} hosts kept both unsent lines</strong> through a real pane swap, park, desktop exit, relaunch and recovery. "
        f"Orca read the expected draft in {returned}/{2 * total} recovered companion reviews. "
        f"With the companion closed, Orca found the Chinese draft on {sum(heard(g['host_line']) for g in trials)}/{total} of those same stages just after the swap. "
        "These are different input and accessibility paths. The companion is a separate GTK 3 window, not a feature of any candidate.</p>"
        + "<h3>Type on the unmodified stage first</h3>"
        + f"<p>On fresh keeper shells, {sum(n['cjk'] for n in native)}/{total} stages delivered the exact Pinyin target after Space; {sum(all(n['layout'].values()) for n in native)}/{total} matched the full international sequence. "
        f"On {sum(n['peer_blank'] and n['peer_stable'] for n in native)}/{total} stages the second pane was still empty after the first review and the first was unchanged after typing on the second. This tests the engineering keyboard adapters, not each toolkit’s own native text control.</p>"
        + table(["Stage", "Latin", "IME on", "hao", "Space", "XKB", "€ present", "é present", "Orca"], direct)
        + bullets([
            "Latin: exact cedar and brook prefixes in separate live terminals. IME on: Fcitx reported Pinyin after activation, not proof of an attached input context. Held: capture still had only cedar. Raw: literal hao reached the shell. 好: exact cedar好 after Space. Orca: keypad Up reviewed the first captured draft, even if that draft was incorrect.",
            "XKB shows five cumulative checkpoints. Y = US y; Z = German physical Y produced z; € = right Alt+E; ´ = US International dead acute left the text unchanged; É = physical E completed é. A dot means the entire prefix missed, not necessarily the last key. Separate € and é columns check for that character anywhere at its respective checkpoint.",
        ])
        + "<h3>Compose, stage once, then recover from the terminals</h3>"
        + table(["Stage", "IME + AT", "XKB", "AT focus", "Orca before", "Guards", "Recovery", "Stage alone", "Orca after"], guarded)
        + bullets([
            "Start another pair. Click to choose the shell. Wait for an accessible entry, then give it X and AT focus. Type cedarx, select the x through AT-SPI Text, remove it by key. Activate Pinyin. Require ni preedit, a blocked F6, Escape without a commit, then hao preedit and a candidate-sized window. Space chooses 好. Repeat on the second pane with brook and the five physical keyboard steps. IME + AT combines the first pane’s edit, engine and pending-state checks.",
            "The companion cannot forward arbitrary input here. A single F6 freezes its entry. Check the current pane, editor and AT focus, inactive preedit, one unused request, exact allowed fixture and empty live terminal. Use the launcher's epoch-pinned Shells interface to send the actual UTF-8 bytes directly to the keeper, not through the host keyboard adapter. Never send Enter, CR or LF. Require both captures unchanged before staging, the exact byte receipt, a single matching prompt line and an unchanged peer afterwards.",
            "Drag the first header to the other slot. Stage alone requests the current line there with no editor. Press F8, type x, try a separate keeper write while parked, then Leave desktop. Reopen the same session still parked and press F9. Recovery requires the same keeper incarnation and shell IDs, unchanged captures, and two visible terminal lines that exchanged positions, disappeared and returned.",
            f"Compare both 210 × 29 pixel strips from the display against the controller’s own text renderer on empty prompts and after staging, swapping and restoring. Worst mean absolute channel error: {worst / 1000:.3f} of 255 (limit 0.100). When hidden, both regions must differ from both staged references by more than one level. This checks presentation, not independent glyph correctness.",
            "Create new read-only entries in reversed pane order from fresh live captures, not saved editor text. Guards combine duplicate, wrong-pane and parked packet rejection, keeper rejection of a parked write, and x plus F6 blocked on both review surfaces. AT focus checks the exact accessible text, entry snapshot and focus on both sides of recovery. Orca before and after require a single utterance containing both the pane label and whole target, no sibling draft, and activity at the private dispatcher. No audio was evaluated.",
        ])
        + f"<p>While parked, {sum(g['park_at']['exposed'] for g in trials)} nodes matched a draft across the fresh walks ({missing} inaccessible branches); {sum(g['park_at']['retired'].get('unavailable', 0) for g in trials)}/{2 * total} prior editor addresses were unreachable. The authorized keeper could still capture parked screens. Park revokes input, not access to history.</p>"
        + "<h3>Scope and replay</h3>"
        + "<p>One paired journey per host, separate Qt Widgets and Quick builds. Unchanged interactive launcher in reduced-motion mode; private 1344 × 900 Xvfb, no window manager, software rendering requested, XTEST, fresh home and session bus per host. Fcitx 5 and libime, private Orca PID view, AT-SPI and Speech Dispatcher counter with null audio. Native steps sample after 340 ms, companion steps after 290 ms; reviews drain after a 200 ms pause then sample for 500 ms after the key. Late speech may cross action boundaries. Candidate windows are inferred from mapped override-redirect geometry, not their content. These controlled short single-line prompts do not establish general shell editing, arbitrary terminal parsing, concurrent input safety, screen-reader usability or support on Wayland.</p>"
        + details("Reader, dispatcher and pixel samples by stage", observations(data))
        + details("Replay the paired private sessions", REPLAY)
    )
