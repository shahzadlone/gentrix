# Portable setup · one dotfile, explicit local authority

**Promise:** on supported clients, identical profile bytes plus the same versioned built-in assets and declared dependencies yield the same logical setup. No implicit per-machine drift. Missing fonts, unavailable backends, smaller displays and different local paths must be visible, not faked. A dotfile cannot transplant a live process, approve a new machine, supply a missing CLI or reproduce pixels across different displays.

[Example `gentrix.toml`](../examples/gentrix.toml) · [Experimental equality probe](../lab/probes.py). This is a proposed contract, not a released loader. The probe covers a deliberately named subset: identity, layout proportions, navigation references, canonical digest and target availability. It is **not** a validator for untrusted profiles.

## Try your shortcuts in the study

Open [Import shortcuts](bindings.html) directly or choose **Customize → Workspace → Import shortcuts**. No account is required. **Import directly** accepts a starter, pasted text or a UTF-8 file up to 256 KiB. The study understands a subset of tmux prefix and binding directives, literal Rex `rex.bind` / `rex.unbind` calls, T3 `keybindings.json` rules, Orca v1 key maps and Herdr TUI `[keys]` or desktop `keys.json`. It does not run Lua, follow includes or execute commands. Prefer a small shortcut excerpt; don’t paste secrets or a whole shell setup.

Check the leader first, then the split directions and pane navigation. A command that launches a program is not a layout shortcut. Check conditional and platform rules individually: selecting one makes it global. Resolve duplicate keys before applying. **Merge** keeps other active bindings; **Replace** replaces custom shortcuts, not built-ins. **Reset shortcuts** clears only custom keys. The limit is 512 rules.

By default **Alt+Shift+Left / Right / Up / Down** and **Alt+Shift+W** open the picker for that side or the full window. Choose what goes there next. The corresponding actions are `split.left`, `split.right`, `split.up`, `split.down` and `split.window`. A custom binding can take over a default chord. The picker prefers an available custom shortcut, including leader sequences such as **Ctrl+B → %**. Release the leader, then press the second key within 2.2 seconds; Esc cancels. Placement keys work in study shells and prompt drafts, but selection, editing, input composition and OS/browser shortcuts take priority.

### Optional agent handoff

1. Choose **Migrate with an agent**. Use your existing ChatGPT or Claude account outside the study. For [Codex](https://developers.openai.com/codex/auth) or [Claude Code](https://code.claude.com/docs/en/authentication), follow the official CLI sign-in instructions in your own terminal. A browser login alone doesn’t authenticate a CLI. Already have another provider? Pick an agent you’ve signed in to yourself. Check plan access and usage limits there.
2. Choose an agent, source and any of **Shortcuts**, **Appearance**, **Startup & environment**, **New Bay defaults** and **Navigation**. Read or copy the migration request. It contains supported values and the selected format, not your source text. Paste it into the chosen app and separately supply only the sanitized lines you want to share. That app’s privacy and billing terms apply. Never paste credentials, keys or sign-in codes here.
3. Paste the plain TOML reply back into Gentrix. It must start with `schema = 1` and contain only requested sections. Review it like an untrusted file. Neither pasting nor reviewing applies changes. The study doesn’t authenticate, inspect your machine, send files or run an agent.

Design references: [Herdr desktop’s copyable migration prompt](https://github.com/herdrdev/herdr-app/blob/v0.1.21/defaults/frame/welcome/main.js) and [TUI prefix guidance](https://herdr.dev/tui/docs/quick-start/), [Rex’s optional migration and key recap](https://www.superlogical.com/rex/changelog#mac-0.1.0-preview.21), [T3 Code’s skippable provider setup](https://t3.codes/docs/welcome-page) and [Orca’s choice of agent or blank terminal](https://orca.dev/docs/first-session). These are onboarding references, not claims of compatible authentication or session migration.

### Review a Gentrix study profile

Choose **Gentrix** for a full profile or just the sections you want. For example, this needs no shortcut rows:

```toml
schema = 1

[workspace]
auto_start = false
startup = "Plain shell"
environment = "Host"

[bay]
mode = "inherit"
suggestions = true

[navigation]
tabs = "mini_maps"
agents = "nested_sub_agents"
alerts = "badges"
park_seconds = 600
bay_empty_seconds = 600

[appearance]
theme = "Source"
background = "Matrix"
```

- **Appearance**, **New spaces**, **Startup tool**, **Terminal default**, **New Bay defaults** and **Navigation** are separate, initially unchecked options. Review changes before selecting them. For settings only, clear the shortcut selection; even in Replace mode this leaves custom keys alone. Invalid settings are unavailable, not silently substituted. Other sections, including layouts and routes, don’t take effect.
- Appearance replaces the current look immediately. Missing fields take study defaults. `Source` and `Matrix` are the default theme and background. Weave and Prism are fixed; older `mark` and `design` values do not change them. A fresh export shows `theme`, `motion`, `finish`, `density`, `leading`, `background`, `intensity`, `speed` and `[appearance.custom]` with `base`, `panel`, `accent`, `secondary` hex colors. Use the exact names from an export.
- `[workspace]` → `auto_start` is `false` by default. [New space](spaces.html#new-space) asks for a name and machine, then shows the [launcher](spaces.html#start). Choose a tool under **Workspace → New spaces** to set `auto_start = true` and `startup` together. **Show launcher** switches it off without losing the preferred tool. This applies only to newly created spaces, never on revisit or when parking a last tab.
- `startup` names the **Startup tool**. It has no effect when `auto_start` is false. Use `"Plain shell"` (default), `"Browser"`, `"Work"` (Gents), `"Changes"` or a harness such as `"agent:OMP"`. Switching does not replace open tabs or drafts. When updating older files change `"Terminal"` to `"Plain shell"` and `"Preview"` to `"Browser"`. This is a view, not a startup command.
- `[workspace]` → `environment` is `"Host"` out of the box. Choose `"Bay"` to preselect an isolated terminal for new shells and agents. Review **Terminal default** separately on import, or change it in [Workspace](studio.html#/appearance/Workspace). With Bay auto-start, a brand-new space opens [New Bay review](spaces.html#bay-new) before creating a Bay or starting the tool. Browser and Changes do not start a Bay. To open a different terminal, choose Host or Bay → Just once. Set for space remembers the choice when the terminal opens, including the specific Bay. The next picker shows Space default with a check. Expand Space default → Use profile default to preview a reset; it clears the override only on launch. Space overrides never rewrite this file; they last for the lifetime of the sample space. An agent already running in Bay keeps its execution boundary when launching children.
- **Navigation** controls [Spaces + Agents](spaces.html). Set `tabs` to `"mini_maps"` (Mini maps, the default) or `"detailed_maps"` (Detailed maps). Set `agents` to `"nested_sub_agents"` (Nested sub-agents, the default) or `"inbox"` (Inbox). The two controls in the Agents header switch only the current view. Open Projects on demand.
- [Customize navigation](spaces.html#settings) previews the choices. **Profile · gentrix.toml → Open file** stages only navigation from a schema 1 study profile. Missing keys keep their prior values. Unknown view names or invalid types block that section. Browser preferences upgrade automatically; for older files, use the names above or download a fresh copy.
- [Alerts](spaces.html#settings/alerts) uses `alerts = "badges"` (Quiet badges) unless you choose `"grouped"` (also show a brief summary). Both keep the same requests and updates. **Review queue** is a tab you open, not a third delivery preference. The first-run choice and tutorial progress belong to this browser, not the shared configuration.
- **Try now** applies until reload. **Save defaults** remembers views, alerts and recovery timers locally. **Use built-ins** stages Mini maps, Nested sub-agents, Quiet badges and both 10-minute timers. **Download gentrix.toml** writes a new navigation-only file; copy the keys you want into an existing `[navigation]` table instead of defining it twice. Full profiles use Import shortcuts → Gentrix → Review profile → Navigation. Use the same local server and browser for shared defaults between the studies.
- **New portable profile** exports current settings, custom bindings and the current split when present. **Update an existing profile** merges only active `[bindings]` entries, retaining other entries, comments and sections in the downloaded copy. Check private data before sharing. Neither mode overwrites the original file. Browser storage can be unavailable, especially on `file:` URLs; download a copy to keep your changes.

### New Bay defaults

[New Bay defaults](spaces.html#bay-settings) controls where a **new** Bay edits files, not whether to use a Bay. The study uses sample machines, not your system configuration.

- `mode = "inherit"` (default) follows the target machine’s Bay setting. If that machine has no mode configured, Gentrix preselects **Live Mode — Original Workspace**. An unreadable setting is not evidence that it is absent.
- `mode = "original"` preselects **Live Mode — Original Workspace** even if Bay prefers Draft. Edits affect the original files directly.
- `mode = "copy"` preselects **Draft Mode — Copy Workspace** even if Bay prefers Live. Allow extra disk space for the copy and additional saved states.
- `suggestions = true` (default) allows context-specific suggestions with reasons. Use `false` to turn them off. A suggestion never changes the selection. You can still choose either mode during review.

Import either key alone to keep the other preference. An unknown key, unsupported mode or quoted boolean blocks the Bay section. A new export carries the preferences, not a machine’s resolved mode. Neither a profile nor a one-time choice changes Bay configuration, grants access or switches an existing Bay’s mode.

### Recovery timers

**Park for** on the [tab review](spaces.html#shelf) uses your configured duration. Pick **Unlimited** (like detaching without a deadline) or **Custom** in seconds, minutes or hours for this one parking operation. Neither edits the profile. If Unlimited is already your default, it appears only once. Recovering cancels the deadline; parking again uses your default.

[Customize navigation → Recovery](spaces.html#settings/recovery) previews both deadlines. Set either field to a positive whole number of seconds (1–2147483647) or the quoted string `"unlimited"`. The defaults are 600 each. Missing keys retain current choices. **Keep parked tabs** (`park_seconds`) applies to newly parked tabs, never an individual pane, Space or disconnection. **Stop an empty Bay** (`bay_empty_seconds`) requests a grace period **after verified empty**, not inactivity. Explicit Bay rules win. Unlimited keeps that empty runtime available unless host policy says otherwise.

[Rehearse with Aurora](spaces.html#settings/recovery): set both values to 5, choose **Try in a new sample Bay**, then the tray on Pulse → **Park tab**. Recover before zero to cancel, or watch termination followed by the independent empty countdown. During that countdown use **＋ → Terminal → Bay → Aurora → Plain shell** to cancel shutdown. A Host shell does not count. The Bay preference resolves once per run. This page models occupancy and checkpoint results locally. A real host must prove them.

## Three artifacts, only one required to share

| Artifact | Contents | Handling |
|---|---|---|
| `~/.config/gentrix/gentrix.toml` or platform config equivalent | Entire portable intent: versioned baseline, settings, keyed routes, key tables, layouts, presentation, packs by digest and recipes. | User owned. Honor XDG, allow explicit path. Share via Git/dotfiles, symlink manager or deliberate profile publish. Never execute it as Lua/shell. |
| Private bindings and approvals | `(profile identity, route ID, target tuple, intent digest)` → approved local peer/path/UUID/program, workspace policy, grant expiry, OS-keychain references. | Local only. Changes that affect execution require review; typography changes should not invalidate unrelated approvals. No credentials, login sessions or executable search paths in the portable data. |
| Local state | Window coordinates, scrolling, last focus, draft, journal, cached views, device-only overrides, recent paths, downloaded artifacts. | Excluded from exports by default. An exportable layout captures relative geometry and logical references only. Never confuse this with encrypted backup. |

A single file is sufficient for the default install and named built-ins. Vendored assets may be content-addressed bundles alongside it, or referenced by immutable digest with explicit retrieval. No automatic dependency updates. Portable routes are symbolic. `studio / atlas-checkout / gents` can point at the same verified remote host from a laptop and a desktop; `local / source / shell` may intentionally refer to different directories. Both are **bindings**, not string replacement of `$HOME` in commands.

## Reproduce the study

1. Read the example. `schema = 1` defines parsing; `daily-1` is an immutable defaults revision, not “latest.” `layout.build` gives Work 62% and Terminal 38%; `layout.inspect` gives Changes 70% above Terminal. Compact mode uses tabs without rewriting the saved tree. Project then host grouping, ordered pins, 800 ms grouping of notifications, overnight quiet hours and literal-leader escape are deliberate.
2. Machine A knows both `studio/atlas-checkout/gents` and `lab/beacon-draft/omp`. Machine B knows only the first. Both show the same projects, keys and layouts. B shows **Beacon — bind required**. Choosing it previews the missing pieces, does not launch a local substitute. Approve the right destination locally. Verify the effective target identity, barrier and program before the first run.
3. Move the dotfile via Git. On next reload show `+ route`, `~ key`, `− template`, unresolved references, capabilities and effects. Apply purely visual changes atomically; queue structural changes for named windows, keep live programs and unsent drafts. Removing a route hides its bookmark, never kills the job or deletes the checkout. A changed automation or target suspends that action until reviewed.
4. A looser **adapt** policy may choose a fallback font or collapse an unavailable panel while preserving the original plan and displaying the differences. **Exact** rejects unresolved mandatory dependencies and keeps the last good view. Never adapt permission, barrier, provider, actor, billing account or launch target.

## Resolution and round-trip rules

- Start at compiled, versioned baseline → portable user file → explicitly selected named profile → approved, namespaced project presentation or recipe → device presentation overrides → ephemeral window overrides. No checkout config can install a pack, bind a key globally, start a process, access a secret or grant itself network policy. Organization restrictions are a ceiling, never an ordinary last-writer value. Support an ignore-local-overrides mode for exact reproduction.
- Strict UTF-8 TOML, bounded depth and file sizes. Reject duplicate and unknown keys with source span and nearest known key. IDs are restricted portable identifiers; labels are Unicode and may repeat. No ambient environment expansion, code evaluation, floating point weights, network includes or wildcard filesystem discovery. If optional fragments are supported, use an ordered, rooted, digest-checked list; expand into a single self-contained normalized export. Cycles or escapes fail with the whole chain.
- Scalars replace. Lists replace in order, never append implicitly. Named tables merge by stable key. Use an explicit remove operation for inherited entries. Unset is not empty. A key chord has normalized modifiers, context, precedence, timeout and a documented fallthrough. Reject indistinguishable conflicts and a prefix that shadows a leaf without an explicit timeout. Exact mode requires a way out of every mode. Show OS-reserved keys and IME conflicts before activation.
- Validate identities and forward references only after resolving all tables. Reject duplicate route IDs, missing templates, cycles, nonsensical weights and impossible min sizes. A saved layout is an ordered tree of split(axis, integer weights, children), stack(active, children), leaf(resource role), optional overlay(anchor, return focus). The example is the two-leaf shorthand. Reduce/nest deterministically with largest-remainder rounding and stable tie ordering. On a small screen collapse the least recently used secondary pane into a tab; re-expand from logical geometry, not accumulated pixel error.
- Canonical identity: expand pinned defaults, resolve aliases, reject unsupported schema, sort object keys, preserve array order, UTF-8 compact JSON of strings, booleans and bounded integers, SHA-256. Comments, whitespace, field order and line endings don't affect it. Store **intent digest**, **resolved dependencies digest**, **local readiness report** and **effective presentation digest** independently. [The lab](../lab/probes.py) hashes the parsed specimen before expansion, not the eventual production format.
- Configuration UI and CLI edit the same model. Preserve unknown future versions by refusing to rewrite. Retain comments, order, newline convention and managed symlinks in source edit mode; never replace a symlink with a plain file. Read-only path? Show patch/copy, no shadow file. Check previous digest before saving; if external changes collide, show a three-way diff. Write via same-filesystem temp, flush, atomic replace, directory sync and bounded recovery copies. Watch parent for rename-based saves, debounce, validate as a unit. Reject a bad update with line, reason, previous revision and retry, never reset to defaults silently.
- Optional sync is **publish a revision, then adopt it**, not a multi-writer file watcher. Git remains authoritative in file mode. Concurrent edits to independent named groups can be proposed as a merge; overlapping order, keymaps, automation or grant-bearing fields require choice. A profile synced via Defra remains inert until selected. Never send raw local bindings, launch tokens or recent directories.

## Surface to expose

| Proposed operation | Must show or do |
|---|---|
| `gentrix config init` | Optional; write a minimal file only on request. Running without any file works. |
| `gentrix config check --strict` | Parse and validate offline, list missing pins and unsupported settings, no downloads, commands or changes. |
| `gentrix config explain bindings` | Winning layer, overridden values, scope conflicts, actual platform chord and literal fallback. |
| `gentrix config export --exact` | Standalone expanded intent with schema, defaults revision, font/theme/pack digests and relative layout. Preview excluded data. |
| `gentrix config plan` / `apply` | Side-by-side setup drift, affected windows, needed local reviews, pending restarts; apply only the reviewed revision. |
| `gentrix route bind` | Resolve one ID locally. Present exact target, workspace and execution implications; no remote action until intentional open. |
| `gentrix config rollback` / `--safe-mode` | Prior working presentation without executable extensions; reach settings even after a bad remap. Does not restore files or change running processes. |

These are interface proposals. For an executable demonstration **today**, run `python3 lab/probes.py Portability` from the project root. No Gentrix binary is needed.
