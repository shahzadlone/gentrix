"""One chronological workspace, not a montage of independent studies."""

from html import escape as h
from ..report import cards, page, panels, read

REPLAY = r"""# Arch-compatible Linux x86-64. Use a short, executable disk-backed directory.
set -euo pipefail
umask 077
W=$(mktemp -d "$HOME/gx.XXXXXXXX")
export GHOSTTY_PREFIX=${GHOSTTY_PREFIX:-/usr} DEFRA_KIT="$W/kit"
bash lab/storage/fetch.sh "$DEFRA_KIT"
GENTRIX_WEB=1 bash lab/workbench/build.sh "$W"
export LD_LIBRARY_PATH="$DEFRA_KIT:$GHOSTTY_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
mkdir "$W/cli"
curl -fsSL https://github.com/gents-ai/gents/releases/download/v1.0.0-rc8/gents-x86_64-unknown-linux-gnu.tar.gz -o "$W/gents.tgz"
echo "c2676f721bd4509602c80f49c2070874ac6f796fb48741cd0ca9eae25307b86f  $W/gents.tgz" | sha256sum -c -
tar xzf "$W/gents.tgz" -C "$W/cli" --strip-components=1
export GENTRIX_GENTS="$W/cli/gents"
uv venv --python /usr/bin/python3.14 "$W/phone"
export PHONE_PYTHON="$W/phone/bin/python" PLAYWRIGHT_BROWSERS_PATH="$W/browser"
uv pip install --python "$PHONE_PYTHON" playwright==1.66.1 greenlet==3.5.6
"$PHONE_PYTHON" -m playwright install --only-shell chromium
bash lab/desktop/engineering/joined/run.sh "$W" "$W" "$GENTRIX_GENTS" "$W/report"

# Independent interactive session. The private reader only runs in the test.
export GENTRIX_LENSES="$W/installed"
mkdir -m 700 "$GENTRIX_LENSES"
install -m 600 lab/desktop/engineering/advance/sdk/*.lens "$GENTRIX_LENSES/"
bash lab/workbench/demo.sh "$W" "$W/session"
# After closing all windows, stop the disposable shell (explicit END confirmation):
bash lab/workbench/demo.sh "$W" "$W/session" stop"""


def joined(document, table, figure, bullets):
    data = read("joined")
    events = data["requests"]
    reads = [event for event in events if event["op"] == "read"]

    def shot(name, caption):
        return figure("engineering/joined/images/" + name, caption)

    def frames(key, entries):
        return panels(
            key,
            [
                (label, shot(name + ".webp", caption))
                for label, name, caption in entries
            ],
        )

    def ms(key):
        return f"{data[key]:,.1f} ms"

    ratio = data["ratio"]
    path = "https://github.com/shahzadlone/gentrix/"
    chapters = {}
    chapters["workspace"] = (
        "One workspace",
        "Follow a row from a live shell",
        "A keeper runs Bash. One native window opens Files and Data and adds a temporary view beside them. No background tool receives the terminal writer.",
        frames(
            "desk",
            [
                (
                    "1 · Open",
                    "workspace",
                    "Files opened routes.csv. Down chose Maple Pass. The real PTY printed styled text, then a command typed into the native draft returned independent.",
                ),
                (
                    "2 · Choose",
                    "choices",
                    "A single divider drag changed the durable split. Row tools lists eligible packages and the local browser review. Opening the menu alone does not share the row.",
                ),
                (
                    "3 · Convert",
                    "card",
                    "The trail lens converted the approved 11.9 km distance to miles in a separate process. The phone saw no permission for that read.",
                ),
                (
                    "4 · Inspect",
                    "record",
                    "A fresh choice disclosed the same row to the record lens. Selecting a package removed after discovery subsequently produced no result.",
                ),
            ],
        )
        + cards(
            [
                (
                    "Real cell color",
                    f"{data['color_pixels']:,} px",
                    "Exact green background pixels in the captured shell region, not a text-only assertion.",
                    False,
                ),
                (
                    "Split intent",
                    f"{ratio} : {100 - ratio}",
                    "Eight synthetic pointer moves. One saved layout revision on release.",
                    False,
                ),
                (
                    "Recipients",
                    "One at a time",
                    "The window waits for a named approval. A changed revision or provider closes the dock.",
                    False,
                ),
            ]
        )
        + "<p>Two independent presentations of one row; neither gets a file path or an input grant. A short-lived connection owns each dock permission. Removing the package after discovery produced no result. Reinstalling the identical file could not redeem the abandoned read. The driver also disconnected a borrower before the read and verified revocation. A fingerprint distinguishes code revisions; it does not authenticate a local process. These probes assume a trusted user and reviewed installations.</p>"
        + "<details><summary>How the live grid differs from plain capture</summary><p>The keeper sends physical rows plus sparse style runs, soft wraps, cluster widths and UTF-16 lengths, active screen and cursor. Unchanged polls skip the grid. Qt derives painting, selection, copy and accessible geometry from those spans, not a second terminal parser. A separate live widget trial checks short and tall views, wide characters at a wrap, selection, recoloring and alternate screen restoration. The desktop shows the active screen, not full scrollback. Blink is steady and underlines are solid. Input is a native line draft, not a full interactive terminal emulator.</p></details>",
    )
    chapters["review"] = (
        "Gents review",
        "The page can ask. It cannot type.",
        "The native host supplies a snapshot to an embedded Qt WebEngine page. The only checks here are local configuration validations with the real Gents executable.",
        frames(
            "web",
            [
                (
                    "Retired field",
                    "invalid",
                    "A real diagnostic from the packaged CLI. No account, network call or model inference is needed to catch an invalid pack.",
                ),
                (
                    "Current pack",
                    "review",
                    "The current template passed offline validation. The page is a client of a narrow action, not a shell or Gents Desktop.",
                ),
                (
                    "Renderer killed",
                    "lost",
                    "Only the renderer belonging to this window was terminated. The terminal still accepted echo survived. The window did not rerun the check.",
                ),
            ],
        )
        + cards(
            [
                (
                    "Retired template",
                    ms("legacy_ms"),
                    "From click injection through the invalid state.",
                    False,
                ),
                (
                    "Current template",
                    ms("valid_ms"),
                    "Same check with a supported template.",
                    False,
                ),
                (
                    "Kill → shell reply",
                    ms("kill_to_shell_ms"),
                    "Includes observing renderer loss and typing into the original shell.",
                    False,
                ),
            ]
        )
        + "<p>A new review used a distinct renderer and a new disclosure. The test checked a valid pack again, selected Cascade Pass, and observed the old review close. No browser or validation grant is reconstructed from the catalog.</p>"
        + "<h3>Why a browser changed shell control</h3>"
        + "<p>In the first X11 run, adding WebEngine replaced the desktop’s native window. The old XID was no longer drawable. The desktop correctly relinquished its writer on focus loss. Reacquiring the XID for the private display let the test continue, but the operator had to take control again.</p>"
        + panels(
            "surface-fix",
            [
                (
                    "Original · read only",
                    shot(
                        "before.webp",
                        "First build, same fixture. After opening the page, the shell says Read only. The trial explicitly took control again before exercising the renderer crash.",
                    ),
                ),
                (
                    "Child surface · retained",
                    shot(
                        "review.webp",
                        "The review container now gets its own native surface without forcing native ancestors. The test requires the original top-level XID and writer to survive both template checks.",
                    ),
                ),
            ],
        )
        + "<p>Only the first capture is a separate baseline run. For the comparison, place the WebEngine view directly in the ordinary dock body instead of using WA_DontCreateNativeAncestors and WA_NativeWindow. The new XID guard is expected to fail on this setup. The fix does not suppress focus events or automatically take control. Repeat on real compositors, with scaling and screen readers, before treating this as a portable solution.</p>"
        + "<details><summary>What the embedded review can do</summary><p>A private WebEngine profile loads one bundled page. The host checks the Linux renderer’s nested PID namespace, no-new-privileges and seccomp state before populating text nodes. The page has no exposed shell bridge. Two intercepted links choose templates; neither navigates. Bubblewrap reads a manifest from stdin, mounts it read-only and verifies the pinned CLI bytes before running config validate. The retired field must produce an unknown-field diagnostic and exit 1; the supported pack must return offline_shape, one context, one tool and exit 0. This does not check whether the facts in the selected row are true.</p></details>",
    )
    chapters["handoff"] = (
        "Phone",
        "Continue while the desktop is gone",
        "A separate touch viewport reads from the same inspector over private TCP. An interrupted response is not proof that the request failed.",
        '<div class="pair">'
        + shot(
            "interrupted.png",
            "One read consumed, zero bytes of the response delivered. Refresh asked only for metadata.",
        )
        + shot(
            "delivered.png",
            "After fresh approval, desktop termination released the writer. The still-open page received the exact Cascade Pass fields while no desktop was running.",
        )
        + "</div>"
        + table(
            ["Explicit tap", "Outcome", "Returned to page", "Read body", "Fetch"],
            [
                [
                    name,
                    r["outcome"],
                    f"{r['received']} B",
                    r.get("trail", "—"),
                    f"{r['client_ms']:.1f} ms",
                ]
                for name, r in zip(
                    ["Interrupted", "Without desktop", "After coordinator restart"],
                    reads,
                    strict=True,
                )
            ],
        )
        + f"<p>The driver matched all {len(events)} POSTs to client actions and timings. The cut discarded {reads[0]['discarded']} bytes after Rust consumed permission. No automatic resend appeared in the 1.4 s quiet interval or the rest of this journey. A new coordinator exposed no old approval. A new explicit share delivered the row again.</p>"
        + "<p>Sandboxed Chromium, 390 × 760, in a network namespace with loopback only. Injected delay: 35 ms per leg. This is not a phone OS, public listener, authenticated device link, WAN throughput test or network migration.</p>",
    )
    chapters["restore"] = (
        "Recovery",
        "Bring back layout, not authority",
        "The keeper, provider, window and coordinator have separate lifetimes. Losing a view must not restart the job or resurrect an approval.",
        frames(
            "recover",
            [
                (
                    "Parked",
                    "parked",
                    "Park hid the data panes and closed the temporary result. The inspector refused even the pane list. The writer was released.",
                ),
                (
                    "Reattached",
                    "restored",
                    f"The replacement window opened on revision {data['revision']} with Cascade Pass selected and the saved split. No control grant, browser or prior row approval returned.",
                ),
            ],
        )
        + table(
            ["Disruption", "What the driver verified"],
            [
                (
                    "Window killed",
                    "Writer released. A separately approved read remained usable by the phone until consumed.",
                ),
                (
                    "Files provider killed",
                    "Shell answered while Files was offline. A newly registered provider rechecked pins. The unused share did not survive.",
                ),
                (
                    "Park and recover",
                    "Park denied the inspector and released control. Recover reopened the same underlying shell.",
                ),
                (
                    "Coordinator killed with control and approval outstanding",
                    "Same epoch, PID, output, selected grid, rows and split. Both permissions gone. The existing phone page rejoined.",
                ),
                (
                    "Cold copy rollback",
                    f"Advanced a disposable layout to r{data['advanced']}, then restored r{data['revision']}. Verified matching native document ID and all {data['commits']} commit records.",
                ),
            ],
        )
        + f"<p>The closed backup contained {data['catalog_bytes']:,} logical bytes. It did not contain the displayed trail names, tested command markers or grant fields in its layout payload. The exact source files and original keeper were still present. A catalog backup is not a VM checkpoint, live store copy or replacement for a project backup.</p>",
    )
    chapters["method"] = (
        "Reproduce",
        "Run it, then break it",
        "One short Linux journey. These are individual observations on one machine, not a latency distribution or a toolkit ranking.",
        table(
            ["Interval", "Observed", "End condition"],
            [
                [title, ms(key), end]
                for title, key, end in [
                    ("Open window", "open_ms", "First applied layout"),
                    (
                        "Shell command",
                        "shell_ms",
                        "Keyboard input through observed output",
                    ),
                    ("Trail lens", "trail_ms", "Alt shortcut through constructed card"),
                    (
                        "Record lens",
                        "record_ms",
                        "Alt shortcut through constructed card",
                    ),
                    ("First page", "guest_ms", "Alt shortcut through ready signal"),
                    (
                        "New renderer",
                        "reopen_guest_ms",
                        "Fresh authorization through ready signal",
                    ),
                    (
                        "New desktop",
                        "new_window_ms",
                        "First layout after killing the client",
                    ),
                    (
                        "Provider offline",
                        "offline_shell_ms",
                        "Keyboard input through observed output",
                    ),
                    (
                        "Restart host",
                        "coordinator_ms",
                        "Reopened coordinator through permission and layout checks",
                    ),
                    (
                        "Reopen desktop",
                        "restored_window_ms",
                        "First applied layout after host restart",
                    ),
                    (
                        "Rollback",
                        "rollback_ms",
                        "Start restored store through layout and permission checks",
                    ),
                ]
            ],
        )
        + "<p>Monotonic wall time includes XTEST dispatch, Qt shortcut animation where applicable and polling at 25 ms. State signals are not photons. Captures use the private X screen after composition, outside the measured interval. The same Bash PID and single PTY are checked across failures. The final backup is taken with the writer process stopped and reopened against the same live keeper.</p>"
        + "<h3>Try the native build</h3>"
        + bullets(
            [
                "Press Alt+N, then Enter on routes.csv. Select a row. Ctrl+Shift+E opens Row tools. Choose a destination by name. The dock is a temporary view; a new selection, changed layout or park closes it.",
                "Open Gents review. Compare Retired field with Current pack. Ctrl+L returns to the draft. Ctrl+Shift+T takes or releases shell control. Only run commands you intend to execute.",
                "Ctrl+Shift+S is a different action: an unaddressed one-use grant for the local inspector. Do not expose either socket. Ctrl+P parks or recovers this lab tab. No expiration timer here.",
            ]
        )
        + f'<p>Recorded with Linux {h(data["kernel"])}, Python {h(data["python"])}. Start with the <a href="{path}blob/main/research/desktop-trial.md#joined-workspace">pinned native dependencies</a>. Include Qt WebEngine Widgets for this run, Linux user and network namespaces, Bubblewrap, Qt xcb, Xvfb and Python Xlib and Pillow. Run unprivileged with short paths. Stage downloads first. No software is installed system-wide by these commands.</p>'
        + "<details><summary>Build, exercise and open interactively</summary><pre><code>"
        + h(REPLAY)
        + "</code></pre></details>"
        + f'<p><a href="{path}tree/main/lab/desktop/engineering/joined">Trial sources</a> · <a href="{path}tree/main/lab/workbench">Native client</a>. All data includes hashes and the ordered gateway log. Only synthetic fixtures and rendered captures are published.</p>'
        + "<h3>What to carry forward</h3><p>Keep the session independent and the review disposable. Next, measure long-running scrollback and reflow under input, external accessibility, full IME transfer, authenticated physical phones, cooperative Gents GUI embedding and upgrade-safe catalog retention. This is one workspace, not proof of those remaining properties.</p>",
    )

    def styled(*args, **kwargs):
        kwargs["css"] += (
            "article pre{max-width:100%;overflow:auto;padding:1rem;background:var(--card);border-radius:12px;font-size:13px;line-height:1.55}.pair{display:grid;grid-template-columns:repeat(2,minmax(0,320px));gap:22px;justify-content:center}@media(max-width:640px){.pair{grid-template-columns:minmax(0,285px);gap:0}}"
        )
        return document(*args, **kwargs)

    return page(
        styled,
        "Joined workspace",
        "One live workspace",
        "Choose a row. Run a local Gents check. Lose the page, the phone reply and the desktop. Follow the original shell and its workspace through recovery.",
        chapters,
        data,
        [
            ("1", "Live shell"),
            ("2", "Installed lenses"),
            (str(len(reads)), "Phone read attempts"),
            (str(data["commits"]), "Native commit records"),
        ],
        shot(
            "review.webp",
            "One native window · live terminal, Files, Data and an embedded browser review. Click any capture to enlarge it.",
        ),
    )
