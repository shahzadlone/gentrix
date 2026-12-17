# Keel · build and acceptance plan

**Product boundary:** a terminal multiplexer with an included agent workbench. Not a model provider, a second copy of Gents, a replacement Git forge, a new sandbox or a VM scheduler required for typing. This is a design and experiment package. There is no released Keel runtime here. [Inventory](FEATURES.md) defines scope, [product](design/product.md) defines interaction, [architecture](design/architecture.md) defines ownership, [profiles](design/profiles.md) defines portability. Code observations are linked from [research](README.md).

**[Delivery ledger](design/landing.md)** assigns every master ID a named surface, interaction, prerequisite graph, target stage and scenario IDs. **[Decision explorer](design/feature-map.html)** connects the source records to those requirements, including conditional integrations and explicit non-adoptions. Stage 0 proofs precede qualification. An implementation still needs platform evidence before its status can change from specified.

## The first experience to build

Start in a Linux folder with zero config. Open a shell and a long-running build side by side. Give one task to an already installed Gents or OMP, with the execution boundary visible. Leave, detach every view, reopen the exact run, see which request needs help, inspect output, give one response and get back to the build. Open a second worktree, review **one selected change** without consuming unrelated changes. Reproduce the layout from a dotfile on a second machine whose destinations are not yet approved. Repeat inside an approved Bay Draft: see which files would leave and which would not. A fresh installation must not need a model account to complete the shell path.

This vertical slice forces the important seams early. It is not the full release. Do not declare parity while a feature depends on an untested platform, a mock adapter, a project-specific shortcut or an unapproved license.

## Delivery sequence

Milestones are dependency and evidence gates, not calendar estimates. Every capability family has a home. The first daily-use release requires stages 0–4 with their applicable gates; optional integrations remain explicit deliverables, not silently assumed dependencies. Claims of all-platform/full parity require all applicable stages. A feature may have an early thin path and later qualification.

| Stage | Ownership / scope from the inventory | Exit evidence, including failure |
|---|---|---|
| 0 · irreversible choices | Protocol, VT/renderer and platform owners. B04–B05, B10, G01, K08. | Minimal PTY echo/editor, attach snapshot and delta, second client, input owner, private Defra catalog, one reproducible package. Compare native VT API versus grid fallback, process keeper versus single daemon. Test parser continuation and control-node replacement. Resolve dependency/redistribution constraints before committing a toolkit. |
| 1 · durable local shell | Runtime + clients. A01–A02, A06, A08, B01–B10, F01–F02, G01–G05, K02–K04. | Real terminal, CLI and usable desktop/TUI. Keyboard, mouse, layout history, search, copy, settings, hot reload, accessibility, reconnect, keeper survival and explicit cold recovery. Reproducible dotfile on two fresh users. No provider or online dependency. |
| 2 · attention and agents | Integrations + design. A03–A05, C01–C12, C14, F04, K01, K05, K07, K12–K14. | Plain CLI, reporting program and one typed Gents integration. Exact native session links, questions and approvals, one-prompt cross-harness delegation, bounded helpers, provider matrix, real multi-agent interruption study. Test local magnetic links and reversible Gather separately from new launches. No blind auto-resume. Demonstrate repair when an adapter disappears. |
| 3 · ship the change | Workspace + review. D01–D06, D08–D11, K06, K11. | Worktree and Bay in separate runs. Safe setup, compare, annotate, preview, select, publish and recover; preserve another writer's edits. Demonstrate raw editor and integrated browser from the same task. Evidence of supported Bay versions and unsupported-mode refusal. |
| 4 · remote daily driver | Connectivity + clients. A07, E01, E04–E09, E12, E14, F03. | Two real hosts and a narrow second viewer, SSH and headless service, host labels, paths, upload/download, localhost, manual routes, service loss, UI/CLI event parity. Repeat K13–14 across hosts. Verify topology, remote-only placement and a non-loopback slow link. No relay required. |
| 5 · distributed workspace | Identity + fleet. E02–E03, F05–F06, K08–K09. | Independent devices and disks, admitted document replication, denied peers, selective sharing, controller revocation, recovery from ambiguous delivery, protected relocation. Scheduled jobs and workflows survive orchestrator replacement without blindly duplicating effects. |
| 6 · additional surfaces | Platform, accessibility and devices. C13, D07, E10–E11, E13. | Native macOS, Linux, Windows/WSL and qualified BSD headless path; browser, iOS/Android and tablet acceptance. Audio, voice, extensions, simulator and mobile-device work behind actual host checks. Publish degraded paths and parity gaps, not generic platform checkmarks. |
| 7 · extensibility and teams | Packs + operators. D12, F07–F09, K10. | Documented API, themes and mods, jobs and bot connectors, pack admission/update/rollback, signed provenance, bounded proposal execution and policy ceilings. Legal review, operator guide, upgrade/downgrade drill and usable offline rescue mode. |

**Parallel discovery before Stage 1:** verify Windows console lifetime, mobile background limits, accessible rendering, Gents/Bay version compatibility and whether a public terminal library exposes enough snapshot state. If a required primitive is absent, use the documented grid path or qualify a different engine before building dozens of surfaces over it. Do not extrapolate Rex's private implementation or timings.

## Engineering sequence inside the first slice

1. Freeze a protocol fixture for identities, incarnation, size ownership, snapshot cut, capture range, event cursor, disconnect, decisions and cancellation. Write the reference transition model first. Define exact terms for `running`, `unknown`, `exited`, `view closed`, `retained` and `resumed`.
2. Implement a Linux PTY keeper and private endpoint. Child group supervision, exit/signal receipt, byte sequence, bounded journal, alternate screen and server query responses. Exercise plain shell, editors, pager, REPL, nested tmux, TUI agent, detached background writer and empty environment.
3. Implement the node operation dispatcher and single-owner embedded Defra document store. Pin a mutually tested revision set; no Gents database sharing. Journal mutation intent before external effects. Snapshot authoritative inventory, attach with a cursor, project task lists and handle compaction. Gate destructive effects by current target generation.
4. Build CLI before wiring the GUI: create, list, attach, move, wait, capture, signal, close view, stop run, inspect receipts and explain target. Add the minimal desktop work surface and TUI fallback from the same schemas. A headless script must be able to recreate the user's split and inspect the real output.
5. Load a built-in profile through the same validator as a portable file. Export, round-trip, migrate and restore. Separate private bindings. Exercise themes, key tables, keyboard layout and reduced-motion modes against actual rendering.
6. Connect status, attention, Gents and arbitrary CLI tiers. Verify hidden decisions, replay, prompt arbitration and draft protection. Then integrate workspace/review and real Bay CLI. No use of the stopped-only batch interface for PTY attach.
7. Run destructive and interrupted cases **only** on disposable projects and test accounts. Record host, OS, versions, command, input sizes, evidence, latency distribution and failure category. An unavailable dependency is a blocked gate, not a successful smoke test.

## Experiments supplied in this project

| Experiment | Run from project root | What it can and cannot establish |
|---|---|---|
| Profile comparison | `python3 lab/probes.py Portability` | Same parsed intent across different bindings; unavailable destination remains missing; order changes digest; reject wrong schema, broken layout ratio, duplicate identity and missing layout. Does not implement profile activation, UI rendering or full schema validation. |
| Host mechanics | `python3 lab/probes.py HostProbes` | Real Linux PTY child survives closing a duplicate view descriptor while master retained; two Git worktrees keep separate files but share registry; loopback collision leaves the first socket intact. No transport, terminal emulator, Bay, production supervisor or tunnel is exercised. Uses a temporary Git repository with orphan worktrees, not the working project. |
| Ordering model | `python3 lab/interleavings.py` | Enumerates two competing decisions, one replay and replacement. Compares ID-only deduplication with serial revision check. Checks every snapshot cut and chunk split of a small UTF-8/VT byte stream with repeated chunks and an explicit gap. Not proof of a distributed lock, emulator semantics or network correctness. |
| Interaction study | Open [studio.html](design/studio.html) in a browser, no build. | Inspect two waiting tasks, allow/decline/undo a study choice, review a Draft, search, regroup, switch layout, inspect collision and read stale output. Synthetic scenarios only. No command, network request, provider action, Git change or authorization is sent. |
| Plan coverage | `python3 lab/build_map.py --check` | Check per-record decisions, stage order, dependency cycles, valid scenario references and the generated offline data. Does not verify the proposed product. |

Reproduce with Python 3.11+, a recent Git with `worktree add --orphan`, `/bin/sh` and local loopback available. Tests use no agent accounts. The inventory is an evidence snapshot, not generated measurement data. The tests below are future release gates unless listed as supplied experiments above.

## Acceptance matrix

**Navigation gates.** [Comparison and dependency audit](research/comparisons.md#c3--t3-code-vs-orca-after-a-month) · [Gather](design/spaces.html#gather) · [Magnetic panes](design/spaces.html#magnetic) · [Machine map](design/spaces.html#machines). The studies exercise fixtures, not acceptance of a live host. Run local A12–13 in Stage 2 and repeat after adding transports. W10 starts with local checkouts in Stage 3; its external sync leg waits for D12. R13 tests manual placement in Stage 4 and automatic placement in Stage 5. P08 tests tool grants in Stage 2, second-host copy in Stage 4 and bot isolation in Stage 7.

Each scenario has an observable oracle. Run every relevant row on the native product; replay representative cases across CLI, TUI, desktop and phone. Preserve failing traces with consent and redaction.

### Terminal truth and survival

| Case | Workload / fault | Must observe |
|---|---|---|
| T01 | Client window closes during a build; CLI waits; attach again | Same child identity and epoch, output continues, correct final exit and no double launch. |
| T02 | Two observers join mid-UTF-8, OSC, cursor query, synchronized update, alternate screen or resize | Same canonical grid once caught up; no doubled terminal replies or historical side effects; selection independent. |
| T03 | 240-column editor, phone viewer, monitor disconnected, font zoom, split divider dragged rapidly. Link panes from two hosts, disconnect one and remove its link. | Only authorized resize changes PTY geometry. Zoom/return retains logical split and active window on-screen. Only the disconnected view goes offline. Unlink never stops the source. Reconnection never steals focus or follows a replaced occupant. |
| T04 | Noisy logs on 29 panes and active editor on one; slow consumer, full send queue | Responsive typing, fair scheduling, explicit resync marker; no unbounded queue or silent missing data. |
| T05 | Idle visible, idle detached, output-only and input-without-echo processes | Measure each cost separately. Park and unpark preserve cursor, scrollback, palette and child; no repeated wake from polling. |
| T06 | Child exits before `wait`; kept terminal, closed terminal, failed exec, termination signal, timeout | Distinct outcomes. Waiting for a child is not waiting for a tab. Cancellation confirms actual exit before releasing ownership. |
| T07 | GUI crash, node restart, keeper failure, sleep, logout and host reboot during a checkpoint with local and remote work | Prove live continuity independently. After reboot recover the last complete layout, IDs, focus, saved-through times and gaps; local output is read-only. Verify remote keeper or show unknown. Exact resume starts a new attempt; no replay of shell history, queued input, approvals or uncertain effects. |
| T08 | Quota exhausted, truncated snapshot, lost key, incompatible schema, invalid restore profile | Preserve evidence, enter recovery, keep stop available. No plaintext fallback or silent data reset. |
| T09 | Two nested multiplexers, IME, wide graphemes, combining marks, emoji, RTL labels, keyboard-only and no mouse | Composition and literal key passthrough, correct column selection, readable focus, no redraw tearing on detach. |
| T10 | Live close grace, hidden job emits output, same tab moved to another session, undo after expiry | Explicit still-running state, stable identity within host, streams reattached, session-sensitive resources re-evaluated. Expired undo cannot imply resurrection. |

### Agents and human attention

| Case | Workload / fault | Must observe |
|---|---|---|
| A01 | Plain CLI, OSC reporter, typed agent, renamed executable, wrapper and nested TUI | Status provenance and confidence; raw shell stays usable. Startup idle does not count as completed work. |
| A02 | Thirty active tasks, two hidden approvals, one failure, duplicate events, quiet hours and snooze | One count per request, oldest eligible request reachable within two actions, no notification flood or silent disappearance. A pinned worker stays visible. A question breaks through a folded Working group; late merge events cannot hide active children. |
| A03 | Phone approves while desktop declines, then reconnects; request edited or withdrawn | At most one issuer decision per revision, losing device learns final outcome, stale grant cannot affect replacement request. |
| A04 | User halfway through multiline prompt; automated parent note arrives; disconnect after submit | Draft intact, no injected keystrokes or duplicate send. Distinguish pending, accepted, unanswered, cancelled, failed and unknown. Background send opens a fresh empty draft; a late acknowledgement does not replace it. |
| A05 | Long thread, model switch, context cap, unsupported attachment and side question | Preview included and excluded history. Preserve original thread, distinguish bounded handoff from same-session view. |
| A06 | Gents or Pi requests two dependent helpers across adapters in a split and tab; unavailable adapter, failed child, simultaneous recursive launches, hung subprocess and independent server | Only supported launches proceed. Show child IDs, parent links, selected brief, attributed requests and missing replies. Reject cycles, privilege escalation and shared depth, count, concurrency or cost overruns before dispatch. Retry cannot duplicate a child. Closing a view leaves work intact; cancellation reports owned descendants, timeout and independent survivors. |
| A07 | Rate limit while asleep, provider unavailable, model or account changed, unknown price | Stop and explain billing/authority change; no automatic account substitution. Show unknown, not zero. |
| A08 | Two native sessions same directory, stale pinned ID and obsolete resume args | No newest-by-directory guess. Offer exact verified session, fork or manual open. No reconstruction of a privileged or transient shell. |
| A09 | Two machines with identical space and agent names. Fold one, jump to its agent, then Back. Repeat from search, deep link and notification, including after closing the origin. | Unfold and focus only the resolved space, tab and pane. Restore original draft, zoom, filter and anchor or archived evidence with a clear gap. Navigation cannot restart an agent. |
| A10 | One Codex parent at medium effort requests GPT-6.1 Sol high in Codex, Muse Wonder Full xhigh in Muse, Gemini 4 Argon in Antigravity and Sonnet 5.5 in Claude. Repeat from Gents and Pi on qualified hosts. | One send, four concurrent sessions under one parent, no manual preparation of tabs. Each has its own brief, verified instance, requested/effective settings, checkout, session ID and controls. Parent remains unchanged and waiting after its turn ends. Reports arrive out of order and disagree: preserve each source and synthesize with attribution. These names are fixture labels, not availability promises. |
| A11 | One instance signed out, one launch reply lost, another asks for approval, one finishes. Interrupt, reconnect, then repeat the brief in another project. | No invented sign-in or substitute payer. Reconcile request and native session IDs before retry. Distinguish unsent, unknown and live. Reopen only the missing assignment; preserve completed results and route approvals to the correct child. Neither prompt text nor a shared directory enforces read-only. Second project is a new authorized peer, not a fifth child. |
| A12 | Keep a selected draft and private scroll anchor. Preview, cancel, drop on four edges and reposition the same agent. Gather by project, attention and custom selection, including an already linked child. Release via keyboard and pointer. | One source per tile, no duplicate charge, input, resize or acknowledgement. Preserve exact prior pane, selection, filter, links and viewport. A disappeared source gets a gap, never a substituted job. |
| A13 | Fold both sections. Move a project between groups while a nested agent asks a question. Clear activity, settle a finished sibling, close a tab, then restore with one host's history incomplete. | Show the request once even when hidden. Keep delivery state independent of agent state. Restore the exact target or retained history. Mark partial counts and retry only the failed page. No settlement, stop or delete by navigation. |

### Files, worktrees and review

| Case | Workload / fault | Must observe |
|---|---|---|
| W01 | Two rapid creates, dirty parent and unrelated staged edits, duplicate branch name | One result per intention; display conflicts, no auto-stash, reset or unrequested setup hook. |
| W02 | Multi-root task with stale submodule, sparse directory, symlink, ignored secret and external sibling | Per-root plan and results, explicit exclusions and no unintended shared writes. |
| W03 | Agent and external editor save same file, rename during review, binary and huge generated diff | Version conflict, non-lossy recovery, bounded preview, stale anchor marked; preview truncation never narrows the actual disclosed scope. |
| W04 | Stage one hunk while someone else edits another; hook rejects; network drops after PR created | Preserve other edits, re-read index, show step receipt; reconcile before retry. No duplicate publication or implicit stage-all. |
| W05 | CI fails twice on same revision then succeeds after rebase; branch is part of stack | Coalesce duplicates, correlate head, keep discussion, never report an obsolete check as current. |
| W06 | Remove locked worktree with unpushed commits and active terminals | Preview dependencies, prevent destructive default, offer archive and verify restore. |
| W07 | Bay Process Draft, Live, missing barrier, batch requested while running, lost receipt, host changes after Apply preview | Correct interactive vs batch path, fail closed on unsupported mode, reconcile receipt, renew stale plan, never replace with unconstrained local shell. |
| W08 | Trial gets selected files; conflict on import; transfer interrupted after source retirement | No parent identity inherited; typed results and explicit disposition. No second writable original; independently verified recovery path. |
| W09 | Paste an image, request PR reuse, revoke upload authority and change the PR head during readiness sorting | Show model input and scoped bytes independently. No upload on revoked authority; recheck audience and digest. Stale checks or unknown blockers cannot appear mergeable. |
| W10 | Ask a question without a project, then pick an issue from one host and create an isolated worktree on another. Reorder project groups, move the card twice with optional tracker sync and ungroup. | No checkout or setup for scratch. Preserve both checkout identities and histories. Show ticket source and execution host. Skip stale or unauthorized transitions; report remote sync separately. No file deletion on ungroup. |

### Remote conveniences and portability

| Case | Workload / fault | Must observe |
|---|---|---|
| R01 | Two places expose 5173, local listener already present, one service restarts on another port | Correct host, mapping and URL; existing local service untouched; never reuse stale listener identity. |
| R02 | Link copied vs clicked, IPv6 loopback, path/query/fragment, multiple listeners, callback, invalid certificate or hard-coded origin | Copy inert, click routes deliberately, disambiguation when needed, explain incompatibility, close temporary route. |
| R03 | Remote path with quotes, spaces, combining marks, line suffix, wrapped output; picker vs insert vs copy | Host-correct metadata and escaping, no execution, correct file/line. Hidden control characters refused for insertion. |
| R04 | Drag local screenshot, file list and directory into local shell, remote agent and restricted guest | Path vs byte transfer chosen correctly, clear destination, no unsupported route, quota/cancel/expiry and collision-safe completion. |
| R05 | Disconnect after upload before insertion, focus switches, download conflicts with edited copy | Recover exact transfer; never paste into a different task. Existing copy preserved. |
| R06 | Remote open with two viewers, mobile browser in background, audio or clipboard permission denied. Interrupt a guided preview mid-narration, edit the recap and return. | Choose the correct viewer, explain route lifetime, provide manual alternative and release sensitive resources. Stop narration and automatic steps on interruption, halt capture on loss of control, save one approved recap, leave other viewers and existing browsers untouched and restore the original draft. |
| R07 | VPN route changes, stale hostname, unsupported server version, expired invitation, revoked controller | Only affected host dims; cached text remains scrollable. Diagnose without switching identity. No input from stale owner. |
| R08 | Identical dotfile, two clean homes, different local paths, missing target, unavailable theme and small display | Same intent fingerprint and logical order; report missing dependencies. Rebind locally, no private setup or grant travels. |
| R09 | Bad TOML save, simultaneous external edit, symlink-managed file, shortcut hides escape, profile downgrade | Retain last good config; show exact conflict; safe mode and rollback remain reachable. |
| R10 | Device offline during profile changes, concurrent reordering, peer removed during transfer | No automatic overwrite of conflicting intent, no new shared grants, revoked channel closed, already delivered data accurately reported. |
| R11 | Change harness with a remote simulator open; incoming harness lacks control. Capture an app without accessibility permission. | Preserve view and device identity; no inherited input, restart or fresh lease. Offer image-only preview before attaching. |
| R12 | Place a new task with one stale host, add a checkout to a second machine with ignored files and open its editor without SSH access | Explain eligible hosts and override. No silent migration or secret copy. Preserve source task; report clone and file transfer independently. Explain unavailable editor, never open a lookalike local directory. |
| R13 | Compare map and keyboard list. Disable local launches, drop a route while gathered, disconnect every remote, restore one with a replaced process. Try automatic placement with stale telemetry, an inaccessible reference and an attachment. | Preserve existing local work. No silent fallback, substitution or migration. Explain unavailable routes and preserve directional grants. Revalidate the intended machine, account, checkout and context at send. No eligible target means no launch. |

### Automation and operation

| Case | Workload / fault | Must observe |
|---|---|---|
| P01 | Subscribe during snapshot; reorder, duplicate and compact events. Rename and move identically titled spaces, tabs and panes; replace a recipient or revoke access mid-delivery | Apply snapshot then higher contiguous sequences, expose gaps, bounded catch-up and no false seen state. Same-place IDs persist; copies differ. Reject ambiguous, stale and unauthorized destinations. Duplicate messages yield one attributed delivery and no keystrokes. |
| P02 | Workflow crashes after external effect, webhook duplicates, DST gap and repeated hour, laptop wakes late | Explicit misfire policy, stable occurrence ID, human reconciliation of unknown effect, no accidental double run. |
| P03 | Bot removed while queued, channel membership changes, stale connector, delayed reply | Preserve audit and scope, no delivery to changed audience, separate provider uninstall from local disable. |
| P04 | Broken theme/mod, hung pack, incompatible update, unsupported app surface, embedded app changes origin or loses access during a call | Quarantine, explain missing action and allow rollback. Reject pending and future calls, end streams and return input to host. No automatic external launch. Preserve shell, stop, layout and local settings access. |
| P05 | Local document succeeds, remote admission rejected; peer filter differs from policy; concurrent handoff | Show local vs replicated receipts. No access from filter alone, no stale writer recovery from catalog alone. |
| P06 | Airplane mode on first launch, revoked telemetry, support export, upgrade while active | Basic shell functional, no required network or analytics, inspect redaction, drain/rollback without disguised interruption. |
| P07 | Upgrade a client, providers and servers while one is busy and one offline. Generate a support issue after partial failure. | Preview interruptions, skip and explain, retry only failed targets, client last. No diagnostics leave without redaction review and an independent send. |
| P08 | Configure a shared tool, override it in one project, disable one consumer, copy the definition to a second host and revoke bot access. | Show effective definition, process owner and supported sign-in path per consumer. No copied sign-in or grant. Distinguish disabled, failed and signed out. Unrelated authorized clients and bot-only tools remain unaffected. |

## Measurements to collect, not results

Define a low-end supported laptop, a reference workstation and a remote Linux host; publish build, GPU, fonts, filesystem, thermal state and network shaping. Separate cold start, warm attach, parked wake and reattach with history. Use identical recorded workloads; report p50/p95/p99 and variation, not best runs. Compare direct shell, a conventional mux and each applicable product against the same host. No false cross-platform comparisons.

| Proposed gate | Initial target / decision rule |
|---|---|
| Local interaction | Added p95 input-to-paint over direct terminal ≤ one 60 Hz frame under ordinary load; under flood, publish dropped frames and maximum stall. Measure from real input to presented frame, not enqueue time. |
| Cold / warm | Reference Linux cold shell usable ≤1 s p95; warm local attach to visible viewport ≤150 ms p95. Record shell startup separately. Don't wait for old history or network inventory. |
| Remote attach | At 80 ms RTT, established transport, 10 Mbit/s, 120×40 plain screen and 10k history, target visible and interactive ≤500 ms p95. Also test loss and a large image; report slow tail and bytes. |
| Resources | Test 1/10/100 idle PTYs and 1/4 viewers with fixed history. Separate child RSS, private dirty memory, shared pages, descriptors, CPU wakeups, disk and network. Require stable post-eviction plateau and no leak across 100 attach cycles before setting a platform budget. |
| Human outcomes | Time to hidden request, actions to return, misdirected input, lost drafts, adjacent-hunk accidents, repeated prompts and setup drift. A single unauthorized effect, lost retained edit or duplicate non-repeatable action blocks release. |

## Release ledger and risk register

Every master ID eventually needs owner, supported surface and version, status (`specified`, `prototype`, `verified`, `unsupported`, `blocked`), test artifact, rollback and known limitation. Default today is **specified**. No source-product checkmark is a Keel checkmark. Keep proof for each platform separate. Treat upstream rolling docs, beta APIs, licensed engines, unavailable binary snapshots, unbounded storage, UI clutter, remote bandwidth, false agent states and duplicate authority as release risks with specific gates above. Before distribution: dependency and trademark review, reproducible builds, signed updates, accessible installer/uninstaller, migration/backups, clean-machine smoke and downgrade drill. Never remove user data on uninstall without a separate decision.
