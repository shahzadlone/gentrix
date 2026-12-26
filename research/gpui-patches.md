# What Herdr carries on top of GPUI

**Keep the stock Gentrix experiment. Borrow the failure cases first, not the fork.** The strongest reasons to change a backend are a reproducible wrong or duplicate terminal commit, broken cell geometry, a missing glyph or an incorrect native window transition. Screenshot plumbing, live icon replacement and private desktop blur solve different problems. None establishes accessible terminal review, browser composition, or safe handoff of a composing pane.

This is a **source comparison**, not a build, runtime result or estimate of how many fixes Gentrix needs. [Herdr desktop 0.1.21][app] aliases `gpui-pre` as `gpui` and enables production capture. Its [patch table][manifest] redirects **six** `gpui-pre` packages and **two** XIM packages to local paths. The [lockfile][lock] contains another 15 registry `gpui-pre-*` packages at 0.3.14, including the platform selector, not 15 more forks. The [Gentrix lab](../lab/desktop/gpui/Cargo.toml) uses distinct `gpui` and `gpui_platform` packages at **0.3.0**. Do not treat these version numbers as a linear upgrade, or a downstream change as evidence of a defect in our build. `gpui-kit`, QuickJS, Ghostty, Herdr's own terminal and its out-of-crate tests are outside these counts.

## How much actually changed?

Compared with the **published `.crate` archives**, not Zed main or the previous Herdr release. Package links download those exact inputs. Files = modified / added / omitted, upstream → Herdr. `src/` includes shaders, comments and inline tests. Deltas are Git line additions / deletions, not executable lines. IDs below are [Herdr ledger][ledger] entries, not commits, mutually independent fixes or file counts.

| Package · version | Ledger | Files in Herdr (unchanged) | M / A / D | All text + / − | `src/` files changed | `src/` + / − |
|---|---:|---:|---:|---:|---:|---:|
| [gpui-pre 0.3.14](https://static.crates.io/crates/gpui-pre/gpui-pre-0.3.14.crate) | 13 | 169 (154) | 15 / 0 / 0 | 892 / 60 | 14 | 890 / 60 |
| [gpui-pre-wgpu 0.3.14](https://static.crates.io/crates/gpui-pre-wgpu/gpui-pre-wgpu-0.3.14.crate) | 5 | 21 (9) | 5 / 7 / 0 | 1,832 / 127 | 5 | 1,652 / 127 |
| [gpui-pre-linux 0.3.14](https://static.crates.io/crates/gpui-pre-linux/gpui-pre-linux-0.3.14.crate) | 8 | 33 (23) | 9 / 1 / 0 | 294 / 57 | 9 | 286 / 56 |
| [gpui-pre-apple 0.3.14](https://static.crates.io/crates/gpui-pre-apple/gpui-pre-apple-0.3.14.crate) | 5 | 20 (15) | 5 / 0 / 0 | 342 / 184 | 4 | 338 / 182 |
| [gpui-pre-macos 0.3.14](https://static.crates.io/crates/gpui-pre-macos/gpui-pre-macos-0.3.14.crate) | 9 | 16 (10) | 6 / 0 / 0 | 772 / 317 | 5 | 768 / 306 |
| [gpui-pre-windows 0.3.14](https://static.crates.io/crates/gpui-pre-windows/gpui-pre-windows-0.3.14.crate) | 6 | 27 (16) | 11 / 0 / 0 | 760 / 14 | 9 | 756 / 14 |
| **GPUI only** | **46** | **286 (227)** | **51 / 8 / 0** | **4,892 / 759** | **46** | **4,690 / 745** |
| [zed-xim 0.4.0-zed](https://static.crates.io/crates/zed-xim/zed-xim-0.4.0-zed.crate) | 2 | 20 (17) | 2 / 1 / 5 | 166 / 1,162 | 3 | 166 / 14 |
| [xim-ctext 0.3.0](https://static.crates.io/crates/xim-ctext/xim-ctext-0.3.0.crate) | 1 | 6 (4) | 1 / 1 / 2 | 160 / 88 | 1 | 139 / 57 |
| **All eight** | **49** | **312 (248)** | **54 / 10 / 7** | **5,218 / 2,009** | **50** | **4,995 / 816** |

* **309 upstream files → 312 bundled.** 248 are byte-identical. Of 71 differing paths only three are new under `src/`: [COLRv1 renderer][colr] (1,015 lines, including a [test module][colr-tests]), [X11 loader][xkb] (96) and [property tests][property] (102). The other 47 source files existed upstream. Rust-only `src/` is +4,969/−816; the additional 26 lines are [HLSL][shader]. Counting `src/` plus six changed Cargo manifests and Windows `build.rs` gives **57 files, +5,032/−830**.
* **Packaging changes the story.** The three added test fonts total 13,680 bytes, not lines. The accompanying fixture guide, generator and font license add 165 lines. XIM drops 1,179 lines of package lockfiles, VCS metadata, CI and editor settings, **not** decoder logic. `xim-ctext` adds 21 lines of MIT license text identical to `zed-xim`'s. Actual XIM source: **+305/−71**.
* **A backport is not original implementation.** Apple's `display_link.rs` is +301/−55 against the crate but **+5/−0** against [Zed's merged file][zed-link]: a provenance comment and `is_active()` with spacing. This does not make the rest of Herdr's frame scheduling identical to Zed. The [upgrade notes][dropped] also record removed work; do not charge this tree for the old Taffy patch, M1, M6 as a second implementation, or Win6.

## Patch decisions

Each row groups changes that would need reviewing together. **Probe** means make the failure an acceptance case against stock first; **host** means keep policy out of the toolkit; **skip** means no standing fork for this purpose. Decisions are for Gentrix, not claims about Herdr's measured results.

### Shared contracts and rendering · Apache-2.0

| Ledger IDs | What differs in the pinned sources | Gentrix decision and maintenance cost |
|---|---|---|
| G1 W1 L2 A1 M3 Win2 | Production `render-to-image` instead of requiring test support. Reject [missing or stale size/scale][size]; [settle up to two passes][settle] of callbacks and dirty draws, re-arm presentation. Linux X11/Wayland forward to [WGPU offscreen replay][capture] with scene/device checks and shared readback. [Metal][metal] already had offscreen rendering; add feature gating and a GPU completion check. macOS and [DirectX][dxcap] expose existing paths. | **Skip** a production API for lab screenshots. Six coupled crates. If explicit export is required, test resize, scale, lost devices and capture during draw. An RGBA replay is not proof of compositor presentation or external guest pixels. |
| G9 W5 A3 Win5 | Expose unscaled metrics, cache OpenType tables supplied by Cosmic Text, font-kit and DirectWrite; [move shaped clusters to explicit x positions][cells] and set line width without changing normal UI shaping. | **Probe first.** Compare cell edges, cursor and selection after fallback, ligatures, combining marks, wide text and fractional scale. Prefer a terminal-only layout adapter; request a narrow upstream hook if it cannot preserve cluster offsets. |
| G10 W3 | Foreground-aware glyph parameters, [per-window tile retirement][tiles] and a [bounded COLRv1 painter][colr] using skrifa and tiny-skia. [Cosmic Text][fallback] permits emoji fallback faces, repairs empty clusters and reshapes the line. | **Probe** foreground changes, blank emoji, over-budget fonts and cache lifetime. Avoid owning a second color-font renderer by default: the WGPU crate alone accounts for 1,652 source additions, including tests. Prefer maintained font-stack support. |
| W4 Win4 | [Guard matching zero-width/height alpha bitmap strikes][bitmap] before Swash; [DirectWrite glyph index zero means missing][notdef], not a usable glyph. | **Probe**, then propose focused upstream fixes if reproducible. Keep separate from the large color-rendering patch; each can be represented by a small font regression. |
| G3 | Image identity and shared loads, per-window tile retirement and clipping; GIF/WebP first frame first, [remaining frames decoded together on demand][animation]. [Evict idle animations and cap idle stills][lru] at 128 items / 128 MiB, not a global memory ceiling. | **Host** bounded preview lifetimes and measure active/hidden panes before changing app, asset and window internals. Do not transfer the numeric budget to terminals or browsers. |
| G4 W2 A2 Win3 | [Remove SVG tiles by path prefix][svg] at every cached size, refresh the window, implement the atlas operation on all three renderers. | **Host** versioned icon resources or reload a theme. Skip a cross-backend trait change without live-edit demand. |
| G5 G12 | `Div::on_paint` reports bounds; [mouse observation][observe] between capture and bubble preserves propagation. [Mark a cached view dirty during prepaint][prepaint] for the same draw. | **Host** pane geometry and explicit invalidation first. Probe stale overlays during drag. These depend on frame ordering and cached paint replay. |
| G6 G7 G13 | [Explicit focus yield][yield] distinguished from losing a mounted control; file drops switch to mouse modality; [press suppresses hover labels until exit][tooltip]. | **Host** focus restoration, drop targeting and dismissal. A focus-loss flag does not identify the originating writer, handle IME cancellation or authorize a drop. |
| G11 | [Explicit OS plus dummy mapper][mapper] preserves unmapped Windows bindings; mapper substitution for tests. | **Skip** Herdr keymap compatibility. Test layout changes and shortcut replay against Gentrix bindings. |

### Linux and X11 input · GPUI Apache-2.0, XIM MIT

| Ledger IDs | Actual change | Gentrix decision and maintenance cost |
|---|---|---|
| L1 | [Wayland unmaximize][tile] restores saved size only when the compositor supplied none. | **Probe** maximize → half tile → restore at different scales; upstream the narrow configure fix if required. |
| L3 | [Wayland][wl-compose] and [X11][x-compose] suppress a composing dead-key press and deliver composed text via IME instead of a second physical key path. Wayland also clears repeat state. | **Probe first** in normal and Kitty keyboard modes. Assert exact PTY bytes, cancellation, no stray accent and no fallback key on focus change. Two backend paths, not one generic key filter. |
| L6 | [Reuse one connected XIM context][ic], change its client/focus window, unset focus on loss, [defer focus until creation completes][ic-create]. | **Probe first** with two windows and two panes. Native window focus is not pane ownership. Separately enforce the [Gentrix composition handoff](desktop.md) at the writer boundary. |
| X1 XC1 | [Client reset, commit and preedit][decode] no longer `expect` a decode; warn and fall back to lossy UTF-8. [Decoder][ctext] starts ASCII/Latin-1, handles designated legacy sets, UTF-8 spans and CJK switches; unsupported sequences can still error. | **Probe** malformed, mixed and truncated input. Prefer an upstream decoder fix; lossy output is not exact input. Do not silently pass replacement or escape bytes to a different terminal. |
| X2 | [Read X11 properties][read-prop] in 32-bit units rounded up from byte length. If more remains, [read through the end and prepend the tail][restore] so queued fcitx4 messages survive. | **Probe** back-to-back messages, concurrent append and ordering. Keep protocol tests with the XIM dependency; no reason to fork the renderer for this. |
| L5 L8 | [Bind first Wayland seat][seat], ignore later seats. [Read regular clipboard][primary] when the primary-selection protocol is absent. | **Skip** as general policies. First-seat pinning is not multi-seat support; silently changing paste sources risks wrong content. Test device changes and disclose unavailable primary selection. |
| L4 L7 | [Block for initial portal theme][portal] with a 250 ms deadline and light fallback. [Load `libxkbcommon-x11.so.0` dynamically][xkb] on the X11 path rather than link it for Wayland too. | **Host** a cached first theme rather than add the wait to startup. **Probe** packaging on Wayland-only systems; prefer upstream feature separation to maintaining unsafe symbol loading. X11 still needs the library. |

### Apple and Windows · Apache-2.0

| Ledger IDs | Actual change | Gentrix decision and maintenance cost |
|---|---|---|
| G8 M4 | macOS tracks unshifted key and physical Option side (side excluded from binding equality/hash); [side/layout-selectable Alt][option], Caps Lock, printable Fn combinations, shifted punctuation, unresolved dead keys and posted text. [Distinguish IME sources from layouts][ime], bypass AppKit composition for selected Alt shortcuts. | **Probe** native text vs terminal Alt, non-US layouts, Telex, key equivalents and source switches. Keep Alt preference in the host. Changes span public event identity and AppKit dispatch. |
| G2 M5 M8 | Non-activating `Prohibited` application policy and [early native policy selection][policy] for CLI checks. Replace three `map_or_default` uses for Rust 1.95 compatibility. | **Skip** a GUI dependency for keeper/CLI checks. Resolve compiler compatibility through the chosen toolchain, not a permanent platform fork. |
| M2 | [Legacy CVDisplayLink][park] parks after three idle ticks without a wake, restarts from the main queue on macOS ≤13. | **Probe** only for supported older systems. Check missed first frame after sleep as well as idle wakeups. |
| A4 M10 A5 M11 | On macOS 14+, replace CAMetalDisplayLink with [view-owned CADisplayLink][queue] from [Zed #67486][zed-pr]. Coalesce main-queue work, [check activity and allow early post-key draw][tick]. | **Prefer upstream** over a local backport. Probe redraw starvation, input latency, display changes and idle CPU on hardware; upgrades must keep renderer and window scheduling in sync. |
| M7 M9 | `Selection` material below macOS 26. On 26+ the [window path][blur] calls private `CGSSetWindowBackgroundBlurRadius` (50 or 0), removing the blur view. | **Skip.** A cosmetic effect does not justify private-API compatibility and distribution risk. Use a supported material or opaque background. |
| Win1 | [UI-thread dead-key tracking][dead] spans windows. Prefer native character messages for eligible completions; distinguish native dispatch from replayed shortcut prefixes. | **Probe first** across windows, prefix replay, focus transfer and layout changes. Require one committed character at the intended writer, not just a correct preview. |
| Win7 | [Split ordered quad runs][quads] by solid fill, zero border and zero radii. [Small HLSL path][shader] preserves depth/clipping and culls rectangles already handled by the opaque pass; includes build and pixel-comparison code. | **Defer** until WARP profiling identifies this bottleneck. Shader, build, scene batching and depth semantics must evolve together; compare pixels as well as CPU. |

## Carry and redistribution policy

Keep a failing case, upstream link, platform owner, exact base checksum and removal condition per accepted change. Replay the smallest necessary change on a clean package; retire it when the case passes unmodified. The [ledger's replay rule][ledger] is a useful convention, not proof of a particular commit sequence. Review app features, manifests and tests together; copying a single backend file cannot supply a changed core trait.

* All six archives declare [Apache-2.0][apache], as does [Herdr's workspace][manifest]. The backport's [Apple][a-license] and [macOS][m-license] manifests also specify Apache-2.0 at the merge. Retain applicable attribution and notices, include the license, mark modified files and carry relevant NOTICE content if present. This is not a grant for arbitrary Zed or Herdr assets.
* Both XIM manifests declare MIT. Preserve the [Riey copyright and permission text][mit] for both. Record provenance of downstream edits separately. Re-evaluate added dependencies and the actual release graph, following the [release notice practice][notices].
* [Fixture provenance][fixtures]: 11,136-byte Noto Color Emoji subset under SIL OFL 1.1; two synthetic fonts under Apache-2.0. Keep the relevant licenses with redistributed fixtures and review OFL naming conditions before modifying fonts. Test data is not evidence of a shipping font dependency.

## Reproduce the comparison

Bash, curl, jq, GNU tar, sha256sum, Git (observed 2.56.1) and awk. No Cargo resolution, build, native trial or test execution. All eight downloaded archives matched the corresponding sparse-index SHA-256. The public app archive's eight directories matched the inspected snapshot. Counts were cross-checked by comparing relative filenames and bytes, including dotfiles. No normalization of manifests, lockfiles or generated files. The Git binary markers count as files but contribute zero lines.

```bash
set -euo pipefail
work=$(mktemp -d); cd "$work"
rev=4e6c8b3b3a146925aeae9069d4c06d328c2c44a1
mkdir app base
curl -fsSL "https://codeload.github.com/herdrdev/herdr-app/tar.gz/$rev" -o app.tgz
tar -xzf app.tgz -C app --strip-components=1
for k in gpui-pre{,-wgpu,-linux,-apple,-macos,-windows} zed-xim xim-ctext; do
  case $k in zed-xim) v=0.4.0-zed;; xim-ctext) v=0.3.0;; *) v=0.3.14;; esac
  f=$k-$v.crate
  curl -fsSL "https://static.crates.io/crates/$k/$f" -o "$f"
  sum=$(curl -fsSL "https://index.crates.io/${k:0:2}/${k:2:2}/$k" |
        jq -r --arg v "$v" 'select(.vers==$v).cksum')
  echo "$sum  $f" | sha256sum -c -
  b=base/$k; t=app/vendor/$k; mkdir "$b"
  tar -xzf "$f" -C "$b" --strip-components=1
  diffcmd=(git diff --no-index --no-ext-diff --no-renames --diff-algorithm=myers)
  "${diffcmd[@]}" --numstat "$b" "$t" > "$k.stat" || test $? = 1
  "${diffcmd[@]}" "$b" "$t" > "$k.diff" || test $? = 1
  # package, bundled files, modified, added, omitted, all +/-, src files, src +/-
  printf '%s %s ' "$k" "$(find "$t" -type f | wc -l)"
  awk -F '\t' '{p+=$1; q+=$2; if ($3 ~ /dev\/null =>/) a++;
    else if ($3 ~ /=> .*dev\/null/) d++; else m++;
    if ($3 ~ /\/src\//) {s++; x+=$1; y+=$2}}
    END {print m,a+0,d+0,p,q,s,x,y}' "$k.stat"
done
# Independent backport comparison, not part of the crate totals:
z=da3a2740330a76c4c5985a4e34186962b5486db4
curl -fsSL "https://raw.githubusercontent.com/zed-industries/zed/$z/crates/gpui_apple/src/display_link.rs" -o apple.rs
git diff --no-index --numstat apple.rs app/vendor/gpui-pre-apple/src/display_link.rs || test $? = 1
```

[app]: https://github.com/herdrdev/herdr-app/tree/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1
[manifest]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/Cargo.toml#L5-L93
[lock]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/Cargo.lock#L2963-L3260
[ledger]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/PATCHES.md#L5-L165
[dropped]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/PATCHES.md#L230-L241
[colr]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-wgpu/src/colr.rs#L21-L136
[colr-tests]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-wgpu/src/colr.rs#L611-L981
[xkb]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/x11/xkb.rs#L13-L96
[property]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/zed-xim/src/x11rb/property_tests.rs
[shader]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-windows/src/shaders.hlsl#L873-L898
[zed-link]: https://github.com/zed-industries/zed/blob/da3a2740330a76c4c5985a4e34186962b5486db4/crates/gpui_apple/src/display_link.rs
[zed-pr]: https://github.com/zed-industries/zed/pull/67486
[size]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/window.rs#L3301-L3318
[settle]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/window.rs#L8355-L8415
[capture]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-wgpu/src/wgpu_renderer.rs#L1096-L1144
[metal]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-apple/src/metal_renderer.rs#L564-L649
[dxcap]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-windows/src/directx_renderer.rs#L467-L485
[cells]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/text_system/line.rs#L53-L71
[tiles]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/window.rs#L4028-L4053
[fallback]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-wgpu/src/cosmic_text_system.rs#L1096-L1150
[bitmap]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-wgpu/src/cosmic_text_system.rs#L640-L663
[notdef]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-windows/src/direct_write.rs#L841-L849
[animation]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/assets.rs#L109-L153
[lru]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/app.rs#L3273-L3325
[svg]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/platform.rs#L1978-L1989
[observe]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/window.rs#L6706-L6712
[prepaint]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/window.rs#L2765-L2769
[yield]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/window.rs#L2793-L2838
[tooltip]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/elements/div.rs#L3882-L3908
[mapper]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/src/keymap/binding.rs#L50-L70
[tile]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/wayland/window.rs#L1133-L1140
[wl-compose]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/wayland/client.rs#L2168-L2248
[x-compose]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/x11/client.rs#L1181-L1229
[ic]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/x11/client.rs#L815-L857
[ic-create]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/x11/xim_handler.rs#L62-L78
[decode]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/zed-xim/src/client.rs#L52-L71
[ctext]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/xim-ctext/src/lib.rs#L90-L176
[read-prop]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/zed-xim/src/x11rb.rs#L585-L598
[restore]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/zed-xim/src/x11rb.rs#L693-L716
[seat]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/wayland/client.rs#L1011-L1020
[primary]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/wayland/client.rs#L1488-L1496
[portal]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-linux/src/linux/xdg_desktop_portal.rs#L14-L37
[option]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-macos/src/events.rs#L31-L89
[ime]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-macos/src/window.rs#L2954-L3026
[policy]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-macos/src/platform.rs#L549-L557
[park]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-macos/src/window.rs#L3715-L3747
[queue]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-macos/src/window.rs#L1155-L1203
[tick]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-macos/src/window.rs#L3749-L3786
[blur]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-macos/src/window.rs#L1987-L2010
[dead]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-windows/src/keyboard.rs#L20-L116
[quads]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-windows/src/directx_renderer.rs#L1709-L1766
[apache]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre/LICENSE-APACHE
[a-license]: https://github.com/zed-industries/zed/blob/da3a2740330a76c4c5985a4e34186962b5486db4/crates/gpui_apple/Cargo.toml#L6
[m-license]: https://github.com/zed-industries/zed/blob/da3a2740330a76c4c5985a4e34186962b5486db4/crates/gpui_macos/Cargo.toml#L6
[mit]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/xim-ctext/LICENSE
[notices]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/licenses/README.md
[fixtures]: https://github.com/herdrdev/herdr-app/blob/4e6c8b3b3a146925aeae9069d4c06d328c2c44a1/vendor/gpui-pre-wgpu/test-assets/README.md
