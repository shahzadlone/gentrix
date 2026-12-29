# Gents in Gentrix · regression contract

[Implementation order](../design/build.md) · [Navigation and workspace cases](gents-navigation.md) · [Typed panes](../design/gui-panes.md) · [Earlier bridge investigation](integrations.md) · [Gentrix acceptance matrix](../PLAN.md#acceptance-matrix)

**Decision:** port the behavior and the failing sequences, not a second application shell. A Gents terminal remains a real CLI. A structured **Work** pane is a view of one verified Gents session, not a PTY scraper, another execution loop or an unrestricted WebView. It can sit beside the CLI, a file and another agent. If the installed adapter cannot prove they point at the same session, never bind them by directory, title or “latest”.

## Evidence boundary

Source and tests read at [gents-ai/gents `03923865`](https://github.com/gents-ai/gents/tree/03923865d891f569014347dfc4dc7737df2b1c73). The [workspace manifest][manifest] says rc8, but this is **not** the [published rc8 pin](integrations.md#what-to-pin-together). These are upstream design observations and **future Gentrix acceptance tests**, not results of running that source. The [Gentrix conversation trial](desktop-campaign.html#conversation) demonstrated completed-turn readback, typed sends and a replacement editor, not streaming, native approval parity or all cases below. [Dispatch](desktop-campaign.html#dispatch) used an external scheduler and a constrained model.

- **Reuse through a supported interface:** Gents owns session and physical request identities, native ordering, authored context, delivery, decisions, billing and execution evidence. Prefer the installed host’s negotiated commands. Never open the application's private store to make a production assertion. A test run maintained by Gents can independently verify canonical rows; Gentrix must use a supported observation or display “unknown”.
- **Reimplement in the owner:** the Rust adapter owns typed mapping, admission, bounded reads and invalidation. Gentrix owns the placement, per-view reading position, compose buffer, grants and gestures. The [desktop chat package][chat] expects several distinct grants. It is a useful reference for a reviewed guest, not a reason to load React or an account at shell startup. A read-only preview cannot inherit the package’s write surface.
- **Do not confuse terminals:** [Gents’ output viewer][log] lazily loads xterm with stdin disabled, semantic colors and a reading offset. Use this pattern for an immutable command result. Only a real keeper terminal can take keystrokes, resize the PTY or answer terminal queries. Even an OSC 8 link in a read-only log is an untrusted navigation request.
- **Before porting code:** record the source SHA, paths, license and notices, changed behavior and the regression proving the need. The [top-level license][license] is Apache-2.0; inspect package and third-party terms independently. Prefer an upstream fix plus a versioned capability over a permanent fork. No upstream implementation, artwork or test fixtures are vendored here.

## How to reproduce the hard failures

Run the same scenarios first on an ordered event trace with explicit barriers, then on the packaged adapter with a disposable client home, known content and local inference. Capture the request and recipient counts, immutable IDs, visibility and grant revisions, focused control, rendered/accessible row identities and effect witness. Stop the event at the named boundary rather than sleeping until an expected UI appears. Test every intermediate frame where a late update could disclose data. Preserve user input **locally**, not in telemetry. A missing backend capability disables that action and records a gap, not a successful integration.

Use two hosts named differently but advertising the **same** session suffix and file names; one has two installations. Open two windows, the original pane, an independent Focus reader and a phone-sized reader. Give only one view input. Use a backwards selection in a multiline draft with a combining mark, a wide glyph, a chip and two same-named attachments with different bytes. Repeat with a long response, a held request and a newer request that replaces it. Test both a live and a disconnected recipient. Scale down to the smallest failing trace before changing the adapter.

### Session binding and editing

| ID · PLAN cases | What upstream protects | Gentrix replay and required result |
|---|---|---|
| GS01 · P01 P13 | [Protocol v8, 8 MiB limit][proto] and [partially read frames][frame] | Split the 4-byte length and body, interrupt the read three times, then deliver another frame. Decode exactly once and in order. Test the negotiated limit and one byte over. Reject oversize before allocation and incompatible versions before effects. On connection loss discard partial bytes and rebuild authorized subscriptions; do not continue decoding on a new connection. |
| GS02 · A08 R12 P12 | [Destination checks][send] and [remote-first sends][dest] | Choose a remote, let local sort first, switch away and back or remove the route before submission. Neither a captured callback nor a delayed attachment can send locally. Revalidate the displayed generation, not just equal names. Restore the source draft and show repair. |
| GS03 · A04 A05 P12 | [First-send adoption][send] | Begin in a new-session composer with an inspector. One response creates its session after the editor unmounts. Adopt its inspector and draft route exactly once if still current. Repeat after choosing another tab: the new session appears in the background, never steals focus or the other tab’s inspector. |
| GS04 · A04 A19 W16 | [Origin-only clearing][handover] and [admission tests][draft] | Send revision 7, edit to 8, then type the same text again at 9 before the ack. Do not clear 9 by value equality. Retire only the accepted revision and captured attachment IDs. Late confirmation after a client replacement cannot erase the new client’s history. |
| GS05 · A04 T09 R19 | [IME fix][imefix] and [test][ime] | Compose 日本 in a question. Include WebKit’s final 229 event, Qt preedit/commit, candidate Enter and modified Escape. Only a fresh deliberate activation answers. Switch Focus halfway: finish or explicitly cancel in the original editor; never target the next pane. |
| GS06 · A03 A19 T15 | [Press binding][press] and [turn state][turn] | Hold Stop, change the active turn or let the button become Send, then release. Repeat with Space, held Enter, pointer cancellation and a recycled row. No old action and no new action. A fresh keyboard, pointer or accessible activation works once. Do not deduplicate ordinary letters. |
| GS07 · A04 A17 A21 | [Send admission][gestures] | Paste a goal while busy, toggle Queue versus Steer, stop with queued messages and a local draft. Label which work remains. Keep Stop reachable; never promote a goal to ordinary chat or steer into a stopping turn. No implicit rebinding to another agent. |
| GS08 · A03 A04 A19 | [Optimistic state across windows][optimistic] | Let the send time out, accept it late, then fail the refresh in another view. Show one request, distinguish retained versus accepted versus ran, and remove only the obsolete error. No second Enter from a cleared editor; another window cannot discard an unresolved send. |

### Queue, approvals and delegation

| ID · PLAN cases | What upstream protects | Gentrix replay and required result |
|---|---|---|
| GS09 · A17 A19 | [Native queue order][queue] and [expected document IDs][queuewire] | Show overlapping pages and identical input strings. Reorder one editable contiguous group while the recipient consumes its first entry. Refuse the stale vector, refresh and preserve the edit. Never modify the new row at an old index. Do not cross foreign groups or skip predecessors. |
| GS10 · A04 W16 W18 | [Editing queued attachments][queued] | Edit one queued message beside an unrelated ordinary draft. Retain its original captured context until explicitly removed. Unavailable retained bytes block saving, not editing or explicit removal. Remove the last attachment without needing to read it. Reject an empty replacement. |
| GS11 · A17 A19 A21 | [Claimed turn only][steertest] and [native supersession check][steer] | Promote a queued input. Preserve its capture; distinguish the edit operation, promoted request and actual active request. Reconcile the queue → promoted → active chain, show the message once and account once. Late success must never steer the next turn. If the provider cannot enforce an expected turn, withhold Steer. |
| GS12 · A19 A20 | [Interrupt feedback][turn] and [physical request tests][physical] | A background request becomes active while a viewer shows its predecessor. Stop only the displayed, confirmed physical owner. A stale running snapshot cannot reopen a terminal state. Pending messages stay visible. Verify actual release before returning the permit, independently of the user-facing stop receipt. |
| GS13 · A03 A16 A20 | [Mailbox recovery][mail] | Post one of two questions in the same session. Disconnect, dismiss its card, change the answer options and replace the active composer. Never unlock the replacement from the first callback. Preserve the original caller, question revision, choice and operation. Check outcome first; permit deliberate retry only on proven non-delivery and a matching active question. |
| GS14 · A05 A08 A11 | [Canonical delivery and fork checks][fork] | Cut after a fork is accepted but before navigation. Resolve the exact child, parent and before-message boundary; require one authored child request. Neither copying the visible transcript nor reopening the original constitutes a fork. The parent remains in place. |
| GS15 · A06 A10 A18 A22 | [Authored versus internal inputs][origin] | Give a peer and a delegate the same display name. Interleave two tool results, a wake event, a hidden input and a late report. Use canonical origin to link each to its real session and attempt. Collapse routine activity without losing inspection. Never interpret a routing line as user text or a budget stop as success. |

### Reader, transport and rendering

| ID · PLAN cases | What upstream protects | Gentrix replay and required result |
|---|---|---|
| GS16 · P01 R07 R10 | [Read withdrawal][withdraw] and [two-view switch](https://github.com/gents-ai/gents/commit/5cad00d13f20162307deea220a9188c65dcd5532) | Delay refresh, page and preview, withdraw access, then regrant the same session. Remove visible history, hover preview, search hits and accessible descendants at withdrawal. No stale frame even after regrant. New grant starts from a new authorized snapshot. A different grant’s reads continue. |
| GS17 · A08 R07 P12 | [Held pages][held] and [node-qualified merges][timeline] | Distinguish temporary unavailability (label last authorized state), successful empty page, explicit refusal (purge), and missing page. Race an older read with a jump to a different node with the same session ID. Do not concatenate across nodes, settle the wrong jump or issue duplicate requests for one page. |
| GS18 · A05 T04 P01 | [Patch validation][delta] and [empty-patch fix][deltatest] | Deliver an invalid empty change, stale cursor, changed tool provenance, multibyte append and a valid clear. Keep the last authorized projection until validated, otherwise request a bounded snapshot. Apply no subset of a bad patch. Invalidate immediately on withdrawal. UTF-8 byte counts are not UTF-16 offsets. |
| GS19 · A05 A19 P01 | [Stream continuity][stream] and [one drawn message][once] | Cut mid-word. Overlap optimistic, streamed and saved rows, then replace the renderer. One authored row, no text regression on append-only continuation, no duplicated animation. Honor an explicit authorized correction or redaction even if it shortens content. |
| GS20 · T04 T05 R18 | [Paced reads][pace] and [client observation][listener] | Hold a read, flood updates, hide the window, change pairing, return with listener registration delayed. One bounded catch-up per dirty scope, no idle polling storm or per-token sidebar rebuild. Registration failure must not indefinitely freeze the selected session. Never stop keeper output or attention tracking just because the editor is hidden. |
| GS21 · T04 A09 P12 | [Anchor and follow][follow], [older pages][older] | Scroll up, expand a row above the eye, prepend older data during a wheel sequence and stream below. Hold item ID and intra-row offset, not a percentage. Do not undo a wheel in flight. Jump to a specific compaction outside the loaded page, then Back to the old anchor. Explicit Latest resumes following. |
| GS22 · R18 R19 T15 | [Scroll attribution][attribution] and [touch cases][touch] | Hold one finger, lift a second over another target, fling, change viewport, let the browser clamp, return exactly to the foot. No snap-back or automatic scroll during momentum; sub-slop jitter does not unpin. Repeat on physical devices and with reduced motion. Synthetic events alone cannot certify this. |
| GS23 · T04 A05 P13 | [Window coverage][window] and [cost controls][cost] | Triple loaded history, jump far, resize fonts, stream and run Find. Instrument visible gaps, rows measured, text shaping, layout writes and actual frame time separately. Bound work by viewport plus overscan, not history. Check intermediate paints, not merely the final row. Drive wheel and observation sequentially, not a reentrant input callback. |
| GS24 · T03 T09 A15 | [Dock layout][dock] | Drag a divider in twelve increments while output streams. Show live local geometry and mini maps. For an expensive transcript or PTY use a lightweight preview and one final commit, not twelve full reflows. Escape, screen loss or permission change before release commits nothing. A non-size-owner emits zero PTY resizes. |
| GS25 · T04 P10 R02 | [Read-only terminal links][links] | Expose identical links through styled terminal output, detected text and the activity viewer. Same allowed destinations and context menu; no automatic navigation, input, guest activation or grant. Preserve per-view search and position when the log is reopened. |

## Transfer the lesson, not the constant

The [upstream cost spec][cost] limits rendered rows to 40 in a particular fixture, counts geometry reads and checks zero scroll-position writes during manual scroll. The [window spec][window] watches more than 100 samples after loading over 200 rows and rejects gaps over two pixels. Those are browser test conditions, not Qt budgets. In Gentrix, run short, 3× and 10× histories at the same viewport, compare paint regions, accessible-range materialization, anchor displacement and command latency. Fail any missing visible row or unexpected scroll reversal. Use the [peer protocol](peer-benchmarks.md) for comparative timings. [The WebKit fix](https://github.com/gents-ai/gents/commit/15a28a5e) was a **test driver** deadlock, not evidence of a broken application renderer.

Keep the regression when its original framework disappears. In particular, run GS05–06 in shell controls before embedding a provider, GS16–20 before enabling remote previews, GS21–24 in Files, Changes, logs and chat, and GS09–15 before offering a corresponding action to an agent. Re-run the bridge and recipient cases on any change to the command manifest, account binding or session schema even when the version string has not moved.

[manifest]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/Cargo.toml#L85-L87
[license]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/LICENSE
[chat]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/packages/gents-desktop-chat/README.md
[log]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/terminal.ts#L1-L80
[proto]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/crates/gents-desktop-bridge/src/host/protocol.rs#L13-L19
[frame]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/crates/gents-desktop-bridge/src/host/framing.rs#L200-L241
[send]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/session/useComposerSend.ts#L36-L88
[dest]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/composer-destination.test.tsx#L34-L122
[handover]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/session/useComposerSend.ts#L109-L144
[draft]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-composer-admission.test.tsx#L159-L338
[imefix]: https://github.com/gents-ai/gents/commit/0928bb97c6a22cd810f629cadb71b9fe699feada
[ime]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/question-panel.test.tsx#L126-L145
[press]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/session/useComposerPress.ts#L12-L64
[turn]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/hooks/turnControl.ts#L7-L105
[gestures]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-composer-admission.test.tsx#L735-L882
[optimistic]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/chat-optimistic-send.test.ts#L60-L155
[queue]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/pending-queue.test.ts#L40-L218
[queuewire]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/crates/gents-desktop-bridge/src/types/requests.rs#L735-L759
[queued]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/composer-queued-edit.test.tsx#L19-L258
[steertest]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-composer-admission.test.tsx#L1135-L1223
[steer]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/crates/gents-client-host/tests/support/live_steering.rs#L29-L84
[physical]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-composer-admission.test.tsx#L1195-L1368
[mail]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/mailbox-delivery-recovery.test.tsx#L95-L289
[fork]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/crates/gents-client-host/tests/support/live_delivery.rs#L19-L91
[origin]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-composer-admission.test.tsx#L1431-L1966
[withdraw]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-read-withdrawal.test.ts#L112-L193
[held]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/held-transcript-rows.test.tsx#L33-L180
[timeline]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/packages/gents-desktop-client/src/sessionTimeline.ts#L214-L258
[delta]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/packages/gents-desktop-client/src/sessionLiveDelta.ts#L15-L105
[deltatest]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/packages/gents-desktop-client/src/sessionLiveDelta.test.ts#L163-L204
[stream]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/stream-text-resumes.test.tsx#L23-L134
[pace]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-read-pacing.test.tsx#L114-L264
[listener]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/client-observation.test.tsx#L829-L1014
[follow]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/transcript-follow.spec.ts#L71-L230
[once]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/transcript-follow.spec.ts#L402-L457
[older]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/transcript-older-pages.spec.ts#L80-L145
[attribution]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/scrollAttribution.ts#L16-L32
[touch]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/transcript-touch.spec.ts#L127-L524
[window]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/transcript-window.spec.ts#L58-L110
[cost]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/transcript-scroll-cost.spec.ts#L271-L361
[dock]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/transcript-dock.spec.ts#L38-L87
[links]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/terminal-links.test.ts#L37
