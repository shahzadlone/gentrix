# Gentrix · a terminal that remembers what you were doing

Working name, not cleared branding. **Open a shell in one action. Come back to the exact work, not the last directory. Find the one thing that needs a human.** The ambition is an order-of-magnitude improvement in carrying work across interruptions, not a claim of measured speed. A literal “100×” would need a defined baseline and repeatable evidence.

[Try the interactive study](studio.html) · [Capability inventory](../FEATURES.md) · [System contract](architecture.md) · [Release gates](../PLAN.md). The study uses fictional work, never executes a command and resets on reload. Everything below is a proposed product contract.

### The selected workspace

[Spaces + Agents](spaces.html) combines the [first-launch choice](spaces.html#welcome), preview search with leader keys and quiet request badges. Guided setup can be replayed without a new account or workspace. Open [Review queue](spaces.html#queue) in the current space to follow activity across machines. It points back to the original sessions. See the [selected interactions](decisions.md#first-launch-commands-and-attention--selected) for defaults and the [implementation plan](../PLAN.md#guided-setup-after-the-first-working-slice) for the guided exercises.

### The earlier Studio layout study

Start with a single terminal in **Focus**. The + menu (Alt T) adds independent shells, browser tabs, review notes, agent notebooks and task tools. **All tabs** (Alt O) searches across tasks. Rename a tab or close it there; reopen the last closed tab for that task. A tab selects a view of the work, not a second checkout. In the lab, agent names are notebook labels, not executable commands.
 
**Customize → Workspace** shows a live desktop miniature. **Pair** puts work beside a shell, **Stack** gives each a wide row and **Studio** adds a browser. Select a diff in place of a conversation without losing the other panes. Drag seams or use arrow keys. Phones show one active tab at a time. Pin favorite launchers below the tabs. Keep task navigation in a drawer or pin it on desktop. Hide the status bar, tab names or extra design controls independently.

**In the study:** Ridgeline is an illustrated example website, not Gentrix wallpaper. Its mobile view, guide and trail controls operate locally. Terminal commands are limited to the listed examples, not executed on the host. A note is a note, not a message delivered to an agent. The inspector, layout, grouping, navigation, inbox, decisions and appearance controls illustrate the proposed flow. Use the [feature map](feature-map.html) for the complete plan, including surfaces not present in the study.

## “Show me” in a conversation

[Try the guided review](presentation.html). In Work or an agent notebook choose **Present**. A temporary browser opens beside the discussion, or above it on a phone. Try Relay, Prompt and their hybrid Trace. A preference tried in the demo is **not** a decision. **Keep choice** records it; **Discuss** interrupts playback. Review the notes, remove anything private and save the recap to the originating thread. Finish never applies a setting, sends a prompt or closes your own browser.

The offline study provides eight interactive stops and scripted questions, not a live model. Read aloud uses an English device voice. Dictate needs browser support, microphone permission and an installed on-device English recognition pack. Denial or missing support leaves the text editor available; there is no automatic hosted fallback. The browser starts from independent example data. Reloading clears study notes.

**Production flow.** An agent offers an agenda inside an existing task, not a new agent session. The user chooses which viewer should present and whether to hear narration. A stop names a question, a view and a specific artifact revision. Reuse the corresponding tool instead of converting everything to screenshots:

| Stop | Evidence to present | What the user can take back |
|---|---|---|
| Design, localhost or remote service | Isolated browser, host and route, device width and selected element | A choice or annotated capture, including its revision |
| Editor, Git or Bay draft | File range, before/after hunk and checkout or draft identity | A review comment, not permission to write or publish |
| Terminal, tests or logs | Selected output range, host, command and exit status | A finding; rerunning needs its own approval |
| Gents or another harness | Selected answer, competing proposal or pending question | A follow-up for the original thread; a plain CLI gets an unsent draft |

**Interruptions are part of presenting.** Stop narration and queued navigation before opening the microphone. Freeze the current evidence while the user speaks, points or types. Let the agent answer on that stop or branch into another tool; return to the same question. Backgrounding, device handoff or losing control stops capture. Never treat a spoken “yes” as approval to run, publish or grant access.

**Finish is a handoff.** Review decisions, objections, open questions and next actions with links back to evidence. Save once to the task before dismissing temporary views; if saving fails, keep the draft open. Restore the previous pane, selection, scroll and unsent text. Close only resources created for the presentation. Offer to keep a useful preview. If the host disconnected or a revision moved, label the old capture instead of claiming the demo is live. A second viewer keeps its own layout.

## The hard choice

A tab-first tool makes every return trip a search for the right tab. An agent inbox alone is bad at running an editor, REPL or build. An IDE per worktree makes a five-minute investigation feel like provisioning a project. **Give the work a stable address, then make terminal, conversation, diff and preview views of that work.** It can start as a nameless shell. Naming it, adding an agent, opening a new device or moving a pane never replaces it.

| Alternative considered | Keep | Reject |
|---|---|---|
| A tiled wall showing every agent | Saved visual arrangements, glanceable overview | Mandatory miniature terminals, scan cost proportional to agent count |
| A chat-only inbox | Structured replies, questions, approvals, replay | Treating a full-screen TUI as text messages or asking a model to run `cd` |
| IDE centered on Git | Fast branch isolation and actionable review | Requiring Git, issue metadata or a worktree before opening a prompt |
| A primitive plus an empty plugin store | Small composable API, replaceable surfaces | Asking a new user to assemble search, recovery, keymaps and attention management |
| A synchronized desktop | Portable intent, optional shared stages | A phone reshaping the desktop or stealing keyboard control on attach |

## Spaces above, agents below · default navigation

[Interaction decisions and regression checks](decisions.md) · [Try the spaces-first study](spaces.html) · [Compare the earlier indexes](navigation.html) · [Walkthrough and tradeoffs](handbook.html#navigation)

**Find a place.** The upper list is stable: machine → space. Local comes first. With one machine, omit the grouping row until another machine is connected. A space is a named desk, not necessarily a repository. Its tabs each remember a split layout and last focused pane. Pick a space to resume where you left off. Ordinary new terminals inherit the space's machine unless explicitly changed.

**Find a person or process.** The lower list is a set of shortcuts, not another owner. Prefer a short purpose and machine over a stack of names. Show the path and a miniature split map on hover or keyboard focus, without selecting, sending input or clearing attention. An explicit jump resolves the original pane by ID, unfolds its machine, selects the containing space and tab and focuses that pane. Back returns to the exact prior pane and draft. An unavailable target must not open another identically named agent.

**[Focus](spaces.html#focus) is a temporary desk, not a second home.** Ordinary agent rows only jump or preview. In Focus the add button appears on hover or keyboard focus, and stays reachable on touch. A check means already included. Add via the picker, Shift+F while hovering or keyboard-focusing the row or an existing Gather selection. Keep one tile per original, with independent geometry and a visible source path. Exit hides the desk without changing control. Clear releases it. No launch, migration, shared draft, new project or duplicated attention item.

**One editor per agent.** A linked tile starts read-only. Edit here is explicit, never implied by selection, drag or typing. The previous editor becomes a reader and names the new editor. The original can take editing back under the same rules. A nonempty draft, pending input or unverified connection blocks transfer. Provide a route to the draft, not a force button. Record or erase it at the owner. Hiding a read-only original leaves a return card, never stops its session and never starts a parking timer. Removing a clean tile or clearing Focus restores hidden originals. If a writer cannot safely return, keep the set open and identify the blocker. Losing a host pauses input; a replaced occupant never inherits the tile. See [host arbitration](architecture.md#focus-control).

**Choose how much to see.** Start with Spaces above Agents. Resize their divider or collapse either section independently. Projects opens a searchable explorer, not a permanent sidebar section. Gather from one result or across projects. Focus changes desks rather than opening another menu. Group by explicit project identity, not by two folders having the same name. Keep a non-project start path. Offer editable work columns and a live agent board on demand: a review can be blocked while one of its agents is still running. Neither board needs to occupy the permanent sidebar. Clearing a notification, settling a thread, closing a pane and deleting a checkout are four different actions.

**[Arrange panes](spaces.html#arrange).** Every tab remembers its own split tree. Drag a header over another pane for an edge preview or center swap; Escape cancels. Click the grip for illustrated target, direction, rotation, balance and size controls. Resize a seam with the pointer or arrows. On narrow screens stack the same panes without discarding their wider geometry. In Focus an agent dragged from the sidebar adds a reader. Moving an existing tile changes neither process location nor editing authority.

**[Customize navigation](spaces.html#settings).** A space keeps a live miniature of its last tab, highlighting the active pane even as you drag the divider. [Mini maps](spaces.html#tabs/mini_maps) is the default; [Detailed maps](spaces.html#tabs/detailed_maps) adds larger diagrams and harness icons. Use the two buttons beside Agents to switch from [Nested sub-agents](spaces.html#agents/nested_sub_agents) to [Inbox](spaces.html#agents/inbox) without saving or losing the filter. Fold routine work before unanswered questions. Only a sub-agent has an Inbox Sub-agent badge; the preview names the parent; show the parent task on hover, keyboard focus and touch. Try settings before saving them in [navigation](profiles.md).

**[Gather and Release](spaces.html#gather).** Compare a set of agents without reorganizing the desk. Use Add to Focus only if you want to keep arranging or editing that set. A selection can include a worker already in Focus. Show each original only once, never its unsent input. Release or Escape removes the temporary tiles, leaving the draft, selection, active split, scroll position and existing links in place. Going to an original is an explicit navigation action instead. A future agent request to gather its reviewers uses the same view operation, not another delegation.

**[Machines](spaces.html#machines).** Map and List are presentations of one set of hosts. Searching a route or inspecting a host does not switch execution. Local environment in this study affects eligibility for the next agent launch only. Unlike a full server shutdown it must not stop existing work. If all remotes go offline, show why no destination qualifies. Keep automatic placement opt-in and limited to new work with compatible account, checkout and context. [Full comparison and dependency audit](../research/comparisons.md#c3--t3-code-vs-orca-after-a-month).

The standalone study models these interactions locally. It does not connect hosts. It tests a different tab model from the existing lab, where an individual tool occupies a tab. The earlier A–E experiment is historical, not a choice of navigation modes in Spaces. The comparison lab's saved preference is not changed by this proposal.

## One vocabulary

- **Place**: where code runs. Local is ready without an account. Remote, WSL, container, Bay and approved cloud destinations disclose their real host and boundary. A project may span places.
- **Project**: optional family of work (repository, monorepo slice, several repos, server, directory or scratch). No one-to-one assumption between directory and conversation.
- **Task**: the durable bookmark users select. Has a stable ID, human name, parent, tags, optional branch/workspace, activity and zero or more runs. The initial shell gets a task without a dialog. Archive hides it, not its files.
- **Pane**: a view onto a terminal, thread, document, preview or other resource. A running program belongs to the host, not to its pane. A pane can move, be viewed twice or have no viewers. A **layout** arranges panes; a tab owns one layout, not a process identity.
- **Request**: an actionable question, conflict, failure or decision with an owner and evidence. Not a notification count. The same request in sidebar, phone and CLI has one ID and at most one accepted decision.

No compulsory place → project → workspace → worktree → thread → tab → split tree. People see a flat task list with optional grouping. Experts can nest groups/pins, create smart lists or organize by client, project, stage, host, issue, tag, agent, deadline, personal order or activity. A task can appear in several views but counts once. Stable tie-break: pinned order, chosen sort, immutable ID. Search includes collapsed and archived work with clear labels. Sorting by urgency must not move a row out from under the pointer.

## Day one, without configuration

1. Launch into the current directory and user's interactive shell, with real terminal focus and no network dependency. OS launch without a directory uses the user's home. A small dismissible hint offers **Find or run**, **Split**, **Start agent**. No tutorial tab forever. In an existing matching task offer focus or a new shell; never guess an agent resume target.
2. `Start agent` lists locally available supported adapters and custom command **without** reading accounts or installing software. Show binary, working directory, permissions, endpoint, model and billing owner when known; unknown stays visible. Let the user choose Gents, OMP, Pi, Claude Code, Codex or another installed program. A plain program gets a terminal, not fake structured controls.
3. In Git, default ordinary shells to the existing directory. For a second independent writing task suggest a branch worktree from a named base; show dirty/untracked files left behind and disk/setup costs. Choose shared explicitly. No automatic stash, branch reset, network pull or repository setup scripts. For a Bay project show Draft/Live and barrier independently. Reuse a validated binding; never silently run unconfined instead.
4. While work runs, the row shows one useful fact: “Waiting · approve tests · 12m”, “Review · 2 files”, “Running · indexing”, “Unknown · last seen 3m”. Show a small source/age disclosure on focus. No spinner implies success. Select a request, inspect its exact command/diff/target, decide or comment, return to the previous pane and scroll anchor. A resolved request disappears from actionable count, remains in history.
5. Close the window: running continues. Reopen at the previous viewport with a **Since you left** divider, not an auto-scroll to the bottom. A host reboot creates explicit recovery choices. Open a review directly from a notification; publish only the reviewed revision. End by archiving or choosing deliberate teardown with a preview.

## Visual system and screen behavior

The default desktop has **two permanent regions**: a quiet task rail and the active surface. One narrow shelf appears for relevant assets (preview, changed files, jobs, ports). Never make a user hunt in a permanent third inspector. The study's guide/reset chrome is for research only.

| Area | Default | Expand on demand |
|---|---|---|
| Rail | Spaces above Agents, machine headings, compact status + place, Needs you, search | Manual groups, multi-select, saved filters, drag handles, recently closed, host health and resource totals |
| Header | Name, branch, place, boundary, active state | Provenance, path, owner, elapsed, limits, route, cost, peers, actions. Copy individual fields, stable link or sanitized support bundle. |
| Main | Real shell for shells; work view for structured agents; adjacent terminal when useful | Work/terminal/changes/recovery, open previews as peers. A panel that doesn't apply says why or stays out of the way. |
| Shelf | Relevant actions, never duplicate the full action menu | Jobs, warnings, forwarded ports, transferred files, selected context, environment repair. Collapsing does not stop work. |
| Palette | One search for tasks, commands, paths, recent jumps and settings | Prefix `>` actions, `@` places/people, `#` tags/IDs, `:` paths, `?` help. Scope chips and preview disclose targets. Empty results offer create/search elsewhere, never auto-run. |

**Workspace:** [Prism](studio.html) is the selected presentation. Start with a shell, [split it](splits.html) repeatedly or pick a layout as a shortcut. Themes, backgrounds and panel settings are independent of the Gentrix identity.
 
**Color:** [Themes](themes.html) offers 34 packaged palettes and a four-swatch Custom slot. The Vim collection adapts the surfaces and accents of [Desert](https://github.com/vim/vim/blob/master/runtime/colors/desert.vim), [Peachpuff](https://github.com/vim/vim/blob/master/runtime/colors/peachpuff.vim), [Gruvbox](https://github.com/morhetz/gruvbox), [Solarized](https://ethanschoonover.com/solarized/), [Dracula](https://github.com/dracula/vim), [Nord](https://github.com/nordtheme/vim), [Kanagawa Wave](https://github.com/rebelot/kanagawa.nvim), [Tokyo Night Storm](https://github.com/folke/tokyonight.nvim), [Catppuccin Latte](https://github.com/catppuccin/nvim) and [Rosé Pine Dawn](https://github.com/rose-pine/neovim), not their syntax rules. Switching colors never switches the scene, layout, typography, density or motion preference.

**Source influence:** [Brand kit](https://david-1.brand-kit-4zt.pages.dev/) · Funnel Display headings, Inter controls, CommitMono code. Weave identifies Gentrix, Trace identifies terminals and Prompt marks command search. These are original Gentrix designs, not approved Source logos. The gallery reports contrast for its heading and button pairs, not a certification of every UI state.

**Starting state:** Source, Matrix and [Weave](marks/weave.svg). New spaces open the [empty launcher](spaces.html#start) unless a tool is selected under [Workspace → New spaces](workspace.html). This does not change any existing tab. It is independent of split order. Themes owns the palette: hover or focus to preview without writing preferences, select to apply. Background owns only the scene and its controls.

**Identity and motion:** Weave identifies Gentrix, not the individual tools. Keep the workspace mark still after entry. Use [Stitch, Signal and Orbit](marks.html) for opening, activity and indeterminate waits respectively. Always pair a loader with status text, remove it when work ends and never delay a transition to finish a loop. Still and system reduced motion take priority over animation.
 
**Adding a surface:** + means a tab. Split previews positions and shows the active shortcuts. Choose a position or invoke its shortcut directly, then use the same searchable chooser there. Terminal contains Plain shell and the harnesses. Existing tabs can be placed without cloning them. Cancel leaves the tree and sessions unchanged. [Try the split flow](splits.html).
 
**Motion:** Expressive adds a translucent cursor echo and short pane entrances. Subtle uses a quick fade and slows the background. [Background](background.html) offers Matrix, Aurora, Constellation, Ripples, Contours or Off. Choose intensity and speed independently, then compare colors on that scene. Still and system reduced motion freeze scenes. Never delay the real insertion point or animate the output itself. The study keeps the native caret for non-ASCII input; production needs terminal cell measurements, including wide glyphs and IME.

**Production criteria:** Pair every color with a shape, text or icon. Bundle monospace with explicit fallback; support normal/bold/italic, emoji/CJK and per-display scaling. Start with 8 px rhythm, 14 px UI and terminal, 1.45 UI leading; terminal line height configurable independently. Ship dark, light, high contrast and system palettes. Test WCAG AA contrast, reduced motion/transparency, 200% zoom, no-color TUI, large touch targets, full focus order, screen-reader line review, composed input and text direction in labels. Don't announce every output byte.

**Responsive:** wide: split 62/38 as a suggestion, not a compulsory dashboard. Medium: stack or keep the last used pane, other panes in a tab strip. Under 745 px: rail becomes a drawer, one pane at a time, swipable siblings with equivalent buttons, large next/previous controls above keyboard, modifiers latch visibly, Esc/Tab/arrows and paste preview. The phone opens read-only. It may zoom, pan, reflow ordinary history and inspect changes without resizing a full-screen app on a monitor. On explicit takeover show the resulting size change. Support external keyboard and tablet split view. No hover-only information.

**Personalization:** drag a divider or use directional commands, rotate a tree, swap, stack, zoom and restore, float, tear into windows, merge, lock, undo layout changes, save a named layout or return to default. Keep physical window bounds per screen, logical layout portable. Unknown monitor goes to the nearest visible screen. Detached inspectors retain task identity. Grouping, keyboard mode and theme are independent. Share a view intentionally; local selection, sidebar width, scrollback and drafts never follow someone else's mouse by default.

## High-value flows to perfect

### The return ticket

Every jump caused by attention, search, a deep link or an agent suggestion stores a private return ticket: task, pane, cursor/selection, scroll anchor, filter and unsent draft reference. A single Back reverses it. If the pane vanished, reopen retained output at the closest known line with a visible gap, never respawn the job. When twelve agents finish, batch informational notices and offer a change digest; put a permission decision above them. When two clients answer, show the winner and consume no second effect. Quiet hours defer sound, not discovery. A snooze is private unless reassigned explicitly.

### The morning after a reboot

“Saved through 18:42 · interrupted” should put the user back among the same tabs and splits, with the old prompt visibly read-only, not a blinking cursor suggesting a live shell. Show gaps since the checkpoint and check remote work independently. Offer **Inspect history**, **Resume conversation** when the exact adapter session matches, or **Start new run** with the proposed directory and command. A restored screen proves neither that a file was saved nor that a deployment finished. Reconcile outstanding effects before retrying. See [Orca O35](../research/orca.md) and [T3 T175](../research/t3.md) for the distinction between reattachment, display and continuation.

### Address a view, not a title

A space is a named layout collection, not a required project or an execution boundary. Copy a space, tab or pane reference even when names repeat. Show the resolved place, containing views and current occupant before sharing or sending. A tab can move without changing its ID. Opening a reference requests access, not control. A future app pane must identify its publisher, requested data and **Disconnect** action; where embedding is unsupported, explain why and offer a separately confirmed external launch if available.

### One gesture, inspectable consequence

A remote program prints `http://localhost:5173/app?q=1#form`. A normal click resolves the **emitting place and network namespace**, finds the matching listener, reuses a scoped loopback route or proposes a safe temporary one, and preserves path, query and fragment. Two projects can use 5173; binding a different local port must not open yesterday's server. Show the mapping and active viewers in the shelf. Plain Copy preserves text; **Copy reachable URL** is separate and expires. An untrusted terminal link cannot approve a forward. No listener yet? Follow the lifecycle until timeout, show “still starting,” cancel cleanly. Explain hardcoded origins, TLS or callback limitations, don't silently downgrade.

Drop a screenshot into a remote agent: preview destination, size and redactions, transfer once to a restricted workspace staging area, check completion, deliver the path or native attachment exactly once. Local same-filesystem shell? Quote its path rather than copy bytes. Pasting text, an image, multiple files, directories and a URI list are distinct. If a client disconnects after upload before paste, show **Uploaded · insert?**; never inject into whichever pane happens to be focused later. Remote → local downloads require deliberate save, collision choices, cleanup and receipts. Browser clipboard permission denied? Provide a file picker/text area, not an empty success.

### Review without archaeology

Select a turn, task, branch or comparison point. Show changed files including renames, modes, deletes, ignored/untracked boundaries, binary assets and submodule pointers. Switch unified/side-by-side, collapse context, hide whitespace, open base/current, stage selections and leave comments tied to blob and line range. Show other writers' changes separately or label attribution unknown. Select a browser element or failing test, add the evidence to a draft, preview exactly what the agent will receive. Rebase a comment when possible; mark obsolete when ambiguous. For rewind explain tracked files, unsaved buffers, provider conversation and external actions separately; create a recoverable snapshot first. Prefer a fork over overwriting uncertain work.

Publish is one guided action with reviewable steps, not one indivisible operation: inspect staged/untracked and base → local commit → push → create/update PR or stack → watch CI/review → optionally request a fix. If a step fails, keep earlier receipts and resume at that boundary after reading remote state. Do not recreate a PR after a lost response. An approved edit is not permission to publish. Support terminal-only review and external tools as peers.

### From a swarm back to one decision

**Proposed flow, not a compatibility claim:** Gents or Pi requests a Codex reviewer in a split and a Cowork, Grok or other specialist in a new tab. Check each installed adapter and account first. Preview the brief, selected artifacts, isolation, remaining limits and destination; show an unavailable reason rather than silently substituting another agent. Each accepted launch yields a visible child linked both ways, including its own requests, output and result. Reply to that child only if supported; for an observation-only native child, identify the controlling parent. A provider switch instead previews a bounded handoff and omissions; it does not create a parallel worker or imply native continuity.

The distinction draws on [T3 T54, T57–T58](../research/t3.md), [Orca O121](../research/orca.md) and [Herdr H71](../research/herdr.md). These are precedents for context selection, placement and reporting, not evidence of those specific agent pairings.

A task can ask three agents to inspect the same immutable base in parallel and a fourth to synthesize. Declare read-only reviewers, isolated writers, dependencies, deadlines, token/cost ceilings when observable, output shape and cancellation ownership. Fan-in shows dissent, linked evidence and missing replies rather than an average verdict. Promote one patch, compare two or keep both. Closing the parent **view** has no effect; explicitly stopping its run previews owned children versus detached independent services. A provider limit pauses with a choice, never silently changes account or model.

### Org-scale without the cockpit

Single shell: hide rail, no provider prompts. Many clients: per-client collections and protected private names in notifications. Operator: machine-first grouping, latency, stale hosts, open services, no agent required. Maintainer: review queue across repos, CI failures, linked issues. Pairing: share only selected task or pane, show audience and active controller, request keyboard, revoke, expire. Presentation mode suppresses sensitive names and incoming previews; it cannot retroactively redact already shared terminal pixels. Public screen sharing defaults to no history. A plain terminal client can still attach on a headless host.

## Input contract

`Primary` is Command on macOS; use a non-conflicting terminal chord such as Ctrl+Shift on Linux/Windows. The web study also accepts Ctrl/Command+K. Ship a configurable leader (initially Ctrl+Space where available), timed sequences, visible key table, literal leader, remap inspector and conflict report for OS, browser, IME, terminal and nested mux. `Esc` dismisses *our* transient UI; otherwise it goes to Vim. Never consume Ctrl+C, Ctrl+D, wheel, mouse selection or paste just because a helper exists. Select-to-copy is optional. Keyboard-only parity for context menus and move/resize. Remember per-task draft separately from terminal input; multiline paste into a shell gets preview and bracketed paste where supported. Broadcast has explicit recipient list, transient banner, per-target readiness and single-action disarm; no silent background fan-out.

## How to judge “better”

Run identical tasks against each product on supported platforms, with novice and expert cohorts, rotation to avoid learning effects, and a keyboard-only pass. Measure time and incorrect targets, not star counts. Pre-register: launch a plain shell without decisions; find a hidden blocker among 30 within two navigation actions; inspect a remote URL in one trusted gesture; recover the previous viewport with Back; answer once from a second device; recreate a saved setup on a fresh machine without leaking a grant. Count accidental interrupts, lost drafts, misrouted pastes and duplicated publishes as failures even when the stopwatch improves. Evaluate discoverability after a week, not just demo speed.
