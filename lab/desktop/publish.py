"""Build the offline desktop reports from recorded runs. Standard library only."""

import argparse
import base64
import csv
import io
import json
import math
import re
from html import escape as h
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESEARCH = ROOT / "research"
DESIGN = ROOT / "design"
CHAPTERS = {
    "baseline": "First launch",
    "motion": "Live resize",
    "terminal": "Terminal",
    "browser": "Browser",
    "workspace": "Workspace",
    "input": "Input & scale",
    "decision": "Next build",
}
HOSTS = {"rune": "Rune + CEF", "electron": "Electron", "gtk": "GTK + WebKit", "qt": "Qt Quick"}
NAMES = {
    "electron": "Electron",
    "qt": "Qt Quick",
    "gtk": "GTK + WebKit",
    "rune": "Rune · poll",
    "poll60": "Poll · 60",
    "stream": "Stream · 30",
    "fast": "Stream · 60",
    "texture": "DMA-BUF · 60",
    "fast-mailbox": "Stream · MB",
    "texture-mailbox": "DMA-BUF · MB",
}
DISPLAYS = {"gpu": "GPU · XWayland", "wayland": "Nested Wayland", "x11": "X11 · Xvfb"}
VERSIONS = (
    "Linux 7.3.8-1-cachyos · Ryzen 7 5800X · Rust 1.100 · Rune b6c9b4d · CEF 156.0.35 / "
    "Chromium 156.0.8078.149 · Electron 44.11.2 · GTK 4.24.2 / WebKitGTK 2.54.5 · "
    "Qt 6.12.1 / WebEngine 6.140.0 · Xvfb 26.1 · Weston 15.0.1"
)
RAW = {"baseline": (HERE / "results.csv").read_text(), "names": NAMES}
for key in (
    "motion",
    "cef/faults",
    "terminal/results",
    "workspace/results",
    "browser/results",
    "input/results",
    "terminal/vim",
):
    RAW[key.split("/")[0] if key.endswith("/results") else key.split("/")[-1]] = json.loads(
        (HERE / f"{key}.json").read_text()
    )
REPORTS = {
    key: json.loads((HERE / key / "report.json").read_text())
    for key in ("terminal", "browser", "workspace", "input")
}
RAW["protocols"] = REPORTS
SHELL = list(csv.DictReader(io.StringIO(RAW["baseline"])))
TRIAL, WORKSPACE = (RESEARCH / "desktop-trial.md").read_text().split("\n## Integrated workspace\n")
COMMANDS = re.findall(r"```sh\n(.*?)```", TRIAL, re.DOTALL)


def targets(s):
    return [round(s["start"] + (s["end"] - s["start"]) * n / 24) for n in range(1, 25)]


def validate():
    if len(COMMANDS) != 3 or len(SHELL) != 32:
        raise ValueError("Missing baseline or reproduction block")
    for backend, runs in RAW["motion"].items():
        names = (
            set(NAMES)
            if backend == "gpu"
            else set(NAMES) - {"texture", "texture-mailbox", "fast-mailbox"}
        )
        assert sorted((r["client"], r["round"]) for r in runs) == sorted(
            (n, i) for i in [1, 2, 3] for n in names
        )
        for r in runs:
            assert r["final_clicks"] and len(r["steps_ms"]) == len(r["sweeps"]) == 3
            if backend == "gpu":
                assert r["drm_gfx_ms"] > 0 and r["unreadable"] == 0
                if r["client"].startswith("texture"):
                    assert all(f"PAINT {role} dma-buf" in r["renderer"] for role in ("work", "review"))
            for s in r["sweeps"]:
                assert len(s["issued"]) == 24 and s["samples"] and s["duration_ms"] >= 400
                assert {x for _, x in s["samples"]} <= {s["start"], None, *targets(s)}
                s["targets"] = targets(s)
    assert len(RAW["faults"]) == 14
    for row in RAW["faults"]:
        expected = row["mode"] != "default" or row["client"] != "fast"
        assert (row["result"] == "pass") == expected
        if expected:
            test = row["observations"]
            assert all(
                test[k]
                for k in (
                    "login",
                    "devtools",
                    "same_page",
                    "keyboard",
                    "renderer_exit",
                    "isolated_sibling",
                )
            )
            assert not test["old_work_header_visible"] and test["download_bytes"] == 28
        else:
            assert "stale renderer" in row["result"] and "RENDERER_EXIT work 2" in row["diagnostics"]
    for report in REPORTS.values():
        assert all(len(row) == len(report["columns"]) for row in report["rows"])


def data(path, mime):
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def figure(name, caption):
    img = data(HERE / name, "image/" + name.split(".")[-1])
    return (
        f'<figure><button aria-label="Enlarge: {h(caption)}"><img src="{img}" alt="{h(caption)}"></button>'
        f"<figcaption>{h(caption)}</figcaption></figure>"
    )


def gallery(*items):
    return '<div class="gallery">' + "".join(figure(*item) for item in items) + "</div>"


def table(columns, rows, numeric=False, best=None):
    style = "data" if numeric else ""
    parts = [
        f'<div class="table {style}" tabindex="0" role="region" aria-label="{h(columns[0])} comparison, scroll for more columns"><table><thead><tr>'
    ]
    parts.extend(f'<th scope="col">{h(c)}</th>' for c in columns)
    parts.append("</tr></thead><tbody>")
    for row in rows:
        parts.append("<tr>")
        for i, cell in enumerate(row):
            color = ' class="best"' if best and best.get(i) == cell else ""
            parts.append(f"<td{color}>{h(str(cell))}</td>")
        parts.append("</tr>")
    return "".join(parts) + "</tbody></table></div>"


def choices(key, panels):
    btns, blocks = [], []
    for i, (display, content) in enumerate(panels.items()):
        name = key + "-" + display
        btns.append(
            f'<button aria-pressed="{str(i == 0).lower()}" aria-controls="{name}" data-display="{display}">{DISPLAYS[display]}</button>'
        )
        blocks.append(f'<div id="{name}"{" hidden" if i else ""}>{content}</div>')
    return (
        '<div class="line"><div class="toggle" role="group" aria-label="Choose display for '
        + CHAPTERS[key]
        + '">'
        + "".join(btns)
        + '</div><span class="caption">Choose a display</span></div>'
        + "".join(blocks)
    )


def chapter(key, title, intro, body):
    n = list(CHAPTERS).index(key) + 1
    return (
        f'<section id="{key}"><div class="count">0{n} &nbsp; / &nbsp; {h(CHAPTERS[key])}</div>'
        f'<h2>{h(title)}</h2><p class="deck">{h(intro)}</p>{body}</section>'
    )


def bullets(entries, cls="findings"):
    return f'<ul class="{cls}">' + "".join(f"<li>{h(item)}</li>" for item in entries) + "</ul>"


def caution(*items):
    return '<div class="notes"><h4>What this cannot prove</h4>' + bullets(items, "limits") + "</div>"


def export(key, label):
    return f'<button class="ghost" data-download="{key}">{h(label)} ↓</button>'


def method(key, versions, reproduce):
    extra = {
        "browser": export("faults", "CEF fault records"),
        "terminal": export("vim", "Vim byte trace"),
    }
    return (
        "<details><summary>Test environment &amp; reproduction</summary>"
        f'<p>{h(versions)}</p><pre>{h(reproduce.strip())}</pre></details><div class="evidence">'
        + export(key, "Launch samples · CSV" if key == "baseline" else "Observations · JSON")
        + extra.get(key, "")
        + "</div>"
    )


def baseline(brief):
    panels = {}
    for display in ("wayland", "x11"):
        rows, extended = [], []
        for key, title in HOSTS.items():
            runs = [r for r in SHELL if r["client"] == key and r["backend"] == display]
            assert len(runs) == 4

            def mid(field, samples=runs):
                return median(float(r[field]) for r in samples)

            rows.append(
                [title]
                + [
                    round(mid(c))
                    for c in ("shell_ms", "pages_ms", "split_ms", "shell_pss_mib", "pages_pss_mib")
                ]
            )
            echoes = sorted(float(r[f"echo_{i}_ms"]) for r in runs for i in range(1, 13))
            extended.append(
                [
                    title,
                    f"{median(echoes):.1f} / {echoes[math.ceil(0.95 * len(echoes)) - 1]:.1f}",
                    f"{mid('recover_ms'):.1f}",
                    f"{mid('reattach_ms'):.1f}",
                    f"{mid('reopen_ms'):.1f}",
                    f"{mid('shell_processes'):g} → {mid('pages_processes'):g}",
                ]
            )
        content = table(
            [
                "Desktop",
                "First shell · ms",
                "Add pages · ms",
                "Split · ms",
                "Shell · MiB",
                "With pages · MiB",
            ],
            rows,
            True,
            {i: min(row[i] for row in rows) for i in range(1, 6)},
        )
        if not brief:
            content += table(
                [
                    "Desktop",
                    "Echo p50 / p95 · ms",
                    "Unhide · ms",
                    "Reattach · ms",
                    "Reopen · ms",
                    "Processes",
                ],
                extended,
                True,
            )
        panels[display] = content
    body = (
        choices("baseline", panels)
        + """<p class="caption">Medians of four launch pairs per cell. Green: lowest value per column. Add pages starts at the browser request. Memory is process-tree PSS, not peak usage.</p>"""
    )
    if not brief:
        body += gallery(
            ("overlay.png", "The overlay took clicks on both sides of the divider."),
            ("browser-loss.png", "The CEF host stopped. The Rust-owned shell stayed connected."),
        )
        body += bullets(
            [
                "One Rust owner started /bin/sh on a real PTY before timing. We timed the first visible ASCII output in the desktop, not starting a shell or loading a terminal engine. Profiles and frame files lived on tmpfs. No cache flush between runs.",
                "Work and Review used the same loopback origin, separate cookies and local storage. Real clicks created two drafts. A seam-spanning overlay intercepted both clicks. A scripted action reached only the original Work document.",
                "After a split, twelve sequential PTY echoes and a 100 ms hide, both documents and drafts remained clickable. Replacing the desktop preserved the unfinished command and shell PID. Reopening the profiles checked persistent storage, not restoration of unsent form contents.",
                "All 32 pairs passed. Only Rune had a separate browser-host kill in this round. Its shell survived eight out of eight. This is different from losing one page renderer.",
                "The first Rune X11 page pair needed 521 ms. Electron needed background throttling disabled for both siblings to advance and logged a GLib assertion on exit. GTK used Cairo after a virtual Vulkan surface failure. Qt and Electron logged transient graphics errors.",
            ]
        )
        body += caution(
            "Echo covers 48 observations per cell with nearest-rank p95. It includes PTY, pipes, client display and framebuffer polling, not physical keystrokes or scan-out. Unhide stops at visible pixels, with clicks checked separately.",
            "The first series requested software rendering. PSS shares common pages proportionally and excludes the driver, displays, PTY owner and any processes no longer traceable as descendants. GTK includes Python and a package launcher. Small samples cannot establish startup tails.",
        )
        body += method(
            "baseline",
            VERSIONS,
            "Original series: revision 158309f, disposable unprivileged host. Install C++20, Qt development tools, GTK/WebKit 6 GI, X11 utilities, D-Bus, Pillow and python-xlib. Obtain the Linux x64 minimal CEF distribution 156.0.35+gee5e2fa and set CEF_ROOT. Use ONLY private displays; the driver moves the pointer and captures the screen.\n\n"
            + "\n".join(COMMANDS[:2]),
        )
    return chapter(
        "baseline",
        "A fast shell, a different browser trade-off.",
        "Rune showed the shell first and used the least memory until the browsers opened. With two live pages, Electron had the smallest measured footprint on both displays.",
        body,
    )


REPLAY = """<div class="box"><div class="line"><h3>Replay the divider</h3><small>Round 01 · 550 → 730 px</small></div>
<p class="caption">Drag the time slider or play at one-eighth speed. Each bar shows the last sampled seam, not interpolated frames. The dashed line marks the latest request.</p>
<div class="range"><button class="primary" id="play">Play · ⅛×</button><input type="range" min="0" max="400" id="scrub" aria-label="Sweep time in milliseconds"><output id="stamp" for="scrub"></output></div>
<div id="lanes" class="lanes"></div><template id="lane"><div class="lane"><span></span><div class="track"><div class="left"></div><div class="guide"></div></div><span></span></div></template>
<div class="legend"><span>Work</span><span>Review</span><span>┊ Requested</span><span>Hatched · no clean boundary</span></div></div>"""


def motion(brief):
    panels = {}
    for display in DISPLAYS:
        rows = []
        for name, title in NAMES.items():
            runs = [r for r in RAW["motion"][display] if r["client"] == name]
            if not runs:
                continue
            sw = [s for r in runs for s in r["sweeps"]]
            visible = median(len({w for _, w in s["samples"]} - {s["start"], None}) for s in sw)
            missing = sum(w is None for s in sw for _, w in s["samples"]) / sum(
                len(s["samples"]) for s in sw
            )
            row = [
                title,
                f"{median(x for r in runs for x in r['steps_ms']):.1f}",
                f"{visible} / 24",
                f"{missing:.1%}",
                f"{median(s['settle_ms'] for s in sw):.1f}",
            ]
            if not brief:
                row.extend(
                    [
                        f"{sum(r['outer_covered'] for r in runs)} / 3",
                        f"{median(r['drm_gfx_ms'] for r in runs):.1f}",
                    ]
                )
            rows.append(row)
        cols = ["Host / bridge", "Step · ms", "Widths seen", "No seam", "Settle · ms"]
        if not brief:
            cols += ["Edges intact", "DRM gfx · ms"]
        panels[display] = table(cols, rows, True)
    body = (
        choices("motion", panels)
        + """<p class="caption">Three runs per variant. Median of nine steps and nine sweeps. Widths seen counts requested positions observed during a 400 ms sweep. No seam is the share of all samples without two clean color runs. Settle is additional time to the final width.</p>"""
    )
    body += REPLAY if not brief else ""
    body += bullets(
        [
            "Poll reads frame files every 33 ms. Stream delivers the latest pixels from a pipe and holds the previous pair until both sizes match. 30 and 60 are CEF frame caps, not observed frame rates. DMA-BUF uses a GPU texture followed by CPU readback. MB requests mailbox presentation in a separate follow-up.",
            "On the GPU path, Electron showed all 24 requested widths but missed the outermost column. Qt Quick showed 20, with intermittent broken seams. Stream · 60 showed 11 without broken seams. The texture path did not improve that count.",
        ]
    )
    if not brief:
        body += bullets(
            [
                "Each run opened two local profiles, made a draft and timed three separate steps to 650, 430 and 550 px. Three sweeps followed: 550 → 730 → 370 → 610. We issued widths at a target 60 Hz, sampled roughly every 3 ms, then checked both document IDs, viewport sizes, click paths and the original Work draft. All 72 timed runs reached their final widths and passed the click checks.",
                "A clean seam requires uninterrupted header colors on a horizontal scan line. The detector trims eight pixels per outer edge. Edges intact checks the two outermost pixels separately at startup. A missing seam could be a stale size, a gap, a tear or a blank pane. A zero width count does not mean nothing moved.",
                "The GPU run used a Radeon RX 6800 XT, Mesa 26.3.1, Weston GL and rootful XWayland. Rune logged Vulkan; both texture callbacks reported DMA-BUF. The helper imported each buffer via EGL, copied to its own framebuffer, read back to CPU and streamed to Rune. Full-pair payload: 2,112,000 bytes before conversion. This is not zero-copy.",
                "DRM gfx is median graphics-engine time across matched client file descriptors during three sweeps, not wall time, total GPU cost or utilization. All GPU runs showed device activity. Nested Wayland used Weston Pixman on Xvfb; despite software requests, Rune process trees still showed DRM work. X11 used plain Xvfb. Do not pool these paths.",
            ]
        )
        body += caution(
            "The driver issued width commands, not pointer motion. No physical monitor, native GPU Wayland, damage-only transport or power measurements. Clicks were checked after settling. While sizes disagree the stream prototype declines pointer input. The replay shows observations, not recreated page content or display FPS.",
            "Three rotating rounds per main configuration. Mailbox was a separate two-variant block after a renderer-loss failure. A smaller step time alone can hide poor intermediate geometry.",
        )
        body += method(
            "motion",
            VERSIONS
            + " · updated clients, C++20, EGL, GL, DRM development headers, Xwayland and glxinfo",
            "Use the launch setup with the updated clients, then these commands in the same shell. Never target an existing desktop.\n\n"
            + COMMANDS[2],
        )
    return chapter(
        "motion",
        "What happens between clicks?",
        "The old Rune bridge often showed no complete intermediate split. An event-driven pair of frames removed that gap on the GPU, but still followed fewer positions than Qt or Electron.",
        body,
    )


IMAGES = {
    "workspace": [
        ("workspace/checks.webp", "Electron · Linux checks landed in the bottom-right pane."),
        ("workspace/inbox.webp", "WebKitGTK · Inbox after the swap and tab round trip."),
    ],
    "input": [
        ("input/gtk-125.png", "GTK · fractional scale and text entry."),
        ("input/rune-125.png", "Original Rune bridge · the page and painted scales differed."),
    ],
    "browser": [
        ("browser/qt-draft.png", "Qt Widgets · human input resumed in the same document."),
        ("browser/gtk-console.png", "WebKitGTK · the inspector console addressed one page."),
    ],
}


def fault_section(brief):
    rows = []
    for mode, client in [
        ("default", "fast"),
        ("mailbox", "fast"),
        ("default", "texture"),
        ("mailbox", "texture"),
        ("xvfb", "rune"),
        ("xvfb", "fast"),
    ]:
        runs = [r for r in RAW["faults"] if r["mode"] == mode and r["client"] == client]
        rows.append(
            [
                NAMES[client],
                "Xvfb" if mode == "xvfb" else "GPU · " + mode,
                f"{sum(r['result'] == 'pass' for r in runs)} / {len(runs)}",
            ]
        )
    html = """<h3>Can a dead page still look live?</h3><p>Yes. In Rune, CEF reported the Work crash and Review answered a click. With the default GPU stream, the display still showed the old Work page in all three trials. Requesting mailbox presentation passed three times. That narrows the investigation; it does not establish a fix.</p>"""
    if brief:
        return html
    return (
        html
        + gallery(
            ("cef/presentation.png", "Failed · the Work renderer is gone, but its last frame remains."),
            (
                "cef/review.png",
                "Passed · an explicit warning replaces Work. Review still accepts clicks.",
            ),
        )
        + table(["Rune bridge", "Display policy", "Visible failure state + live sibling"], rows)
        + """<p>Separate CEF protocol: local HttpOnly sign-in, a protected 28-byte download checked byte for byte, a DevTools protocol title and path read, one Work-only action, one ASCII “q” via XTEST and a deliberate Work renderer crash. No debugging socket or visible inspector here. Review had to retain its document, have no action and remain signed out.</p><p>The original stream left stale pixels. The revised sidecar sends explicit loss to the shell, which removes the page rather than reloading it. The visible-state gate checks loss of the Work header and survival of the Review header. Each failed run reached that final assertion. Controls on Xvfb passed. No draft recovery is implied.</p>"""
    )


def independent(key, brief):
    r = REPORTS[key]
    body = table(r["columns"], r["rows"])
    if not brief:
        if key in IMAGES:
            body += gallery(*IMAGES[key])
        body += bullets(r["findings"])
    else:
        body += {
            "terminal": "<p>All five agreed at the Vim checkpoints. With DEC 2027 requested Ghostty used two columns for both Unicode probes. Its same-build snapshot resumed a split UTF-8 character in five of five trials. These are parser tests, not rendering speed.</p>",
            "workspace": "<p>Both restored the split ratio and followed Linux checks to its exact pane. Electron restored a 610 px pane at 604 px; WebKitGTK restored 615 px exactly. This is the web study, not a running agent service.</p>",
            "browser": "<p>Each real inspector addressed the correct page. All three lost the crashed page’s unsaved draft. These are local accounts and separate adapters, including Qt Widgets, not Qt Quick or provider sign-in.</p>",
            "input": "<p>¹ Qt and Electron needed forced renderer accessibility. This used virtual displays at two DPI settings, not a move between physical monitors. A later Rune bridge delivered one ASCII key, not composition or a page accessibility tree.</p>",
        }[key]
    if key == "browser":
        body += fault_section(brief)
    if not brief:
        if key == "input":
            body += "<p>The input series used the original clients at 158309f. The later Rune bridge passed a single ASCII character through CEF. That does not supply composition, Tab traversal, accurate page scale or an accessibility tree.</p>"
        body += caution(*r["limits"]) + method(key, r["versions"], r["reproduce"])
    return chapter(key, r["title"], r["verdict"], body)


def decision(brief):
    body = table(
        ["Candidate", "Keep it for", "What could rule it out"],
        [
            [
                "Qt Quick + WebEngine",
                "Native comparison with integrated Chromium and a Rust runtime.",
                "Re-test the Widgets journey in Quick. Resolve text entry, accessibility activation, packaging and license obligations.",
            ],
            [
                "Electron",
                "Browser behavior, text entry and the real workspace reference.",
                "Heavier shell startup, hidden-page work, stale layout and update footprint.",
            ],
            [
                "Rune + CEF",
                "Low-cost shell startup and independent browser-host failure.",
                "Require reliable presentation, IME, page semantics and accurate physical coordinates before adding more workspace UI.",
            ],
            [
                "GTK + WebKitGTK",
                "Linux input, accessibility and native integration.",
                "Check restored profile identity before signing out. Re-test drag behavior without Cairo and the Python launch wrapper.",
            ],
        ],
    )
    body += "<h3>One scenario to decide the next step</h3>" + bullets(
        [
            "Use the same Rust-owned PTY and libghostty-vt state in every candidate. Run Vim, follow live output and reconnect mid-character without changing the writer. Check actual memory, input-to-present latency and idle cost in packaged builds.",
            "While composing text, move the divider between real monitors at unequal scales. Read the terminal and both browser panes with Orca. Test an IBus or Fcitx candidate window, keyboard-only traversal and revocation during a navigation.",
            "Park the tab, kill one renderer and replace the desktop. Require visible failure, no automatic resubmission, no renewed agent grant, no cross-profile content and an uninterrupted shell. Verify a signed upgrade and rollback.",
        ]
    )
    if not brief:
        body += """<h3>Distribution matters</h3><p>Rune and Electron use permissive framework terms, but neither removes Chromium, codec or bundled asset obligations. CEF is BSD-3-Clause. Check Qt module-by-module for commercial or LGPL/GPL conditions, including replacements, notices and covered source. GTK and WebKitGTK also carry library and dependency obligations. No installer or license path was qualified here.</p><p class="caption">Project sources: github.com/shahzadlone/gentrix · lab/desktop · research/desktop.md · research/browser-hosts.md · research/desktop-trial.md. No external requests are required to read this report.</p>"""
    return chapter(
        "decision",
        "One workspace, common tests.",
        "These early trials cover four clients. The ongoing evaluation includes Electron, GPUI, GTK 4, Qt Quick and Rune. Keep Rust in charge of session state and qualify each desktop independently.",
        body,
    )


def embedded_fonts():
    fonts, notices = [], []
    for family, file in [
        ("Inter", "inter"),
        ("CommitMono", "commit-mono"),
        ("Funnel Display", "funnel-display"),
    ]:
        directory = DESIGN / "fonts"
        url = data(directory / (file + ".woff2"), "font/woff2")
        fonts.append(
            f"@font-face{{font-family:'{family}';src:url({url}) format('woff2');font-weight:100 900;font-display:swap}}"
        )
        notices.append(
            f"<h3>{family}</h3><pre>{h((directory / (file + '-LICENSE.txt')).read_text())}</pre>"
        )
    return fonts, notices


def render(brief):
    title = "Decision brief" if brief else "Field report"
    label = "Desktop brief" if brief else "Desktop lab"
    intro = (
        "Early desktop measurements, not a selection. Rune had the fastest first frame in this workload. Browser input and recovery reveal different trade-offs."
        if brief
        else "We opened two browsers beside a shell, dragged the divider and killed a renderer. Then we checked what a user could still see, type and recover."
    )
    parts = [
        baseline(brief),
        motion(brief),
        *(independent(key, brief) for key in REPORTS),
        decision(brief),
    ]
    stats = [("32 pairs", "Launch and reconnect"), ("216 sweeps", "Two live browser panes"),
             ("5 profiles", "Vim and terminal replay"), ("14 faults", "CEF renderer-loss trials")]
    return document(title, label, intro, parts, CHAPTERS, RAW, stats,
                    figure("workspace/inbox.webp", "Gentrix · Inbox and live maps in WebKitGTK. Select to enlarge."),
                    brief=brief)


def document(title, label, intro, parts, chapters, evidence, stats, hero, *, brief=False, css="", script=""):
    fonts, notices = embedded_fonts()
    nav = "".join(
        f'<a href="#{key}"><small>{i:02}</small>{h(name)}</a>'
        for i, (key, name) in enumerate(chapters.items(), 1)
    )
    metrics = "".join(f"<div><b>{h(value)}</b><small>{h(name)}</small></div>" for value, name in stats)
    payload = json.dumps(evidence, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:; img-src data:; base-uri 'none'; form-action 'none'">
<title>Gentrix · Desktop experiments · {title}</title><style>{"".join(fonts)}{(HERE / "paper.css").read_text()}{css}</style></head>
<body class="{"brief" if brief else "full"}" id="top"><header class="top"><div class="page"><a href="#top" class="brand">{(DESIGN / "marks/weave.svg").read_text()}Gentrix<span>Engineering / {title}</span></a><div class="actions"><button class="print">Print</button>{export("all", "All data · JSON")}</div></div><div class="progress"></div></header>
<main class="page"><div class="hero"><div><div class="eyebrow">Linux · desktop experiments</div><h1>Gentrix<br><span>{label}</span></h1><p class="deck">{intro}</p><div class="tag">{title} &nbsp; / &nbsp; Ryzen 7 5800X &nbsp; / &nbsp; RX 6800 XT</div></div>{hero}</div>
<div class="metricbar">{metrics}</div>
<div class="layout"><nav aria-label="Report sections"><div class="count">Contents</div>{nav}</nav><article>{"".join(parts)}</article></div></main>
<footer class="page"><div class="line"><span class="tag">Gentrix &nbsp; / &nbsp; {title} · offline edition</span><a href="#top">Back to top ↑</a></div><details><summary>Embedded font licenses</summary>{"".join(notices)}</details></footer>
<dialog aria-labelledby="caption"><div class="line"><span id="caption"></span><button class="ghost" autofocus>Close</button></div><img alt=""></dialog>
<script type="application/json" id="evidence">{payload}</script><script>{(HERE / "paper.js").read_text()}{script}</script></body></html>\n'''


# Local report names stay stable. Notes uses descriptive titles and download names.
NOTES_REPORTS = {
    "desktop-brief": ("evaluation", "toolkit-decision-brief", "Toolkit decision brief"),
    "desktop-lab": ("evaluation", "browser-terminal-lab", "Browser and terminal lab"),
    "desktop-prototypes": ("evaluation", "qt-electron-rune-prototypes", "Qt, Electron and Rune prototypes"),
    "desktop-qualification": ("evaluation", "wayland-input-trials", "Wayland and input field trials"),
    "desktop-matrix": ("evaluation", "fifteen-host-comparison", "Fifteen-host workspace comparison"),
    "desktop-boundaries": ("interaction", "browser-pane-boundaries", "Browser pane boundaries"),
    "desktop-panes": ("interaction", "semantic-pane-selection", "Semantic pane selection"),
    "desktop-wide": ("interaction", "gents-composer-integration", "Gents composer integration"),
    "desktop-effects": ("interaction", "motion-and-input", "Motion and input effects"),
    "desktop-composition": ("interaction", "live-composition-deadlines", "Live composition and frame deadlines"),
    "desktop-next": ("recovery", "runtime-and-storage", "Runtime replacement and storage recovery"),
    "desktop-workflows": ("recovery", "workspace-transfers", "Workspace transfers and interrupted connections"),
    "desktop-fieldwork": ("recovery", "failure-trials-under-load", "Failure trials under load"),
    "desktop-continuity": ("recovery", "workspace-continuity", "Workspace continuity and crash replay"),
    "desktop-proof": ("recovery", "workspace-handoffs", "Workspace handoffs and late input"),
    "desktop-resilience": ("recovery", "input-and-draft-resilience", "Input and draft resilience"),
    "desktop-assurance": ("recovery", "interruptions-and-undo", "Interruptions and undo"),
    "desktop-adaptation": ("interaction", "display-scaling-and-accessibility", "Display scaling and accessibility"),
    "desktop-engineering": ("interaction", "living-workspace", "Living workspace"),
    "desktop-foundations": ("recovery", "session-engineering", "Session engineering"),
    "desktop-crossing": ("evaluation", "desktop-qualification", "Desktop qualification"),
    "desktop-endurance": ("recovery", "workspace-endurance", "Workspace endurance"),
    "desktop-controls": ("evaluation", "native-controls", "Native controls"),
    "desktop-gpui": ("evaluation", "gpui-revisited", "GPUI revisited"),
    "desktop-specialization": ("evaluation", "workspace-specialization", "Workspace specialization"),
    "desktop-surface": ("evaluation", "native-terminal-surface", "One terminal, three windows"),
    "desktop-frontier": ("evaluation", "workspace-limits", "Workspace limits"),
    "desktop-session": ("evaluation", "session-continuity", "Session continuity"),
    "desktop-campaign": ("evaluation", "architecture-decision", "What to build"),
    "desktop-interruptions": ("recovery", "interrupted-work", "Did it happen twice?"),
    "desktop-live": ("recovery", "live-workspace", "Keep working during a review"),
    "desktop-runtime": ("recovery", "native-runtime", "Three spaces, one runtime"),
    "desktop-slice": ("recovery", "one-workspace", "One workspace"),
    "desktop-ownership": ("recovery", "who-can-act", "Who can act?"),
    "desktop-resumption": ("recovery", "after-a-restart", "After a restart"),
    "desktop-joined": ("evaluation", "joined-workspace", "Joined workspace"),
    "desktop-advance": ("evaluation", "integration-trials", "Integration trials"),
    "desktop-workbench": ("evaluation", "native-workbench", "Native workbench"),
    "desktop-dress": ("evaluation", "workspace-rehearsal", "Workspace rehearsal"),
    "desktop-guide": ("evaluation", "gui-field-guide", "GUI field guide"),
}


def _notes_edition(root, name, source):
    topic, subject, title = NOTES_REPORTS[name]
    stem = f"gentrix-desktop-{topic}-{subject}"
    path = root / "artifacts/gentrix/desktop" / topic / f"{stem}.html"
    label = f"Desktop {topic} · {h(title)}"
    page = re.sub(r"<title>.*?</title>", f"<title>Gentrix · {label}</title>", source, count=1)
    page = page.replace('class="eyebrow">Linux · desktop experiments<',
                        f'class="eyebrow">{label} · Linux<', 1)
    page = page.replace("link.download = 'gentrix-'", f"link.download = '{stem}-'", 1)
    return path, page


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--notes", type=Path, help="Also publish or check each report in a notes checkout")
    args = parser.parse_args()
    from adaptation.report import adaptation
    from assurance.report import assurance
    from boundaries.report import continuity
    from composition.report import composition
    from effects.report import effects
    from engineering.report import workspace
    from engineering.foundations import foundations
    from engineering.platforms import platforms
    from engineering.endurance.report import endurance
    from engineering.controls.report import controls
    from engineering.gpui.report import gpui
    from engineering.specialization.report import specialization
    from engineering.surface.report import surface
    from engineering.dress.report import dress
    from engineering.workbench.report import workbench
    from engineering.advance.report import advance
    from engineering.joined.report import joined
    from engineering.frontier.report import frontier
    from engineering.continuity.report import session
    from engineering.runtime.campaign.report import campaign
    from engineering.runtime.interruptions import interrupted_work
    from engineering.runtime.live import live_workspace
    from engineering.runtime.service import native_runtime
    from engineering.slice.report import slice_report
    from engineering.ownership.report import ownership
    from engineering.resumption.report import resumption
    from engineering.guide import guide
    from integrated.bridge_report import report as boundaries
    from integrated.report import prototypes
    from matrix.report import matrix
    from next.fieldwork import fieldwork
    from next.panes import selections
    from next.report import experiments
    from next.workflows import workflows
    from proof.report import proof
    from qualification.report import qualification
    from resilience.report import resilience
    from wide.report import wide

    validate()
    if args.notes and not (args.notes / "artifacts").is_dir():
        parser.error("Pass the notes repository root, containing artifacts/")
    integrated, followup = WORKSPACE.split("\n## Browser boundaries\n")
    commands = re.findall(r"```sh\n(.*?)```", integrated, re.DOTALL)
    trials = re.findall(r"```sh\n(.*?)```", followup.partition("\n## ")[0], re.DOTALL)
    if len(commands) != 2 or len(trials) != 1:
        raise ValueError("Missing integrated workspace reproduction block")
    build = commands[0].split("# Keep TRIAL_ELECTRON")[0]
    displays = commands[1].split("GENTRIX_BACKEND=gpu")[0]
    if "TRIAL_RUNE" not in build or "weston -B" not in displays:
        raise ValueError("Incomplete reproduction instructions")
    for name, source in (
        ("desktop-brief", render(True)),
        ("desktop-lab", render(False)),
        ("desktop-prototypes", prototypes(document, table, figure, bullets, caution, REPLAY,
                                          COMMANDS[0] + "\n" + "\n".join(commands))),
        ("desktop-boundaries", boundaries(document, table, figure, bullets, caution, VERSIONS,
                                          "\n".join([COMMANDS[0], build, displays, trials[0]]))),
        ("desktop-qualification", qualification(document, table, figure, bullets, caution, VERSIONS,
                                                "\n".join([COMMANDS[0], build, displays]))),
        ("desktop-next", experiments(document, table, figure, bullets, caution,
                                      "\n".join([COMMANDS[0], build, displays]))),
        ("desktop-panes", selections(document, table, figure, bullets, caution)),
        ("desktop-workflows", workflows(document, table, figure, bullets, caution)),
        ("desktop-fieldwork", fieldwork(document, table, figure, bullets, caution)),
        ("desktop-wide", wide(document, table, figure, bullets, caution)),
        ("desktop-matrix", matrix(document, table, figure, bullets, caution)),
        ("desktop-effects", effects(document, table, figure, bullets, caution)),
        ("desktop-composition", composition(document, table, figure, bullets, caution)),
        ("desktop-continuity", continuity(document, table, figure, bullets, caution)),
        ("desktop-proof", proof(document, table, figure, bullets, caution)),
        ("desktop-resilience", resilience(document, table, figure, bullets, caution)),
        ("desktop-assurance", assurance(document, table, figure, bullets, caution)),
        ("desktop-adaptation", adaptation(document, table, figure, bullets, caution)),
        ("desktop-engineering", workspace(document, table, figure, bullets, caution)),
        ("desktop-foundations", foundations(document, table, figure, bullets, caution)),
        ("desktop-crossing", platforms(document, table, figure, bullets, caution)),
        ("desktop-endurance", endurance(document, table, figure, bullets, caution)),
        ("desktop-controls", controls(document, table, figure, bullets)),
        ("desktop-gpui", gpui(document, table, figure, bullets)),
        ("desktop-specialization", specialization(document, table, figure, bullets)),
        ("desktop-surface", surface(document, table, figure, bullets)),
        ("desktop-dress", dress(document, table, figure, bullets)),
        ("desktop-workbench", workbench(document, table, figure, bullets)),
        ("desktop-advance", advance(document, table, figure, bullets)),
        ("desktop-joined", joined(document, table, figure, bullets)),
        ("desktop-frontier", frontier(document, table, figure, bullets)),
        ("desktop-session", session(document, table, figure, bullets)),
        ("desktop-campaign", campaign(document, table, figure, bullets)),
        ("desktop-interruptions", interrupted_work(document, table, figure, bullets)),
        ("desktop-live", live_workspace(document, table, figure, bullets)),
        ("desktop-handset", (HERE / "engineering/runtime/field/handset.html").read_text()),
        ("desktop-runtime", native_runtime(document, table, figure, bullets)),
        ("desktop-slice", slice_report(document, table, figure, bullets)),
        ("desktop-ownership", ownership(document, table, figure, bullets)),
        ("desktop-resumption", resumption(document, table, figure, bullets)),
        ("desktop-guide", guide(document, table, figure, bullets, NOTES_REPORTS)),
    ):
        editions = [(RESEARCH / f"{name}.html", source)]
        if args.notes:
            if name == "desktop-handset":
                editions.append((args.notes / "artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-handset.html", source))
            else:
                editions.append(_notes_edition(args.notes, name, source))
        for path, page in editions:
            artifact = page.encode()
            if args.check:
                if path.read_bytes() != artifact:
                    raise SystemExit(f"Outdated report: {path}")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(artifact)
            print(f"{path}: {len(artifact):,} bytes")
