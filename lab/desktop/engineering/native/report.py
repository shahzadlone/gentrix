"""Compare public virtual-desktop receipts, without requiring access to Actions."""

from html import escape
import json
from pathlib import Path
from ..report import ARMS, panels, cards, details

BASE = Path(__file__).parent
SYSTEMS = {
    "macos-15": "macOS 15 · Apple silicon",
    "windows-2025": "Windows Server 2025 · x64",
}
GUESTS = ("wsl-initial", "wsl-installed", "wsl-conpty")
URL = "https://github.com/shahzadlone/gentrix/actions/runs/"


def evidence():
    tests = {
        key: json.loads((BASE / (key + ".json")).read_text())
        for key in (
            "direct",
            "installed",
            "redraw",
            "fit",
            "control",
            "paired",
            *GUESTS,
        )
    }
    for key in ("direct", "installed", "fit"):
        assert tests[key]["seats"].keys() == SYSTEMS.keys()
        for trial in tests[key]["seats"].values():
            assert trial.keys() == set(ARMS) | {"pty"}
    assert tests["control"]["seats"].keys() == SYSTEMS.keys()
    for trial in tests["control"]["seats"].values():
        assert trial.keys() == {"imgui", "electron", "pty"}
    assert tests["paired"]["seats"]["windows-2025"].keys() == set(ARMS) | {"pty"}
    assert tests["paired"]["seats"]["macos-15"].keys() == {"imgui", "electron"}
    assert tests["redraw"]["seats"].keys() == {"windows-2025"}
    assert tests["redraw"]["seats"]["windows-2025"].keys() == set(ARMS) | {"pty"}
    return tests


def link(run, job=None):
    path = str(int(run))
    if job:
        path += "/job/" + str(int(job))
    return f'<a href="{URL}{path}" target="_blank" rel="noopener noreferrer">{int(job or run)} ↗</a>'


def label(row):
    test = row.get("receipt")
    if not test:
        return "Interrupted"
    if row.get("crate"):
        return "Build · " + row["crate"]
    stages = {
        "pass": "Pass",
        "pixels": "Image",
        "input": "Key",
        "launch": "Launch",
        "build": "Build",
        "install": "Install",
        "exit": "Exit",
    }
    return stages[test["stage"]]


def describe(row):
    if row.get("interrupted"):
        return "Stopped during " + ", ".join(row["interrupted"])
    data = row.get("receipt", {})
    if not data:
        return "No application receipt"
    if not data.get("windows"):
        return (
            data.get("error")
            or f"{data.get('visible', 0)}/10 images · F8 × {data.get('f8', 0)}"
        )
    windows = data["windows"]
    return " · ".join(
        f"{title} {w.get('visible', 0)}/{10 if not i else 2} images, F8 × {w.get('f8', 0)}"
        for i, (title, w) in enumerate(zip(("A", "B", "A"), windows))
    )


def compare(data, key):
    entries = []
    for system, caption in SYSTEMS.items():
        for cohort, title in (
            ("direct", "Direct"),
            ("installed", "Installed"),
            ("fit", "Fitted"),
        ):
            row = data[cohort]["seats"][system][key]
            entries.append(
                (
                    caption + " · " + title,
                    label(row),
                    describe(row),
                    row["result"] != "success",
                )
            )
    return entries


def redraw(trial, table, fitted_trial=None):
    rows = []
    traces = []
    exact = passes = frames = 0
    mismatches = []
    for key, name in ARMS.items():
        row = trial["seats"]["windows-2025"][key]
        windows = row.get("receipt", {}).get("windows", [])
        first = windows[0] if windows else {}

        def size(field):
            return " × ".join(map(str, first.get(field, ()))) or "—"

        errors = [
            e for w in windows for e in w.get("matched_overlap", []) if e is not None
        ]
        frames += len(errors)
        passes += row["result"] == "success"
        if len(errors) == 14 and not any(errors):
            exact += 1
        elif errors:
            mismatches.append(
                f"{escape(name)} · {sum(e >= 2 for e in errors)}/{len(errors)} at least two levels apart"
            )
        rows.append(
            [
                name,
                *(
                    [label(fitted_trial["seats"]["windows-2025"][key])]
                    if fitted_trial
                    else []
                ),
                label(row),
                size("display"),
                size("window"),
                size("overlap"),
                sum(w.get("visible", 0) for w in windows),
                len(errors),
                max(errors) if errors else "—",
            ]
        )
        traces.append(
            f"<details><summary>{escape(name)} · {escape(label(row))}</summary><p>Job {link(trial['run'], row['job'])}</p><pre>{escape(json.dumps(row, indent=2))}</pre></details>"
        )
    return (
        (
            "<h3>Windows · two views of a fitted window</h3><p>With a window that fits, do the application redraw and the visible area agree? Fit shows the earlier window capture. Redraw is a separate build at the same size using PrintWindow. Electron also changes transport to receive frames; compare its direct capture in Launch controls. Neither readout is physical scan-out.</p>"
            if fitted_trial
            else "<h3>Windows · request a full redraw</h3><p>Does the window contain the right frame even if the entire window cannot be seen? Repeat all three installations, asking Win32 PrintWindow for the client area. Separately read the foreground window with BitBlt and compare only the rectangle inside the primary virtual monitor. Neither result replaces the first two workflows.</p>"
        )
        + cards(
            [
                (
                    "Redraw and input",
                    f"{passes} / 16",
                    "All launches drew the expected frames and replied once.",
                    False,
                ),
                (
                    "Matched reads",
                    f"{exact} / 16",
                    "All 14 pairs reported zero difference at three decimals.",
                    False,
                ),
                (
                    "Paired samples",
                    f"{frames} / 224",
                    "Two independent reads per accepted frame when the window is foreground.",
                    False,
                ),
            ]
        )
        + (
            f"<p>{'; '.join(mismatches)}. The reads are not synchronized. Disagreement can reflect timing or the capture path, not necessarily a blank display.</p>"
            if fitted_trial
            else ""
        )
        + table(
            [
                "Presenter",
                *(["Fit"] if fitted_trial else []),
                "Redraw",
                "Display",
                "Window",
                "Overlap",
                "Images / 14",
                "Paired",
                "Worst Δ",
            ],
            rows,
        )
        + "<p>Dimensions come from the first launch. Paired counts accepted full redraws with a second read of the visible region. Worst Δ is the largest channel mean difference between those two reads, in levels out of 255. An app can draw offscreen while the user cannot see it. A missing redraw can also mean the surface does not support PrintWindow.</p>"
        + "".join(traces)
    )


def fitted(data, table):
    rows = []
    traces = []
    summary = []
    both = 0
    for os, title in SYSTEMS.items():

        def count(key):
            return sum(
                data[key]["seats"][os][arm]["result"] == "success" for arm in ARMS
            )

        summary.append(
            (
                title,
                f"{count('installed')} → {count('fit')}",
                "Full signed sequence at original then fitted size. Out of 16.",
                False,
            )
        )
    for key, name in ARMS.items():
        line = [name]
        jobs = []
        evidence = {}
        for os, title in SYSTEMS.items():
            prior = data["installed"]["seats"][os][key]
            row = data["fit"]["seats"][os][key]
            evidence[os] = row
            if "receipt" in row:
                assert row["receipt"]["size"] == [896, 600]
            line.extend([label(prior), label(row)])
            jobs.append(f"{title}: {link(data['fit']['run'], row['job'])}")
        both += all(row["result"] == "success" for row in evidence.values())
        rows.append(line)
        traces.append(
            f"<details><summary>{escape(name)} · fitted runs</summary><p>{' · '.join(jobs)}</p><pre>{escape(json.dumps(evidence, indent=2))}</pre></details>"
        )
    retry = data["fit"]["seats"]["macos-15"]["floem"].get("direct_repeat")
    extra = (
        (
            "<p>GitHub did not allocate the original Apple silicon Floem job. A separate checkout of the exact direct revision ran on the fitted job’s machine before its size change. Direct repeat: <strong>"
            + escape(label({"receipt": retry}))
            + "</strong>. The first cancellation remains in the original table.</p>"
        )
        if retry
        else ""
    )
    return (
        "<h3>Fit the window before comparing hosts</h3>"
        + "<p>The Windows VMs reporting their dimensions exposed a 1,024 × 768 desktop. A 1,344 × 900 window extends beyond it. Compile a separate 896 × 600 variant at the same aspect ratio. Restore the original direct capture method and repeat all 14 checks. Do not replace the original measurements.</p>"
        + cards(
            summary
            + [
                (
                    "Both systems",
                    f"{both} / 16",
                    "Passed all launches on both fitted virtual machines. Not a release ranking.",
                    True,
                )
            ]
        )
        + table(
            ["Host", "Mac · full", "Mac · fit", "Windows · full", "Windows · fit"], rows
        )
        + "<p>Each client gets its own scratch copy of the sources. Only the frame and window dimensions change. The images are resized before sending, not reflowed. On Windows, egui, Vizia and Dear ImGui additionally request app-local Mesa software OpenGL. Those three comparisons cannot isolate the effect of size. An error before launch is not a rendering verdict.</p>"
        + extra
        + "".join(traces)
    )


def controls(data, table):
    rows = []
    traces = []
    for system, title in SYSTEMS.items():
        for arm, change in (
            ("imgui", "SDL 3 software"),
            ("electron", "Loopback stream"),
        ):
            prev = data["fit"]["seats"][system][arm]
            run = data["paired" if system == "macos-15" else "control"]
            now = run["seats"][system][arm]
            stages = now.get("receipt", {}).get("windows", [])
            rows.append(
                [
                    title,
                    ARMS[arm],
                    label(prev),
                    change,
                    label(now),
                    sum(w.get("visible", 0) for w in stages),
                    sum(w.get("f8") == 1 for w in stages),
                ]
            )
            traces.append(
                f"<details><summary>{title} · {escape(ARMS[arm])}</summary><p>Job {link(run['run'], now['job'])} · {escape(describe(now))}</p><pre>{escape(json.dumps(now, indent=2))}</pre></details>"
            )
    return (
        "<h3>When the client exits before the first frame</h3>"
        + "<p>Hold the 896 × 600 images, package sequence, event and pass criteria fixed. Change one application boundary at a time. These are follow-ups for two failed launches, not extra votes in the full comparison.</p>"
        + table(
            [
                "OS",
                "Presenter",
                "Fit",
                "Change",
                "Result",
                "Images / 14",
                "F8 once / 3",
            ],
            rows,
        )
        + f"<p>Neither original Apple silicon control received a runner in {link(data['control']['run'])}. The table uses separate jobs from {link(data['paired']['run'])} for those two cells. A cancellation means no observation, not a toolkit failure.</p>"
        + "<h3>Dear ImGui</h3><p>Use the official SDL 3 platform and renderer adapters with a software texture instead of creating an OpenGL context. This control tests display and F8 only. It does not qualify hardware acceleration, the original GLFW adapter or the full keyboard and pointer paths.</p>"
        + "<h3>Electron</h3><p>Use the same sandboxed page and preload. Carry the frames and replies over one stream on the VM’s loopback interface rather than inherited standard streams. The sender closes its write half after the last image. Require a clean process exit and one reply, not just a connection. This isolated experiment is not a remote protocol.</p>"
        + "<p>Both variants and both original paths also passed in private 1,024 × 768 Linux X11 sessions: 14 images and three separate F8 receipts each.</p>"
        + "".join(traces)
    )


def desktop(data, table, bullets, caution):
    def seat(os, title):
        before = data["direct"]["seats"][os]
        releases = data["installed"]["seats"][os]
        rows = []
        traces = []
        passed = installed = images = keys = access = 0
        for key, name in ARMS.items():
            a = before[key]
            b = releases[key]
            receipt = b.get("receipt", {})
            windows = receipt.get("windows", [])
            committed = receipt.get("commits", [])[-1:] == ["replay"]
            painted = len(windows) == 3 and [w.get("visible") for w in windows] == [
                10,
                2,
                2,
            ]
            typed = len(windows) == 3 and all(w.get("f8") == 1 for w in windows)
            readings = [w.get("access", {}) for w in windows]
            n = sum(r.get("focused") is True for r in readings)
            roles = sorted({r["role"] for r in readings if r.get("role")})
            fields = [r["fields"] for r in readings if "fields" in r]
            passed += b["result"] == "success"
            installed += committed
            images += painted
            keys += typed
            access += n == 3
            rows.append(
                [
                    name,
                    label(a),
                    label(b),
                    "Yes" if committed else "No",
                    " / ".join(str(w.get("visible", 0)) for w in windows) or "—",
                    " / ".join(str(w.get("f8", 0)) for w in windows) or "—",
                    f"{n}/3" if any("focused" in r for r in readings) else "—",
                    max(fields) if fields else "—",
                ]
            )
            links = " · ".join(
                f"{word} {link(data[arm]['run'], record['job'])}"
                for word, arm, record in (
                    ("Direct", "direct", a),
                    ("Installed", "installed", b),
                )
            )
            traces.append(
                f"<details><summary>{escape(name)} · {escape(label(b))}</summary><p>{links}</p><p>{escape(describe(b))}. Focus roles: {escape(', '.join(roles) or 'none observed')}.</p><pre>{escape(json.dumps({'direct': a, 'installed': b}, indent=2))}</pre></details>"
            )
        return (
            f"<h3>{escape(title)}</h3>"
            + cards(
                [
                    (
                        "Release checks",
                        f"{installed} / 16",
                        "Complete signed transaction sequence, including a rejected replay.",
                        False,
                    ),
                    (
                        "All three windows",
                        f"{passed} / 16",
                        "Every expected frame, one F8 per launch and clean exit each time.",
                        False,
                    ),
                    (
                        "Distinct gates",
                        f"{images} painted · {keys} keyed",
                        f"{access} had app-owned accessibility focus on all three launches. These counts need not overlap.",
                        True,
                    ),
                ]
            )
            + table(
                [
                    "Presenter",
                    "Direct",
                    "Installed",
                    "Sequence",
                    "Images · 10/2/2",
                    "F8 · 1/1/1",
                    "AT focus",
                    "Edit fields",
                ],
                rows,
            )
            + "<p>Direct and Installed show the first unmet condition. An incomplete observation is not a missing toolkit feature. Expand a presenter for the operating system, test revision, individual launches and job links.</p>"
            + "".join(traces)
        )

    return (
        panels(
            "platform",
            [(title, seat(os, title)) for os, title in SYSTEMS.items()]
            + [
                ("Windows · redraw", redraw(data["redraw"], table)),
                ("Fit the screen", fitted(data, table)),
                ("Fit · redraw", redraw(data["paired"], table, data["fit"])),
                ("Launch controls", controls(data, table)),
            ],
        )
        + "<h3>What the test saw</h3>"
        + bullets(
            [
                "Use the same presenters as the Linux workspace, now built on each operating system. Send ten pre-rendered workspace captures: Source, Inbox, divider adjustment, park, return, Lotus, Files, Changes, topology and transfer completion. The scenes are replayed, not generated by the host or driven by a live migration.",
                "Read back only the application window. Normalize to the test surface: 1,344 × 900 originally, 896 × 600 in the fit and launch controls. Require mean error below two levels in each RGB channel and a new alternating marker within 12 levels. Stop after the first missed frame. A present-but-obscured window, missing GPU backend or capture policy may affect this test. No physical timing claims.",
                "Post F8 after the first frame attempt. macOS targets the process; Windows requires the matching foreground application. The installed trial also requests activation on macOS and targets the focused child on Windows. Require exactly one report in each process. No injected event counts as a reply. This does not establish input-method, pointer or physical keyboard support.",
                "Install A with a Source opening frame. Interrupt B after staging and verify all of A. Install B with an Iris opening frame. Roll back to A under sequence 3; reject another attempt to publish sequence 2. Compare all installed bytes after each operation. Start a fresh process on A, B and restored A, showing the opening frame and Inbox on each replacement.",
                "Each job generates an Ed25519 test issuer. macOS also ad-hoc signs and verifies standalone adapter executables where applicable. Scripts, Java classes and Electron content rely on external runtimes. Windows switches a flushed pointer file, not a privileged symlink. This tests installer termination, not power loss or production trust.",
                "Read macOS Accessibility or Windows UI Automation after the key. AT focus counts launches with a focused element in the app. Edit fields is the highest number of recognized edit controls in one inspection. A dash means no usable observation, not zero controls. The macOS search is limited to 128 nodes. A focused surface alone is not an editable terminal.",
            ]
        )
        + caution(
            "These are standard hosted virtual machines. No physical hotplug, simultaneous mixed-density monitors, GPU equivalence, VoiceOver or Narrator speech, Apple notarization, store validation or Authenticode claim. The Windows and macOS terminal controls are separate jobs, not the Linux Rust keeper ported to these systems.",
            "The two runs differ in installation, window activation, diagnostics and some dependencies. Do not attribute a change in counts to one cause. A build failure, a window failure and an image mismatch have different meanings.",
        )
        + details(
            "Reproduce · desktop jobs",
            f"""Workflow: .github/workflows/native-desktops.yml (standard public hosted runners)
Direct: {data["direct"]["sha"]}
Installed: {data["installed"]["sha"]}
Windows redraw: {data["redraw"]["sha"]}
Fitted: {data["fit"]["sha"]}
Launch controls: {data["control"]["sha"]}
Fitted redraws and Apple silicon controls: {data["paired"]["sha"]}
From the repository root, after completion, one clean cache directory per run:
python3 -B lab/desktop/engineering/native/collect.py {data["direct"]["run"]} "$OUT/first" "$OUT/direct.json"
python3 -B lab/desktop/engineering/native/collect.py {data["installed"]["run"]} "$OUT/second" "$OUT/installed.json"
python3 -B lab/desktop/engineering/native/collect.py {data["redraw"]["run"]} "$OUT/redraw" "$OUT/redraw.json" --system windows-2025
python3 -B lab/desktop/engineering/native/collect.py {data["fit"]["run"]} "$OUT/fitted" "$OUT/fit.json"
python3 -B lab/desktop/engineering/native/collect.py {data["control"]["run"]} "$OUT/control" "$OUT/control.json" --control
python3 -B lab/desktop/engineering/native/collect.py {data["paired"]["run"]} "$OUT/paired" "$OUT/paired.json" --paired
One public API call per job plus inventory. Reuse cached responses after a rate-limit reset.
No logs, screenshots, machine identifiers or credentials are needed to read the attached records.""",
        )
    )


def terminals(data, table, bullets, caution):
    mac = data["direct"]["seats"]["macos-15"]["pty"]
    m = mac["receipt"]
    assert (
        m["ok"]
        and m["frontends"] == 2
        and m["detached_records"] == 3
        and m["helper_zip_verified"]
        and m["helper_adhoc_verified"]
    )
    rows = []
    for layer in ("WSL 1", "WSL 2"):
        records = [data[k]["guests"][layer] for k in GUESTS]
        initial, installed, corrected = records
        assert initial["guest"]["exchange"]["reason"] == "terminal_start_exit_2"
        assert installed["guest"]["exchange"]["reason"] == "terminal_start_exit_41"
        assert (
            corrected["console"]["conpty"]["status"]
            == corrected["guest"]["exchange"]["status"]
            == "passed"
        )
        rows.append(
            [
                layer,
                "Exit 2",
                "Exit 41 · stdin",
                "Same job",
                "86 × 24 → 107 × 31",
                "Exact reply",
                "Removed",
            ]
        )
    return (
        "<h3>Windows · a running process is not enough</h3>"
        + table(
            [
                "Guest",
                "Inline script",
                "Installed script",
                "Isolated handles",
                "Resize",
                "Draft",
                "Guest cleanup",
            ],
            rows,
        )
        + "<p>The first command refused to start. Moving it into the guest image kept shell quoting out of the Windows command line but did not fix the failure. Separate exit codes established that standard input was not a terminal. The plain Windows job failed too.</p>"
        + '<p>When a supervisor uses redirected streams, a child can inherit those handles instead of its pseudoconsole. Following the <a href="https://github.com/microsoft/terminal/discussions/15814" target="_blank" rel="noopener noreferrer">Windows Terminal team’s explanation ↗</a>, the launcher now sets <code>STARTF_USESTDHANDLES</code> with null handles. Both native console controls and both guests then passed.</p>'
        + bullets(
            [
                "The keeper creates a ConPTY and launches a console process. Writer one types a random unsent draft and exits. Writer two receives only terminal replay, finds the draft, appends a new suffix and submits. Require the original child identity, changed terminal dimensions, complete line and a clean close. A replacement shell with the same text fails.",
                "The clean hosted Windows image reported no default distribution. Import a digest-pinned Alpine 3.22.2 root into a unique WSL 1 or WSL 2 instance, with Windows drive automount and interop off. Run the shell test, then unregister only the instance just created. Test both versions in independent jobs.",
            ]
        )
        + "<h3>macOS · an actual PTY and a signed helper</h3>"
        + f"<p>Two frontend processes used the same disposable job. The replacement received three detached records, recovered the draft and resized the terminal. The helper exited successfully and the owner saw hangup. The ad-hoc signature was verified both before and after a ZIP round trip. <strong>Only the test helper</strong> was bundled in this control. Job {link(data['direct']['run'], mac['job'])}.</p>"
        + caution(
            "The keeper remains alive. Neither session survives a reboot in these controls. No launched application receives credit for these independent OS-level tests. The Linux keeper, this Windows supervisor and the macOS helper are different programs."
        )
        + "<h3>Reproduce and inspect</h3>"
        + "".join(
            f"<p>{title} · {link(data[k]['run'])}</p>"
            + details("Guest observations", json.dumps(data[k], indent=2))
            for title, k in zip(
                ("Inline program", "Installed program", "Isolated handles"), GUESTS
            )
        )
        + details(
            "Commands · isolated hosts",
            """Run the terminal-guests.yml workflow on dedicated Windows Server 2025 jobs.
For the local console control only: python -B lab/desktop/engineering/conpty/probe.py
macOS: python3 -B lab/desktop/engineering/posixseat/probe.py
Linux controls: python3 -B lab/desktop/engineering/conpty/probe.py --preflight
                python3 -B lab/desktop/engineering/posixseat/probe.py
The WSL provisioner requires disposable GitHub-hosted Windows jobs.
Archive SHA-256: 412454ed98025ad9cd910d13f3d448b184e81502baa83180e89f98d0f13674be""",
        )
    )
