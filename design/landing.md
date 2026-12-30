# Gentrix · feature landing ledger

[Build order for every family](build.md#delivery-packets) · [Stage 0 ownership and failure contract](runtime-v1.md)

[Search all decisions](feature-map.html) · [Full requirements and evidence](../FEATURES.md) · [Stage contracts and scenario oracles](../PLAN.md) · [Studio](studio.html)

**Every row below is proposed, not implemented.** The stage is when the whole family should qualify, not when the first button can be drawn. Stage 0 is a feasibility gate for B04/B05/B10/G01/K08. Local work comes first. A platform-specific detail still needs that platform's Stage 6 qualification; a gated dependency can push a detail later. Multiple group assignments mean multiple obligations, not multiple copies of the control. The inspector is a temporary side panel or full-width sheet. Every consequential action includes an explicit target and visible result.

The master IDs are the scope of the product. Under them the [1,053 source decisions](../FEATURES.md#four-product-index) describe the exact affordance or system boundary and expected outcome for each finding. Include = adopt the capability; Adapt = solve the same need differently; Gate = conditional on support, permission, license or experiment; Avoid = reject that behavior and use the specified alternative. No launch is implied by a design-study control. Scenario IDs below refer to PLAN, not the similarly named research IDs.

## Enter and organize

| ID | Stage | Feature | Surface | Interaction → result / recovery | Requires | Scenarios |
|---|---|---|---|---|---|---|
| A01 | 1 | Instant shell | Launcher / CLI | Launch in place → prompt with a dismissible key hint; if no agent exists, the shell is still complete. | G01 | P06 T01 |
| A02 | 1 | Project adoption | Projects → Add project | Pick path or import → inspect names, roots and missing links before saving; never auto-run setup. | A01 | W01 R08 |
| A03 | 2 | Space creation | New space → Machine | Name the space and choose a machine. Keep the draft on conflict or target change. Open the launcher inside the space; opening a tool at creation is opt-in. | A02 C04 | W01 A05 R12 R13 |
| A04 | 2 | Spaces and Agents | Spaces + Agents → Customize navigation / Projects | Live last-tab maps. Mini maps by default, Detailed maps for larger maps. Nested sub-agents by default, Inbox with Sub-agent badges. Save both defaults. Projects opens the checkout explorer, not a rail. Preserve filters, task identity, counts and work board columns. | A02 A08 B03 | A02 A09 A13 A15 W10 R08 P10 |
| A05 | 2 | Archive and clean up | Task menu → Put away | Show what keeps running and what would be lost. Archive is reversible. Stop, delete and purge require separate choices. | B09 G03 | W06 T10 |
| A06 | 1 | Search and return | Agents / Search / Back | Preview an exact split without marking it read. Jump unfolds the owning machine and focuses the source tab and pane. Back restores the draft; missing targets show retained evidence. | A08 | A09 P12 |
| A07 | 4 | Quick terminal | Global shortcut → edge overlay | Choose display, host and hide behavior. Dismiss without closing, warn before sharing an excluded window on unsupported OSs. | B02 E01 | T03 R07 |
| A08 | 1 | Stable addressing | Task menu → Copy address | Resolve a ref to machine, task, pane and run; refuse ambiguous names. Moving a view preserves the program identity. | G01 | A08 T10 |

## Terminal and layout

| ID | Stage | Feature | Surface | Interaction → result / recovery | Requires | Scenarios |
|---|---|---|---|---|---|---|
| B01 | 1 | Shell and jobs | Terminal → New shell | Inherit verified directory or choose one. Distinguish shell, foreground command, job exit and retained output. | G01 | T01 T06 |
| B02 | 1 | Move, split and zoom | Layout picker / pane seams | Drag, use arrows, rotate or focus; restore prior geometry and active pane. Compact screens tab the same resources. | B01 | T03 T10 A15 P09 |
| B03 | 1 | Quiet chrome | Settings → Appearance | Collapse rail or configure tab labels and status order. Keep execution boundary and unresolved request reachable at narrow widths. | B02 | A02 T09 |
| B04 | 1 | Size and control | Terminal header → Viewers | Join as spectator, pan independently, request takeover. Only a confirmed controller resizes; disconnected input is fenced. | G01 | T03 R07 A14 |
| B05 | 1 | Terminal fidelity | Terminal / Compatibility | Negotiate capabilities; preserve alternate screen, graphics and cursor across join. Show fallback, not garbled output. | G01 | T02 T09 |
| B06 | 1 | Read and capture | Terminal → Find / Copy | Search logical lines, select by keyboard or mouse and preview captured range. Preserve position under output pressure and flag missing history. | B05 | T04 T09 |
| B07 | 1 | Type and accessibility | Settings → Appearance | Preview colors, font metrics, IME and motion in a sample pane. Report unavailable assets and offer reversible fallback. | B05 | T09 R08 |
| B08 | 1 | Key tables | Settings → Shortcuts | Record a chord, inspect the winning context and send literal keys. Reject unreachable exits; safe mode restores access. | B01 | T09 R09 |
| B09 | 1 | Park and recover tabs | Tab tray → All tabs → Parked / Customize navigation → Recovery | Review jobs and drafts. Park the whole tab for 600 s by default. Search across machines, recover in place or use × to confirm End now. No separate pane or Space holds. | B01 | T10 T12 |
| B10 | 1 | Fast join and cold panes | Terminal / Diagnostics | Paint a coherent viewport first. Show lag or a gap while paging history; slow viewers cannot block the writer. | B05 | T02 T04 T05 |

## Agents and attention

| ID | Stage | Feature | Surface | Interaction → result / recovery | Requires | Scenarios |
|---|---|---|---|---|---|---|
| C01 | 2 | Honest program status | Task row → Activity | Inspect state, source and observation age. Use explicit reports over guesses; unknown stays a working terminal. | B01 | A01 A19 A21 |
| C02 | 2 | One Inbox | Agents → Inbox / Board | Sort by actionable age, preview evidence, resolve once and return. Clear a finished event without settling the task. Neither reading nor changing a project column answers a prompt. | C01 F02 | A02 A03 A13 A16 |
| C03 | 2 | Notifications | Inbox → Delivery | Test an alert, set quiet hours and routing, deep-link to the matching revision. Suppress duplicate/focused notifications. | C02 | A02 A09 |
| C04 | 2 | Harness adapters | Task menu → Start agent | Inspect the installed harness, location and supported controls. Expose a raw terminal if structured chat is unavailable. | B01 | A01 A08 |
| C05 | 2 | View or hand off | Work → Continue in… | Label same-session switches versus bounded copies. Preview omitted context and keep the source intact on failure. Retain visible device context, not authorization. | C04 | A05 R11 |
| C06 | 2 | Context composer | Work → Add context | Bind “this” to the originating selection at Send. Show an editable chip; disambiguate only where needed. Preview exact outbound fields per recipient. | C04 B06 | A04 A05 W16 W18 |
| C07 | 2 | Queue and steer | Composer → Delivery | Queue by default. Explicit steering targets the active run; hold incoming automation while a human types. Uncertain sends remain inspectable. | C06 | A04 A16 A17 A19 A21 |
| C08 | 2 | Turn timeline | Work → Turn menu | Expand tool evidence, fork, edit or inspect checkpoint. Show file effects and conversation effects independently before rewind. | C04 | A05 W03 |
| C09 | 2 | Single-use decisions | Inline request / Inbox | Show literal action, scope and issuer; allow once, deny or cancel. A stale second answer shows the winner instead of acting again. | C02 G01 | A03 A19 |
| C10 | 2 | Helper tree | Work → Delegate | Preview adapter, brief, role, base, owner and tree limits. Open each managed child in a pane or tab, trace replies and failures to its parent, preview orphaned services before stopping. | C04 F02 | A06 A18 A19 |
| C11 | 2 | Exact resume | Recovery → Conversation | Restore the exact native history paused. Verify account, workspace and effective approval policy. Never auto-continue or pick the latest session by directory. | G02 C04 | A08 T07 T11 T18 T19 T21 |
| C12 | 2 | Usage and limits | Activity → Usage | Show observed usage and reset time by account. Pause on unknown cost or limits; confirm a change of payer. | C04 | A07 |
| C13 | 6 | Voice | Composer → Microphone | Pick route, show recording, preview editable transcript and stop on loss of authority. Playback and recording are separate. | C06 | R06 |
| C14 | 2 | One prompt, many harnesses | Parent prompt → child tabs | Enter one request, including model and effort per reviewer. Launch eligible independent assignments automatically. Keep the parent, show actual routes, receipts and missing assignments. Retry individually. | C10 C12 C09 | A10 A11 A18 A22 W13 |
| C15 | 2 | Peer messages | Normal agent prompt → inline receipt | Ask for a task or session by name. Send to a unique authorized peer without a separate form. Clarify collisions inline, expand the receipt, open the source and reply without keyboard access. Linked hosts qualify in Stage 4. | A08 C04 C07 F01 F02 | A16 A17 P01 A20 A21 A22 |

## Code and delivery

| ID | Stage | Feature | Surface | Interaction → result / recovery | Requires | Scenarios |
|---|---|---|---|---|---|---|
| D01 | 3 | Checkout strategy | Space → Projects → Workspace | Choose shared, worktree or copy; preview base, dirty files and barrier. Suppress repeated create while provisioning. | A03 | W01 |
| D02 | 3 | Multi-root tasks | Project → Roots | Select repositories and per-root policy. Show partial completion and recovery for each, not one green summary. | D01 | W02 |
| D03 | 3 | Setup and cleanup | Project → Recipes | Diff trusted local vs suggested setup, preview costs and hooks. Retry only failed steps; keep commits and history independent. | D01 | W01 W06 |
| D04 | 3 | Files and editor | Workspace header → Files | Open a resizable tree beside the tab. Follow or pin a checkout. Preview, keep, quick open, edit and reveal externally. On competing save show both versions and preserve the unsaved buffer. Require a verified remote editor route for a remote folder. | D01 | W02 W03 R12 W11 W12 |
| D05 | 3 | Artifact viewer | Files → Preview | Resolve a scoped handler, open raw or rendered, bound large content, preserve location on Keep and require explicit active-content trust. Compare stable selections, not row numbers. | D04 | W03 R04 W15 W16 W19 W22 P13 |
| D06 | 3 | Integrated browser | Browser → Profile → Inspect | Open independent profiles, inspect the visible page, manage downloads and attach revision-linked evidence. Grant control to one agent and take it back. | C06 D05 | W03 W14 A04 P10 P11 |
| D07 | 6 | Device testing | Preview → Devices | Choose real host and device, inspect owner and access, reset or release it. Unsupported platforms explain the missing capability. Display device owner after handoff and offer image-only capture. | D06 E01 | R06 R07 R11 |
| D08 | 3 | Diff and comments | Workspace header → Changes | Toggle a Git tree beside the tab. Jump to a hunk or reveal in Files. Select turn, base or index, comment on ranges and route feedback. Mark an obsolete anchor rather than posting to a wrong line. | C08 D01 | W03 W04 W11 W12 |
| D09 | 3 | Selective commit | Changes → Staged | Review the exact staged set, edit message and commit. Stop on index drift, preserve others' edits and separate push. | D08 | W04 W12 |
| D10 | 3 | Branch operations | Branch switcher → Graph | Preview refs and protected work, continue or abort conflicts. Block removal when dirty, locked or still owned. | D01 | W05 W06 |
| D11 | 3 | Publish and watch | Changes → Publish | Confirm target and stack, publish with per-step receipts, reconcile before retry, wake only for new review or CI evidence. Explain readiness ordering and any missing check. | D09 D10 | W04 W05 W09 |
| D12 | 7 | Trackers | Project → Issues | Choose issue sources, then launch target. Show a separate receipt for optional board sync. Hide unsupported transitions; never turn read access into write access. | D11 A04 | W05 W10 P03 |

## Remote and devices

| ID | Stage | Feature | Surface | Interaction → result / recovery | Requires | Scenarios |
|---|---|---|---|---|---|---|
| E01 | 4 | Machine book | Machines → Add | Verify endpoint and version, then connect. Diagnose per-host unavailability without blocking other hosts. | G01 B04 | R07 T07 |
| E02 | 5 | Pair and share | Machines → Share | Select viewer scope, audience and expiry, show route and revoke. New devices never acquire the keyboard by observation. | E01 C09 | R07 R10 P12 |
| E03 | 5 | Place and relocate | Move tab or Space → linked machine / Machines → Add → Replicate Gentrix setup | View remotely, continue eligible work, hand off a Bay group or stage a whole setup on a new machine. Preview dependencies and omissions. Verify recovery, stage deltas and rehearse offline. Fence moves; copies get new identities. | E14 K09 | W08 P05 R12 R13 P12 R14 R15 R16 R17 |
| E04 | 4 | Path picker | Terminal → Go to / Insert | Browse the emitting host, insert shell-safe text or open there. Reject controls; forget individual recents. | E01 B06 | R03 |
| E05 | 4 | Remote drop | Composer or Terminal → Drop | Resolve original target, stage bytes or quote local path, show progress. A completed upload awaiting insertion cannot retarget itself. Distinguish model vision, staged bytes and publishable attachments. | E01 C06 | R04 R05 W09 W17 W22 |
| E06 | 4 | Open on viewer | Link menu → Preview / Open | Pick a viewer, protect edited downloads and close short-lived callback routes. If ambiguous, ask rather than opening on another person's screen. | E05 E08 | R02 R06 |
| E07 | 4 | Bulk file transfer | Files → Transfer | Preview manifest, conflicts, policy and quota. Stage before completion and recover a partial transfer without overwriting silently. | D04 E05 | R04 R05 |
| E08 | 4 | Open localhost | Terminal link → Services | Resolve host, listener and port. Allocate an alternate on collision, preserve URL and show viewer/route lifetime. Copying text is inert. | E01 | R01 R02 P12 |
| E09 | 4 | Managed forwards | Services → Routes | Inspect scoped direction, destination and expiry. Reclaim or close an orphan only after verifying ownership. | E08 | R01 R07 |
| E10 | 6 | Remote audio | Services → Audio | Expose device and owner, require permission, indicate active capture and stop on interruption. | E02 | R06 |
| E11 | 6 | Phone and tablet | Phone → Inbox / last pane → switcher | Read and draft locally, recheck the exact target after wake. Keep raw input separate from drafts; take control and resize independently. Qualify a narrow reader and writer before the full mobile release. | B04 E02 | T03 A04 R06 R18 R19 |
| E12 | 4 | Stale connection | Task banner → Recovery | Keep last output scrollable and timestamped. Revalidate generation, ownership and routes before accepting input. | E01 G02 | R05 R07 |
| E13 | 6 | Platform integrations | Machines → Compatibility | Inspect shell, path mappings and platform matrix. Expose unsupported shortcuts and host services separately. | E01 B05 | T09 R08 |
| E14 | 4 | Machine topology | Machines → Map / List | Find a host, inspect routes and repair the failing leg. Choose local eligibility separately from service shutdown. Explain when no target qualifies. Sharing and automatic placement are separate Stage 5 actions. | E01 E12 A03 | R07 R12 R13 |

## Control and extension

| ID | Stage | Feature | Surface | Interaction → result / recovery | Requires | Scenarios |
|---|---|---|---|---|---|---|
| F01 | 1 | Scriptable operations | Palette → Show operation / CLI | Copy scoped window, space, tab or pane IDs. Preview and apply background layout operations without transferring input. Discover live verbs and version mismatches. Print commands without authority; check message recipient and grants again at delivery. | A08 | T06 P01 P09 A16 W16 P13 |
| F02 | 1 | Watch and wait | Activity → Watch / CLI | Watch from a cursor, wait for actual child or object close, surface gaps distinctly and reconcile without stealing focus. | F01 | P01 T06 A18 T11 |
| F03 | 4 | Scripting | Automation library → Scripts | Choose execution location, review grants and bind an event. No client, timeout and empty reply have different outcomes. | F02 C09 | P01 P04 P11 |
| F04 | 2 | Skills and MCP | Settings → Integrations | Inspect resolved tools and sign-in per host, task and harness. Preview import, disable or revoke separately. Never copy grants to another host. | C04 F01 | P04 P08 A01 A21 P11 |
| F05 | 5 | Schedules | Automation library → Trigger | Preview next occurrences, delivery and cost. Choose missed-run behavior and collapse duplicates. | F02 C12 | P02 |
| F06 | 5 | Durable workflows | Automation library → Runs | Trace a job graph, stop at gates and reconcile uncertain effects before retry. Keep cancelled and completed distinct. | C10 F05 | P02 A06 A20 W13 P11 |
| F07 | 7 | Resident bots | Automation library → Bots | Set persona, memory, owner and restricted work scope. Reassign jobs explicitly and retain auditable handoffs. | F06 | P03 |
| F08 | 7 | Connectors | Automation library → Channels | Choose account, room and audience, preview outgoing data. On disconnect distinguish local removal from external uninstall. | F07 | P03 |
| F09 | 7 | Extension gallery | Settings → Extensions | Preview grants, install a pinned revision and roll back on failure. Disconnect an embedded app without losing layout. Explain external-only support. Retain built-in safe mode. | G04 F01 | P04 R09 P13 W22 |

## Reliability and original combinations

| ID | Stage | Feature | Surface | Interaction → result / recovery | Requires | Scenarios |
|---|---|---|---|---|---|---|
| G01 | 1 | Independent keeper | Machines → Runtime | Inspect keeper and node separately. Prove unrelated agents and their input survive a scoped loss. Explain shared failure boundaries. | — | T01 T07 T16 T18 |
| G02 | 1 | Cold recovery | Inspector → Recovery | Restore exact per-machine placement and paused history after OOM, crash or reboot. Show gaps, intentional ends and missing volumes. Reconcile before a reviewed new attempt. | G01 | T07 T08 T11 T18 T19 T20 T21 |
| G03 | 1 | Retention and privacy | Settings → Storage / Privacy | Preview retained data, export redacted diagnostics, restore or purge explicitly. No plaintext fallback when storage fails. Review diagnostic evidence separately from an outgoing issue. | G01 | T08 P06 P07 |
| G04 | 1 | Portable configuration | Settings → Profile | Show resolved keys, revision diff and unresolved local targets. Activate atomically or retain last good profile. Coordinate fleet upgrades with per-host progress. | G01 | R08 R09 P07 P10 |
| G05 | 1 | Resource pressure | Machines → Resources | Attribute memory, disk and process costs. Show enforced agent and build limits. Warn on sustained RAM, swap or stall pressure. Evict caches first and maintain emergency stop. | B10 G03 | T04 T08 T16 T17 |
| K01 | 1 | Return ticket | Back / Forward | Restore private viewport, draft and filter across jumps; a missing origin opens retained history. | A06 | A09 |
| K02 | 1 | Recovery card | Inspector → Recovery | Show the interruption reason and recoverable state in the original pane. Separate process, file, provider and backup evidence. A successful commit never proves backup freshness. | G02 | T07 T18 T19 T20 T21 W06 |
| K03 | 1 | Explain an action | Context menu → Explain | Inspect effective target, event, limits and operation without exposing a grant; show the applicable undo boundary. | F01 | P01 R01 |
| K04 | 1 | Setup fingerprint | Settings → Compare setups | Compare portable intent independently of local readiness. Bind a missing slot without changing the shared layout. | G04 | R08 R09 |
| K05 | 2 | Exact bookmarks | Search → Import map | Preview stable route IDs; focus existing without starting. If the pinned target is missing, request a local rebind. | A02 C11 | A08 R08 |
| K06 | 3 | Bay bridge | Terminal → Bay / Bay console / Customize → Bay | Follow Bay preferences unless overridden. Show file mode, storage and protection separately. Preview direction and generation; reject stale plans and isolation downgrades. Keep detached jobs. Checkpoint before stopping after verified-empty grace. Distributed ownership waits for E03. | D01 D08 | W07 W08 T13 |
| K07 | 2 | Gents bridge | Work → Native request | Link agent session and decision issuer. Reconcile external decisions before rendering actionable controls. | C04 C09 | A03 A08 |
| K08 | 1 | Local document catalog | Settings → Data health | Show saved state versus live keeper. If catalog is unavailable, typing and stopping survive; privileged mutations wait. | G01 | T07 T08 |
| K09 | 5 | Selective replication | Machines → Shared data | Choose authorized records, inspect receipt per peer, expose rejected updates separately. Never promote an offline replica by timestamp. | K08 E02 | P05 R10 |
| K10 | 7 | Bounded proposals | Extensions → Pack details | Show publisher, build, limits and proposed changes. Require distribution clearance and host validation; pack failure leaves the shell usable. | F09 | P04 P06 |
| K11 | 3 | Evidence tray | Selection → Ask / Compare · Work → Add context | Pin at Send or explicitly Follow. Compare across places, review each item and destination, return to exact cited evidence or show why it is stale. | C06 D06 D08 | W03 A05 W16 W18 W19 W22 |
| K12 | 2 | Review budget | Delegate → Limits | Bound concurrent writers and group reviewer evidence by decision. Missing or conflicting reports stay visible. | C10 C12 | A06 A07 |
| K13 | 2 | Magnetic panes and Focus | Pane header → Arrange / Focus → Add | Hold and drag to split or swap. Focus starts read-only. Require clean explicit handoff. Exit preserves the set; Clear returns editors and restores hidden originals. Cross-host control also requires E01 and E12 in Stage 4. | A06 B02 B04 C01 | A09 A12 A14 A15 T03 |
| K14 | 2 | Gather and Release | Projects → Gather | Compare existing views, not new delegates. Pick a project, waiting requests or individuals. Release restores the original desk. Revalidate any missing source. | K13 K01 C02 | A12 A13 R13 |
| K15 | 3 | Investigation tab | Normal agent prompt → Open investigation | Assemble results beside authorized views. Show origins and blockers, keep a result or the tab, protect running and edited work on dismissal. | B02 B09 C14 F01 K06 K11 K13 | P09 W18 W20 W21 |
| K16 | 1 | Workspace motion | Customize → Appearance → Motion · All tabs → Parked | Preview cursor shadows, whole-tab folding and recovery, confirmed end and Space entry. Honor reduced motion, protect private pixels and reconcile interruptions. | B02 B07 B09 B10 | T09 T12 T14 T15 |
