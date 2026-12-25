"""Offline Pinyin measurements. Only the shared-lease runs cover every host."""

from base64 import b64encode
from pathlib import Path

from matrix.report import NAMES

HERE = Path(__file__).resolve().parent
ARMS = ("forward", "reverse")


def anchored(sample):
    if len(sample["popup"]) != 1:
        return False
    x, y, w, _ = sample["popup"][0]
    cx, cy = sample["point"]
    return abs(x - min(cx, 1344 - w)) <= 4 and 0 <= y - cy <= 32


def compose(r):
    return (
        r["stage"] == "complete"
        and r["left_engine"] == r["right_engine"] == "pinyin"
        and all(
            r[k]["text"] == text
            and r[k]["layout"] == text + letters
            and ["preedit", letters] in r[k]["events"]
            and bool(r[k]["popup"])
            for k, text, letters in [
                ("ni", "maple", "ni"),
                ("hao", "maple", "hao"),
                ("second", "bay2", "ni"),
                ("choose", "bay2", "hao"),
            ]
        )
        and all(
            r[k]["text"] == r[k]["layout"] == text
            and not r[k]["popup"]
            and r[k]["action"] is None
            for k, text in [
                ("escape", "maple"),
                ("space", "maple好"),
                ("clear", "bay2"),
                ("first", "bay2好"),
            ]
        )
    )


def routed(r):
    return (
        r["stage"] == "complete"
        and r["late"] == "focus"
        and r["stale"] == "stale"
        and r["recover"] == "f8"
        and all(
            r[k] == "accepted"
            for k in ("save", "right_save", "park_save", "latin_save")
        )
        and not r["writes"]
        and not any(r["prompts"])
        and all(
            r[k]["focus"] and not r[k]["popup"]
            for k in ("closed", "switch", "park", "hidden", "end")
        )
        and r["switch"]["drafts"] == ["maple好", "bay"]
        and r["digit"]["text"] == "bay2"
        and r["f8"]["action"] == "park"
        and r["park"]["drafts"] == r["hidden"]["drafts"] == ["maple好", "bay2好"]
        and r["resumed"]["layout"] == r["resumed"]["text"] == "bay2好"
        and not r["resumed"]["popup"]
        and r["returned"]["text"] == "maple好"
        and r["end"]["drafts"] == ["maple好", "bay2好z"]
    )


def deferred(r):
    return (
        compose(r)
        and routed(r)
        and all(anchored(r[k]) for k in ("second", "moved", "next", "choose", "held"))
        and r["second"]["point"] == r["moved"]["point"]
        and abs(r["choose"]["point"][0] - r["second"]["point"][0]) == 128
        and r["held"]["layout"] == r["choose"]["layout"]
        and r["applied"]["text"] == "bay2好"
        and not r["applied"]["popup"]
    )


def metric(data, name):
    runs = [data[arm][name] for arm in ARMS]
    ok = sum(compose(r) and routed(r) for r in runs)
    held = sum(deferred(data[k][name]) for k in ("defer-left", "defer-right"))
    return (
        f"{ok}/2 · {held}/2",
        "Shared GTK edit · deferred split control",
        ok != 2 or held != 2,
    )


def image(file, label):
    src = b64encode((HERE / file).read_bytes()).decode("ascii")
    return f'<figure><img loading="lazy" style="max-width:100%;height:auto" src="data:image/webp;base64,{src}" alt="{label}"><figcaption>{label}</figcaption></figure>'


def coord(sample):
    return " / ".join(f"{x},{y}" for x, y, _, _ in sample["popup"]) or "—"


def section(data, table, bullets, details):
    runs = [data[a][n] for a in ARMS for n in NAMES]
    complete = [r for r in runs if r["stage"] == "complete"]
    held = [data[a][n] for a in ("defer-left", "defer-right") for n in NAMES]
    rows = []
    for key, name in NAMES.items():
        pair = [data[a][key] for a in ARMS]

        def score(test, pair=pair):
            return f"{sum(r['stage'] == 'complete' and test(r) for r in pair)}/2"

        rows.append(
            [
                name,
                score(compose),
                score(routed),
                score(lambda r: anchored(r["ni"]) and anchored(r["second"])),
                score(lambda r: anchored(r["moved"])),
                score(lambda r: anchored(r["next"])),
                f"{sum(deferred(data[k][key]) for k in ('defer-left', 'defer-right'))}/2",
                " / ".join(
                    r["blur"]["text"].removeprefix("maple好") or "∅"
                    if "blur" in r
                    else r["stage"]
                    for r in pair
                ),
            ]
        )
    native = []
    for key, r in data["native"].items():
        d = data["delay"][key]
        native.append(
            [
                NAMES[key],
                r["engine"] or "—",
                coord(r["ni"]),
                repr(r["ni"]["text"]),
                repr(r["escape"]["text"]),
                repr(r["space"]["text"]),
                repr(d["settled"]["text"]),
                repr(r["latin"]["text"]),
            ]
        )
    direct = data["handoff"]
    q = data["immediate"]["qt"]
    return (
        f"<p><strong>{sum(map(compose, runs))}/{len(runs)} composition sequences and {sum(map(routed, runs))}/{len(runs)} routing checks passed.</strong> The list followed a moving divider immediately in {sum(anchored(r['moved']) for r in complete)}/{len(complete)} completed runs. These are live matrix releases with a shared, instrumented GTK 3 entry above one projected draft, not fifteen native text controls.</p>"
        + table(
            [
                "Host",
                "Compose",
                "Routing",
                "Initial L + R",
                "After move",
                "After h",
                "Deferred",
                "Blur suffix · raw / Esc",
            ],
            rows,
        )
        + image(
            "ni.webp",
            "Qt host, GTK entry: ni is highlighted after maple. The list starts under the insertion point.",
        )
        + image(
            "moved.webp",
            "Reverse run: Review shifted left by 128 px while ni was pending. The list stayed behind.",
        )
        + bullets(
            [
                "Two private Xvfb seats, 1344×900, scale 1, software rendering requested, fresh homes and session buses. Local Fcitx 5.1.25, Chinese addons 5.1.16 and libime 1.1.18; no cloud suggestions. XTEST to focused windows. Four live Vim/Codex fixture pairs per seat. Each order shares one engine; neither order nor engine learning is randomized.",
                "Start with maple / bay. Require GTK preedit signals, the inline layout, unchanged committed text and a mapped list. Escape must clear ni without bubbling to dismiss. Space selects 好 from hao. After focus leaves pending ma, reject the unfocused snapshot; check the saved left value. Host 2 selects Review. Type 2 as a leakage sentinel, repeat ni, move the divider, add h, cancel, then select 好 with 1. Empty blur suffix means no extra text.",
                "Forward leaves ma pending on blur and F8; reverse sends Escape first on both boundaries and reverses release order. An extra ma in the old field is a real local edit on blur, not evidence it reached Review. F8 samples the field before teardown; the harness then closes the lease and parks the workspace. Require z while parked to leave drafts untouched, host F8 to recover, old generation rejected, fresh Latin z only in Review, original left value on return and no broker PTY writes or prompts.",
                f"With pending ma, the list was still mapped at the F8 snapshot in {sum(bool(r['f8']['popup']) for r in data['forward'].values() if 'f8' in r)} forward runs. After teardown it remained at park in {sum(bool(r['park']['popup']) for r in complete)} runs. This tests explicit withdrawal, not suspend-in-place or physical keyboard timing.",
                "Anchor test: one mapped override-redirect root window 136–829 px wide and 13–339 high, x within 4 px of the insertion origin (allow right-edge clamping), y within 32 px below the layout baseline box. Use the committed UTF-8 offset in GTK’s displayed Pango layout, not the end of preedit. This is a geometry heuristic, not candidate OCR. Sample after 160 ms; split 560→688 forward, 560→432 reverse. Both Qt host repeats also sample after another second. The next key can refresh the anchor; it does not repair the intervening frame.",
                f"Focus control: activating immediately after X focus in the Qt pilot reported {q['left_engine']} and ni produced {q['ni']['text']}. Main arms allow 350 ms for input-context registration before activation and sample the engine 140 ms later. This is a timing comparison, not a readiness protocol. Main arms disable the engine before host 2 and select Pinyin on Review. Without either mode command, {sum(r.get('digit', {}).get('text') == 'bay2' for r in direct.values())}/{len(direct)} targeted switches produced bay2 ({', '.join(NAMES[k] for k in direct)}).",
            ]
        )
        + f"<h3>Keep the editor still during composition</h3><p>{sum(map(deferred, held))}/{len(held)} follow-up journeys kept the candidates aligned and passed the edit and routing checks. While ni was active, hold the resize. On Escape apply it, then start hao at the new position. While hao is active request 528 then 560 px. Keep only the last request, apply it after candidate 1 commits, and verify the new field geometry, text and subsequent park.</p>"
        + image(
            "choose.webp",
            "Qt host · deferred left move. The next composition starts at the moved field.",
        )
        + "<p>This defers the actual layout, not just paint. It avoids the stale interval but does not reposition an active popup. Show a pending divider and keep cancellation available. The fixture compares displayed and committed strings; use explicit composition lifecycle events in production, not this shortcut.</p>"
        + "<h3>Standalone toolkit controls</h3><p>Separate effects editors, not the release workspaces. The table shows the latest EDIT receipt, not the contents of an IME buffer. Empty quotes mean empty text; — means no engine name or no list. Coordinates are root pixels. Each run first types and erases x. After Escape, clear residual letters before hao. Sample 280 ms after Space, then disable Pinyin and type z. The longer sample is an independent reverse-order run, before disabling the engine.</p>"
        + table(
            [
                "Control",
                "Engine",
                "ni list x,y",
                "ni",
                "Esc",
                "Space",
                "+1.28 s",
                "After z",
            ],
            native,
        )
        + image(
            "swing.webp",
            "Swing: the candidate list and preedit opened below the 840×420 window, not under Message.",
        )
        + "<p>A correct final string alone does not prove a timely commit. Tk’s literal letters do not establish whether the engine or the widget failed. No extrapolation to untested native controls, Wayland, mixed DPI, a system input profile or real accounts.</p>"
        + image(
            "electron-settled.webp",
            "Electron after 1.28 s: 好 is already visible. The control’s EDIT channel did not report it even on engine exit; the next Latin key reported 好z.",
        )
        + details("Reproduce the isolated IME runs", COMMANDS)
    )


COMMANDS = """From the repository root with the matrix staging directory in M and the matrix runtime exports (TRIAL_ELECTRON, HISTORY_LAVAPIPE, TK_LIBRARY, PATH, LD_LIBRARY_PATH, PYTHONPATH). Requires private Xvfb, xauth, D-Bus, bwrap, gtk-query-immodules-3.0, Python GI / Xlib / Pillow / dbus, GTK 3 and 4, Qt6Widgets development files, a JDK and Noto CJK. Keep :781 and :782 free. Use fresh output directories.

# ACCESS_PREFIX is an extracted usr tree: Fcitx 5, GTK/Qt plugins,
# Chinese addons, libime, marisa, opencc, xcb-imdkit and yoga.
# Use distribution-verified packages; e.g. bsdtar -C "$deps" -xf "$archive" usr
export ACCESS_PREFIX="$deps/usr"
set -eu
lab=lab/desktop/resilience/ime
out=$(mktemp -d)
bash "$lab/run.sh" "$M" "$out/immediate" immediate qt
bash "$lab/run.sh" "$M" "$out/native" native
bash "$lab/run.sh" "$M" "$out/forward" forward & pid=$!
bash "$lab/run.sh" "$M" "$out/reverse" reverse
wait "$pid"
bash "$lab/run.sh" "$M" "$out/defer-right" defer-right & pid=$!
bash "$lab/run.sh" "$M" "$out/defer-left" defer-left
wait "$pid"
# Retain the alternate visit order separately from the exact reverse.
bash "$lab/run.sh" "$M" "$out/alternate" delay electron tk swing qt gtk
bash "$lab/run.sh" "$M" "$out/delay" delay electron qt swing tk gtk
bash "$lab/run.sh" "$M" "$out/handoff" handoff qt gtk electron
python3 "$lab/collect.py" "$out"
# Inspect results.json and the four WebPs. Keep logs and scratch private."""
