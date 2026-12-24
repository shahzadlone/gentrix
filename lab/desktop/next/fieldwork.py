"""Publish the failure and replication studies as a single offline lab book."""

from html import escape as h
from statistics import median

from .report import ROOT, details, read, section, tabs
from .workflows import BUILD, CLIENTS

STUDIES = {
    "inputlab": "Typing & speech",
    "handoff": "Display loss",
    "resilience": "Crash recovery",
    "relocation": "Bay transfer",
    "endurance": "Sustained load",
    "delivery": "Exact delivery",
    "runoff": "Repeat trials",
}
CHAPTERS = {"decision": "Decision guide", **STUDIES, "reproduce": "Reproduce"}


def displays(data):
    for name in ("common", "xft", "trace", "switched"):
        for trial in data[name]["trials"]:
            stages = trial["stages"]
            assert len(stages) == 7
            label = {
                "common": "",
                "trace": " · Wayland callback",
                "switched": " · off-screen callback",
                "xft": " · 96 DPI",
            }[name]
            same = sum(
                all(
                    s[k]
                    for k in (
                        "same_window",
                        "focused",
                        "same_pty_processes",
                        "vim_prefix",
                        "vim_after_switch",
                        "codex_draft",
                        "vim_unchanged_by_pages",
                    )
                )
                for s in stages
            )
            first = sum(
                s["first_key_vim"] and s["first_key_restored"] for s in stages[1:]
            )
            clicks = sum(
                bool(r and r["draft_ok"] and r["profile_marker"] and r["same_document"])
                for s in stages
                for r in (s["work"], s["review"])
            )
            ratios = " / ".join(
                str(stages[i]["sample"]["work"]["dpr"] or "—") for i in (1, 3, 5)
            )
            ruler = stages[3]["work_ruler"]
            gray = (
                f"{ruler['intermediate']} / {ruler['samples']}"
                if ruler["transitions"] == 119
                else "No ruler"
            )
            yield [
                CLIENTS[trial["client"]] + label,
                f"{same}/7",
                f"{first}/6",
                f"{clicks}/14",
                ratios,
                gray,
            ]


def receipt(data, tables):
    for key, label in CLIENTS.items():
        counts = [
            sum(x["row"] for x in data[m][key].values())
            for m in ("baseline", "force_renderer_accessibility")
        ]
        tables[0]["rows"].append([label, *[f"{count}/5" for count in counts]])
    for step in data["events"]:
        tables[1]["rows"].append(
            [step["case"], " · ".join(step["results"]), len(step["inbox"])]
        )


def performance(row):
    epochs = row["epochs"]
    return [
        round(median(xs), 1)
        for xs in (
            [k["visible_ms"] for e in epochs for k in e["active"]["keys"]],
            [pair[1] for e in epochs for pair in e["park_recover_ms"]],
            [e["active"]["client_cpu"] for e in epochs],
            [e["settled"]["client"]["pss"] for e in epochs],
            [e["settled"]["client"]["private_dirty"] for e in epochs],
        )
    ]


def repeats(data, tables, first):
    for name, label in CLIENTS.items():
        a, b = [performance(run["clients"][name]) for run in (first, data["reverse"])]
        tables[0]["rows"].append(
            [label, *[f"{x} / {y}" for x, y in zip(a, b, strict=True)]]
        )
    for name, steps in data["edges"].items():
        label = CLIENTS[name.split("-")[0]] + (" · adapted" if "-" in name else "")
        row = [label]
        for mode in ("edges", "bare"):

            def hits(key, samples):
                return sum(s[key] == [[s["target"], s["expected"]]] for s in samples)

            steps = data[mode][name]
            row += [
                " / ".join(
                    str(hits("first", [s for s in steps if s["extra_ms"] == d]))
                    for d in (0, 50, 150)
                ),
                f"{hits('second', steps)}/12",
            ]
        tables[1]["rows"].append(row)
    for name, record in data["history"].items():
        items = record["end"]
        changes = []
        for i, key in enumerate(("vim", "vim", "agent", "agent")):
            before, after = items[i][key], items[i + 1][key]
            changes.append("Changed" if before != after else "Unchanged")
        tables[2]["rows"].append(
            [name, f"{record['line_and_column']}/{record['focused']}", *changes]
        )


def fieldwork(document, table, figure, bullets, caution):
    data = {k: read(f"{k}/results.json") for k in STUDIES}
    for backend in ("gpu", "xvfb"):
        for k in ("relocation", "endurance"):
            assert set(data[k][backend]["clients"]) == set(CLIENTS)
        assert {
            r["client"] for r in data["resilience"] if r["backend"] == backend
        } == set(CLIENTS)
    assert set(data["inputlab"]["forward"]) == set(CLIENTS)
    guides = [
        (
            "Terminal first",
            "Qt Quick",
            "Qt kept chosen Pinyin in the intended terminal. Its text adapter let Orca read a specific line rather than the entire screen. Stock Qt and Electron both handled fractional displays.",
            "A pointer-focus change recovered lost first keys in the long reader test. The text adapter still uses private Qt interfaces. Verify parked accessibility, software costs and distribution terms before selection.",
            "inputlab",
        ),
        (
            "Browser first",
            "Electron",
            "Lowest median loaded browser edit time on accelerated XWayland twice. Both Wayland pages stayed sharp. Real composition listeners fixed a wrong-terminal write in this exercise.",
            "The unmodified client sent committed text into Vim. Separate input fields improved reader output but did not establish correct word and character review. Do not ship the control path.",
            "runoff",
        ),
        (
            "Quick return",
            "Rune",
            "Lowest median time to see both headers again in each accelerated pass. Adaptive CEF with headless Ozone reproduced native-density browser detail.",
            "The terminal typed Pinyin keys literally. The inspected row was absent from our reader scan. A restored header is not a restored writer or draft.",
            "endurance",
        ),
        (
            "Lower CPU",
            "GTK 4",
            "Lowest client CPU during the accelerated mixed workload in both orders. A 96 DPI control recovered the two unusable browser surfaces.",
            "The virtual default was unreliable, changing button text lost clicks, and dead renderer pixels could look current. Test application responsiveness, not just colors.",
            "resilience",
        ),
        (
            "Custom rendering",
            "GPUI",
            "The standalone inspector exposed all five selected rows. Adaptive CEF fixed the 2× ruler. Its first accelerated memory result did not hold on repeat.",
            "Unfinished input crossed panes and a hidden keystroke reached Vim. Fix composition ownership before tuning paint. Do not infer safe terminal input from a fast selection list.",
            "handoff",
        ),
    ]
    cards = []
    for goal, client, why, risk, key in guides:
        cards.append(
            (
                goal,
                f'<div class="finding"><div class="count">{h(goal)}</div><h3>{h(client)}</h3><p>{h(why)}</p><p class="gate">{h(risk)}</p><a href="#{key}">Explore the measurements →</a></div>',
            )
        )
    body = (
        tabs("lens", cards)
        + "<h3>Keep the same runtime either way</h3>"
        + bullets(
            [
                "Keep the PTY owner independent of the desktop. It preserved 20 unsaved terminal states through desktop loss. Fresh PTYs recovered none automatically.",
                "Give every input grant a generation. Source death alone did not withdraw Focus. Reject stale queued keys and resolve composition before moving a writer.",
                "Default to a verified clone, not irreversible retirement. A truncated VM move left the original unable to boot. Distinguish “copy verified”, “destination booted” and “ownership changed”.",
            ]
        )
    )
    parts = [
        section(
            1,
            "decision",
            "Which client fits which job?",
            "Qt Quick leads the terminal-led prototype. Keep corrected Electron as the browser reference. This is a recommendation for engineering, not a shipping decision. Choose a priority to see the evidence and its strongest objection.",
            body,
        )
    ]
    builds = BUILD.split("run_study()")[0].replace("For B only: ", "").replace("For C only: ", "")
    builds += """export TRIAL_GTK=$I/gtk/run.sh
# Run each recipe in a fresh shell with the staged exports. For accelerated runs:
mkdir -m700 "$T/run"
export GENTRIX_WESTON_SOCKET="$T/run/integrated-gl"
XDG_RUNTIME_DIR="$T/run" weston -B headless --renderer=gl --no-config \\
    --width=1344 --height=900 --fake-seat --shell=kiosk -S integrated-gl -i 0 & west=$!
trap 'kill "$west" 2>/dev/null || :' EXIT
# Wait for the socket before starting a client. For Bay also see the guest
# requirements in lab/desktop/next/relocation/run.sh. Keep :191–207 free."""
    recipes = [details("Build and launch the private display", builds)]
    for i, (key, label) in enumerate(STUDIES.items(), 2):
        report = read(f"{key}/report.json")
        tables = report["tables"]
        if key == "handoff":
            tables[0]["rows"] = list(displays(data[key]))
        if key == "delivery":
            receipt(data[key], tables)
        if key == "runoff":
            repeats(data[key], tables, data["endurance"]["gpu"])
        images = [
            (
                im["caption"].split(" · ")[0].split(":")[0],
                figure(f"next/{key}/{im['file']}", im["caption"]),
            )
            for im in report["images"]
        ]
        body = ""
        if key == "handoff":
            body = (ROOT / "fieldwork.html").read_text()
        if images:
            body += tabs("capture-" + key, images)
        for block in tables:
            assert block["rows"] and all(
                len(row) == len(block["columns"]) for row in block["rows"]
            ), block["title"]
            body += (
                f"<h3>{h(block['title'])}</h3>"
                + table(block["columns"], block["rows"])
                + f"<p>{h(block['caption'])}</p>"
            )
        if report.get("findings"):
            body += bullets(report["findings"])
        body += (
            caution(*report["limits"])
            + f'<button class="ghost" data-download="{key}">Download {h(label)} · JSON ↓</button>'
        )
        parts.append(section(i, key, report["title"], report["lead"], body))
        recipes.append(details(label, report["commands"]))
    body = bullets(
        [
            "24 December 2026 · Linux x86-64. Ryzen 7 5800X, AMD RX 6800 XT. Rust PTY owner, libghostty-vt 1.0.2, Vim 9.2.1453, local Codex CLI 0.174.0. No model turn submitted.",
            "Electron 44.11.2, GTK 4.24.2 + WebKitGTK 2.54.4, Qt 6.12.1 + WebEngine 6.140.0, GPUI 0.3.0 and Rune b6c9b4de. CEF 156.0.35+gee5e2fa, Chromium 156.0.8078.149. Toolkit names below describe these specific integrations.",
            "Start from the Gentrix checkout using research/desktop-trial.md. Stage the integrated clients, selection presenters, CEF host, isolated Fcitx prefix, lavapipe, private Weston and protocol XML. Use an unprivileged test account, new output directories and no personal session. For Bay use paired offline guest images and delegated resources.",
            "The four streams ran concurrently. The follow-ups isolate individual variables, not the whole operating system. Keep absolute times local to these trials. The embedded records contain observations rather than third-party videos or private session logs.",
        ]
    ) + "".join(recipes)
    body += """<h3>Source notes</h3><p><a href="https://chromium.googlesource.com/chromium/src/+/main/content/browser/renderer_host/render_widget_host_view_base.cc">Chromium · per-window scaling</a> · <a href="https://github.com/chromiumembedded/cef/blob/master/libcef/browser/osr/render_widget_host_view_osr.cc">CEF · screen information</a> · <a href="https://github.com/WebKit/WebKit/blob/main/Source/WebKit/UIProcess/API/gtk/WebKitWebViewBase.cpp">WebKit · internal scaling</a> · <a href="https://bugs.webkit.org/show_bug.cgi?id=332681">Related GTK 3 report</a>. These explain hypotheses, not equivalence to the measured binaries. The GTK 3 issue describes a different API and symptom.</p>"""
    parts.append(
        section(
            len(CHAPTERS),
            "reproduce",
            "Repeat the lab",
            "Use the controls above offline. Only the optional source links and new runs need anything beyond this file.",
            body,
        )
    )
    return document(
        "Failure trials",
        "Under load",
        "Five desktop clients. One question: after a display disappears, a page dies or a transfer stalls, can you safely keep working?",
        parts,
        CHAPTERS,
        data,
        [
            ("5", "desktop clients"),
            ("126", "display stops"),
            ("20", "desktop kills"),
            ("360", "rapid recoveries"),
        ],
        figure(
            "next/handoff/qt.webp",
            "Qt Quick · 2× output, just before removal. Two live browser documents and a Vim buffer share the workspace.",
        ),
        css=(ROOT / "fieldwork.css").read_text(),
        script=(ROOT / "fieldwork.js").read_text(),
    )
