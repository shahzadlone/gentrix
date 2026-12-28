"""A cooperative Gents reader, not an embedded desktop or an account session."""

from html import escape
from ...report import panels, read


REPLAY = '''# Repository root. W is a matching lab/workbench build directory.
# Export DEFRA_KIT and GHOSTTY_PREFIX as for the native workbench.
set -euo pipefail
umask 077
g=lab/desktop/engineering/continuity/guest
s=$(mktemp -d "$W/co.XXXXXX")  # short, private executable path
# Reuse the verified rc8 CLI or extract just the vendor package, without installing:
(
    cd "$s"
    curl -qfsSL https://github.com/gents-ai/gents/releases/download/v1.0.0-rc8/gents-x86_64-unknown-linux-gnu.tar.gz -o cli.tgz
    echo 'c2676f721bd4509602c80f49c2070874ac6f796fb48741cd0ca9eae25307b86f  cli.tgz' | sha256sum -c -
    tar xzf cli.tgz --strip-components=1
)
export PATH="$GHOSTTY_PREFIX/bin:$PATH"
bash "$g/run.sh" "$W" "$s/gents" "$s" "$s/out"
cat "$s/out/results.json"  # images/ contains lossless whole-window WebP frames'''


def chapter(table, figure, bullets):
    result = read('continuity/guest')
    x, w = result['xcb'], result['wayland']
    rows = dict(x['atspi']['rows'])
    base = 'engineering/continuity/guest/images/'
    shots = [
        ('Read', 'xcb-reading', 'Qt on X11. The right pane shows seven fields from Gents status and two tool documents. The local note is focused. Shell control is off.'),
        ('Reader lost', 'wayland-loss', 'Qt on Wayland. After the drag and reader kill, the last reading is marked stale. The note stays editable. Bash answered “survived” after an explicit retake.'),
        ('Park', 'wayland-park', 'Ctrl+P during a second read. The keeper returned no panes and no writer. The guest cannot attach from the parked page.'),
        ('Recover', 'wayland-return', 'Ctrl+P again. The old read finished at the provider but did not reopen the connection. The note and selection are still local.'),
        ('Read again', 'wayland-rejoin', 'After a separate timeout, the same shell shows “during”. A fresh attachment and tool read restored the live source, not the writer.'),
        ('Node lost', 'wayland-node', 'A new Qt window, still using the same reader. Killing Gents itself now produced a different error. A fresh window has no previous local note.'),
    ]
    gallery = panels('cooperative-reader', [(title, figure(base + name + '.webp', caption))
                                             for title, name, caption in shots])
    def timing(label, item):
        return [label, f'{x[item]} ms', f'{w[item]} ms']
    measures = [
        ['Initial attach / read tool sets', *[f"{r['reads_ms'][0][1]} / {r['reads_ms'][1][1]} ms" for r in (x, w)]],
        timing('Kill reader → stale label set', 'kill_to_stale_ms'),
        timing('Same kill → Bash answered', 'kill_to_echo_ms'),
        timing('Stalled read → Bash answered', 'during_stall_echo_ms'),
        timing('Same stall → reader detached', 'timeout_ms'),
        ['Split width before / after drag', *[' → '.join(map(str, r['guest_width'])) + ' px' for r in (x, w)]],
    ]
    privacy = ('In the first build, simply hiding the note left its contents readable through AT-SPI. '
               'In the revised build, parking moves the draft into window memory and empties the field. '
               'Neither backend exposed the text through that field while parked; recovery restored the editable note. ')
    details = bullets([
        'Private loopback only. The fixture ran gents init --node-name ridges --tool-package readonly, then runtime server with peer transport none, a meta-only tool ceiling and Bash off. Two separate CLI reads are not an atomic snapshot. “Not set” means no configured host.files.mode, not a permission decision.',
        'Bubblewrap gives the reader a read-only mount of the disposable node home, the CLI, /usr, an empty temporary directory, the socket directory and the isolated loopback. No workspace, display or session bus is mounted for it. The reader is trusted: it can use the disposable CLI identity. This tests its narrow interface, not hostile-code containment or Gents authorization.',
        'One serial reader, one client at a time. Requests ≤1 KiB, replies ≤8 KiB, at most 24 tool documents. No arbitrary lookup or paging. The GUI drops a read after two seconds; the adapter limits each CLI call to 1.5 seconds. It reads the trusted CLI output before projecting it. This does not bound the size of the underlying store or prove service capacity.',
        'Each timing is one observation. The driver checks Qt event logs or a new PTY output line at roughly 25 ms intervals. These are not frame times. Both runs verify the sole keeper shell PID and the entire selected Data pane after the window restart.',
        'Qt ' + result['qt'] + ' used xcb on Xvfb, then the Wayland plugin without DISPLAY under ' + result['weston'] + ' with a Pixman kiosk output on that private X server. XTEST supplied keys and pointer motions; images came from the outer display. Two Linux client paths, not two operating systems, physical input, GPU or screen-reader speech qualification.',
    ])
    return f'''<p><strong>Ask the guest for readings, not a window.</strong> In a scratch build of the native workbench we placed a Gents reader beside Files, Data and the keeper shell. The same view worked over X11 and Wayland without adopting another process’s window. The cooperative provider is ours. It calls the released Gents CLI against a real local node; it is not Gents Desktop, a conversation, a model response or an approval flow.</p>
{gallery}
<p><strong>Process ready did not mean agent ready.</strong> Gents reported <code>{escape(rows['Process'])}</code> for the process but <code>{escape(rows['Readiness'])}</code> for readiness, with {escape(rows['Runnable agents'])} runnable and {escape(rows['Unavailable agents'])} unavailable. Alt+G attached and ran <code>gents status --output json</code>. Alt+T added <code>gents config tools list --output json</code>. Both targeted the private runtime explicitly. The table shows configured file modes, not permission to use those tools.</p>
<h3>Which process failed?</h3>
{table(['Observed path', 'X11', 'Wayland'], measures)}
<p><strong>Reader lost.</strong> We moved focus from a controlled shell into the reader, selected “Unavailable agents” with the arrow keys and typed “{escape(x['note_after_return'])}” into a window-local note. The writer was released. Enter and the control shortcut there sent nothing to Bash. After an 80 px divider drag, we held Space on Tool sets, killed the provider and released Space. The stale button issued no additional read. Its replacement required a fresh attachment.</p>
<p><strong>Late reply.</strong> We suspended the provider with a read pending, parked and recovered the real tab, then resumed the provider. Its audit recorded the completed read; Qt had already abandoned that connection. Neither a hidden attach shortcut nor a read before reattachment worked. During a second suspension the original Bash answered before the read timed out. No automatic retry.</p>
<p>This exposed a real failure in a buffered version of the reader. Closing the stream after a broken pipe tried to flush the discarded reply again. The provider exited and the next attach failed. Sending directly on the socket, with no second flush on close, kept the failure local to that attachment.</p>
<p><strong>Window or node lost.</strong> Killing Qt left the provider and Gents running. A new window recovered {escape(x['data_selection'])} but not the local note, table, attachment or writer. On Wayland we then killed Gents and requested fresh data. The reader stayed alive, Bash answered “offline”, and restarting the same node and explicitly reattaching returned the same rows. The guest split is local, not a saved Rust pane.</p>
<h3>What crosses the boundary</h3>
<p>A private stream carries versioned JSON lines, not widgets, shell text or raw key events. The host pins a digest of the node identity. Attach negotiates status alone or status plus tools. Every following read must name the connection’s lease and next sequence. The adapter projects stable row IDs, labels and values. Qt supplies selection, keyboard navigation, focus and the note. The provider never receives the note. A socket lease prevents accidental reuse; it does not authenticate a remote user.</p>
<p>The private accessibility bus exposed a focused editable text field, a table with the selected row and both columns, and a button whose enabled state tracked availability. We used AT-SPI Action to reattach on both backends. {privacy}<strong>Parking is not a privacy lock.</strong> Treat accessibility clients as local readers. Keep notes explicitly local unless the user chooses protected storage; never reconstruct authority from a restored layout.</p>
<p><strong>Recommendation:</strong> implement a small typed reader contract first. Keep joins, ownership and disclosure in the Rust host before shipping. Let each platform render its own table and input. Use an external application for unsupported interfaces. Retain the separate-window trial as the comparison, not as a portable embedding API.</p>
<details><summary>Denied requests, limits and replay</summary>
{table(['Direct request to the provider', 'Only reply: error'], [[key, code] for key, code in result['denied'].items()])}
{details}
<p>Linux x86-64, unprivileged nested user and network namespaces, Bubblewrap, iproute2, util-linux, patch, pkg-config, C++17, Qt 6 Widgets and Network with both platform plugins, Xvfb with XTEST, xauth, mcookie, xdpyinfo, Weston 15, D-Bus, gdbus, AT-SPI registry and launcher under /usr/lib, Python 3.14 with PyGObject, python-xlib and Pillow. Use a short executable work area and the native kit paths. No existing home, account or model is needed. Online extraction only: <a href="https://github.com/gents-ai/gents/releases/tag/v1.0.0-rc8">Gents v1.0.0-rc8</a>. The runner verifies CLI SHA-256 <code>{result['digest']}</code> before use.</p>
<pre><code>{escape(REPLAY)}</code></pre></details>'''
