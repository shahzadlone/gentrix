"""Publish the Linux field trials with their unmodified measurements embedded."""

import json
from html import escape as h
from pathlib import Path

from .load.report import summarize

ROOT = Path(__file__).resolve().parent
CHAPTERS = {
    "decision": "Recommendation",
    "display": "Wayland & scale",
    "access": "Speech & input",
    "browser": "Browser controls",
    "release": "Distribution",
    "load": "Under load",
    "field": "Field checklist",
}


def read(name):
    return json.loads((ROOT / name).read_text())


def evidence():
    keys = ("display", "access", "browser", "release")
    records = {key: read(f"{key}/results.json") for key in keys}
    reports = {key: read(f"{key}/report.json") for key in keys}
    assert len(records["display"]["trials"]) == 4
    assert all(r["exit"] == 0 and len(r["stages"]) == 5 for r in records["display"]["trials"])
    assert {r["trial"] for r in records["browser"]["trials"]} == {
        c + "-" + v for c in ("qt", "electron", "rune") for v in ("stock", "extension")
    }
    assert records["release"]["wrong_owner_signature_rejected"]
    assert len(records["release"]["routes"]) == 4
    for route in records["release"]["routes"].values():
        launches = route["launches"]
        assert launches["same_foreground"] and launches["resumed"]["previous_matching"] == 2
        for name, owner in zip(("initial", "upgrade", "rollback", "resumed"), "ABAA", strict=True):
            r = launches[name]
            assert (
                r["owner"] == owner
                and r["ready"] == 2
                and r["vim"]
                and r["unsent_draft"]
                and not r["previous_foreign"]
            )
    assert all(r["dispatches"] and r["browser_preserved_grids"] for r in records["access"])
    (original,) = [r for r in records["access"] if r["client"] == "electron"]
    (listener,) = read("access/listeners.json")
    records["listeners"] = listener
    assert original["after_z"]["vim"].replace(" ", "").endswith("x马好z")
    assert listener["after_z"]["vim"].replace(" ", "").endswith("x好z")
    assert listener["after_z"]["agent"] == listener["final_agent"] and listener["final_agent"].endswith(
        "map马"
    )
    access = reports["access"]
    access["tables"].append(
        {
            "title": "Follow-up · same Electron session switch, one change",
            "columns": [
                "Composition handling",
                "Codex after selection",
                "Vim after selection",
                "Vim after z",
            ],
            "rows": [
                [
                    label,
                    r["final_agent"],
                    r["final_vim"].split()[-1],
                    r["after_z"]["vim"].split("planner ")[-1],
                ]
                for label, r in [("Original properties", original), ("DOM listeners", listener)]
            ],
            "caption": "Terminal output, not the temporary text field. Spaces after wide characters can be cell padding. A scratch copy registered compositionstart and compositionend with addEventListener instead of assigning oncomposition… properties. The same shared textarea, commit function and routing then delivered both selections immediately to the right sessions. This repairs this case only. Test switching mid-composition separately.",
        }
    )
    access["commands"] += (
        '\n# Same prerequisites, fresh display after the baseline exits.\nbash compare.sh "$scratch/listeners"'
    )
    access["sources"].append(
        {
            "title": "DOM compositionend event",
            "url": "https://developer.mozilla.org/en-US/docs/Web/API/Element/compositionend_event",
        }
    )
    records["load"] = {name: read(f"load/{name}.json") for name in ("gpu", "xvfb")}
    for key, results in records["load"].items():
        assert results["backend"] == key
    load, software = map(summarize, records["load"].values())
    for gpu, sw in zip(load["tables"], software["tables"], strict=True):
        gpu["columns"].insert(1, "Display")
        gpu["rows"] = [
            [row[0], display, *row[1:]]
            for pair in zip(gpu["rows"], sw["rows"], strict=True)
            for row, display in zip(pair, ("XWayland", "Xvfb"), strict=True)
        ]
    reports["load"] = load
    return {**records, "protocols": reports}


def qualification(document, table, figure, bullets, caution, versions, build):
    raw = evidence()
    raw.update(versions=versions, build=build)
    parts = []

    def section(key, title, lead, body):
        parts.append(
            f'<section id="{key}"><div class="count">{len(parts) + 1:02} &nbsp; / &nbsp; {h(CHAPTERS[key])}</div>'
            f'<h2>{h(title)}</h2><p class="deck">{h(lead)}</p>{body}</section>'
        )

    body = """<div class="gate-grid">
    <a href="#display"><strong>Qt Quick ↗</strong><p>Advance for the terminal. Native scaling and Pinyin worked. Fix terminal review and profile the rendering cost.</p></a>
    <a href="#access"><strong>Electron ↗</strong><p>Keep for live layout. A listener change resolved a wrong-pane commit in one trial. Keep that regression test.</p></a>
    <a href="#browser"><strong>Rune + CEF ↗</strong><p>Keep as the Rust alternative. The current bridge still needs scale, input, accessibility and safe downloads.</p></a></div>"""
    body += table(
        ["Question", "What changed the decision", "What remains open"],
        [
            [
                "Can the same window move?",
                "Qt and Electron followed both virtual output scales. Rune hit the right targets at the wrong page density.",
                "Physical handoff, hotplug and mixed refresh.",
            ],
            [
                "Can users trust focus?",
                "Orca spoke real controls but no client read both terminal cursors reliably. Only unmodified Qt passed both terminal Pinyin selections.",
                "Caret-aware review, audible candidate selection and composition across focus loss.",
            ],
            [
                "Is it a browser yet?",
                "All three inspected the live unsaved value and canceled a download in separate lab variants.",
                "Consent UI, authenticated websites, durable saves and real profile upgrades.",
            ],
            [
                "Can we update independently?",
                "All four packaging routes returned to the original shell and unsent draft.",
                "Clean installs, trusted updates and complete distribution review.",
            ],
            [
                "What does parking buy?",
                "Every client recovered the original notes. Keeping them alive still used memory and ran timers.",
                "A bounded background budget and an explicit choice before discarding live pages.",
            ],
        ],
    )
    body += f"""<details><summary>Build the integrated clients · common setup</summary><p>{h(versions)}. Also use libghostty-vt 1.1.0 (GHOSTTY_PREFIX), Vim, Codex CLI 0.174.0, Pillow, python-xlib, Python D-Bus, AT-SPI, XTEST, xauth, xdpyinfo, glxinfo and a disposable Linux account. Set CEF_ROOT to the verified Linux minimal SDK. Never run the probes against a personal display or profile. The shells are real. No model turn is needed.</p><pre>{h(build)}</pre></details>"""
    section(
        "decision",
        "Advance Qt. Keep the choice open.",
        "Separate the Rust session owner from the desktop. This worked across toolkit changes in earlier trials and now across a package upgrade and rollback. None of the three clients is ready to ship.",
        body,
    )
    hero = None
    for key, r in raw["protocols"].items():
        body = (ROOT / "pressure.html").read_text() if key == "load" else ""
        images = []
        for img in r["images"]:
            frame = figure(f"qualification/{key}/{img['file']}", img["caption"])
            if key == "display" and img["file"] == "qt-1.webp":
                hero = frame
            else:
                images.append(frame)
        for i, t in enumerate(r["tables"]):
            assert t["rows"] and all(len(row) == len(t["columns"]) for row in t["rows"])
            body += f"<h3>{h(t['title'])}</h3>" + table(
                t["columns"], t["rows"], numeric=t.get("numeric", False)
            )
            body += f'<p class="caption">{h(t["caption"])}</p>'
            if i == 1 and images:
                body += '<div class="gallery">' + "".join(images) + "</div>"
        body += "<h3>What to carry forward</h3>" + bullets(r["findings"]) + caution(*r["limits"])
        body += f"<details><summary>Reproduce · {h(CHAPTERS[key])}</summary><pre>{h(r['commands'])}</pre></details>"
        if r["sources"]:
            body += '<h3>Primary references</h3><div class="sources">'
            for link in r["sources"]:
                assert link["url"].startswith("https://")
                body += f'<a href="{h(link["url"])}" target="_blank" rel="noopener noreferrer">{h(link["title"])} ↗</a>'
            body += "</div>"
        body += f'<div class="evidence"><button class="ghost" data-download="{key}">Observations · JSON ↓</button>'
        if key == "access":
            body += '<button class="ghost" data-download="listeners">Listener trial · JSON ↓</button>'
        section(key, r["title"], r["lead"], body + "</div>")
    section(
        "field",
        "Before making the call.",
        "The virtual and offline tests narrow the choice. These remaining steps need real equipment, users or a distribution channel.",
        (ROOT / "field.html").read_text(),
    )
    assert hero and len(parts) == len(CHAPTERS)
    return document(
        "Qualification",
        "Field trials",
        "What happens to a live workspace when you move it between displays, change input methods, update the app or flood three terminals at once?",
        parts,
        CHAPTERS,
        raw,
        [
            ("20 stops", "Four Wayland journeys"),
            ("6 trials", "Stock vs adapted browsers"),
            ("16 starts", "Offline package launches"),
            ("600 cycles", "Extra park and recovery pairs"),
        ],
        hero,
        css=(ROOT / "field.css").read_text(),
        script=(ROOT / "pressure.js").read_text(),
    )
