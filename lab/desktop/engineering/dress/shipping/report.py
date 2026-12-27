"""Self-contained distribution chapter. Only the public measurements travel with the report."""

from html import escape
import json
from pathlib import Path


NAMES = {"qt": "Qt Widgets", "egui": "egui + AccessKit", "gpui": "GPUI"}


def size(*layers):
    return " / ".join(f"{sum(layer[key] for layer in layers) / 2**20:,.2f}" for key in ("bytes", "zst"))


def chapter(table, bullets):
    data = json.loads(Path(__file__).with_name("results.json").read_text())
    rows = data["rows"]
    packages, dependencies, transitions = [], [], []
    for name, title in NAMES.items():
        row = rows[name]
        first, second = row["first"], row["second"]
        prefix = [row["common"], first]
        if "qt" in row:
            prefix.append(row["qt"])
        packages.append([
            title, size(first), size(row["qt"]) if "qt" in row else "In client", size(*prefix),
            size(second), f'{row["two_versions_bytes"] / 2**20:.2f}',
        ])
        host = [row["common_deps"], row["ui_deps"], row["runtime_deps"]]
        full = [*prefix, *host, data["electron"], row["browser_deps"], data["latin"], data["cjk"]]
        dependencies.append([
            title, size(host[1]), size(host[2]), size(*prefix, *host), size(row["browser_deps"]), size(*full),
        ])
        run = row["exercise"]
        transitions.append([
            title, run["partial"], run["future"], f'{run["wordmark_changed_px"]} / {run["rollback_delta_px"]}',
            run["worker_steps"], run["draft_restores"], run["submitted_lines"],
        ])
    qt = rows["qt"]
    plugins = [p.split("plugins/")[-1] for p in qt["qt"]["inventory"] if "/plugins/" in p]
    plugin_table = table(["Qt plugin area", "On this machine", "In prefix", "Mapped"], [
        [area, ", ".join(p.removesuffix(".so") for p in names),
         sum(p.startswith(area + "/") for p in plugins), sum(p in qt["mapped"] for p in names)]
        for area, names in data["platform_inventory"].items()
    ])
    return f"""<h3>What arrives on a Linux desktop?</h3>
    <p><strong>egui has the smallest first install. Qt has the smallest application-only update.</strong> That advantage depends on keeping the toolkit unchanged. A Qt library or plugin update needs its own compatible release; the test does not establish a patch-size advantage for that case.</p>
    <p>These are the selectable terminal clients from the native surface experiment, not the newer animation builds. The first release shares one Rust viewport, keeper, libghostty-vt and simdutf layer ({size(qt['common'])}). Qt ships its own dynamically loaded toolkit and X11 plugins here. Rust UI crates are linked into the other two clients.</p>
    <p><strong>MiB installed / MiB compressed.</strong> First UI is also the marginal package if the toolkit layer is already present. First install includes the shared core. Update is one complete replacement UI, not a binary delta. Both kept is installed space only, with one shared core and toolkit.</p>
    {table(['Client', 'First UI', 'Qt layer', 'First install', 'Update', 'Both kept'], packages)}
    <h3>What the host still supplies</h3>
    <p>All three also draw on {size(qt['common_deps'])} of common host files, including Bash and runtime libraries. Read across: extra linked dependencies of the UI and shipped plugins, then additional mapped libraries on the software seat. Native total includes both plus the installed prefix and common host files. None of these host files is charged as an application download.</p>
    {table(['Client', 'Linked host', 'Loaded extra', 'Native total', 'Extra browser libs', 'With browser + fonts'], dependencies)}
    <p>egui mapped GLX; GPUI mapped the software Vulkan driver. Both mapped Gallium and LLVM. Qt used the bundled XCB and Compose plugins and had no additional mapped libraries beyond the measured closure. This is why the host totals differ so much. Existing desktop drivers are not files a Rust app would normally ship.</p>
    <p>Adding the shared Electron {escape(data['electron']['version'])} Chromium runtime costs {size(data['electron'])} before its system libraries. Its linked host set is {size(data['electron_linked'])}; the table adds only files not counted already. Four Noto Sans and Mono regular/bold files add {size(data['latin'])}; a single Noto Sans CJK collection adds {size(data['cjk'])}. Those are a common font budget, not proof each engine opens every file. Browser and font bytes count once per installation, not per pane.</p>
    <h3>What changed during the update?</h3>
    {table(['Client', 'Half archive', 'Future wire', 'Pixels Δ up / back', 'Job steps', 'Draft restores', 'Result lines'], transitions)}
    <p>All {sum(row['exercise']['selectable'] for row in rows.values())} launches matched the selected worker transcript. Pixel counts compare a 104 × 47 wordmark crop against version one, with a luminance difference threshold of 20. Zero on return means the original crop was restored under that test.</p>
    {bullets([
        'Keep two real PTYs and one Rust viewport open. Launch the installed UI from a fresh home, select the worker transcript through the window and compare the external clipboard. Type a draft in the other pane. The controller remembers the edit event in memory, outside the replaceable process.',
        'Unpack a half-length archive, then try a complete package requiring join-v2 against the live join-v1 owner. Both must leave the current link and old editor intact. Unpack a compatible rebuild and atomically replace the current symlink. After the update, switch it back and relaunch the original.',
        'Check the running executable path, actual wordmark pixels and the same foreground process group responding even between windows. Re-enter the captured ASCII draft through XTest twice, verify it via the clipboard and submit only after rollback. This is assisted restoration, not native draft persistence, an IME test or an exactly-once delivery guarantee.',
    ])}
    <details><summary>Plugin inventory and scope of the numbers</summary>
    <p>Qt {escape(data['qt_version'])}: XCB only. Shipped: {escape(', '.join(plugins))}. Mapping counts are a snapshot, not evidence of exercising every function. Wayland, input frameworks and platform themes need separate qualification.</p>
    {plugin_table}
    <p>{escape(data['distro'])} {escape(data['system'])} · {escape(data['glibc'])} · private Xvfb :890. Regular-file sizes, not disk blocks. Each layer is an independent normalized tar stream compressed with zstd -3, one thread. Totals sum actual archives. Prefix counts come from unpacked files. The launcher uses the lab Python controller, not a shipped installer. No build caches, harness, temporary staging, signing overhead or profile data.</p>
    <p>Resolve ldd under a minimal environment on trusted binaries, including the UI, Qt plugins, Bash, keeper and viewport; include the fc-match helper for egui. Add mapped shared objects from the installed first release at run time, including data libraries. Deduplicate resolved paths within a stack. Treat the supplied software Vulkan driver as a test-host cost. This measures a seat, not a minimum or a redistributable Linux image. Desktop services, X server, OS data, alternative drivers and late-loaded modules are outside the count.</p>
    <p>Electron counts its complete directory including locales, notices and helpers, plus the linked dependencies of its executable, crash handler and sandbox. No browser launched in this update run; no guest app, Gents project, extra Node tree or browser runtime-loaded libraries included. The upgrade changed branding and title only, not dependencies or state schema. No distribution upgrade, power-loss, signing, authenticity, store or licensing validation.</p></details>
    <details><summary>Replay from the repository root</summary>
    <p>Use the <a href="https://github.com/shahzadlone/gentrix/blob/main/research/desktop-trial.md#native-terminal-surface">native surface environment</a> and trusted inputs. This layout expects Arch-style Qt 6 plugins, the matching keeper K with private libghostty-vt and simdutf, GHOSTTY_PREFIX, TRIAL_ELECTRON, HISTORY_LAVAPIPE with absolute driver path, populated offline NATIVE_CACHE, patchelf, bsdtar, zstd, Xvfb, Xauth, dbus-run-session and Python GTK, Pillow and Xlib. Use a short, private executable scratch path. Only results.json is intended to travel.</p>
    <pre><code>set -euo pipefail
umask 077
s=lab/desktop/engineering/surface
p=lab/desktop/engineering/dress/shipping
r=$(mktemp -d /tmp/gx.XXXXXXXX)
rustc --edition 2024 -O "$s/viewport.rs" -o "$r/view"
for n in qt egui gpui; do bash "$s/$n/build.sh" "$NATIVE_CACHE" "$r/$n"; done
bash "$p/build.sh" "$NATIVE_CACHE" "$r/second"
bash "$p/run.sh" "$r" "$r/second" "$K" "$r/run"</code></pre></details>"""
