# Runtime contract · Gentrix

Proposed engineering specification, not APIs claimed to exist upstream. [Source research, exact pins and seams](../research/source.md) · [Portable profiles](profiles.md) · [Validation](../PLAN.md).

## Ownership before features

One local Rust node per user/host, independent of windows. Start on demand over an OS-private endpoint. No hosted account or background network listener required. An optional user service keeps it running after login clients leave; the OS may end it at logout, report that explicitly. Prefer a **small PTY keeper** with a private control endpoint per host or isolation domain, surviving a control-plane upgrade. It alone opens/reaps PTYs, owns process groups, serializes input/resize, assigns output offsets, answers terminal queries and keeps bounded recovery state. If the keeper dies do not claim to hold the PTY. Prove the extra process buys upgrade continuity before adding per-pane processes. For Bay-managed programs the *inner* terminal authority stays in Bay.

```mermaid
flowchart TD
  A[Desktop · TUI · Web · Phone · CLI] -->|intent + revision| B[Node: versioned operations]
  G[Gents pack or custom tool] -->|scoped intent| B
  B --> C[DefraDB.rs: documents and receipts]
  C -->|selected documents| D[Authorized peers via PINC]
  B --> E[PTY keeper and terminal state]
  E -->|snapshot + ordered stream| A
  B --> F[Git · Bay · Gents adapters]
  B --> H[Bounded capability packs]
  H -->|proposal only| B
```

The arrow from keeper to client is a logical data stream over an admitted connection, not a public keeper socket. Keep data, control and bulk files separately flow-controlled. The node is not inside every shell write. A disconnected database must not block PTY draining, an emergency stop or locally authorized detachment; freeze new privileged operations and surface unsaved state. If first startup cannot open storage offer an explicitly temporary local shell, not silent replacement of a missing library.

**Rust package direction:** `protocol` (types, capability negotiation, operation schemas) ← `terminal` (PTY and VT-independent state contract), `catalog` (Defra bindings, migrations and projection), `policy` (typed ACP queries), `adapters` (Git, Gents, Bay, provider clients) ← `node` (only composition root) ← presentation and operator commands. Keep reference parsers, golden protocol fixtures and UI rendering independent. Do not create a repository per module. Keep 60 Hz rendering and token streaming out of transactional storage.

## Identity and storage

| Record | Authority, key and mutability | Where it moves |
|---|---|---|
| Project, task, group membership, saved filter | User/authorized collaborators; opaque stable IDs, revision and parent relations. Labels never address a process. | Selected catalog via ACP. Membership edges have IDs; delete with tombstones; break parent cycles in projection and report for repair. |
| Space, tab, pane | Owning node assigns `(place_id, kind, opaque_id)` once, never recycles it. Parent links and occupant bindings are revisioned separately. | Rename, reorder, same-place move and checkpoint restore preserve IDs. A copy, second independent view or cross-place fork gets new IDs. Deleted targets stay missing; ambiguous legacy mappings require repair. |
| Layout template, profile revision | User; immutable normalized document with parent digest. Distinguish named geometry from current cursor. | Dotfile or explicitly published profile, never two automatic writers. Divergent revisions require comparison. |
| Place binding | Local user; maps logical place and slot to verified machine, path/workspace UUID, executable and policy. | Private host state only. Peer discovery advertises only approved display metadata. |
| Run, attempt and terminal incarnation | Host node; `(run_id, epoch, terminal_id)`; node-owned transition sequence. Child PID alone is reusable. | Shared summaries only. Current ownership established by live endpoint, not cached last-write-wins data. |
| Agent link | Adapter; `(provider, installation, native_session_id, root, task)` plus last confirmed turn and resume capability. | Local unless explicitly shared. A request link is not permission to reopen another user's session. |
| Attention item, decision, operation receipt | Issuer owns request; user submits separate decision; actuator owns receipt keyed by operation and input digest. | Minimal authorized projections. Private snooze/read marks per user; unique decisions at issuer, not eventual counters. |
| Artifact manifest | Producer, immutable content digest, size, expiry, source run, classification. | Encrypted local spool; deliberate bounded transfer separately. Sharing metadata need not share bytes. |
| View state, selection, clipboard, history cursor, draft | Device/user, local encrypted if retained. | Private. Explicit follow mode references a remote cursor, never silently writes it. |
| PTY bytes, emulator snapshots, raw agent events | Keeper/adapter; bounded local retention, encryption at rest where persisted, never searchable by default across peers. | Live stream to authorized clients; explicit redacted export only. Never store secrets or raw keystrokes in sync docs or telemetry. |

Defra is the durable **control catalog**, not a distributed lock. Its content-addressed history means deletion and retention need an explicit lifecycle; default to not recording sensitive content. Separate documents when writers differ. User/Node/Agent DIDs are different from transport peer IDs, provider identities and OS users. Use local ACP in personal mode, a qualified shared policy domain when needed. One policy owner per resource; approval of an action cannot grant a capability the owner lacks. A policy change closes revoked streams and invalidates pending commands. Define a short maximum offline authorization lifetime for shared control; never silently broaden it. A disconnected viewer may retain what they have already seen.

### Focus control

A Focus desk is a private list of references to original occupants, not a workspace migration. Bind the viewer to the original pane, run and incarnation; collapsing, reordering or selecting it cannot grant input. Start each new viewer read-only. Keep independent view IDs, scroll and geometry. The host serializes **Edit here** against the current owner and revision. Recheck policy, require a clean-draft and input-drained acknowledgement from the old view, fence its input before accepting the new writer and issue a receipt. Reject late keystrokes, repeated stale transfers and pending IME/paste conflicts. Unreachable is not clean. Input, resize authority and agent approvals are independent.

Keep the home slot while hidden. If an original actually disappears outside this UI, retain the original identity as missing; offer an explicit authorized rebind, never another pane with the same name. On disconnect disable input, preserve drafts privately, reconcile by receipt and generation before enabling either editor. On client death, expire and fence the old lease before offering a new editor. Never retry a send as part of recovery.

Clear first checks **all** Focus writers. A known blocker leaves the set intact. A multi-host release is not an atomic network transaction: show confirmed returns, keep unresolved tiles disabled and reconcile each receipt before retrying. Read-only tiles require no ownership grant to remove. No close or release sends EOF. The offline study demonstrates same-session handoff, not network arbitration.

### Addressed messages and delegated work

[Peer delivery and layout control](decisions-sessions.md#s04a--a-peer-is-not-a-child) are separate capabilities. Store the peer envelope independently of a delegation graph. Append per-recipient receipts and an optional adapter turn ID; an inbox insert cannot claim model acceptance. Bind layout changes to a viewer and checked tree revision, distinct from the execution epoch and input lease. A cross-space view transfer is not a migration.

Resolve only within the caller's authorized places. A short ID must be unique in the selected scope. Never fall back to title, active tab or first pane. A space or tab address does not imply broadcast. For delivery, bind a message ID, authenticated sender, recipient run and epoch, reply address, expiry and payload digest. Recheck membership, occupant revision and grant at delivery; reject stale bindings, deduplicate retries and distinguish queued, delivered, replied, expired and unknown. Message text is untrusted data, never PTY input or an approval. Check discovery, read, message, terminal control and launch separately.

For managed children, reserve a child ID, parent edge, visible placement and budget against the root before dispatch. Enforce an acyclic lineage, maximum depth, cumulative launches, concurrent slots and deadline atomically across siblings; reserve spend where enforceable and refuse a required cap the adapter cannot guarantee. Retries of the same launch reuse its receipt. A remote branch needs a bounded allocation from the same root, not a new allowance. Effective grants intersect parent, destination and adapter policy; further delegation requires explicit permission. Revoke derived access and queued actions down the tree, close subscriptions and report stop receipts separately. Detaching a view never transfers ownership; independent work requires a new grant. Do not claim control over opaque provider internals.

### Lifetimes that must never collapse into one flag

| Fault or action | Still true | Recovery contract |
|---|---|---|
| Hide pane, close window, quit GUI | Keeper may be alive; task not deleted | Reattach same epoch with local view restored. Last-view close does not send EOF. |
| Remote link loss, laptop sleep | Remote process may run; observation is stale | Dim only affected place, disallow buffered keystrokes, reconnect handshake and reconcile before input. A local sleeping host is not computing. |
| Control node restart | Keeper may still own real children | Authenticate keeper, enumerate incarnations, compare journal, recover output cursor and operation receipts. Do not fork missing processes on speculation. |
| Keeper death, reboot, OS logout killing service | Structure and durable receipts may survive; process continuity not guaranteed | Mark interrupted or unknown; verify old ownership before new attempt; restore layout and available history with a boundary. Offer exact native resume when possible. |
| Provider disconnect or rate limit | PTY may be fine | Report provider separately. Resume by exact native ID, show cost/model change before retry. No fresh prompt masquerading as recovery. |
| Workspace missing or generation changed | Bookmark survives | Offer locate, rebind, backup inspection, explicit fork. No fallback to `$HOME`, another checkout or newest chat. |
| Peer offline during handoff | Local view may be available | Remote attach is not migration. Hold new writer until retirement/fencing proof; fork only into a new identity. |

**State product** rather than an enum: transport `{local,online,stale,offline}`, process `{starting,live,exited,interrupted,unknown}`, agent `{unknown,working,needs_input,complete,failed}`, review `{none,changed,reviewing,published}`, control `{viewer,requested,owner}`. Render the most consequential unresolved fact plus freshness. A successful exit is not a merged PR. A blocked prompt can coexist with a running shell. Typed requests outrank explicit program status, which outranks heuristic observations. Preserve disagreement in the inspector instead of overwriting evidence.

### Cold checkpoint contract

On layout changes and bounded dirty-output intervals, stage a versioned local checkpoint: place and boot identity, layout IDs and bindings, focus, verified directory references, per-run epochs, optional retained screen and byte cursors, native session links and receipt watermarks. Flush referenced records before atomically publishing the manifest with checksum and saved-through times. Keep the prior valid generation; concurrent changes remain dirty. A torn, inaccessible or newer checkpoint must not overwrite good evidence. Disclose fallback age and missing ranges; do not persist secrets or infer commands from screen text.

After a host reboot, fence the old local incarnations. Rebuild views without executing them, revalidate directories, policy, adapter and account, and reconcile pending receipts against their issuers. A surviving remote keeper needs fresh proof. A resumed provider or approved restart gets a new attempt and stream boundary; never replay pending input, decisions or launches from the snapshot. The checkpoint is neither a filesystem backup nor a process memory image.

## Terminal transport: join exactly once at a byte boundary

1. Negotiate protocol major/minor, supported VT state formats, feature flags, role, pane epoch and dimensions. A new viewer asks for an immutable snapshot of emulator state at offset `B` and registers for bytes **after** `B` atomically. Include parser continuation state, character sets, scroll regions, alternate screen, wrap flags, modes, hyperlinks, cursor, palette and graphics references. An arbitrary suffix of escape sequences is not a snapshot.
2. Send the visible screen and ready marker first; older scrollback is an independently pageable stream anchored at stable IDs. Retain a bounded ordered journal of byte and resize records. The receiver applies contiguous records once, drops known duplicates, and asks for a fresh snapshot on unknown gaps, version change, checksum disagreement or evicted history. Preserve partial UTF-8 and incomplete escape sequences across every split. No duplicated bells, terminal replies, notifications, clipboard writes or file opens on replay. Only the authoritative side answers terminal queries.
3. Native clients render per pane. Prefer a **libghostty VT feasibility spike**, not a commitment that Rex's private snapshot format or parking code is public. Compare available APIs, license, bindings, graphics, Unicode widths, CPU, invalid streams and snapshot fidelity. If lossless export is unavailable, use a server-emulated grid delta protocol with explicit modes, styles, damage rectangles and history cursors; clients must not pretend a screen dump is raw VT. TUI fallback composites a bounded grid over the user's existing terminal. Test nested mux and unsupported capabilities with visible degradation.
4. Size belongs to the current input controller. Each observer has its own selection, scroll, search, find marks, folds, zoom and viewport. Coalesce resize with sequence numbers, preserve ordering against output. Explicit takeover advances an input generation and invalidates old input immediately. Keep a viewer read-only until receipt. Simultaneous writers require an intentionally shared session with visible attribution and serialized input; off by default.
5. Never let a disconnected client stall the PTY. Per-client queue budget and lag limit; move slow clients to resnapshot, coalesce inactive panes, page images lazily and keep foreground input ahead of history/file loads. An unobserved process still drains. A `wait` watches an exit record retained beyond UI closure; return code, signal, truncation and capture cursor, not a guessed prompt.
6. Test parking separately from detachment. Compress cold history and park **emulator state**, not the child. Wake on output/query/attach/resize without losing data or double reads. Compare a readiness loop versus dedicated hot readers before migrating descriptors. Quota, disk-full, key loss or unsupported snapshot version must disable parking safely, not lose the active process or spill plaintext. Do not promise another product's memory results.

## One operation contract

Example **proposed**, not runnable CLI. `pane.open`, `pane.move`, `pane.capture`, `program.wait`, `view.focus`, `request.decide`, `forward.open`, `transfer.offer`, `run.stop` and `layout.apply` have stable machine schemas. A `describe` operation lists available methods/events for this resource, version, actor and platform. Every surface can print its underlying operation as human-readable instructions or JSON **without** including a grant.

```json
{
  "v": 1,
  "op": "request.decide",
  "operationId": "op-184",
  "target": {"place":"studio", "task":"t-19", "run":"r-3", "epoch":7},
  "expected": {"request":"q-2", "revision":4, "policy":12},
  "input": {"choice":"once"}
}
```

Derive the actor from the authenticated channel. Resolve ID or fail on ambiguous label, validate scope, epoch, revision, expiry and approval digest. Atomically reserve `(authority, opID)` for the canonical input digest and record intent before dispatch. Same key/same input returns current receipt; same key/different input conflicts. Distinct keys against an answered request lose the revision race. Commit result and projection notification together where possible. External effects are not transactional: after loss query provider state by its own receipt; otherwise show **outcome unknown**. Never automatically repeat paste, keystrokes, a push, a publish or a paid job. A cancel request is not confirmed termination. Preserve a stop path independent of a full history disk.

For short-lived input, ordered frames carry incarnation, control generation and sequence. Drop old generations and duplicates; after an uncertain delivery do not resend the tail. A paste is bound to its original target and bracket mode, with cancellation before insertion. File transfer finish and insertion are independent receipts. Cross-host choreography is a set of explicit steps with per-step outcomes, not a distributed transaction.

**Events:** `(source, epoch, seq, resource, kind, observed_at, cause, payload_version)`. Subscribe with snapshot plus cursor or resume retained cursor; return a typed gap when compacted. Consumer persists last accepted sequence per identity. Include process start, foreground change, child exit, program status, request raised/resolved, focus, directory, title, port changed, transfer progress, layout changed, budget, release and revocation. Unknown optional fields tolerated by readers, unsupported command versions refused. Separate per-pane byte offsets from control event sequence numbers. A script may wait on an event plus initial state and deadline; no polling lost wakeups. Local CLI supports structured stdout, progress on stderr, cancellation, exit statuses, shell completion, pipes and an explicit target for unattended use.

## Boundaries worth prototyping first

**One request, independent attempts (C14).** The parent translates a user brief into an ordered roster via a typed orchestration capability. One conversational action need not be one API call. Use a durable group ID, per-assignment key and attempt ID; record the requested and effective host, checkout revision, harness instance, model, effort, cost ceiling and enforcement boundary. Preflight before starting; surface only unresolved decisions. A binary on PATH is not an authenticated instance. Multiple reviewers can share an enforced read-only base. Writers need isolated targets or a serialized ownership grant.

Reserve the shared budget before concurrent dispatch. Persist intent before launch, then reconcile creation, readiness, brief delivery, native session and result separately. Never inject a prompt into an unverified terminal. A lost receipt, timeout or viewer disconnect is not proof of failure. Reattach by ID, or hold unknown for inspection. Retry a confirmed failure as a new attempt of that assignment; do not rerun successful siblings. A parent can yield its turn while children remain active. Group completion depends on explicit terminal outcomes, not visible tabs, shell exit or the parent’s last token. Correlate late reports to attempts, surface disagreements with evidence, mark partial results and wake the parent for synthesis. Stopping one child, stopping owned descendants and closing a view are different operations. A peer in another project needs a new scope, not the original transcript or approvals.

- **Agent fidelity levels:** A = arbitrary PTY, B = shell integration / OSC 7501 explicit status, C = typed provider session with verified IDs, approvals, transcript and checkpoints. Any CLI works at A. Never promise replay, steering, chat ↔ tty interchange or usage accounting unless the provider exposes it. Unknown status remains unknown. Treat titles, paths, terminal hints, OSC, hyperlinks and model text as data, not trusted authority. Clip/control long metadata; keep original bytes separate from display. Avoid screen-text success detection.
- **Git:** acquire per-repository mutation coordination for system-initiated operations; external editors still race. Snapshot index, HEAD, selected blobs, base and dirty paths; compare before each mutation. Worktrees share refs and often services. A worktree neither confines programs nor allocates a port. A Bay Draft is a different kind of target; use Bay's review ID and direction, not a Git reset. Keep cleanup receipts and support explainable partial failure.
- **Remote:** local private transport first, SSH-managed bridge with version check and no public listener second, independent PINC experiment third. Tailscale/LAN can be routes, not identity substitutes. Pair by temporary reviewed invitation and device approval, display endpoint/permissions and revoke per device. Web clients use a deliberately enabled gateway with origin checks and encrypted transport. Never expose control by forwarding a preview. Namespace, protocol, host identity, listener lifetime, intended audience and client are part of route identity. Close routes when last consumer leaves or listener changes; pinning is explicit. Do not assume the server can see a guest's port.
- **Clipboard and files:** bounded staging under the target authority, collision-safe names, explicit MIME and size, checksummed chunks, scoped expiry, cleanup and local reveal. Treat shell paths, point-in-time clipboard payloads and agent attachments differently. Resolve symlinks and containment at use; reject ambiguous destinations. Paste or download requires an intentional client gesture or narrowly granted policy, never a terminal replay side effect.
- **Extensions:** data transformations, themes, packs, templates, typed side panels and optional executable hooks are different trust tiers. Declare reads, effects, resource budgets, version and publisher; preview diff, disable, rollback, inspect logs. Native host owns status/approval chrome. Pack failure cannot block shell, stop, recovery or settings. First-party capabilities must work without a marketplace. See [Afterburner gate](../research/source.md#afterburner-use-the-right-one).
- **Third-party app panes (proposal):** negotiate a versioned surface with an isolated renderer or cooperating app; do not assume arbitrary OS windows can be embedded. Bind grants to publisher, origin, instance, place, target, verbs and expiry. Default deny filesystem, network, clipboard, messages and terminal access. Host mediates focus, input and approvals. On revocation, origin change or disconnect, invalidate the bridge and pending calls, release input and leave an identifiable unavailable pane. External launch is separate and cannot promise recall of exported data or termination of an independent app. [Rex R97](../research/rex.md) documents creator discovery, not general embedding.
- **Privacy:** no analytics by default. Local diagnostics report gaps, queue pressure, resume confidence, route failures and component versions without capturing contents. Offer explicit redacted export with preview; disable/expire recordings and indexes separately. Keep OS keychain references out of shared payloads. Show exact data categories sent to each provider or peer; allow local-only mode. Backups require a tested restore and independent key custody.

## Decision gates, not assumed dependencies

Prototype Linux PTYs first; parallel feasibility for macOS app lifecycle/input and Windows ConPTY/WSL paths before promising cross-platform fidelity. Compare native render surfaces vs a webview shell with a native VT host on cold start, shaping, IME, accessibility, drag/drop, GPU and battery. Run the same protocol against desktop, headless CLI and read-only tiny viewer before locking toolkit. Build the minimal authoritative state machine in a deterministic model; check control exclusivity, stale labels, duplicate operations, irreversible effects and cancellation races before adding multi-host placement. Full clients, sharing and scheduling depend on these contracts, not the reverse.
