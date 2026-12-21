# Multiplexers · who keeps the terminal alive?

**Give each live terminal one owner, not one owner per screen.** Keep the child, PTY, parser, answer queue and authoritative geometry together on the execution host. Let desktop, TUI and CLI disappear independently. A viewer can miss a paint; a parser cannot miss a byte. A view can be rebuilt; an uncertain write must not be retried just because the view was rebuilt.

Read against the [runtime contract](../design/architecture.md), [Focus handoff](../design/architecture.md#focus-control), [master requirements](../FEATURES.md) and [acceptance plan](../PLAN.md). Static inspection, 21 December 2026. Links pin public source trees, **not** a statement that a packaged release has these paths. Manual references are marked. No runtime, performance or platform results. **[INFERENCE]** Gentrix choices and failure predictions are deductions from these traces, not observed upstream failures. This is a runtime comparison, not a VT library recommendation.

| Source and root terms | What a returning client actually gets | Most useful boundary for Gentrix |
|---|---|---|
| [tmux `e7ca7fb161`][t1] · [ISC text][t2] | Another client of a live server; a window may have several session links. A retained dead pane can later host a different child. | Link before unlink; never address a write by layout position or pane ID alone. |
| [Zellij `d4dbd0aa3d`][z1] · [MIT][z2] | Live session attachment, a watcher following a client, a mirror of one pane, **or** a newly started server using serialized layout. | Treat these as different operations with different rights and failure states. |
| [WezTerm `d3ea91de7c`][w1] · [MIT; bundled font terms separate][w2] | A local mux, a direct SSH PTY, or proxies for panes held by another mux. Those are different failure domains even under one GUI. | Use a common pane interface without hiding who owns the process. |
| [shpool `7fcee3d0ba`][s1] · [Apache-2.0][s2] | Exclusive attachment to a daemon-held shell with optional display restoration. Included as the simpler alternative to a full mux. | Retaining a master descriptor is easier than supporting detached terminal conversations. |

Terms above describe the cited files, not clearance of dependencies, assets or a combined distribution. Prefer protocol interoperability and independently specified fixtures. Check the exact shipped dependency and notice set before importing code.

## tmux · a shared window is more than a shared process

**One read, several consumers.** `spawn_pane` [forks the PTY][t3] and [arms the pane][t4]. `window_pane_set_event` sets nonblocking I/O and initializes the parser. Its [read callback][t5] queues pipe data and control-client output, calls `input_parse_pane`, then disables further reads until buffer accounting runs. [Parsing updates the base screen][t6] even with a pane mode covering it. The control stream is not the result of reading the screen back.

**Death has two inputs.** A PTY error sets `PANE_EXITED`; [the child wait path][t7] records status and `PANE_STATUSREADY`. [Destruction readiness][t8] also checks pipe backlog, readable bytes and status for waiting commands or editors. [Closing the descriptor][t9] is distinct from applying `remain-on-exit`. [Respawn][t10] can [reuse the pane while resetting parser, offsets and pending output][t11]. A late `wait` in Gentrix must resolve the old attempt even if a new shell occupies its slot. Report child status, output drained through which cursor, and retention separately (T06, F02).

**Attach and move.** The [manual’s SSH disconnect example][t12] assumes a surviving session; [session destruction][t13] and [server exit][t14] have separate policies. [Move-window][t15] links the window at the destination, then unlinks the source for move, not link. But [active pane is on the window][t16], and a target switch can [change the session’s current window][t17]. Copy the reference change, not the sharing of navigation. [Layout parsing][t18] can trim bottom-right cells when the window has fewer panes or reject too many panes. [Indexed assignment][t19] walks the current pane list in sorted cell-index order. Import this as **shape**, never as proof of which task fills it.

**Read-only is not a size lock.** [Attach `-r`][t20] sets both `READONLY` and `IGNORESIZE`; [key forwarding][t21] checks the former. [Size exclusion][t22] ignores a flagged client **if another eligible unflagged one exists**. A lone read-only terminal can therefore count. [Latest, manual and component-wise extrema][t23] are policies, not ownership proofs. Two clients at 200×30 and 80×60 can yield 80×30, neither physical viewport. Keep an explicit sizing policy even when the last writer leaves.

**A → B → A is not necessarily a no-op.** [Pane resize][t24] resizes the screen while queuing PTY changes. [The server][t25] may collapse a burst to the last size, **except** when it returns to the original size: it sends the penultimate size, then schedules the last to induce redraw via [the PTY ioctl][t26]. Contrast [Zellij’s last-resize caching within a layout operation][z3]. Coalesce Gentrix drag previews *before* mutating canonical state. Once output has been interpreted at B, A alone cannot describe that history.

**Two reply paths.** `CSI 6 n` [uses the screen cursor][t27] and [writes back through the pane event][t28]. For requests that need a real outer terminal, [the request path][t29] picks one recently active eligible client for palette or clipboard queries. Later ready replies can wait behind earlier requests until [timeout][t30], [reply or cancellation][t31]. Recency is a routing heuristic, not permission to use a device’s clipboard.

**Two congestion paths.** A slow [ordinary tty][t32] can discard queued drawing and request redraw. A [control client][t33] receives escaped `%output` or age-tagged `%extended-output`. The [server’s drain calculation][t34] includes control offsets; reads resume with zero clients, yet they can stop when every attached client is a blocked control consumer or has turned output off for that pane. [Excess lag][t35] can pause a pane or remove a client. [Continue][t36] resets to current offsets, not a replay of everything missed. This makes **one stuck observer** a different experiment from **zero observers**.

**Automation.** [Control input][t37] feeds the command queue; [the manual][t38] describes `%begin` → `%end` / `%error` command blocks. [Hooks][t39] insert work from events. Even the ability to [capture pending parser bytes][t40] [separately from history][t41] does not establish an atomic continuation snapshot. An optional tmux adapter should advertise what it can actually observe, never import a command number as a durable operation receipt or promise gapless takeover.

## Zellij · three live views and a fourth, cold path

**Output is routed, not just copied.** On Unix [`openpty`, `login_tty`, spawn and wait][z4] sit behind the server. [PTY setup][z5] associates terminal ID, reader task and child PID. `TerminalBytes::listen` → [PtyBytes][z6] → [Screen][z7] → [Tab][z8] → [TerminalPane parser and grid][z9]. Bytes can [arrive before their pane exists][z10]. The Tab path can **buffer events while scrolled**, clearing scroll and processing when its event limit is reached. For Gentrix, freezing what one reader sees must never defer another reader’s parser or a background program’s cursor query. Register the destination before launch, including for a command that exits immediately.

| Live path | What the code actually arbitrates |
|---|---|
| Ordinary session client | [Detach][z11] removes clients from the session, screen and plugins, not the PTY. [Per-client tab and size maps][z12] feed [per-tab minima][z13] over clients viewing that tab, with reference sizing for mobile fit-disabled clients. No contributing dimensions leaves size unchanged. This is not simply “smallest terminal in the session.” |
| Watcher | [Routing][z14] accepts watcher viewport changes and render acknowledgements, ignores ordinary input. A [separate render pass][z15] follows a client’s active tab. Useful for presenting; wrong if a Focus tile must stay on a specific source when the presenter switches tabs. |
| Pane mirror | [Attachment][z16] checks version, pane type, existence and whether the pane contains a viewer, then sends capabilities and a snapshot. [View generation][z17] accompanies callbacks. [Pin requests][z18] have leases and priority; [winner selection][z19] excludes parked/expired contenders. [Local input yields pins][z20]. But [mirror input][z21] checks view-only and parked status, dispatches to the pane and can **then** reclaim sizing. Winning size is not an exclusive input grant. |

**A mirror is not an arbitrary recursively mirrored desktop.** The local [containment check][z22] compares a guest session name with supplied viewer sessions. The [web bridge][z23] uses [remote restrictions][z24] that clear this list, force read-only attachments to view-only and strip input/resize authority from subsequent messages for those readers. Do not extrapolate the local check to a distributed cycle guarantee. Gentrix should resolve links to original terminal endpoints, not other Focus composites; reject self-reference and keep a missing source missing (A12, A14).

**A stalled host query can become a stalled parser.** [Grid][z25] generates device attributes and cursor reports locally. [Tab][z26] separates PTY replies from classified host forwards and arms a pause; [TerminalPane][z27] buffers later bytes. [Screen][z28] has separate normal and clipboard queues; [token checking, cached fallback and resume][z29] preserve order. Both [no client][z30] and [losing the chosen client][z31] need a completion path. For Gentrix, answer from canonical state wherever possible. If a query genuinely depends on a device, bound waiting time **and bytes**, bind the token to that device and terminal epoch, and define a safe unavailable response per query. Never broadcast a query or send it to the next viewer by default.

**Three different limits.**

- [Ordinary IPC][z32] counts queued messages (5,000), [writes on a separate thread][z33] and [removes clients on render send failure][z34]. [Structured-render acknowledgements][z35] can drain a pending overlay; when all eligible clients are waiting, [this render path can return early][z36]. Message count is not a memory limit.
- Mirrors [compare row spans, cursor and modes][z37]. [Two unacknowledged frames by default][z38] stop frame production; [skipping forces a full repaint][z39] on catch-up. [Delivery shares one snapshot per pane per pass][z40]. This is a useful model for lossy paint, **not** a lossless byte journal. The [source outbox][z41] and web bridge use unbounded channels; frame pacing is not a bound on every queued message or transport hop.
- In the opposite direction, [the PTY writer][z42] can clear a terminal’s pending writes on overflow (10 MiB) and [tracks partial writes][z43]. [Unix][z44] returns on `EAGAIN`; the [Windows implementation][z45] calls `WriteFile` under the terminals lock and reports resize failure non-fatally. The [Windows spawn path][z46] also creates an 80×24 console before launching the child. A common trait does not prove common initial geometry, latency or resize acknowledgement. Test a child that stops reading, not only a viewer that stops reading.

**Layout evolution versus resurrection.** [Swap candidates][z47] check count and fit; [applying to existing panes][z48] tries matching runs, relative positions, then handles leftovers. A matching command is a placement hint, not an identity. For cold recovery:

1. [Metadata][z49] includes geometry, focus and optional viewport. [PTY enrichment][z50] uses foreground or process information; an explicit resurrection command can override it and cwd.
2. KDL records [suspended commands][z51] and [a separate contents file for eligible panes without command or edit][z52]. [Cache writes][z53] update metadata, layout and external files separately. This function does not publish them as one atomic generation.
3. [Resolution][z54] distinguishes live attach from resurrection. The [resurrect branch][z55] starts a **new server** with the layout; [force-run][z56] can clear suspension. Preserve the distinction, not automatic command authority. A Gentrix checkpoint restores inert views first, even for ordinary shells.

**Plugin boundary.** [Permission checks][z57] exempt built-ins. `SetLiveView` requires [pane-content read][z58] plus stdin write, and remote targets also require connection management. A Gentrix read-only preview must be possible without either write or new-login authority. An included Gents panel should not get an unrestricted keeper handle by being first-party.

## WezTerm · one pane interface, several failure domains

**Ask what the domain terminates.** Both [GUI startup][w3] and [standalone mux-server startup][w4] construct a `Mux`. In a [local domain][w5] the slave spawns the child; `LocalPane` gets the master, child and terminal, whose writer goes back to that PTY. Even a failed spawn can yield a displayable pane. [Exit policy][w6] can keep a `DeadPendingClose` representation. Pane count is not running-process count.

[Direct SSH][w7] requests a remote PTY but wraps it in a `LocalPane` with **local** emulation. In contrast [mux over SSH][w8] executes a proxy to a mux; the client projects remote panes. Only the latter gives a remote terminal-state owner in this comparison. Do not market “SSH connected” as “safe to detach.” Show owner, route and continuity separately, including for a Bay console.

**The read boundary is not the parse boundary.** [Adding a readable pane][w9] starts a reader; [another thread parses][w10] via a socket pair. [The parser][w11] batches actions, holds them during synchronized output and flushes on release/reset or exit. [Applying actions precedes notification][w12]. [Cursor replies][w13] use origin mode and margins and write through the terminal writer. A snapshot cursor based on *bytes read* can thus be ahead of the screen. For Gentrix, never acknowledge a snapshot cut merely because a reader enqueued the chunk. Test a query inside a synchronized update whose producer waits for a reply before ending the update.

**Rebuild a projection, not a child.** [ListPanes][w14] serializes [split nodes and pane leaves][w15], including active/zoom flags, workspace and dimensions. [Reattach][w16] lists again. [Client reconciliation][w17] can reuse a proxy or allocate a new local ID for the same remote pane; [tree sync][w18] rebuilds focus and zoom. [Domain detach][w19] clears the client binding; [ClientPane::kill][w20] checks detached state to avoid sending a remote kill during cleanup. Gentrix should make disposing a proxy incapable of issuing stop in the first place. [Server startup][w21] can invoke Lua and spawn when empty; it is not proof of restored jobs.

**Remote rendering is a cache protocol.** `PerPane::compute_changes` [tracks sequence, cursor, title, cwd, mouse, alternate screen and dimensions][w22]. It sends dirty viewport lines eagerly, the cursor row even if unchanged in a sent update, and remaining dirty ranges. [The client][w23] tracks input RTT, avoids overwriting a newer predicted cursor with an older input response, and invalidates offscreen lines. [GetLines][w24] fills deferred ranges; [a fetch-start check][w25] prevents an obsolete fetch overwriting a changed cache entry. [Polling][w26] backs off alongside pushes. Borrow the viewport-first split and stale-fetch rejection. Do not treat a predicted glyph or `input_serial` as proof the child consumed text.

**What a request can change.** [SetFocusedPane][w27] updates a window and tab. [Client resize][w28] invalidates local rows and asynchronously sends pane, tab and dimensions. [Server dispatch][w29] resizes the pane **before** looking up the containing tab and rebuilding split sizes; key dispatch is another request. [Local resize][w30] calls the PTY then the emulator. There is no expected layout revision or resize lease in this handler. A stale tab can therefore mean an error **after** a pane effect. Resolve both references and membership before acting; still record partial effects when native resize succeeds and later work fails.

**Transport and API.** [Dispatch][w31] multiplexes readable input, outgoing PDUs and mux notifications through a loop with an unbounded item channel; writes and flushes are awaited in that loop. [Push calculation][w32] can find no changes, but that is not end-to-end credit. A stalled socket can delay commands on that connection. [Codec IDs and version][w33] are explicit; [handshake][w34] checks exact codec equality. [Automatic reconnect eligibility][w35] here is TLS, not Unix or SSH; [the retry loop][w36] excludes simple EOF and avoids auto-start. Separate *may reconnect*, *same server proved* and *compatible stream format*.

One naming trap: [CLI `send-text`][w37] defaults to paste, switching to raw write with `--no-paste`; [Lua `send_text`][w38] writes bytes and `send_paste` is separate. Gentrix CLI, desktop, TUI and packs should describe exactly the same verbs: key, paste, literal bytes, peer message. Never infer one from another.

## shpool · what a smaller keeper does and does not buy

[Daemon fork][s3] → [SessionInner with master and reader][s4]. [Attach][s5] tries the session lock and rechecks child exit; contention [returns Busy][s6]. [Forced attach][s7] requests detach then retries. That excludes a second active terminal, but is not a two-party draft-safe handoff. [Hooks][s8] distinguish client disconnect from shell death and explicitly warn against blocking.

The [reader loop][s9] feeds the spool after prompt setup even without a client; with one it writes and flushes data inline. A slow write can delay that session’s next read. The [default screen/VT100 path][s10] [reconstructs input modes as well as contents][s11], including bracketed paste. It does not show a detached query-response writer in that processing step. The [alternate engine][s12] supports an [iterative attach handshake][s13] with [distinct terminal and PTY output][s14]. Do not generalize between engines. [Reattach can deliberately oversize by one row and column][s15] before restoring the target size. A “refresh” can change what the child observes. **A correct-looking first frame is insufficient:** test the very first paste and cursor key, and a query while nobody is there.

## Decisions to freeze before the first client

These are proposed refinements to [the join contract](../design/architecture.md#terminal-transport-join-a-committed-viewport), not new inventory rows.

1. **Keep data-plane ownership small, not descriptor-only** (B01, B05, G01). Start with one Linux keeper per user/isolation boundary owning PTY, child status, emulator and serialized writes. A replaceable node owns admission, layout mutations and durable receipts. Reconnect by live incarnation inventory, never by spawning an empty replacement. No database, plugin, Gents or Bay in the local read loop. For externally owned work, negotiate its actual owner and expose only supported operations.
2. **Treat the cut as a committed prefix** (B10, F02). Order bytes and applied resizes in one per-terminal record sequence. A byte offset alone cannot order two resizes with no intervening output. Stamp snapshot with incarnation, record sequence, byte offset and geometry revision. Reader-ahead bytes remain after the cut; either include parser continuation and staged updates or project committed grid state and keep the parser solely at the keeper. Never mix a screen dump with an arbitrary raw suffix. Keep query/effect emission out of every replica. A repaint repairs presentation, not a gap in capture or event history.
3. **Separate placement, writing and size** (B02, B04, B09a, K13–14). Resolve the apparent conflict between “size belongs to the current input controller” and independent Focus grants: issue both to the initial home controller by default, but fence and transfer each independently. A transfer of input alone leaves geometry unchanged. Without a size owner hold the last committed dimensions. Smallest-viewer is opt-in with explicit participants. Private pan, zoom and font changes do not generate PTY resize. Apply tree edits against expected layout **and** occupant revisions; revalidate before changing a PTY. Undo restores links, never resurrects a previous occupant.
4. **Bound all three directions differently** (B10, F01, E12). Share immutable damage across viewers, budget encoded bytes and age per viewer and in aggregate, reserve control/stop capacity, and drop superseded paints before encoding. On lost delta base send a fresh viewport; on expired capture return an explicit range gap. For input, reserve capacity before accepting a paste, track partial native writes and refuse overflow rather than clear prior accepted input. Fence transfer until accepted input drains or surface unknown. A reply needs bounded progress without interleaving bytes inside a paste. A blocked OS write must not hold the pane registry or stall other terminals.

## Experiments that can change the design

Use the [plan’s workloads and measurement rules](../PLAN.md#measurements-to-collect-not-results). All are proposed, not measured. Use synthetic child fixtures recording received bytes, geometry and exit over a separate test channel; compare to an uninterrupted run. Keep production terminal contents out of diagnostics.

| Gate | Discriminating run | Reject or change the design if… |
|---|---|---|
| T01 T06 T07 T11 · survival | Compare monolithic daemon with split keeper. Kill GUI, then replace node during output, then lose keeper separately. Exit before `wait`, reuse the slot, leave a descendant holding the slave. | Node replacement loses a live child, a stale wait reports the new child, EOF is mistaken for status, or missing ownership triggers launch. Measure extra idle cost separately; do not add a process per pane without evidence. |
| T02 T05 T09 · query progress | Join after read but before parse, inside UTF-8/OSC and synchronized output. Scroll one viewer back. Have a program request cursor position before ending sync. Disconnect the device holding a forwarded query, then deliver its late reply. Repeat detached and nested. | A child waits on presentation, a reply doubles or overtakes its required predecessor, the wrong clipboard participates, or first paste/mode differs. If byte continuation cannot pass, use owner-rendered grid deltas rather than a partial snapshot. |
| T03 A12 A14 P09 · geometry | Narrow read-only viewer joins, desktop leaves, input alone moves to Focus. Drag A → B → A with and without output at B. Race a layout change and a delayed mouse press using old coordinates. | Any ungranted resize, stale hit, changed occupant or hidden intermediate geometry affects the program. Record requested, applied and observed sizes separately; a successful syscall is not proof of redraw. |
| T04 T05 R07 P01 · congestion | Compare no viewers, one blocked observer and mixed fast/slow observers on the 29+1 workload. Stop ACKs, page old lines during reflow, then resume below and beyond journal retention. Compare raw continuation with paced grid repaint on the plan’s shaped link. | The child stops draining because of a viewer, memory grows after eviction, a late page overwrites current text, cancellation queues behind history, or a repaint hides a capture gap. Report input-to-present tails, maximum stall, resync bytes and per-hop queue peaks. |
| T04 T06 A14 R14 · blocked input | One child stops reading mid-paste; another needs a query reply. Race writer handoff, stop and reconnect. Repeat on Linux PTY and qualify ConPTY independently. | Accepted data disappears without a partial/unknown result, bytes are resent, a new writer interleaves, or another pane cannot advance. Isolate native writers further if the backend can block shared progress. |
| T07 T08 T10 T12 P09 · cold state | Interrupt publication between layout and content writes. Recover with a reused slot, two identical commands and a still-live remote tab; undo an expired hold. | Mixed generations appear complete, a missing slot is filled by position, a recipe runs on import or a retained screen is described as live. Restore the last complete generation with dated omissions. |

[t1]: https://github.com/tmux/tmux/tree/e7ca7fb161700b4b01fb47e915dd4051f1938a15
[t2]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/COPYING
[t3]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/spawn.c#L474-L492
[t4]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/spawn.c#L586-L593
[t5]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/window.c#L1828-L1880
[t6]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/input.c#L1066-L1112
[t7]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/server.c#L499-L537
[t8]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/window.c#L498-L519
[t9]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/server-fn.c#L356-L410
[t10]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/cmd-respawn-pane.c#L60-L85
[t11]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/spawn.c#L325-L353
[t12]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/tmux.1#L9784-L9790
[t13]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/server-fn.c#L543-L568
[t14]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/server.c#L303-L324
[t15]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/cmd-move-window.c#L105-L123
[t16]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/window.c#L757-L785
[t17]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/cmd-switch-client.c#L148-L163
[t18]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/layout-custom.c#L619-L652
[t19]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/layout-custom.c#L750-L765
[t20]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/cmd-attach-session.c#L124-L155
[t21]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/server-client.c#L2095-L2102
[t22]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/resize.c#L89-L117
[t23]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/resize.c#L166-L227
[t24]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/window.c#L1897-L1929
[t25]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/server-client.c#L2465-L2503
[t26]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/window.c#L600-L616
[t27]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/input.c#L1812-L1823
[t28]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/input.c#L1223-L1273
[t29]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/input.c#L4073-L4121
[t30]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/input.c#L4004-L4025
[t31]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/input.c#L4154-L4218
[t32]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/tty.c#L218-L284
[t33]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/control.c#L808-L841
[t34]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/server-client.c#L2505-L2592
[t35]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/control.c#L584-L615
[t36]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/control.c#L375-L400
[t37]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/control.c#L699-L727
[t38]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/tmux.1#L9452-L9478
[t39]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/hooks.c#L238-L271
[t40]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/cmd-capture-pane.c#L182-L206
[t41]: https://github.com/tmux/tmux/blob/e7ca7fb161700b4b01fb47e915dd4051f1938a15/cmd-capture-pane.c#L458-L464

[z1]: https://github.com/zellij-org/zellij/tree/d4dbd0aa3d5de689b466cd35e05f78411162cee0
[z2]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/LICENSE.md
[z3]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/pty_writer.rs#L123-L136
[z4]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/os_input_output_unix.rs#L145-L229
[z5]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/pty.rs#L1284-L1334
[z6]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/terminal_bytes.rs#L55-L71
[z7]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L9439-L9459
[z8]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/tab/mod.rs#L5219-L5252
[z9]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/panes/terminal_pane.rs#L235-L265
[z10]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L11234-L11243
[z11]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/lib.rs#L4918-L4959
[z12]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L2102-L2111
[z13]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L3208-L3252
[z14]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/route.rs#L3055-L3100
[z15]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L6111-L6169
[z16]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen/mirror.rs#L436-L502
[z17]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/pane_mirror/view.rs#L453-L470
[z18]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen/mirror.rs#L78-L131
[z19]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen/mirror.rs#L348-L375
[z20]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen/mirror.rs#L809-L840
[z21]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen/mirror.rs#L611-L669
[z22]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen/mirror.rs#L384-L399
[z23]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-client/src/web_client/mirror_bridge.rs#L58-L127
[z24]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-utils/src/remote_mirror.rs#L267-L291
[z25]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/panes/grid.rs#L6619-L6687
[z26]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/tab/mod.rs#L5370-L5407
[z27]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/panes/terminal_pane.rs#L246-L251
[z28]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L3991-L4019
[z29]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L4176-L4216
[z30]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/lib.rs#L5675-L5717
[z31]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/lib.rs#L1573-L1601
[z32]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/os_input_output.rs#L223-L281
[z33]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/os_input_output.rs#L304-L341
[z34]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/lib.rs#L1625-L1646
[z35]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L3815-L3863
[z36]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L5906-L5927
[z37]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-utils/src/pane_mirror.rs#L577-L641
[z38]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-utils/src/pane_mirror.rs#L19-L44
[z39]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-utils/src/pane_mirror.rs#L689-L761
[z40]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen/mirror.rs#L673-L701
[z41]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/pane_mirror/source.rs#L119-L134
[z42]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/pty_writer.rs#L35-L104
[z43]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/pty_writer.rs#L143-L175
[z44]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/os_input_output_unix.rs#L259-L274
[z45]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/os_input_output_windows.rs#L809-L868
[z46]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/os_input_output_windows.rs#L695-L719
[z47]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/tab/swap_layouts.rs#L188-L214
[z48]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/tab/layout_applier.rs#L206-L272
[z49]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/screen.rs#L10363-L10395
[z50]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/pty.rs#L2287-L2310
[z51]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-utils/src/session_serialization.rs#L586-L594
[z52]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-utils/src/session_serialization.rs#L378-L387
[z53]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/background_jobs.rs#L1220-L1254
[z54]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-client/src/session_resolution.rs#L270-L302
[z55]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-client/src/lib.rs#L1814-L1854
[z56]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-utils/src/input/cli_assets.rs#L143-L153
[z57]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/plugins/zellij_exports.rs#L7028-L7068
[z58]: https://github.com/zellij-org/zellij/blob/d4dbd0aa3d5de689b466cd35e05f78411162cee0/zellij-server/src/plugins/zellij_exports.rs#L7109-L7111

[w1]: https://github.com/wezterm/wezterm/tree/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630
[w2]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/LICENSE.md
[w3]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-gui/src/main.rs#L679-L718
[w4]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server/src/main.rs#L228-L258
[w5]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/domain.rs#L590-L664
[w6]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/localpane.rs#L278-L326
[w7]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/ssh.rs#L718-L782
[w8]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/client.rs#L683-L699
[w9]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/lib.rs#L795-L803
[w10]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/lib.rs#L314-L345
[w11]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/lib.rs#L140-L246
[w12]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/lib.rs#L120-L138
[w13]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/term/src/terminalstate/mod.rs#L2672-L2694
[w14]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server-impl/src/sessionhandler.rs#L397-L424
[w15]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/tab.rs#L216-L280
[w16]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/domain.rs#L466-L482
[w17]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/domain.rs#L580-L619
[w18]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/tab.rs#L770-L819
[w19]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/domain.rs#L419-L424
[w20]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/pane/clientpane.rs#L487-L525
[w21]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server/src/main.rs#L279-L301
[w22]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server-impl/src/sessionhandler.rs#L38-L150
[w23]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/pane/renderable.rs#L305-L398
[w24]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server-impl/src/sessionhandler.rs#L794-L816
[w25]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/pane/renderable.rs#L456-L488
[w26]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/pane/renderable.rs#L586-L611
[w27]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server-impl/src/sessionhandler.rs#L339-L370
[w28]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/pane/clientpane.rs#L392-L428
[w29]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server-impl/src/sessionhandler.rs#L642-L699
[w30]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/mux/src/localpane.rs#L417-L425
[w31]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server-impl/src/dispatch.rs#L39-L113
[w32]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-mux-server-impl/src/sessionhandler.rs#L241-L253
[w33]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/codec/src/lib.rs#L442-L465
[w34]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/client.rs#L1156-L1181
[w35]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/client.rs#L632-L646
[w36]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm-client/src/client.rs#L1054-L1101
[w37]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/wezterm/src/cli/send_text.rs#L24-L51
[w38]: https://github.com/wezterm/wezterm/blob/d3ea91de7c80dbf1d4833c1e636ca4c9efe42630/lua-api-crates/mux/src/pane.rs#L100-L125

[s1]: https://github.com/shell-pool/shpool/tree/7fcee3d0ba494c7a1936babe0de7e6059db51b61
[s2]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/LICENSE
[s3]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/daemon/server.rs#L1150-L1157
[s4]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/daemon/server.rs#L1275-L1307
[s5]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/daemon/server.rs#L436-L471
[s6]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/daemon/server.rs#L524-L534
[s7]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/attach.rs#L159-L198
[s8]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/hooks.rs#L24-L62
[s9]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/daemon/shell.rs#L606-L679
[s10]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/config.rs#L366-L384
[s11]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/session_restore.rs#L104-L123
[s12]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/session_restore.rs#L166-L206
[s13]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/daemon/shell.rs#L919-L948
[s14]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/daemon/shell.rs#L1083-L1102
[s15]: https://github.com/shell-pool/shpool/blob/7fcee3d0ba494c7a1936babe0de7e6059db51b61/libshpool/src/daemon/shell.rs#L728-L751
