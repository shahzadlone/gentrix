"""The released Gents GUI as a separately hosted display, not a CLI preview."""

from html import escape
from ...report import panels, read

REPLAY = """# From the repository root. W contains matching lab/workbench builds;
# export DEFRA_KIT and GHOSTTY_PREFIX as in the native window replay.
set -euo pipefail
umask 077
g=lab/desktop/engineering/frontier/gents
s=$(mktemp -d "$W/gents.XXXXXX")  # short, private, executable disk
bash "$g/stage.sh" "$s/stage"     # downloads / extracts, no installation
bash "$g/run.sh" "$W" "$s/stage" "$s" "$s/out"
cat "$s/out/results.json"
# Inspect $s/out/images/*.webp; keep process logs private."""


def chapter(table, figure, bullets):
    d = read("frontier/gents")
    images = "engineering/frontier/gents/images/"
    shots = [
        (
            "local",
            "Right: the released Gents setup screen after typing “trails” and choosing Metatools only. Left: the real workbench has released shell control.",
        ),
        (
            "manager",
            "The managed launch stopped at systemctl. The guest has no access to the workstation’s user service manager.",
        ),
        (
            "request",
            "Fresh guest, real foreground node. Gents identified “ridges” and waited for device approval. No approval was issued.",
        ),
        (
            "offline",
            "The replacement Qt client and the original Bash. After the foreground node died, the same Gents GUI surfaced the failed request.",
        ),
    ]
    frames = [figure(images + name + ".webp", text) for name, text in shots]
    dock = d["dock"]
    wide, narrow, restored = dock["positions"]
    journey = panels(
        "dock-stage",
        [
            (
                "Inside",
                figure(
                    images + "inside.webp",
                    f"The Gentrix window now owns the split. Gents is {wide[2]} px wide. We entered “trails” into its setup field but did not start a node.",
                ),
            ),
            (
                "Drag",
                figure(
                    images + "dragged.webp",
                    f"The divider moved {wide[2] - narrow[2]} px. The keeper returned control only after an explicit request. Bash printed “resized”.",
                ),
            ),
            (
                "Park",
                figure(
                    images + "hidden.webp",
                    "Ctrl+P in Gentrix. The nested display is no longer viewable, the host returns no panes and the shell writer is free.",
                ),
            ),
            (
                "Recover",
                figure(
                    images + "recovered.webp",
                    f"The same Gents process, {restored[2]} × {restored[3]}, still shows “trails”. Maple Pass remains selected. The shell is read-only.",
                ),
            ),
        ],
    )
    local = d["local"]
    node = d["foreground"]
    rows = [
        [
            "First launch",
            f"{local['ready_ms']} ms",
            "Disposable home → Tool ceiling visible. No node running.",
        ],
        [
            "Kill Gents Desktop",
            f"{local['kill_to_reply_ms']} ms",
            "Wait for exit, return to Qt, take control and read “survived” from Bash.",
        ],
        [
            "Fresh launch with node",
            f"{node['ready_ms']} ms",
            "Includes local initialization and waiting for the server socket. Not a warm restart.",
        ],
        [
            "Kill Qt while it holds control",
            f"{d['qt_kill_to_release_ms']} ms",
            "Keeper reports release. The pending guest accepts Back before Qt returns.",
        ],
        [
            "Kill the node",
            f"{d['shell_ms']['offline']} ms",
            "Shell round trip only, after the visible guest error. Includes retaking control.",
        ],
    ]
    detail = bullets(
        [
            "The separate-window control uses a common X11 frame. Its children are the workbench and a nested Xephyr server. The in-client variant uses QWindow::fromWinId on that private server and QWidget::createWindowContainer under QSplitter. Rebuild with patch, pkg-config, a C++17 compiler and Qt 6 Widgets and Network.",
            "The trusted controller sets X focus and sends XTEST clicks and keys only to the outer Xvfb seat. Tesseract reads selected regions of the outer framebuffer; captures are lossless, whole-frame WebP. No DOM, web driver, injected form values, custom Gents page or substituted server.",
            "Each desktop gets a new Bubblewrap PID, network, IPC, mount and user namespace, a tmpfs home, a session bus and only the nested display socket and cookie. The probe compares namespace IDs, checks the missing workspace socket, counts X sockets and checks IPv4 TCP listeners at readiness. Xephyr and the outer controller are trusted. This is not a sandbox audit.",
            "Early reuse of the nested display produced a GTK MIT-SHM BadAccess and later blank frames. Both servers now omit MIT-SHM rather than sharing IPC. Each guest gets a new display as well as a new home. These observations do not identify a unique cause for the blank frames.",
            "Times are single observations, not medians. Readiness starts before the guest sandbox, after display startup, and includes OCR and process checks. Shell checks read a new line, not the typed command, and compare the only keeper PTY’s Bash PID. Xvfb, software rendering, fixed font metrics and English labels only.",
        ]
    )
    return f"""<p><strong>Gents Desktop ran beside Gentrix, without a shared shell or a signed-in account.</strong> The Linux release rendered its own onboarding UI, kept a typed node name across a side swap and contacted a real disposable node. It stopped at the device approval boundary. This is presentation integration, not an agent session.</p>
<h3>Inside a Gentrix tab</h3>
{journey}
<p>We patched a scratch build of the Qt client to put the nested display in a native splitter beside the workbench. A pointer drag changed the split, and the existing tab shortcut hid and restored both sides. We verified X window ancestry, geometry, visible text, the guest process and shell ownership independently. Moving focus to the guest released the writer. After recovery we took control explicitly and the original Bash answered “again”.</p>
<p><strong>What survived?</strong> The running GUI and the in-memory split, not a saved guest pane record. The lab supplied a private display ID, set focus and fitted the inner window after the drag in place of a window manager. The guest did not receive files or a workspace socket. This is not a portable way to adopt an arbitrary application.</p>
<h3>Compare a separate window</h3>
<p>For fault isolation we also tested an unmodified workbench and a guest in a common outer frame. Only this version used a scripted side swap and independent client restarts.</p>
{frames[0]}
<p>Compare the opening image. The same Gents window moved to the left, now 728 rather than 896 pixels wide. The field survived. After an explicit retake, Bash printed “moved”.</p>
<h3>Two ways to start</h3>
<p><strong>Local node.</strong> We selected the least permissive tool option and pressed Next. The desktop expected a user service manager. Giving a nested app the workstation’s systemd bus to get past this error would break the isolation being tested.</p>
{frames[1]}
<p><strong>Remote connect, entirely on private loopback.</strong> We started the paired executable from the same package with <code>gents init --engineer --tool-package minimal --no-default-packs</code> and <code>gents runtime server</code>. No model was selected. The local node used a disposable identity, port 9999, no peer transport, a metadata-only ceiling and Bash off. Request access reached the named node. We left the device unapproved.</p>
{frames[2]}
<h3>Three separate failures</h3>
{table(["Action", "Observed", "What the clock measures"], rows)}
{frames[3]}
<p>In the separate-window run the original shell answered {len(d["shell_ms"])} distinct commands. Focus moving to the guest released the writer; focus alone did not restore it. The workbench still showed {escape(d["row"])} at revision {d["revision"]}. No table data, terminal grant or user profile was passed to Gents.</p>
<p><strong>Keep node lifetime separate from pane lifetime.</strong> A shipping adapter needs a supported surface with resize acknowledgements and focus handoff, a way to attach to an independently managed node, and explicit device approval and revocation. Save layout and a reconnect reference, not cookies or node keys. Require a separate, one-use disclosure to share a selected row. This trial does not prove approved chat, draft recovery across guest death, GPU performance, accessibility, Wayland embedding or cross-platform support.</p>
<details><summary>Evidence, isolation and replay</summary>
{detail}
<p><a href="https://github.com/gents-ai/gents/releases/tag/v1.0.0-rc8">Official v1.0.0-rc8 amd64 Debian release</a>, extracted without installing. The <a href="https://github.com/gents-ai/gents/blob/56699e38c91eed831fa471f03804641462c07bdf/apps/gents-desktop/src-tauri/tauri.conf.json">release window settings</a> specify a 640 × 720 minimum. Both observed widths exceed it. The runner pins the archive, both executables and the Arch runtime additions. GUI SHA-256: <code>{d["sha256"]["gents-desktop-tauri"]}</code>.</p>
<p>Use Arch-compatible Linux x86-64 with unprivileged nested user namespaces, read-only OverlayFS, procfs, Bubblewrap 0.13.1, util-linux, iproute2, GTK 3.24.52 and the usual WebKitGTK runtime libraries. The stage adds WebKitGTK 2.54.4, Xephyr 21.1.26, appindicator and missing libraries. Have curl, bsdtar, D-Bus 1.16.4, Xvfb, xauth, XTEST, xdpyinfo, Noto fonts, Tesseract 5.5.5 with English, Python 3.14, Pillow 13 and python-xlib 0.33 on the native kit paths. The run needs no network uplink. Do not supply a session bus, existing profile, account or model.</p>
<pre><code>{escape(REPLAY)}</code></pre></details>"""
