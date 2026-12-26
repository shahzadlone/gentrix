"""Linux delivery observations and native qualification instructions."""

from html import escape
import json
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[2]
PORTS = json.loads((DESKTOP / 'matrix/ports/results.json').read_text())['clients']
SOURCES = {row['id']: row['urls'] for row in json.loads((DESKTOP / 'wide/platforms.json').read_text())}
LEGAL = {
    'egui': SOURCES['egui'][4],
    'iced': SOURCES['iced'][1],
    'slint': SOURCES['slint'][1],
    'gpui': 'https://docs.rs/crate/gpui/0.3.0',
    'dioxus': SOURCES['dioxus'][0],
    'freya': 'https://docs.rs/crate/freya/0.5.4',
    'floem': 'https://docs.rs/crate/floem/0.2.0',
    'vizia': 'https://docs.rs/crate/vizia/0.5.0',
    'rune': SOURCES['rune'][0].replace('README.md', 'THIRD_PARTY_NOTICES.md'),
    'electron': 'https://github.com/electron/electron/blob/main/LICENSE',
    'qt': 'https://www.qt.io/licensing/open-source-lgpl-obligations',
    'gtk': 'https://docs.gtk.org/gtk4/',
    'swing': 'https://openjdk.org/legal/gplv2+ce.html',
    'imgui': 'https://github.com/ocornut/imgui/blob/master/LICENSE.txt',
    'tk': SOURCES['tk'][0],
}


def metric(data, name):
    item = data['clients'][name]
    steps = item['steps']
    launches = sum('rail_sha256' in row for row in steps)
    return (f'{launches}/5 launches',
            f"{steps[6]['changed_pixels']} rail pixels changed; original returned after rollback. "
            f"{item['notices']['files']} notice files staged. Linux adapter only; native stores not tested.",
            launches != 5)


def section(data, table, bullets, details):
    clients = data['clients']
    rows, rights, references, evidence = [], [], [], []
    for name, item in clients.items():
        port, stats = PORTS[name], item['notices']
        title = port['name']
        steps = item['steps']
        active = [step['active'] for step in steps if 'rail_sha256' in step]
        rows.append([title, f"{item['bytes'] / 1024:,.1f}", len(item['direct']) or 'runtime',
                     ' → '.join('B' if seq == 2 else 'A' for seq in active),
                     steps[6]['changed_pixels'], steps[6]['ms']])
        if 'packages' in stats:
            scope = f"{stats['packages']} crates · {len(stats['missing'])} without local notice · {len(stats['mpl_only'])} MPL-only"
        else:
            scope = {'gtk': 'Generic LGPL text only. No local GTK or PyGObject COPYING at the checked paths.',
                     'qt': 'Qt Base license directory', 'swing': 'JDK java.desktop legal directory',
                     'imgui': 'ImGui + GLFW, excluding fonts', 'electron': 'LICENSE + Chromium notices',
                     'tk': 'Tcl + Tk + Pillow, excluding CPython'}[name]
        rights.append([title, port['license'], port['packaging'], f"{stats['files']} files · {scope}"])
        links = list(dict.fromkeys((LEGAL[name], port['reference'])))
        references.append(escape(title) + ' — ' + ' · '.join(
            f'<a href="{escape(url, quote=True)}" rel="noopener noreferrer">{label}</a>'
            for url, label in zip(links, ('terms / metadata', 'project'))))
        evidence.append(details(title + ' · installed digests, process outcomes and notice gaps',
                                json.dumps(item, indent=2)))
    inv = data['inventory']
    launches = sum('rail_sha256' in step for item in clients.values() for step in item['steps'])
    return ''.join([
        '<h3>Can an interrupted upgrade leave a runnable workspace?</h3>',
        f'<p>{len(clients)} Linux adapters · {launches} fresh launches · {launches * len(data["phases"])} '
        'visible frame checks. Each update changed the displayed workspace name; rollback restored both the original '
        'file hashes and the exact selected-row pixels. The installer had no signing key input.</p>',
        table(['Adapter', 'Installed KiB¹', 'ELF needs', 'Observed launches', 'Changed pixels', 'Upgrade ms²'], rows),
        '<p>¹ Matrix release files only, not installed runtimes or the size of a distributable Gentrix build. '
        'ELF needs counts direct DT_NEEDED entries, not transitive libraries or plugins. '
        '² One local subprocess wall time, including Python, OpenSSL, copying, cleanup and fsync, not download or GUI startup. '
        'Do not rank toolkits by these single observations.</p>',
        '<h4>What each launch proves</h4>',
        bullets([
            'A · Verify a detached Ed25519 signature with a pinned disposable public key. Check client, OS/CPU and increasing sequence. Stream the signed SHA-256 file list into a fresh directory and switch one symlink with rename. Every step rechecks all active file hashes.',
            'A → A · First reject a mismatched signature, a correctly signed wrong-target manifest and a one-bit payload change. Then SIGKILL separate installers halfway through their first block and after durable staging but before rename. Relaunch the still-active A after each kill.',
            'B · A normal upgrade replaces Ridgeline with Northside. This is an equal-width edit of the lab’s own compiled caption, class-file string or source asset, not a rebuild or dependency upgrade. Replaying the signed old A is rejected.',
            'A · Sign the original files at sequence 3, not sequence 1. Kill the rollback installer immediately after rename, before final directory sync. A launches; replaying B at sequence 2 fails. Every new invocation discards non-active generations. Rollback thus needs a newly authorized feed, not an arbitrary old package.',
            'Each launch reads the same structured frame, two opaque panes, a moved split and a structured restoration. The existing smoke predicates check screen colors and heading contrast on a private 1344 × 900 Xvfb server, then require exit 0. Changed pixels count nonzero luminance differences in the 206 × 59 selected-row crop against A. No OCR or user data.'
        ]),
        f'<p>{escape(data["openssl"])}. Single writer on private Linux storage. Process death is not a power cut. '
        'No hostile local filesystem, concurrent live readers, retained client data migrations, disk exhaustion, key rotation, '
        'expiry, compromised signer recovery, downloader, OS trust prompt, notarization or store installer was exercised. '
        'A shippable updater also needs trusted bootstrap, durable anti-replay state, retention for active readers and a recovery policy.</p>',
        '<h3>What must travel with the application?</h3>',
        '<p>A 5 KiB script archive and a linked executable have different boundaries. A browser, PTY owner, guest applications, '
        'model clients and fonts are separate release decisions. Reusing an installed interpreter shifts patch ownership; '
        'bundling it shifts updates and notices back to Gentrix. None of the thin adapter tests clears those dependencies.</p>',
        table(['Client', 'Framework terms', 'Distribution work', 'Local notice harvest'], rights),
        '<p>License summaries and runtime choices come from the existing platform and port research. The new offline harvest '
        'copies and hashes actual files. For Linux Cargo normal + build edges it checks package-root COPYING, COPYRIGHT, LICENCE, '
        'LICENSE, NOTICE and THIRD_PARTY_NOTICES prefixes. Rune also includes the shared root license and third-party file; '
        'many crates share that grant. Missing root files do not mean unlicensed software. MPL-only counts exact MPL-2.0 '
        'declarations, not every alternative. Review covered files and make corresponding source available where required. '
        'Other rows sample named runtime directories only. A copied text is not a clearance decision, a linked-code SBOM or a compliance bundle.</p>',
        '<details><summary>Primary sources by adapter</summary><p>' + '<br>'.join(references) + '</p></details>',
        '<h3>Native qualification is still open</h3>',
        f'<p>Local host: {escape(inv["system"])} {escape(inv["machine"])}. Read-only DRM connector status: '
        f'{data["connected"]} connected of {data["drm_outputs"]} non-writeback outputs. No physical mixed-density pair established. '
        'No user display was opened. The native console gate rejected this Linux host (exit 2). PATH checks below are local only; '
        'they do not inventory external machines. A VM launcher or cross-compiler would not itself qualify a physical console. '
        'This original Linux test makes no claims about the other operating systems. See '
        '<a href="#native">Native seats</a> for the subsequent engineering adapters on Windows and macOS.</p>',
        details('Native host tool inventory', json.dumps(inv, indent=2)),
        '<p>On each dedicated unlocked console, provision the locked Cargo caches, Pillow, matching Tk and GTK/PyGObject, '
        'Qt 6 Widgets, GLFW, CMake/C++20, JDK 21, Electron, Dear ImGui sources and both target Skia archives. '
        'Set IMGUI_ROOT, TRIAL_ELECTRON, CMAKE_PREFIX_PATH, FREYA_SKIA and VIZIA_SKIA (last two: local file URIs). '
        'Use a native Windows x64 VS developer prompt with SDK fxc.exe and 100% scale, or Apple silicon Python with Xcode, '
        'Metal tools, PyObjC Quartz and pre-authorized Screen Recording. Require 1344 × 900 usable logical pixels, a new '
        'private external output path and three local font paths. Keep each client foreground. Require all 15 results, '
        'four visible phases and exit 0 per client; keep local.log private. This gate tests the native adapters, not the Linux updater.</p>',
        details('Replay · from repository root', '''# Linux: matrix/build.sh output (packed/), or equivalent release/ with sibling JSON digests.
# Use the lab PATH and library paths; set JAVA_HOME, IMGUI_ROOT, TRIAL_ELECTRON,
# HISTORY_LAVAPIPE, LAB_LICENSES (directory containing glfw/, tcl/, tk/, python-pillow/).
# Requires populated Cargo cache, openssl 3+, Xvfb, Python 3.11+, Pillow, Xlib and matrix runtimes.
bash lab/desktop/engineering/delivery/replay.sh "$MATRIX/packed" "$NEW_PRIVATE_OUTPUT"
# Share only results.json. notices/ and local.log stay private.

# Apple silicon · local terminal
python3 -B lab/desktop/composition/ports/native.py --inspect
python3 -B lab/desktop/composition/ports/native.py "$NEW_PRIVATE_OUTPUT" --isolated-desktop --fonts "$REGULAR" "$BOLD" "$MONO"

# Windows x64 · Developer Command Prompt
python -B lab/desktop/composition/ports/native.py --inspect
python -B lab/desktop/composition/ports/native.py "%NEW_PRIVATE_OUTPUT%" --isolated-desktop --fonts "%REGULAR%" "%BOLD%" "%MONO%"'''),
        '<details><summary>Per-client observations and SHA-256 evidence</summary>' + ''.join(evidence) + '</details>',
    ])
