# GUI panes · one session, several ways to see it

**Proposal, not a shipped API.** Embed a small, session-bound Gents view, not Gents Desktop. Open Pi Roam as its own web app; use its plugin API for deeper integration. Give other tools the same choice of a typed view, an isolated app surface or an explicit external launch. Keep a real terminal available independently. None of these choices selects a desktop toolkit.

This extends the [runtime contract](architecture.md), in particular **Typed panes and point-in-time context**, **Focus control** and **One operation contract**. It covers [C04–C06, C09–C11, D06, F01–F04, F09, K07 and K11](../FEATURES.md). The [integration review](../research/integrations.md) covers earlier Gents builds. Source observations below use **[gents-ai/gents at 58fa7f92][g]** (the repository linked by this project) and **[earendil-works/pi at 79ebc061][p]** (`apps/roam`). These are source pins, not proof that a package is published, installed or interoperable. Proposed operations are labelled separately from upstream wire formats.

**Implementation follow-up:** the [workspace review](../research/gents-navigation.md) and [session review](../research/gents-session.md) inspect a newer Gents source pin, `03923865`. Apply their interruption and accessibility cases to the host controls as well as the integrated pane. Keep the earlier ABI observations below tied to their original source.

## What opens where

| User choice | Runs or renders where | Who owns the work |
|---|---|---|
| **Gents → Work** | One narrow transcript, active turn, tools, pending messages, composer and links to requests. Open details on demand. No second sidebar, tray, launcher, runtime setup or embedded terminal. | Gents owns the conversation, agents, execution, provider accounts, deliveries and decisions. Gentrix owns placement, keyboard routing, the private draft, context offers and a projection into Inbox. |
| **Open in Gents** | Standalone Gents Desktop for setup, fleet, model sign-in, packs, advanced review and capabilities the pane lacks. Offer the verified session link only if that installation supports it; otherwise show the exact identity to select. | Gents owns its window and lifecycle. Returning refreshes the existing link; it does not import a transcript or start an agent. |
| **Terminal → Gents / Pi / another CLI** | A real program under the keeper or the selected guest's terminal authority. Works with no GUI package. | The keeper owns bytes and geometry, the harness owns native sessions. The Gentrix CLI is a separate **client of the node**, not a harness and not a GUI automation driver. |
| **Tools** | Files, comparisons, evidence, jobs and request details use typed resources. A cooperating GUI may supply a richer renderer. A harness tool can *request* a view without running GUI code. | The provider owns data and effects; Gentrix owns disposition, viewer and grants. A result must be usable without any connected desktop. |
| **Pi Roam** | An authenticated Pi page in its own browser profile or external browser. Optionally a smaller app built **inside Roam**. | Pi owns people, roles, workspaces, sessions, workers and its inner layout. A Gentrix split contains that page; it does not adopt its processes, terminals or subagents. |

**View as** changes presentation only. Show **Terminal** for the same running program only with a verified binding to that incarnation. A structured session need not have a PTY at all. Label **Resume in terminal** (new process, exact native session), **Fork** (new session, reviewed boundary) and **Start new** separately. Refuse an unsafe concurrent writer. Leave the original open and the unsent draft private. Neither a title match nor a current directory proves identity.

## What worked in the desktop lab

**[Quiet windows](../research/desktop-adaptation.html#quiet).** A new framebuffer size invalidates the previous raster, even when the shell has been silent for hours. Redraw the last complete scene on that event. Do not require a fake key, terminal output or an animation timer. Check existing content before the next packet and recheck the first real split change. With [two readers](../research/desktop-adaptation.html#pressure), a paused preview must not consume the active view’s last slot. A route that is behind may skip pictures, never edits or release receipts.

**[Ambiguous titles](../research/desktop-adaptation.html#stream).** If two agents would look the same, put the shortest distinguishing context before the clipped portion of the title, e.g. `Studio / Review` versus `Lab / Review`. Fall back to a short handle when that still collides. Include it in the accessible name, not just the tooltip. Expose the complete name on demand. Do not change the target ID on a font, normalization, layout or monitor change. Keep ordinary unambiguous titles uncluttered.

**[Undo in flight](../research/desktop-assurance.html#motion).** A second action supersedes the first. If the user recovers a tab on its way to Parked, reverse from the last presented position, not the imagined endpoint. Drop obsolete animation frames, never accepted edits or release notifications. With motion disabled, go directly to the verified state. A returned picture is not permission to type. Keep preview, input readiness and session lifetime separate.

**[Drag and keyboard ownership](../research/desktop-assurance.html#gesture).** Make the title grip draggable without making the transcript unselectable. Do not treat a drag that selects text as a command. Cancel when the pointer leaves the target, the target departs and returns, or focus or ownership changes while held. Keep the gesture valid when only a sibling reflows. For [two-window commands](../research/desktop-assurance.html#focus), record the intended writer at dispatch and require its current generation and the responding window to match before changing state. This protects controller-owned effects, not arbitrary shortcuts already handled inside an embedded program.

**[What the person saw](../research/desktop-resilience.html#hit)** · [Input methods](../research/desktop-resilience.html#ime) · [Recovery](../research/desktop-resilience.html#budget). A user pressing Review while the divider moves must never invoke the same coordinate in Ridgeline. Bind the press to the presented pane and control. Cancel the action if the target changes before release. A timer is not a presentation acknowledgment. Keep unrelated panes interactive. During composition keep the candidate list anchored to its field; where the toolkit cannot move it reliably, preview the pending split and apply only the latest drag position on commit or cancellation. Do not silently commit preedit on blur.

When recovering, distinguish a cached preview from an editable, current frame. Keep the last verified content until a fresh frame matches the guest, generation, size and draft revision. A hidden pane can release its page without deleting the draft. Do not recycle a buffer before every reader releases its generation. Prefer skipping obsolete intermediate frames over corrupting a retained image. Treat dropped input receipts as unresolved even if the returning pixels match.

**[Switch without leaking input](../research/desktop-proof.html#cover).** A pending key belongs to the writer that accepted it. On a planned switch, let that edit settle before surrendering the writer. If confirmation is lost, keep an unresolved draft with the original author and offer reconciliation rather than typing into the next surface. On forced loss, immediately remove the input route and hide private content independently of a stalled renderer. Bring back input only when the new writer, visible frame and accessible field agree. A return to the same pane after parking is a new writer.

**[An image is not a receipt](../research/desktop-proof.html#journal).** If the editor accepted text but the frame is unusable, request a fresh frame from the same session and revision. Do not resend the edit. Validate readiness against the content: a uniform terminal can be valid, a known populated editor with no visible content is not. A retry after an uncertain save must distinguish the same operation, different content under the same ID, and a superseded revision.

**[Same workspace, 15 clients](../research/desktop-matrix.html#gallery)** · [Methods](../research/desktop-trial.md#native-workspace-matrix). Keep native structured text as the starting point for scanning and comparing sessions. Request an isolated surface for richer interactions; keep the same identity and show which view has input. A surface is not usable merely because pixels arrived: the offscreen bridge exposed no prompt token in any of 30 accessibility snapshots. Require semantic text, focus, composition, selection and action routing, or offer an accessible alternate path. Never publish a stale structured transcript behind the embedded view.

The [local authority experiment](../lab/desktop/matrix/sdk/surface.ts) scopes data to place, namespace, installation, session and generation. Device and actor partition drafts. A read grant cannot read the private draft. A writer serial, operation ID and revision separate an acknowledged edit from a duplicate or stale write. On park, replacement or revocation, cancel reads and reject late writes. Keep host controls away from the guest. The matrix restored two exact **in-memory** drafts after destroying one sandboxed renderer and verified the sibling survived. That is neither recovery from loss of the trusted process nor a signed-in Gents session.

**[The next key is the acceptance check](../research/desktop-continuity.html#checkpoint).** Keep committed text, selection anchor and focus, direction, indexing convention and document revision together. Provisional input can reach the ordinary change handler. Do not persist it as committed, submit it, or replay it into a new renderer. On an orderly handoff let the input method resolve an active composition before changing writers. On an unexpected loss restore only the last acknowledged revision, disclose any interrupted composition and never guess offsets against newer text. Verify the next character replaces the intended selection. Browser offsets are UTF-16 code units, not Rust byte indices.

Route editor and assistive commands before interpreting workspace shortcuts. Preserve physical key, logical value, modifier state, repeat, text/composition phase, origin and focus generation. An ambiguous or stale navigation token must not switch targets. Expose focus, text, caret, ranges and actions for **the current editor**, not a hidden duplicate. Test both [review without leaving the draft](../research/desktop-continuity.html#editing) and deliberate navigation to a sibling. Recompute the guest transform for every output change; reject clicks on a superseded layout. A frame that looks nearly identical may be missing the last character.

Parking withdraws input and visible content. Separately ask cooperating guests to suspend cosmetic timers, drawing and obsolete work. Preserve authorized jobs, including terminal processes and agents. A browser that must continue background work should expose that policy and its cost. Never infer suspension from a hidden surface or a painting flag; require an acknowledgement and observe activity.

The [Pi bridge](../lab/desktop/matrix/sdk/roam.ts) mounted the upstream diagnostic stand-in on a separate origin. Its route round trip, updated inset, cover and fresh greeting grant neither terminal nor filesystem access. Test real sign-in and logout, assistive navigation and authentic workspace routing separately. Keep the unconnected web app or external launch available; do not turn the diagnostic page into a product dependency.

### Earlier integration controls

[Open the measured comparison](../research/desktop-wide.html) · [Reproduce it](../research/desktop-trial.md#wide-desktop-trials). The actual `ChatTranscriptPanel` and `ChatComposer` from the pinned tree mounted without the Gents desktop shell. Two local fixtures in separate profiles took different drafts, resized, parked, recovered and yielded input to Vim inside Electron, Qt Quick, GTK 4, GPUI and Rune on Linux. A complete desktop replacement retained profile markers, **not** the two forms. No session was authenticated; neither an actual model turn nor the Pi Roam route was exercised.

A separate control destroyed the chat renderer next to each of 15 presenters. A fresh component started empty; a restricted in-memory host bridge restored both draft lengths. **Park is not a checkpoint.** For the product, bind private draft storage to the local person and exact session, include the writer revision, protect it at rest when persistence is enabled, and acknowledge edits before declaring them saved. On conflicting recovery show both versions privately; never send either by default. Test host death, partial writes, expiry, account switch, reauthorization, an oversize attachment and exact Unicode content separately. The lab's two small strings and in-memory bridge do not satisfy those gates.

### Pi Roam protocol control

At the [pinned revision][p] the unmodified upstream [handshake](https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/host-bridge/test/handshake.test.ts) and [conformance](https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/host-bridge/test/conformance.test.ts) suites passed 19 cases under Bun. Use one checkout for the contracts, Chord, AI provider modules and schema, with the macOS and Windows source trees present; published provider exports differed. From `apps/roam`, with workspace dependencies linked and providers built, run `bun test --conditions=source plugins/host-bridge/test/{conformance,handshake}.test.ts`. The lab resolved the TypeScript provider sources directly. The Swift and C# checks inspect source guards; they do not run either desktop client.

A page acknowledging an old greeting, merely creating a view, or rendering a frame before new values apply is not ready for input. Drop pending readiness when hidden, require a fresh greeting on restore and retain the latest values revision. The tests describe the upstream endpoint, not a working Gentrix integration. Keep the page usable without the optional bridge.

## Surface contract

A pane addresses a view. Its resource may outlive every renderer. Resolve in this order:

1. **Typed presenter:** bounded snapshots, row windows, selections and actions rendered by the client. Prefer this for tools and remote/mobile summaries. No remote code or browser required.
2. **Cooperating GUI:** a reviewed local bundle in an isolated renderer with narrow IPC, or an independently authenticated web app in a dedicated browser context. These are different trust domains. A page does not inherit the local bundle's bridge. Use a native component in the shell only for code built and reviewed as part of the shell.
3. **External app:** ask before launching a verified handler with an approved resource or exported copy. Do not promise docking, recall, focus, crash recovery or termination. A remote GUI requires an independently authorized display protocol with its own input, clipboard and transfer policy, not a window ID. Never silently change to external open on failure.

The **provider manifest** declares publisher, build and content digest, compatible protocol range, resource kinds, presentations, checkpoint versions, supported platforms, origin or packaged entry, actions and event schemas, effects, limits and required grants. The local operator binds the executable or origin. A project may suggest a handler, not authorize it. Verify provenance, compatibility and permission changes before activation. Pin the active revision until clean detach or deliberate reload; keep the previous compatible bundle for rollback. Missing or revoked providers leave a named, repairable slot.

```text
Desktop / TUI / CLI / approved tool ── scoped intent ──► place node
     │                                                    ├─ policy + receipts + subscriptions
     ├─ host chrome + view checkpoint                      ├─ Gents adapter ─► client host ─► runtime
     ├─ isolated Gents pane ◄── scoped projection ─────────┤
     └─ isolated Pi page ── authorized web route ──► Pi   └─ typed provider / optional plugin bridge
```

Keep data and control paths separate. Bind the resource to `(place, namespace, provider installation, native object, generation, revision)`, the layout to `(space, tab, pane, occupant revision)`, and a renderer to `(device, view, attachment generation, document origin)`. A session may have many views. A replacement process or document gets a fresh attachment. No provider sees a keeper handle, peer directory, shell environment or general node socket by default.

### Negotiation and receipts · proposed Gentrix v1

Use the existing authenticated node channel and operation envelope. The following are **illustrative payloads**, not Gents or Pi calls. Here `link-8` is an opaque, already authorized native session binding; `bay-4` is a specific execution namespace. The node resolves the native IDs, never a renderer-supplied home or executable.

```json
{"v":1,"op":"describe","target":{"place":"studio","namespace":"bay-4","resource":"link-8","generation":3},"input":{"surfaceVersions":[1],"presentations":["gents.chat","session.summary"],"checkpointVersions":[1]}}
```

```json
{"v":1,"surfaceVersion":1,"presentation":"gents.chat","checkpointVersion":1,"policy":12,"resourceRevision":41,"actions":["session.read","session.send"],"events":["session.changed","access.revoked"],"limits":{"rows":80,"frameBytes":262144},"unavailable":[{"action":"request.decide","reason":"no_local_issuer"}]}
```

Choose a common version and the intersection of provider, live transport, host, renderer, account, actor, resource and policy. Honor the smallest bounds. Discovery is not a bearer grant. Recheck on open, execution, reconnect, permission change and navigation. Ignore unknown optional output fields; reject unsupported versions, required features, invalid arguments and unknown effects. If only a summary intersects, offer it explicitly; if none do, explain which component needs attention. Never downgrade a write into keystrokes.

```json
{"v":1,"op":"pane.open","operationId":"op-7","target":{"place":"studio","namespace":"bay-4","resource":"link-8","generation":3},"expected":{"layout":19,"policy":12},"input":{"presentation":"gents.chat","surfaceVersion":1,"beside":"pane-2","focus":false}}
```

```json
{"v":1,"op":"session.send","operationId":"op-8","target":{"place":"studio","namespace":"bay-4","resource":"link-8","generation":3,"run":"r-3","epoch":7},"expected":{"policy":12,"binding":4,"writer":9},"input":{"mode":"queue","content":"Review only the selected hunk.","context":[{"snapshot":"e-6","revision":23}]}}
```

```json
{"v":1,"operationId":"op-8","state":"retained","nativeRequest":"q-5","turn":"unconfirmed"}
```

- `pane.open` compares the layout revision, creates or locates the view and returns pane, view, attachment generation, committed layout revision and initial cursor. It does not create a native session. Renderer readiness and successful disclosure are separate outcomes. An agent without a viewer gets a resource reference or a stated `no_viewer`, not a surprise window at next login.
- `session.send` requires explicit submit authority, not merely focus. Freeze content, delivery, selected revision, recipient and approved attachments at confirmation. Resolve and authorize content **and** export to this model. A missing hunk or changed target returns `stale_context` or `stale_binding` before dispatch. An advancing transcript alone should not invalidate a queued follow-up. Bind steering to the intended active request when enforceable; otherwise don't offer targeted steering.
- Derive the actor from the connection. Reserve `(authority, operationId)` with canonical input digest, native request ID and target before effects. Identical retries read the receipt; changed input conflicts. Persist only the necessary binding and redacted outcome. Lost response → query by the native identity or report `unknown`; never replay a prompt, approval, drop or launch on reconnect. Accumulating uncertain effects is not a retry policy.
- Subscribe at a snapshot cut. Example normalized event: `{"source":"link-8","epoch":7,"seq":52,"resource":"link-8","kind":"session.changed","observed_at":"2026-12-24T10:15:00Z","cause":"op-8","payload_version":1}`. A node sequence is neither a native cursor nor a PTY offset. Bound outstanding pages and bytes, coalesce invalidations, reject late generations, resnapshot on gaps. Reserve capacity for revoke, stop and input fencing. No frame-rate polling or durable token-by-token catalog writes.

## Gents · code-level cutover

**Reuse the packages, not `App.tsx`.** The [standalone shell][g-app] creates a desktop client and owns setup and routing. Its [open session screen][g-open] depends on app, fleet, selection and navigation hooks; its [composer][g-rich] uses app-specific question, attachment and rich editing controls. The smaller exported components are real but not a promise of identical behavior.

| Existing seam | Proposed integration and migration boundary |
|---|---|
| [`@source-inc/gents-desktop-chat`][g-chat], [composer props][g-compose], [transcript props][g-transcript] | Build one `GentsSessionPane` around `ChatTranscriptPanel` and `ChatComposer`. Provide a session snapshot, older-page loader, controlled draft, send and interrupt callbacks. Start read-only; omit unsupported callbacks and composer entirely where necessary. Preserve the native pending/failed states. Add shared features upstream via typed props rather than copying the standalone screen. |
| [CSS order][g-ui] and [package peers][g-package] | Pin a matched build of the React packages and generated bindings. Load semantic tokens → shared UI → chat → host theme overrides in the isolated document. Lazy load only for a visible chat. Measure first-view and additional-view cost, not just bytes of JS. No separate Tauri app per split. |
| [`createDesktopClient`][g-client] and [`DesktopTransport`][g-transport] | Inject a scoped transport instead of default Tauri. Implement `invoke` through an explicit command-to-operation table and `listenClientUpdated` with disposal. Reject anything else at the node even if the bundle calls it. Keep native client-wide snapshots in the trusted adapter; never send an unfiltered fleet to a session pane. Never map component unmount to `clientShutdown`. |
| [TypeScript API adapter][g-adapter] vs [host commands][g-wire] and [flat args][g-delta-args] | Translate **schemas**, not just names. `desktop_session_live_delta` uses `{request}` in the TS adapter but flat `args` with required `nodeDid` on this pipe. `desktop_chat_send` really does take `{request}`. `desktop_session_snapshot` takes flat session and node IDs. Reject conflicting or missing bindings. Contract-test both encodings independently. |
| [Operations panels][g-ops], [fleet package][g-fleet], [job methods][g-jobs] vs [native inventory][g-inventory] | Only load a detail panel when every read it requires is supported and scoped. The TS adapter has `desktop_jobs_list`, `desktop_job_view` and `desktop_job_control`; these are **not in this host's `NAMES`**. Use only actually reported timeline/provenance facts, distinguish native children from mux children and refer unsupported job inspection/control to the standalone app. Keep enrollment, accounts and installation management out of chat. |

### Real client-host boundary

1. Probe a trusted installed `gents-client-host --describe` on the **execution side**. Check [transport support, protocol, command inventory, mailbox version and frame size][g-describe]. Show installation and client home before consenting to `--stdio --home ABSOLUTE_CLIENT_HOME`. This is not the runtime's node home. [Attach][g-attach] may lock, retire an old installation and start `--serve`. Do not probe by attaching at shell startup. Share the approved adapter connection only within the same trust domain; keep logical subscriptions separate.
2. Each object below is a separate [big-endian u32 length-prefixed JSON frame][g-framing], **not JSON Lines**. [Protocol 8][g-protocol] has an 8 MiB ceiling at this pin. Wait for the [host hello][g-hello] before the call; check actual commands and limits again. Correlate by unique pending u32 `id`. The example IDs illustrate shape, not real identities.

```json
{"kind":"hello","version":8}
```

```json
{"kind":"call","id":21,"command":{"name":"desktop_session_snapshot","args":{"sessionId":"s-9","nodeDid":"did:example:node","timelineLimit":40}}}
```

3. Check the approved client DID and runtime against `desktop_client_snapshot`; fetch that session, then bounded rows. Treat [`updated` notifications][g-updates] as connection-local invalidations. Buffer changes while reading, refresh dirty scopes, start over on reconnect. [Live deltas][g-delta] bind separate UTF-8 byte lengths and hashes for content and reasoning; handle replace and `snapshotRequired`. Keep sensitive bases at the adapter; if not authorized or available, use refreshed snapshots. Do not derive offsets from JS string length.
4. For an existing session, fill [the send request][g-send] from verified `clientDid`, `nodeDid`, `agentDid`, `sessionId`, stable `requestId`, content, delivery and admitted context. The transport ID is unrelated. A [successful call may mean retained][g-retained]; [runtime delivery][g-outbox] still does not prove the model acted. Observe the native turn separately. [Cancel][g-cancel] can end a wait after submission. Withdraw queued input, interrupt a specific request, stop an owned process and disconnect are distinct actions.
5. [Mailbox questions][g-question] require `causedBySourceDocId` and matching routing. For plugin consent use `client_plugin_approval_subscribe` → `pending` → `decide` → `unsubscribe` with an attachment-bound token and [connected local runtime home][g-approval]. Render decisions in trusted host chrome. Recheck issuer, ID, scope, choices, digest, expiry and policy; the [issuer arbitrates][g-decide]. On disappearance remove the action in all views; [cleanup][g-clean] means absence alone cannot tell us the answer. Show **No longer pending · outcome unknown** unless a durable outcome is available. Never grant a remote runtime local approval rights by mounting its home.

**CLI fallback.** [Session list/show][g-list] can supply metadata, not a live event stream. Offer `gents --continue SESSION_ID` only after verifying installation, node home and original session; [bare `--continue` picks latest activity][g-cli]. If the executable or identity changed, offer repair. No automatic launch, flag substitution or scraping approvals from terminal output.

**Reverse direction.** Expose a reviewed mux pack or selected [MCP tools][g-mcp] for `describe`, scoped evidence lookup, a proposed layout edit, peer mail, child launch and receipt wait. Grant each separately. Gents' [signed call identity][g-sign] names node, request and agent, not our checked target, arguments or budget. Resolve a single authorized caller and bind the proposal independently. Reserve child identity, checkout, limits and parent edge once before dispatch. A peer message is not a child or keyboard input; [Gents' native message path][g-peer] rejects cross-runtime delivery at this pin. No general `invoke`, credential, approval or shell proxy.

## Pi Roam · two interfaces, not one

**Page hosting.** Start with an ordinary top-level browser context, a verified Pi origin and the person's own sign-in. A [plain tab has no host bridge][p-transport]. No injection, owner-link capture, cookie extraction or invented REST API. Do not use the owner CLI socket for a page: [it trusts the OS user and carries administrative power][p-service]. Opening a page must not run `pi-roam`, which can [start a server and print an owner link][p-cli].

Where the platform and Pi deployment support it, implement the [host bridge v1][p-host] against its [schemas][p-schema] and conformance cases. It coordinates chrome and navigation, **not conversation access**. App transports are WebKit `piHost` or WebView2 `chrome.webview`; a permitted cross-origin parent uses `postMessage` with `{channel:"pi-host",message}`. Validate expected origin, frame source, active document and message shape. Never bypass a frame restriction or treat a page hello as authentication. Example **message bodies** for a host with no overlapping title bar:

```json
[
  {"version":1,"kind":"hello","appearance":"system"},
  {"version":1,"kind":"hello","sequence":7,"values":{"insets":{"top":0,"right":0,"bottom":0,"left":0},"titlebarArea":{"x":0,"y":0,"width":0,"height":0},"regions":[]},"capabilities":["route"]},
  {"version":1,"kind":"ready","sequence":7}
]
```

Send individually: page → host, host → page, page → host. Keep covered until `ready` reaches the latest hello; `bye` ends the visit. Reject stale replies and off-origin route keys. Start without `signIn`, `pointer` or `fileDrag`. A foreign handshake leaves the bridged surface unavailable; offer unbridged browsing separately. Never bridge a general web page to Gentrix just because it speaks this format.

**App or tools inside Roam.** For less chrome, build an optional, owner-installed plugin against the [v1 exports][p-api]. Register a web app with [`appView`][p-app], resolve a permitted session and place the [`SessionFrame` token][p-frame] in it. Its focused conversation is **frame state**, not the address. [`PaneLayout`][p-layout] arranges Roam content; it is not a Gentrix pane API. Do not extract these components into an unrelated React tree. Use a plugin's `web.tsx` as the signed-in person, `worker.ts` for agent tools and only a reviewed `server.ts` for trusted server work. [The facets have different authority][p-plugin]. A plugin install is not a sandbox.

**Typed interoperability requires a separate, explicitly installed bridge.** Proposed: pair a Pi installation and plugin instance with one Gentrix place. Advertise only authorized summaries and named actions over a revocable channel. Resolve `(Pi, person, session, conversation)` inside Pi; never infer it from a URL, claim a person from an agent call or elevate to server authority. Until that bridge exists, show the actual page or external link only.

- A signed-in plugin can hold [`AgentConversation` v1][p-conv] with `{session, conversation}`. Its `read`, `send`, `stop`, `configure` ticks differ. Read `view`, page `entries`, fetch `image` only on demand. A null view is not proof of deletion. Revalidate [live session access][p-access]. A hold may [start a worker][p-service]; release it on detach, not by stopping the server.
- Example **Roam `submit` argument**, not a host message: `{"parts":["Review the selected test"],"whenBusy":"followUp","to":"agent","requestId":"op-8"}`. [`steer` differs from `followUp`][p-send]; `people` is chat unless it mentions the session's own agent. [The worker derives the author and scopes the request ID][p-author]. Do not silently convert peer mail to a human prompt. `abort` is conversation-scoped, not a compare-and-stop of the observed turn; omit an exact-turn stop unless enforceable.
- Keep [server-only `SessionControl`][p-control] separate from human sends. Respect [agent-network, inbox and reply constraints][p-mail]; a one-reply right is not a stop grant. Distinguish ordinary Pi CLI, a Pi Roam session and a Pi agent's work machine. No assumed session conversion or shared permissions.

## Process, sandbox and remote lifecycle

| Transition | Required behavior |
|---|---|
| Attach / show | Resolve original place, account, namespace and live owner. Allocate a disposable renderer, private event channel and bounded queues. Verify document and policy before releasing a projection. Host owns security chrome, keyboard escape, accessible focus and approval dialogs. Suppress sends during IME composition. |
| Split / Focus / park | Another view starts read-only. Input, size, submit and approval are independent. Fence the old writer after a clean draft and drained input acknowledgment. A fully interactive third-party page cannot be called read-only merely by covering it: use a genuinely restricted projection or deny the mirror. Pause painting, drop obsolete pages and preserve per-device scroll, selection and private draft. Keep issuer attention independent of the visible view. |
| Close / crash / revoke | Discard renderer handles, fence writes, close subscriptions and cancel pending reads. Reconcile already dispatched effects. No EOF, agent interrupt, server stop, automatic resubmit or launch of a replacement session. Restore only compatible checkpoints after reauthorization; the old view ID is not a grant. Independent apps and exported bytes cannot be recalled. |
| Untrusted or changed renderer | Deny ambient filesystem, process, credential, clipboard, device, arbitrary network and terminal access. Isolate storage by authority and account; allow approved routes only. Authenticate private IPC per attachment. Validate schemas, lengths, rates and destinations outside the renderer. Navigation or origin change invalidates the bridge before new content runs. A same-user process without OS isolation is not a sandbox; refuse untrusted executable panes if these restrictions cannot be enforced. |
| Host vs Bay | Show execution machine, namespace, file mode and barrier separately. Run a guest adapter only through an approved guest endpoint with its own identity. Never pass host home, control socket or model login through by default. [Bay interactive entry and stopped-only batch are different capabilities](../research/source.md). A missing route means unavailable, never host execution. |
| Remote / reconnect | Keep execution and data near the owner. Use an authenticated node link, scoped streams and explicit file offers. For a Pi web route preserve [allowed Host, TLS boundary and `/chord` upgrades][p-route]. No public client-host socket or unreviewed port forward. On link loss disable writes, mark age and keep local work usable. Recheck endpoint, epoch, issuer, grants and receipts before resuming. A remote view is not a move. A cold handoff needs a verified destination and fenced source writer; otherwise offer an explicit fork. |

**Platform limits.** Linux first. Exercise native Wayland and X11 separately; never require foreign-window reparenting. On macOS qualify signed helpers, WebKit, focus, accessibility and input methods. On Windows qualify native browser hosting independently of ConPTY; the [Gents helper is Unix-only][g-describe], so use a verified WSL/Linux endpoint or report unsupported. Gents' [README][g] names Apple Silicon and Linux x86-64 installers, not a universal helper bundle. [Roam documents Windows process-stop and SSH limitations][p-service]. A WebView2 message channel does not fix either. On BSD/headless targets expose only qualified CLI, terminal and typed capabilities. Browser, phone and tablet clients get an authorized gateway or direct Pi page, no local helper spawning; backgrounding suspends control. Check [platform evidence](../research/platforms.md) before claiming parity.

## Migration and acceptance gates

1. **Contract first:** put surface descriptors, limits, errors and checkpoints in the proposed `protocol` package; admission in `policy`, receipts in `catalog`, adapters behind `node`. Extend the [matched browser exercise](../lab/desktop/integrated/bridge.py) with actual packaged pages, wrong-origin navigation, two profiles, crash, stale first click after resize, IME and screen-reader focus. Do not ship that lab harness as the broker.
2. **Gents read first:** use a disposable installation. Compare the standalone screen and attached pane on the same native session. Force a non-ASCII delta mismatch and reconnect to a helper with the same protocol but fewer commands. Expect resnapshot without duplicates and no orphaned controls. Verify a plain shell works with the helper absent. Measure cold start, memory per additional view, hidden CPU, stream lag and recovery before deciding whether to keep a warm renderer.
3. **Writes and tools:** lose a send reply after retention; ensure one native request and no second prompt. Answer a decision in standalone while a phone is offline; remove the stale button without inventing the outcome. Revoke a guest route during upload; never insert into the newly focused host. Attempt a child launch twice with one operation ID; debit one budget. Disable the adapter without disrupting the PTY.
4. **Roam page before plugin:** run upstream bridge fixtures for foreign version, stale ready, hide/show and bad route. Then test a disposable Pi with two people, a revoked tick, a missing plugin, two frames on different subagents and a stopped worker. Verify no cross-person or cross-conversation sends. A page-only deployment must remain useful with the plugin removed.
5. **Open registration last:** require crash containment, forced revocation, bounded resource use, accessible fallback, reviewed update/rollback and distribution checks on every supported platform. Publish a capability matrix by tested build and host, not a single “GUI supported” checkbox.

[g]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/README.md
[g-app]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/apps/gents-desktop/src/App.tsx
[g-open]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/apps/gents-desktop/src/ui/screens/session/OpenSession.tsx#L1-L80
[g-rich]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/apps/gents-desktop/src/ui/screens/session/OpenSessionComposer.tsx#L1-L36
[g-chat]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-chat/README.md
[g-compose]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-chat/src/components/chat/ChatComposer.tsx#L15-L31
[g-transcript]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-chat/src/components/chat/ChatTranscriptPanel.tsx#L25-L64
[g-ui]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-ui/README.md
[g-package]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-chat/package.json
[g-client]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-client/src/client.ts#L12-L50
[g-transport]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-client/src/transport.ts#L23-L54
[g-adapter]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-client/src/api/adapter.ts#L78-L125
[g-wire]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/protocol.rs#L238-L349
[g-delta-args]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/protocol.rs#L451-L510
[g-ops]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-operations/README.md
[g-fleet]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-fleet/README.md
[g-jobs]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-client/src/api/adapter.ts#L300-L315
[g-inventory]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/protocol.rs#L352-L416
[g-describe]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-client-host/src/main.rs#L100-L155
[g-attach]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-client-host/src/native.rs#L142-L199
[g-framing]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/framing.rs#L39-L69
[g-protocol]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/protocol.rs#L13-L49
[g-hello]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/connection.rs#L32-L66
[g-updates]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/connection.rs#L92-L181
[g-delta]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-client/src/sessionLiveDelta.ts#L24-L118
[g-send]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/packages/gents-desktop-client/src/generated/ChatSendRequest.ts
[g-retained]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/commands/chat.rs#L79-L143
[g-outbox]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/client_runtime/authored_delivery.rs#L396-L464
[g-cancel]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/connection.rs#L285-L314
[g-question]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/commands/mailbox.rs#L76-L108
[g-approval]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-desktop-bridge/src/host/approvals.rs#L149-L248
[g-decide]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-session/src/plugin_approval.rs#L411-L464
[g-clean]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-session/src/plugin_approval.rs#L178-L192
[g-list]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-cli/src/commands/session.rs#L25-L107
[g-cli]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-cli/src/cli/args.rs#L193-L201
[g-mcp]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-tools/src/mcp/meta/call.rs#L117-L190
[g-sign]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-session/src/mcp/identity_headers.rs#L40-L79
[g-peer]: https://github.com/gents-ai/gents/blob/58fa7f9204388a867f6fea529bbfd65c26542706/crates/gents-session/src/session/message/plan.rs#L172-L200
[p]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/README.md
[p-transport]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/host-bridge/transport.ts#L30-L132
[p-service]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/README.md#L130-L154
[p-cli]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/README.md#L8-L26
[p-host]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/host-bridge/spec/README.md
[p-schema]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/host-bridge/spec/schemas.ts#L35-L169
[p-api]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/package.json
[p-app]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/docs/apps.md#L18-L34
[p-frame]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/coding/contract.web.ts#L226-L234
[p-layout]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/layout/contract.web.ts#L62-L142
[p-plugin]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/docs/plugins.md#L28-L48
[p-conv]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/sessions/contract.ts#L658-L695
[p-access]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/docs/sessions.md#L164-L176
[p-send]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/sessions/contract.ts#L557-L589
[p-author]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/sessions/agent-conversation.ts#L126-L158
[p-control]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/docs/sessions.md#L196-L216
[p-mail]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/plugins/agent-to-agent/README.md#L3-L32
[p-route]: https://github.com/earendil-works/pi/blob/79ebc061f9777c9253bdb07da4dff97832f118f2/apps/roam/README.md#L84-L96
