# Gents desktop · staying on the right work

**Borrow the interruption tests, not the window model.** The [desktop shell][shell] puts one routed page between navigation and an optional tabbed dock. Gentrix has multiple simultaneously visible panes, possibly showing the same work. A highlighted row, the place Back returns to, the object an action names, the content actually seen and the pane allowed to take input can all differ.

Source and test inspection of [gents-ai/gents at `03923865`](https://github.com/gents-ai/gents/tree/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop). No upstream code run. Tests below describe assertions, not observed passes or timings. **GN** identifies proposed Gentrix fixtures, not new product requirements. Feature IDs follow the [landing ledger](../design/landing.md); linked case IDs refer to the [acceptance matrix](../PLAN.md#acceptance-matrix). Apply [D12–14, N01–06 and W01–04a](../design/decisions.md), [ST01 and ST06](../design/decisions-studio.md) and [S04 and S07a](../design/decisions-sessions.md).

## Resolve once, remember the visit

Gents [follows a route again as listings change][follow]. An explicit node wins. For a bare session ID, [selection prefers the active node][destination] when already open there or listed there, then the first matching node. [Tests][replicas] include two copies of `shared`, a missing listing and a remote selection when only the local replica remains. Reapplying a snapshot must not advance selection intent. A [separate UI fixture][missing] distinguishes unknown, newly listed and unreachable hosts. Do not confuse a node absent from the directory with a known node missing one row.

**Look for where identity gets narrower.** The [fleet key][fleet] includes node, session and requester. The [dock scope][dock-key] uses just the session ID for existing sessions. The [window's 50-entry session trail][trail] also records just IDs; [previous/next][previous] finds the first matching summary and then builds a node-qualified route. The [history test][branches] exercises branching, returning from a non-session page and a refused jump. It does not establish disambiguation between equal IDs. Qualifying a route *after* an ambiguous lookup is too late.

Two protections are worth combining. [Startup reconciliation][startup] can switch from a temporary fallback to a late preferred node, unless the user has begun working; [timer tests][startup-test] vary arrival, refusal, editing, movement and timeout. [Leaving or replacing a page][leave] checks that its path is still showing; [a late save test][late-save] keeps the newer page. Path equality alone cannot distinguish a departure followed by a return. For cross-node review, [the guard][guard] checks the pending request, source node, client and intent; [tests][guard-test] cover cancellation, intervening selection and a link whose ordinary click side effect must not run before review.

**Gentrix · A06, A08, K01, E01, E12.** Keep a window-local visit number separate from the stable machine, space, tab, pane and expected occupant. Capture the origin before a jump. Commit a history step only when that jump wins; a refresh, preview or refused switch does not branch history. Check the visit again at presentation, focus restoration and action dispatch. A delayed result can update its own object without becoming a navigation instruction.

| Fixture | Intervention → required observation | PLAN |
|---|---|---|
| GN01 · Equal names and IDs | Give A and B the same visible names and native session ID; add a second requester on B. Fold B. Open an exact B link while only A is listed, then publish B twice in opposite orders. Show pending/unavailable, then only the named original, once. An ambiguous name asks; no substitute, launch or grant. Repeat via Search and notification. | [A08, A09](../PLAN.md#agents-and-human-attention), [R07](../PLAN.md#remote-conveniences-and-portability) |
| GN02 · Superseded jump | Hold remote discovery and the first visit's focus callback. Work locally, request B, then C; release B last. Repeat A → B → A, then complete A's old callback and an old switch confirmation. Only the latest visit can move focus or add a ticket. A cancelled switch preserves its origin and Forward branch. A fresh confirmed jump succeeds once. | [P12](../PLAN.md#automation-and-operation), [A09, A14](../PLAN.md#agents-and-human-attention) |
| GN03 · Return to a changed list | From a filtered queue, expand a child and scroll partway through its row. Jump, change sort order and font size, insert rows above, then Back. Restore row ID plus intra-row offset, folds, filter, draft selection and zoom, not the old pixel or row number. Forward revisits the exact split. Skip ineligible intermediate entries; if the origin closed, offer retained evidence or a gap, never its replacement. | [A09, A13](../PLAN.md#agents-and-human-attention), [P12](../PLAN.md#automation-and-operation) |

The last case extends Gents' [per-node, level and filter scroll key][place], [restore after drawing, ignore teardown clamps][scroll] and [expansion per history entry][opened]. Its [two-node test][scroll-test] expects independent offsets of 480 and 120; [nesting tests][opened-test] distinguish Back from a new visit. Pixels are a useful control, not a durable anchor.

## Separate the desk, its inspectors and their focus

Gents [remembers ordered tabs and active choice, not open state][docks], excludes ephemeral surfaces on save and bounds recently visited scopes at 200. [Storage fixtures][dock-test] inject duplicates, malformed tabs and a missing active ID. The [sheet][sheet] distinguishes a width-driven move to a column from dismissal: [the test][sheet-test] expects no close on widening, one on Escape. [Divider logic][divider] stops the spring on unmount and snaps rather than animating an open-state change across scopes. [Tests][divider-test] explicitly count outstanding frames and check that a departing close never calls back. Test **both scopes already open** too: the effect returns early when the open bit is unchanged.

The [toggle][toggle] gives focus back only if focus was in the panel and the former element is still connected. [The fixture][toggle-test] expects the last tab, then the original field. [Opening focus][focus] polls for a tab or first button for up to ten frames. Prefer a cancellable ready signal for the named visit; waiting frames is neither proof of identity nor permission to steal focus. [Dock arrows activate immediately][tab-keys]; Gentrix N05 instead lets arrows explore the strip without a jump. [Drag reordering][drag] remeasures by held key after an order change and cancels if that key disappears; [the tests][drag-test] remove a neighbor, remove the held tab or add another during the gesture.

**Gentrix · B02, B09, D04, D08, G02, K16.** Keep home layout, checkout-specific inspector state, transient focus and durable work separate. A cache miss may cost a redraw, not a job or an edit. Restore focus only to the same eligible control if no newer interaction owns it.

| Fixture | Intervention → required observation | PLAN |
|---|---|---|
| GN04 · Interrupted inspector | Open Changes by key, narrow to a sheet, widen mid-close, switch A → B while both have an inspector open. Deliver A's settle and focus callbacks. B keeps its own tree, width and focus. Repeat pinned to A: label A; do not follow B or give B A's edits. Escape closes only the sheet; an intentional toggle back restores the invoking control unless focus moved elsewhere. | [W11, W12](../PLAN.md#files-worktrees-and-review), [T03](../PLAN.md#terminal-truth-and-survival) |
| GN05 · Moving tab strip | Arrow, Home and End across overflow: focus and scroll move, active pane and input do not. Commit one selection. Drag that tab while another opens or closes; remeasure against the shown order. Remove the held tab or change the drop anchor before commit: cancel or require a fresh preview, never move the successor. Check both maps and the next key's recipient. | [A15](../PLAN.md#agents-and-human-attention), [P09](../PLAN.md#automation-and-operation) |
| GN06 · Reopen under pressure | Visit 201 contexts with two same-named checkouts, one parked mixed tab and an unsaved inspector. Evict presentation caches, restart, then separately inject duplicate IDs, missing active pane and a truncated checkpoint. Recover only proven layout and edits, label gaps, expose recovery on corrupt state. No recovered popup, writer, retry or implicit session end. | [T07, T08, T12, T14](../PLAN.md#terminal-truth-and-survival) |

## Lists that change under the pointer or keyboard

The [session tree][tree] places pins first among siblings, promotes loops to roots and falls back to the top if a parent disappears. [Tree tests][tree-test] include omitted ancestors and cycles. A [toggle resolves its key against the latest rows][toggle-row], not a stale index captured by a reused view. [Redraw probes][redraw] expect a rename to redraw just that row, a hidden child's failure to redraw the parent, and a reordered parent still to open a newly arrived descendant. They count a row component, not end-to-end paint or the cost of rebuilding the list.

The [shared list window][window] switches to windowed output above 200 rows with eight rows of overscan. It retains focused and pending keys outside the visible range. [Keyboard traversal][window-keys] waits for the row, chooses its first or last control and exposes position and set size. The [10,000-session Playwright fixture][window-test] checks fewer than 80 mounted session links at sampled points, Home/End, Tab through an initially absent neighbor, reverse Tab and search for an unmounted row. That's a structural bound, not a latency measurement.

**Gentrix · A04, A06, B03, B07, C02.** Index the authorized inventory, not the widgets. Keep a logical focused key and control even when a delegate is recycled. Reserve pending focus only for the current list visit. Scope child counts and actions by full identity, not the visible page.

| Fixture | Intervention → required observation | PLAN |
|---|---|---|
| GN07 · Virtual focus | Run 199/200/201 then 10,000 rows at 20 visible rows. End → Home, Tab from the last realized row's actions into an unrealized link, reverse, search for row 5,000 from the end. Reorder or remove the pending row before paint. Focus follows the key or returns visibly to the list with removal announced; no late focus theft. Inspect native accessible name, position, size and focus event, not highlight alone. | [T09](../PLAN.md#terminal-truth-and-survival), [A09, A15](../PLAN.md#agents-and-human-attention) |
| GN08 · Folded child | With 30 tasks, pin one, fold a parent, fail a child and raise a question below the first page. Reorder the parent; add a grandchild; omit an ancestor, then supply a cyclic edge. The correct branch opens, no duplicates or infinite walk, one actionable count survives partial data; oldest eligible request reachable within two actions. Retry only the missing page. | [A02, A13](../PLAN.md#agents-and-human-attention) |

**Comparison run for GN07–08.** At the fixed viewport, target fewer than 80 realized row presenters including pinned focus; count logical accessible rows separately. Compare 1,000 versus 10,000 records for one visible rename, one hidden failure and a 30-task reorder. Record identities invalidated, rows rebound, peak live presenters, focus-event delay and key-to-presented-frame p50/p95/p99 alongside terminal typing. A rename without size or sort change should not rebind unaffected rows; a hidden failure must update affected ancestors. Report indexing time separately. Use the [local input gate](../PLAN.md#measurements-to-collect-not-results); no claim of beating Gents without a matched run.

## Sidebar gestures and row actions

A [rail press suppresses a pending hover opening][rail]. The [browser regression][rail-test] holds scheduled draws after the timer fires, presses the link, releases the draws and only then releases the mouse. It also checks hit testing over a staged frame and beside the panel. This is a better race fixture than sleeping for the hover delay. [Resize][resize] supports RTL, keyboard bounds and an accessible separator; [tests][resize-test] distinguish preferred width from available width. **Do not copy** its use of the same handler for release, pointer cancellation and lost capture: Gentrix needs rollback on cancellation.

[Pinned and recent rows][row-key] use the fleet key; [rename][rename] goes to the row's node. [Switching hosts mid-rename][rename-test] must leave no field on the identically numbered row and send nothing. [Archive Undo][archive] is a new operation against the applied revision: [the test][archive-test] submits at 7, receives 8, then requires 8 on Undo; [conflict][conflict] is reported rather than treated as success.

| Fixture · A04, A05, B02, B03, K03 | Intervention → required observation | PLAN |
|---|---|---|
| GN09 · Hover overtakes click | Over a live guest, pause presentation after hover expiry but before paint. Press the original rail link, resume paint, release. Exactly one original action when still valid; cancel on deletion or changed target. Move into a child menu, choose, leave; no stuck popup or guest click. Repeat keyboard-only, touch without hover and reduced motion. | [T15](../PLAN.md#terminal-truth-and-survival), [P10](../PLAN.md#automation-and-operation) |
| GN10 · Constrained divider | Resize by keyboard and pointer in LTR and RTL, shrink the window, then widen. Check spoken range/value, reachable requests and restoration of preferred width. Cancel a live split resize via Escape, pointer cancellation and capture loss; both maps and panes roll back, no saved change. Release normally as a positive control. | [A15](../PLAN.md#agents-and-human-attention), [T03, T09](../PLAN.md#terminal-truth-and-survival) |
| GN11 · Stale menu | Begin rename from a pin, switch to the other host's twin, then press Enter. No cross-host field or write. Repeat via recent row, context key and touch actions. Archive A at 7; after receipt 8, let another window advance it to 9. Undo targets A at 8, reports conflict, never stops work or rewrites 9. | [A09, A13](../PLAN.md#agents-and-human-attention), [W06](../PLAN.md#files-worktrees-and-review) |

## Search, overlays and key ownership

Gents [collects open attention items across nodes][search-input] but [keys attention by item ID alone][search-key], unlike [node-qualified mailbox marks][mailbox]. [Search][choice] defers the query, follows an explicit key across reorders and falls back to the old position when the key disappears. [Show more][more] is the good case: insert a question above the selection, expand, select the first revealed action, remove the question and retain that action. Position is not safe authority to execute a replacement row. Test collisions and stale queries explicitly; these are source-derived risks, not reproduced failures.

[Overlay ownership][popup] distinguishes requested, committed, attached and detached. [Search tests][popup-test] send close completion while the old element remains mounted. [Replacement tests][latest] send a stale close after reopening and queue B then C behind A. [The panel picker test][picker] checks the next key after Search disappears. [Preview focus recovery][preview] and [its test][preview-test] account for a disappearing button leaving focus on the dialog or page. Keep focus within the winning surface; do not rely on a global key listener to repair it after text has escaped.

[Dispatch][dispatch] gives user choices priority, yields composing or consumed events and distinguishes a control keeping a key from a command declining it. [Control tests][controls] and [history input][history] cover the difference. [Rebinding][rebind] and [tests][rebind-test] restore displaced defaults without undoing a subsequent manual change. [Swipe history][swipe] settles once: [the test][swipe-test] sends three ends for one movement and another movement as a positive control. In Gentrix all input paths must agree on whether a gesture was already consumed.

| Fixture · A06, B07, B08, G04, K01 | Intervention → required observation | PLAN |
|---|---|---|
| GN12 · Search changes under Enter | Two machines publish item `m` at different revisions. Select B, insert A above it, then expand Show more. Check the named active descendant, preview, machine and target cell. Remove B between press and release; repeat with a changed query whose results are delayed. No action on A or stale result. Require a current visible choice; preview never marks read. | [A02, A09](../PLAN.md#agents-and-human-attention), [P12](../PLAN.md#automation-and-operation) |
| GN13 · Replaced overlay | From Search request a chooser, then Help before Search detaches. Deliver close completion before detach, duplicate it, and separately reopen Search during exit. Only the latest peer takes focus. Remove a focused preview button, type one character: it appears only in the intended field. Escape unwinds one layer at a time, returns to the valid invoker and finally reaches the foreground program. | [P10](../PLAN.md#automation-and-operation), [T09, T15](../PLAN.md#terminal-truth-and-survival) |
| GN14 · One gesture, one owner | Try history keys in a tab strip, divider, editable field, IME candidate selection and literal terminal mode. No unintended Back, command or terminal byte. On the history surface send a cancelled swipe, then a committed swipe with three end events, then a new swipe: 0, 1, 1 steps. Reassign a conflicting chord, edit the displaced command, reset the first. Dispatch, help and accessible shortcut agree; preserve manual edits and a reachable escape. | [T09](../PLAN.md#terminal-truth-and-survival), [R09](../PLAN.md#remote-conveniences-and-portability), [P12](../PLAN.md#automation-and-operation) |

## Selected is not seen; seen is not settled

[Visibility stamping][stamp] requires a listed session, shown route and visible document. [Freshness][fresh] compares request and completion, not a rename timestamp once a mark exists. [The Back fixture][seen-test] leaves the session selected, finishes `r2` behind the list and keeps the mark at `r1`, even wide. Gentrix cannot infer exposure from one route: an obscured split, preview, miniature or parked view is not a read.

[Mailbox opens][mailbox] merge as additions, whereas [session marks][marks] can be explicitly forgotten. [Lagging-window tests][windows-test] exercise independent saves, forgotten marks and a full 500-item list. [Notification withdrawal][withdraw] gives each absence check a fresh token; [the regression][withdraw-test] removes, returns and removes the same item before either check responds. Losing a row is not proof that a question was answered. A notice disappearing is not settlement either.

| Fixture · A04, C02, C03, C09 | Intervention → required observation | PLAN |
|---|---|---|
| GN15 · Hidden completion | See `r1`, return to the list, rename the worker, then finish `r2` while selected but covered, parked or previewed. Rename adds zero Updates; completion adds one. Present the exact revision or mark it read: clear that update only. Keep the outstanding question in Agents; snoozing changes delivery, not the answer. | [A02, A13](../PLAN.md#agents-and-human-attention), [T12](../PLAN.md#terminal-truth-and-survival) |
| GN16 · Lagging readers | Delay window B's updates. A reads X, B reads Y, A undoes its read, B saves its private viewport. Repeat at the retention boundary and with storage refused. X stays unread, Y read, no resurrected mark or shared viewport. Report unsaved state; never evict an unresolved question as a cache entry. | [A02, A13](../PLAN.md#agents-and-human-attention), [T08](../PLAN.md#terminal-truth-and-survival) |
| GN17 · Missing twice | Remove question Q from a partial page, restore it open, then lose it again. Delay the old check across the second absence; deliver results in both orders and repeat with a revised Q. Only current evidence for the matching issuer and revision retires the request. A stale notification opens evidence, not a live answer button. | [A02, A03, A13](../PLAN.md#agents-and-human-attention), [R07](../PLAN.md#remote-conveniences-and-portability) |

**Evidence to keep.** Replay each ordering against the navigation model and the native adapter. Record window and visit, resolved target and occupant, list revision, presented frame, focus owner and native accessibility event, read/request deltas and accepted operation IDs. Use disposable labels and count received input without logging private text. A plausible final screenshot cannot excuse a transient wrong-host action or a lost first key.

[shell]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/AppShell.tsx#L173-L230
[follow]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/hooks/useFollowRoute.ts#L10-L53
[destination]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/hooks/selectionActions.ts#L14-L30
[replicas]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/shell-route-selection.test.tsx#L65-L119
[missing]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-unavailable.test.tsx#L110-L180
[fleet]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/hooks/fleetStore.ts#L12-L20
[dock-key]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/workspace.ts#L17-L28
[trail]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/hooks/sessionTrail.ts#L1-L41
[previous]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/Shortcuts.tsx#L78-L85
[branches]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-commands.test.tsx#L81-L128
[startup]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/hooks/selectionReconcile.ts#L70-L118
[startup-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/hidden-nodes-agents.test.tsx#L84-L154
[leave]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/router.ts#L187-L206
[late-save]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/router-navigate.test.tsx#L46-L69
[guard]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/NodeNavigationGuard.tsx#L51-L101
[guard-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/node-navigation-guard.test.tsx#L41-L103
[place]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/SessionsScreen.tsx#L204-L215
[scroll]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/hooks/useKeptScroll.ts#L18-L48
[opened]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/SessionsScreen.tsx#L880-L908
[scroll-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/sessions-kept-scroll.test.tsx#L41-L67
[opened-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/sessions-nesting.test.tsx#L151-L168
[docks]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/workspace.ts#L39-L109
[dock-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/workspace.test.ts#L101-L157
[sheet]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/ShellDock.tsx#L36-L62
[sheet-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/dock-sheet.test.tsx#L13-L38
[divider]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/divider.ts#L61-L102
[divider-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/divider-scope.test.ts#L31-L79
[toggle]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/panelCommands.tsx#L72-L102
[toggle-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/panel-commands.test.tsx#L88-L102
[focus]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/panelCommands.tsx#L22-L36
[tab-keys]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/Dock.tsx#L175-L209
[drag]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/hooks/useDragReorder.ts#L170-L188
[drag-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/dock-tabs.test.tsx#L138-L180
[tree]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/session-rows.ts#L95-L170
[tree-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-rows.test.ts#L247-L296
[toggle-row]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/SessionsScreen.tsx#L486-L500
[redraw]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/sessions-redraws.test.tsx#L63-L109
[window]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/packages/gents-desktop-ui/src/useListWindow.ts#L11-L61
[window-keys]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/packages/gents-desktop-ui/src/useListWindow.ts#L95-L163
[window-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/sessions-window.spec.ts#L3-L92
[rail]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/RailFlyout.tsx#L454-L534
[rail-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/playwright/sidebar-hover-popups.spec.ts#L117-L200
[resize]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/useNavResize.ts#L57-L124
[resize-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/sidebar-hide-resize.test.tsx#L89-L131
[row-key]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/RailFlyout.tsx#L235-L258
[rename]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/RailFlyout.tsx#L593-L647
[rename-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/nav-session-menu.test.tsx#L270-L331
[archive]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/SessionMenu.tsx#L152-L166
[archive-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/nav-session-menu.test.tsx#L168-L212
[conflict]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-menu.test.tsx#L449-L471
[search-input]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/SearchPalette.tsx#L226-L255
[search-key]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/search.ts#L135-L174
[mailbox]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/mailboxSeen.ts#L11-L43
[choice]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/SearchPalette.tsx#L357-L431
[more]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/search-palette.test.tsx#L387-L405
[popup]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/hooks/useExclusivePopover.ts#L35-L92
[popup-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/search-palette.test.tsx#L276-L300
[latest]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/exclusive-popover.test.tsx#L197-L253
[picker]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/panel-commands.test.tsx#L157-L173
[preview]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/screens/SearchPalette.tsx#L465-L484
[preview-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/search-palette.test.tsx#L201-L235
[dispatch]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/commands/dispatch.ts#L11-L40
[controls]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/commands.test.tsx#L88-L121
[history]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/history-inputs.ts#L13-L44
[rebind]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/commands/commands.ts#L142-L189
[rebind-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/change-shortcuts.test.tsx#L190-L229
[swipe]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/swipe-nav.ts#L77-L106
[swipe-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/swipe-nav.test.tsx#L140-L152
[stamp]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/hooks/desktopApp.ts#L171-L194
[fresh]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/seen.ts#L17-L42
[seen-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/session-seen-mark.test.tsx#L121-L148
[marks]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/app/sessionViews.ts#L93-L101
[windows-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/seen-two-windows.test.ts#L59-L127
[withdraw]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/src/ui/lib/notify/withdraw.ts#L174-L214
[withdraw-test]: https://github.com/gents-ai/gents/blob/03923865d891f569014347dfc4dc7737df2b1c73/apps/gents-desktop/tests/notifications.test.tsx#L1297-L1319
