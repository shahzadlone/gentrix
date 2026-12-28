"""A local, opt-in workbench row reviewed through a disposable browser."""

from html import escape as h
import json
from pathlib import Path

from ...report import cards, panels


REPLAY = r'''# Bash, from the repository root. Stage dependencies before the disconnected run.
set -euo pipefail
umask 077
S=$(mktemp -d /tmp/gx.XXXXXXXX)
mkdir "$S"/{kit,root,cli,home}
export PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH="$S/browser"
export DEFRA_KIT="$S/kit" GHOSTTY_PREFIX="$S/root/usr"
get() {
  curl -qfsSL "$1" -o "$S/archive"
  echo "$2  $S/archive" | sha256sum -c -
}
arch=https://archive.archlinux.org/packages
get "$arch/l/libghostty-vt/libghostty-vt-1.0.2-1-x86_64.pkg.tar.zst" \
  01e22903cee27febfae677e427625e6d7f78116c1fa4e0d54750a3bd56118b62
bsdtar -xf "$S/archive" -C "$S/root" usr
get "$arch/s/simdutf/simdutf-9.3.3-1-x86_64.pkg.tar.zst" \
  467877939c1cb41d40b7c8b6621d7c79d5743a09ac766f0244c45f6c8fdc58b6
bsdtar -xf "$S/archive" -C "$S/root" usr
get https://github.com/sourcenetwork/defradb.rs/releases/download/v0.20.0/defra-ffi-lean_v0.20.0_linux_amd64.tar.gz \
  313ce4e0b69e95ccb9d18262065a8df056db7ab5d1001a859eb14cb6e08fd6b4
tar xzf "$S/archive" -C "$DEFRA_KIT" defra.h libdefra_ffi.so
get https://github.com/gents-ai/gents/releases/download/v1.0.0-rc8/gents-x86_64-unknown-linux-gnu.tar.gz \
  c2676f721bd4509602c80f49c2070874ac6f796fb48741cd0ca9eae25307b86f
tar xzf "$S/archive" -C "$S/cli" --strip-components=1
bash lab/workbench/build.sh "$S/bin"
uv venv --python 3.14.10 "$S/venv"
py="$S/venv/bin/python"
uv pip install --python "$py" playwright==1.66.1 greenlet==3.5.6
"$py" -m playwright install --only-shell chromium
echo "f97d08df3502f909fdcaec1d608ae12b3e0e9b461aa9414e6335a43aa1c764ad  $PLAYWRIGHT_BROWSERS_PATH/chromium_headless_shell-1260/chrome-headless-shell-linux64/chrome-headless-shell" | sha256sum -c -

# New user and network namespaces. No display, browser profile or account inherited.
probe=lab/desktop/engineering/advance/guests/probe.py
unshare --user --map-current-user --net env -i PATH=/usr/bin HOME="$S/home" \
  LD_LIBRARY_PATH="$DEFRA_KIT:$GHOSTTY_PREFIX/lib" PYTHONDONTWRITEBYTECODE=1 \
  PLAYWRIGHT_BROWSERS_PATH="$PLAYWRIGHT_BROWSERS_PATH" \
  "$py" "$probe" "$S/bin" "$S" "$S/cli/gents" "$S/out"
echo "Review $S/out/{results.json,rejected.png,accepted.png}"'''


def chapter(table, figure, bullets):
    data = json.loads(Path(__file__).with_name('results.json').read_text())
    images = 'engineering/advance/guests/'
    summary = cards([
        ('Original shell', f'{data["kill_to_shell_ms"]} ms', 'From killing Chromium to a fresh reply with the same Bash PID.', False),
        ('New browser', f'{data["kill_to_denial_ms"]} ms', 'From the same kill to a denied read. The earlier approval was spent.', False),
        ('Old page', 'No command' if not data['stale_sent'] else 'Sent', 'The host changed rows. A second check did not follow the new selection.', False),
    ])
    screens = panels('advance-guest-review', [
        ('Before interruption', figure(images + 'rejected.png', 'The lab page shows the first Gents diagnostic. The retired field is still checked.')),
        ('After approval', figure(images + 'accepted.png', 'A new Chromium process, a new approval for Maple Pass and a valid template. The CLI counted one context and one tool configuration.')),
    ])
    checks = table(['Selection', 'Revision', 'Template', 'Gents result', 'Exit', 'Shell round trip'], [
        [r['trail'], r['revision'], r['template'], r['status'], r['exit'], f'{r["shell_ms"]} ms']
        for r in data['checks']
    ])
    observations = bullets([
        'Read attempts in order: ' + ' → '.join(data['reads']) + '. Each successful read also failed an immediate replay on the inspection socket.',
        'The original keeper, shell writer, provider and selected table survived SIGKILL of the browser process. The replacement browser started without the row.',
        'The host then approved Cascade Pass while the old page still showed Maple Pass. Its check was refused and its row cleared; a fresh page consumed the new approval.',
    ])
    return f'''<p>A browser button checked a real Gents configuration in the existing workbench terminal. The browser never received a shell grant. Its only choices were to read the approved row or check one of two local templates.</p>
{summary}{screens}{checks}{observations}
<p><strong>Keep the shell and approvals at the host.</strong> A replacement browser can ask again without restarting the workspace. This tests a lab page and the packaged CLI, not Gents Desktop, an embedded web view or an authenticated agent. No configuration was applied and no inference ran.</p>
<details><summary>Method, failures and exact offline replay</summary>
<p>One five-trail fixture, one native workbench coordinator, a DefraDB layout and a keeper PTY. The trusted Python driver selects and approves via the workspace socket. A main-frame Playwright binding reads through the inspection socket, pinned to pane, revision and selection. The driver builds a context ID from the trail and serializes the four fields into its system prompt. Only the synthetic manifest is mounted as project input, read-only, in a new Bubblewrap namespace with an empty home, the CLI and system tools.</p>
<p>The browser sends an action name, not a path, prompt or command. The driver rechecks the selection and sends a fixed script plus a sequence number through its original writer. Bash runs <code>gents config validate --root /config</code>. The page displays compacted JSON fields and the actual exit status read from the terminal grid. The retired <code>enable_bash</code> field caused exit 1; removing it passed <code>offline_shape</code>. Neither success proves the trail facts, tool behavior or validity against a live node.</p>
<p>Shell times include dispatch, isolation, CLI, jq and polling for terminal output, not the browser click or paint. Kill times include observing context closure. This was a single local sequence, not a latency distribution. The browser died between completed jobs, not mid-command. An approved copy cannot be recalled. The bridge trusts the local page and driver; this is not a general untrusted-site broker.</p>
<p>Chromium {h(data['chromium'])}, Playwright {h(data['playwright'])}, Python {h(data['python'])}; {h(data['gents'])}. Both browser launches used Chromium sandboxing and an offline context. Renderer PID namespace depths / seccomp filter counts: {', '.join(str(r['pid_levels']) + ' / ' + str(r['seccomp_filters']) for launch in data['renderers'] for r in launch)}. The headless shell could not load <code>chrome://sandbox</code>; the probe instead checks Linux process status, including no-new-privileges and filter mode. The first 460 px viewport overflowed; both captured 880 × 508 pages pass the no-scroll check.</p>
<p>Linux x86-64, Arch-compatible /usr layout, unprivileged nested user and network namespaces, /proc, no display required. Run as non-root on an executable scratch volume. Native prerequisites: Rust 1.100 with Cargo locks, C/C++17, pkg-config, Qt 6.12.1 Widgets and Network for the shared build, Highway 1.4.0, Bash 5.3.20, util-linux 2.42.4, Bubblewrap 0.13.1, jq 1.8.2, Chromium shared libraries and Noto Sans/Mono (2026.12.01). Install uv, curl, tar and bsdtar for staging. The measured run reused these native binaries and staged packages; the isolated command needs no network.</p>
<pre><code>{h(REPLAY)}</code></pre></details>'''
