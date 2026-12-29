# Linux desktop experiment: who should own the browser?

**Start here:** [GUI field guide](desktop-guide.html) · [decision record](desktop.md#direction) · [native controls and replay](desktop-controls.html#method) · [live shell build](#run-a-real-workspace) · [decision policy](../PLAN.md#desktop-experiment-policy). This file preserves earlier measurements and their reproduction steps. The first shortlist is historical.

**[Read the decision brief](desktop-brief.html) · [Open the full offline lab](desktop-lab.html)** — download either file and open it directly in a browser. The second round adds live resizing, terminal engines, browser recovery, the actual workspace study, accessible input and fractional scaling. The original measurements below are from `158309f`. See [how to reproduce the follow-up](#second-round).

[Decision record](desktop.md) · [Source](../lab/desktop/) · [All 32 paired samples](../lab/desktop/results.csv) · [Remaining acceptance tests](desktop.md#the-trial)

**Continue with a Rust shell and an on-demand browser process. Do not lock the toolkit yet.** Rune showed the first terminal output far sooner and with less memory than the other clients. That advantage did not carry over to every operation. Electron used the least proportional memory with both pages open. Qt Quick and Electron moved the divider in about a quarter of the time our Rune bridge took on nested Wayland.

That argued for testing an event-driven Rune bridge, not shipping the polling bridge. The original offscreen path failed the text and accessibility probes, and the faster frame path still showed fewer intermediate divider positions on the GPU. The GTK measurements included Python and a package wrapper, not a Rust GTK build.

## Results

Four rotating rounds per client per backend. Each round launched a fresh desktop and then a replacement against the same profiles and shell. All **32 pairs (64 desktop launches)** passed the shared assertions. We also terminated the CEF host in all eight Rune pairs. The shell remained usable in all eight. There was no equivalent full browser-host kill in the other clients; this is not a comparative crash ranking.

Medians, rounded to milliseconds and MiB. **Pages** is the additional time *after requesting* two pages, not time from app launch. **PSS** counts a shared memory page in proportion to the processes sharing it. Both memory columns are snapshots of the client and its discoverable descendants, not deltas or peaks.

| Display / client | First shell frame (ms) | Pages (ms) | Divider (ms) | Recover (ms) | Replacement shell (ms) | Shell PSS (MiB) | With pages (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wayland · Rune + CEF | 29 | 313 | 124 | 13 | 29 | 35 | 350 |
| Wayland · Electron | 379 | 84 | 31 | 14 | 374 | 234 | 279 |
| Wayland · GTK + WebKitGTK | 168 | 477 | 46 | 14 | 167 | 48 | 428 |
| Wayland · Qt Quick + WebEngine | 305 | 279 | 31 | 14 | 244 | 194 | 413 |
| X11 · Rune + CEF | 28 | 248 | 39 | 5 | 27 | 32 | 353 |
| X11 · Electron | 355 | 73 | 31 | 5 | 323 | 258 | 304 |
| X11 · GTK + WebKitGTK | 221 | 416 | 48 | 5 | 207 | 113 | 429 |
| X11 · Qt Quick + WebEngine | 299 | 222 | 10 | 9 | 232 | 175 | 381 |

Rune's Wayland divider took **121–133 ms** across four trials versus **30–32 ms** for Qt. This is a single resize from 550/550 to 650/450, not a continuous drag. Rune's first X11 page pair took 521 ms; the median was 248 ms. Four trials are enough to see large differences here, not to estimate startup tails or promise a particular experience on a laptop.

### Terminal updates with two browsers visible

The controller writes one character to the Rust PTY, reads the shell echo, sends the updated text to the client and waits for the terminal region to change. Twelve sequential echoes per round, 48 per cell. Median / nearest-rank p95 in ms:

| Client | Nested Wayland | X11 |
| --- | ---: | ---: |
| Rune + CEF | 17.9 / 18.5 | 4.8 / 5.2 |
| Electron | 14.9 / 19.1 | 14.9 / 19.4 |
| GTK + WebKitGTK | 32.2 / 36.3 | 18.0 / 19.2 |
| Qt Quick + WebEngine | 18.2 / 32.1 | 9.5 / 10.0 |

This is **not** physical key-to-photon latency. It includes pipes, text projection, UI work, virtual display scheduling and framebuffer sampling with a 4 ms retry interval. No keyboard dispatch, IME, GPU presentation timestamp or direct-terminal baseline. The [performance gates](../PLAN.md#measurements-to-collect-not-results) remain open.

## What actually ran

1. A separate [Rust process](../lab/desktop/pty.rs) owns a real Linux PTY and interactive `/bin/sh`. It obtains the PID and `uname` output before timing. Each client displays this output: Rune grid, Electron text view, GTK label or Qt text. This small ASCII workload is not a VT parser, interactive editor or scrollback engine.
2. The [driver](../lab/desktop/trial.py) opens the same loopback [fixture](../lab/desktop/page.html) in two live views at one origin. Work and Review must start clean, keep different root-path cookies and local storage, and read the correct values after a clean client restart. The HTTP server retains the same port within a pair. Profiles are temporary and contain no real accounts.
3. XTest clicks each page's button, which fills a draft tied to its document ID. A real client overlay spans the seam. The same two points must hit the overlay, not either button. After dismissal the client invokes one fixed JavaScript action on the **existing Work document**. The test checks IDs, counters and the absence of a Review action. This proves targeting for the fixture, not agent permissions, a debugger session or control of arbitrary websites.
4. Resize both pages, begin an unfinished shell command, send twelve echo characters, hide both pages, wait 100 ms, then show them. Check the new viewport widths and click again. The same two documents and drafts must be there. Recover times end at visible header pixels, not the subsequent successful click. This tests retained views, not expiry, memory pressure or restoration after process death.
5. Quit the desktop, not the PTY owner. A replacement desktop gets the current transcript, opens both **new documents** from the saved profiles and completes the pending command in the original shell. The shell must print the same PID. No browser draft is claimed to survive a desktop restart.
6. On Rune only, before completing that command, make a new draft and kill just the trial's CEF child. Both pages must disappear; the terminal must remain visible and paint the completed command. The client warns about lost page state instead of silently loading the same URL and presenting it as restored.

**Paired captures from one X11 run.** The overlay covers two active buttons. After desktop replacement and forced browser loss, compare the PID in the command result with the original shell PID.

![Rune overlay intercepting both pages](../lab/desktop/overlay.png)

![Browser process lost; shell completes the original command](../lab/desktop/browser-loss.png)

## What changed the assessment

- **[Rune](../lab/desktop/rune/) + [CEF](../lab/desktop/cef/):** one client process at shell display, eleven with pages. The helper has two request contexts. It publishes full software BGRA frames by atomic rename on tmpfs. Rune checks for changed frames every 33 ms, converts channels and paints the textures. One full pair is 2,112,000 payload bytes before conversion. The delay cannot be attributed to Rune alone. Test frame-ready notification, bounded shared buffers, damage updates and accelerated import separately. Never bind input to stale pixels while the new frame is pending. Qualify shutdown off the UI thread as well.
- **[Electron](../lab/desktop/electron.cjs):** seven processes before opening the web panes, nine afterward. Chromium already runs for the shell. In pilot runs one visible sibling stayed white and never reported its animation frame. Disabling background throttling on the trial views allowed both to progress. Check parked CPU use before adopting this setting. The private session logged a GLib context assertion on exit even though the client returned success.
- **[GTK](../lab/desktop/gtk_trial.py):** one process then fourteen. Separate WebKit network sessions and persistent cookie stores worked. The default Wayland renderer failed with a lost Vulkan surface in the virtual display; the measurements use Cairo for GTK on both backends. The private bus has no accessibility service. This is neither an accessibility pass nor a native GPU failure verdict.
- **[Qt Quick](../lab/desktop/qt/):** one process then six. Two WebEngine profiles and a scene overlay worked without a custom frame bridge. Qt and Electron logged transient GPU command-buffer failures under virtualization. Recheck on hardware. Compare packaging and [license obligations](desktop.md) before adopting Qt.

No renderer sandbox disabling flags were used. Cookie separation is not a sandbox audit. Page popups, disposable profiles, actual sign-in, downloads, DevTools, revocation during navigation, keyboard takeover, Orca screen-reader navigation, mixed DPI, energy, graphics memory, high output, packaged upgrades and rollback are **not** qualified. Test those before treating A1 as delivered. If Rune cannot expose both live page trees or deliver correct IME and pointer placement during drag, switch the integration experiment to Qt rather than trading away those behaviors for startup time.

## Reproduce on Linux

Measured on x86-64 Linux 7.3.8-1-cachyos, Ryzen 7 5800X, 16 logical CPUs, powersave governor. Xvfb 26.1, 1100×680×24 at unit scale. Wayland clients had no `DISPLAY`; Weston 15.0.1 itself used the second Xvfb as its output with the Pixman renderer, **not XWayland**. Temporary profiles and frame files were on tmpfs. Separate private D-Bus session, loopback fixture, software rendering requested. No disk cache flush, fixed thermal state, physical GPU comparison or network isolation claim. PSS excludes the common shell owner, HTTP driver, displays, external services and any reparented processes. Missing `/proc` access invalidates a PSS sample. Snapshots are taken at first shell text and after both ready reports, not after a settling interval.

Build outside the repository. Use a disposable unprivileged Linux environment with working browser sandboxes, Rust 1.100, C++20, Qt 6.12.1 with WebEngine 6.140.0, Electron 44.11.2, GTK 4.24.2, WebKitGTK 6.0 API (2.54.5), PyGObject 3.58.1, Python 3.14, Pillow 13, python-xlib 0.33, Xvfb, xauth, mcookie, D-Bus and Weston. The measured setup staged missing distro packages privately; its GTK command also mounted that package tree in a private namespace and dropped capabilities before launching Python. A system installation can invoke Python directly. `TRIAL_GTK` accepts an alternate launcher. Do not disable browser isolation to get a run.

Use the [Linux x64 minimal CEF distribution](https://cef-builds.spotifycdn.com/cef_binary_156.0.35%2Bgee5e2fa%2Bchromium-156.0.8078.149_linux64_minimal.tar.xz) for Chromium 156.0.8078.149. Verify the distribution against the upstream index; the observed archive SHA-1 was `0a67d621190535e2c959dce5a8d8668cdbbf0fbd`. Set `CEF_ROOT` to its absolute extracted directory. No browser binaries are in this repository.

```sh
# From repository root, in a fresh shell.
set -eu
D=$PWD/lab/desktop
T=$(mktemp -d)
export CARGO_TARGET_DIR="$T/target"
rustc --edition 2024 -O "$D/pty.rs" -o "$T/pty"
cargo build --release --locked --manifest-path "$D/rune/Cargo.toml"
sh "$D/cef/build.sh" "${CEF_ROOT:?set CEF_ROOT}" "$T/cef"
mkdir "$T/qt"
(cd "$T/qt" && qmake6 "$D/qt/trial.pro" && make -j2)
export TRIAL_CEF="$T/cef/cef-host" TRIAL_RUNE="$T/target/release/gentrix-rune"
export TRIAL_QT="$T/qt/qt-trial" TRIAL_ELECTRON="$(command -v electron)"
export RUNE_CPU_FIRST=only GSK_RENDERER=cairo LIBGL_ALWAYS_SOFTWARE=1
```

**Use only dedicated test displays.** The driver moves the pointer, clicks and reads pixels. Choose two unused numbers above 99, never a user session. In the same shell:

```sh
unset DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS
export XDG_RUNTIME_DIR="$T/run" XAUTHORITY="$T/auth"
mkdir -m 700 "$XDG_RUNTIME_DIR"
touch "$XAUTHORITY"
for n in 177 181; do
  test ! -e "/tmp/.X11-unix/X$n" && test ! -e "/tmp/.X$n-lock" || exit 1
  xauth add ":$n" . "$(mcookie)"
done
Xvfb :177 -screen 0 1100x680x24 -nolisten tcp -auth "$XAUTHORITY" -noreset & x=$!
Xvfb :181 -screen 0 1100x680x24 -nolisten tcp -auth "$XAUTHORITY" -noreset & w=$!
# Wait for both X servers to accept connections before starting Weston.
for n in 177 181; do
  timeout 10 sh -c 'until xdpyinfo -display "$1" >/dev/null 2>&1; do sleep .1; done' sh ":$n"
done
DISPLAY=:181 weston -B x11 --renderer=pixman --no-config --width=1100 --height=680 \
  --shell=kiosk -S gentrix-test -i 0 & compositor=$!
trap 'kill "$compositor" "$w" "$x" 2>/dev/null || :' EXIT
run() {
  dbus-run-session --config-file="$D/session.conf" -- python3 "$D/trial.py" \
    --pty "$T/pty" --rounds 4 "$@" rune electron gtk qt
}
run --screen :177 --out "$T/x11"
run --screen :181 --wayland gentrix-test --out "$T/wayland"
printf 'Results and captures: %s\n' "$T"
```

Each successful directory contains `results.json` (first launch and replacement), `client.log`, `overlay.png`, `recovered.png` and, for Rune, `browser-loss.png`. A failed assertion instead retains diagnostics and a failure capture when available. The CSV uses the first launch's samples plus the replacement's shell and page times. Use new output directories on every run. The shell exit trap stops the private displays; retain only the results you need.

## Second round

Use this revision for the motion trials. The updated CEF helper also needs EGL, OpenGL and DRM development headers. The stream variants keep a bounded latest frame per pane, wait for both new sizes, coalesce further requests and decline input during that transition. The texture trial imports CEF’s DMA-BUF during the paint callback, blits to a private texture and reads pixels back to the CPU. It does **not** demonstrate direct texture sharing with Rune. The original clients and capabilities are separate from the independent browser, input, workspace and terminal fixtures. See the offline report for per-experiment dependencies, launch commands and limitations.

```sh
# Same private session as above. Use fresh output paths for each invocation.
motion() {
  dbus-run-session --config-file="$D/session.conf" -- python3 "$D/motion.py" "$@"
}
clients='rune stream fast qt electron gtk poll60'
motion --rounds 3 --screen :177 --out "$T/x-motion" $clients
motion --rounds 3 --screen :181 --wayland gentrix-test --out "$T/w-motion" $clients
motion --screen :177 --out "$T/x-account" --capabilities rune fast

# Separate GPU path: Weston GL, a rootful XWayland and an authorized private display.
test ! -e /tmp/.X11-unix/X193 && test ! -e /tmp/.X193-lock || exit 1
xauth add :193 . "$(mcookie)"
unset LIBGL_ALWAYS_SOFTWARE
weston -B headless --renderer=gl --no-config --width=1100 --height=680 \
  --fake-seat --shell=kiosk -S qual-gl -i 0 & gl=$!
trap 'kill "$gl" "$compositor" "$w" "$x" 2>/dev/null || :' EXIT
timeout 10 sh -c 'until test -S "$XDG_RUNTIME_DIR/qual-gl"; do sleep .1; done'
WAYLAND_DISPLAY=qual-gl Xwayland :193 -geometry 1100x680 -auth "$XAUTHORITY" -nolisten tcp -noreset & gx=$!
trap 'kill "$gx" "$gl" "$compositor" "$w" "$x" 2>/dev/null || :' EXIT
timeout 10 sh -c 'until xdpyinfo -display :193 >/dev/null 2>&1; do sleep .1; done'
DISPLAY=:193 glxinfo -B
motion --rounds 3 --screen :193 --hardware --out "$T/gpu-motion" rune stream fast texture qt electron gtk poll60
RUNE_PRESENT_MODE=mailbox motion --rounds 3 --screen :193 --hardware --out "$T/mbox" fast texture
# Independent fault cases. Keep failures: the default BGRA run left stale pixels here.
for n in 1 2 3; do
  for mode in default mailbox; do
    for client in fast texture; do
      ( unset RUNE_PRESENT_MODE
        if test "$mode" = mailbox; then export RUNE_PRESENT_MODE=mailbox; fi
        motion --screen :193 --hardware --out "$T/$mode-$client-$n" --capabilities "$client"
      ) || printf 'Failed: %s %s %s\n' "$mode" "$client" "$n" >&2
    done
  done
done
```

Inspect device names, DMA-BUF callbacks and per-client DRM counters in `trace.json`; requesting hardware is not proof. Do not mix a software renderer into the GPU results. Each sweep requests 24 distinct widths, not 24 guaranteed presents. The detector samples an interior row, excluding eight pixels on each outer edge. Outer coverage is recorded separately because Electron left its final column black in the GPU pilot. `null` means no clean two-color boundary, not necessarily a blank screen. Timed runs exclude the later sign-in and intentional renderer loss. These isolated fixtures must never receive personal credentials or profiles.

The main sweep used three rotating rounds on each backend. The two mailbox variants were a separate follow-up, not interleaved with the others. In [motion.json](../lab/desktop/motion.json) each object is one `trace.json` plus its round number and, where applicable, the `-mailbox` suffix. [Fault results](../lab/desktop/cef/faults.json) retain outcomes and selected diagnostics, not cookies or downloads. All three default GPU `fast` runs received the renderer exit and the sibling click but failed the final visible-state assertion. Both mailbox variants and default `texture` passed three times each. That is a reason to investigate scheduling, not evidence of the underlying cause or a general fix. Nested Wayland used Pixman and requested software rendering; the Rune process trees still registered DRM graphics work. Do not call that path CPU-only.

## Integrated workspace

[Offline comparison](desktop-prototypes.html) · [recorded journeys](../lab/desktop/integrated/results/results.json) · [Qt Quick](../lab/desktop/integrated/qt/) · [Electron](../lab/desktop/integrated/electron/) · [Rune](../lab/desktop/rune/src/bin/rune-studio/)

One Rust owner starts two real interactive shells and parses both PTYs with libghostty-vt. Each desktop receives the same UTF-8 text and cursor projection at 114 × 12 cells. A Python relay hands the current desktop input access and streams snapshots. It also serves two local pages on one origin. The desktop itself owns the views, sidebar, mini maps, Matrix, focus and parking. Rune uses the shared CEF helper with the bounded BGRA stream, a matched pair of guest frames and mailbox presentation; Qt uses Quick WebEngine views; Electron uses sandboxed WebContentsViews. The guests have separate persistent stores. No alternate screen is simulated, no model answer is generated, and the scene is not an embedded screenshot of the design study.

Use a disposable Linux account. The shell is **real, not a security sandbox**. The launcher uses a temporary home and a loopback-only model configuration; never paste credentials or production data. It types no prompt submission. The test ends the shell and its foreground group and removes that home, not arbitrary processes you start in the background. The prototype has one space, two session targets, one parkable tab and fixed outer geometry. It is not the full navigation design, production styled-cell transport, durable session storage or an implementation of timed parking.

Use the release Rust and CEF builds above with libghostty-vt 1.1.0 (headers and shared library under `GHOSTTY_PREFIX`), Vim, Codex CLI 0.174.0 on PATH, Python D-Bus, AT-SPI, `setxkbmap`, `xdpyinfo`, `glxinfo`, XTEST and XWayland. Use clean environments without inherited renderer flags. From the repository root:

```sh
I="$D/integrated"
sh "$I/build-owner.sh" "$T"
mkdir "$T/integrated-qt"
(cd "$T/integrated-qt" && qmake6 "$I/qt/trial.pro" && make -j4)
export TRIAL_OWNER="$T/owner" TRIAL_QT="$T/integrated-qt/gentrix-qt"
export TRIAL_RUNE="$T/target/release/rune-studio"
# Keep TRIAL_ELECTRON and TRIAL_CEF from the first build. For a manual session
# on a disposable X11 desktop, use one of qt, electron or rune:
python3 "$I/run.py" qt
```

Select **Inbox → Codex**, type without sending, then **Nested → Shell** to return to Vim. Click each browser's field and enter a different note. Drag the boundary, park the tab, recover it and use **Check note** in each pane. Close the client or interrupt the launcher to end this disposable exercise. The automated path additionally replaces the UI process while the owner remains alive, types in the original unsaved Vim buffer, exits Vim without saving and executes a shell command. This is not a browser renderer crash or machine reboot.

```sh
# Automated input goes only to fresh, authorized private displays. :191 and :192
# must be unused. The GPU path needs a private headless Weston instance.
mkdir -m700 "$T/weston-run"
export GENTRIX_WESTON_SOCKET="$T/weston-run/integrated-gl"
XDG_RUNTIME_DIR="$T/weston-run" weston -B headless --renderer=gl --no-config \
  --width=1344 --height=900 --fake-seat --shell=kiosk -S integrated-gl -i 0 & west=$!
trap 'kill "$west" 2>/dev/null || :' EXIT
timeout 10 sh -c 'until test -S "$GENTRIX_WESTON_SOCKET"; do sleep .1; done'
GENTRIX_BACKEND=gpu bash "$I/measure.sh" "$T/live-gpu"
GENTRIX_BACKEND=xvfb bash "$I/measure.sh" "$T/live-xvfb"
python3 "$I/collect.py" "$T/live-gpu" "$T/live-xvfb" "$T/review"
```

Retain failures separately. Inspect the six first-round GPU captures per client for redaction before replacing `lab/desktop/integrated/results/` with the reviewed directory. The collector excludes logs and temporary identifiers. The report includes timings, hardware and software controls, scope and limitations. Compare the 24 cursor moves with the pixels seen during the drag, not a synthetic frame rate. A dead key is not an IME candidate window. Neither X display tests physical mixed-DPI movement or native Wayland.

## Browser boundaries

[Offline trace player](desktop-boundaries.html) · [raw observations](../lab/desktop/integrated/boundaries/results.json) · [measurement driver](../lab/desktop/integrated/bridge.py) · [CEF accessibility adapter](../lab/desktop/cef/accessibility.h)

**Question.** When one process moves the split and another repaints a web page, can we keep the two edges together without losing a click, changing the page identity or exposing stale text to accessibility clients? A smooth temporary scale is **not** continuous responsive layout.

**Build.** Use the previous [Linux dependencies](#reproduce-on-linux) plus `pkg-config`, ATK and `atk-bridge-2.0` development headers for the shared CEF host, and XCB headers with Qt’s X11 backend. Build the [integrated clients](#integrated-workspace) and start the same private Weston instance. Keep the browser sandboxes enabled. The driver will deliberately terminate one disposable renderer in each Rune bridge run; core dumps are disabled. Never use a personal browser profile. Keep the original measured datasets, especially failures, separate.

```sh
GENTRIX_BACKEND=gpu bash "$I/measure.sh" "$T/edges-gpu" --bridge
GENTRIX_BACKEND=xvfb bash "$I/measure.sh" "$T/edges-xvfb" --bridge
python3 "$I/bridge_report.py" "$T/edges-gpu" "$T/edges-xvfb" "$T/edges-review"
```

Inspect the two first-round GPU images before publishing the reviewed directory as `lab/desktop/integrated/boundaries/`. The collector accepts only the complete 42-workspace matrix. For a shorter diagnostic use a new output directory with `--bridge --rounds 1 --modes qt rune`. No local files, renderer logs, home paths, document IDs or entered field values are needed in the exported JSON. The two screenshots show the fixture notes.

| Mode | What changes |
| --- | --- |
| `direct` | Qt Quick with `TRIAL_QT_RESIZE=direct`, both WebEngine views resized at each pointer position. |
| `qt` | Qt Quick’s default paired preview. A scoped scene-graph probe checks layout, a changed texture key and the source viewport, not just allocation size. The provisional images are removed as a pair. |
| `electron` | The same live WebContentsViews as before, with no added preview. |
| `stock` | Rune with system extensions permitted, AX off, full paints and continuous resize requests. A policy control on the current code, **not** the old binary. |
| `clean` | Same as `stock` except extensions disabled. This separates the installed desktop integration from the rendering changes. |
| `preview` | No extensions, retain pixels and transmit dirty rows, scale both pages during the gesture. No CEF accessibility. |
| `rune` | Same presentation, plus live offscreen CEF → ATK → AT-SPI. Also terminate the Work renderer **after** resource samples and check the surviving Review page. |

The ordinary integrated launch now uses `qt` and `rune`. The original launcher's `--clients` still selects clients, not policies. To explore Rune manually, `TRIAL_SYSTEM_EXTENSIONS=1`, `TRIAL_FULL_FRAMES=1`, `TRIAL_RUNE_REFLOW=1` and `TRIAL_AX=0` restore the corresponding controls. Do not enable system extensions for an untrusted experiment. The standalone Rust client still accepts the original full-frame protocol.

**What to look for.** In the replay pick **Reverse**, then **Jump to release**. The colored boundary is the displayed join; the diamond is the page’s own painted Work width. The preview paths can move one without moving the other. Each run also overshoots both clamps, returns to the original width and tests an immediate click at the destination. The top stripe is measured edge-to-edge with two pixels of divider tolerance, stricter than the earlier interior sample. Unclear reads measure that criterion, not missing frames or necessarily empty pixels. A second stripe encodes each real `innerWidth`; three consecutive correct samples qualify a settled pair. Clicks on both pages independently check the actual viewport, document ID, storage partition and unsaved field. Neither terminal may change.

**Qt risks.** Waiting on exact backing-texture size initially held the preview until its 250 ms timeout on the GPU: the allocation can be padded. The experiment observes a matching source rectangle and swap instead. It assumes a single image per guest and a responsive document fitting its viewport. A wide fixed-layout page, an animated page, another scene graph backend, device scale or WebEngine update may violate that assumption. Timeouts remove the preview, not proof of successful delivery. Early-click handling is limited to a left press/release. After collection the pending-click guard was tightened for X11 focus loss and a second pending press; the trace matrix measures the original single-click path.

**Rune risks.** Dirty rows are the union of the vertical ranges supplied by CEF; different widths require a fresh full frame. The retained buffer must keep earlier patches even if a later wake overtakes them. Do not conflate fewer paints during a preview with smaller payloads for a given set of paints. The helper is still a copying, software-paint bridge. Resizing holds at most one in-flight split and delays one destination click up to 150 ms; this does not implement a general queue for typing, IME, touch or drag-and-drop. Parking invalidates the accessible tree; recovery requests a fresh one because a cached tree could report correct initial values but silently stop updating. The bridge exposes read-only text and focus under a separate application root, **not** a complete accessible Rune shell.

**Decision gate.** Compare live layout, sampled seams and time to correct pixels together. Repeat with a real screen reader, input method, long-running sites, horizontal overflow, real sign-in, native Wayland, physical mixed-DPI movement, renderer stalls and a packaged build before selecting a client. Preserve the desktop-independent terminal owner regardless of that result.

## Desktop qualification

[Standalone report and trace viewer](desktop-qualification.html) · [drivers, measurements and inspected captures](../lab/desktop/qualification/). All three are research clients, not production applications. Use the [Linux build](#reproduce-on-linux) and [integrated binaries and private Weston socket](#integrated-workspace) above. Use a disposable account, private scratch directories, test data only and unoccupied displays. No personal profile, website login or paid model call is needed. Keep logs, screenshots and temporary homes private. The report includes dependencies, reproduction commands, external references, data downloads and a physical lab checklist.

### Scale and input

Sway 1.12 with two headless outputs and no XWayland moved the same window through 100% → 125% → 100% → 200% → 100%. Both browser drafts, the editor and the unsent agent text survived in each client. Qt and Electron changed page density. Rune’s offscreen CEF pages still reported 1×, even with explicit Wayland Ozone. Clicks landed correctly but high-density stripes lost contrast. **One physical display was connected.** Virtual outputs cannot certify dragging, real scan-out, hotplug or mixed refresh. Use the opt-in [physical launcher](../lab/desktop/qualification/display/manual.sh) only with a dedicated lab socket and the report’s manual protocol.

On a separate Xvfb session Orca 51.2 generated speech through a private Speech Dispatcher with null audio. It read an entire terminal region in Qt, missed the Codex draft in Electron and reported blank terminal lines in Rune. Fcitx 5 Pinyin committed to both intended terminals in Qt. In Electron, selecting 马 in Codex and 好 in Vim then typing z sent both characters to Vim. Registering actual DOM composition listeners in a **scratch copy** delivered the two selections separately. Preserve this case and test focus changes *during* composition. Rune typed literal keys. None of these trials is a user assessment of speech, braille or candidate selection.

```bash
Q="$D/qualification"
# XML_DIR: both input protocol files linked in the report. Requires Sway,
# grim, wayland-scanner, Wayland and xkbcommon development files.
bash "$Q/display/run.sh" "$T/outputs" "$XML_DIR"
# ACCESS_PREFIX: extracted usr tree with Fcitx, libime, Pinyin and toolkit plugins.
# Requires Bubblewrap, Orca, Speech Dispatcher, eSpeak NG, GTK 3 tools, CJK fonts.
export ACCESS_PREFIX
mkdir "$T/speech"
for c in qt electron rune; do bash "$Q/access/access.sh" "$T/speech/$c" "$c"; done
python3 "$Q/access/collect.py" "$T/speech" "$T/speech/export"
bash "$Q/access/compare.sh" "$T/listeners"
```

### Browser and delivery

The [local ledger](../lab/desktop/qualification/browser/ledger.html) exercises workers, IndexedDB, canvas, history, notifications, downloads and inspection on one origin across two profiles. The original Electron navigation guard rejected reloads. The original CEF sidecar left permission decisions pending and overwrote a seeded file twice. Separate modified hosts explicitly denied alerts, preserved both exports and the seed, canceled the slow transfer and inspected the live unsaved note. This is not proof of production consent UI, sign-in, arbitrary site compatibility or a safe general download policy.

Four archive routes ran install → upgrade → rollback → original-owner reattachment in a loopback-only namespace. The owner changed, **not** the browser engine. System Qt’s 1.27 MiB download excludes its WebEngine dependency. Private Qt WebEngine, Electron and Rune + CEF took 100.73, 113.10 and 152.35 MiB compressed, with different host dependencies. The report separates runtime obligations, update channels and signature tests. No clean-machine install, trusted publisher, browser database downgrade or license clearance is claimed. Run the packaging study in a disposable checkout: it replaces the release measurements and report.

```bash
export CEF_SDK="$CEF_ROOT"
python3 "$Q/browser/prepare.py" "$T/hosts" "$CEF_SDK"
bash "$Q/browser/run.sh" "$T/ledger" "$T/hosts"
# Tested Arch Qt layout, actual Electron ELF, libghostty-vt prefix with licenses,
# OpenSSL, zstd, binutils, iproute2, user and network namespaces.
export TRIAL_ELECTRON CEF_ROOT GHOSTTY_PREFIX
bash "$Q/release/measure.sh" "$T/packaging"
python3 "$Q/release/report.py"
```

### Load and recovery

```bash
for kind in gpu xvfb; do
  GENTRIX_BACKEND=$kind bash "$I/measure.sh" "$T/pressure-$kind" --load
done
```

Each backend ran each client once for 30 seconds: four overlapping desktop instances, eight browser documents with timers, four unsent Codex drafts, three shell writers at 600 lines/s each and one foreground Vim session. One owner per instance. Separately, 100 idle shells across 50 paired owners used 180–182 MiB proportional resident memory (PSS). These are not 100 browser workspaces or concurrent inference jobs.

| Client · accelerated XWayland | Median desktop CPU, % of one core | Median desktop PSS, MiB | Parked PSS, MiB | p95 key → changed screen check, ms |
| --- | ---: | ---: | ---: | ---: |
| Qt Quick | 50.0 | 768.5 | 781.7 | 19.3 |
| Electron | 87.5 | 991.0 | 904.2 | 39.5 |
| Rune + CEF | 66.0 | 1,204.9 | 1,123.2 | 8.3 |

CPU and PSS exclude the PTY trees, Python driver and compositor. The screen check follows an exact grid echo but can include polling and cursor changes; it is not presentation latency. Xvfb reversed the CPU ranking for Qt (444.5%). Parked pages retained drafts but kept running timers. All 600 additional park/recover cycles completed. No sampled processes remained after shutdown. Recheck Electron’s six extra descriptors after accelerated cycling, and run longer on real laptops before setting resource budgets.

## Five-client workflows

[Single offline file](desktop-workflows.html) · [Inspect](desktop-workflows.html#inspect) · [Mixed desk](desktop-workflows.html#mixed) · [Remote](desktop-workflows.html#remote). Use the client switcher and the event slider to follow actual traces. The JSON downloads contain the timings, decisions, drag samples and transfer receipts. The three studies ran in parallel on one Linux workstation; numbers are exploratory, not a ranking. One run per display for A and C, three rotating rounds per display for B. The two display orders start in opposite directions.

### A · Inspect and ask

[Fixtures, provider and driver](../lab/desktop/next/inspect/). A generated Git repository has different staged and unstaged text. The survey includes a symlink, private fields, a slash and tilde in JSON keys, a quoted multiline record near the end of a 150,000-row CSV, and an EXIF-rotated JPEG. Each client navigates all five views with real key events. Compare a current selection with a pin, preview one exact value and send it once to a local notebook. No model sees anything. A redirected grant, stale content with identical size and mtime, and provider death between preview and send must fail. Reconnecting without a fresh pin is insufficient.

Ten runs produced 710 keys, 70 approved envelopes, 70 refused keyboard sends and 40 exact image comparisons. The separate recipient-change challenges run directly against the provider. GPUI, GTK and Qt exposed the first pinned row in all five panes to the exact-match AT-SPI probe. Electron and Rune did not. This is neither a screen-reader pass nor proof of absent accessibility support. The thumbnail protocol sends a full 320 × 400 RGBA buffer encoded as hex; never use its bandwidth as the cost of a production image browser.

### B · Focus, pressure and replacement

[Study](../lab/desktop/next/mixed/) · [GTK 4 + WebKitGTK](../lab/desktop/integrated/gtk/). A second real window of the same toolkit sits beside the main workspace. It projects an unsaved Vim line, an unsent Codex draft and at most seven recent samples from a separate PTY producing 600 lines/s. The relay guards the writer; it knows this fixture’s dirty state. It tests read-only input, refusal, explicit transfer, rejected original input, return, stale input and exit while holding a grant. During editing, a 24-step drag runs alongside browser timers and incoming data. Each document reports its identity, draft, storage marker and actual width.

All 30 journeys kept both forms on park, both live PTY states through desktop replacement and both browser profile markers. Replacement returned **zero of 60** form drafts. Do not call a recreated browser document “restored” on profile evidence alone. AT-SPI exposed hidden fields for Electron and Qt; only GPUI and Rune reported Review as the sole focused browser field, and neither exposed the editor markers. A dead acute interrupted by a window switch produced four different sequences across the five builds. The controlled test returns without a click; an earlier Qt click-back probe replaced the previous text. Test real IME and caret ownership separately. The report distinguishes changed pixels from final reflow, and terminal echo from screen presentation.

### C · Remote survey and verified copy

[Bay adapter, delayed provider and receiver](../lab/desktop/next/remote/). A disposable offline Bay Process Draft adds the last row. The trusted adapter rejects a different generation and stages the entire stopped 7,800,000-byte file with a checked digest. Only **after** this local copy does an independent provider serve twelve rows over private TCP with a kernel delay of 40 ms each way. The 3,073 response bytes through the final row include the superseded reply, not requests, network headers, the separate reconnect check or the initial Bay download. The viewer cancels one request, drops an older response, retains its rows on a lost page read and revalidates the pinned revision.

All ten exports resumed from 2 MiB after a partial block. A new view-only connection could not export; a new limited grant was required. A damaged block was rejected before publication. The receiver verifies the whole file and publishes without overwriting a destination. The 64 MiB control uses generated host data, not Bay. No physical second machine, live guest filesystem, distributed authorization, process migration or disk-crash durability was tested.

### Reproduce the three studies

Use the **Reproduce** chapter for the complete shell sequence, or run `PYTHONPATH=lab/desktop python3 -c 'from next.workflows import BUILD; print(BUILD)'`. Follow the [Linux dependencies](#reproduce-on-linux) and [integrated setup](#integrated-workspace). Use a fresh unprivileged account, keep browser sandboxes on, and provide `TRIAL_ELECTRON`, `HISTORY_LAVAPIPE`, `CEF_ROOT`, `GHOSTTY_PREFIX` and `TRIAL_BAY`. This round used libghostty-vt 1.0.2 and WebKitGTK 2.54.4; other historical versions above remain unchanged. For a private package tree use `TRIAL_GTK_ROOT` containing `usr/` and Bubblewrap. For C use a Rust Bay with offline Process Draft, adapter v1, a delegated cgroup, iproute2/netem and user and network namespaces.

Run `source lab/desktop/next/selection/build.sh` first, then `bash lab/desktop/next/{study}/run.sh NEW_OUTPUT_DIR` with `inspect`, `mixed` or `remote` in place of `{study}`. Keep :191–196 unused. Set `GENTRIX_WESTON_SOCKET` to the absolute `integrated-gl` socket of a private Weston output: 1344 × 900 for A/C, **2304 × 900 for B**. Use separate sockets for concurrent runs. Only publish reviewed top-level `report.json`, `results.json` and WebP captures, never temporary profiles or logs. An initial X11 transient lookup race was corrected and replayed. Electron reported GLib shutdown and virtual-display VSync diagnostics despite returning success. Keep these diagnostics open.

## Runtime and desktop follow-up

Use the [Linux prerequisites](#reproduce-on-linux), [integrated owner, Qt and private Weston setup](#integrated-workspace) and [field tools](#desktop-qualification). GPUI 0.3.0 is pinned in `lab/desktop/gpui/Cargo.lock`. Install a Vulkan ICD for the GPU and lavapipe for software. Export `HISTORY_LAVAPIPE` as the absolute software ICD JSON. Keep `TRIAL_OWNER`, `TRIAL_CEF`, `TRIAL_QT`, `CEF_ROOT`, `GHOSTTY_PREFIX`, `ACCESS_PREFIX` and the absolute `GENTRIX_WESTON_SOCKET` from the corresponding setups. Only use private displays; do not aim synthetic events at a user session. Use a new unprivileged build and output tree.

```bash
D=$PWD/lab/desktop
N=$D/next
export CARGO_TARGET_DIR=$T/target
export TRIAL_GPUI=$CARGO_TARGET_DIR/release/gentrix-gpui
bash "$N/studio/run.sh" "$T/gpui-studio"
bash "$N/selection/run.sh" "$T/native-panes"
```

The first script exercises GPUI Studio, preview and live paths, full-frame and accessibility controls and four-window load. The integrated harness now accepts `--clients qt electron rune gpui gtk` with the [GTK launcher](../lab/desktop/integrated/gtk/run.sh). The earlier four-window study did not measure GTK. Include `gpui`, `gpui-live`, `gpui-full` and `gpui-noax` alongside boundary controls. Shared parser, storage and headless runtime results are not desktop measurements.

**Selection only:** run the second command independently with Rust, Qt Quick, Python GI/GTK 4, Python Xlib, Pillow, jq and the private display prerequisites. Set `TRIAL_ELECTRON` to the absolute Electron executable, `HISTORY_LAVAPIPE` to the software ICD and `GENTRIX_WESTON_SOCKET` to the private Weston socket. No CEF, WebKit, WebEngine, terminal owner or agent required. Electron uses a sandboxed local page. Order is alphabetical on accelerated XWayland, reversed on Xvfb. No per-client GPU attribution. Each of ten runs sends eight keyboard actions, closes the presenter cleanly and compares a 870×528 content crop after reattaching a fresh process. Five more actions test continued interaction. The surviving provider checks exact-field access, revocation and a changed file using a modification-time proxy. This is not a crash, network, production authorization or general CSV parsing test.

The [offline study](desktop-next.html) embeds separate commands for baseline, field and Qt variants. They are also available without building the report: from the root run `jq -r .commands lab/desktop/next/{history,field,qt}/report.json`. Use `jq -r .commands lab/{keeper,storage}/report.json` for the independent runtime and disk experiments. Do not combine dates or hosts into a speed ranking. Only preserve sanitized records and reviewed crops. The GPUI comparison uses `studio/{journeys,drags,load}.json`, six first-round GPU captures and the default renderer-loss capture. The five-client study uses `selection/results.json` and ten table/raw captures from the GPU display.

## Desktop fieldwork

[Read the offline report](desktop-fieldwork.html) · [Decision gates](../PLAN.md#desktop-failure-trials-and-decision-gates). Each section offers the measured data as JSON. The display selector replays observations, not a simulation of transition speed. All five clients ran in each common track. The targeted controls are deliberately separate.

1. [Input](desktop-fieldwork.html#inputlab) and [display loss](desktop-fieldwork.html#handoff). Run a real Fcitx Pinyin engine and Orca against disposable terminals and local pages. Record speech text, actual owner writes and browser checks separately. Then run seven Wayland stops per client on Sway's headless backend. Compare 120 alternating CSS pixels, backing scale, page identity, both form edits and a reversible Vim key. A real cable was not pulled. A WebKit font DPI override and CEF's headless Ozone backend are lab controls, **not** system settings to apply to users.
2. [Recovery](desktop-fieldwork.html#resilience). Drop the desktop, the current Focus holder, individual page renderers and the Rust owner separately. Keep the original, the last approved browser revision and pending input distinguishable. A page that still paints after a crash is not proof of a working document. [Delivery](desktop-fieldwork.html#delivery) covers a separate local SQLite receipt experiment, including a lost acknowledgement; it does not select the catalog engine.
3. [Bay](desktop-fieldwork.html#relocation). Compare ten interrupted Process Draft copies with a separate real KVM backup, fork and owner handoff on this host. The VM move retired its source before the partial receiver could boot. Recovery required the complete retained archive and intended recipient. Do not run this against a real workspace. These fixtures do not migrate live process memory or establish two-host interoperability.
4. [Load](desktop-fieldwork.html#endurance) and [replication](desktop-fieldwork.html#runoff). Three active blocks and repeated quiet windows per client, then reverse the accelerated order. The two orders agree on lowest client CPU (GTK), fastest median visible browser edit (Electron) and return of the headers (Rune), not the lowest proportional memory. The first key after a long Qt reader journey failed in both rendering paths despite perfect clean-start tests. Preserving tab traversal without taking pointer focus restored those writes. No battery or long-term leak ranking follows from these short samples.

### Repeating the four tracks

Use the [integrated build](#integrated-workspace), [qualification tools](#desktop-qualification) and the expandable commands in [Reproduce](desktop-fieldwork.html#reproduce). Run from this checkout in a disposable unprivileged Linux account. Leave browser sandboxes enabled. Set `TRIAL_GTK` to the absolute `lab/desktop/integrated/gtk/run.sh` path, `TRIAL_GTK_ROOT` only for a staged package overlay, and `ACCESS_PREFIX` to the private input-method installation. Use the locked CEF and Rust sources for the density controls. Build the small selection presenters with `source lab/desktop/next/selection/build.sh`. Keep the private X display range :191–207 free. Use distinct output paths and **separate** 1344×900 Weston GL sockets for simultaneous recovery, relocation and endurance. Do not run two recipes claiming the same display concurrently.

- `next/inputlab/run.sh` (paths relative to `lab/desktop/`) uses the qualification session setup. It needs Fcitx, Pinyin data, AT-SPI, Orca, Speech Dispatcher, eSpeak NG and Bubblewrap. The old property-handler observations are archived controls. Use the listener and per-terminal variants for new runs. `qualification/display/run.sh` needs Sway, swaymsg, grim, wayland-scanner, libxkbcommon, `virtual-keyboard-unstable-v1.xml` and `wlr-virtual-pointer-unstable-v1.xml` under `$XML`. Preserve the short temporary socket directory.
- `next/resilience/run.sh NEW_OUTPUT_DIR`, `next/relocation/run.sh NEW_OUTPUT_DIR` and `next/endurance/run.sh NEW_OUTPUT_DIR` each collect the native and software observations. For Bay supply `TRIAL_BAY`, paired `BAY_MSB`, offline shell `BAY_IMAGE`, writable `/dev/kvm` and a delegated systemd user scope. The guest study limits memory to 6 GiB, disables swap for that scope and caps tasks at 512. Binary and image digests are in the JSON. Never reuse the generated owner keys, private profiles or scratch stores.
- `next/runoff/run.sh NEW_OUTPUT_DIR` needs the Qt private headers and the earlier access environment. It compares fresh and long-history input, then reverses the accelerated client order. The reproduction sequences the controls to simplify isolation. The recorded studies overlapped; timings are specific to this host. Only publish reviewed synthetic records and crops, not runtime directories, private logs or guest archives.

## Wide desktop trials

[Offline lab book](desktop-wide.html) · [Source](../lab/desktop/wide/) · [Typed evidence](../lab/desktop/wide/results.json) · [Platform and license sources](../lab/desktop/wide/platforms.json) · [GUI responsibilities](../design/gui-panes.md). This edition separates three questions. A fast presenter need not make a complete shell. An application can supply its own component without becoming the workspace. And an intact profile does not imply that the document, terminal process or draft can be restored.

| What ran | Evidence and limits |
|---|---|
| All 15 presenters, both display paths | Electron, egui, Iced, Slint, GPUI, Dioxus Native (Native DOM + Blitz/Vello CPU, not a browser), Freya, Floem, Vizia, Rune, GTK 4, Qt Quick, Swing, Dear ImGui and Tk. The 960×644 fixture is a bounded data view. The same 13 selection actions, 71 inspection actions, four bitmap comparisons, delayed 150,000-row reads and interrupted Process Draft transfer were exercised per path. Do not count shared provider logic as a toolkit feature. |
| Mixed Focus, all 15 | Hold the main Electron window fixed. Two isolated pages, two live PTYs and a third, busy PTY. Change input ownership, refuse a known dirty target, invalidate the old writer, drag, park, disconnect and replace. The interrupted dead key produced `´e` on Xvfb. This is an observation of the common page and routing path, **not** an IME result per presenter. |
| Gents sibling, all 15 | A real upstream component runs beside the bounded Vim/Codex viewer in its **own** sandboxed Electron host. Try three widths, switch sessions, hide, edit and force a renderer crash. Without a bridge both drafts vanish. With a document-scoped host store, the new renderer reports lengths 6 and 10. No persistence beyond the host. The key driver never submits a Codex prompt. |
| Integrated Gents, five | Qt Quick + WebEngine, Electron, GTK 4 + WebKitGTK, Rune + CEF and GPUI + CEF each mount **two** actual Gents views in the same application window above the terminal. Send is disabled. Profiles have distinct local markers. Check input again after park, then replace the desktop. The marks survive; the forms do not. Not a Gents service test. |
| Optimized pressure, all 15 | Rust release `opt-level=2`, C++ `-O2`, normal interpreter and JVM launch paths. Two fresh processes per path in forward then reverse order; Rune was built last and measured separately. Each accepts 24 visible changes, 120 offers paced over one second, a distinct final highlight and a Home action. CPU is percent of one core, PSS is proportional resident memory, and unobservable PSS is omitted. Timings include host scheduling, display, polling and IPC. No claim of 120 presented frames/s. |
| Resident monitor, all 15 | Retain the same processes on a private software display. Show each window, demand a fresh selection and a working key, record CPU, PSS, RSS, root descriptor count and latencies, then unmap it again. The embedded series is a partial observation. Load an updated `samples.jsonl` in the report; no upload or local server. Do not extrapolate stability or battery consumption. |
| Not measured as shells | The ten additional presenters have no integrated dual-browser adapters here. The platform profiles identify next experiments. The four extra dossiers (Flutter, Tauri, Avalonia, Makepad) are source-only. No new physical Windows/macOS, cable loss, native Wayland scaling, full input-method/speech, installer, authenticated roaming or two-machine migration results. The [previous five-host evidence](desktop-fieldwork.html) remains separately dated. |

**Repeat integrated controls:** separately from Gents, the original two-page fixture ran three load epochs and 24 park/recover pairs per integrated host per display. A fresh process-loss test terminated Focus with an outstanding command, replaced the desktop while the owner survived, lost an owner and killed one renderer while probing its sibling and Vim. See [Under load](desktop-wide.html#faults) for the new measurements. This is not a rerun of the optional repair path. The [Pi protocol controls](../design/gui-panes.md#pi-roam-protocol-control) are upstream, not adapter coverage.

### Failure ledger

- In the first input probe, AWT needed `WM_TAKE_FOCUS`, not a forced focus on the top-level window. In the mixed desk, keys could still go missing after a handoff. Wait for the client or its focus descendant before input. The Swing bitmap needed a real layer above its row labels. These are adapter fixes, not proof of general Java behavior.
- Two remote ImGui runs missed `Page_Down` until a 12 ms key hold. Floem missed `a` once in inspection and `Up`/`Down` in accelerated split controls; both published split controls used a 12 ms hold for Floem on that path. The input issue remains open: earlier accelerated release batches also stalled on a key or failed to display the final row. Neither later successes nor a longer key hold clears it. Pressure batches use no artificial hold unless explicitly requested.
- The first two-session React integration gave the transcript and composer the same sibling key: switching back could leave the other transcript visible. Use unique role and session keys. Verify one transcript at a time on switches and read-only transitions; do not infer privacy from the draft alone. Renderer-crash diagnostics are intentional. Electron also emitted GLib shutdown warnings and GTK reported an unavailable accessibility bus during some **non-reader** trials.
- Preliminary launches under concurrent compilation timed out; compilation, software rendering and disk contention can change first-paint numbers dramatically. Workflow timings are individual observations, not a fair ranking. Retain failed traces locally and never replace an incomplete row with another client's results.

### Replay the wider comparison

Use the private [integrated build](#integrated-workspace) and [fieldwork prerequisites](#repeating-the-four-tracks). Use a disposable Linux account and unprivileged isolated displays. No real accounts, credentials or personal pages. The live study used Rust 1.100, the pinned Cargo lockfiles, Bun 1.5, Java 21, Tk 8.6, GLFW, Qt 6, Electron 44, the pinned CEF archive, WebKitGTK 6.0 and a libghostty-vt 1.0.2 owner build. The two Skia feature sets require their respective rust-skia binary packages or a native build. A `SKIA_BINARIES_URL` override valid for one is **not** valid for the other. Set `IMGUI_ROOT` to the upstream [v1.92.5 checkout](https://github.com/ocornut/imgui/tree/v1.92.5) and `GENTS_ROOT` to [58fa7f92](https://github.com/gents-ai/gents/tree/58fa7f9204388a867f6fea529bbfd65c26542706). Nothing from the built Gents bundle or browser distribution is redistributed. The evidence contains synthetic screenshots.

Use **two** independent private GL Weston sockets ending in `/integrated-gl`: 1344×900 at `GENTRIX_WESTON_SOCKET` and 2304×900 at `WIDE_GL_SOCKET`. Set `TRIAL_OWNER`, `TRIAL_QT`, `TRIAL_GTK`, `TRIAL_GPUI`, `TRIAL_RUNE`, `TRIAL_CEF`, `TRIAL_ELECTRON`, `TRIAL_BAY` and `HISTORY_LAVAPIPE` as above. The optional numeric `GENTRIX_LAB_DISPLAY` selects an unused private X display for parallel jobs. Never aim it at an existing session. Use [replay.sh](../lab/desktop/wide/replay.sh) for commands and output shape. This script rebuilds the evidence inputs; run it only in a disposable checkout. It stops on failure. The repeat-input control uses a 12 ms hold on the first four tracks for consistency; historic timings used the exceptions above.

For one track, `CASES=inspect bash lab/desktop/wide/run.sh BUILD NEW_OUTPUT xvfb slint gpui` exercises just those two built presenters. `RATE_ROUNDS=2` selects pressure instead. `SOAK_SECONDS=28800 SOAK_INTERVAL=120 bash lab/desktop/wide/run.sh BUILD NEW_OUTPUT xvfb` schedules an eight-hour foreground measurement without a model, browser network or interactive desktop. It emits line-buffered `samples.jsonl`; check for a `finish` event, compare sample counts with time requested, and inspect any `failure` event. An interrupted file is not a completed trial. All output directories must be fresh.

## Native workspace matrix

[Interactive report](desktop-matrix.html) · [Per-run measurements](../lab/desktop/matrix/results.json) · [SDK evidence](../lab/desktop/matrix/sdk/results.json) · [Platform evidence](../lab/desktop/matrix/ports/results.json). These are instrumented prototype clients, not shipped Gentrix integrations. The [previous controls](#wide-desktop-trials) tested five distinct engine combinations. This experiment instead holds the guest implementation fixed in all 15. Qt uses Widgets here, not Quick.

| Workload | What must be observed |
|---|---|
| Open and route input | Extract the release adapter, verify file digests, launch a single 1344×900 host, send actual private-display key events. Type separate drafts in two projected conversations, switch through four distinct local Codex foreground processes and check sibling isolation. No model submissions. Insert in Vim before and after the guest round trip. |
| Load and random access | Generate 100,000 lines under libghostty-vt with an expanded history budget. Test the tail clamp, first visible content and 24 non-sequential reads of twelve rows. During 96 split mutations, two additional real PTYs emit 100 lines per batch until stopped. Require both final counters. This is not a throughput or zero-loss proof. |
| Compare rendering | Replay the same eight split widths without the background stream in both modes. The structured projection wraps local fixture text; the isolated path mounts the actual Gents transcript and composer in separate profiles, not the whole desktop. No authenticated session. Move a Pi diagnostic page into the right slot, change its route and inset, park it and restore the composer. |
| Faults and handoff | Park both drafts, revoke writer grants, attempt stale and hidden input, then recover. Destroy one renderer, verify replacement and sibling process identities, exact draft strings, subsequent edits, unchanged jobs and return to Vim. At five checkpoints compare both interiors to raw guest pixels, excluding five edge pixels per side. Threshold: mean absolute RGB error below 2/255 per pane. |
| Accessibility and cost | Find the rail, prompt fragment and terminal token via desktop-wide AT-SPI, then repeat with guest images. Count unreadable nodes. Capture PSS separately for host, controller with two composers and controller with the Pi page. No GPU memory, screen-reader certification, signing or full application bundle implied. |

**Controls and failure modes.** A stale frame after offscreen resize produced `UnknownVizError`; wait for an actual paint of the requested size. The first egui GPU prototype could miss a redraw during a swap; schedule a bounded follow-up during bursts. Vizia debug output interfered with input; use release builds throughout. Rune consumed Tab in the early control; compare Enter consistently and never interpret it as send. Chromium shrank its full-screen-sized window on unmanaged X11; the private harness supplies a configure event. Swing needed a synchronous paint and toolkit flush. The Slint accent initially crossed transcript text; anchor it at the top. Qt exposed labels after they were hidden; clear their content as well. Check the actual visible result, not just the marker or the node count.

**Interpretation.** One pass per path, in opposite orders, running concurrently on the same Ryzen workstation. Timing ends at detection of a changed header marker, not guaranteed final presentation. Key samples include a 20 ms hold. The component path includes IPC, waiting for the draft, paint synchronization and full RGBA copies. Real toolkit text composition, continuous pointer dragging, independent peer accounts, unrestricted browser behavior, native Wayland, OS accessibility and deployment require separate trials. The accompanying overnight snapshot is from the earlier presenter monitor, not these workspaces.

### Replay the matrix

Use the [wider trial dependencies](#replay-the-wider-comparison), including the dedicated 1344×900 Weston socket, `GENTS_ROOT`, `IMGUI_ROOT`, `GHOSTTY_PREFIX`, `TRIAL_ELECTRON`, `HISTORY_LAVAPIPE`, Qt 6 Widgets, GTK 4, Pillow, Tk, a JDK, `readelf`, Firefox and Bun. Private network namespaces require `unshare`, `ip` and unprivileged user namespaces. Use fresh paths outside the checkout. `PI_ARCHIVE` can point to the pinned [Pi source](https://github.com/earendil-works/pi/tree/79ebc061f9777c9253bdb07da4dff97832f118f2) tarball; its digest is checked. `FREYA_SKIA` and `VIZIA_SKIA` can be separate matching `file://` archive URLs. The SDK replay also passed on Bun 1.5.0 with the same case results as the recorded 1.3.14 run.

```bash
m=lab/desktop/matrix
t=$(mktemp -d)
bash "$m/build.sh" "$t/build"
bash "$m/run.sh" "$t/build" gpu "$t/gpu" gpui slint qt gtk freya iced dioxus vizia electron rune egui imgui floem tk swing &
gpu=$!
bash "$m/run.sh" "$t/build" xvfb "$t/xvfb" swing tk floem imgui egui rune electron vizia dioxus iced freya gtk qt slint gpui
wait "$gpu"
uv run "$m/ports/check.py" --inventory "$t/inventory.json" > "$t/ports.json"
```

For a single host append just its name after a fresh run directory. `bash lab/desktop/matrix/sdk/replay.sh` runs the protocol and isolated Firefox controls separately. The platform probe resolves 27 locked Cargo graphs, 12 prospective conda-forge environments and six release manifest entries. It does **not** run native Windows or macOS code. Review all generated captures before publishing. In a disposable checkout, `python3 "$m/collect.py" "$t/build/packed" "$t/gpu" "$t/xvfb"` validates measurements and replaces the matrix evidence and images. Optional `--samples PATH` adds a separate resident snapshot. Update the SDK and platform snapshots only from reviewed matching runs. Never publish temporary homes or private logs.

## Motion and interaction

[Try the motion desk](desktop-effects.html#studio) · [Native controls](desktop-effects.html#atlas) · [Keyboard traces](../lab/desktop/effects/results.json) · [Orca](../lab/desktop/effects/reader/results.json) · [GPU relay](../lab/desktop/effects/texture/results.json) · [Sustained stress](../lab/desktop/effects/sustained/results.json) · [Target evidence](../lab/desktop/effects/platforms/results.json).

These are **different experiments** on the same 15 candidates. A native editable card uses each toolkit’s own drawing and text paths. The interactive desk uses Canvas and synthetic content. Playback sends its captured pixels into the existing release workspace clients. The independent GPU experiment moves authorized pixels between two EGL processes; it does not import directly into the toolkit. Compare results within a workload only. Qt here is Widgets, not Quick.

- **Native editing.** One real single-line control, physical XTEST input, stdout edits, a separately checked clipboard and Fcitx Pinyin. Test selection, exact combining/RTL/CJK/non-BMP paste, candidate cancellation, Space commit and immediate Latin follow-up. A popup alone is not a pass. Electron delivered the correct combined text on follow-up but missed the commit deadline. Qt paste varied by run; do not generalize an individual miss. The reader test uses a new private X server, a private accessibility bus, isolated Orca and a log-only speech sink per control. Count the words Orca emits, not text copied out of its accessibility tree. Never run a reader on a user’s session.
- **Native animation.** Sample the right edge of the green thumb in the accent rail while a committed letter starts a nominal 450 ms transition; repeat in reverse, interrupt and check the final marker against actual text. Restart with reduced motion. An Iced blur originally left persistent patches outside the damage region; compare the preserved capture with the bounded halo. Dioxus Native needed its optional clipboard backend and optimized Vello CPU packages. Debug-build event backlog and stale pixels are different failure modes. Extra concurrent seats are separate diagnostics; occlusion can throttle a hidden surface.
- **Guest playback.** Eight scenes × seven positions × three mount/resize paths × two display paths × 15. Check both interiors after the header pulse; record timeouts and worst mean channel error. Floem’s GL pane interiors failed even with a structured first frame or alternating geometry; its software-seat images passed. This observation is specific to this release adapter and pipeline. Never infer that a compositor can animate a private surface from this fixture.
- **GPU handoff.** Capture the client window through XComposite/DRI3. Compare a broker crop plus DMA-BUF and fence to a raw socket transfer; measure to consumer completion and separately across the redraw cycle. Test stale epochs, parked thumbnails, producer exit, PTY drainage and descriptor counts. Earlier development runs exposed a Rune marker/content mismatch and Floem marker timeout. The final recorded 15-host run passed. It does not establish cross-device portability or secure revocation of previously exported handles.
- **Sustained work.** At least 30 s per completed workload, with four Vim sessions, four Codex drafts, two streaming PTYs, two isolated Gents pages and a temporary Pi Roam route fixture. Kill only the dedicated guest renderer, not the host. Record 23/30 primary successes and retain seven unsuccessful passes alongside seven diagnostics. Six additional diagnostic mismatches involved nonopaque source pixels. An incomplete guest image must not replace a verified frame or become an input target. This is distinct from the long-running resident monitor.
- **Platforms.** The Linux release smoke switches structured → images → resized → restored. A second staging pass covers six non-Rust adapters. Source and cross-toolchain results for each other target are listed separately; native Windows and macOS execution, signing, GPU import, VoiceOver/Narrator, keyboard layouts and deployment remain unverified. Use `effects/platforms/stage.py` and `smoke.py` only on disposable native desktops.

### Replay the motion lab

Use the matrix checkout and staging prerequisites above. Pin Java 21, Qt 6 Widgets, GLFW, Dear ImGui, GTK 4/PyGObject, Tk, Xlib/Pillow, Orca, Speech Dispatcher, `bwrap`, `xclip`, Xvfb, Xwayland and private headless Weston. Set `ACCESS_PREFIX` to an extracted `/usr` containing Fcitx 5, GTK and Qt IM modules, Chinese addons, libime dictionaries and models, and xclip. Retain the existing `HISTORY_LAVAPIPE`, `TRIAL_ELECTRON`, `IMGUI_ROOT` and `GENTRIX_WESTON_SOCKET` settings. Prime Cargo and both Skia archives; the editor build is locked and offline. Use a new scratch directory. Do not run two GL foreground tests on the same kiosk output.

```bash
e=lab/desktop/effects
scratch=$(mktemp -d)
bash "$e/build.sh" "$scratch/edit"
bash "$e/reader/run.sh" "$scratch/edit/bin" "$scratch/reader"
clients=(egui iced slint gpui dioxus freya floem vizia rune electron qt gtk swing imgui tk)
for mode in gpu xvfb; do
    bash "$e/run.sh" "$scratch/edit/bin" "$mode" "$scratch/$mode"
    bash "$e/run.sh" "$t/build/packed" "$mode" "$scratch/cold-$mode" --replay
    for test in warm resize; do
        bash "$e/run.sh" "$t/build/packed" "$mode" "$scratch/$test-$mode" --replay \
            "--$test" --frames "$scratch/cold-$mode/frames" "${clients[@]}"
    done
done
python3 "$e/collect.py" --gpu "$scratch/gpu" --xvfb "$scratch/xvfb" --reader "$scratch/reader" \
    --replays "$scratch"/{cold,warm,resize}-{gpu,xvfb}
ln -s "$t/build/packed" "$scratch/release"
for resource in owner chat sdk; do ln -s "$t/build/$resource" "$scratch/$resource"; done
bash "$e/texture/run.sh" "$scratch" "$scratch/relay"
bash "$e/sustained/run.sh" "$scratch" "$scratch/stress"
```

The collector accepts multiple fresh per-client directories and optional `--shared-seat` observations, never choosing the fastest trial. Publish only reviewed results, not temporary homes. The pre-fix Iced capture is a historical comparison. The sustained collector deliberately signals failed primary checks; keep them, then append client names for separately numbered diagnostics (recorded groups: `iced rune qt imgui`, then `swing tk imgui`). The per-study JSON is the source for the report. Use the window and toolkit versions recorded in the matrix and platform studies; a changed package, feature set or renderer is a new experiment.

## Live composition

[Interactive Prism](desktop-composition.html#prism) · [Deadline explorer](desktop-composition.html#explore) · [GPU readbacks](desktop-composition.html#shader) · [Guest recovery](desktop-composition.html#live) · [Display routes](desktop-composition.html#ports) · [Harnesses](../lab/desktop/composition/)

These are separate experiments, not an end-to-end score. The primary tracks ran in parallel on the same Linux workstation with dedicated displays. Hardware contention, sampling and cold starts matter. The fixed-divider control ran later. Do not subtract these latencies from one another.

| Question | Evidence and limits |
|---|---|
| Can Gentrix keep a distinctive appearance? | Ten direct programs draw the same 24-strand effect twice using GL, GLES, WGSL, SkSL or WebGL2. Compare X root pixels to Qt, not shader compilation alone. All 15 also display the captures as ordinary pane images on two seats. This is a separate compatibility check. |
| Can every host use advanced motion? | All 15 supplied a pane to a shared GPU compositor for reversible parking, pointer trail, breakup and immediate reduced-motion endpoints. 4,320 elapsed-time queries exclude acquisition, toolkit paint and presentation. 375 reference comparisons within 615 readbacks check restoration, reversal, thumbnail and clearing. This is not evidence of 15 toolkit-native shader APIs. |
| Can the user type while a split moves? | Two passes per condition, typed and untyped at 60/120 updates/s, moving and stationary. 240 trials in total. Decode calibrated terminal IDs and actual draft prefixes independently. Treat unseen updates as misses, retain backpressure and sampling gaps, and distinguish “late” from “not observed.” Weston feedback is for a separate surface. XRandR reported 59.984 Hz at both settings. No physical scanout claims. |
| What happens with two live applications? | Two sandboxed local Electron pages per client, separate clocks, profiles and editable notes. Check the composite after input, eight resizes, a stall, parking, recovery and loss of one renderer. 29/30 release seat runs completed. Paint suppression left both page clocks running; explicit cancellation stopped them. Distrust stale frames and old input leases independently. |
| What causes a missing image? | [Guard and atlas controls](desktop-composition.html#coverage) separate deliberately malformed alpha, missing output and failed allocation. A transparent pane and a final pixel at alpha 254 must both be rejected, replaced, then followed by a good pair. In [floem-vger 0.3.1](https://docs.rs/crate/floem-vger/0.3.1/source/src/glyphs.rs) inspect `add_region` and `check_usage` against [atlas packing](https://docs.rs/crate/floem-vger/0.3.1/source/src/atlas.rs). The instrumented split missed allocations at 40.97% usage. Clearing on reuse restored the image and passed the separate live case. This expensive debug control is not a shipping repair. |
| Which display routes work? | 45 primary Linux cells, nine repeated-write checks and 15 additional variant cells. Require protocol commits, expected pixels and clean exit. Retain release and debug results separately. No authorized macOS or Windows desktop was available. [Native runner](../lab/desktop/composition/ports/native.py) requires explicit consent and a disposable local desktop; it has not been validated on those systems. |
| Can a presenter stay open? | [Resident snapshot](desktop-composition.html#resident) comes from the separate eight-hour request in the wide lab. Report only completed epochs. These presenters are hidden between two-minute probes; this is not continuous live-guest stress. |

### Replay live composition

Use the matrix prerequisites, extracted `"$t/build/packed"` and the same JDK, Electron, lavapipe, ImGui and two Skia archives as for motion. Use Python 3.11+ with Pillow/WebP and python-xlib, Weston with headless GL, kiosk, presentation-shm and screenshooter, Wayland tools, Xwayland glamor, Xvfb, xauth, X utilities, jq, C++20, epoxy, GLFW, GTK 4, Qt 6 OpenGLWidgets, Mesa DRM, XCB Composite and DRI3 development packages. Keep displays :217–218, :751–752, :754–755, :835 and :842 free. For Prism provide a separate private 1344×900 GL Weston socket named `integrated-gl` in `GENTRIX_WESTON_SOCKET`. Do not use an existing user seat. Build where scratch executables can run. Allow Cargo to resolve additional features in the disposable projects.

```bash
c=lab/desktop/composition
s=$(mktemp -d)
mkdir "$s/prism"
ln -s "$t/build/packed" "$s/release"
for name in owner chat sdk; do ln -s "$t/build/$name" "$s/$name"; done
bash "$c/shader/run.sh" "$s" "$s/shader"
bash "$c/pacing/run.sh" "$s" "$s/moving"
PACING_FIXED=1 bash "$c/pacing/run.sh" "$s" "$s/fixed"
bash "$c/live/run.sh" "$s" "$s/live"
LIVE_PATH=xvfb bash "$c/live/run.sh" "$s" "$s/software" tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui
bash "$c/ports/run.sh" "$s/release" "$s/ports"
bash "$c/ports/run.sh" "$s/release" "$s/double" --double floem electron imgui
python3 -B "$c/ports/collect.py" "$s/ports" "$s/double" "$s/export"
for name in egui iced slint vizia electron; do bash "$c/ports/variant.sh" "$s/prism" "$name"; done
bash "$c/ports/run.sh" "$s/prism/variants" "$s/variants" egui iced slint vizia electron

bash "$c/prism/gl.sh" "$s/prism"
for name in rune egui vizia freya iced slint; do bash "$c/prism/rust.sh" "$s/prism" "$name"; done
bash "$c/prism/run.sh" "$s/prism" "$s/release" gpu "$s/gpu"
bash "$c/prism/run.sh" "$s/prism" "$s/release" xvfb "$s/soft" --source "$s/gpu"
bash "$c/prism/atlas.sh" "$s/prism"
a=$s/prism/atlas
for name in owner chat sdk; do ln -s "$s/$name" "$a/$name"; done
bash "$c/prism/run.sh" "$s/prism" "$a/release" gpu "$s/stock" --source "$s/gpu" --clients floem
PRISM_RESET_IMAGES=1 bash "$c/prism/run.sh" "$s/prism" "$a/release" gpu "$s/reset" --source "$s/gpu" --clients floem
PRISM_RESET_IMAGES=1 bash "$c/live/run.sh" "$a" "$s/intervention" floem
```

Run in a disposable checkout before updating evidence. Keep raw compositor traces, browser profiles, temporary homes and logs private. `python3 "$c/collect.py" --gpu "$s/gpu" --soft "$s/soft" --variants "$s/variants" --baseline "$s/stock" --reset "$s/reset" --live "$s/intervention" --samples "$WIDE_SAMPLES"` takes the wide monitor’s `samples.jsonl` and writes only Prism evidence and four lossless captures. The moving and fixed batches produce `results.json` for `pacing/results.json` and `pacing/fixed.json` respectively. Use the report’s protocol disclosures for live diagnostics, per-host captures and optional native-machine runs. Never overwrite a failure with a diagnostic pass.

## Workspace continuity

[Compare clients](desktop-continuity.html#compare) · [Keyboard and Orca](desktop-continuity.html#editing) · [Gents crash replay](desktop-continuity.html#checkpoint) · [Typing](desktop-continuity.html#scheduling) · [Guest traffic](desktop-continuity.html#transport) · [Texture reuse](desktop-continuity.html#slots) · [Moving displays](desktop-continuity.html#scaling) · [Parking](desktop-continuity.html#parking) · [Presenter monitor](desktop-continuity.html#resident) · [Harnesses](../lab/desktop/boundaries/)

The common unit is a **host**, not a benchmark score. All 15 matrix builds ran in each primary comparison. Independent studies used separate virtual displays on the same Linux host in parallel. Shared GPU, CPU, compilation and observer load rule out close performance rankings. Snapshots below concern these adapters and builds, not abstract framework capabilities.

| Question | Result and interpretation |
|---|---|
| Can a reader review a draft safely? | Run the normal editor sequence and an independent unfiltered review. On egui, Iced, Dioxus Native and Rune, keypad Up became navigation and the next `r` appeared in a Codex prompt. Floem moved a divider. No turn was sent. Compare a third session separating editing and explicit command dispatch. Keep reader start failures, wrong destinations and missing semantics distinct. None of the 15 exposed the embedded draft pair to AT-SPI. |
| Does a draft survive a crash? | Two real Gents composers from local fixtures, a sampled Vim grid and 13 visible checkpoints per host per seat. All 30 journeys recovered committed text and a backward selection **with** explicit restoration. The fresh selection was initially 0–0. The adapter saw provisional text twice per journey; an ordinary draft callback is not a commit signal. Electron DevTools drove composition, not a system input method. An initial pilot's trusted `compositionend` assumption failed; record event trust rather than requiring it. |
| Could a stale image pass? | Compare a deliberately held prior right-hand image to the accepted one, without sending the old frame. Only 22 pixels exceeded 8/255 per channel. The old mean-error criterion would have passed. Check both interiors after the header, including on replacement and return. GL Floem failed nine phases; logical edits still succeeded. A changed withdrawal image alone cannot certify privacy. |
| Should we reduce animation frequency? | 180 primary one-second arms plus 24 focused Iced/Rune controls. Immediate draft publication alongside 30 motion updates/s beat queuing on 120/s motion for median visible prefix on all 15. Merely capping updates worsened 11. This deliberately skips positions; neither 120 Hz presentation nor native IME latency is established. |
| Where does partial transfer help? | Full and changed rectangles for two producers, with discontinuity, replay and resynchronization cases. Matched traces saved 78.3% upstream but zero bytes at the desk interface. Count faults separately. Replacing per-image allocations with two bounded reusable slots repaired the tested Floem GL workloads without flushing the whole cache. Not a general allocator or a GPU sharing benchmark. |
| Can a user keep clicking while moving displays? | 45 release journeys from 1× to 2× to 1.5× and back, plus 24 controls. Require retained content, new content and correct hit coordinates throughout. Five release clients passed on native Wayland; ten passed on fixed-root Xwayland; none passed both on dynamic Xwayland. Original Dioxus reported physical coordinates. Converting before rounding passed native and fixed-root tests in the optimized control; preserve the debug timeouts too. |
| What does parking cost? | Two offscreen pages, clocks at 30 and 12 updates/s. Under paint suppression the clocks kept ticking; on Xvfb even paint callbacks continued. Explicit page suspension stopped both. Reopen, reject old images, stream, then type. One GL streaming timeout retained. CPU is ticks over a short process-tree window, not watts or evidence that user jobs should be stopped. The long-run presenter samples are a separate partial snapshot. |

### Replay workspace continuity

Use the live-composition prerequisites and the same matrix build. `M` below is an absolute staging directory containing `owner`, `chat/dist`, `sdk/bundle/surface.cjs` and `release/` (extracted desks). Link `release` to the extracted `packed` directory and `sdk/bundle` to the directory containing `surface.cjs`. Do not alter a shared build. Use short private paths on an executable filesystem. Set `TRIAL_ELECTRON`, `HISTORY_LAVAPIPE`, `VIZIA_SKIA` and the release runtime environment. Keep :754–755 and :761–766 free. Add psutil, Orca, Speech Dispatcher with `sd_generic`, bubblewrap, dbus-python, GI AT-SPI, Sway, grim, XRandR, Wayland client headers, `wayland-scanner`, wlr-protocols and a GLES2 render node. The scaling harness accepts `WLR_PROTOCOLS_DIR` and `WLR_RENDER_DRM_DEVICE`. Do not target an interactive desktop.

```bash
b=lab/desktop/boundaries
c=lab/desktop/composition
r=$(mktemp -d)
mkdir "$r/features" "$r/floem"
bash "$b/scheduling/run.sh" "$M" "$r/main" rune iced egui slint gpui dioxus freya floem vizia electron qt gtk swing imgui tk
SCHEDULING_BASE="$r/main/results.json" bash "$b/scheduling/run.sh" "$M" "$r/focus" rune iced
bash "$b/transport/run.sh" "$M/release" "$r/charts"
TRANSPORT_PATH=xvfb bash "$b/transport/run.sh" "$M/release" "$r/softcharts"
python3 -B "$b/transport/collect.py" "$r/charts" "$r/softcharts" "$r/transport"
bash "$b/editing/run.sh" "$M" "$r/editor"
EDITING_JOURNEY=route bash "$b/editing/run.sh" "$M" "$r/route"
EDITING_JOURNEY=guard bash "$b/editing/run.sh" "$M" "$r/guard"
python3 -B "$b/editing/collect.py" "$r/editor" --routes "$r/route" --output "$r/editing"
bash "$b/scaling/run.sh" "$M/release" "$r/outputs"
python3 -B "$b/scaling/collect.py" "$r/outputs" "$r/scaling"

reverse=(tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui)
bash "$c/live/run.sh" "$M" "$r/accelerated" --checkpoint
LIVE_PATH=xvfb bash "$c/live/run.sh" "$M" "$r/fallback" --checkpoint "${reverse[@]}"
bash "$c/live/run.sh" "$M" "$r/active" --residency
LIVE_PATH=xvfb bash "$c/live/run.sh" "$M" "$r/software" --residency "${reverse[@]}"
```

For each failing run inspect the phase and exception before proceeding. These commands can return nonzero **with** useful results, notably the GL streaming timeout. Keep alternate attempts separate. The reader can split disjoint client lists across :764 and `EDITING_DISPLAY=765`. If the private speech socket fails before launching a desk, preserve the failed attempt and supply the fresh launch directory as well. No retries of measured failures to improve the denominator.

```bash
bash "$c/prism/atlas.sh" "$r/floem"
bash "$b/checkpoint/slots.sh" "$r/floem" "$M"
for arm in stock reset slots; do
  (
    base=$r/floem/control
    if [[ $arm == slots ]]; then base=$r/floem/slots; fi
    if [[ $arm == reset ]]; then export PRISM_RESET_IMAGES=1; fi
    bash "$c/live/run.sh" "$base" "$r/test-$arm" --checkpoint floem
    bash "$c/live/run.sh" "$base" "$r/stream-$arm" floem
    bash "$b/transport/run.sh" "$base/release" "$r/transport-$arm" floem
  )
done
for name in egui iced slint vizia electron; do
  bash "$c/ports/variant.sh" "$r/features" "$name"
done
bash "$b/scaling/logical.sh" "$r/features"
ln -s "$r/floem/slots/release/floem" "$r/features/variants/floem"
bash "$b/scaling/run.sh" "$r/features/variants" "$r/variants" egui electron floem iced dioxus vizia slint
bash "$b/scaling/run.sh" "$r/features/optimized" "$r/optimized" dioxus
python3 -B "$b/checkpoint/collect.py" "$r" "$WIDE_SAMPLES" "$r/checkpoint" "$r/variants" \
  --optimized "$r/optimized" --guards "$r/guard"
```

`WIDE_SAMPLES` is the independent wide presenter's `samples.jsonl`. The collector freezes the last common epoch. Supply multiple disjoint variant directories before `--optimized`, and all guard directories in attempt order after `--guards` when split. Archive `focus/results.json` under `scheduling/` and the collected JSON/WebPs under the other four corresponding study folders in a disposable checkout. Never publish temporary homes, speech logs, browser profiles or raw compositor traces. Inspect the report's per-study methods and export the embedded JSON for the recorded measurements.

## Workspace handoffs

[Compare all 15](desktop-proof.html#compare) · [Replay delayed input](desktop-proof.html#handoff) · [Frozen clients](desktop-proof.html#cover) · [Interrupted transactions](desktop-proof.html#journal) · [Diagnostic renderer](desktop-proof.html#atlas)

The unit is a journey, not a launch. A correct logical result can coexist with a blank pane; an identical image can hide the wrong keyboard target. Keep the visible pixels, delivery, authority, receipt and next action separate. These are engineering probes on Linux, not product promises.

| Question | Observation | What still needs proving |
| --- | --- | --- |
| Can we switch safely? | Across 30 checked journeys, routing to the current pane misplaced 30 keys and accepted 60 across an expired writer. Pane ID alone stopped only the first 30. A generation check refused all 90; resolving before a planned switch saved all 90. The broker imposed the ordering. | Combine revocation, IME, slow acknowledgments and client death. Keep uncertain edits with the author. |
| Is a cover enough? | In 90 pause/resume trials, only explicitly moving keyboard focus to the cover prevented the test key reaching the stopped client after resume. | Native focus, accessibility and capture behavior on every target OS. Two crop samples cannot exclude intermediate flashes. |
| Did the draft save? | SQLite and DefraDB.rs each passed both crash boundaries on 30 checked pairs. A source image could still be blank. The checked run withheld 20 naturally flat images and replaced 30 deliberately lost images without entering the letter twice. | Multi-writer arbitration, receipt retention, correlated failure and encryption. The controller and original request survived. |
| [Can I edit with assistive technology?](desktop-proof.html#editor) | Six exposed the label initially, none an AT-SPI writer. A shared GTK 3 entry passed 14 editing states and both pointer targets on each client. The masked length was visible. | Native IME, candidate placement and transcript navigation, not only an overlay. |
| [Can I trust an agent handoff?](desktop-proof.html#review) | 60 correct local deliveries and 90 refusals across 30 journeys. Late pages, stale hunks, altered text and the wrong target were tested separately. Only 29 journeys passed every visual check. | A permissioned remote transport and interrupted receipt delivery. No real agent service was contacted. |
| [Do partial images reach the GPU?](desktop-proof.html#damage) | 84.3% fewer final stream bytes on matched traces. The parser still read two full images. A separate Dear ImGui texture test reduced submitted bytes with more calls. | Retain damage across skipped frames, changing scale and more than one outstanding update. |
| [Does my terminal survive the viewer?](desktop-proof.html#sessions) | 58/60 replacements edited and submitted exactly once; 57/60 passed the whole journey. Two Dear ImGui pixel checks and a Rune owner-reset check timed out. Separate controls passed. | Broker death and machine loss are different failures. Keep draining the PTY even when no window is attached; disclose expired history. |

**Inspect the failures.** The packaged Floem GL client failed repeatedly after its initial pair. Rebuilding the same diagnostic source with two bounded streaming slots instead of accumulating image identities passed seven handoff frames, fourteen review frames and all three damage traces including the resize and repair sequence. This is a narrow, fixed-capacity intervention, not a released toolkit fix. No failed release cell was replaced by a diagnostic rerun.

**Reproduce.** Start with the [workspace matrix](#native-workspace-matrix) release tree, Electron runtime, offline Cargo dependencies and the [live composition](#live-composition) environment. Use a short executable scratch path and independent displays. The [handoff runner](../lab/desktop/proof/replay.sh) takes the staged matrix, a **new** private directory and the existing resident monitor JSONL. It fetches the pinned storage kit, runs both reference policies, compares covers and rebuilds the Floem controls in scratch. The historical unchecked batch and its screenshot are observations, not a promise that a blank image recurs.

```sh
bash lab/desktop/proof/replay.sh "$M" "$R" "$MONITOR"
```

The [editor](desktop-proof.html#editor), [review](desktop-proof.html#review), [damage](desktop-proof.html#damage) and [terminal](desktop-proof.html#sessions) chapters contain their own commands, dependencies and evidence boundaries. These tracks can overlap; the clients within each display run sequentially. Keep private captures and logs local. Publish only reviewed fixtures and measurements. The [endurance panel](desktop-proof.html#resident) extends the earlier presenter run through the last complete shared sample at collection. Do not add these overlapping observations to prior checkpoints.

## Desktop resilience

[Compare 15 clients](desktop-resilience.html#compare) · [Offline evidence and replay](desktop-resilience.html) · [Source and measurements](../lab/desktop/resilience/)

Each track uses every client, not every toolkit’s native implementation of every feature. Shared editors, isolated guest pages, the frame broker, PTY recovery and the TLS inbox exercise host integration. Keep those separate from the actual host input adapters. Independent private display tracks ran concurrently; the clients on a given display ran in sequence. Timing differences under concurrent load are not a ranking.

| Probe | Observation | What to require |
| --- | --- | --- |
| [Split hit testing](desktop-resilience.html#hit) | The original 900 events exposed missing mouse reports in Iced, Rune, Swing and Dear ImGui. With adapters updated, 900/900 echoed exact coordinates. The requested layout would disagree with stable pixels in 180 immediate swept presses, 57 after 8 ms and 31 after 16 ms. Four more delayed samples had no stable boundary. | Classify uncertain presses separately. No disagreement in 180 confirmed or 180 outside-sweep controls. Synthetic presses, **not** actual misdirected actions. |
| [Pinyin](desktop-resilience.html#ime) | A shared GTK field on 15 releases, both directions. A moving split left the candidate list behind 30/30 times. Delaying the split through Escape or candidate choice passed 30/30, including coalescing a second drag. | Respect composition state and do not treat blur as cancellation. Native toolkit checks cover a smaller set. |
| [DMA-BUF](desktop-resilience.html#surfaces) | All 60 protected snapshots survived lag. Deliberately recycling early corrupted all 60 controls. | A fence orders access; it does not release a reader’s claim. One real Linux GPU transport leg, not end-to-end zero copy. |
| [Parked guest cost](desktop-resilience.html#budget) | All 180 logical round trips completed. Only keeping the pages and repainting matched settled reference images for all 45 returns and next edits. Two retained guest pages cost about 295 MiB PSS in this fixture. | Separate previews from current interactive content. Budget renderer memory, not just cached images. Reference comparisons include 90 additional diagnostic cycles. |
| [Broker and window loss](desktop-resilience.html#interruption) | 60/60 recoveries. All 30 paired screens looked the same across opposite submission outcomes. During the gap all 30 drained writers finished; none of the 30 idle-holder writers did. | A live process may still be blocked. Audit retained history and resolve uncertain actions by receiver receipt. Generic PTYs cannot promise exactly-once delivery. |
| [Agent handoff](desktop-resilience.html#peer) | 30 journeys, 660 mutually authenticated TLS connections on isolated loopback. 60 lost replies, 90 durable messages, 120 late refusals. Floem GL displayed 1/8 frame pairs despite correct storage; a separate two-slot diagnostic displayed 8/8. | Check destination, identity, run, revision and grant at commit. Inbox durability is not agent execution. No database choice implied. |
| [Resident presenters](desktop-resilience.html#resident) | At 4.27 monitor hours Swing missed Down. The other 14 continued through 4.47 h. Direct and extra-paint controls each passed 528 rapid remaps, including 192 in Swing. | Do not replace the failure with the controls. The eight-hour request was still running at collection. Older list presenters, not sustained mixed workspaces. |

**Reproduce.** Start with the [matrix builds](#native-workspace-matrix), [composition environment](#live-composition) and isolated X servers. Expand the command panel in each chapter. Use a different private scratch directory for each track, except that the [peer](desktop-resilience.html#peer), [pointer](desktop-resilience.html#hit) and [remap](desktop-resilience.html#resident) recipes share `R` for collection. Set `M` to the matrix build root, `W` to the separate wide presenter tree, and `WIDE_SAMPLES` to its monitor JSONL. Build the original packages from `9bba354` to retain the missing-callback control. Use current source for the repaired variants. Use a fresh directory for every display run, never a personal desktop. Preserve failed cells and review the exported fields and synthetic crops before publishing.

The pointer download records `[condition, oldWidth, requestedWidth, x, y, beforeWidth, afterWidth, echo, pressMs, secondReadMs, finishMs]` in X root coordinates, with the left edge at x=224. A missing match is null, not a zero delay. `hit.original` is the historical batch. `hit.gpu` and `hit.xvfb` are the updated runs. The monitor sample window ends at the last common epoch of surviving clients and retains prior failures. The driver prints command timeout detail separately. The short controls do not recreate the long idle gaps.

## Desktop interruptions

[All 15 clients](desktop-assurance.html#compare) · [Interactive timeline](desktop-assurance.html#motion) · [Reproduction](desktop-assurance.html#methods) · [Harnesses](../lab/desktop/assurance/)

This round follows the earlier [desktop resilience](#desktop-resilience) failures through actual effects. Seven tracks used the same 15 candidates, with different prototype surfaces. Private displays ran concurrently; jobs within each seat were serialized. Timing includes contention, coordination and validation. This is not a matched platform ranking or a production implementation.

| Study | Observation | What the result does **not** mean |
| --- | --- | --- |
| [Undo parking](desktop-assurance.html#motion) | Across 29 matched host/display runs, median F8 receipt to verified return was 144.56 ms finishing first, 44.60 ms reversing immediately and 12.31 ms cutting back. The paths sent nine, three and one frames respectively. | Not FPS. Same precomputed pixels and serial readback. Floem GL stopped on step 2 before receiving undo. The instrumented control repeated the failure; a separate two-slot build completed. |
| [Held gesture](desktop-assurance.html#gesture) | Among 300 title trials per policy, binding the target preserved 60 valid saves and canceled 240 invalid gestures. Newest-target handling saved in all 300, including 90 wrong-pane writes. | The controlled notebook is local. The original content trial finished 578/600. Electron selected text. Rune GL missed a press; all 12 later pacing runs passed. No universal delay inferred. |
| [Two windows](desktop-assurance.html#focus) | Three ordinary Swing presses reached the neutral window, including one after paint. Last-instant diversions beat every preflight check. Checking recipient and writer again prevented all 90 invalid movements and kept 30 valid ones in a separate 240-event paired trial. | Not a proof of why the earlier long run timed out. Controller validation cannot undo input already interpreted by a third party. |
| [First guest image](desktop-assurance.html#freshness) | Immediate display exposed 17 wrong pairs in 135 returns and edits. Holding for both current content and generation exposed none in 135. Both arms verified subsequent edits. | Controlled Gents fixtures and known reference images. A visible marker alone did not bind the rest of a frame. |
| [GPU consumer loss](desktop-assurance.html#leases) | 30 readers killed, 60 quota refusals, 90 saturated offers skipped, 90 stale releases rejected. The retained fallback survived all eight checkpoints on each strict host. | Refusal came from the local budget, not driver-wide exhaustion. A fallback image need not be current. |
| [History repair](desktop-assurance.html#history) | After losing the desktop, broker and recorder, combining committed rows with the live PTY restored 14,024 records on each large-journal run. The smaller ring returned 12,016 and explicitly marked the missing 2,008. | Controlled ASCII rows, not arbitrary stream capture, shell-effect recovery, reboot survival or a storage decision. |
| [Agent outbox](desktop-assurance.html#outbox) | 75 paired losses left the intended inbox rows across 15 clients. A worktree switch never redirected a pending message; 15 withheld receipts remained unknown. | Local TLS and real disposable Git worktrees, not WAN operation or model execution. |

**Reproduce the motion, gesture and focus tracks.** Use the staged [matrix](#native-workspace-matrix), wide presenter builds and [live composition](#live-composition) environment. `M` is the unpacked matrix root, `W` the separate wide root containing `bin`, `R` a new short absolute scratch path on an executable filesystem and `S` the existing wide monitor JSONL. Keep the workspace paths free of private profiles. Use the offline Cargo dependencies, JVM, Dear ImGui, GTK, Tk, Electron and staged graphics libraries from the original recipes.

```sh
bash lab/desktop/assurance/replay.sh "$M" "$W" "$R" "$S"
```

The launcher prepares four click-capable builds, a private Electron grip variation and matched Floem diagnostics. `R/export` contains reviewed-field exports, not a replacement for the report. Inspect incomplete trials and crops before publishing; a failure screenshot may not recur. The four remaining chapters contain their own launchers and export commands. No shared personal display, live agents, accounts or device connection is needed.

**Long run.** The [5.07-hour checkpoint](desktop-assurance.html#resident) includes 2,270 successful samples from the same 8-hour request. Fourteen clients continued; the Swing failure remains recorded. Count the earlier 2,018 samples only once. Wall time and monitor time differ when the machine sleeps.

## Desktop adaptation

[Compare the 15 clients](desktop-adaptation.html#compare) · [Label inspector](desktop-adaptation.html#stream) · [Interrupt a zoom](desktop-adaptation.html#zoom) · [Harnesses](../lab/desktop/adaptation/)

Use the stock Linux matrix packages for the comparison. Keep diagnostic builds in separate directories. Some experiments use a shared controller or broker; do not treat its behavior as a toolkit feature. Independent seats ran in parallel on the same machine, so timings include contention.

| Question | Evidence | Boundary |
| --- | --- | --- |
| [Does it scale natively?](desktop-adaptation.html#scale) | Nine packaged clients submitted a Wayland surface at 125%. Eight passed the active 100 → 125 → 150 → 100% route. Seven passed all 37 checks: Dioxus Native, Electron, Freya, GPUI, GTK 4, Qt Widgets and Rune. | 45 isolated Sway launches. Check physical pixels, protocol commits, viewport, preference and logical layout. No X server, monitor crossing or real monitor hotplug. |
| [What if the terminal is quiet?](desktop-adaptation.html#quiet) | In 30 new processes, change scale in both orders without sending another packet. Dear ImGui retained the old density on 6/6 idle observations but passed every first write. An event-driven framebuffer redraw restored 12/12 idle checks in two matched diagnostic runs. | Wait 250 ms for output change and 400 ms before capture. A correct image after typing does not establish correct idle behavior. |
| [Does the active pane change for assistive technology?](desktop-adaptation.html#access) | Six clients exposed both drafts and the active pane at every check. None of 60 switches emitted the tested focus or selection change. Shared native fields passed 150/150 event-and-state checks. | AT-SPI queries, event listeners and retained handles, not a human screen-reader session. |
| [Can a slow preview freeze a live pane?](desktop-adaptation.html#pressure) | Two readers shared two GPU slots. Capping a stalled reader at one lease kept the live view current on 105/105 offers, versus 15/105 without a cap. All 855 primary readbacks matched the expected image for their policy. | Shared Linux broker with deliberate reader stalls, not driver-wide memory exhaustion. The Iced repeat is separate. |
| [Can Undo interrupt a binary image?](desktop-adaptation.html#zoom) | F8 arrived in all 90 trials. Median time after resuming the writer was 117.73 ms to finish the queue, 40.25 ms to drop unsent frames, 19.86 ms to withhold the first packet until capacity was available. | 29 matched host/display pairs, serialized pane transfers and visual verification. Do not discard the remaining bytes of a partially written packet. Floem GL acknowledged F8 but failed on the third image; the two-slot control returned. |
| [Can two targets look the same?](desktop-adaptation.html#stream) | All 180 split Unicode deliveries matched their uninterrupted references. In the title region 28/30 long-name pairs were indistinguishable with a trailing ID. No leading-ID pairs collided. | Two Linux display paths. Distinct pixels alone do not prove readability. Neither Windows nor macOS ran here. |

**[Rebuild controls](desktop-adaptation.html#variants).** Enable the native backend on four Rust adapters, compare development and optimized builds, and remove the forced scale for Electron. Slint passed both profiles twice. Iced passed the optimized build twice but the two development runs missed the same five active changes. egui missed the cold 125% layout. Vizia’s image regions did not cover the enlarged surface. Floem’s matched stock build missed ten checks even though cold start worked; the two-slot build passed all 37. Retain both cases. These results do not decide licensing, packaging or platform support.

**Reproduce.** Start with [matrix releases](#native-workspace-matrix) and the [composition environment](#live-composition), a local Vizia Skia archive, offline Cargo caches, Dear ImGui headers and private Sway/GL/Weston dependencies. `M` contains the unpacked `release/` directory, `R` is a short, new path on an executable filesystem and `S` is the wide presenter `samples.jsonl`. Run `bash lab/desktop/adaptation/replay.sh "$M" "$R" "$S"` for the zoom, title, idle and alternative-build studies. See the native scale, AT-SPI and GPU reader chapters for their independent commands. Use only disposable test desktops. Export reviewed observations and fixture images, never runtime profiles or application logs.

**[Long run](desktop-adaptation.html#resident).** 2,494 completed samples at the shared 5.60-hour cutoff. The 14 surviving presenters reached epoch 168. Swing’s unanswered Down is still recorded. This includes all samples from the previous snapshot, not an independent run.

## Run a real workspace

This Linux experiment runs **real, unsandboxed commands** under your account. Use a disposable project. It does not require a model, a browser or a Bay. The [workspace workbook](desktop-engineering.html#tour) includes full comparison commands and actual window captures. [Session engineering](desktop-foundations.html#runtime) has the CLI walkthrough and protocol.

Use an X11 session with room for 1344 × 900. The short path needs Qt 6 Quick, a C++20 compiler, Rust, Bash, `pkg-config`, Ghostty VT headers and library, Python 3.11+ with Pillow (WOFF2), Xlib, `rsvg-convert`, Fontconfig, Noto CJK and Git. Use an executable local directory with short paths for Unix sockets. If using a private Ghostty prefix, export `GHOSTTY_PREFIX`, prepend its `lib/pkgconfig` to `PKG_CONFIG_PATH` and make its shared library available to the loader. The [matrix environment](#replay-the-matrix) and pinned [terminal packages](../lab/desktop/engineering/terminals/arch.lock) describe the tested builds.

```bash
umask 077
e=lab/desktop/engineering
r=$(mktemp -d)
mkdir "$r/project"
cargo build --locked --release --target-dir "$r/target" --manifest-path lab/keeper/Cargo.toml
bash "$e/hosts/build.sh" "$r/build" quick
gx() {
  python3 -B "$e/workspace/launch.py" --build "$r/build" \
    --keeper "$r/target/release/gentrix-keeper-lab" --session "$r/session" "$@"
}
gx --client quick --project "$r/project"
```

1. Run `echo ridge` and press Return. Type a second line without submitting it. Select the other shell. Drag the divider, then drag a header into the opposite pane. Use Files or Changes for read-only views. The Agents roster is labelled lab data; this launch does not connect to agent accounts.
2. Press F8 on Terminal to park both panes. Select **Leave desktop**. Run `gx --client quick --reduced-motion` in the same outer shell, press F9 and check the prompt before typing again. Or build another candidate into the same build directory and pass its client key. Do not move or delete the private session directory while the owner runs.
3. After leaving the desktop, run `gx --end-sessions`. Anything other than `end` cancels. Confirming terminates the experiment’s shells and jobs; the retired epoch is not reused. Start a fresh pair in a new private directory. The desktop only routes a subset of keys. Use `gentrix-keeper-lab attach` for a raw interactive TTY with job control.

### Experiment boundaries

- [Presentation and motion](desktop-engineering.html#time): dedicated GPU-capable and software-requested X11 seats, reverse order, all clients, same live scene and real Git index. Measure end-to-end frames separately from the [60/120 Hz prepared bursts](desktop-engineering.html#pace). The [guest study](desktop-engineering.html#apps) covers local upstream components and renderer loss, not authenticated agent work.
- [Session and catalog](desktop-foundations.html#storage): restore both catalogs, compare each projected view with the interrupted VM’s committed record, then present the three terminal engines’ output in all clients. No lease, clipboard or command is inferred from restored pixels.
- [Qualification](desktop-crossing.html#compare): recheck focus, composition and accessibility independently of pixel delivery. Stage updates privately. Check the Linux paths separately from native Windows and Apple requirements. Use only isolated test displays for event injection, never a personal desktop.

## Workspace endurance

[Scrub the native sessions](desktop-endurance.html#timelines) · [Inspect a single F8](desktop-endurance.html#press) · [Replay](desktop-endurance.html#method)

Keep each generation and keyboard contract separate. The list workload tests the wide presenters. The two shared-display runs use the earlier matrix clients, one interactive PTY per client and two different places to request keyboard focus. The integrated run uses two PTYs and one private Xvfb per client. A successful isolated round cannot repair an earlier failure or demonstrate safe focus transfer between windows.

For a short shared-display control, use `LIVE_PATH=xvfb bash lab/desktop/composition/live/run.sh "$B" "$R/new" --rotation "$K" workspace fenced`. Replace `fenced` with `immediate` and use a fresh output directory to probe the first key immediately after focus. Both modes record every response; neither filters repeated characters. Keep the complete sample data, not just the survivor count.

## GPUI revisited

[Open workbook](desktop-gpui.html) · [Input traces and captures](../lab/desktop/engineering/gpui/) · [Eight-package inventory](gpui-patches.md) · [Implementation rationale](gpui-patterns.md)

Use the Linux build environment from the native controls and workspace trials. `B` is the controls build root containing `release/egui`; `K` is the keeper executable; `U` is the prepared guest matrix root with `chat/dist` and `sdk/bundle`. Set `NATIVE_CACHE` to the workspace compiler cache. Use a private output volume **outside `/tmp`** for the guest seat: the isolated sidecar sees a different `/tmp`. Install the direct Wayland compositor and its library paths as in the display study. First builds need network access for the pinned Herdr archive and missing crates. Do not time competitors concurrently on one GPU.

```bash
set -euo pipefail
g=lab/desktop/engineering/gpui
work=$(mktemp -d "$HOME/.gentrix-gpui.XXXXXXXX")
export NATIVE_CACHE CARGO_INCREMENTAL=0 CARGO_NET_OFFLINE=false
bash "$g/variants.sh" "$work" "$B"
for tree in upstream vendor; do bash "$g/build.sh" "$work" "$tree"; done
bash "$g/presenters.sh" "$work"
bash "$g/run.sh" "$work" "$K" "$work/native"
bash "$g/integrated.sh" "$work" "$K" "$work/stage" "$U"
pictures=$work/stage/vendor-stage/pictures
bash "$g/wayland.sh" "$work" "$work/displays" "$pictures"
bash "$g/followup.sh" "$work" "$work/followup-results" "$pictures"
python3 -B "$g/collect.py" "$work" "$work/native" "$work/stage" "$work/displays" "$work/followup-results"
python3 -B "$g/roaming.py" "$K" > "$work/roaming.json"
cp "$work/roaming.json" "$g/roaming.json"
```

The collector replaces the public JSON and lossless WebP captures. Keep private run logs out of the worktree. Each study ran on fresh private seats. The original direct Wayland run used the equivalent earlier workspace picture set. The upstream and vendor builds share the same control source; the latter enables production capture and uses eight path overrides. The comparison is not against the entire Herdr application. `localpatch` changes only GPUI’s release test in a disposable copy. `cadence` adds an experimental Linux timer to the **adapter**, not the vendor tree. The egui guard and timer were separate follow-ups, not substituted into the earlier raw data.

Score the visible label and cursor, not callback counts. A first whole-surface pilot confused unrelated Qt selection repaints with tab changes. The published release-order runs use both calibrated title references and reject ambiguity. `--interrupt` stops at first failure; do not count unreached steps as measured misses. Direct Wayland, XWayland controls, software-requested Xvfb, keeper return and the common scene all have separate outcomes. The animated gallery is deliberately slow, not the pacing measurement.

`roaming.py` requires unprivileged user/network namespaces, `ip`, `tc` and netem. It creates a loopback-only namespace, not a listener on the user's network. Four one-way delays (1, 45, 110 and 180 ms), one PTY each. Time six serial keys to observed output, transfer the writer while Return is in flight, clear the retained prefix deliberately, cut a response after a one-byte file append, then reconnect as observer. The independent file, not a guessed terminal prompt, counts effects. `unknown_ms` ends at EOF, not confirmation. This fixed-delay experiment omits loss distributions, route changes, real mobile rendering, authentication and transport setup beyond TCP. [Physical qualification](../design/decisions-sessions.md#s08a--working-from-another-country) remains required.

## Workspace specialization

[Interactive workbook](desktop-specialization.html) · [Drivers and public evidence](../lab/desktop/engineering/specialization/) · [Decision](desktop.md#which-parts-should-gentrix-own)

Use the preceding GPUI study’s Linux environment and prepared guest runtime (`GUEST_RUNTIME`, `U`, `K`, `B`, `work`). `NATIVE_CACHE` is the complete workspace build containing `release/`, `egui/` and `gpui/` from `engineering/hosts/build.sh`. `KEYS` is the `keyboard` directory produced by `engineering/controls/followup.sh`; `ATK_LIB` contains the JDK 21 ATK wrapper. Install Qt 6 Widgets and Quick development packages, Rust 2024, `patch`, DejaVu Sans Mono, Pillow with WebP and the original workspace dependencies. Use the same user, graphics environment and private disposable volumes as the earlier runs. Keep live GPU comparisons on :754 serial; load, input and phone can run separately on other seats. Do not run with Python assertions disabled.

```bash
set -euo pipefail
umask 077
q=lab/desktop/engineering/specialization
seat=lab/desktop/composition/live/run.sh
r=$(mktemp -d "$HOME/.gentrix-specialize.XXXXXXXX")
mkdir "$r/build"
ln -s "$NATIVE_CACHE/release" "$U/chat" "$U/sdk" "$r/build/"
export GENTRIX_LIVE_DISPLAY=754 LIVE_PATH=gpu CARGO_INCREMENTAL=0
bash "$q/native.sh" "$B" "$KEYS" "$work" "$ATK_LIB" "$r/native"
bash "$seat" "$r/build" "$r/journey" --specialize "$K"
bash "$q/build.sh" "$NATIVE_CACHE" "$r/readers"
args=(--regions "$r/readers" "$r/journey/gpui/images")
bash "$seat" "$r/build" "$r/forward" "${args[@]}"
bash "$seat" "$r/build" "$r/reverse" "${args[@]}" quick tk imgui swing gtk qt electron rune vizia floem freya dioxus gpui slint iced egui
python3 -B "$q/collect.py" "$r/native" "$r/journey" "$r/forward" "$r/reverse"
```

For the independent lanes use the expandable replay blocks under [34 terminals](desktop-specialization.html#load), [IME, focus and speech](desktop-specialization.html#input) and [phone](desktop-specialization.html#phone). They specify the separate seat numbers, namespaces, dictionaries and speech environment. To replace the public observations, copy only the respective `results.json` and the surrogate’s `phone.webp` into `pressure/`, `access/` and `roam/` under `specialization/`. The collector requires matching rosters, not perfect scores. It publishes the controls, journey, both region orders and only twelve GPUI readbacks of the disposable fixture. Keep run directories, logs, shell transcripts and live sockets private.

- Native cases use the existing [title and cursor test](../lab/desktop/engineering/gpui/order.py) with the guard, hit-test adapter and listed keyboard builds, **not** the image clients. A missing accessible action is not scored as a successful cancellation.
- The live scene uses XTest, a Rust keeper, two PTYs, separate Chromium profiles and Gents/Pi Roam fixtures. Refresh both grids after a committed resize before comparing them to the recovered ones. The hover card is driver-controlled and never takes input. The cached and reference scenes must agree at the same animation tick.
- Both orders use full and bridged delivery on all 16 presenters, then direct vs full inside modified egui, GPUI, Qt Widgets and Qt Quick. The fixed-size local protocol starts with a full image. Tags 1 and 2 select left and right 488 × 32 overlays; 0 invalidates both. Do not use it as a remote protocol. The 160 blocks check 3,840 isolated updates, 1,920 paired outcomes and 160 resets, plus a base per block. The clock excludes raster and subsequent full-frame comparisons. The exploratory coarse-poll pass is excluded.

## Native terminal surface

[Offline comparison](desktop-surface.html) · [Sources, public measurements and captures](../lab/desktop/engineering/surface/) · [Windows and macOS run](https://github.com/shahzadlone/gentrix/actions/runs/52041086925)

Use the [workspace specialization environment](#workspace-specialization), including `U`, `K`, `NATIVE_CACHE`, `GUEST_RUNTIME`, `TRIAL_ELECTRON`, `HISTORY_LAVAPIPE`, `ACCESS_PREFIX`, `JWM`, `TCL_LIBRARY` and `TK_LIBRARY`. Install Qt 6 Widgets and C++20, Noto Sans and Mono with CJK fallback, the GTK 3 Python bindings for independent clipboard reads, XTest, Pillow, the [speech and phone prerequisites](desktop-specialization.html#input), `ip`, `tc` and user namespaces. The native caches must also contain the eframe clipboard and AccessKit dependencies. Do not use a login display. Use a short, private build path outside `/tmp` for the isolated guest provider; the speech runs need short paths for Unix sockets.

```bash
set -euo pipefail
umask 077
s=lab/desktop/engineering/surface
seat=lab/desktop/composition/live/run.sh
r=$(mktemp -d "$HOME/.gt.XXXXXXXX")
a=$(mktemp -d /tmp/gt.XXXXXXXX)
mkdir "$r/release"
ln -s "$U/chat" "$U/sdk" "$r/"
python3 -B "$s/platforms.py"
rustc --edition 2024 -O "$s/viewport.rs" -o "$r/view"
for name in qt egui gpui; do
  bash "$s/$name/build.sh" "$NATIVE_CACHE" "$r/$name"
  ln -s "$r/$name" "$r/release/"
done
gpu() { LIVE_PATH=gpu GENTRIX_REFRESH_MHZ=144000 GENTRIX_LIVE_DISPLAY=754 bash "$seat" "$r" "$r/g$1" --surface "$K" "${@:2}"; }
soft() { LIVE_PATH=xvfb GENTRIX_LIVE_DISPLAY=842 bash "$seat" "$r" "$r/x$1" --surface "$K" "${@:2}"; }
speech() { bash "$s/assist.sh" "$r" "$K" "$a/i$1" 883 "${@:2}"; }
(gpu 1 egui gpui qt; gpu 2 qt egui gpui; gpu 3 gpui qt egui) & g=$!
(soft 1 qt gpui egui; soft 2 gpui egui qt; soft 3 egui qt gpui) & x=$!
(speech 1 qt egui gpui; speech 2 gpui qt egui; speech 3 egui gpui qt) & i=$!
wait "$g"; wait "$x"; wait "$i"
curl -qfsSL https://api.github.com/repos/shahzadlone/gentrix/actions/runs/52041086925/jobs > "$r/jobs.json"
python3 -B "$s/collect.py" "$r/jobs.json" "$r/g1" "$r/x1" "$a/i1" "$r/g2" "$r/x2" "$a/i2" "$r/g3" "$r/x3" "$a/i3"
```

Use a fresh run ID when repeating the hosted workflow. `platforms.py` observes a real PTY or ConPTY, including an input fragment spanning a resize. The Rust viewport then checks 18 updates, including synthetic Unicode, repeated search, wrap, a miss, pinned history and eviction at 4,096 lines. The hosted jobs did not exercise the Linux-only guest bridge or desktop GUI.

- **Terminal:** `client.py` asks two real keeper-owned shells for text. Each native client receives ten projected rows per side, not a shared desktop bitmap. Compare the external clipboard with the transcript; measure Page Down against the unselected original, not a highlight left by Ctrl+A. `highlight_px` records that difference. Search steps backward twice before Escape returns to a separate unsent draft. Only the expected fixture command is sent to Bash.
- **Input:** `assist.py` uses the same client executables on a separate Fcitx5, AT-SPI and Orca seat without guest processes. Read AT-SPI selection right away and 300 ms later. Check the accessed result after submitting composed text. Compare no switch, switch and explicit cancel before switch. The observer reads each field through the clipboard, not just the caret. Preserve failures in the data.
- **Guests:** `stage.py` keeps browser partitions separate, routes click coordinates and lowercase keys through the native host, then swaps one page for the Gents session component. No network account or model. Initial runs caught a stale profile on replacement. Cover the old image before swapping, publish the egui label with the next texture, require stable populated frames on static pages and validate both guest regions within four RGB levels per channel. Stale, revoked and parked requests must fail. Verify new PIDs, leases and recovered drafts, not merely identical screenshots.
- **Motion:** send 48 prepared row/marker updates to either side at 60, 120 and 240 offers/s, alternating order, while typing in the other. A private X readback records distinct in-order samples and the last marker; missed states are not counted as visible. Compare the untouched transcript and guest pixels by counting luminance differences of at least 20. Edit timing ends at the native event, not display. PSS and CPU refer to the client, not Chromium or the session owner. The seats share a machine, so do not interpret small timing gaps as framework rankings.
- **Remote:** `handoff.py` drives the 390 × 520 second display on :845 over namespace-isolated delayed TCP. Reject reader mutation, grant input, deliberately withhold a reply after a real shell command, then read the result without resubmission. Verify the local draft, peer and grid. The driver mediates fixed actions, not a deployed remote protocol.
- The collector requires all three positions, complete receipts and valid timing order. It exports only fixture results, selected lossless captures and hosted job identifiers. Keep the other run files private.

## Workspace rehearsal

[Offline study](desktop-dress.html) · [Compare native captures](desktop-dress.html#studio) · [Public sources and measurements](../lab/desktop/engineering/dress/) · [Hosted matrix](https://github.com/shahzadlone/gentrix/actions/runs/52185085907)

Use the [native surface prerequisites](#native-terminal-surface). Keep that build as `S` for the delivery and display experiments. The animated windows below are separate binaries. The same matching **libghostty-vt** headers and library must be available at `GHOSTTY_PREFIX`; add Pango/Cairo development files, pkg-config, libdrm, libdrm tools and `patch`. The scripts require assertions enabled. Use isolated displays, disposable project directories, trusted local binaries and synthetic data only.

```bash
set -euo pipefail
umask 077
d=lab/desktop/engineering/dress
seat=lab/desktop/composition/live/run.sh
r=$(mktemp -d "$HOME/.gd.XXXXXXXX")
mkdir "$r/release"
ln -s "$U/chat" "$U/sdk" "$r/"
rustc --edition 2024 -O "$d/../surface/viewport.rs" -o "$r/view"
rustc --edition 2024 -O "$d/motion.rs" -o "$r/motion"
cc -O2 -Wall -Wextra -Werror "$d/color.c" -I"$GHOSTTY_PREFIX/include" \
   -L"$GHOSTTY_PREFIX/lib" -lghostty-vt $(pkg-config --libs --cflags pangocairo) -o "$r/color"
for name in qt egui gpui; do
  bash "$d/$name/build.sh" "$NATIVE_CACHE" "$r/$name"
  ln -s "$r/$name" "$r/release/"
done
gpu() { LIVE_PATH=gpu GENTRIX_LIVE_DISPLAY=754 GENTRIX_REFRESH_MHZ=144000 bash "$seat" "$r" "$r/m$1" --dress "$K" "${@:2}"; }
soft() { LIVE_PATH=xvfb GENTRIX_LIVE_DISPLAY=842 bash "$seat" "$r" "$r/n$1" --dress "$K" "${@:2}"; }
(gpu 1 egui gpui qt; gpu 2 gpui qt egui; gpu 3 qt egui gpui
 LIVE_PATH=gpu bash "$seat" "$r" "$r/color-gpu" --colors "$K") & g=$!
(soft 1 qt gpui egui; soft 2 gpui egui qt; soft 3 egui qt gpui
 LIVE_PATH=xvfb bash "$seat" "$r" "$r/color-software" --colors "$K") & s=$!
wait "$g"; wait "$s"
# Identify the connected, active CRTC from read-only modetest -p on the appropriate driver.
# CARD and CRTC are machine-specific. The lab used /dev/dri/card1 and 492.
python3 -B "$d/display.py" "$CARD" "$CRTC" > "$r/hardware.json"
python3 -B "$d/collect.py" "$r" 52185085907 52185874464 52186322774 52187008124 52187791661 52189019180
```

- **Visual controls.** Qt 6.12.1 Widgets, eframe 0.38.1 + Glow + AccessKit and GPUI 0.3.0 each draw the shell, output and editors. `motion.rs` consumes physical test events and logical ticks. Grab inside the left header, cross the center with a 48 px hysteresis band, drop and cancel a second grab. Capture both previews, terminal and browser drafts, ten park positions and the recovered view. An earlier Qt pilot still emitted drop after Escape. The handle now cancels before release. No drop commits a new layout here.
- **Frame barrier.** A previous accelerated egui sample retained the previous frame. The final run uses distinct 12-level color steps and ±3 tolerance; a stale adjacent frame cannot satisfy it. The egui adapter requests repaints every 8 ms for the first 50 ms after an update. Demand one visual acknowledgement per sample, 40 each for trail, dock and reversible park. Collect full latency arrays, wall time, process CPU and PSS. These are readbacks with 1 ms polling, not a refresh or power benchmark. The two seats share the physical machine.
- **Authority.** The driver joins both real owner streams. The left VT switches into the alternate screen, returns, overwrites progress and resizes. Confirm clipboard text and a submitted fixture command. The two guest surfaces use the earlier isolated provider. Park both PTYs, deny input, see output advance, restore the guests with new identities and deny their old leases. Test reduced motion separately from actual lifecycle changes. Python orchestrates a lab scenario, not a shipping IPC protocol.
- **Color plane.** Capture bytes only after the new 56 × 20 size is acknowledged. Parse both the alternate and restored views from the same journal cut using libghostty-vt with one-byte and 8 KiB reads. Compare decoded pixels, specific true-color cells and each full X readback. This dedicated control borrows the browser raster slot. It supports the fixture’s explicit RGB, default colors, bold and underline, not general graphics, font fallback, cursor, selection or screen readers.
- **Hosted scope.** Dispatch [Native surface readback](../.github/workflows/native-surface.yml) for a fresh full matrix; pass its completed run ID to the collector in place of historical IDs. Only collect after all jobs settle, in a fresh cache directory. Supply the corrected cohort last. The original run includes an unallocated Mac seat, not a toolkit failure. The Windows controls retain a loader failure and an isolated UCRT-first Mesa path. Hosted tests use the earlier selectable widgets, a Rust viewport and cropped guest fixtures, not Linux pipes to a live guest. Keep the requested Windows redraw distinct from visible-overlap evidence.
- **Hosted frame identity.** The first Intel GPUI receipt had no changed transcript pixels. The Rust projection advances a channel by 8, but the hosted reader accepts errors up to 13, so sampling can accept the previous frame. Preserve the four text packets, replacing only the instrument colors with red levels 48, 96, 160 and 224 against fixed green and blue. Recheck every window, not only the failure. Require an actual pixel change and return in addition to the disjoint markers; a successful redraw alone is insufficient.
- **Mac font control.** Run once without and once with the `menlo` dispatch input. Only GPUI on macOS changes its transcript font request. The comparison uses identical line contents, native header, client bounds, history region and disjoint markers. Count pixels at luminance ≥96 in the transcript before, during and after paging. A uniformly dark or unchanged region cannot prove that text was drawn. Count exposed AX edit roles separately. Provider-cancelled jobs have no results regardless of the other architecture.
- **Supplementary controls.** Follow the expandable commands in [package and rollback](desktop-dress.html#shipping), [Wayland density](desktop-dress.html#scale) and [phone composition](desktop-dress.html#phone). Each has its own `results.json`; the workbook includes all three plus the native and hosted receipts in its download. For new runs, copy only the corresponding checked, synthetic results into those directories. Never publish a test home, raw session stream, browser profile or user screenshot. The physical display query reads sequence counters only; do not redirect the isolated UI drivers to a personal display.
- **Release gates.** Lack of a representative device is not a pass. The [hardware plan](desktop-dress.html#limits) requires integrated graphics, physical high-refresh mixed-density displays, discharge measurements and real iOS/Android keyboards. Compare two equivalent gestures on the same visible surface; do not substitute virtual Hz for scanout, total CPU for battery or trusted synthetic input for phone keyboard behavior.

## Native workbench

[Walkthrough and raw results](desktop-workbench.html#studio) · [Rust host and native client](../lab/workbench/) · [Design boundary](desktop.md#native-workbench)

This is a **real shell** and a separate native window, not the static design lab. Use an isolated unprivileged test account and synthetic data. Do not expose either Unix socket over a network or give the workspace socket to an untrusted program. The reader API narrows methods; it does not isolate programs sharing an OS user. The home and peer roots are local directories, not a Bay or another machine.

### Run the window

Linux x86-64 with Bash, Rust 1.100, C/C++17, pkg-config, Qt 6 Widgets and Network (tested 6.12.1), matching libghostty-vt headers and library (tested 1.0.2) and a working desktop. Use a short private path on an executable local filesystem with `/proc`, `O_TMPFILE` and `linkat`. The [existing storage kit](../lab/storage/fetch.sh) also stages the comparison tools and needs curl, tar, unzip, uv and `/usr/bin/python3.14`; the workbench only links its DefraDB.rs 0.20.0 lean library. Reuse an already verified kit by exporting `DEFRA_KIT` instead of fetching. No system database is opened.

```bash
W=$(mktemp -d "$HOME/gx.XXXXXXXX")
export GHOSTTY_PREFIX=${GHOSTTY_PREFIX:-/usr}
export DEFRA_KIT="$W/kit"
bash lab/storage/fetch.sh "$DEFRA_KIT"
bash lab/workbench/build.sh "$W"
export LD_LIBRARY_PATH="$DEFRA_KIT${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
bash lab/workbench/demo.sh "$W" "$W/session"
```

1. Choose **Home → Files** (`Alt+H`, `Alt+N`). Open `routes.csv` with Enter. Press Down to select Maple Pass, `Ctrl+G` to switch between table and cards, `Ctrl+I` for details or `Ctrl+F` to filter and Enter to apply. Drag the divider, close the window and repeat the last command to join the same keeper.
2. `Ctrl+Shift+T` takes control. Type `echo ready` and press Enter. It goes to a real shell. `Ctrl+L` focuses the draft without taking control. Losing window focus releases control. `Ctrl+P` parks the entire tab; press it again to recover without a writer. This study has no expiry timer. Shell state survives closing the window; a window-local draft does not.
3. In Files select `routes.csv`, **Copy to Peer** and confirm. Pick **Peer → Files**. A second copy won't replace the existing name. Test absent tools with the unregistered start in `journey.py`; only the supervisor supplies the provider executable.
4. Return to the Data pane. From another shell with the same `W` and `LD_LIBRARY_PATH`, run the commands below. `show` is a trusted full-page client. `inspect` sees data-pane IDs, then metadata only. Use the Data ID from `list` (normally `p3` in a fresh workspace). Click **Share once** or press `Ctrl+Shift+S` in Data before `read`. A second read requires another approval. Use `jq` for the example.

```bash
gx() { "$W/gentrix-workbench" "$W/session" "$@"; }
gx inspect '{"op":"list"}'
p=p3
gx show "$p"
rev=$(gx inspect '{"op":"list"}' | jq .revision)
selected=$(gx inspect "$(jq -cn --arg pane "$p" --argjson revision "$rev" '{op:"selected",pane:$pane,revision:$revision}')")
gx inspect "$(jq -c '{op:"read",pane,revision,pin}' <<<"$selected")"
```

Close all test windows, then run `bash lab/workbench/demo.sh "$W" "$W/session" stop` and type `END` to terminate this disposable keeper and any jobs in it. The catalog and files remain for inspection. A stopped job cannot be resurrected from the catalog; use a fresh session directory for the next independent run.

### Replay the experiments

The automated display trial uses private authenticated Xvfb with XTEST, `xauth`, `mcookie`, `xdpyinfo`, Python Xlib and Pillow. The reader uses a sandboxed, offline Chromium instance with an explicit binding to the inspector, not a server listening on a TCP port. Use enabled Python assertions. No desktop is required for these tests.

```bash
export CARGO_TARGET_DIR="$W/target"
cargo test --locked --release --manifest-path lab/workbench/Cargo.toml
mkdir -p "$W/receipts/images"
python3 -B lab/workbench/journey.py "$W" "$W" "$W/receipts/results.json"
python3 -B lab/workbench/window_trial.py "$W" "$W" "$W/receipts/images"
uv venv "$W/mobile"
uv pip install --python "$W/mobile/bin/python" playwright==1.66.1
export PLAYWRIGHT_BROWSERS_PATH="$W/browsers"
"$W/mobile/bin/python" -m playwright install chromium --only-shell
"$W/mobile/bin/python" -B lab/workbench/reader_trial.py "$W" "$W" "$W/receipts"
```

- **Journey:** one 150,000-record CSV plus small folder fixtures. Assert MIME dispatch, last-record filtering, one PTY, pinned reads, no overwrite, stale-writer rejection, a two-client race, provider death during a pending shell read, coordinator death, interrupted park and a replaced source. Timings are local request-to-reply and process reopen samples, not display latency, durability after power loss or WAN performance.
- **Window:** use real key events on the private display. Check both acknowledged state and rendered transcript/divider pixels before and after killing and replacing the window. The desktop fixture has five routes; it does not display a 150,000-row screenshot.
- **Phone:** issue approved and stale taps through the real inspection API without Qt. Confirm no data before consent, changed selections fail closed, one successful read consumes the approval, parked panes disappear on refresh, and a new coordinator returns no grants. Check portrait, narrow portrait and landscape. Physical input and remote transport remain separate gates.
- **Publication:** only copy the synthetic `results.json`, `reader.json` and `images/` from a successful run to `lab/desktop/engineering/workbench/`. Do not copy the build, catalog, authentication file, sockets, terminal history or browser profile. Read the [limits](desktop-workbench.html#limits) before extrapolating.

## Integration trials

[Five independent studies](desktop-advance.html) · [Source and raw receipts](../lab/desktop/engineering/advance/) · [Next gates](../PLAN.md#next-integrated-proofs). Each workbook chapter includes expandable reproduction commands. Prepare the [native workbench](#native-workbench) first for the shared paths. Do not expose a listener outside the disposable network namespace.

| Experiment | Start here | What counts as a result |
|---|---|---|
| [Pane SDK](desktop-advance.html#sdk) | `python3 -B lab/desktop/engineering/advance/sdk/trial.py "$W" "$W" "$W/lens-results.json"` · Bubblewrap, Linux user namespaces, `/usr/bin/python3` and Arch-compatible libraries | Two installed `.lens` files, no automatic tie-break. Compare selected values, then change the program, withdraw it, change rows, return invalid output and block a worker. Require the original PTY to respond while the worker is blocked. |
| [Cell surface](desktop-advance.html#surface) | `bash lab/desktop/engineering/advance/surface/run.sh "$W/cells"` · Qt Widgets/Test, Xvfb, xvfb-run and xauth | Compare screen pixels, selection offsets, clipboard contents, color changes, the alternate buffer and a no-op repaint. Isolated widget, not a full terminal. |
| [Browser and Gents](desktop-advance.html#guests) | `guests/probe.py` · use the chapter's isolated invocation with the pinned Gents CLI | Read Gents’ actual status and exit code, then kill Chromium. Require the same Bash PID, denial after rejoin, and no stale dispatch. |
| [Phone handoff](desktop-advance.html#roam) | `roam/trial.py` · private loopback and the sandboxed Chromium setup in the chapter | Compare browser and host request counts, deny a delayed tap, interrupt a response after approval was spent and confirm no automatic resend. |
| [Private catalog](desktop-advance.html#catalog) | `catalog/measure.py` · native ABI, CFFI kit and disposable disk-backed directory | Compare document and history identity after backup, maintenance and rebuild. Kill the test process on each side of the real commit boundary. Distinguish process loss from power loss. |

The SDK is **not a public plugin loader**. A user-controlled installation directory holds `record.lens` and `trail.lens`. `lens ROOT INSTALL_DIR choices PANE` lists compatible offers. The trusted controller can authorize a specific offer with `share` and its `recipient` for one read within 30 seconds. `lens ROOT INSTALL_DIR render OFFER_JSON` consumes that approval through the inspector. The card is withheld if its selected source or installed bytes no longer match at the final check. The ordinary unaddressed **Share once** action is separate. This narrows disclosure in a trusted local experiment; a fingerprint does not authenticate a same-user process. The chapter includes the interactive command sequence.

## Joined workspace

[Illustrated journey](desktop-joined.html#workspace) · [Integration runner](../lab/desktop/engineering/joined/) · [Actual window](../lab/workbench/window.cpp). This combines the five [integration trials](#integration-trials) in a **single** keeper session. The desktop owns no shell, public network endpoint or durable grant.

Use the [native prerequisites](#run-the-window) and a fresh private directory. The workbench and keeper must be built together. The ordinary build needs no web engine, Gents executable, Python provider or phone. The full run adds Qt6WebEngineWidgets (pkg-config 6.140.0), Bubblewrap, nested Linux user/network namespaces, util-linux, iproute2, Xvfb, xauth, XTEST, `xdpyinfo`, system CPython 3.14 with Pillow and python-xlib, and the staged browser. Use the matching Ghostty 1.0.2 prefix, Qt 6.12.1, Rust 1.100, locked Cargo manifests and DefraDB.rs 0.20.0 kit. Use a short executable local disk path with room for Chromium. Never disable browser sandboxing. The [workbook's replay section](desktop-joined.html#method) includes setup with the pinned Gents archive and Playwright dependencies.

```bash
# W, DEFRA_KIT, GHOSTTY_PREFIX and LD_LIBRARY_PATH as in Run the window.
GENTRIX_WEB=1 bash lab/workbench/build.sh "$W"
export GENTRIX_GENTS="$W/cli/gents" GENTRIX_LENSES="$W/installed"
mkdir -m 700 "$GENTRIX_LENSES"
install -m 600 lab/desktop/engineering/advance/sdk/*.lens "$GENTRIX_LENSES/"
bash lab/workbench/demo.sh "$W" "$W/session"
```

1. **Open a source.** In the native window press `Alt+N`, enter `routes.csv` with Return and select Maple Pass with Down. Drag the divider. The tab saves the split on release, not on each pointer movement.
2. **Share with one tool.** `Ctrl+Shift+E` opens **Row tools**. The drawer itself shares nothing. Select the named destination by button or its displayed shortcut. Compare the two installed lenses, closing the drawer between choices. A temporary view closes when the workspace revision changes, the provider disconnects, the host disconnects or the tab parks. No attempt is made to recall previously disclosed copies. If Files stops, use **Connect tools** (`Ctrl+Shift+R`).
3. **Check a pack.** With the optional build and `GENTRIX_GENTS` set, choose Gents review. Try the retired and current templates. This is a local Qt WebEngine review page and a fixed CLI check, not the signed-in Gents GUI. It runs separately from Bash and cannot take the writer. Browser results are disposable, not persisted with the workspace.
4. **Return to the terminal.** `Ctrl+L` focuses the local command draft. `Ctrl+Shift+T` takes control; Enter runs a shell line. `Ctrl+P` parks/reopens the tab without restoring control. Closing a window leaves the keeper alive. End only this test session with `bash lab/workbench/demo.sh "$W" "$W/session" stop` and confirm `END`.
5. **Exercise the separate reader and interruptions.** The ordinary desktop does not host an HTTP listener. The automated runner creates its own workspace, authenticated X display, isolated loopback network and sandboxed Chromium touch viewport. It uses `Ctrl+Shift+S` for ordinary one-use reader grants, not Row tools. Use the Playwright interpreter and browser directory from the [reader setup](#replay-the-experiments).

```bash
export PHONE_PYTHON="$W/phone/bin/python" PLAYWRIGHT_BROWSERS_PATH="$W/browser"
bash lab/desktop/engineering/joined/run.sh "$W" "$W" "$GENTRIX_GENTS" "$W/report"
```

Read the runner's `results.json` beside the captures. The process kills and closed-copy rollback target only a new scratch fixture. One run is not a performance distribution. No external site, real phone, GPU throughput, model subscription, WAN, live backup, cross-machine migration or power-loss recovery is being qualified. For publication keep only the successful fixture's JSON and synthetic captures; never copy the store, raw session directory, private browser data or authority file.

**Native surface comparison.** The original X11 run lost its top-level handle and writer when the first WebEngine child appeared. The [comparison](desktop-joined.html#review) preserves `before.webp` from that separate run. The current probe fails if Qt replaces the top-level XID or releases the writer when merely adding the child. Closing the actual window must still release the writer. The dock's `borrow` request uses a dedicated workspace connection: closing it revokes any unused named approval, whereas **Share once** deliberately lets a reader continue when the desktop closes. Neither survives a coordinator restart. The guest requires the pinned executable SHA-256, `/usr/bin/sh`, `sha256sum`, Linux `/proc` and Bubblewrap with `--ro-bind-data`.

**Live cell companion.** For a separate pixel, clipboard and QAccessible check, install Qt Test, Noto Sans Mono, Noto Sans Math, CJK fallback fonts and `xvfb-run`. Use the same binaries on a private display. The widget consumes the keeper's `grid-v1` snapshot; plain capture still returns the old text representation. This checks active screen geometry, not unlimited scrollback, assistive speech or production reflow.

```bash
c++ -std=c++17 -O1 -fPIC -Wall -Wextra -Werror lab/workbench/grid_trial.cpp \
  $(pkg-config --cflags --libs Qt6Widgets Qt6Test Qt6Network) -o "$W/grid_trial"
tmp=$(mktemp -d "$W/cell.XXXXXX")
HOME="$tmp" TMPDIR="$tmp" XDG_RUNTIME_DIR="$tmp" QT_QPA_PLATFORM=xcb QT_SCALE_FACTOR=1 \
  DBUS_SESSION_BUS_ADDRESS=disabled: xvfb-run -a -s '-screen 0 1280x1024x24 -nolisten tcp' \
  "$W/grid_trial" "$W/gentrix-keeper-lab" "$W/gentrix-workbench"
```

## Workspace limits

[Open the offline studies](desktop-frontier.html) · [Source, receipts and sample captures](../lab/desktop/engineering/frontier/) · [Engineering decisions](desktop-frontier.html#decisions). Each chapter has a replay section. These are independent Linux experiments; display, network, database and control paths do not all share one process. Use unprivileged disposable homes and a fresh, short scratch path on an executable local filesystem. Build the [native binaries](#run-the-window) first; for the input trial use the [WebEngine build](#joined-workspace). Do not point these experiments at an existing profile, shell, project or database.

| Track | What to inspect on replay |
|---|---|
| [Terminal](desktop-frontier.html#terminal) | `bash "$F/terminal/run.sh" "$W" "$W/terminal-proof"` uses Xvfb, XTEST, Python Xlib and Pillow. `results.json` separates socket receipts from Return-to-pixel observations. `cursor.json` has 48 inputs × three policies. Require the next write after a resize, not just matching rows. The direct engine reads history; the current desktop does not. These are accelerated output trials, not multi-day thermal measurements. |
| [Gents GUI](desktop-frontier.html#gents) | Stage the pinned Linux package as shown in the chapter. The runner compiles a scratch Qt build with `dock.patch` and uses a fresh display per guest. Inspect `dock.positions` before the drag, after it and on recovery. Compare the unmodified client's separate-window failure tests. Neither path uses `gents config validate` as a GUI substitute. |
| [Authenticated devices](desktop-frontier.html#phone) | Use `PHONE_PYTHON` and `PLAYWRIGHT_BROWSERS_PATH` from the [joined reader](#joined-workspace). `bash "$F/phone/run.sh" "$W" "$W" "$W/paired"` adds OpenSSL 3, iproute2, Linux network namespaces, `veth` and `netem`. Inspect `results.json` for distinct TLS connections, 36 timing requests and the browser/host count difference. Verify the old tab cannot spend a reissued approval. No host route or system trust changes. |
| [Input and GPU](desktop-frontier.html#interaction) | Use the pinned `interaction/stage.sh` and the isolated X11 + Wayland commands in the chapter. Run twice into different directories before `collect.py`. Compare the AT-SPI offsets, actual Speech Dispatcher records and pixel crops. A usable DRM render node and matching Weston GL modules are required for the hardware arm. |
| [DefraDB](desktop-frontier.html#storage) | Use the separate base and v2 binaries from the storage chapter. `storage/build.sh` builds a patched copy. The runner uses a new disk catalog, verifies the actual library versions loaded, checks both sides of the migration and directory exchange, and compares retained identity, history and allocation. Use a filesystem with `RENAME_EXCHANGE`. |

Set `F=lab/desktop/engineering/frontier` from the checkout root. Keep `GHOSTTY_PREFIX`, `DEFRA_KIT`, `PATH` and runtime libraries from the native build. For independent reruns save new receipts separately rather than overwriting published observations. `All data` on the offline page contains all five original receipts including the resize sweep.

### Physical handset procedure

**Not executed on a handset.** The separate operator was tested with an isolated Chromium client and a disposable mTLS identity on Linux. It binds only `127.0.0.1` and creates a temporary five-row workspace. Use test equipment with a dedicated lab trust profile, not personal credentials. The directory `LAB_CERTS` must contain `host.pem` and `host.key` for IP SAN `127.0.0.1`, the test client CA `root.pem` and the enrolled handset's public leaf `phone.pem`. Keep the client key on the handset. Require a trusted host and a client certificate; do not disable browser checks or expose the inspector sockets.

```bash
python3 -B "$F/phone/field.py" "$W" "$W" "$LAB_CERTS" "$W/field.json"
# On a separate console with one authorized Android test phone:
# set PORT to the printed port before using adb.
adb reverse tcp:$PORT tcp:$PORT
# Open the printed HTTPS URL on the phone. Remove the mapping after the test:
adb reverse --remove tcp:$PORT
```

Enter `2` at the host. On the device, Refresh, then Read row. Expect Maple Pass. Enter `park`, Refresh, then `recover`: no grant returns. Enter `4`, Refresh, enter `drop` and tap Read row. Expect no data; Refresh to verify the previous grant has been spent. Enter `1`, Refresh, then `revoke` before tapping. Expect a denial and no new row. Enter `quit` to close the fixture and save the event log. A USB link can test physical touch and platform UI, not carrier latency. Repeat over an approved private network tunnel preserving the loopback endpoint and port. Compare Wi-Fi, cellular handoff, lock/resume and duplicate effects; never forward this lab service publicly.

## Session continuity

[Offline walkthrough](desktop-session.html) · [Scripts and evidence](../lab/desktop/engineering/continuity/) · [Decisions](desktop-session.html#decisions). Set `C=lab/desktop/engineering/continuity`. Use a new, short private path on an executable Linux filesystem for each output. Keep `W`, `GHOSTTY_PREFIX` and `DEFRA_KIT` from the native workbench. No credentials, personal accounts or production shells. Each chapter includes its full replay commands.

1. [Terminal](desktop-session.html#terminal) — `bash "$C/terminal/run.sh" "$W/cursor-proof"` stages two hash-pinned releases and builds a third arm with `saved-cursor.patch`. Inspect the filtered Zig result, `frontier.appended`, `challenges.*.cell_ok`, `next_ok`, `wide_ok` and the two PTY traces. `images/vim.webp` typesets measured text. Do not substitute a screenshot comparison for the cell checks.
2. [Guest](desktop-session.html#guest) — stage the standalone Gents rc8 Linux CLI archive from the replay section, **not** the desktop bundle’s executable. Run `bash "$C/guest/run.sh" "$W" "$GENTS" "$W" "$W/reader-proof"` with Weston 15 and the native kit on PATH. No personal desktop required. Compare X11 and Wayland `parked_access`, AT-SPI rows, shell responses, reader denial codes and the separate node-loss result. The book selects six whole-window frames from this run.
3. [Android](desktop-session.html#phone) — use an isolated Android-x86 live VM with KVM and restricted networking. Follow the two-terminal recipe in the book. The staging directory holds a dedicated ADB socket; do not point it at a personal phone or expose the old OS to the Internet. Read the ordered TLS event log alongside eight Android captures. Check for a saved send with a cut reply followed by a receipt, not a replay. The second successful send of the same ID is an explicit direct protocol check. Two distinct records remain including a separate Unicode test. The private workspace and keys are removed at teardown; `results.json` contains no note IDs or credentials.

## After a restart

[Illustrated study](desktop-resumption.html) · [Source and measurements](../lab/desktop/engineering/resumption/) · [Decisions](desktop-resumption.html#decisions). Set `P=lab/desktop/engineering/resumption` from the checkout root. Each chapter includes a reproduction recipe. Use short, private paths on a local executable filesystem. Keep the pinned workbench kit exports. Never run the guest init script directly, reuse a real disk or connect a personal account.

| Experiment | Reproduction and success condition |
|---|---|
| [Gents](desktop-resumption.html#gents) | Stage the standalone rc8 CLI, llama.cpp b13740 archive and Qwen2.5 0.5B Q4_K_M weights as shown. `bash "$P/gents/run.sh" "$W" "$GENTS" "$LLAMA_ARCHIVE" "$GGUF" "$W" "$W/chat"` compiles a scratch Qt client and checks real conversation and fork provenance. Inspect `turns`, `denied`, `child` and six X11 captures. Do not pin exact generated prose. |
| [Receipt recipient](desktop-resumption.html#receipt) | Build the initramfs once, then run `receipt/trial.py` three times into fresh directories (the last two in parallel). `results.json`, `repeat2.json` and `repeat3.json` are independent runs. The scratch build reuses the workbench manifest, lock, build script and Rust catalog. No application binary is replaced. Verify the full prefix and next record at each reboot, not the VM exit status alone. |
| [Mobile](desktop-resumption.html#phone) | Keep `IMAGE` and `Q` from the receipt build. Use [the prior VM kit](#session-continuity) and a new `V`. The Android runner clears **only the disposable test browser**. The isolated Chromium control uses the [joined reader](#joined-workspace) Playwright environment and no ADB. Inspect both event sequences and the independently audited counts. No physical handset was available. |
| [Terminal](desktop-resumption.html#terminal) | `bash "$P/terminal/run.sh" "$W/history"` compares stock, cursor-only and both patches. Read `matrix` for exact UTF-8, destination and widening checks. Inspect `edges` separately for truncation, off-screen restore and disabled wrap. This run tests library output, not screen-reader or clipboard integration. |

## Architecture decision campaign

[Illustrated conclusions](desktop-campaign.html) · [Published observations](../lab/desktop/engineering/runtime/campaign/results.json) · [Runner](../lab/desktop/engineering/runtime/campaign/run.py) · [Questions and stop rule](../PLAN.md#stopping-rule-for-the-architecture-research). This is a bounded decision run, not a generic benchmark or a release checklist. No commercial model, public listener, personal session or paired phone is required.

**Inputs.** Use the [native runtime setup](#three-spaces-one-runtime), the guest prerequisites from [Keep working](#keep-working-during-a-review), the browser and nested namespace setup from [Did it happen twice?](#did-it-happen-twice) and the [Android VM kit](#android-vm-replay). Use Linux x86-64 with KVM, unprivileged user namespaces, Xvfb with XTest and Damage, file leases on a local filesystem, Qt 6 Widgets, Network and WebEngine, C++20, staged Python 3.14 with Playwright, Xlib and Pillow including text layout, and DejaVu fonts. Export `Q`, `GHOSTTY_PREFIX`, `GENTS`, `LLAMA_ARCHIVE`, `GGUF`, `PHONE_PYTHON`, `PLAYWRIGHT_BROWSERS_PATH` and the compiler/BusyBox paths as in those studies. Use a **fresh short private** executable directory outside either checkout. Run without root. The Bay lane requires the exact installed preview identified in [the trial](../lab/desktop/engineering/runtime/bay/trial.py); it uses new homes and registries only. Do not substitute a personal Android profile. Do not start a separate VM: the runner owns that process.

```bash
P=lab/desktop/engineering/runtime
export GENTS_GUI="$W/vendor"
bash "$P/../frontier/gents/stage.sh" "$GENTS_GUI"
bash "$P/../continuity/phone/stage.sh" "$W/av"
bash "$P/build.sh" "$W/b"
bash "$P/guests/build.sh" "$W/b"
python3 -B "$P/campaign/run.py" "$W/b" "$W/results" \
  --bay "$(command -v bay)" --android-kit "$W/av"
python3 -B "$P/campaign/collect.py" "$W/results" "$W/public"
```

**How to read a run.** The manifest records build digests, grouping, outcomes and previous failed attempts. Each new output directory is private. Independent correctness probes overlap, but shared-model, startup and visible-timing lanes run separately. Missing inputs and unsuccessful checks do not suppress later lanes; they prevent a complete export. Fix the cause, then use the same command with `--repair` only after the original runner exits. It preserves earlier logs and reruns unfinished or failed lanes only, checking that the native binaries, platform and matrix match. Start a fresh run for changed dependencies, runtime semantics or comparisons. Never pool attempts. Keep logs, homes, archives, VM files and keys private. The collector selects only measurements and named images; review those, then use the campaign directory as the collection destination to update the workbook.

| Decision | Exercise and pass condition | Boundary |
|---|---|---|
| Can I see a result? | `fixed`, `visible`: same binary, default polling control vs an extra coalesced 8 ms read. Match computed pixels and exact terminal history, alternating real lease holds inside and outside the active space. | 20 quiet and 20 printing observations per arm, six per stalled case. No physical scan-out or per-character latency. The same-space wait is a product defect, not a missed detector. |
| Does it stay small? | `scale`, `demand`: 100 new viewers of the original shell, one/four concurrent viewers, resource samples at 1/10/100 selected PTYs and 20 fresh runtime-to-echo trials. Compare p95 to 150 ms warm and 1 s fresh. | Three runtimes at 100, not one. Warm uses an observed Qt repaint; fresh is a new catalog, not a cold disk cache. Recheck packaged clients. |
| Did it run once? | `returning`, `allocation`, `checkpoint`, `cold`: replace the entire Qt process during New and Split, kill the coordinator at four intermediate points, inspect one request, preserve intervening focus. Refuse contradicting witnesses; a matched older pair is a **negative control**. Boot Linux after abrupt guest termination. | One outstanding allocation per tested desktop, not arbitrary shell input. A matching local backup cannot certify recency. |
| Can others keep working? | `dispatch`, `pressure`: one Gents server with three agents sharing two inference slots, then two independent stacks. Reject queue overflow, foreign cancellation and duplicate admission. Require task progress, one observed permitted write and no canceled write. | External dispatcher, finite burst and constrained local decoding. Proxy timing includes forwarded output; no general fairness proof. |
| Does the editor need the provider? | `conversation`, `guests`: real keyboard submits, clipboard and backwards selection, disconnected edits, replacement reader and Qt editor, independent restart of graphical guests. | Gents rc8 completed turns, not streaming. Plaintext synthetic local draft. Widget roles do not establish assistive technology usability. |
| Did approval survive? | `journey`, `pending`, `before`, `after`, `both` and its `agentboot` child: lost TLS reply, independent approval controls, host and reviewer cuts, two boots against an interrupted disk. Distinguish uncertain from verified. | Recipient evidence required; never infer delivery from timeout. Injected stream delay is not a mobile carrier. |
| Can I leave? | `field`, `roaming`, `android`: offline browser worksheet, two desktop browsers with a recipient killed either side of commit, then a fresh Android VM with LatinIME, app switch, permission loss and process replacement. | First Firefox attempt read the earlier visibility snapshot before the outgoing `pagehide` counter appeared. A second same-origin reader now waits for that specific saved event before Back. The draft, cover and receipt assertions remain mandatory. Physical phone acceptance is separate. |
| Can I move a Bay? | `bay`: detach a real PTY, verify the original process and variable, stop, checkpoint, export, pause and inspect, resume twice, verify the payload and fork an exact reviewed plan into a clean registry. Change the copy; read the original again. | Process barrier, network off, empty copy-mode fixture. Two registries on one host are not two machines. Neither destructive cutover nor live migration was tested. |

The [release gates](desktop-campaign.html#finish) stay open where an independent machine, provider, physical device, signed distribution or longer-running production build is the necessary instrument. Do not rerun a desktop approximation to mark one of these green.

## Did it happen twice?

[Illustrated study](desktop-interruptions.html) · [Measurements](../lab/desktop/engineering/runtime/interruptions.json) · [Source](../lab/desktop/engineering/runtime/). Use a new private, short, executable scratch directory `W` **outside** the checkout. Use the [runtime inputs below](#keep-working-during-a-review): pinned Gents rc8, llama.cpp, Qwen, DefraDB.rs and VT kits, Linux user/PID/network namespaces, Qt Widgets/Network, Xvfb, XTest, Python Xlib, Pillow and the Playwright environment with Chromium and Firefox. Do not use personal projects, browser profiles or credentials. SQLite belongs to the mobile experiment only. The catalog format changed; do not open an older experiment's disk in this build.

```bash
P=lab/desktop/engineering/runtime
bash "$P/build.sh" "$W/native"
bash "$P/run.sh" "$W/native" "$GENTS" "$LLAMA_ARCHIVE" "$GGUF" "$W/probes" allocation pressure demand & runtime=$!
TMPDIR="$W" bash "$P/coop/run.sh" "$W/coop" & gui=$!
bash "$P/roaming/run.sh" "$W/roaming" & link=$!
wait "$runtime" && wait "$gui" && wait "$link"
```

- **Allocation.** `allocation` kills Rust after staging the next witness, after the intent CAS but before publishing the witness, after publishing intent, after the PTY append and after publishing the final layout. Each runs for both a new tab and a split. The grow cut also kills the admission node. Compare `/proc` inventories, shell PID output, retained variables, old-tab selection and same-ticket replays. Repeat a request six ways concurrently. A matching count with an unrelated ticket stays offline; a missing keeper needs explicit restart. `demand` independently checks refusal at capacity and unassigned growth. Scope: one coordinator lock, append-only slots, local crash recovery, no OS reboot in the ten cuts.
- **Pressure.** `pressure` needs nested user namespaces and room for two independent models. It shares the model files, not a model server, Gents session or PID/network namespace. Each agent has its own noisy split and computed shell replies. Both model servers must report active processing of one advancing task. Intersect their inner intervals on the shared monotonic clock. Separate baseline, whole-review and simultaneous samples. Require crossed decisions to fail, one witnessed write and one denial. This is not a same-queue fairness or GPU benchmark.
- **Cooperation.** `coop` uses a local display-free route calculator and Qt host. Inspect the images and accessible editor, change pace and size, kill the calculator, edit, undo and reconnect. Reject stale replies and a proposed edit. No Gents account, window reparenting or API for launching processes. The trial's observable window title contains invented text; do not enable instrumentation on private data.
- **Connection.** `roaming` drops the only link inside a disposable namespace and kills the HTTP recipient on both sides of its SQLite commit. It uses persistent test profiles and a service worker for the page, not the API. Verify the note, reference, process-visible row and POST counts independently. No authentication, transport security, real WAN or device claim.

### Android VM replay

Use a dedicated throwaway kit from [session continuity](#session-continuity). Never point the driver at a physical device: it **clears the disposable Lightning profile**, changes virtual display settings and force-stops the app. Keep this old image isolated. In terminal one, export the staged `Q` prefix, set `V` to a new short directory and run `bash lab/desktop/engineering/continuity/phone/stage.sh "$V" && bash lab/desktop/engineering/continuity/phone/android.sh`. After “Android seat ready”, use the same `V`, `W`, `P`, `GHOSTTY_PREFIX` and `PHONE_PYTHON` in terminal two:

```bash
export V
PYTHONPATH="$GHOSTTY_PREFIX/lib/python3.14/site-packages" "$PHONE_PYTHON" -B "$P/roaming/android.py" "$W/android"
printf 'quit\n' | socat - UNIX-CONNECT:"$V/monitor"
```

Only this virtual guest's ADB socket forwards port 18282 to a private Unix socket. The on-screen keyboard, activity transition, process IDs, visible reference and final row must agree. A real Android or iOS run still needs the [separate authorized procedure](#physical-handset-procedure); do not install this VM kit on a phone. Each run produces `results.json` and, for GUI lanes, `images/`. Keep databases, test identity files and profiles private.

## Keep working during a review

[Illustrated study](desktop-live.html) · [Raw observations](../lab/desktop/engineering/runtime/live.json) · [Images](../lab/desktop/engineering/runtime/captures/) · [Local handset exercise](desktop-handset.html)

For the original single-save timings and failure boundary use [revision `a3845c8`](https://github.com/shahzadlone/gentrix/tree/a3845c8/lab/desktop/engineering/runtime). The current runtime adds a durable allocation intent and measures both saves.

Use the [native runtime setup below](#three-spaces-one-runtime), including its pinned inputs, in a **new** short private directory. The catalog now separates shell and decision generations; this is not an upgrade tool. Use the same `GHOSTTY_PREFIX`, `DEFRA_KIT`, `PHONE_PYTHON`, `PLAYWRIGHT_BROWSERS_PATH`, `Q` and guest kernel as before. Include Playwright Firefox and sandboxed Chromium, Qt 6 WebEngine Widgets and XCB development files, Tesseract English, Python Xlib, Pillow and the [vendor GUI runtime dependencies](desktop-frontier.html#gents). The agent appliance additionally needs `/usr/bin/python3`, `bwrap`, GNU `timeout`, a kernel with user namespaces, and e2fsprogs with tar import. The test guest has no NIC, host directory or model. Use a disposable profile and test credentials only.

```bash
P=lab/desktop/engineering/runtime
export GENTS_GUI="$W/vendor"
bash "$P/../frontier/gents/stage.sh" "$GENTS_GUI"  # download, verify, extract once
bash "$P/build.sh" "$W/native"
bash "$P/guests/build.sh" "$W/native"
bash "$P/field/run.sh" "$W/field" & field=$!
bash "$P/run.sh" "$W/native" "$GENTS" "$LLAMA_ARCHIVE" "$GGUF" "$W/run" \
    journey before after pending both cold demand guests
wait "$field"
```

Use fresh paths for each replay. The command starts independent PID and network namespaces, including five model servers. `both` takes a copy at the crash boundary before restarting either service and automatically runs `agentboot` on that copy after the live trial exits. The boot check is dependent on that snapshot, not on any host reconciliation. The optional `guests` arm needs the separate client build. Collect `results.json` under each named directory, including `run/agentboot` and `field`. Never publish credentials, raw guest disks, workspace backups, profiles or logs.

| Question | Intervention and acceptance |
|---|---|
| Can the agent's **own** shell work? | Start a native Gents review from Qt, evaluate arithmetic on the same tab, then switch spaces. In the next turn overlap 19 reads, a redundant review, a park attempt and a split. Only reads and the split may succeed. Check the original shell, newly assigned pane and final decision after service replacement. |
| Which measurements count? | For each distinct expression require its computed output, original PID and same keeper epoch. For overlap, both input reply and observed output must show the same in-flight operation. Baseline is a tight loop; the concurrent sampler pauses 23 ms between commands. Report median, nearest-rank p95 when n ≥ 20 and maximum. These are service round trips, not frame times. Only the desktop exercise uses XTest. |
| Does growth mean another real shell? | `demand` walks the namespace's Bash executables and unique controlling terminals after every allocation, checks 16 slots in one space, refuses overflow and stale or observer attempts. Kill the admission node: all writer generations must advance, while identical shell IDs, parked flags, text and sizes survive. Replace the coordinator, recover the last slot and expand its saved variable. Allocate an extra unassigned shell while the service is absent: that space must open offline, not invent a layout or repeat allocation. |
| What can a cold agent prove? | `both` kills Rust after the native create and before saving its result, then kills Gents. Stage only the stopped lab node, scope, tool root, original proposal and three signed stores. Guest one starts rc8 and Rust, checks the historical fingerprint and completed tool projection, starts fresh shells explicitly and reconciles once. Hard-kill QEMU after the reply and observation, without guest shutdown. Guest two must retrieve and audit the saved result, refuse repeat reconciliation, and retain two records. Both observe the work directory and reject any model request other than a model-list probe. |
| Can panes fail independently? | `guests` drives the outer X display only. Observe the actual Qt WebEngine renderer, nested X ancestry, guest process and visible English text. Resize, park the mixed tab, run a second shell, recover the exact geometry and both drafts. Kill the renderer, then the Gents GUI, explicitly restarting each. Require new PIDs, an unchanged sibling and successful new input. The guest is the vendor's setup window, not the same agent or node as the inference lane. |
| What is handset evidence? | `field` uses an offline page and two desktop browsers. Inspect actual committed text, selection, history return, Chromium profile restart, stale-tab erase and storage denial. An automated viewport, browser history or a covered draft is not evidence about OS app previews, real IME, sleep, screen readers or radio. See the separate [authorized phone procedure](#three-spaces-one-runtime) for the live TLS path. |

The private DefraDB.rs head and signed witness are on the same disk. A full rollback, a torn checkpoint, a recipient without a durable trace, and a power cut during the **original** inference are not tested by the two-boot result. The terminal-only cold case separately checks the active split and parked tab at power loss. Do not equate these cases with process migration or general exactly-once execution.

## Three spaces, one runtime

To reproduce this historical fixed-pool result, use [revision `0c27e3f`](https://github.com/shahzadlone/gentrix/tree/0c27e3f/lab/desktop/engineering/runtime) in a separate checkout. The current experiment above uses the same inputs but allocates terminals as needed.

[Interactive evidence](desktop-runtime.html) · [Rust host, Qt client and runners](../lab/desktop/engineering/runtime/) · [Recorded run](../lab/desktop/engineering/runtime/service.json) · [Original captures](../lab/desktop/engineering/runtime/images/)

Use the [previous slice's environment and pinned inputs](#one-workspace) on Linux x86-64. Additionally require Rust with the standard file-lock API, OpenSSL development files, `pkg-config`, nested PID and mount namespaces, pidfds and inotify. The build stages a private DefraDB.rs v0.20.0 library; the VM also needs static BusyBox, `/dev/kvm`, `ldd`, a guest kernel with built-in virtio block, ext4 and devpts, and an executable scratch filesystem. The five live cases each launch their own loopback-only Gents and llama.cpp instance. Budget for concurrent model loads. Start in disposable, short, owner-only paths; never point the lab at an existing user profile, workspace or service.

```bash
P=lab/desktop/engineering/runtime
bash "$P/build.sh" "$W/native"
bash "$P/run.sh" "$W/native" "$GENTS" "$LLAMA_ARCHIVE" "$GGUF" "$W/observations"
# To isolate a failure, use another new output path and append one or more names:
# journey pending before after both cold
```

`run.sh` creates credentials only for `journey`. Its test PID 1 is the measuring process; exiting removes all remaining children in that namespace. All cases run in parallel by default. Inspect each case's log and `results.json`. Kernel process IDs, ephemeral TLS identities, boot IDs, request IDs, model choices and timings need not match. Do not commit raw logs, the generated CA, ephemeral keys or VM disk.

| Case | Intervention | Acceptance evidence |
|---|---|---|
| `journey` | Drive the desktop via XTest, then the touch client. Kill gateway, Gents, admission node, coordinator and one keeper separately. | Distinct real shell results, split and parked state, native question IDs, one denial and one allowed file, TLS receipt and shell digest. Compare post-restart ATIF audit separately from the saved receipt. |
| `pending` | Kill rc8 with a live approval. Restart it, then kill the coordinating service. | Both attempts on the old question fail. A pending marker cannot recreate a grant. No file events or automatic model submission. |
| `before` | Kill Rust after persisting intent and immediately before invoking the native answer. | One event. No file, no second prompt, no authorization to retry. |
| `after` | Kill Rust after the observed native effect but before persisting its outcome. | One event at startup. Reconcile from the original request, completed trace and file. Only then may there be two events. |
| `both` | Same post-effect cut, then terminate and replace Gents before starting the new Rust owner. | Reopen the original session. Require reconstruction from fresh evidence and reject a second reconciliation. |
| `cold` | Power off the entire KVM guest on the park reply. Boot another guest against the same disk. | Check epochs, parked split, file lines and independent `/proc` and `/dev/pts` inventories. No restored writers, old shell variables or replay. Explicit restart must allocate a new epoch. |

**Measurement boundaries.** A sample includes command submission, Bash expansion and polling until a distinct computed output row appears in the same PTY; not a keypress-to-photon measurement. Interleave a short pause, exclude a sample crossing the end of an operation and compare each distribution separately. The cold guest runs the actual Rust host and terminal binaries without Gents, Qt or TLS. Never count this as full agent resurrection. The desktop's observation title is enabled only on its private X server.

**Phone field protocol.** `remote.py --handset STAGE` is an operator step, not part of the automated run. Prepare a separate, disposable authorized lab on the same loopback network as its running `phone.sock`, with a fresh native review, `host.pem`, `host.key`, `root.pem` and an enrolled `phone.pem` plus client key from the test CA. The automated namespace and keys are deliberately gone when the run finishes. Use a dedicated test device with that client identity and temporary CA, an authorized loopback tunnel on the printed port and the same browser tab. Do not copy the server key or publish the listener. Verify the origin, ask once, lose the reply, check the receipt after relaunch and verify revocation; record OS/browser, real network, lock, eviction and background behavior separately. Remove trust, credentials and tunnel afterwards. No real device is implied by the viewport dimensions in the report.

## One workspace

[Interactive evidence](desktop-slice.html) · [Source](../lab/desktop/engineering/slice/) · [Original captures](../lab/desktop/engineering/slice/images/) · [Machine-readable run](../lab/desktop/engineering/slice/results.json)

This is a destructive **fault injection into disposable processes only**, not a command to run against a personal Gents node. No account, user project, external model endpoint, production key or real device is needed. Use the Linux x86-64 environment and pinned inputs from [After a restart](#after-a-restart) and [Who can act?](#who-can-act). Use a short, private, executable `W` outside both repositories. Require user and network namespaces, bubblewrap, KVM, Xvfb, Xauth, XTest, Qt6 Widgets and Network, a C++20 compiler, Rust 2024, OpenSSL 3, busybox, cpio, tmux, e2fsprogs and an accessible guest kernel. The recorded run used Python 3.14, staged Pillow and python-xlib, Playwright Chromium and the prior candidate VT prefixes.

```bash
P=lab/desktop/engineering/slice
# GHOSTTY_PREFIX: staged usr for X tools and Python packages.
# DEFRA_KIT: pinned DefraDB.rs FFI kit. Q: QEMU usr. GUEST_KERNEL: bootable guest kernel.
# PHONE_PYTHON: Playwright interpreter. PLAYWRIGHT_BROWSERS_PATH: matching Chromium install.
# VT_BUILDS: optional trusted parent of published/, cursor/ and candidate/.
# Without VT_BUILDS, optionally pass the pinned VT/Zig archive directory as argument two.
bash "$P/build.sh" "$W/slice"
bash "$P/run.sh" "$W/slice" "$GENTS" "$LLAMA_ARCHIVE" "$GGUF" "$W/evidence"
```

`build.sh` builds the decision owner with the existing workbench lockfile, the patched keeper lab, a private DefraDB.rs appliance and the Qt reference client. The runner verifies the standalone rc8 CLI, llama.cpp b13740 archive and Qwen2.5 0.5B Q4_K_M weights by digest. It creates a one-day test CA, deletes its signing key, and binds the clients to a loopback-only network namespace. Use **fresh** stage and evidence paths. The TLS gateway and native runtime share the test network. Never expose the local controller, private approval queue or serial control plane to a network. The display driver uses a test-only window title containing rendered state on a private X server.

### Read the one-workspace result

1. Compare the two records in `native.rows`. One seed turn is excluded. The controlled model calls have distinct request, tool call and question IDs, with one identical action digest. The first ends in policy denial with no file events. A real phone tap from the old review must be stale. Crossing the question or fingerprint between turns must also fail.
2. `journal` must contain decision, observation, decision, observation in order. The service reuses the signed Rust admission path, not the mobile note store. DefraDB.rs runs in a VM without a network interface, on one fresh 192 MiB ext4 disk. Each append is read back and its ordered prefix witnessed outside the VM. The lab holder of that witness stays up throughout.
3. The failpoint stops the waiting decision owner and the storage VM **after** the adapter sees file creation, **before** it returns the observation to the owner. Only the decision exists for that question. The phone keeps just its lookup ID across page reload. Require `owners` to show `ready → uncertain → verified` across the three storage boots, and the two `mobile` lookups to return `unknown → saved`. Reconciliation uses a fresh ATIF query plus file read, not a cached answer. The final receipt must match both stored document IDs. Reverse the journal or change session or keeper identity and the replacement owner refuses it.
4. Compare `mobile` fetch IDs and TLS channel numbers, not just raw POST counts. An interrupted request arrived twice in this run. Do not require transport retries on every engine. The extra arrival found the owner offline. An explicit repeated decision after restart returned unknown, with no additional native answer. A second reconciliation was blocked. Removing the enrolled certificate produced HTTP 403 on reload.
5. The desktop independently asks the original PTY to run `sha256sum leaf.txt && cat leaf.txt && echo`. Require a matching digest. Freeze the primary text before shrinking from 120 to 17 columns, replace the keeper admission process, compare the entire grid and retained copy, widen again, park the tab, replace Qt and recover. Compare shell PID, epoch and text; reject the old writer before requesting another. Neither the phone nor the GUI has a general command endpoint here.

The minutes-to-rebuild cost, the elapsed time inside this scripted journey and UI responsiveness are different quantities. Measurements in `events` exclude waiting to enter the adapter lock. This is a real integration proof with explicit test controls, not a concurrent production gateway. See [the next gates](../PLAN.md#next-integrated-proofs).

## Who can act?

[Illustrated study](desktop-ownership.html) · [Source and measurements](../lab/desktop/engineering/ownership/) · [Try the local phone exercise](desktop-ownership.html#field). Set `P=lab/desktop/engineering/ownership` from this checkout. Chapters contain complete environment and replay commands. Keep outputs outside the working tree. No personal data, personal agent sessions, or production machines.

### Native approval and receipt replay

- [Gents](desktop-ownership.html#gents) — `bash "$P/gents/run.sh" "$GENTS" "$LLAMA_ARCHIVE" "$GGUF" "$W" "$W/tools"` with the pinned inputs from the previous chapter. Use an executable private scratch directory and the staged Tcl/Tk and X11 dependencies in the recipe. Verify native questions, running and final calls, policy denials, the filesystem witness and actual content. An acknowledged decision is not the proof.
- [Concurrent writes](desktop-ownership.html#receipt) — build a **different** `IMAGE` from the note appliance. Run in a subshell: `(export IMAGE="$W/ledger-kit"; bash "$P/receipt/build.sh" "$IMAGE" && python3 -B "$P/receipt/trial.py" "$W/ledger-run")`. Keep `Q`, `GUEST_KERNEL` and `DEFRA_KIT` as above. The direct native races, paired cost, full-volume, admission, boundary and rollback cases each get private throwaway disks. Require OpenSSL 3 development headers and CLI. Never run the guest init on the host.

- [Terminal](desktop-ownership.html#terminal) — `bash "$P/terminal/run.sh" "$W/retained"` on a short executable path. The recorded run set `VT_BUILDS` to the parent of the three trusted prefixes from the preceding experiment. To rebuild, unset it and supply a directory of pinned archives as the second argument or allow the downloads. Check `history`, `quota`, `edges`, `matrix`, `native` and both `images/` captures. The code patches a disposable copy of the keeper only. Keep clipboard and AT-SPI checks on the runner’s private display and session bus.

### Mobile interruption tests

Use the [previous isolated kit](#after-a-restart). `IMAGE` points at the directory built by `resumption/receipt/build.sh`, `Q` at the staged QEMU prefix, `V` at the dedicated Android kit. Set `PHONE_PYTHON` and `PLAYWRIGHT_BROWSERS_PATH` as in the [joined workspace](#joined-workspace); install the three Playwright 1.66.1 engines in the lab cache. Do not expose these services publicly. The Android driver resets its test browser. Never point it at a personal device.

```bash
# In order on the same disposable Android-x86 guest, while its isolated ADB socket is ready:
bash "$P/phone/run.sh" android "$V/observed"
bash "$P/phone/run.sh" cadence "$V/cadence"
# Independent headless tests. No handset required:
bash "$P/phone/run.sh" browsers "$IMAGE/observed"
bash "$P/phone/run.sh" direct "$IMAGE/direct.json"
```

`android` captures the local draft, covered return, display off/on, refreshed permission, late response, relay outage, browser replacement and receipt. `cadence` times four additional sends across sleep. `browsers` tests six delayed replies, a withdrawn permission and a closed page on each engine. `direct` drives the physical-test operator from Chromium instead of using a phone. Inspect the events and independent counts. The first three use a private relay, the fourth uses a client certificate at the browser boundary. Linux WebKit is not an iPhone.

### Physical write test

**Not executed on physical hardware.** For a no-account first pass, open [the standalone field check](desktop-ownership.html#field), type disposable text and prepare observations. The exercise has no submit path. Next use an authorized lab handset with its own test identity and a private loopback tunnel, as in the [physical handset procedure](#physical-handset-procedure). The enrolled public certificate is `phone.pem`. Keep its private key on the handset. Use only synthetic notes. This operator has no relay, no host shell and no route to the project.

```bash
# W is private scratch. V is unused here; the shared Android helpers require a directory.
V="$W" PYTHONPATH="$GHOSTTY_PREFIX/lib/python3.14/site-packages" \
  python3 -B "$P/phone/handset.py" "$W" "$LAB_CERTS" "$W/observations.json"
```

Open the printed HTTPS origin using the trusted private transport. Type each command at the **host**. `grant` gives one 90-second offer. Refresh on the device, compose and review, then `withdraw` at the host. Try sending; keep the draft and verify `count` is zero. Repeat with `grant` and complete a normal send. Verify one record. `cut` grants another note and stops the receiving VM immediately after persistence, before acknowledgement. Refresh, review and send, then reopen the page. `boot` starts the same private disk read-only. Check the receipt, not a resend. Verify two records. `grant` again, review, `revoke`, try sending and confirm the count stays two. `quit` ends the trial and discards the private guest disk. Keep the log of commands’ outcomes and gateway events, not typed text. Remove the tunnel and disposable trust profile.

Repeat on physical iOS and Android across app switching, screen lock, memory pressure, keyboard and accessibility changes, battery saver and Wi-Fi/cellular handoff. Include a true loss of site data. An unresolved outcome requires checking the recipient, not recreating authorization. Record device/OS, local presentation, return time, energy, announcements and effect count separately. Do not combine these observations with emulator or host results.

## Publish the reports

From the Gentrix root, `python3 lab/desktop/publish.py` rebuilds the offline reports. Add `--notes ../notes` to also write standalone editions under `artifacts/gentrix/desktop/` in the Notes checkout. Each report goes in `evaluation/`, `interaction/` or `recovery/` as `gentrix-desktop-<topic>-<subject>.html`. The Notes editions use topic-specific page titles, headings and data download names. The local `research/desktop-*.html` files stay unchanged. Use `python3 lab/desktop/publish.py --check --notes ../notes` to compare both sets without writing. The publisher uses only the Python standard library. No web server or sibling assets are required to read any of these reports.
