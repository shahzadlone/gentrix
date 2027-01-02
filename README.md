<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="design/marks/gentrix.png">
    <img src="design/marks/gentrix.gif" width="100%" alt="Gentrix">
  </picture>
</p>

<h3 align="center">One workspace for your shells, agents and browsers.</h3>

<p align="center">
  <a href="#try-the-design-lab">Try the lab</a> &nbsp; / &nbsp;
  <a href="FEATURES.md">Features</a> &nbsp; / &nbsp;
  <a href="design/architecture.md">Architecture</a> &nbsp; / &nbsp;
  <a href="PLAN.md">Roadmap</a> &nbsp; / &nbsp;
  <a href="#research-ledger">Research</a>
</p>

Imagine starting a build on your workstation, asking four agents to review a change, then closing your laptop. On your phone, you see the one question that needs an answer. Back at your desk, the build, browser and reviews are still together.

**Gentrix is a multiplexer designed around the task.** Ask one agent to bring in a team, follow their work across machines and return to the same layout. Park a tab to keep all its panes running out of view. Recover it from any Space.

> **Today: [an early Linux runtime](#run-the-linux-runtime) and a [browser design lab](#try-the-design-lab).** The Rust runtime runs real programs. The design lab simulates the wider product. The [native workbench](research/desktop-trial.md#native-workbench) is a separate experiment. Cross-machine orchestration is still a design goal.

**[Engineering direction](PLAN.md#technical-planning-baseline):** one Rust multiplexer, independent clients. Start with libghostty-vt, Qt Widgets and a private DefraDB.rs catalog. Gentrix owns the pane model and interaction design. Replace framework components only where the [evidence](research/gui-toolkit.md) justifies it.

<p align="center">
  <a href="https://raw.githubusercontent.com/shahzadlone/gentrix/main/design/gentrix-teaser.mp4">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="design/gentrix-cover.webp">
      <img src="design/gentrix-teaser.webp" width="100%" alt="Gentrix preview: Source and Matrix, agent navigation, a browser and Git review">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://raw.githubusercontent.com/shahzadlone/gentrix/main/design/gentrix-teaser.mp4"><strong>Quick look · 0:28 · MP4</strong></a> &nbsp; / &nbsp;
  <a href="https://raw.githubusercontent.com/shahzadlone/gentrix/main/design/gentrix-tour.mp4"><strong>Full walkthrough · 2:27 · MP4</strong></a> &nbsp; / &nbsp;
  <a href="design/decisions.md#combined-workspace--accepted-interactions">Design decisions</a>
</p>

One Gents prompt opens four harnesses. Compare their reviews, park a layout, follow a message between machines, then see how a **Bay cold handoff** could restore files and conversation history on another host. Both films are silent, captioned recordings of the design study. The sandbox, agents and connections are simulated. If your browser downloads an MP4, open it in your video player.

## Run the Linux runtime

Developer build for x86-64 Linux (5.11+). Use a **disposable, trusted account** with a private `XDG_RUNTIME_DIR`. This is not a sandbox: programs running as your user can control that user's local sessions. Don't use it for important work yet. The keeper owns the real terminals; stopping it interrupts jobs. Stopping the node disconnects views but leaves the keeper running.

From the repository root, with Rust 1.100.0, a C compiler, Bash, curl, patch, tar, xz and sha256sum:

```sh
bash tools/bootstrap-vt.sh
bash tools/bootstrap-defra.sh
cargo build --locked
python3 tests/runtime.py
```

The bootstrap steps verify and install libghostty-vt 1.1.0 with [two local fixes](tools/vt) and the DefraDB.rs 0.20.0 lean kit under `target/native`. The fixes preserve the insertion point after resizing a full-screen app and spaces in copied wrapped lines. Rebuild the VT when these inputs change. No runtime downloads or remote database are needed. `gentrix start` and `gentrix open` start missing local services in the background. To supervise them yourself instead, run `target/debug/gentrix-keeper`, then `target/debug/gentrix-node` in separate terminals, waiting for each to print `ready`.

```sh
gx=target/debug/gentrix
pane=$("$gx" open -- /bin/sh -i)
"$gx" attach "$pane"
```

Type `echo mid` **without Enter**, then press `Ctrl+]` to detach. If supervising the services yourself, restart **only the node**. Run `"$gx" attach "$pane"` again, type `point` and press Enter. The original shell prints `midpoint`. Run `exit` when done. Use `"$gx" list` to see process identities, grants, exit status and whether terminal output finished draining.

- `browse [QUERY] [--instance BOOT KEEPER]` finds panes on the running desk using the same search as `search`, including `task:PREFIX` and exact `label:Build`. Nothing opens automatically. Use arrows or j/k to choose, Home/End or g/G to jump, Page Up/Down or b/f to page, r to refresh and q to quit. Check the full task ID below the list. Enter watches that screen **read-only**, even when parked. If placement changed, check the new row and press Enter again. Ctrl+] returns to the list; a finished screen stays visible until then. Browsing never starts services, takes input, changes guest size or recovers a tab.
- Press `/` for a new filter in `browse`. Type or paste one line, then press Enter to search. Choose a row again before previewing it. Backspace removes the last character, Ctrl+U clears the field and Ctrl+G cancels without losing your previous selection. Apply an empty field for all panes. Limit: 4096 UTF-8 bytes, no control characters. The field is visible in your terminal but does not go into shell history or the command arguments.
- Press `i` on a selected row to check full IDs, placement revisions and tab state **as listed**, without opening a terminal screen. The same-label count includes removed panes. Scroll with arrows or Page Up/Down. Press `i` or Ctrl+] to return to the list, then `r` to refresh. Enter never opens output from the ID page.
- In a clipped `browse` preview, use arrows or h/j/k/l to pan. Home and End go to the left and right edges; Page Up and Page Down move by a screen. **Pan** shows the first visible column and row. This holds a position, not a frozen image: new output continues to paint there. Press c to follow the cursor again. Changing the guest grid size or switching between normal and alternate screens also resumes following. These keys are local to the preview; writable `attach` still sends them to the program.
- `attach PANE --read-only` watches without taking input. A smaller terminal follows the cursor; resizing your window changes only your view. The rescue client uses true color with `COLORTERM=truecolor` or `24bit` or a `-direct` terminal, approximates colors on `256color` terminals and honors `NO_COLOR`. It paints styled text, not guest escape sequences, links or images. It forwards raw input, not every desktop input mode.
- When the host supports `viewport.image_notice`, `attach` and `browse` say **Images omitted** while the guest has inline graphics. Text readers receive no image pixels. Attach uses the bottom row for this notice and keeps following the guest cursor. A one-row attachment keeps the text instead. Use the desktop to see supported images.
- The local service accepts 64 client connections. A writable terminal normally uses two (input and display); read-only rescue uses one. Layout and pressure watches, other windows and CLI commands also use connections. The node’s own event feed is separate. At capacity, close an unused viewer before opening another. Closing a viewer does not end a job.
- `capture PANE` prints the visible text grid, one physical row per line. Spaces at a soft wrap stay part of the text; trailing spaces at a hard break are trimmed. `history PANE` returns the first retained scrollback page, oldest first. Continue with `history PANE FRAME START COUNT` (1–64 rows). On `Gap`, the frame changed: request a fresh page. A page with `gap: true` has lost the original history anchor.
- For background programs, `open --grid 107x39 --cell-pixels 9x17 -- /absolute/program` sets the grid and pixel reports **before the program starts**. `split` and `project-open` accept the same display options. Defaults: 80 columns × 24 rows, pixel size unknown. Initial dimensions grant no control. Resizing preserves the declared pixels per cell. Limits: 512 columns, 256 rows, 48,000 cells and 65,535 total pixels per axis. Changing either option with the same operation ID is a conflict.
- `resize PANE 100 30` changes the actual PTY size independently of typing. `send PANE` reads one exact fragment from stdin (1–16,384 bytes) and reports bytes written. It does not append Enter or replay partial writes.
- `open` prints a recovery operation ID on stderr and a pane ID on stdout. For scripts choose `open --operation ID -- /absolute/program args…` with a fresh 32-character lowercase nonzero hex ID. After a lost reply use `inspect ID`. `Unknown` means the effect is unresolved; **don't launch again with a different ID**. `Stale` means the original keeper is no longer authoritative.
- `gentrix pending` lists durable reservations without published receipts in reservation order. Listing does not reconcile or retry them. A request may still be in progress. `sameKeeper: true` means you can ask the original keeper with `gentrix inspect ID`; `false` means the reservation belongs to an earlier keeper. Neither a pending entry nor its absence proves that a job ran. Completed operations leave this list even if their replies were lost.
- For a passive check use `gentrix receipt ID --instance BOOT KEEPER`. A successful read returns `state: published` with the original `outcome` (possibly a refusal), or `state: unpublished` with `outcome: null` for a reservation. `Missing` means the lookup found no entry. Neither missing nor unpublished makes a retry safe. Unlike `inspect`, this never fills in a receipt. Use `gentrix describe --examples operation:ID --instance BOOT KEEPER` for the corresponding `operation.receipt` request. Results can contain private paths or history references.
- In **Operations** (under **Actions** on a narrow window), select a row or enter the ID from a lost reply. **Read journal** or Enter in the list or ID field shows the recorded result without changing anything. In a writable window **Inspect receipt** can also record a confirmed result or offer a separate review of an unreserved launch. Inspection never changes tabs, takes input or repeats the request. Changing the selection or editing the ID cancels a held action. Refresh the list to see what remains unresolved. If an earlier keeper’s reminder disappears, the displayed ID stays with that keeper.
- **Receipt request…** previews a command and JSON for the same passive check, including in read-only windows. It checks the original keeper’s supported methods without reading the entry. Copy the command to run later or pass the JSON to `gentrix observe`. Both include private IDs. Earlier keepers’ entries can’t be looked up on a replacement keeper.
- **Refresh list** keeps your reading position when the same operation is still listed. It won’t fill a cleared ID, pick a different request or take focus back from the details. If the selected row is out of view, the first action shows it for review. Press again to proceed. You can still paste an ID without selecting a row.
- The first desktop shell, **New tab**, **Split**, **Projects → Open shell** and an opted-in **New space** shell save a private reminder *before* requesting a shell. If the window disappears or another gesture wins, check **Operations** in a replacement window, even when the pending list is empty. The reminder records IDs, placement and a fingerprint, not the command, directory, draft or output. It is removed after the requesting window shows the exact result or you confirm **Dismiss reminder**. Dismissal does not cancel work or erase a receipt.
- While waiting, the window shows the shell operation ID, not a provisional terminal. You can keep typing or change spaces. A later reply won’t take input after another gesture or a change to the requested tab. If the launch reply goes missing, the desk checks the original operation once without launching again. A receipt found this way leaves input off and the reminder available for review.
- For the same progress report, use `gentrix allocate --announce …`, `gentrix desk --workspace-ui --remember --announce [--cwd PATH]` or `gentrix space-new --announce --review TOKEN --remember NAME`. Before shell dispatch, stderr includes one JSON line with `launchPending`: `operation`, `instance`, `space` and `kind` (`initial`, `tab`, `split` or `space`). No shell request means no such line. A competing first launch can still win. Only the final result on stdout confirms what happened; space creation has a separate operation.
- If the window closed **before reservation**, select the reminder and **Inspect receipt**. Only when the original keeper and catalog both confirm absence can **Finish request…** offer the shell. Review the program, directory and placement. Confirmation rechecks them and uses the original operation ID without taking input. If the launch reply is lost, Operations checks that ID once on the original keeper without resending the launch. If still unconfirmed, keep the reminder and inspect the same ID again. Older reminders, unresolved reservations and changed destinations never qualify. A first-shell reminder prevents an automatic replacement on that keeper.
- From the CLI use `gentrix finish-review OPERATION`, then `gentrix finish OPERATION REVIEW` with the returned review token. Check `program`, `args`, `shell.source` and `shell.loginRequested` alongside the destination. **Finish request…** shows the same details before confirmation. Both commands accept `--instance BOOT KEEPER`. Review alone never reserves or starts a job. After finishing, inspect the result and dismiss the reminder separately.
- For a reminder marked `needsDirectory`, re-enter the original absolute starting folder in Operations or supply `--cwd PATH` on both finish commands before `--instance`. The path isn't stored in the reminder. A replacement directory at the same path doesn't match.
- Windows show a count of saved launch reminders, including requests from other windows on this device. This is not a count of pending reservations or failed launches. Use **Refresh** if the watch is unavailable. `gentrix reminders count`, `gentrix reminders` and `gentrix reminders dismiss OPERATION BOOT KEEPER` work offline. The device keeps up to 128 reminders in private XDG state (`gentrix-desktop`); a full or unreadable list blocks new requests through this path, not existing terminals. `gentrix allocate BOOT KEEPER SPACE LAYOUT_REV [--project ID | PANE SIDE TAB_REV]` uses the same host-shell placement and retains its reminder until dismissed. Each call is a new request, never a retry.
- `gentrix desk --remember` keeps the first launch’s reminder for explicit inspection and dismissal. If another window initialized the desk first, the losing request removes only its own reminder after the node confirms it did nothing. An unknown outcome never counts as that confirmation.
- This build uses one local domain. It retains up to 128 terminal records per keeper and 1,024 operation intents in the private catalog. No automatic job relaunch. See the [build sequence](design/build.md) for the remaining gates.
- `gentrix journal` reports how many new operations each class can still admit. The counts overlap; do not add them. With 256 slots left only Recover and reviewed End can reserve; the last 128 are for Recover alone. These checks require the exact parked tab, revision and hold. `Exhausted` refuses new work without evicting any receipts. Even with no slots left you can inspect existing operations and keep using live terminals. A storage fault is different: durable decisions stay blocked until storage is repaired.

### Complete commands in your shell

Use the installed `gentrix` to print a completion script for **Bash**, **Zsh** or **Fish**. Inspect it first. For this session only, run `source <(gentrix completions bash)` in Bash, `source <(gentrix completions zsh)` in Zsh with `compinit` already loaded, or `gentrix completions fish | source` in Fish. Try `gentrix search-` and press Tab. The script suggests commands and subcommands from that build. It never queries a running desk, lists task IDs or reads a profile.

To keep completions, pick an **existing** completion directory you own. Examples: Bash with bash-completion uses `~/.local/share/bash-completion/completions`; Zsh uses a directory on `fpath` before `compinit`; Fish uses `~/.config/fish/completions`. Check your shell’s actual search path. Run `gentrix completions bash review DIRECTORY`, check the resolved path, then use `gentrix completions bash install DIRECTORY REVIEW` with the returned review token. Substitute `zsh` or `fish` for both commands as appropriate.

Only the reviewed file (`gentrix`, `_gentrix` or `gentrix.fish`) is created. No startup file is edited or sourced. A changed directory, different script, existing file or group/other-writable directory prevents installation. Open a new shell to use the file. To uninstall, remove only your installed completion file. After upgrading, review the new script before replacing the old one.

### Recover from broken shortcuts

Start `gentrix-qt --safe-mode` by itself. **Back up file…** and **Open Settings…** work offline, outside your custom shortcuts. Close the window to leave without starting a desk. Nothing automatically resets the file or saves a copy.

**Open desk with built-in shortcuts** starts local services and opens a writable window on existing work. An empty desk stays empty, even on first use. To start a shell explicitly, choose **Plain shell at Home** in the launcher or **New tab**. A rejected profile or a Bay blocks Host launches; repair it in Settings first. No command is queued while blocked. Choose **Restore profile shortcuts** to return to the profile in this window.

This differs from `GENTRIX_SAFE_KEYS=1 gentrix-qt`, which changes shortcuts but keeps normal first-launch behavior. For a non-launching CLI report, `gentrix desk --no-launch` starts services if necessary and lists the desk without requesting a shell. It cannot be combined with `--remember` or `--cwd`.

If the first desktop shell is missing, not executable or cannot be checked, the launcher stays available. No shell is requested and no launch reminder is saved. Repair the program and explicitly open a shell, or restart Gentrix with a valid `SHELL`. Refresh does not retry the skipped launch. An executable can still fail during startup (for example, a missing script interpreter); inspect those requests in **Operations**.

### Preserve a profile before repair

Run `gentrix-qt --settings` and choose **Local readiness → Back up file…**. Review the resolved source, destination and byte count. **Save new file** writes `gentrix-profile.backup` without changing your profile or starting services. This works even for rejected TOML, an empty file or broken UTF-8. It copies the file **on disk**, not unsaved edits, built-in defaults or the last approved revision. Use **Export copy…** for a validated draft instead.

The copy is owner-only, **not encrypted**. Keep it in a private local folder: comments and settings can contain secrets. The source must be a regular file you own, at most 256 KiB, without other hard links or group/other write access. A managed symlink resolves to its target. No file is created in place of a missing profile. Never replace a file at the destination.

Offline CLI: run `gentrix config backup review DIRECTORY`, check `sourcePath`, `path` and `bytes`, then `gentrix config backup save DIRECTORY REVIEW` using the returned `review` value. You can specify `--file PATH` before `backup` on both calls. If the source or destination changes, review again. After an uncertain save, check the destination before trying again.

### Review a portable profile

**Settings** and `gentrix config` use the same offline validator. The default file is `$XDG_CONFIG_HOME/gentrix/gentrix.toml` or `~/.config/gentrix/gentrix.toml`. No file is required. `config init` writes a minimal one only if absent. Use `config --file PATH …` to work with another destination.

Run `gentrix-qt --settings` by itself to edit the profile without starting Gentrix services, a desk or a shell. **Device data… → Saved text…** can read and restore separate encrypted copies even when the node and keeper are unavailable. The original login keyring is still required. **Compare setups** can inspect saved matches but cannot verify projects in this mode. Open the desk for live window details, data health and guided practice. A rejected file still needs repair on disk; the last approved copy is not permission to overwrite it.

If Settings can’t read the profile, check **Local readiness** for the error. Repair the file outside Settings and choose **Retry reading profile**. If a last approved revision is available, choose **Compare with disk…** instead. Compare the repaired file with your draft, resolve conflicts, then review. Cancel keeps the draft. Only **Apply replacement** writes the file.

If **Review changes** rejects a draft, Settings marks the line without moving the caret. Choose **Go to error** to focus the reported position. Editing clears the marker; review again to locate the next problem. Errors in the installed file or rollback are never marked on the draft.

For editor integrations, `gentrix config plan --editor -` reads UTF-8 from stdin. Success returns the usual plan. On a draft validation failure it exits unsuccessfully and prints JSON with `base` and `draftError` (`byte` from zero, `line` and Unicode character `column` from one, and `reason`). Discard positions after any draft edit or change of base. Other failures have no draft position.

```sh
gentrix config check --strict examples/gentrix.toml
gentrix config show
gentrix config explain navigation.park_seconds
gentrix config explain bindings
gentrix config plan examples/gentrix.toml
gentrix config apply examples/gentrix.toml PLAN
```

Read the changes and replace `PLAN` with the returned `plan` value. A changed draft replaces the **whole file**. A different destination, an external edit or even a comment change in the proposal requires a new review. Use `-` for stdin. `config plan --previous` and `config rollback PLAN` review and restore the previous source; `config export --exact` prints expanded portable TOML.

To keep a valid external edit as the last approved profile, open **Settings → Review changes → Approve for recovery**. For the CLI, plan and apply the installed file itself. When `sourceUnchanged` is true, applying approves those exact bytes without replacing the profile or rotating its rollback copy. Merely reading or reloading the file does not approve it.

In **Settings → Review changes** and **Review rollback**, search **Changes** by key, kind, before or after. **Value** rows show effective changes. **Origin** rows show existing settings switching between `daily-1` and an explicit `profile` value. Setting `navigation.park_seconds = 600` explicitly can change its origin without changing its value or the intent fingerprint. A key can have both rows. Filtering never limits what Apply replaces. CLI plans list these separately as `changes` and `originChanges`.

Select a setting or change to see **who uses it and when**. Desktop presentation updates on reload. A Park default affects the next hold, not a running timer. **Stored only** means this build keeps the preference but cannot use it, even after a restart. A last approved value does not authorize a launch. Check **Local readiness** for device limits. `gentrix config explain KEY` shows matching `effects`; full profile reports include the same rules for current and removed keys. They describe this build and are not part of the portable fingerprint.

**Settings → Export copy…** uses the current draft, including unsaved edits. Preview an expanded portable profile without comments, or paste/open another profile and preview an update to its shortcuts. The update adds or changes only explicit `[bindings]` from the draft. It keeps the other profile’s remaining shortcuts, settings, comments and line endings. Conflicting physical aliases or leaders require manual resolution. Neither option applies settings, copies live sessions or changes the original. Inspect routes, names and comments before sharing. Choose a folder you own, review the resolved destination, then **Save new file**. Gentrix creates `gentrix-profile.toml` owner-only and refuses to replace an existing file or symlink.

Offline, `gentrix config export draft` accepts TOML on stdin. `gentrix config export bindings` accepts JSON with TOML strings `source` (draft) and `incoming` (other profile). Both return JSON with `source` (the copy) and shortcut update counts `added` and `changed`. To save, pass the exact reviewed TOML bytes on stdin to `gentrix config export review DIRECTORY` and then to `gentrix config export save DIRECTORY REVIEW` using the returned `review` value.

**Settings → Migrate with an agent…** is optional. Select the external app, source format and sections. **Generate request** uses built-in choices only. **Copy request** copies instructions, not your profile or the reply. Gentrix does not start an agent, sign in or upload anything. Check billing and privacy in the other app, then separately give it only sanitized lines. Never share credentials or sign-in codes.

Paste plain TOML beginning with `schema = 1` on its own line. **Check reply** rejects unsolicited sections and navigation pins. Review settings and shortcuts separately; both start unchecked. After staging one, you can review the other or cancel the whole migration. **Review in Settings** updates your draft, not the file. For offline CLI checks, `gentrix config migrate request tmux bindings navigation` generates the request and `gentrix config migrate check bindings navigation` checks the reply on stdin without printing its contents.

To bring over **selected settings**, choose **Settings → Import settings…**. Paste or open a schema 1 profile. Review the values, check the groups you want, then choose **Stage selected**. Nothing starts checked. This updates the unsaved draft; **Apply replacement** is still a separate step. Both profiles must be valid.

**On this device** checks your draft with just the checked groups, including when reviewing an agent reply. It shows whether a new space would request a shell or stay empty, unavailable startup tools and the local terminal font and size. A missing font can fall back without changing the requested name. Changing the selection cancels a held **Stage selected** and checks the new combination. The check does not start programs or save settings.

- **Appearance** imports the whole look. Missing appearance fields reset to the `daily-1` defaults, including type and colors.
- **New spaces**, **Startup tool** and **Terminal default** are independent. **New Bay defaults** and **Navigation** copy only supplied values. Route pins, routes, layouts, attention rules and shortcuts stay as they were. Use **Shortcuts** to review key mappings separately.

```sh
gentrix config import plan other.toml navigation auto_start
```

Choose from `appearance`, `auto_start`, `startup`, `environment`, `bay` and `navigation`. Review the returned `changes`, `originChanges` and `readiness`. Pass the returned `source` unchanged to `gentrix config apply - PLAN`, not the imported file. For unsaved drafts, `gentrix config import stage [GROUP ...]` reads JSON `{"source":"…","incoming":"…"}` on stdin. Its `appearance` and `readiness` describe the resulting draft. Omit the groups to see the choices without changing the draft. Each TOML source is limited to 256 KiB.

If another editor saves while Settings is open, compare the original source, your draft and the file on disk. Independent edits start with the changed version selected. Choose which version to keep for overlapping edits. Staging the result starts a fresh review, **not a save**. Cancel keeps your draft. A changed symlink target requires review even if the bytes are identical. Repair invalid on-disk TOML before applying.

**Next conflict** (F3) and **Previous conflict** (Shift+F3) wrap through unresolved edits only. **Previous change** and **Next change** still show every edit, including resolved ones. Switching changes cancels a held side choice, even if you go back before releasing it.

`gentrix config compare ORIGINAL DRAFT` compares two UTF-8 files with the current profile without writing. The JSON result includes the actual disk text (the built-in template if absent), destination, validation error if any, and changed regions. `start` and `end` are byte offsets into `ORIGINAL`, with `end` excluded. The `draft` and `disk` replacements preserve line endings. Keep the result private: comments and values are included.

The fingerprint covers the resolved portable intent, not machine availability. Read `readiness` before relying on a setting. Saving does not install dependencies, bind routes, run a tool or change an active hold. Set `navigation.tabs` to `"mini_maps"` (default) or `"detailed_maps"` for larger live diagrams with pane counts. Unavailable tools and Bay defaults never authorize a host substitute. A broken external edit blocks new launches. After an approved save, `config show` can still display the last approved revision with a warning. Repair the original before writing again.

`gentrix route` checks the default profile against this device’s project catalog. Only `place = "local"` accepts a local workspace match. Use `gentrix route review ID PROJECT` with an exact route ID and adopted project ID. Check the directory, environment, layout name, tool and any previous match, then use `gentrix route bind ID PROJECT REVIEW`. **Available** means the workspace identity matches, not that the layout or tool is available. Binding never starts a job or grants execution. A changed target or layout requires another review; a renamed label or changed font does not.

**Changes** compares routes by ID, even if their labels match or their order changes. Search for **Scope changed** to find routes affected by a different place, workspace, tool, layout name or definition, or terminal environment. A rename of the label, new tags or a move alone leaves the match scope unchanged. These are portable comparisons, not checks of your folders. After applying, use **Compare setups** to review local matches. The CLI’s `routeChanges` gives each affected ID, one-based `before` and `after` positions (`null` when absent), `matchScope` and the changed fields for existing routes. The full ordered route lists remain in `changes` when edited.

`gentrix route saved` lists the private matches, including removed routes. `gentrix route forget ID REV` removes one using the returned device revision. Both work offline, even with a broken profile. Neither changes the shared file, fingerprint, running jobs or project catalog.

**Settings → This window…** compares the live desktop with the profile shown in Settings. Choose **Review changes** first to compare a proposal. The local dependency digest identifies the Qt backend, reduced-motion policy and primary font family, style and font header when available. The presentation digest covers the resulting font, size and padding, colors, active scene settings, tabs, status order and winning shortcuts, including built-in mode. A missing font can fall back to the same face, and two different profiles can look the same. These private digests are not exported, proof of glyph coverage or a check that tools are installed. After a rejected reload, compare against the last approved profile when available.

**Settings → Compare setups** compares this device with a pasted report, or two pasted reports offline. **This device** uses the saved profile, not an unsaved draft. Review the selected route and adopted folder before binding or forgetting a private match. Changing the selection or switching tabs during review cancels that choice, even if you switch back. Preview the report before copying: route IDs may be sensitive. Reports contain no project IDs or paths. They are observations, not verified identities. A matching fingerprint does not make an unavailable target local.

If this device’s report is unavailable, **This device** checks the private matches separately. **Not checked** means only the route and saved project IDs are known. You can forget a selected match, but cannot bind a new one or copy a local report until the profile and project catalog can be checked. If the matches themselves are unreadable, the window reports that instead of showing a count of zero.

Use `gentrix route report` to produce a report and `gentrix config compare-setups LEFT.json RIGHT.json` to compare two without connecting. `gentrix route details` is private: it includes local paths and saved associations, not just the report.

Select **Checks only** to see where to investigate. Select a row for advice for A (left), B (right) or both. Two identical reports may still list blockers: a route that neither device supports is not ready. A route absent from a profile is different from one without a local match. If fingerprints differ, check the route definitions before comparing folders. If equal fingerprints contradict the reported startup default or ordered route IDs, obtain fresh reports. The CLI lists `checks` and `conflicts` separately and reports `sameIntent: false` on a contradiction. These checks don’t bind a project or attempt a launch.

The Linux workspace watches the profile and its managed file target. External saves update colors, background, tab maps, tab wheel behavior and shortcuts together after composition, menus, dialogs and leader sequences finish. Invalid edits or removal leave this window's working presentation in place with a warning. Repair the file to reload, or use **Refresh** to retry manually. `gentrix config desktop` validates the current source offline and prints file presence and the active presentation choices, not font names, unused custom colors or project pins.

### Change desktop colors, panel finish, task spacing and background

Open **Settings → Customize**. Filter palettes by Dark, Light or Vim. Hover or move with the arrow keys to preview just the sample. Escape dismisses a preview. Click a tile or press Enter to select it. Editing a color copies the selected palette into Custom. Use a picker or enter six hex digits. The contrast figures cover the sample heading and selected button, not every possible terminal color combination.

Choose **Task rows → Compact** (`density = "Compact"` under `[appearance]`) to fit more rows in Spaces, Search, output matches, Activity, Parked and Recovery. **Roomy** is the default. Both show the same information. The example uses sample tasks; changing spacing doesn’t resize terminal text.

**Panel finish** changes terminal edges. **Outline** is a flat border (default). **Glass** adds a soft accent inside the frame, not over the text. **Flush** removes idle borders and fills the gaps between tiles. The focus edge, divider drag area and floating window handles remain. Preview the sample or set `finish = "Glass"` under `[appearance]`. Changing finish alone does not resize the terminal or rearrange panes.

**Cancel** leaves the draft alone. **Review changes** stages the selection alongside the rest of your draft. **Apply replacement** in Settings saves it. The offline equivalent, `gentrix config appearance theme=Delft background=Aurora speed=80 < gentrix.toml`, returns JSON with the updated `source` and resolved `appearance`; it does not write the file. Use `custom.base`, `custom.panel`, `custom.accent` or `custom.secondary` with quoted hex values to edit swatches.

Under `[appearance]`, set `theme` to one of the [34 palettes](design/palettes.js), such as `"Source"` (default), `"Delft"` or `"Nord"`. For `"Custom"`, set `base`, `panel`, `accent` and `secondary` to `"#rrggbb"` under `[appearance.custom]`. Low-contrast custom combinations can be adjusted for display without changing the file. A theme change affects terminal defaults, not colors explicitly set by a program.

`background` is independent: `"Matrix"` (default), `"Aurora"`, `"Constellation"`, `"Ripples"`, `"Contours"` or `"Off"`. Set `intensity` and `speed` separately from 10 to 200 percent. `motion = "Subtle"` slows the scene, `"Still"` freezes it, and `"Expressive"` uses the selected speed. Set `GENTRIX_REDUCE_MOTION=1` to keep scenes still without editing the profile.

The background pauses while you type, compose text, scroll or drag, and while another window has focus. It resumes where it paused. The terminal keeps updating.

In **Expressive**, toggle **Pointer shadow** and **Caret echo** independently (`pointer_shadow` and `caret_echo`, both on by default). Subtle, Still and reduced motion suppress both effects without erasing your choices.

In the appearance sample, use the arrows to move the **Cursor** or compare before and after for **Enter space**, **Park tab**, **Recover tab** and **Balance splits**. **Remove pane** shows a finished split disappearing while its neighbor stays open. **End tab** removes the whole parked layout but does not prove that jobs exited. **Close window** fades just the view; both jobs keep running. **Replay** uses the selected motion preference. **Still** freezes only the example. These samples never send input or change a live workspace.

Traces use geometry only, in a focused terminal with input control. They require a live report of canonical PTY echo (`viewport.echo`). They stay off in raw or no-echo modes, including many interactive editors and shells, and with older hosts. Selection, composition, program mouse tracking and focus loss clear them. The PTY report is a snapshot, not a way to identify passwords.

### Edit names and queries

In names, project details, list filters, Search, Actions, Shortcut help and terminal or preview Find, **Backspace** and **Delete** remove a whole character, including its combining marks. Use the arrow keys to move and Ctrl+Left/Right to move by word.

**Ctrl+U** cuts to the beginning, **Ctrl+K** to the end, **Ctrl+W** back one word and **Alt+D** forward one word. A selection takes priority. **Ctrl+Y** inserts the last cut in that field only. These cuts leave the clipboard alone. Hiding the field, leaving a private folder search or switching preview pages, workspace files or tool groups discards the cut. Configured list keys take priority in their own filters. These editing keys don’t change how the terminal handles input.

### Use terminal shortcuts

In the desktop workspace, press and release `Ctrl+Space` for the leader. The key table appears above the footer without taking focus. Press the leader again to send it literally to the focused writer. `Z` toggles zoom, `[` and `]` cycle panes, `=` balances the tab, `P` opens Search and `B` goes Back. Escape, a click, a focus change, composition or a 2.2-second timeout cancels the sequence. An unknown second key is not sent to the terminal.

Keep one primary `leader` and add another way into the same key table with `"ctrl+a" = "leader.alternate"` under `[bindings]`. Both leaders use the same commands and contexts. Repeat **the same** leader to send its own key to the writer. Mixing two leaders cancels without typing. Each leader’s repeat is reserved, so you can’t assign it to another command. Changing the primary doesn’t remove alternate leaders.

If Gentrix and tmux both use `Ctrl+B`, press and release `Ctrl+B` twice, then `D` without Ctrl, to detach the first tmux client. For a second tmux inside it with the same default prefix and `send-prefix` binding, use two such pairs before `D`. Detaching a client does not exit the program inside the session.

Press **Leader → ?** (Shift+/ on a US keyboard) or choose **Search → Actions → Shortcut help** (`keyboard.help`). Filter by a key, action or effect such as `detach` or `reload`. The list shows this window’s active keys, including temporary built-ins, not a draft in Settings. Down enters the results. **Check a key…** tries a shortcut without running it. Escape returns to the list, then to the desk. To bind a profile reload and desk reconnect, assign `refresh` in Settings.

To send a shortcut to a nested program, press and release **Leader → V** (`terminal.quote`), then press the key you want, for example **F6** or **Ctrl+Shift+F**. Only that press and release go to the focused writer, using the program’s keyboard mode. Holding the key doesn’t repeat it. Even a paste shortcut sends the key, not the clipboard. Escape cancels, as do a click, focus loss, composition or a 2.2-second timeout. System shortcuts may never reach Gentrix.

`Alt+Shift` plus an arrow previews a split without launching. Override chords under `[bindings]` in Settings. On Linux `primary` means `Ctrl+Shift` in a terminal, so `primary+k` leaves `Ctrl+K` to the program. For example:

```toml
[bindings]
"ctrl+b" = "leader"
"leader %" = "split.right"
"leader h" = "pane.left"
"leader l" = "pane.right"
"leader w" = "tab.list"
"leader c" = "tab.new"
"ctrl+shift+right" = "resize.right"
"primary+k" = "palette"
```

**Leader → F** toggles Files (`files.open`); **Leader → R** toggles Changes (`review.open`). These two actions also work on the panel controls, outside text fields. The panel leader shows only its own shortcuts. Escape cancels the leader first; otherwise it dismisses the panel and returns to the control you came from. If that control disappeared, focus goes to the navigation toggle, not a different terminal. Closing the panel while working elsewhere leaves focus there. Search → Actions shows the winning shortcuts and lets you edit them. A project pin applies to both views.

The desktop also handles `pane.up/down`, `pane.next/previous`, `pane.zoom`, `pane.equalize`, `resize` and `split` in all four directions, `tab.next/previous`, `tab.1` through `tab.9`, `settings.open` and `navigation.back`. Directional focus does not wrap. Reverse direction across an unchanged split to return to the pane you just left, even if another neighbor is closer to the center. Only mapped resize repeats. Unavailable actions are reported, not run as shell commands. Profile bindings do not run in dialogs, during composition or while reviewing terminal output.

**Next pane in this tab** (`pane.next`) and **Previous pane in this tab** (`pane.previous`) wrap in layout order, skipping minimized panes. In Search → Actions, type `leader ]` or `leader [` to preview the destination with the default keys. **Explain** shows its exact address. A change to the active tab’s layout or a switch to or from the one-pane view cancels a held pane navigation or resize shortcut. Release and press again to use the new layout.

**Last pane in this tab** (`pane.last`) returns to the last different pane you focused in this tab and window. Repeat to switch back. Unlike `pane.previous`, it doesn’t walk the layout. Zoom stays on, and neither pane changes input ownership. Moving a pane out or minimizing it clears the pair. Choose it in Search → Actions or bind, for example, `"alt+q" = "pane.last"`. Herdr and tmux last-pane imports start unchecked.

**Next open task** (`task.next`) and **Previous open task** (`task.previous`) in Search → Actions wrap across local spaces. They follow shared tab order (`gentrix tabs`), root then splits, skipping parked and ended tabs. Pins, recent visits and tab names don’t change that order. **Explain** shows the exact destination. A layout change cancels the jump. **Back** returns to the original pane. Neither command requests input control.

`task.1` through `task.9` use the first nine positions in that same order, counting the current pane. For example, bind `"alt+3" = "task.3"` to jump to the third open task, even if it’s a split in another space. A missing or already active position leaves focus and history alone and sends nothing. Herdr workspace numbers and T3 thread numbers start unchecked on import: these positions refer to Gentrix tasks, not spaces or conversations.

These actions have no default shortcut. Bind them in Settings for use from a terminal. Imported task-cycle shortcuts start unchecked: a T3 thread or Herdr workspace is not the same as a Gentrix task.

**All tabs** or **Alt+O** (`tab.all`) opens Search with one row per open tab across local spaces. Narrow by space, project path, title or ID. When several panes in one tab match, choose a pane below the list. Check the map and exact address before **Jump**. Select **Parked** or **Ended** to inspect those tabs without restarting or recovering anything. **Back** returns to the original location.

**More tabs** (`tab.list`) opens only the current space’s tab list even when every tab fits. Escape returns to the originating pane if it is still visible.

Highlight a tab on the strip or in **More tabs** and release `J` for **Preview tab panes…**. This opens Search with the tab ID, current space and Open state already filled in. It doesn’t switch tabs or read terminal text. For a split tab, press Down to choose a pane. **Jump** rechecks the tab and pane, and **Back** returns to your draft. From a terminal, bind `tab.panes` to preview its own tab.

If scrolling hides the focused destination in **More tabs**, the tab strip or **Spaces**, the first keyboard action shows it without opening it. Check the focus outline and press again. This also applies to copying a tab ID from **More tabs**, or pinning and moving the focused tab on the strip. Scrolling the destination away and back cancels a held choice.

Right-click a tab and choose **Copy tab ID**, or highlight it in **More tabs** and press **Ctrl+C**. This copies the full tab ID without opening the tab, even if it’s pinned. **Copy task reference** on the tab menu instead copies the task address of that tab’s selected pane.

Right-click a space → **Copy space ID**, or press **Ctrl+C** on the focused row in **Spaces**. This copies the full ID without visiting, including for an empty space or in a read-only window. If you scrolled the row out of sight, the first press reveals it. For a space-scoped inspection, use `gentrix describe --examples space:ID`.

**New tab** or **Alt+T** (`tab.picker`) opens a chooser. Its shortcut also works on workspace controls outside text fields, even in an empty space. The empty-space footer shows your current binding. **Terminal** offers a plain shell at Home, a reviewed folder or a project. **Task views** opens Files, Changes, Activity or Gents sessions without creating a tab. **`tab.new` starts a terminal immediately at Home** and its shortcut works only in a focused terminal. Both launch shortcuts are unavailable in read-only windows.

Search by name or description across all tools or inside one group. Down moves from search into the results; Up from the first choice returns to search. Release Enter to choose. Escape clears the current search first. In a group, Escape with an empty search or **All tools** returns to your previous filter, group, reading position and keyboard focus. Outside a group, Escape with an empty search closes the chooser. In a narrow window the choices get focus first.

`tab.1` through `tab.9` use the current strip order. `tab.last` opens the final tab in this space, not the most recently visited task. Missing positions consume the shortcut without typing. Hold the modifiers of a direct binding to show its keycap. Tab tooltips and **More tabs** also list the current shortcuts, including leader sequences. Double-click a tab that was already active to rename it. Double-clicking an inactive tab just selects it.

In **Actions and settings**, search for a position or its shortcut, **Next tab**, **Previous tab** or **Last tab in this space**. Preview the tab and its selected pane before jumping. **F1** explains that destination, not the pane you’re leaving. Positions include this window’s pinned tabs. If the position, pane or shared layout changes, choose again. **Back** returns to the original pane.

If the shared layout changes while you’re holding a modifier or waiting for a leader key, repeat the position shortcut from the start. It won’t open a replacement tab or task. Reordering or pinning tabs in this window also interrupts tab shortcuts when it changes their positions, but leaves shared task shortcuts alone. If a reload removes or reassigns a direct binding mid-chord, release the modifiers before using the new mapping. The interrupted shortcut sends nothing to the program.

**F6** then **P**, or **Pin tab in this window** on the tab menu, moves a tab to the front. Reorder pins separately from other tabs. Unpin to restore the tab to ordinary order or park it. Pins follow tabs between spaces in this window. They don't lock a session or change other windows.

Middle-click a tab or choose **Park whole tab…** on its menu to review it without switching to it. The `tab.close` binding opens that same review for the active tab. Close shortcuts from other tools start unchecked during import. Nothing parks until you confirm. Parking keeps programs running; it does not close a single pane or stop a job.

**Settings → Shortcuts** shows the Linux chord, winning action, origin and any overridden default. Search by chord, action or warning. Select a row for details. Review changes shows the proposed table before applying it. The same table is in `keyboard` from `gentrix config explain bindings`; it is not part of the portable profile digest. Availability means the desktop implements the action, not that a target exists or the OS will deliver the key.

Each rule’s `contexts` lists where it can claim a key: `terminal`, `inspector` (Files and Changes), `desk` (workspace controls, including empty spaces) or `window`. A leader applies outside the terminal only if at least one enabled follow-up key works there. A direct shortcut does not extend the leader. The guide and its tooltip show only the choices for the current context while the leader is active.

In **Shortcut help** and **Settings → Shortcuts**, type a full sequence such as `Ctrl+A → F` or `ctrl+a f` to find its exact rule. Repeat the same leader to look up its literal escape; mixing two different leaders won’t match. **Shortcut help** uses this window’s active keys. Settings searches the profile or the reviewed proposal, and resetting an alternate sequence resets the shared rule, not the alternate leader.

Choose **Check a key…** and press a shortcut or leader sequence. Release each key to see the winning action, scope, overrides and list-only bindings without running anything. Escape closes the check. After editing, choose **Review changes** to test the proposed profile. The check uses the table on screen even when this window is temporarily using built-in shortcuts.

Review remembers the setting path or portable shortcut you selected, together with your reading position. Changing a leader can change the displayed keys without moving the selection to another chord. If a binding disappears or you cleared the selection, review does not pick a replacement. Switching pages or changing the shortcut filter cancels a held reset.

In the settings and shortcut filters, **Down** enters the selected row or chooses the first visible match. **Up** from the first match returns to the field. Opening a setting from Actions fills the filter immediately. You can change the query or switch pages while the profile loads; the reply won't put you back. If you browse while a review is pending, open **Changes** to see its result.

**Reset selected key…** removes one custom chord from the reviewed draft. Its built-in action, if any, becomes visible again. Other chords stay as edited, including any new shortcut for the displaced action. If the source has changed, review it first. Check the proposed table before applying. **Edit or import… → Current draft** keeps existing Park and Remove review keys selected; close actions from imported excerpts still require explicit selection.

To bypass custom terminal and list shortcuts, launch `GENTRIX_SAFE_KEYS=1 gentrix-qt` or choose **Use built-in shortcuts** in Settings → Shortcuts or the action palette. This window switches immediately, without changing the file, permission checks or other settings. Saving or reloading a profile does not turn the override off. The table in Settings still describes the profile. **Restore profile shortcuts** uses the last valid mapping in this window; repair the file first if there isn't one. `gentrix tabs --workspace-ui` or `gentrix desk --workspace-ui` includes the independent `builtinKeyboard` and requests the local font family.

**Shortcuts → List navigation** edits Search, the action palette and Activity separately. Page Up/Down move by a page; Ctrl+Home/End select the first or last visible result. The query keeps focus. Assign Ctrl+J/K for stepping if you want them, or choose **Off** to leave a key to the text editor. Down enters the results; Up from the first row returns to the filter. These bindings never apply to terminal input. Review the draft before applying it.

With a screen reader, press Down from the filter to hear the selected result without opening it. **Actions and settings** identifies the command or setting and flags unavailable actions. **Activity** distinguishes identical leader states by position in the filtered list, output state, placement, space and exact task address. An ambiguous address requires a choice; Down selects the first visible match without jumping.

```toml
[list_keys]
search_next = "ctrl+j"
search_previous = "ctrl+k"
palette_last = "off"
activity_first = "alt+home"
```

Use the `search_`, `palette_` or `activity_` prefix with `first`, `last`, `page_up`, `page_down`, `previous` or `next`. Each active key must be unique in its list, including inherited defaults. `gentrix config list-keys < gentrix.toml` shows the available chords and resolved lists. Add `search_next=ctrl+j` to stage a change, or `search_next=default` to remove the override. The command returns a draft without writing the file.

### Bring your shortcuts

Select a mapping or **Add row**. **Record direct…** captures a Linux shortcut. **After leader…** records just the following key or chord, without assigning a new leader. Release the key to fill the field. Escape, switching windows or waiting 15 seconds cancels. Recording never runs the action, selects an unchecked mapping or writes the profile. **Review changes** checks the selected mappings together for conflicts.

A tmux `prefix2` or an additional Rex prefix is offered as an unchecked `leader.alternate`. Review it before including it. Unlike separate Rex sequences, a Gentrix command after any leader becomes available after every leader. Commands from a different Rex prefix also start unchecked.

Open **Settings → Shortcuts → Edit or import…**. Edit the current draft or choose a format, paste a small excerpt, open a UTF-8 file or load a starter, then **Read mappings**. Supported subsets: tmux prefix and bind/unbind directives, literal Rex `rex.bind` / `rex.unbind`, T3 key rules, Orca v1, Herdr `[keys]` or desktop JSON, and Gentrix TOML. No shell, Lua, includes or program arguments are executed. A dynamic Lua expression can make the rest of the file ambiguous; supply isolated literal calls instead. Limit: 256 KiB per source, 512 review rows and 512 effective profile bindings including the leader and literal leader.

Check the leader and each split direction. Scoped rules start unchecked: selecting one makes it global in the focused-terminal key table. Choose a safe replacement for unsupported lines or leave them unchecked. **Merge** updates selected chords and retains other custom keys; selecting a new leader replaces the previous one. `remove` releases a custom chord. **Replace** keeps only selected custom keys; **Reset shortcuts** clears all custom keys. Built-ins remain underneath. **Review changes** stages the draft, including other unsaved edits. Check the proposed shortcuts, warnings and source before **Apply replacement**. External changes require a fresh review.

For Herdr TUI, the first prefix is the proposed leader. Additional prefixes start unchecked as alternate leaders. A capital letter includes Shift, `meta` means Alt and `super` means Meta. Import individual digits or `1..9` ranges for `switch_tab`, `switch_workspace` and `focus_agent`. In older `[keys.indexed]` tables, `tabs`, `workspaces` and `agents` take modifiers only. For example, `agents = "alt"` proposes nine shortcuts. Choose task and agent mappings individually because their destinations differ from Herdr’s.

Select only one action per physical shortcut, including removals. For example, `primary+k` can resolve to `ctrl+shift+k` on Linux. To remove a portable shortcut, use its profile chord rather than the platform expansion. Review rejects overlapping aliases instead of guessing which one you meant.

For offline review, `gentrix config shortcuts read tmux FILE` returns suggestions, source locations and supported actions. Other formats: `rex`, `t3`, `orca`, `herdr`, `gentrix`. Supply only the selected `chord` and `action` values as a JSON array:

```sh
printf '%s' '[{"chord":"ctrl+b","action":"leader"},{"chord":"leader %","action":"split.right"}]' |
  gentrix config shortcuts plan merge -
```

`plan replace ROWS.json` and `plan reset` use the same review flow. Nothing is written until `gentrix config apply - PLAN` receives the returned `source` bytes exactly (no extra newline) with the matching `plan`. The desktop uses `config shortcuts stage MODE -` to edit an unsaved JSON draft `{source,rows}` without reading the active file.

### Rearrange existing panes

If you change a preview while holding its confirmation button, release it and confirm again. If another dialog opens as the review closes, the older action is canceled. This applies to rearranging and moving panes, parking tabs, and opening a shell from a folder or interrupted layout.

Focus a pane, then press `F6` and `A` or choose **Arrange existing panes** on the tab. Preview a clockwise quarter turn, a swap or moving the focused pane beside a different pane in this tab. `pane.rotate` opens the same review. Cancel leaves the tree untouched. Apply changes the shared layout, not the running jobs. Each window keeps its own divider proportions for surviving forks, selection, zoom and input ownership.

Choose **Place beside a split group** to move the highlighted pane beside the entire outlined region. **Target group** lists only dividers outside the moving pane’s ancestry. Hover over the group or use its accessible description for the pane IDs. If every divider contains the moving pane, choose a different pane first.

In **Rearrange panes** or **Move pane**, choose **Pane paths…** (Alt+P) once the preview is ready. Use Up and Down to compare any pane’s tab, revision and path through the dividers before and after the proposed change. The path starts at the outermost divider and describes the shared docked layout, even for a tiny or floating pane. Tab enters the selectable text. Escape returns to the preview without applying it.

The line under **After** shows the minimum pane area in logical pixels for this window, including its minimized strip. It says **one pane at a time** if the proposed layout won’t fit. With zoom on, it describes what you’ll see after restoring. Resizing the pane area cancels the review. Other windows use their own available space; these measurements don’t travel with **Copy request**.

Drag the six-dot grip beside a terminal’s status to another pane. The dashed outline marks the source. Release over the highlighted center to swap, or an edge to place. Escape, releasing outside the preview or releasing before the new highlight appears cancels the drag. To pick a destination and review the before and after maps, click the grip or focus it and press Enter or Space.

```sh
gentrix arrange-review TAB REV rotate
gentrix arrange-review TAB REV swap FIRST SECOND
gentrix arrange-review TAB REV place PANE below ANCHOR
gentrix arrange TAB REV --operation ID place PANE below ANCHOR
 gentrix arrange-review TAB REV group PANE right FORK --instance BOOT KEEPER
 gentrix arrange TAB REV --operation ID group PANE right FORK --instance BOOT KEEPER
```

Use `left`, `right`, `above` or `below`. Get the tab ID and revision from `gentrix tabs`. Use `arrange` with the reviewed arguments to commit. A concurrent change invalidates the old revision; refresh and review again. Parked tabs must first be recovered. A client without `pane.arrange` can still inspect individual jobs but cannot treat a rearranged tab as an append-only tree.

`group` puts a running pane beside **both sides of a divider**, including every nested pane. Use the divider’s `fork` in `splits`. If the tab has no explicit IDs, count from 2 in list order. Once IDs are shown, always use them, not their position: a new parent comes before the group it wraps. Don’t sort the list. The pane must be outside the group and cannot already be on the requested edge. `describe --examples task:ID --target JSON` offers a valid group preview when one exists. Clients without `pane.arrange_group` can still inspect individual jobs, but cannot read a tree whose divider IDs are out of order.

In **Rearrange panes** or **Move pane**, **Copy request** copies the read-only JSON that produced the verified preview. Pass it to `gentrix observe` to review the shared layout again. It contains identifiers and revisions, not the operation ID, a reserved tab, window geometry or a command to apply. A new move preview proposes new IDs. Changing the target or action disables copying until the new preview is ready.

To reverse a change, open the same picker and choose **Undo shared arrangement** or **Redo shared arrangement**. Check the before and after maps: another window may have made the last edit. This changes the tree for everyone, not focus, input or divider sizes in other windows. Each window remembers proportions for up to 16 recently removed dividers. Local divider undo is separate.

```sh
gentrix arrange-review TAB REV undo --instance BOOT KEEPER
gentrix arrange TAB REV --operation NEW_ID undo SOURCE --instance BOOT KEEPER
```

Use the review’s `source` for `SOURCE`. `NEW_ID` identifies this application, not the original edit. For redo, review again at the new revision and use `redo` in both commands. `pane.arrange_history` retains the last 16 shared edits per tab across node restarts, not keeper replacement. A new arrangement discards redo. Splitting, moving, closing a pane or parking the tab ends the chain. `Missing` means there’s no step in that direction; `Stale` means review again.

Direct pane drags and reviewed arrangements use a fresh operation ID on the original keeper, including each Undo and Redo. If the reply is lost, Gentrix checks the ID once without repeating the edit. **Operations → Inspect receipt** shows the recorded tab revision. The live layout may already be newer; refreshing does not replay an earlier arrangement or move keyboard focus back to it.

### Move a pane between tabs

With `pane.transfer`, move a running pane into a new tab or place it beside an exact pane in another tab. Both tabs must be live, in the same space and bound to the same project (or both without a project). Recover parked tabs first. A new tab needs at least one pane left behind. Moving the last pane into an existing tab retires the empty source tab, not the job.

```sh
gentrix move-pane-review SOURCE_TAB SOURCE_REV PANE new
gentrix move-pane-review SOURCE_TAB SOURCE_REV PANE beside DEST_TAB DEST_REV ANCHOR SIDE
```

Get IDs and revisions from `gentrix tabs`. Choose `left`, `right`, `above` or `below` for `SIDE`. Review `before` and `after`, the space and any project root. Review changes nothing. Use the returned `request` exactly, including its instance, layout and tab revisions, pane IDs, operation ID and, for `new`, the proposed tab ID. Use `retire` when `request.retire` is true and `keep` otherwise.

```sh
gentrix move-pane BOOT KEEPER LAYOUT_REV SOURCE_TAB SOURCE_REV PANE keep new NEW_TAB --operation ID
gentrix move-pane BOOT KEEPER LAYOUT_REV SOURCE_TAB SOURCE_REV PANE keep|retire beside DEST_TAB DEST_REV ANCHOR SIDE --operation ID
```

Both tabs change together or neither does. The same task, terminal, working directory and input and size control follow the pane. If the layout changed before confirmation, review again. On a lost reply the window checks the original operation once without repeating the move. It follows the pane only if the live layout still matches the reviewed result and no newer gesture took precedence. If the lookup fails too, use **Operations → Inspect receipt** or `gentrix inspect ID --instance BOOT KEEPER`, even after the source tab has gone. Don't generate a fresh request to recover an uncertain move.

### Watch without attaching

**Activity → Watch** follows all tabs from the Activity snapshot in a separate read-only window. Events arriving while you reviewed that snapshot are included. Pause keeps the last cursor. Resume checks that same keeper and interval. The window holds the latest 256 events; losing older displayed rows is different from a missing interval. **Gap** stops the watch until you explicitly take a **New snapshot**. A replacement keeper needs a new Activity view.

Select a program and choose **Watch tab** to subscribe only to its tab at the same snapshot. This includes every pane in that tab. If a pane moves out, you’ll see the transfer, not its later activity elsewhere. Other tabs can account for skipped sequence numbers. **New snapshot** keeps the same scope. Reopening that watch brings back its window, including a paused cursor or filter. **Watch** and **Watch tab** can run side by side.

Moving the last pane out retires the source tab. Its Watch stops and keeps the transfer record, cursor and earlier rows. The receiving tab’s Watch continues. If the transfer fell in a gap, **New snapshot** can confirm retirement but cannot reconstruct the missing events. This is not End or proof of job exit.

Select a row for its target, limits and undo boundary. Press **F1** in the list or right-click → **Explain** for the exact record. **Copy receipt request** copies the explanation’s `receipt` JSON for `gentrix observe`. Only events tied to a durable operation offer this lookup. **Copy inspect command** copies a separate command that can record a confirmed result. Neither button runs the lookup. Changing the selection or losing the event from the list cancels a held action. If **New snapshot** fails, the gap, previous events and cursor remain visible for another attempt.

Watch opens with focus in the filter. Search loaded events by sequence, event name, tab, operation or review. Down enters the results, Up from the first returns to the filter, and Escape clears it. Screen readers can read the count in the filter and the event scope on the focused sequence. Incoming events don't announce their contents or select themselves. Filtering doesn't pause the subscription or change its cursor. Hidden events still count toward the 256-event limit. As older rows leave, Watch keeps the same reading position while that event remains available.

Paste a full ID or use `task:`, `pane:`, `run:`, `tab:` or `space:` with an ID prefix. Watch matches only identifiers recorded in each event, not today’s layout. For example, `task:` finds the opening record, while `pane:` also finds a split anchored there, transfers, stops and removal. A tab filter matches the reporting tab, so each side of a transfer has its own row. A space move names both spaces. Paste `hold:OPERATION` or `hold:OPERATION/tab:TAB` to match a particular Park and its reminders.

**Copy watch request** copies the same `gentrix observe` request the window uses for its next nonempty page. It keeps the subscription (one tab or all tabs), not the local filter. It starts after the displayed sequence, not the selected row. If a new page arrives during the press, nothing is copied. Pause first to hold the starting point steady. After a gap you can still copy the old cursor as evidence, but you need a new snapshot to copy a working continuation.

For scripts append `--explain` to `gentrix events --after CURSOR [--wait MS]` to receive the same explanations keyed by sequence. Add `--instance BOOT KEEPER` to pin the original desk. Neither observations nor copied commands carry input grants.

`gentrix describe` lists the methods negotiated with the running node, their CLI forms, effects, results and storage restrictions. Discovery grants no control. `gentrix events` returns a live layout and program snapshot with a `resume` cursor. Use `gentrix events --tab TAB` for one tab. Continue with `gentrix events --after CURSOR --wait 5000` (0–5,000 ms; default 0). Each response returns the next `resume`, even when no matching activity arrived.

For a quiet desk, `gentrix events --after CURSOR --wait-change` waits for **one nonempty page** in that cursor’s scope. Use its `resume` for the next page. This has no deadline; interrupt the client or close the receiving pipe to cancel. It accepts `--explain` and `--instance` like the bounded read. New hosts offer `events.follow`, so idle layout and Activity watches don’t wake on a timer. Older hosts use successive bounded reads. Neither path skips a `Gap`.

For a single tab, stop following when a `transferred` event has `retired: true` and its `source.tab` matches the subscription. Current keepers still deliver retained pages through that transfer. Once caught up, `--wait-change --explain` and `gentrix observe` report `{"refused":"retired"}` instead of waiting forever. A lost interval still reports `gap` first. Bounded reads remain available for checking the cursor. Older keepers may keep waiting after retirement.

For JSON clients, copy the `events.subscribe` request or select it from `describe --examples`. With a task selected this watches its **original tab**, including its other panes, not the task after a move. Without a task this watches the whole keeper. `gentrix observe` returns a snapshot and a `next` request. Send `next` back unchanged for a poll, or set `next.page.waitMs` to 0–5000 for a bounded read. Each page includes explanations and a new `next`, even when empty. Use the new cursor, not the last matching event. A quiet interval isn’t completion. A gap requires a fresh snapshot; a changed keeper or mismatched tab refuses the request.

To wait without a deadline, **replace** `"waitMs":0` with `"waitChange":true` in `next.page`. Include exactly one of these fields. The result is one nonempty page, not an open stream. Each `next` keeps your chosen wait mode, keeper and tab scope. Closing the receiving pipe cancels just that reader.

With `events.review_due`, **Activity → Watch** shows **Park review due** once per tab still held when the keeper observes its deadline. The `review_due` event names the Park operation, tab revision and deadline and observation times in milliseconds since boot. Closing windows or restarting the node does not restart the clock. A reminder is not a signal or a new receipt. Use `gentrix parked` to check current holds after a gap or when joining late. Older clients that cannot read a reminder receive `Unsupported` for that page rather than skipping it.

On a Park or reminder event, **Check hold** reads that tab on the original keeper without advancing Watch. The result is dated by event sequence. A new hold on the same tab does not count. Copy the address into **All parked** to find the original tab, or use just `hold:OPERATION` to see the remaining members of a group. Use Down to select a result before recovering it.

In **Search → Actions**, select a command or setting and press **F1**, or right-click its row → **Explain**. This works even for unavailable actions. Check the target, operations, expected events and undo limits **before** opening a review. A pending choice is not a destination or a receipt. **Copy preview command** is available only for a supported read or preview; it copies identifiers, not control. Refresh checks the original keeper and layout. If either changed, reopen Actions. Use **Activity → Watch** for events that actually occurred.

**Search → Actions → Show operation** filters the negotiated methods by capability or syntax. Inspect the protocol, limits, storage status, effect, result and exact selected pane. **Copy scope JSON** copies context only, not a request. **Copy example** is available for pinned reads and previews, never an input, launch or layout change. Running a read can still disclose sensitive output.

Use your Actions list keys to browse from the filter. **Down** enters the results; **Up** from the first match returns to the filter. A screen reader reports the method, its storage status, whether there’s an example and what it does. If you scroll the selection out of view, the first press of any Copy button shows the method without touching the clipboard. Check the preview and press again to copy.

Choose **Window…** to inspect the desk that opened Show operation. **Copy window ID** identifies this window only until it closes. Two windows on the same keeper have different IDs. **Copy scope JSON** also includes this ID, but a `gentrix observe` request never picks a window or changes focus.

**Current place** returns the reader to the active pane or empty space without moving focus to a terminal. A split’s percentage describes the incoming side of that divider when docked, not a share of the whole window. Where available, `weights.anchor` and `weights.incoming` give the unrounded proportions, even when the incoming pane is on the left or above. A floating pane’s visible rectangle is separate from its docked share.

**Now** shows the two visible branches of a divider in physical order. In the JSON, `visibleDivider` gives `pixels` and `minimum` for `left` and `right` or `top` and `bottom`, excluding the handle. A null value means there is no visible pair here. Saved docking proportions can still be available.

**Last divider edit here** records the last applied share, balance, emphasis or undo in this tab and window. The window JSON’s `view.lastDividerEdit` shows the action, tab revision and actual `before` and `after` pixel pairs: left then right for `columns`, top then bottom for `rows`. These are historical, not the current window size. `fitCandidates` lists panes passed to automatic fitting, not confirmed terminal resizes. A canceled review leaves the record alone. A manual divider move, tree edit, float, dock or minimize clears it. It isn’t saved across restarts.

Each **Divider** has a `fork` ID within its tab, even before the first rearrangement. `anchorPanes` and `incomingPanes` count the full branches on each side, including nested, floating and minimized panes. Use the divider ID and tab revision for `group` placement, not the row number or either count. Before copying, Gentrix rechecks the keeper revision and this window. Closing or leaving the inspector or changing the clipboard cancels a pending copy.

**Displayed grid** is the screen you’re reading. **Last received** appears if this view received a different grid, for example during Review. In window JSON, `controls.displayedGrid` and `receivedGrid` contain columns (`cols`) and rows. `sizeActivity` distinguishes `none`, `requesting`, `controlled`, `resizing` and `releasing` here. A pending request isn't a grant. `dividerFit` is `off`, `ready` for a committed divider move, or `paused` (for example when floating, without a visible pair, or in Review). Neither a received frame nor a resize receipt proves that a program has finished redrawing.

**Copy window JSON** shares a snapshot of all listed spaces and tabs, including parked tabs, in shared layout order. Each tab lists its root pane first, then splits with their anchor and side. Check the selected space, tab and pane separately from keyboard focus, local writer and size channel. Visible rectangles are in logical pixels relative to the desk, not screen coordinates. **Review**, floating, minimized, compact and zoom states are local. Viewer numbers refer only to matching read-only windows in this copy of the app. A null view or controls record means unavailable here, not a closed task or an unowned terminal. Inspection doesn't wake a background terminal. If the local layout or controls changed, refresh and review again. The snapshot omits names, paths, text, selections and grant tokens, but includes task, pane and run IDs. It is not a request.

**Copy request** copies a local read or layout preview for `gentrix observe`. Check **Whole host**, **Space at this revision**, **Original tab**, **Exact task** or **Saved reference** before sharing it. A task request follows the same occupant, not later work at the same position. A space request fails after the layout changes. No request grants control. Reads can expose private project paths, process details or terminal text. Provider queries and changes are not accepted.

Use `gentrix describe --schema observe` for the currently available JSON Schema. Only examples with a `request` field can be used directly. For example, `gentrix describe --examples | jq -e '.examples["storage.stage"].request' | gentrix observe` reads the current storage fault on that keeper. Pass one request on stdin or use `gentrix observe --file PATH` with an owner-only, single-link regular file. Limit: 4096 UTF-8 bytes, or 16384 for `moveTabs` and `parkTabs`. Keys must be unique. The result is the same as the corresponding CLI read. A failed file read never switches to stdin; a missing keeper is not started.

For a layout preview, use `scope.tab` with the original `instance` and tab `id`. The `preview` object requires `kind` and the tab’s decimal-string `revision`. Use exact pane IDs, not labels. These requests **never apply the change**. A stale revision needs a new review. A move preview can return new proposed IDs each time; none are reserved.

| Capability | Preview kind | Additional fields in `preview` |
|---|---|---|
| `tab.inspect` | `park` | None. Checks the whole tab, including running programs. |
| `tab.move` | `move` | `destination` is the exact destination space ID on the same keeper. |
| `pane.split` | `split` | `anchor` and `side`. Previews a new leaf without choosing a program, folder or window. |
| `pane.arrange` | `rotate`, `swap` or `place` | None for rotation; `first` and `second` for a swap; `pane`, `anchor` and `side` for placement. |
| `pane.arrange_group` | `placeGroup` | `pane`, `side` and `fork` (divider ID as a decimal string, starting at `"2"`). Requires `pane.arrange`. |
| `pane.arrange_history` | `undo` or `redo` | None. A missing step is not a successful undo. |
| `pane.transfer` | `newTab` or `beside` | `pane` for either. For `beside` also include `destination` with `tab` and `revision`, plus `anchor` and `side`. |

To preview **several tabs together**, use `scope.space` with the source `instance`, space `id` and `layoutRevision` from `gentrix tabs`. Use capability `tab.move_many` with `preview.kind` set to `moveTabs` and `preview.destination` set to the destination space ID, or `tab.park_many` with `parkTabs` and no destination. In both cases `preview.tabs` is an ordered array of 2–128 objects with a distinct `tab` ID and its positive decimal-string `revision`. A change anywhere in the layout invalidates that review, even if the selected tabs didn’t change. To make the same check on the command line, add `--source SPACE LAYOUT_REV` just before the first tab ID in `move-tabs-review` or `park-tabs-review`.

**Refresh** or **F5** keeps the selected method and reading position when available. Changing the selection or filter cancels a held copy. Refresh rejects a moved or changed tab. From an empty space, `space.list` counts tabs and `run.processes` samples jobs in that space, including parked tasks. Other examples apply to the whole host. If a tab appears there, reopen Show operation to choose a fresh scope.

With `gentrix describe --examples space:ID`, copying a process request does not inspect any jobs. Running it with `gentrix observe` can expose program names and PIDs. Add `"tab":"TAB_ID"` beside `"capability":"run.processes"` to inspect just that tab in the space. You can also add `"state":"open"` or `"state":"parked"`. Both filters apply before reading jobs. A layout change invalidates the request. The same capability with `scope.task` reads just that occupant’s process tree; it accepts neither filter.

For the focused pane, search Actions for **Recovery focus**, **Recovery folder** or **Save terminal text**. Press **F1** to check the task, privacy and undo limits without reading its folder or terminal text. Each opens a separate review. In **Show operation**, the `layout.folder` and `gents.link` examples read the saved references, not the live directory or conversation. The commands contain identifiers only; running them can reveal private paths or session IDs.

A `scope.reference` lookup includes the **current** `instance` plus the original `task` and `target`. On a recovery card, **Copy folder lookup** and **Copy history lookup** copy the corresponding JSON from `recovery-evidence` → `requests`. Pipe it to `gentrix observe` to read the saved record, even with the mount or Gents offline. A keeper change invalidates a copied lookup. Get a new one from the card; never substitute a live pane for the saved target.

`gentrix describe --examples` returns host examples. Add `task:ID --target JSON` for a specific occupant or `space:ID` to check a space’s layout revision and whether it has open tabs, without picking a member. Add `--instance BOOT KEEPER` to require that keeper. Use `address` to get the target. `address`, `jobs`, `output-cursor` and `wait` also accept a trailing `--target JSON`. `park-review` and `move-pane-review` accept `--instance BOOT KEEPER` after their normal arguments.

- Each page carries up to 64 opens, tab changes, resizes, leader exits or PTY drains. These are keeper observations, not durable receipts. Use `inspect OPERATION` for a receipt.
- The keeper retains the latest 256 events across tabs. `Gap` means a requested interval cannot be supplied; `Stale` means a different keeper. Get a fresh snapshot instead of treating either as completion.
- `gentrix wait PANE SECONDS --exit` waits only for the leader. Without `--exit`, it also waits for the PTY to drain. Negative exit values identify signals. `gentrix wait-close TAB SECONDS` waits for a reviewed tab end, not an exit, park or window close. Zero seconds checks the current state.
- Closing the receiving pipe cancels an outstanding `wait`, `wait-close`, `wait-output` or `events --after` read. It does not stop the program, close a pane or affect other readers.
- `gentrix wait-close --pane PANE SECONDS` follows the pane across tab moves until a reviewed removal or its current tab’s End. Exit, EOF, Park and retiring an empty source tab do not count. Zero seconds checks the current snapshot. A missing ID or event gap is an error, not proof of closure.
- Pin either close wait with `--instance BOOT KEEPER`. If a tab retires because its last pane moved, waiting for that tab’s End fails immediately. To follow the occupant instead, use `gentrix wait-close --pane task:ID SECONDS --target JSON` with the target from `address`. The pin is checked even if the pane was already removed. Labels are not accepted.

Use `gentrix wait --observe task:ID SECONDS [--exit]`, `gentrix wait-close --observe --pane task:ID SECONDS` or `gentrix wait-close --observe TAB SECONDS` to get an observation even at the deadline. Check **`observed`**, not the command’s exit code: `false` means the condition wasn’t seen by the last check. Connection failure, a missing target, retirement and gaps remain errors. Without `--observe`, timeout remains an error too.

With `--observe`, a missing task or pane reports `{"refused":"missing"}`. A different keeper or occupant reports `stale`. If the terminal owner is unavailable, an exit or drain check can return `offline` even after an earlier confirmed exit. Check **Activity** for the last observations. These refusals exit unsuccessfully; they are not timeouts or proof that anything stopped. A lost connection may leave no reply at all.

If the last pane moved away, `wait-close --observe TAB SECONDS` fails with `{"refused":"retired"}`, even when the move happened before the check. A tab absent from both the current layout and retirement records gives `{"refused":"missing"}`. Neither result means End. In **Wait**, choose **Pane is removed or its tab ends** to follow the original pane instead.

The `until` field identifies `exit` (leader), `drain` (leader and output), `pane` (removal or End) or `tab` (End only). Process observations include the exact target, `exit` and `eof`, not the PID or control grants. Close observations identify the keeper, tab at the last observation and target for a pane. Append `--target JSON` to pin a task, then `--instance BOOT KEEPER` to pin any wait.

For a close wait, `closure` tells you what actually happened: `removed` for a single pane removal, `ended` for End of the tab containing it. `operation` identifies that action. Both are `null` if the condition wasn’t observed. A later End or retirement of the former tab doesn’t change a pane’s removal result. **Activity → Wait…** shows the same distinction.

When the host supports `operation.receipt`, an observed closure includes a `receipt` request. **Copy receipt request** copies it for `gentrix observe`, pinned to the original keeper and operation. This reads the published result without trying to finish a pending operation. The wait itself does not read the journal. Changing the condition or starting a new check clears the previous lookup.

In **Activity**, select a task and choose **Wait…**. In the separate read-only window choose leader exit, exit and drained output, pane removal or original tab End. **Check now** reads once. Set a time limit in seconds for **Start wait**. The pane follows moves; original tab End does not. **Cancel wait** and closing the window leave the job alone. **Copy command** copies the same pinned observation for a terminal without running it.

If Activity shows **Owner unavailable**, **Wait…** still offers pane removal and original tab End. The keeper records these changes independently of the terminal. Neither one confirms an exit or drained output. If the terminal disappears during a wait, use **Recovery details…** to check the last observations without changing the wait or repeating it.

**Copy request** in **Wait** copies a `gentrix observe` request with the chosen condition and time limit (0–86400 seconds). `program.exit` waits for `exit`; `program.wait` waits for `drain`. Both task examples start with `wait.seconds` set to 0. Check `observed` even when the command succeeds. For `events.subscribe`, `wait.until` is `pane` with the exact task scope or `tab` with the original tab scope. A wait cannot also request an event page. For `output.wait`, **Mark output** first for a `bytes` wait: it includes the mark as `wait.after`. Text waits use a separate input for the pattern.

**Wait for output** without taking a writer or changing the view:

```sh
gentrix output-cursor PANE
gentrix wait-output PANE 10 --after CURSOR
gentrix wait-output PANE 10 --screen 'building'
gentrix wait-output PANE 0 --recent 32 'build complete' --line
```

Use `resume` from a cursor or match as `CURSOR`. `--after` counts newly parsed PTY bytes, including invisible controls and local echo, not resizes or previously displayed text. Cursors belong to one exact occupant and survive a node restart, not keeper replacement. End of output without a match, timeout, a gap and connection failure are not success. None stops the job.

Append `--target JSON` to require the original occupant. Both `output-cursor` and `wait-output` also accept `--instance BOOT KEEPER` at the end. A pattern such as `--target` or `--instance` is still literal text in the pattern position.

Use `gentrix wait-output --observe task:ID SECONDS` with any of the same conditions to distinguish `outcome` values `match`, `deadline` and `eof`. Check `observed`, not the exit code: it is true only on a match. `until` is `bytes`, `screen` or `recent`. New bytes can arrive together with EOF. A text result describes the last frame actually checked, not unseen output or the search text. Missing targets, stale pins, gaps, lost owners and transport failures remain errors. Without `--observe`, a deadline or EOF without a match is still an error.

In **Activity → Wait… → New output since a mark**, choose **Mark output** to take a byte counter without opening terminal text. Check now or wait for a change. Checks and moves keep the original mark until you replace it or close the window. **Copy command** includes the exact cursor, task, target and keeper. It does not request control or copy a pattern.

To keep a search pattern out of process arguments, pipe it to `gentrix wait-output --observe task:ID 10 --stdin --screen` or replace `--screen` with `--recent 32`. Supply 1–4096 UTF-8 bytes with no controls or trailing newline, then close stdin. Spaces count. The observation timeout starts after the pattern is read. Use a private input source, not a secret entered in shell history. In the original argument form `--screen --stdin` still searches for the literal text `--stdin`.

**Activity → Wait… → Text appears on screen** uses this private input form. Choose **Text appears on screen or in recent history** to include up to 64 preceding rows. Set **Whole line** or **Physical rows** before checking. The local client reads terminal output, but the pattern is not sent to the program or Gentrix services. **Copy command** omits it; supply it separately on stdin. Results report the checked frame, not its contents.

**Copy request** copies the target and matching rules, never the literal. Save the JSON in an owner-only file and pipe the literal to `gentrix observe --file PATH --pattern-stdin`. This flag is required only for text waits. A request file alone cannot read a pattern from stdin. With `output.wait` and an exact task scope, use `"wait":{"until":"screen","seconds":0,"stdin":{"line":false,"physical":false}}`. For `"until":"recent"`, also include `"rows"` (1–64) inside `stdin`. Both switches are mandatory. Supply the same 1–4096 UTF-8 bytes as for `wait-output --stdin`. A stale target or invalid request fails before reading the literal.

`--screen` checks the current grid and subsequent observed frames. `--recent N` also includes up to N preceding history rows (1–64), pinned to the same frame. `historyGap` reports earlier loss; it is null when history was not searched, including on an alternate screen. Matches are case-sensitive literal text within a line. Soft wraps join unless you add `--physical`; `--line` requires the whole line within the selected scope. `existing` means the first observed cut matched. Fast redraws can skip transient text. A match is not a readiness or completion receipt.

### Check data health

**Settings → Data health** compares the running keeper with the saved layout. It shows the generation, save time, fallback to an older checkpoint, leader exits, drained output, pending receipts and journal capacity. These are separate observations, not a promise that the next write will succeed. A matching layout says nothing about unsaved files. An interrupted checkpoint belongs to an earlier keeper; an unavailable one is not an empty desk.

**Programs** counts program records, not reachable terminals. `ownerLosses` counts recorded terminal-owner losses in the keeper observation. `interruptedOwnerLosses` counts them separately for an interrupted checkpoint. Within each, `withoutExit` and `withoutDrain` can overlap: an owner can disappear before either fact is known or after both are confirmed. A missing section is not a zero count. Press F5 for a new comparison. Refresh cancels a held copy or save.

**Disk use → Measure disk use** or `gentrix footprint [--instance BOOT KEEPER]` counts files, logical lengths and filesystem-reported allocated bytes separately for the private catalog and layout checkpoints. It reads metadata on demand, never file contents. Counts exclude directories, reminders and project files. Sparse files can use much less than their length. Measurements can change during a scan; links, special files, a changed storage root or a traversal beyond eight levels or 4,096 entries per store make the result unknown, not zero. Disk sizes stay out of redacted reports. Requires `storage.footprint` on the node.

**Disk use → Device data…** or `gentrix footprint --device` separately measures published records in `gentrix-desktop` and `gentrix-output` under `$XDG_STATE_HOME` (default `~/.local/state`). It checks only known filenames, not staging files, project files or independent copies. No keeper, keyring unlock or content read. **Refresh** or F5 repeats the check. Busy or unavailable is not zero. A missing directory is not created.

The limit is per file, including checksums and encryption, not a disk quota or a count of entries. An empty encrypted slot also takes space. Open **Saved text…** separately to check snapshot availability. Size alone does not establish that a record is readable or safe to discard. Device file measurements stay out of redacted diagnostics.

In **Device data…**, choose **Check available space** or run `gentrix footprint --device --capacity`. This works offline, even while another window has the saved text collection locked. Each directory has its own result: `capacity` with available bytes, free inodes and the read-only flag, `absent` if missing, or `unavailable` if it can’t be verified. A missing directory isn’t created or measured using its parent. The directories may share a filesystem; don’t add the readings. F5 clears the space check and refreshes file sizes only.

**Disk use → Check available space** or `gentrix footprint --capacity [--instance BOOT KEEPER]` checks the filesystems under those two stores without scanning files or attempting a write. The stores may share space: don’t add the readings. `availableBytes` excludes reserved blocks, `availableInodes` reports free file slots where supported, and `readOnly` reports the mount flag. A null count means unknown, not zero. The numbers can change immediately and don’t guarantee writes or establish a quota. Even after a write fault you can check space if the node can still verify both original directories. This neither clears the fault nor includes those readings in diagnostics. Requires `storage.capacity` on the node.

`gentrix health` reads the same facts without starting missing services. Add `--instance BOOT KEEPER` to require the original keeper. **Redacted diagnostics** or `gentrix health --redacted` shows only versions, aggregate counts, capacity, feature availability and status categories. Review the JSON before copying it. **Copy reviewed JSON** uses the system clipboard, which may have its own history. No issue is filed and nothing is uploaded.

**Runtime** shows the linked desktop library and running Qt renderer separately from the command client, node and keeper. `gentrix health --components [--instance BOOT KEEPER]` asks the connected services for versions, negotiated protocol and elapsed service time in seconds without inspecting jobs or reading saved state. The transport is the local Unix socket. A missing service report is unknown, not the version of a file on disk. Older peers can still support useful commands. Check `gentrix describe` for negotiated capabilities; matching version numbers do not prove identical builds. Never restart a keeper just to match versions: that can interrupt jobs.

If a command is missing, **Runtime** lists the capabilities this client offered but did not negotiate. Filter by name or effect. F5 refreshes the comparison. The local `negotiation` object in `gentrix health` and `gentrix health --components` separates the negotiated count from `missing`. A gap does not identify which service lacked support. A negotiated method can still need permission, working storage or another service.

Redacted JSON includes `nodeVersion` and `keeperVersion` when reported, but not negotiation gaps, uptimes, transport, desktop or Qt details. A difference from the command client version is a local finding, not proof of failure. Older reports without those fields remain readable.

Choose **Investigate locally…** to examine that report without taking another sample. Select a finding for the evidence and what to check. **Preview issue…** shows only that category and the client and protocol versions, not counts, unrelated findings or the full JSON. **Copy reviewed text** copies exactly the preview. No tracker is opened or contacted. Close and refresh Data health for new observations. No findings is not proof that a job succeeded or a backup works.

For offline investigation, pipe the redacted JSON to `gentrix diagnostics investigate`. Each entry in `findings` has a `title`, local `evidence`, suggested `check` and a separate `issue` draft. Review just the intended draft before sharing. This command does not read logs, start services or submit anything. Use a report from the same client and protocol version, at most 16 KiB.

To reopen a saved report without a desk, run `gentrix-qt --settings` and choose **Device data… → Check saved diagnostics…**. Select the file, then choose **Check file**. From a running desk, open **Device data…** in **Data health → Disk use**. The CLI equivalent is `gentrix diagnostics investigate --file FILE`. Use an owner-only regular file you own, not a symbolic or hard link. Checking the format does not establish who created the file or whether it is current. No automatic reread: check again after a replacement. Editing the path clears the findings and issue preview.

**Save locally…** in Redacted diagnostics freezes the JSON on screen. Review the resolved destination, then choose **Save new file**. Gentrix creates `gentrix-diagnostics.json` with owner-only permissions, never overwrites a file, and does not submit an issue. Use an existing folder you own that others cannot write to. Avoid synced or network folders. If private atomic creation is unavailable, choose another filesystem. Delete the file to discard it.

The CLI can export the same reviewed report offline. Keep the redacted JSON from `gentrix health --redacted` unchanged, including its whitespace. Pass it on stdin to `gentrix diagnostics review DIRECTORY`. Check the returned path and byte count, then pass the same bytes to `gentrix diagnostics save DIRECTORY REVIEW` using the returned `review` value. A changed folder or report requires a new review. If the result is unknown, check the destination before trying again.

### Check keeper limits

**Data health → Runtime → Keeper limits…** or `gentrix health --limits [--instance BOOT KEEPER]` shows slots charged by the connected keeper. Press F5 for a fresh sample. This works with blocked storage if the services negotiated `host.capacity`. A missing report is not a zero count.

- Each tab root and split uses a pane slot. `panes.used` includes `tasks` (including `removed`), pending layout launches (`launching`) and `temporary.used` (including `temporaryLaunching`). Don’t add pending temporary launches twice. `spaces` includes Home. Tabs have no separate slot pool.
- A finished program, parked tab or removed pane keeps its record. Ending work, closing a viewer or restarting only the node does not reclaim those slots. Reuse an existing terminal when possible. Don’t stop work to try to free a slot.
- `operations` and `temporaryOperations` count separate keeper decisions, including pending and refused requests. Inspect a lost reply using its original ID. The durable journal and its End and Recover reserves are separate: check `gentrix journal` too. This sample neither reserves a slot nor measures process, memory, connection or disk limits.

After an `Exhausted` response to a launch or layout change, follow the checks on stderr for the **original keeper**. **Operations**, **Temporary shells** and a refused **Create space** or **Move** also offer **Keeper limits…**. Choose **Check journal** for an independent read of the overlapping reserves. F5 refreshes the keeper sample and clears the earlier journal reading. A blocked journal is unknown; temporary shells don’t use it. Present limits don’t establish why an earlier request failed. Checking never repeats the request.

### Before restarting a service

**Data health → Runtime → Restart impact…** or `gentrix health --impact [--instance BOOT KEEPER]` checks the connected keeper without attaching to a terminal or restarting anything. Closing a window drops its connections. Restarting only the node disconnects clients but leaves the keeper in place. Check original receipts before repeating work. Replacing the keeper can interrupt jobs and loses volatile state.

- `tasks` includes every layout record without **both** a confirmed leader exit and drained output, across all spaces, including parked tabs and panes hidden in a window. A child can keep writing after its leader exits. A drained terminal does not mean its leader exited. `programs` counts the full layout sample, including finished records.
- `ownerUnavailable: true` records lost contact, not an exit. `null` means that service cannot report owner loss. `revision` and `sequence` identify the layout and event cut used for these rows.
- `temporary` is a separate observation outside the layout. All published temporary records are listed, even if finished, because they disappear with the keeper. `null` means inventory unavailable, not an empty list. A missing status is not a completion.

Filter by ID or placement state and press F5 to recheck. Keep the exact IDs private. The list excludes terminal contents and is not included in redacted diagnostics. An empty list is **not clearance to restart**: launches in progress, detached descendants, independent builds and unsaved files are not covered.

### If storage is blocked

`gentrix storage` reports the node's last known storage fault (`access`, `locked`, `full`, `damaged`, `unavailable` or `null`). When the catalog or layout store cannot be trusted, the desktop shows a warning instead of creating a fresh shell. Live terminals still support `list`, `attach`, `capture`, input and resize under their existing permission rules. Saved launches, tab changes and durable receipt lookups are blocked. A missing reply after dispatch remains `Unknown`, not a failed launch.

`gentrix storage --explain` adds the stage at which this node first blocked storage, when known. **Data health** and `gentrix health --redacted` include the same category (`storageStage`), not file paths or error logs. Older nodes may omit it. A late response does not restore write access. After repair restart **only the node**, not the keeper.

In **Show operation**, search for `storage.stage` to copy a fault check for the current keeper. It reads the node’s last report, not the disk. Search for `journal.status` to check remaining operation capacity while storage is available. Append `--instance BOOT KEEPER` to `storage`, `storage --explain`, `journal` or `saved` to reject a replacement keeper. The IDs identify the live keeper answering the query, not the one in a saved layout. Restarting just the node keeps the same IDs.

- `runtime` means the pinned storage kit could not be loaded. `open` means opening or verifying private state failed. Check the original mount, permissions, free space and competing writers.
- `startup_deadline` means startup checks exceeded the wait for rescue access. This does not establish corruption. Check whether the volume and installation are responsive.
- `request`, `request_deadline` or `worker_stopped` indicate a storage request failure, a missing reply by the deadline or a lost worker. Check the operation ID after repair; a missing reply is not permission to repeat the action.
- `observation` means a program update could not be recorded. Check live state independently; saved exit information may be incomplete.

If `gentrix-node` reports that it cannot load the pinned DefraDB runtime, repair the installation and restart **only the node**. A missing or invalid kit reports `unavailable` and leaves a first launch uninitialized. Do not remove or recreate storage directories: even empty catalog and layout directories without a valid format marker can be evidence of an interrupted installation.

**Emergency stop** is a separate, interactive choice in **Activity** and **Temporary shells**. Use it when you cannot wait for storage repair or a journal slot. It requests SIGTERM for one verified leader without changing the tab or its hold. The usual stop and end commands never switch to this mode automatically. Release input and size control first. Review the exact pane and process. A changed target, child process, stale confirmation or interrupted paste blocks the request.

Use `gentrix emergency-stop TAB REV PANE` or `gentrix emergency-stop temporary:PANE`. **No durable record:** only the most recent emergency receipt per job is retained by the running keeper. Copy the `gentrix emergency-inspect KEEPER PANE REVIEW` command before confirming. A missing receipt does not mean no signal was sent. Never repeat an uncertain request. Check exit separately with `gentrix wait PANE 0 --exit`.

**Temporary shells** lets you explicitly name and start `/bin/sh` in the local keeper's home directory during a fault. This requires a valid Host / Plain shell profile. It never substitutes for a Bay or restores a saved command. The session is held in memory, outside saved layouts, Operations, Search and Activity. **Commands can still change real files.** Closing detaches; use `exit` to finish. Reopen the same session after repairing the node. A keeper restart loses it. Each keeper retains at most four temporary sessions, including finished ones.

After pressing **Start**, Escape prevents the view from opening. It **does not cancel the launch**. If you switch away during startup or the reply is lost, the review checks that keeper’s list once without taking input. Match the operation ID and choose **Open selected shell**. If the list is unavailable, use **Refresh**, not another launch.

`gentrix temporary` lists the boot, keeper, fault and temporary sessions. To start one, use `gentrix temporary-open BOOT KEEPER FAULT OPERATION NAME` with those exact values and a fresh 32-digit lowercase hexadecimal operation ID. If the reply is lost, inspect `gentrix temporary` for the operation on that keeper. Do not issue a new launch to recover it. For terminal commands use `temporary:PANE`, for example `gentrix attach temporary:PANE --read-only`. An older keeper without `storage.temporary` offers inspection of ordinary terminals only.

Keep the keeper running. Preserve the state directory, fix the underlying storage problem, then restart **only `gentrix-node`**. The node checks the live keeper's operation IDs and intent fingerprints against the private catalog before admitting new work. Do not remove the catalog or restore one half by itself. A cold checkpoint is dated evidence, not proof that the newest generation survived or that any process is running.

If the desktop cannot queue a key, composition, paste or program mouse gesture, it pauses input in **Review**. This also happens if a key reaches the terminal before its window is active again, for example while moving between displays. The rest of the line won’t be sent automatically. The warning stays visible as output arrives. Earlier input can still reach the program. Check the program before leaving Review; the rejected gesture is not retried. Start a fresh composition if the old one was cancelled. This is different from a lost delivery receipt, which keeps the view read-only.

### Paste without sending Return

`Ctrl+Shift+V` and `Shift+Insert` use the program's paste mode. Plain paste accepts one UTF-8 line without control characters (up to 16 KiB). If the program enables bracketed paste, you can insert up to 64 KiB, including tabs and newlines. Review multiline text before inserting; Cancel is the default. Gentrix adds no Return key, but the receiving program decides what to do with the text.

For scripts, `gentrix paste PANE` requires plain mode. `gentrix paste PANE --bracketed` requires bracketed mode. Supply UTF-8 on stdin. A mode mismatch refuses the paste. A stalled or interrupted write can leave a prefix in the application: inspect before typing again. No payload is automatically resent.

An interrupted paste blocks new writers and parking. **Do not paste again.** Inspect the program read-only. Open the terminal’s **Read-only** button to see the reported byte count and writer generation. Wait for the program to drain framing and for the previous writer to disconnect, then **Refresh**. In an editable desk outside Review, confirm your inspection and choose **Acknowledge interruption**. This clears that interruption only: it does not undo text, insert the missing suffix or request input. A view with uncertain delivery stays read-only. If the reply is lost, refresh to inspect the result rather than repeating the action.

From the CLI, use `gentrix paste-status PANE [--target JSON]` and `gentrix ack-paste PANE WRITER_GENERATION [--target JSON]`. Supply the exact `target` object from `gentrix controls PANE` to reject a different job even if it has the same writer generation.

### Keep the local machine awake

In **Settings → Power…**, check the machine and current request. Choose a mode and **Apply sleep**. **Never** is the default. Gentrix asks Linux to block system sleep only. The display can blank and the screen can lock as usual. Keeping a machine awake uses more battery. Other inhibitors and host policy still apply; forced sleep and power loss are possible. An observer can check the request with **Power…** but cannot change it.

- **Active work** follows the selected task’s exact leader, even after moving or parking its tab. An idle shell still counts. Exit or loss of the original leader releases the request, even if a child stays alive. A replacement pane never inherits it.
- **Continuous** lasts until you choose **Never**, the keeper exits or the inhibitor is lost. Closing the window or restarting the node does not release it.
- **Never** releases only this keeper’s request. It does not put the machine to sleep or change any running task.

The choice applies across this keeper’s spaces, not to remote machines or other keepers. It is not saved in the profile. Gentrix does not retry a lost request automatically. A missing or denied logind service cannot enable it. Recheck after a conflict or a lost reply.

`gentrix power` returns `instance` and `power` (`revision`, `mode`, `reason`). Use the current revision and instance to change the request. For active work use the full `target` from `gentrix address`, not just the pane ID.

```sh
gentrix power active REV --target JSON --instance BOOT KEEPER
gentrix power continuous REV --instance BOOT KEEPER
gentrix power never REV --instance BOOT KEEPER
```

The `host.power` example in `gentrix describe --examples` is inspection only. `task_unavailable` means the leader could no longer be verified, not proof of an exit. `inhibitor_lost` means the sleep request could no longer be verified. Neither causes a restart.

### Adjust rendering in this window

In **Power…**, **Rendering** takes effect immediately in this window only, including in an observer. It does not need **Apply sleep**. It never changes the profile, host power policy, sleep request, running tasks or keyboard control. Each new window starts on **Balanced**.

- **Battery** pauses decorative motion and samples busy hidden panes at most once a second.
- **Balanced** follows the appearance settings and samples up to four times a second.
- **Performance** samples up to eight times a second. Fresher hidden titles and status can cost more CPU.

Shared memory pressure temporarily pauses effects and reduces hidden sampling to once a second without changing the selection. Reduced motion still wins over all modes. Showing a pane cancels the sampling delay. Idle panes do not gain a periodic refresh.

### Identify the right job

`gentrix open --purpose "Build server" --cwd ./server -- /bin/sh -i` starts in the chosen directory. `gentrix address "label:Build server"` resolves an exact, unique purpose to a task, space, tab, pane and execution. Duplicate labels are ambiguous, including parked and retained jobs. Use `gentrix address PANE` to disambiguate. Purpose is live metadata, not saved text.

Use `gentrix address --explain "label:Build server"` or `gentrix address --explain task:PREFIX` (1–32 hex digits) to see why an address matches. You can also use `pane:`, `run:`, `tab:`, `space:` or `project:` with an ID prefix. `status` is `missing`, `unique` or `ambiguous` at one layout revision. It counts **tasks**, not containers: an empty space has no candidates. The candidates include exact task and target IDs, space, tab, tab revision and placement. Removed panes keep the placement at removal, even if that tab later retired. This selects nothing and prints no labels, paths or output. Choose a full `task:ID`, then use `address task:ID --target JSON` to check the occupant. Both forms accept a trailing `--instance BOOT KEEPER`.

Use `task:ID` instead of a pane ID for subsequent CLI operations. The child receives its own reference as `$GENTRIX_TASK`, independent of the selected window. In the desktop workspace, right-click a tab or focus it with F6 and press Ctrl+C to copy the reference of its selected pane. A copied reference grants no control. Saved layouts keep the task and run IDs; they do not turn interrupted tasks back into live jobs.

Inside a Gentrix terminal, `gentrix address --caller` checks the inherited task against the live Linux terminal session. Redirecting stdin or stdout is fine. Copying the variable into another session is not. `gentrix describe --examples --caller` gives the same pinned reads and previews as an explicit task and target. They keep pointing to that job when copied elsewhere. Neither command uses a window’s selection or asks for input. A move updates the reported placement; a parked task can still identify itself without recovery. After leaving the session or losing its leader, pass an explicit task reference instead. `--caller` is not a selector for commands that act on a job.

`gentrix jobs PANE` shows the process tree observed under the original leader and the current foreground process group without arguments or environment. `incomplete` flags missing or changing evidence. This view is not proof that no descendant escaped, or permission to stop it.

**Search → Resources → Inspect folders…** reads private paths for one task without jumping, attaching or changing input. The **starting folder** is the path requested at launch, not proof it still exists. The keeper keeps it in memory for that job, including while parked or after exit. Ordinary process lists, events and checkpoints don’t gain this field. A saved **Recovery folder** is a separate choice.

For the same read, use `gentrix jobs task:ID --folders --target JSON` with the exact task and target from `gentrix address PANE`. This requires `run.folders`. Compare `starting` with `leader.cwd` (the original process now) and `foreground.cwd` (a separate foreground group leader). `same` means the original process leads the foreground group, not that two folders were compared. `exited` refers to the original process; `unavailable` is not proof of exit. A missing group leader is never replaced by a pipeline member or a recent directory. These are observations, not approval to open or launch in a folder.

**Activity → Program reports → Check foreground** samples that run separately. Compare the foreground group with the earlier app claim, then **Check again** to see changes of group, executable or ancestry. `gentrix jobs task:ID --foreground --target JSON` returns only observed live group members and their ancestors, including the shell or wrapper when visible. Unrelated background jobs are omitted. A blocked, idle or done report can outlast its author. Even a matching name and group cannot identify who wrote the report or prove an agent finished.

**Search → Actions → Compare task resources** (also in **Settings → Data health → Viewport cache**) compares local layout tasks across spaces, including parked and ended tabs and removed panes. Temporary recovery shells aren’t layout tasks. Sort by estimated resident memory, cumulative CPU time, observed processes, retained rows or encoded cache bytes. Filter by ID or state, or use `task:`, `space:`, `tab:`, `pane:` or `run:` with an ID prefix.

Press Down to browse results, Up from the first row to return to the filter, or F5 to refresh. While sampling, you can still filter, select and scroll the previous results. Details stay disabled until the new sample arrives. A failed refresh clears the unverified results.

**Details** or Enter takes a fresh sample of the selected task without changing tabs or taking control. If the selection has scrolled out of view, check the revealed row and repeat the action. Changing the selection, sorting, scrolling or refreshing cancels a held action.

`gentrix resources [--instance BOOT KEEPER]` reads the same report. A layout change during the scan invalidates it. Each task has its own observation interval. `cpuTicks` and `residentBytes` sum the observed non-zombie processes. An incomplete walk can miss work, including children still writing after their leader exits. Unknown counters are `null`, not zero. Terminal retention is sampled separately and may be unavailable. Cache bytes are memory, not disk usage.

A **Memory pressure** indicator appears in the workspace without taking focus. The active desk announces a new incident or a change in the warning level or count without reading group or run IDs. Deferring or allowing builds does not repeat the warning. Select the indicator or **Memory warnings** in the workspace comparison to see affected groups, signals and time since onset at the last update. A critical reading updates the same warning. **Memory easing** means relief is being checked, not that the risk has passed. If the watch pauses, **Refresh** the workspace to check the original keeper.

During a host or keeper-group warning, the workspace releases background images and pauses decorative motion, including Customize previews. A paused watch or an easing warning keeps effects paused. When the shared warning leaves the current report, the window uses your latest preferences and system motion policy again. A warning confined to a separate workload or build does not switch off workspace effects. This does not change your profile or stop a job.

Choose an affected run and **Inspect run** to read its process tree, memory and terminal retention without sampling the other tasks. Check the run ID in **Resources**. Changing the selection or losing the warning cancels a pending lookup. A missing run is not replaced by another group member. Use **Compare all tasks** for a desk-wide scan. A warning does not stop, restart or move a task.

If the selected warning is out of view, **Inspect** or **Review stop** reveals it first. Check the scope and affected work, then repeat the action. Scrolling cancels a held press.

In a writable workspace, **Review stop** opens the ordinary single-job review for the selected run in an open tab. It does not stop a whole group or switch to emergency mode. If you hold input, release it explicitly before inspecting the process. A separate confirmation requests SIGTERM. Losing the warning or the selected membership before confirmation cancels the request. If you released input and cancel, choose **Resume input** to type again.

**Memory details** in the comparison shows the host and keeper. Open **Details** on a task first to inspect its leader instead. Compare the lowest visible cap with the least observed room to **High** (reclaim) and **Max** (hard limit). A shared parent with a larger cap can have less room because it includes other work. Each level uses its own charge. Zero means the threshold has been reached or exceeded. Incomplete readings can hide a tighter limit. Select a row for both margins and event counters. The breakdown uses the displayed snapshot, not a live feed. Close it and choose **Refresh** to sample again.

Use `gentrix managed HIGH_MIB MAX_MIB SWAP_MIB [--operation ID] [--space ID] [--purpose TEXT] [--cwd PATH] -- /absolute/program [ARGS...]` to start a new tab with its own PTY owner and a separate, capped workload. For example, `gentrix managed 512 768 64 -- /bin/sh -i`. The values are whole MiB: reclaim threshold, hard limit and swap limit. The workload and its ordinary descendants share this budget. The terminal owner is outside it. Ordinary `open` and `split` are unchanged.

Managed launch requires `run.managed`, user systemd and verifiable cgroup v2 controls. Failure never falls back to an ordinary shell. Inspect the operation before considering another launch. **Memory details** on the task compares requested and observed controls. Shared ancestors, the desk keeper and the host are still common points of failure. This is not a sandbox. If an owner becomes unavailable, **Compare task resources** keeps its row with unknown status. `list` returns `partial_inventory` with `live` statuses and `unavailable` targets instead of a complete array. A missing owner does not prove exit. Nothing is restarted automatically.

When the desk detects that a managed terminal owner is unavailable, the original pane keeps any last displayed output. **Recovery details…** there or in **Activity** shows the exact task, run and placement. **Saved text…** only lists separate snapshots of that run. No exit or output drain is inferred, and an earlier verified exit stays visible. `tabs` includes `unavailable` observations; `events` reports `program.ownerLoss` with times since boot, not an explanation of the loss. These observations last for the current keeper, including coordinator restarts. A different keeper uses **Interrupted layout** instead.

With `run.oom`, **Activity** and `events --after CURSOR --explain` can show a kernel OOM counter increase in the original workload scope alongside signal 9, or in the terminal owner’s own scope alongside a lost connection. Compare the invocation and observation interval. This does not identify the victim PID or show that systemd-oomd acted. Missing evidence means unknown. **Interrupted layout** shows any saved scope evidence alongside the corresponding exit or owner loss.

With `run.oomd`, the same views distinguish a **systemd-oomd** report from a kernel counter. Gentrix listens on the system bus when libsystemd is available. It shows the reported reason only for the exact scope still present when the report arrived, within five seconds before observing the loss. A report names a target group, not an individual victim. Late reports, a missing bus or a scope that already disappeared can leave the signal unexplained. Gentrix never changes the machine’s memory policy.

From a shell in an open Gentrix task, run `gentrix build HIGH_MIB MAX_MIB SWAP_MIB -- /absolute/program [ARGS...]` for an explicit foreground build. Choose whole MiB values with `0 < HIGH < MAX`; zero swap disables swap for this build. Keep the original shell running. Each invocation starts a new request, not a retry. The command inherits the current directory, environment and terminal, without another shell parsing its arguments.

This needs cgroup v2 and a user systemd manager supporting `systemd-run --scope --expand-environment=no`. Gentrix checks the initiating session and task, the new scope’s membership, all three kernel limits and the visible parent limits before executing the requested command. Missing or tighter controls refuse the build; there is no uncapped fallback. The scope name links the original run and build IDs. The caller receives the command’s exit status. Ordinary shell commands are unchanged. Shared ancestors or a machine-wide failure can still affect the caller. This is resource control, not a sandbox or a separate PTY keeper.

In **Memory warnings**, choose **Defer new builds**. Even after warnings clear, **Builds deferred** stays visible in the workspace. Open it and choose **Allow new builds** to accept fresh requests. Observer windows show the same setting but cannot change it. If another window changes the setting or a dialog interrupts a press, check the current setting and press again.

`gentrix build-gate` reports admission for this keeper. Use `gentrix build-gate defer REV --instance BOOT KEEPER` with its `builds.revision` and `instance` to refuse new `gentrix build` requests across all its spaces. Use `allow` with the new revision to allow fresh requests. Recheck after a conflict or missing reply. Existing builds continue. Nothing queues or runs automatically. The setting survives a coordinator restart but resets with a new keeper. Builds require `build.gate`; earlier clients without this check and other programs are not controlled.

`gentrix memory [--instance BOOT KEEPER]` reads local host memory and the keeper’s cgroup. `gentrix memory task:ID [--target JSON]` checks the original task leader instead. `resources` includes the keeper sample when `run.memory` is available. Each sample has its own boot-clock interval. Available RAM is not free RAM. Zero total swap means disabled, not depleted. PSI `some` and `full` measure time with some or all non-idle work stalled on memory. `avg10BasisPoints` is a ten-second average in hundredths of a percent; `totalUs` is cumulative.

In **Compare task resources**, sort by **Build charge** to compare the memory charged to each run’s linked build scopes. **None** means no linked scope in this sample; **Unknown** means accounting is unavailable or incomplete. Open **Memory details** and select a build to compare its requested limits with the measured controls. Task details offer the same view for one run.

With `build.track`, `memory` also lists admitted build scopes by build and initiating run. A task query limits the list to that run. Compare `origin.requested` (bytes) to `groups`, starting at the build itself. The first group’s charge includes descendants still in that scope, even after the original command returns. Do not add this to process RSS or ancestor usage. Unavailable group readings are null, not zero. A group disappearing does not explain why its processes ended. This keeper can track up to 32 concurrent builds; new launches require tracking and fail rather than displace a live observation.

`scope.groups` runs from the verified cgroup v2 leaf through visible parents. Compare each level’s usage with its own `high` (reclaim), `max` and `swapMax`. Parent usage includes peers; never add levels. `"max"` means no local limit; `null` means unavailable, including an unverified scope or exited leader. A shared group can include the keeper, unrelated tasks and builds. A different group does not prove isolation or account for every descendant. OOM counters are cumulative group evidence, not the cause of a particular exit. Sampling changes no policy.

`gentrix pressure [--instance BOOT KEEPER]` reads the keeper’s shared pressure monitor. Add `task:ID [--target JSON]` to see the latest coverage for that leader instead of the keeper. This requires `run.pressure`. The sampler runs about every two seconds, even with no viewers. It reads at most 256 distinct visible groups per pass. `groups: null` means no verified group sample for that subject yet, including after exit. `stale: true` means the last reading is not current. Never interpret either as healthy.

An episode is identified by the keeper instance, host or group device/inode, and `openedMs`. Reasons can join it or escalate it in place. `sinceMs` marks the start of the triggering interval. Missing evidence breaks continuity but does not clear an active warning. Read `unknown` separately from `disabled`. Each signal needs six continuous seconds to warn or escalate and twelve seconds of relief to clear. A gap over 3.5 seconds breaks dwell. No machine policy is changed and no warning guarantees time before a kill.

For a changing desk, `gentrix pressure --alerts --instance BOOT KEEPER` returns the current warnings, once per host or group, with the affected run IDs. Use `--after REV` with that same instance to wait for a change in membership, reasons or severity. A closed reader cancels the wait. A stalled sampler returns `Offline`. The result replaces the previous set; it is not an event log. Requires `pressure.follow` and `run.pressure`.

With `build.pressure`, `pressure` includes the keeper’s admitted builds or just those linked to the selected run. A group warning lists affected `builds` separately from member `runs`. **Inspect build** checks the same scope and selects the affected level in **Memory details**. If the build has disappeared, it does not substitute another build or offer to stop its caller.

If placement cannot be verified, up to 256 earlier group warnings remain as **Unverified group** (`keeper: false`, no listed runs, unknown signals). They do not identify current members. A missing warning is not proof of recovery: a group can disappear or its last known leader can leave.

The initial local thresholds below are advisory, not a prediction of the machine’s OOM policy. `basisPoints` measures remaining capacity or newly stalled time in hundredths of a percent. Stall warnings use differences in cumulative PSI counters, not the fading ten-second average.

| Signal | Warn | Critical | Relief |
| --- | ---: | ---: | ---: |
| Available RAM or room to memory max | ≤12% | ≤5% | ≥18% |
| Free swap or room to swap max, when enabled | ≤15% | ≤5% | ≥25% |
| Room to memory high | ≤5% | At or above high | ≥15% |
| Some stalled | ≥10% | ≥25% | ≤5% |
| Full stall | ≥3% | ≥10% | ≤1% |

**Search → Resources** samples one task on the local machine without jumping to it, recovering a parked tab or taking input. Refresh samples the same occupant. CPU time is cumulative per process, not a load percentage. Estimated resident memory includes shared pages, so adding the rows is not a measure of unique memory. The age is time since the end of the walk, not a live feed.

`gentrix jobs PANE --resources` also accepts `task:ID` in place of `PANE`. Add `--target JSON` with the exact target from `gentrix address` to refuse a changed occupant. `sample.startMs` and `endMs` use the target boot clock including suspend. Divide `usage.userTicks` and `systemTicks` by `sample.ticksPerSecond` for seconds; multiply `residentPages` by `sample.pageBytes` for approximate bytes. This requires `run.resources`; ordinary `jobs` still works on older keepers.

**Resources** also shows a separate terminal sample. `gentrix retention PANE [--target JSON]` reports parsed bytes, retained history rows, earlier history loss, reply gaps and the encoded viewport cache, without reading text or taking control. `encodedBytes` counts mapped rows and image packets, not total memory. A cached frame can be older than the current screen. After five seconds without a viewport read, the keeper releases the cache; the next changed screen can require a full repaint. This does not discard history, suspend the parser, stop a process or advance its frame. Requires `pane.retention`.

A text-only reader doesn’t make the keeper cache a new copy of the image pixels. Opening the same frame in a graphics viewer can increase `encodedBytes` without new output. Check retention again before releasing that larger cache.

**Release viewport cache** drops the sampled encoded rows and images immediately. Viewers can repaint and rebuild them. The reported bytes leave the keeper’s cache budget; a viewer may still hold the packets. No history, input, process or file is removed. The button appears only for a nonempty cache on a keeper supporting `viewport.release`.

For the same operation in a script, read `gentrix retention task:ID --actions`. If `releaseSupported` is true and `cachedFrame` is not null, pass `cachedFrame`, `evictions` and the exact `target` from that sample to `gentrix release-cache task:ID CACHED_FRAME EVICTIONS --target JSON`. A replaced, expired or previously released cache is stale even if the screen looks identical. If the result is lost, inspect retention again rather than replaying the request.

With `viewport.follow`, the desktop and rescue terminal wait for the next committed frame or final exit instead of periodically fetching an unchanged screen. Closing the observing connection cancels the wait at both services. Protocol clients use a separate, unattached stream with `viewport.v1` and `viewport.follow`, read an initial `viewport` and send `follow {target, after}` with its frame. Apply damage only at the returned base; a null base replaces the whole grid. Older hosts keep the bounded `viewport` wait. Script deadlines are unchanged.

**Settings → Data health → Viewport cache** or `gentrix cache [--instance BOOT KEEPER]` samples all local terminals, including held and temporary ones. The keeper retains at most 16 MiB of encoded rows and image packets for reuse across panes. When a new frame won’t fit, the keeper returns the update without caching it. `bypasses` counts these decisions since the keeper started, not missing output. This is not a process memory limit: in-flight packets, parser state, scrollback and viewers are separate. Sampling needs `viewport.cache` but not writable storage, and never renews a cache entry.

Sustained pressure on the host or the keeper’s own group or ancestors releases reusable rows and images early. Until relief is confirmed, reads still work but can need full repaints and count as cache bypasses. A warning confined to a separate workload group does not turn off the keeper’s cache.

**Search** (`Ctrl+Shift+P`), `gentrix search` and `gentrix browse` match purpose, space, project path, ID, `Local` or the local machine name. Combine words such as `studio build` to find a build on a machine named Studio. The machine name is a label, not an address. Use `name:` if it looks like an ID.

Desktop Search also matches this window’s fixed tab names, pane aliases and the last titles reported by panes already viewed here. These names and the machine label are frozen when Search opens, even if a program changes its title. Window names stay out of CLI results. A tab name matches all its panes; an alias or program title matches only that pane.

In **Search** or **All tabs**, choose **Refresh** or press F5 in the query or results to check the original desk again. The query, filters and reading position stay in this window. If the selected pane moved to another tab or space, disappeared or stopped matching, select a result again. A refresh cancels held actions and discards process samples. It never reads processes or terminal output. If the desk is unavailable, retry with **Refresh**; the old results cannot be opened.

**Owner unavailable** means the desk lost the original terminal connection. The pane stays listed with its tab state but cannot be visited live. In **Search**, **All tabs**, **Projects** or **Resource overview**, choose **Recovery details…** to check the last observed exit and output state without leaving the list. If the original run or tab placement can’t be verified, refresh the list. If the owner disappears after preview, a jump shows **Recovery details** instead of switching to that pane.

On the same card, use **Recovery folder… → Check now** or **Linked history… → Check request**, then **Show on card**. Each dated check stays separate from the terminal’s last known state. **Saved text… → Show on card** adds snapshot details without opening the text. **Check text copy…** checks a separate encrypted file for that exact run. None of these checks restores files, resumes a conversation or restarts the job. Close the card to forget the checks.

In `browse`, `lost` keeps the address available with `i`. With `task.search_losses`, `gentrix search` includes `ownerUnavailable: true` on affected rows. Absence of this flag is not a reachability check.

Choose **Processes**, select a space and tab state, then choose **Read processes**. Only open or parked tasks in that scope are checked. Moving through the list of search types doesn’t read jobs. Text filters the observed names and PIDs without another read. Switching type, space or state discards the sample, as does refreshing the desk. **Refresh processes** checks the same scope again. The preview distinguishes a matching background job from the foreground group. Jump opens the task, not the PID.

Choose **Folders**, narrow the space and tab state, then choose **Read folders**. Type part of a path to filter the private sample. Case and spaces count. The preview shows which paths matched: the requested starting folder, the original process’s current folder or a separate foreground group leader’s folder. If several tasks match, press Down to choose. **Jump** goes to the task; it never opens a directory or starts a shell. **Refresh folders** checks again. Changing scope or pressing F5 discards the sample. Leaving Folders clears the path query; a return visit keeps the filters but requires a new read.

`gentrix search-folders [--stdin] [--space ID] [--tab ID] [--state open|parked|ended] [--layout REV] [--instance BOOT KEEPER]` checks up to 64 tasks, starting no new checks after three seconds. Without `--stdin` it returns the sample. With `--stdin` supply a literal UTF-8 path fragment without a newline; matching tasks include their other observed folders too. `scanned` and `eligible` count tasks before filtering; `unavailable` counts tasks with incomplete process-folder evidence. Check `limited` before treating an empty result as a miss. A layout change invalidates the sample. No project discovery, file reads inside the folders or terminal text searches are performed.

Choose **Space or blocked elsewhere**, pick a space and choose **Check reports**. The query and tab state narrow both sets. **In space** rows belong to your chosen space; **Reported block** rows are individual panes elsewhere, not every pane in the tab. A report can be outdated or wrong. Choose **Recheck reports** to sample again. Changing space, refreshing the list or reopening Search discards the sample. **Find in output** is unavailable in this combined scope.

Choose **Branches** → **Check branches** to look up local branch names for tasks in saved projects. Choose a space and tab state first to limit which roots are checked. Changing either discards the sample; check again to read the new scope. Type part of a branch name (use `name:` for one that looks like an ID) or an exact task address. If several tasks match, press Down to choose. **Jump** focuses that task, never switches branches or requests control. A name is what the project’s HEAD said at the check, not proof of which code a running job uses. Recheck after a checkout. Ordinary Search, F5 and reopening a search do not read repositories.

`gentrix search-branches [--branch TEXT] [--space ID] [--tab ID] [--state open|parked|ended] [--layout REV] [--instance BOOT KEEPER]` groups matching tasks by project. Use `--tab` to read only projects in one tab, including its splits. An exact tab outside the requested space or state returns `Stale`. Omit `--state` for all states. A project shared by several tabs is checked once and includes only matching tasks. The optional substring filter ignores case. Counts cover all eligible projects in scope before text filtering. A symbolic HEAD can name an unborn branch. Detached heads, plain folders and unavailable roots are counted separately; malformed, linked or oversized HEAD files are unavailable. Registered linked worktrees use their own HEAD. The reader checks at most 4 KiB of HEAD per project, starts no more checks after three seconds (`limited`), and runs no Git commands. No task output or branch index is collected.

`gentrix processes [QUERY] [--space ID] [--tab ID] [--state open|parked] [--layout REV] [--instance BOOT KEEPER]` groups executable name or exact PID matches by task. For a query starting with `--`, put `--` before it. By default it checks all open and parked tabs. `--tab` includes that tab’s splits. A missing tab returns `Missing`; an ended tab or a mismatch with the requested space or state returns `Stale`. A stale layout revision prevents the read; a layout change during the walk invalidates the result. Arguments, environment, terminal text, zombies and ended tabs are excluded.

Compare `scanned` with `eligible` tasks before interpreting an empty result. `observed` counts process records before text filtering. A walk can miss short-lived or detached jobs. `incomplete` reports known gaps; `limited` means the scan hit its 1,024-record budget or could not start another task within three seconds.

If a terminal owner cannot supply a process list, `unavailable` lists those task IDs and `incomplete` is true. Other tasks can still match. A missing observation does not mean a program exited.

`gentrix search-blocked SPACE [--layout REV] [--instance BOOT KEEPER]` lists all tasks in that space plus open or parked tasks elsewhere with retained OSC 7501 `blocked` reports. Inside the space `blocked: null` means **not checked**. Outside it, the count, newest age at observation and frame are unverified claims, not approval requests. No report text, child IDs, purpose or terminal output is read. `eligible`, `scanned`, `unavailable` and `evicted` count outside tasks; `limited` means the three-second scan budget cut the walk short. Missing reports do not mean idle. A layout change invalidates the scan.

**Find in output…** opens a separate blank query. Check space and state, optionally include up to 64 preceding physical rows, then choose **Scan** or release Enter in the query. No automatic scans. The first case-sensitive literal match in each task appears without surrounding text. Screen readers announce coverage, not the query or matches. Press Down to hear a result’s position, exact destination and source. **Read match…** or Enter on a selected row opens a read-only snapshot, highlighting only on the original frame. **Jump** opens the current task without carrying the output query into navigation. Neither action resumes a parked or ended task. Escape closes one layer at a time.

In **Processes**, **Folders**, **Branches** or **Find in output…**, choose a tab under **All tabs in scope** to check only that tab’s panes. The list shows each tab ID, state, pane count and first pane’s purpose. Changing the tab discards results without reading again. Choose **All tabs in scope** to change space or state. **Find in output…** takes the selected tab from Processes, never its query.

Refreshing Search or returning after a jump keeps the chosen tab but not the sample. If the tab changed, moved out of scope or disappeared, select a scope again before reading. Processes excludes ended tabs.

The CLI accepts `--tab ID` on `processes`, `search-branches`, `search-output`, `search-folders` and `gents search-linked`. Other tabs don’t count toward the scan limits. A missing tab or one outside the requested space or state refuses the scan. Use `--layout REV` to require the same membership you reviewed.

For output, marked commands and linked prompts, if the selected match is offscreen, **Read match…**, Enter on the list or **Jump** first brings the row back without opening it. Check the task and repeat the action. Scrolling the results or changing the query, scope or selection cancels a held action.

`gentrix search-output [--space ID] [--tab ID] [--state open|parked|ended] [--recent 1..64] [--layout REV] [--instance BOOT KEEPER]` reads 1–4096 UTF-8 bytes from stdin without a newline or control characters. Spaces count. The query never goes to the local services. Soft wraps join, hard breaks do not. Results follow layout order and carry the task, exact target, frame and half-open positions: zero-based physical `row` (negative for history) and UTF-16 `column`, not cell count. No snippets, image data, saved snapshots, removed panes or temporary jobs. The scan observes separate frames, not a simultaneous cut. A layout change invalidates the result.

Compare `scanned` with `eligible` before treating an empty result as a miss. At most 64 tasks are sampled, with no new task started after three seconds. Narrow the scope on `limited`. If a terminal owner is lost, its frame counts as `unavailable`, not a miss. Other panes can still match, even in the same tab. Unverified history cuts also count as unavailable. `historyGaps` counts terminals with discarded history when recent rows were requested. Alternate screens have no history. Rows outside the selected window are never searched.

To limit the search to the last complete OSC 133 range per terminal, choose **Find in output… → Last marked command** for the command itself or **Last marked output** for its output. Use `gentrix search-output --command` or `--output` with the same stdin, space, state and revision options instead of `--recent`. Neither falls back to the screen, unfinished work, shell history or a prompt guess. Marks are terminal claims, not proof of execution.

`missingCommands` or `missingOutputs` counts missing or incomplete ranges, `unsupportedCommands` or `unsupportedOutputs` includes alternate screens, and `unavailable` covers other unverified reads. None counts as a scanned miss.

`commandStart` and `commandEnd` (or `outputStart` and `outputEnd`) are half-open UTF-16 offsets within the selected range after joining soft wraps. **Read match…** or `gentrix command-at PANE FRAME --target JSON --instance BOOT KEEPER` reveals the complete private command at that cut, including hard line breaks. For just its output, use `gentrix output-at` with the same arguments. If the frame changed, scan again. The reader never substitutes newer text.

**Find in output… → Linked Gents prompts** is a separate private search. Choose a space and tab state before **Scan prompts**. This asks local Gents for the stored input of requests explicitly linked to tasks in that scope. It does not read terminal text, look up a newer message, search every conversation or change read marks. If several tasks match, press Down to choose one. **Read match…** verifies the same link and input again. **Jump** goes to the terminal, not the conversation.

Losing the terminal owner does not erase a prompt match. With `run.interruptions`, `ownerUnavailable: true` on a match describes the terminal at the end of the scan, not the availability of the prompt. **Recovery details…** replaces **Jump** for known losses. Close the card to return to the same search and selection.

`gentrix gents search-linked [--space ID] [--tab ID] [--state open|parked|ended] [--layout REV] --instance BOOT KEEPER` takes the same literal on stdin. It checks up to 64 tasks in layout order and at most eight distinct linked requests. No new checks start after 1.5 seconds; an in-progress Gents read has its own deadline. `documents` counts distinct issuer reads attempted. `scanned`, `unlinked` and `unavailable` count tasks; check `issues` and `limited` before treating an empty list as a miss. The first matching range per task uses half-open UTF-16 offsets (`promptStart`, `promptEnd`). Pass that hit’s private `pin` object as JSON on stdin to `gentrix gents linked-prompt task:ID --target JSON --instance BOOT KEEPER` to request the matching prompt. No prompt, session ID or request ID appears in scan results.

In Search and `gentrix search`, a full 32-digit hexadecimal ID matches only a task, pane, run, tab, space or project with that ID. To find text that looks like an address, use `name:` before it. This searches names, purposes and paths rather than IDs. Only the desktop includes this window’s tab names, pane aliases and reported titles.

When a pasted ID or an exact private name matches more than one destination in Search, press Down to choose. In **All tabs**, choose the matching pane too. **Parked** requires a choice when several held tabs share that address or private name. Matching two panes of one held tab still means recovering that whole tab.

For identical terminals, read the **Pane** column or the pane chooser from the outside in: **Right › Top** means the top pane within the right side of the tab. **Docked** describes the shared layout, even if your window is zoomed or floating a pane. Filtering hides other matches without changing those positions. For an empty space, **Open launcher** takes you there without starting a job.

Use `pane:`, `run:`, `tab:`, `space:` or `project:` followed by a full ID or prefix to search just that kind of address. These filters also work in **All tabs** and `gentrix browse`. A shared address can match several panes, even in one tab. Select a result and, if needed, choose the pane before jumping. `space:` also finds empty spaces in Search.

Use `label:Build server` for an exact, case-sensitive purpose. Spaces after the colon count. Tab titles, space names and the default **Terminal** text don’t qualify. On a result with a purpose, `purposeMatches` counts every task with that purpose on the desk, including removed panes. Search only lists tasks still in tabs. If several match, choose a result explicitly, then a pane if needed. To inspect IDs including removed panes, use `gentrix address --explain "label:Build server"`.

Choose **Explain address…** or press F1 on a `label:` query or a typed ID prefix to see the matching tasks across **all** spaces and states. This includes removed panes at their original placement. No names or output appear in the explanation. If the layout changed, refresh Search first. Filter by ID or state, then press Down to choose a task. **Use in Search** replaces the query with its exact task address and clears the filters without jumping or reading output. Escape keeps your original search.

For a private selector, pass the whole `label:TEXT` or typed ID prefix to `gentrix address --explain --stdin` as UTF-8 without a newline. This keeps the selector out of the Gentrix process arguments.

Ordinary text ranks exact labels first, then exact places and reported titles, prefixes and substrings. After those come matches for **all words in any order** (2–32 words). For example, `staging release` also finds **Release candidate** in the **Northern staging** space. Each word must appear intact in a name or path on the same destination. Words never combine separate panes or pieces of IDs. This also works with `name:`, not `task:`, `label:`, process or output search.

Ties prefer recently visited tasks in this window. The map highlights the exact destination, not the last active split. Empty spaces appear separately. **Jump** rechecks the selection without starting a job or requesting a writer. If a space gained a tab during preview, search again.

Choose **Recent tasks** to limit Search to the last 64 distinct tasks visited in this window that still belong to tabs. Clear the query to see the most recent first. Previewing a result does not add it or its sibling panes. A moved task stays on the list, but you must select its new location again after refresh. Switch to **All destinations** to search terminal output or check a missing address against saved history.

For a quick switch, press **Leader → Shift+T** (`task.switch`) or choose **Search → Actions → Switch task**. Only open tasks appear, across all local spaces. The previous task is previewed if it still matches. Otherwise choose a row or type to filter. **Enter** checks the displayed destination and jumps; **Escape** cancels. This query never replaces your regular Search filter. Returning to an unchanged visit restores its saved reading position and zoom. **Back** goes to the task you came from.

To check an old address in Search, clear the space and state filters and paste the full `task:ID`, `pane:ID` or `run:ID`. A title, purpose or space named after a missing address is never a substitute. For a removed pane, **Read retained output…** checks the original run. If the address is absent, choose **Find saved task**, **Find saved pane** or **Find saved run**, then **Inspect saved layout…**. This selects the exact pane in a read-only tree without changing Back, saved focus or input control. An empty result covers only the available layouts, not all past work. Prefixes never search saved layouts.

When a task, pane or run prefix matches several tasks, Search waits for you to type more digits or explicitly select a result. Filtered and removed panes still count. In **All tabs**, choose the matching pane too if several belong to that tab.

In Search and **Actions and settings**, Enter opens the selected result on release. Changing the query, selection or filter, refreshing process matches, leaving the control or starting text composition cancels a held Enter. A setting that arrives while Enter is held won’t open on that release. Check the preview and press Enter again.

If the selection is offscreen in Search, **Actions and settings**, **New tab** or **Open here…**, Enter shows it first. Check the preview and press Enter again. In Search this also applies to **Jump**, **Resources**, **View in new window**, **Review in Parked…** and copying a result’s address. The tool chooser buttons and **Open**, **Edit shortcut** and **Explain** (F1) in Actions follow the same rule. Scrolling the list vertically cancels a held action or open address menu, even if you scroll back. Down from the query brings the choice into view and focuses the list.

Search remembers the selected destination separately from the rows you were reading. A screen reader can inspect the first cell for its filtered position, space and full destination IDs. Process, branch and blocked-report checks announce coverage without names or IDs. Focus a result for the observed process, branch, report status or viewer numbers in that search type. **All tabs** describes the group separately from the matching pane. A lost choice is announced without its name or ID.

**View in new window** opens a separate read-only terminal for the selected task or process result. It checks the original task, occupant and tab revision before showing output. A parked, ended or changed destination cannot be opened from an old preview. Neither input nor size control is requested. Closing either window leaves the other window and the job running.

**Already open here** in Search and Activity lists read-only viewers opened this way in this copy of the app. The viewer number matches the label in that window. Frame and Review state are observations at preview time, not proof that a job is still running. Select a viewer and choose **Show window** to return to its existing scroll position and selection without opening another stream. If it closes, choose again; another window never takes its place. Separate app processes and writable desks are not listed.

Choose **Search → Open viewers** to find tasks with a read-only window in this app. Type `viewer:3` for Viewer 3, or filter by task, space or name. Multiple viewers of one task share a row. Choose one in **Already open here**. In this scope **Enter** shows that window; **Jump** visits the task in the current desk instead. **F5** checks again. If the chosen viewer closes, no other window takes its place.

In Search, choose **Actions and settings** or type `>` in an empty All destinations query. Search by action name, setting path or an exact active shortcut, such as `Alt+T`, `leader f` or `Ctrl+Space → F`. You can also type an alternate leader followed by a space and the next chord. The matched shortcut appears in the row, even if the action has another preferred binding. Only actions in the palette can match. Use **Shortcut help** for the full key table.

In **Actions and settings**, type three or more letters in order to abbreviate a name. For example, `spri` finds **Split right** and `nps` finds `navigation.park_seconds`. Literal matches come first, then abbreviations favoring word starts and adjacent letters. The preview labels abbreviation matches. Shortcuts, dotted paths and numbers don’t use this matching.

Check the target and shortcut before opening a review. **Edit shortcut…** opens the shortcut table filtered to that action. Opening a setting selects it without applying anything. Escape returns to the previous list with its selection intact. Recent choices stay in this window. `gentrix config keys` lists setting names without values or profile source.

**Activity** opens ready to filter local programs. It shows the leader result and output separately: a child can keep the PTY open after the leader exits. Search by task, tab, space or status. Refresh to check again. A changed location must be selected again. Clearing the selection disables row actions, even after refresh. Press Down from the filter to choose a visible result. In Activity and Recovery, changing the row or filter while holding Enter or a button cancels the action. Copying an address or reading a row does not attach a writer or infer readiness from the screen.

After **Jump**, reopen **Activity** on that visit, including after **Back** or **Forward**. The filter, its text selection, list choice, **Show cleared** and earlier scroll position belong to the visit. If the row was offscreen, revealing it before jumping doesn’t replace your reading position. Activity checks the current list again; a changed placement or personal list requires a new selection. Cancelling a preview leaves the visit unchanged.

**Clear drained** hides the matching rows with both a leader exit and drained terminal output in this window. This includes nonzero exits, not just successes. Lost owners and still-open output stay visible. Use **Show cleared** or search by task, run or pane ID to see a cleared row, then **Restore row**. **Undo clear** restores the remaining rows from the latest batch. Closing Activity keeps this window’s choices; closing the window resets them. Clearing a row does not settle a task, answer a question, close a tab or remove retained output.

**Activity → Put away…** reviews one finished run by exact task and address. **Settle** means done for now: the task stays searchable in Current. **Archive** moves it to Archived. Use the list selector, **All lists** or an exact task address to find it again. **Reopen** returns it to Current without restarting it. If you also cleared it in this window, choose **Show cleared**. These are manual labels on this device, shared by windows after refresh. They follow the run through moves and node restarts, not a replacement keeper. They cannot answer questions, stop a process, delete files or change the delivery board.

**Undo settle…**, **Undo archive…** or **Undo reopen…** reviews the last confirmed list change in this window. Check the original run and destination, even if the filter now shows a different task. Undo restores the previous label only if nobody has changed the personal lists since that move. A conflict leaves the newer lists intact. Refresh to review them. This is separate from **Undo clear**.

**What stays…** in Activity or Put away checks the selected run’s retained history, viewport cache and saved return points. Recheck the terminal or the references separately. A missing terminal sample does not erase a saved reference. `gentrix task-references task:ID --target JSON` (`task.references`) reports only `recorded`, `missing` or `mismatch` for the Gents request and recovery folder on this keeper. It does not return paths, native IDs or messages, probe the filesystem or contact Gents. A saved link is not a copy of the conversation or a guarantee that it is still available.

`gentrix events --personal` adds `disposition` to the full snapshot. Its `v1` map contains settled or archived tasks with their original targets. A null result means the private record is unavailable; Activity still shows the programs. To change a label, pass `{"task":"TASK_ID","target":TARGET_JSON,"state":"settled"}` on stdin to `gentrix task-state REVISION --instance BOOT KEEPER`. Use the complete target from the snapshot and `none` for a null revision. States are `active`, `settled` and `archived`. For a stale or unknown result, refresh before deciding again.

In **Activity** and **Recovery**, paste a full ID or use `task:`, `pane:`, `run:`, `tab:` or `space:` to match only that kind of ID. Use `name:` to find a space whose name looks like an address. A shared address or a `hold:` lookup requires a row choice. For parked work, **Activity → Review in Parked…** checks the whole tab and highlights your chosen pane. Cancel returns to the filter. If the hold changed, close Activity and refresh the desk before reviewing it again.

In **Activity** or **Recovery**, use **Refresh** or F5 from the filter or list. You can keep filtering and reading the previous snapshot while the new one loads. Row actions stay off until the read succeeds. Your selected task and the top row you were reading are restored separately. A failed refresh leaves the previous snapshot for reading only.

If the selected task or event has scrolled out of view in **Activity**, **Recovery** or **Watch**, the first row action brings it back into view. Check the preview and repeat the action. Scrolling away and back while holding a button or Enter cancels that gesture. Watching all tabs, copying the event cursor and refreshing do not require a selection.

**Activity → Program reports** or `gentrix reports PANE [--target JSON]` reads a private snapshot for one run. An empty `osc7501` list means **unknown**. Any program writing to the PTY can claim an app name, progress or a need for permission. These are not native requests, authenticated identities or evidence that work succeeded. No reply or acknowledgment is sent by opening the snapshot. Leader exit and output drain are independent observations.

**Activity → Linked history** and **Recovery → Linked history** look up only the saved Gents reference for the selected task. A reported app name cannot create a link. Compare the recorded placement with the current one: a task can move. **Check request** separately asks Gents about that exact document. If Gents is offline the reference stays visible, but the request status is unknown.

Programs can use [OSC 7501](https://www.superlogical.com/rex/docs/build/program-status), for example `printf '\033]7501;state=working:app=build:progress=25\007'`. The root ID is empty; `/` in the viewer. Child IDs name records in this terminal only. Each update replaces one record. A missing app inherits from the closest reporting ancestor. `state=clear` removes a subtree, or all records without an ID. A new prompt (OSC 133 A), leader exit or output drain removes transient states. Done and error reports remain until replaced, cleared, evicted or reset. The newest 64 records are kept in memory; `evicted` indicates loss since the last full clear. `ageMs` measures time since the report, not time spent working. Only a capability query receives a terminal reply, never the contents of a report.

In Search, press Down to browse results and Up from the first row to return to the query. Enter opens the selected available result. `Ctrl+C` on a task row copies its `task:ID`; in the query it still copies selected text. **Copy address** also offers the pane, tab and space IDs and the exact target as JSON, including the original keeper, run and attempt. Changing the result or matching pane closes the menu without copying. Copying does not open the destination or grant access.

**Last task** (leader then `T`, action `task.last`) toggles between the two most recent tasks in this window. After a jump, it brings back that task’s own Search and Projects filters, split zoom and saved reading position, just like **Back** and **Forward**. A preview doesn’t count as a visit. Returning to a parked, ended or removed pane opens its read-only output when available, never a new run. **Activity → Retained output** reaches the same view. Page through earlier rows or return to **Screen**. A gap means older output was discarded or could not be verified at the original frame.

If the terminal owner of an open task was lost, **Back**, **Forward** and **Last task** show that task’s read-only recovery details and leave your current pane in place. The return point is used, not replaced with a visit to another pane. Task positions and **Next open task** or **Previous open task** still count the interrupted task. Choosing it shows the same evidence without changing your history.

In Actions, **F1** checks the destination without consuming the return point. **Refresh** the explanation to check again: the terminal owner can disappear without a layout change. **Show operation** and `gentrix describe --examples task:ID --target JSON` report the same observation for the selected task. `scope.ownerUnavailable: true` is separate from `scope.active`, which means the pane still has an open placement. Neither field proves the program exited.

If you hold **Back**, **Forward** or **Last task** and the destination changes, release and press again. Folding the sidebar, opening a dialog or switching windows also cancels the press. Keyboard shortcuts still work with the sidebar folded.

If a jump is still checking its destination, you can keep typing, open **Search** or **All tabs**, or switch windows. This cancels the pending visit without consuming a return point. It does not cancel a confirmed Park, Recover or move.

From a terminal, use leader then `B` for Back or `Shift+B` for Forward (`navigation.back` and `navigation.forward`). On touchpads that report phased pixel scrolling, swipe right over the **Back / Forward** buttons to go back, left to go forward. Directions mirror in right-to-left layouts. The destination button presses in as you pass the threshold. Release to commit once, slide back or press Escape to cancel. Horizontal scrolling over tabs, output and editors stays with those controls.

Reopen **Search** or **All tabs** after a jump, Back or Forward to see that visit’s filter, text selection, selected destination and reading position. Typing resumes at the saved caret or replaces just the selected text. Press `Ctrl+A` to replace the whole query. The first visible result can be different from the selected one. If the choice no longer matches, press Down or choose another result; Enter won’t open its replacement. Editing the query starts a new selection. Process matches still require a fresh **Read processes**.

**Back** and **Forward** remember the local text size for each visit, even on repeated trips to the same pane. A visit without an override follows the current profile. In Review, the window also remembers the viewport and selection coordinates, not a copy of the text. A live pane can restore a rectangle, Find match or text range on the same frame. Returning never resumes input. If the held frame changed, the old selection and its zoom are not applied to new output. An open Find or keyboard copy session keeps its current review.

For a parked, ended or removed pane, **Saved position** returns to the saved row or selection after browsing retained output. On the same frame, **Copy rectangle** or Ctrl+C copies the highlighted cells, one line per row, even across the history and screen boundary. Find and changing pages clear the highlight. A selection larger than the retained page opens at its start without highlighting a partial match. If the keeper cannot verify cell boundaries, the reader shows the first row without guessing the terminal columns.

Use **Find…** or Ctrl+F in **Retained output**, a saved snapshot or an encrypted copy. It matches literal text, ignoring case, on the displayed page only. It does not fetch more history or inspect other tabs or snapshots. Enter or F3 advances; add Shift to go back. Escape closes Find and keeps the selection. Switching pages clears the query and cancels a held save, copy or discard.

In **Retained output**, choose **Saved text…** to check separately saved snapshots of the same run. This is optional even when the keeper has a gap. If you open a snapshot marked **Same frame**, the viewer uses physical rows to restore your position across scrollback and screen. After searching or scrolling, **Saved position** returns to that selection or row without reopening the snapshot. This also works for a matching encrypted copy. **Row omitted** means the snapshot does not reach that far back. Other frames open without a selection. This view cannot discard a snapshot, start a program or request input.

**Linked history…** and **Recovery folder…** in the same view look up references saved for the original task and run. These are separate choices, available even when the terminal has a gap. Opening the reference doesn't contact Gents, read a message or check the folder. A missing reference doesn't open another task in the same directory. Close the reference to return to the same output page and selection.

To check before returning, select **Back**, **Forward** or **Last task** in Actions and press **F1**. For an inactive destination, Explain shows the operation that parked or ended the tab or removed the pane. It does not read output or consume the return point. Task-scoped CLI discovery reports the same operation under `scope.inactive`. A removed pane keeps its placement at removal, even if the tab later disappears.

`gentrix search [QUERY]` returns the live layout, ranked task `results` and `emptySpaces` without terminal contents. Ties follow layout order. A space with parked tabs is not empty. `gentrix evidence task:ID` explicitly reads the original terminal’s visible text, frame and target, plus exit, EOF and history counts when verified at that frame. It cannot recover output from a lost keeper. Use `gentrix history task:ID FRAME START COUNT` for earlier rows. Both reads accept `--target JSON` from the original address to reject a changed occupant before reading output.

Append `--cells` to either read to request column boundaries. Evidence can include `cells.columns` and `cells.screen` (one list per physical row); history can include `spans` on each row. Each `[column, width, UTF-16 length]` is an exception to one unit per column. An empty list means no exceptions. An absent map means unknown widths, for example if the frame changed during the read. Neither command takes control or saves a snapshot.

### Import a Session Map and focus an existing destination

Open **Search → Actions → Import map**. Choose a [portable Session Map v1 file](https://github.com/shahzadlone/session-map/blob/main/docs/reference.md#edit-without-changing-identity). **Preview file** shows what would be added to this device’s library. Check the full entry and parent IDs, especially for matching names. Cancel leaves the library alone. A conflicting ID or Bay target rejects the whole import. If either tree changes, preview again.

Press **F1** on **Import map** in Actions to distinguish the local library from terminal and Gents checks. **Copy preview command** copies `gentrix map list`. Running it lists entries and bookmark types, not private destinations. It does not verify availability or contact Gents.

The original file stays untouched. The library preserves nesting and sibling ranks. Bay and container references stay visible but unresolved. No picker, checkout, provider, local command, launch approval or conversation history is imported. Use a regular file (not a symlink), up to 4 MiB, 10,000 entries and 64 group levels.

Use `Ctrl+F` in the library or preview to find a name, entry ID, Bay ID, kind or state. Matching branches open with their parent groups for context. Down or Enter moves to a match without opening a destination. A screen reader can check the name cell’s description for its position among the filtered siblings, parent, status and full entry ID. Escape in the list or filter clears the search and restores group folds. A hidden selection cannot be used for a bookmark. Clear the preview filter before importing: the action adds **all** new entries, not only matches.

**Refresh** (`F5` in the list or filter) keeps your filter, group folds and place in the library even when entries are inserted above it. Keep moving or typing while it reads. Bookmark actions wait for the new list. A pasted Gents scope stays only with the same entry. If the entry disappears or changes, the selection clears and a screen reader can announce the loss without reading the entry’s name or ID. Choose a destination again. A refresh never focuses a terminal or resumes a session.

If a selected entry has scrolled out of view, the first bookmark action shows it. Check the destination and repeat the action. Changing entries or scrolling away and back while holding a button cancels that press. If another dialog interrupts verification, return to the map and check the destination again. An interrupted check does not jump or save a bookmark.

After **Focus terminal**, reopen **Import map** on that visit, including after **Back**, **Forward** or **Last task**. The window remembers the filter, text selection, group folds and where you were reading before the reveal. It rereads the library. If the entry or bookmark changed, nothing is selected. The file path and pasted Gents scope do not come back. Reopening the map never follows a bookmark.

For a **local** entry, choose one private bookmark:

- From the intended terminal, **Review current pane**. Check the workspace, task and run before saving. **Focus terminal** rechecks the original occupant, never acquires input or starts anything. Use **Back** to return. A parked tab must be recovered separately. If work moved to another space, review a replacement explicitly.
- **Choose Gents session…** opens a read-only picker. Choose **Read sessions**, select a row and **Inspect exact session**, then **Review session bookmark…**. Check the workspace and full native identity before saving. The picker does not touch the clipboard or replace a pasted draft on cancellation. You can also paste scope JSON from **Gents sessions** and choose **Review Gents**. **Inspect Gents** rechecks that exact session in its saved workspace, not the newest conversation in the folder.
- For one turn, use **Choose a request…** after inspecting the session, select the physical request and **Review bookmark…**. You can also paste a full request key, including its document ID. **Check request** shows the observed state of that exact document without reading its text. **Show in recent history…** selects it only if it is still in the latest 64. **Read private message** and **Read private reply** check the document directly, even outside that window. Neither marks an update read.

**Forget bookmark** removes just the private association. It does not close a pane, erase a session or change the portable map. Listing, importing, inspecting saved IDs and forgetting also work offline:

```sh
gentrix map preview work.json
gentrix map import work.json REVIEW
gentrix map list
gentrix map inspect ENTRY REV
gentrix map forget ENTRY REV
```

Use the returned library revision for `REV`. For a terminal, take the task ID and target object from `gentrix address PANE`. Run `gentrix map review ENTRY REV terminal TASK --stdin` with the target JSON, or `gentrix map review ENTRY REV gents SPACE --stdin` with the session scope JSON. To approve, repeat with `bind` instead of `review`, append the returned review digest and supply the same input. Standard input accepts up to 8192 bytes. Passing JSON in place of `--stdin` exposes it in process arguments. The desktop uses standard input. `gentrix map resolve ENTRY REV` only returns verified metadata; it cannot move keyboard focus in another window. Treat local paths and IDs as private.

### Inspect an existing Gents session

Choose **Gents sessions → Check adapter** or run `gentrix gents adapter [--instance BOOT KEEPER]` to inspect the local installation without running Gents. The node checks the pinned Linux build and private runtime folder. The report includes the private executable path when available, execution permission (`null` means unknown), installation ID, negotiated operations and node policy for queue edits. None of these verifies a login, grants an edit or proves that a model is available. A changed installation requires a new session list and a fresh selection.

Open **Search → Actions → Gents sessions**. Nothing contacts Gents until you choose a check. **Check runtime** (`gentrix gents runtime [--instance BOOT KEEPER]`) asks the configured local rc8 runtime for status without listing sessions. It shows the private installation and node IDs, observation time, reported readiness and runnable agent count. Zero runnable agents is different from a failed check or an unknown count. A reachable runtime does not verify a model, account or session. A previous list stays visible; inspect a session again before using it. If the installation or node changed, the previous list is for reference only. Choose **Read sessions** and select a session again, even if the names match.

**Read sessions** lists existing session metadata. Select a row and **Inspect exact session** before copying its private scope. The session state, agent availability and request count are independent. A missing latest request means unknown. This does not open a conversation, run a model, continue the latest session, answer a question or connect a terminal to an agent.

After inspection, **Pin session** adds that Gents destination under **Agents** below Spaces, just in this window. The short code distinguishes identical names. Hover for the full identity. Click or press Enter to check the exact route again, without listing sessions or following a replacement. A pin isn’t proof the agent is running. **Unpin session** works even when the original is unavailable. Escape from the pin list returns to the desk.

Right-click a pin or focus it and press **Space**. **Saved tasks…** and **Unpin session** work without contacting Gents. **Needs you…** rechecks only the counted questions when available. **Inspect session…** checks the session itself. If the list or filter changes under the menu, choose again.

Fold **Spaces** and **Agents** separately. Drag their divider or focus it and use Up or Down to move five percentage points. Escape cancels a drag. Home or double-click restores equal shares. Folding and reopening keeps your chosen balance and does not change your active space.

Use the branch and tray buttons below **Agents** to switch views in this window. **Nested sub-agents** keeps pin order. The current Gents rc8 adapter does not report parent sessions, so every pin is a root. **Inbox** puts sessions with active questions first, oldest question first, then the other pins in their original order. **No match** means no active question matched this pin in the last check, not that an agent is idle. Switching views keeps the filter and never starts a check.

**Search → Actions → Focus pinned agent 1** reveals the first pin in the current view, even with the sidebar folded. `agent.1` through `agent.9` skip pins hidden by **Needs you**. `agent.next` and `agent.previous` wrap from the current pin. These actions move keyboard focus only. **Enter** checks the session; **Escape** returns to the desk. If the list changes mid-shortcut, try again.

Bind these actions in Settings to use them from a terminal or workspace controls outside text fields. For example, `"leader 1" = "agent.1"` and `"alt+j" = "agent.next"`. There are no default bindings. Imported Herdr `focus_agent`, `next_agent` and `previous_agent` mappings start unchecked because Gentrix navigates window-local pins, not running processes.

Choose **Settings → Tabs → Agents view** to review and save the default. Or stage `gentrix config tab-display agents=inbox < draft.toml` (or `agents=nested_sub_agents`). Reloading a valid profile restores its default without changing which sessions are pinned.

**Local readiness** and `gentrix config show` report the profile’s Agents default and the question policy that would apply after starting delivery. These aren’t live status checks. If grouped alerts exclude questions, the badge stays available but no question summaries appear.

**Back**, **Forward** and **Last task** restore the Agents view, fold, filter and reading position for a saved visit. The focused pin can be different from the first visible row. A removed pin stays removed; pinning the same session again doesn’t restore the old choice. Counts always come from the current delivery check. Returning never starts checks or overrides a newer profile.

With **Question Inbox → Delivery** running, the next check also shows **Needs you** under Agents. This counts active questions matching pins, not all sessions in the desk badge. Filter to those pins, or fold Agents and keep the waiting count. Open a pin and choose **Needs you** to recheck just its counted revisions. **Open questions** still checks the whole session. If delivery loses coverage, the filter pauses and all pins stay reachable. Stopping delivery removes the counts, not the pins.

Inspecting a session updates only that row. The others stay visible from the previous list. Moving away or clearing selection disables scope copying, history, queue and open questions, even if you return before the check finishes. Inspect again to verify the selected session. **Read sessions** refreshes the inventory, not the verification.

You can keep filtering and browsing during **Read sessions**. The new list keeps your latest choice only if the full session identity still matches. A failed refresh leaves the previous list for reading only. Check the runtime if needed, then use **Read sessions** again before inspecting a session.

Keep the selection and filter steady until you release Enter or a button. Changing either cancels a held row action, even if you return to the same row. This includes private reads, copying a scope, reviewing a queue move and changing a read mark or snooze. A local update to the attention controls can also cancel a held mark or snooze.

From the intended terminal, open **Gents sessions**, inspect the exact session, then select one physical request in history and choose **Link to task…**. Review the original pane, session and document before saving. Cancel leaves both alone. **Linked history…** in Gents sessions, the lost-owner details or **Check recovery evidence…** reads the local reference first, even if Gents is unavailable. Reading the private message or selected reply is a separate action. Neither opens a new conversation or continues the old one.

**Link a task to one history entry.** This is your choice of a return point, not detection of what is running in the terminal. Get the live task and target from `gentrix address PANE`, and `scope`, `requestId`, `createdAt` and `update.documentId` from `gentrix gents updates SCOPE_JSON`. Send a JSON object with `scope`, `requestId`, `createdAt` and `documentId` on stdin to `gentrix gents link-review task:ID --target JSON --instance BOOT KEEPER`. Check both identities and the original placement. To save, pass the returned `request` object on stdin to `gentrix gents link REVIEW --instance BOOT KEEPER`. A move before confirmation requires a fresh review. This saves one **permanent private reference per task** in the local operation journal, not a transcript or authorization to run anything. If the result is uncertain, `gentrix inspect OPERATION` checks the receipt.

`gentrix gents linked task:ID --target JSON --instance BOOT KEEPER` reads only the saved reference. Use the original target and the current keeper. It works after a move, even after the old keeper disappears or Gents goes offline. An unlinked task stays unlinked. The recorded space and tab are the placement **at review**, not necessarily the last saved placement. No reference is chosen by folder or recency.

From an inspected session or an unavailable pin, choose **Saved tasks…** to find all return points for that exact session. Select a task to compare its request document and original placement, then **Preview in Search…** to check where it is now. A parked tab, removed pane or earlier keeper is not a live jump. This lookup reads the local journal, not Gents. It never assumes a linked task is running that agent.

For the same private lookup, pipe one complete scope object to `gentrix gents session-links --instance BOOT KEEPER`. The result includes the scope and saved links in operation ID order, not recency order. More than 64 matches returns `limit` rather than a partial list. Check individual tasks with `gents linked` in that case.

Choose **Check request** or run `gentrix gents link-check task:ID --target JSON --instance BOOT KEEPER` to ask Gents for that exact document’s state, even when it’s older than the history window. This reads no message or reply and changes no read marks. Check again to refresh. An unavailable issuer means **unknown**, not finished. A terminal request can be interrupted, superseded or failed; it doesn’t establish a final reply, successful task or external effect.

In **Linked history**, choose **Show in history…** to see the saved request among the latest 64 in that exact session. Gentrix checks the request ID, creation time and document ID. No message opens and no read mark changes. Browse other rows, then use **Show linked** to return. Clear the filter if the saved row is hidden. If the link is outside this window, no newer request takes its place. Go back and use **Check request** directly.

Set `GENTRIX_GENTS_RC8` and `GENTRIX_GENTS_HOME` **before starting gentrix-node**. Use absolute paths to the extracted [Linux x86-64 Gents v1.0.0-rc8 CLI](https://github.com/gents-ai/gents/releases/tag/v1.0.0-rc8) (regular file, not a symlink) and its existing private runtime directory, normally `$HOME/.gents`. The runtime must already be listening on `127.0.0.1:9191`. The CLI uses the node user's own Gents client identity. Gentrix does not install, initialize, pair or start Gents. No lookup runs when opening an ordinary shell.

`gentrix gents list` returns existing session metadata. Pass one row’s complete `scope` object as a single JSON argument to `gentrix gents show SCOPE_JSON`. Both accept `--instance BOOT KEEPER`. A changed installation, node, agent, requester, creation time or missing ID requires a fresh review. There is no match by title, working directory or recency. One read at a time, six seconds for the CLI queries together, at most 2 MiB per reply and 256 sessions. A refusal is not an empty result.

To keep private identifiers out of shell history and Gentrix process arguments, use `--stdin` instead of the positional identifiers. The desktop does this automatically. Pipe **one JSON object** (up to 8192 bytes):

- `show`, `questions`, `queue`, `requests`, `updates`: the complete scope. For example, `gentrix gents updates --stdin --limit 8 < scope.json`.
- `question`: `{scope, documentId, updatedAt}` from the selected question.
- `message`, `reply`, `tools`, `usage`: `{scope, requestId, createdAt, documentId}`. Use the physical document from `update.documentId` or the pending queue. An omitted document is refused in this mode.

Keep input files and returned JSON private. This changes how Gentrix receives the selection, not the local Gents runtime’s own command interface or logging.

**Search → Actions → Question Inbox** or `gentrix gents inbox [--instance BOOT KEEPER]` checks open questions across all sessions visible to the configured local Gents client. This is an explicit read, not background monitoring. The Inbox shows the oldest first and keeps questions with identical wording separate. Select a row to inspect its exact route. Refresh keeps that selection only if the session, document and revision still match. A changed session list, an unverified route, more than 64 open questions or an unavailable runtime returns no verified list, not a count of zero.

**Oldest active question** in Actions opens that Inbox and selects the oldest question not snoozed on this device. Bind `attention.next` to do this from a terminal (`Ctrl+Shift+N` in the example profile). It checks metadata once, not private text, and never answers or marks anything read. If you start browsing before the check finishes, your choice wins. If all questions are snoozed or local attention is unknown, nothing is selected. Use **Oldest active** to choose again.

Before opening **Question Inbox** or **Gents sessions**, press **F1** in Actions to see which reads are separate. Explain and `gentrix describe --examples` do not contact Gents. Running the copied `gents inbox` or `gents list` command does. These reads pin the keeper, not a particular session or pane. They return private identifiers, not message text, and never mark a request read. Finding linked tasks still requires a specific verified question.

Select a question and choose **Find linked tasks…**. Select one return point and choose **Preview in Search…**. The preview follows the original pane if it moved. **Jump** checks the placement again; **Back** returns to your draft. A parked task stays parked. A removed pane or earlier keeper offers read-only evidence instead of a jump. Escape returns to the list without changing your selection.

After a jump from the full Inbox, reopen **Question Inbox** on that visit, including after **Forward**. It checks metadata again and restores the filter, text selection, reading position and exact question revision. A closed or changed question leaves no replacement selected. **Oldest active question** and lists opened from a count use their own scope. Returning never opens private text, answers a question or marks a message read.

Pass one complete `{scope, item}` row from `gentrix gents inbox` on stdin to `gentrix gents origin --instance BOOT KEEPER`. It verifies the open question before and after finding its exact request, without reading the prompt, answer or question text. The question and request have **different document IDs**. The result lists every saved task link to that request, including earlier keepers. No link is preferred. Space and tab are the placement **at review**, not evidence that a task is still there or running. An unverified route, unavailable issuer or catalog, or more than 64 links gives no list, not an empty one.

In the Inbox, choose a duration from 1 minute to 24 hours (default 10 minutes), then press **Snooze**. The question leaves the active count on this device but stays visible and readable. **Attention** shows its approximate return time on the local clock. **Restore now** returns it early. Neither changes the issuer’s deadline, answers the question or dismisses it. Windows watch the local preferences, not the provider. Refresh to check Gents again. A changed question does not inherit a snooze. Suspend counts toward expiry; a reboot ends all snoozes. Unavailable local storage leaves the questions visible with attention unknown.

**Ctrl+F** filters the Inbox by route metadata, never the private question text. Down or Enter selects a visible match. Escape in the list or search field clears the filter. **Oldest active** selects the first matching question not snoozed on this device. It does not open the question. The active and snoozed totals cover the whole snapshot, not just the matches. A snooze expiring never changes your selection.

**Question Inbox → Delivery…** is off by default. **Test summary** uses an example, not the mailbox. **Start** checks local Gents metadata now and every 30 seconds in this window. The first count is silent. Choose **Questions** on the desk to check again or **Stop**. Closing the window also stops checks. A failed check pauses delivery and shows **Unknown**, not zero. Review a changed Gents identity before starting again. No system notifications, question text, replies or read marks.

The quiet badge counts active questions at the last check. To add a brief in-window summary, set `alerts = "grouped"` under `[navigation]`. Under `[attention]`, `notify` must include `"question"` (included by default). `coalesce_ms` groups arrivals for 800 ms by default, then checks again before showing a summary. Zero groups only the current check. Optional `quiet_hours = "22:00-07:30"` uses local time, from the start up to but not including the end. Questions first seen while reviewing the Inbox or during quiet hours count without a later burst. These profile settings never start checks.

**Review active…** and **Review new…** recheck just the revisions behind the count or brief summary. Snoozing does not close a question. A changed or closed question cannot be replaced by a similar one. Scripts can use `gentrix gents inbox --delivery --instance BOOT KEEPER` for the same one-time check. It returns a private source fingerprint, active revision keys in Inbox order and a snoozed count, not session names or message IDs. Use `inbox --selected` with those keys for a separate metadata read.

Add `--by-session` after `--delivery` to get `{key, session}` pairs instead of bare keys. Each private session fingerprint covers the installation, node, agent, requester, session ID and creation time. It groups this sample only; it is not a session address or permission to read messages.

For scripts, pass the Inbox’s `questions` array on stdin to `gentrix gents attention` for a local projection (not proof the questions are still open). Pass one original array element on stdin to `gentrix gents snooze SECONDS REV --instance BOOT KEEPER` (1–86,400 seconds) or `gentrix gents restore-question REV --instance BOOT KEEPER`. Use the latest projection’s `revision` for `REV`. A change rechecks the open question and rejects a conflicting local edit. Deadlines use Linux boot milliseconds. The private record holds up to 256 fingerprints and deadlines, not question text, session names or document IDs.

**Open questions** (`gentrix gents questions SCOPE_JSON`) lists up to 64 open questions from this session’s agent, oldest first. It requests IDs and timestamps, not titles, prompts or answers. These are mailbox questions, not plugin permissions or a count of pending turns. A turn can finish while its question stays open.

Select a row and choose **Read private question**, or run `gentrix gents question SCOPE_JSON DOCUMENT_ID UPDATED_AT` with its `documentId` and `updatedAt`. Both commands accept `--instance BOOT KEEPER`. This separate read shows the private title, summary, prompt, choices and any suggested order (32 KiB total for title, summary and original question payload). A changed or closed item needs a refresh. No other item is opened automatically.

While **Read private question** or **Find linked tasks…** checks Gents, you can still browse. Changing the selection or filter, refreshing, or switching away cancels the lookup. Returning to the same row won’t open a late result. Choose the action again to retry.

While the question list refreshes, you can still browse its previous metadata. Private reads, task lookups and snoozes stay off. Your latest selection and any highlighted route text survive only if the same question revision is still present. Clearing the selection during refresh leaves it empty.

Reading never answers or dismisses a question. Use a Gents client that binds the answer to the original question. The source hash identifies the question text and originating request; it is not a receipt. In rc8, even a signed text reply can receive a request ID and then fail because the question requires a source-bound answer.

Choose **Check resolution** on a private question to see whether Gents still reports it open, dismissed it without an answer, or accepted a response. The original question remains a snapshot. An accepted response shows the winning request and its separately observed state, not the answer text. If the source changed or the issuer cannot verify the record, resolution is unknown. Refresh the list before selecting another item.

If a question check fails, its last known route stays visible as **Unverified**. You can’t read or snooze it from that row until it’s verified again. Other verified questions remain available. If the whole refresh fails, the active count is unknown, not zero. Retry **Check resolution** in the open snapshot or **Refresh** the list. Only a confirmed answer or dismissal closes a question in the resolution view.

After acceptance, **Read private response** shows the input recorded for the winning request. **Read assistant reply** checks for the assistant’s selected output. **Request usage** shows calls for that request alone. Each is a separate read of the exact physical document, even if another turn has started. Rechecking resolution clears these links until the issuer verifies them again.

For the same check, pipe just `{scope, item, sourceHash}` from the original `gentrix gents question` result to `gentrix gents question-state [--instance BOOT KEEPER]` as JSON on stdin (8 KiB maximum). `observation.status` is `open`, `dismissed` or `acted`. Only `acted` includes the physical response document ID, request ID, creation time and lifecycle. The node rechecks the question source and the response’s link to that exact document. It does not send a reply, fetch answer text or infer completion from submission.

After **Inspect exact session**, choose **Request history** or use `gentrix gents requests SCOPE_JSON [--limit 1..64] [--instance BOOT KEEPER]`. This is a separate read of physical request IDs, timestamps, admission, origin, lifecycle and retries through the rc8 CLI. It does not request message bodies or tool arguments. Closing the view cancels the reader, not the work.

Rows are newest by creation time, with request ID breaking ties, **not** execution or queue order. The default window holds 64 matches. `limited: true` means more records were observed. The session’s own request count is read separately and can differ. Pending is not a request for human approval. An unavailable reader never counts as an empty history.

`gentrix gents updates SCOPE_JSON [--limit 1..64] [--instance BOOT KEEPER]` adds `update.documentId` and `update.terminalizedAt` to each request in that window. The timestamp is absent (`null`) when not recorded. A finish can mean interruption or failure, not just success. This requires the separate `gents.updates` capability; it neither reads a reply nor marks anything read.

For a Session Map bookmark to **one physical request**, supply `{"scope":…, "requestId":…, "createdAt":…, "documentId":…}` on stdin to `gentrix map review ENTRY REV request SPACE --stdin`. Use the request’s creation time and `update.documentId`, not the session timestamp. Repeat with `bind` and append the review digest. `gentrix map resolve ENTRY REV` checks that document directly, including outside the recent window. It returns dated lifecycle metadata, not messages or a delivery receipt. This requires `gents.request_check`; no task link, read mark or fallback to the latest request. Offline, `map inspect` still shows the private reference.

Pipe that snapshot to `gentrix gents read-state` for the unread count in **that window of history** and local `marks` by document ID. This does not query Gents. To mark one update, send `{"scope":…, "request":…}` from the snapshot on stdin to `gentrix gents mark-read REV --instance BOOT KEEPER` or `gentrix gents mark-unread REV --instance BOOT KEEPER`. Use that document’s `revision` from `marks`. The request must still match the latest 64. Refresh on conflict; don’t replay an old choice.

Marks are private to this device. A finished request becomes unread even if you marked it while pending. Selection, renaming and private message reads don’t change marks. Marking an update never answers, snoozes or hides an open question. The device retains the 500 most recent read marks as fingerprints and revision IDs. Older marks fall out and those updates can appear unread again.

**Ctrl+F** in Gents sessions, Request history or Pending queue searches the current metadata snapshot, not message text or omitted history. Down or Enter selects a visible match; Escape clears the filter first. In these lists and the Inbox, Home and End select the first and last visible matches. Hiding a selected row drops its actions. Refresh keeps the filter. Queue positions always refer to the full order; clear the filter and select a message again before reviewing a move.

Screen readers can identify a session by requester or a request or question by document ID. Row descriptions include the position among visible matches. A filtered queue also reports the original position in the full queue. Reading these descriptions never opens a private message or changes a read mark.

Press F5 in the filter or list to refresh metadata in Gents sessions, Request history, Pending queue or the Inbox. The first visible record keeps its place if it still matches, even if new rows arrived above it or the selected record is offscreen. Reading position is separate from selection. A missing record never hands its actions to the next row.

If the selected row has scrolled out of view, the first action brings it back without reading private text, copying identifiers, marking an update, snoozing a question or reviewing a move. Check the selection and repeat the action. Scrolling cancels a held press and interrupts a pending private question or linked-task lookup. **Next unread** and **Oldest active** still navigate without opening anything.

In Request history and Pending queue, **Selected request** identifies the target of the controls even when you scroll away. Use **Show selected** to return to its row without reading a message. The read-only field includes the request ID, creation time and document ID.

During a refresh or after a failed check, the previous metadata stays available for browsing and filtering. Private reads, marks, task links and moves wait for a successful refresh. In a queue with move controls, select a message again in the new order before acting.

In **Request history**, **Updates** counts unread requests in the whole snapshot, including rows hidden by your search. **Next unread** wraps through visible matches without opening them. Only **Mark read** and **Mark unread** change a mark. Other windows pick up local changes without refreshing Gents or moving your selection. Use **Refresh** to check for new requests and completions. If local marks are unavailable, the count is unknown; messages remain accessible.

**Pending queue** (`gentrix gents queue SCOPE_JSON [--instance BOOT KEEPER]`) shows pending user messages in the order Gents reports, not sorted by time. Contiguous group numbers are local to this snapshot and indicate compatibility, not permission to edit. The issuer’s pending command includes text; Gentrix discards it and returns only IDs, creation times and groups. More than 64 entries, an inconsistent order or an unverified owner returns no queue. Refresh preserves an exact physical selection, never its position.

To inspect the stored input for **one** selected row, choose **Read private message**. The separate CLI command is `gentrix gents message SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]` using that row’s `requestId` and `createdAt`. Pass `--document ID` using `documentId` from the queue or `update.documentId` from Updates. The JSON contains private text. The desktop displays it as plain text with control and direction marks made visible. Replies, attachments and tool records are not fetched by this action.

Stored input is a snapshot, not proof that a model received the message. Gentrix verifies the session and physical request, reads the input in UTF-8 pages under one content hash and checks the assembled text. More than 32 KiB, missing or changed identity, incomplete reads and timeouts return no text. Nothing is sent, resumed, answered or copied automatically.

In **Request history**, **Read private reply** (`gentrix gents reply SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]`) checks which output Gents selected for that exact request. Only `selection: "terminal_message"` includes a message. This is the issuer’s visible assistant text, up to 32 KiB, not raw model output. Gentrix does not render links or return reasoning, tool records or provider errors. Partial and recovered messages are marked separately from the request lifecycle.

A pending request can have no output. A finished request can still be loading or have no selected message. Live text, intermediate publications and retained fragments do not count as final replies. Refresh and check the same request again; the reader does not wait for completion, send input or substitute a newer turn.

Open **Tool activity** or **Request usage** from **Request history**, an accepted question response, **Linked history** or a verified Session Map request. Saved references work even when the request has left the latest 64. Each button checks that physical document separately. It doesn’t open a message, mark an update read or replace a past check on the recovery card.

**Tool activity** (`gentrix gents tools SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]`) shows recorded tools for one request. Select a tool to inspect its document, status, lifecycle, mode, failure class and timestamps. No arguments, commands or output are fetched. A saved state is not a live process check or proof of success. An empty list means no records were observed. More than 64 records, duplicate documents or incomplete pages return no snapshot.

**Request usage** (`gentrix gents usage SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]`) shows the model, call attempts and reported counters for that request, not the entire session. It excludes work such as title generation on another request. Close and reopen for a new observation. More than 64 calls, duplicate call IDs or incomplete pages return no snapshot.

`observedTokens` is input plus output for the calls observed, and is unknown when there are no calls or counters are incomplete. Cache reads and writes are part of input; reasoning tokens are part of output. Do not add the provider total or sum overlapping limit windows. A missing counter is not zero, a backend is not an account, and tokens do not establish cost or who pays.

### Move pending Gents messages

Queue edits are **off by default**. To opt in, also set `GENTRIX_GENTS_QUEUE_EDITS=1` before starting `gentrix-node`. Use a writable window and an available agent. In **Pending queue**, select a message and **Move earlier…** or **Move later…**. Check the session, both original IDs, proposed order and operation ID before **Confirm move**. Cancel sends nothing. Gents replaces the affected physical requests with newly signed ones. This changes subsequent delivery order; it does not steer the active turn.

For scripts, take the complete JSON from `gentrix gents queue`, including `canReorder: true`. Use document IDs, not request IDs or positions:

```sh
gentrix gents queue-review "$queue" "$source" "$destination" --instance "$boot" "$keeper"
# Check order, save request.operation, then pass the returned request object and review string.
gentrix gents queue-move "$request" "$review" --instance "$boot" "$keeper"
```

For private input, pipe `{queue, source, destination}` to `gentrix gents queue-review --stdin --instance BOOT KEEPER`. After checking the order and saving the operation ID, pipe only the returned `request` object to `gentrix gents queue-move --stdin REVIEW --instance BOOT KEEPER`. Each input can be up to 1 MiB. The review digest is still a separate argument.

The source takes the destination’s position. Only the contiguous range between them is replaced. Every message in it must have the same compatible group. A change anywhere in the queue invalidates the review. The receipt lists the new physical IDs in order, not proof that the agent ran them.

If confirmation is lost, **do not repeat the move**. The window keeps the operation ID in **Operations** and checks once for a receipt matching the reviewed move. Inspect it again there or with `gentrix inspect OPERATION`. A signed command can still be applied after the issuer stops replying. An unresolved reservation stays pending; neither reopening the desk nor inspecting it dispatches another edit. Verify uncertain results at the issuer. Older Gentrix nodes that do not understand these journal entries will block storage; keep a compatible node available.

### Adopt an existing directory

**Files** opens a folder-first tree in the same inspector as **Changes**, including for projects without Git. Expand a folder with Right. Enter on a regular file opens its private, read-only text. **Hidden** includes dotfiles, never `.git`. This is a filesystem view, not a Git ignore filter. Links, other mounts and special files cannot be opened. The tree loads 128 rows per page, at most 2,048 rows per view and 8,192 directory entries per scan.

Private previews in Files, Working and Staged open as **Raw text**. **Markdown** and **JSON** use the same verified snapshot without another read. Each view keeps its own selection and scroll position. Copy gives displayed plain text, not the original bytes. Stored symbolic link targets are raw text only.

- **Markdown** omits images, disables links and does not render HTML. Switch back to Raw text to inspect link destinations.
- **JSON** indents one complete value and emphasizes keys. It keeps member order, duplicate keys, escapes and exact numbers. Invalid input or a layout exceeding 64 levels, 4,096 lines or 262,144 UTF-16 units returns to Raw text with a reason, never a partial result.

Use **Find…** or **Ctrl+F** in a private preview to search just the displayed text, not the path or the other format. Matching is literal and ignores case. Enter or F3 moves forward; add Shift to move backward. Escape closes Find and keeps the match selected. Switching formats clears the query.

**Preview selection** in Files opts into an inline private read of the selected file, then follows deliberate clicks and keyboard moves. It resets when the tree is rebuilt. A drag, a restored selection and a search result do not request a preview. **Keep** or double-click keeps a snapshot in its own window. Enter opens the full private reader instead.

In **Files**, **Keep snapshot** leaves a verified file open in its own read-only window while you work. It is not a live editor. A later version opens separately, even at the same path. **Kept** in the inspector raises an existing snapshot without rereading it. Up to four snapshots can stay open per desk window across project and space changes. Close a snapshot or its owning window to release it; it is not saved for restart.

**Check version** checks the original desk, saved root, path and file metadata without reading the file contents. The dated result does not refresh or replace the snapshot. For the same check, pass the file’s `key` on stdin to `gentrix files-check PROJECT_ID [--instance BOOT KEEPER]`. A successful result includes `matched: true` and the exact selection. This tests metadata, not a content hash or a guarantee against later changes.

**Compare with disk…** first checks metadata at the original path. It tells you whether the same file is there or a different file replaced it. Only **Read and compare** reads that version. If the file changes again, reopen the comparison. The unified and side-by-side views compare original bytes, not the formatted display or visible control codes. Neither side is written. A filesystem without file creation timestamps may support preview but not comparison.

For the CLI, keep the `files-read` result private. Pass its `selection` to `gentrix files-current PROJECT_ID` on stdin to check disk metadata. To compare, send `{"selection":{"kept":KEY,"original":OLD_IDENTITY,"digest":DIGEST,"current":CURRENT_KEY,"identity":CURRENT_IDENTITY},"content":ORIGINAL_TEXT}` to `gentrix files-diff PROJECT_ID [--ignore-space-change]`. Use the original `selection`, `identity`, `digest` and `content` from `files-read`, and `current` and `identity` from `files-current`. Both commands accept `--instance BOOT KEEPER`. Like Working comparisons, this requires local GNU diff for differing text and returns no partial patch past the limits.

**New file…** creates one private file in the selected folder, beside a selected file, or at **Project root** if nothing is selected. Enter one name and up to 65,536 bytes of UTF-8 text. **Review** checks the destination without writing. **Create file** never overwrites an existing name. If another writer takes it, change the name and review again. On success Files locates the created version, enabling **Hidden** for a dotfile. Read-only windows cannot create files.

**Keep draft**, Escape and closing the dialog keep unfinished work in **Drafts** in this window. Reopen it from Files or Changes. Outside the original project’s Files view you can read, copy or discard it, not create it. Returning requires a new review of the original folder. If the result was unknown, the draft keeps its operation ID and stays read-only. Up to four drafts can stay open; none are evicted to make room. Create or explicitly discard each before closing the window. Drafts are not written to disk or recovered after a crash.

Use a folder you own with owner read, write and search permissions and no group or other write permission. The filesystem must support unnamed temporary files and atomic linking. Gentrix creates with mode `0600` and does not fall back to a visible temporary file. No links, cross-mount paths or `.git` components. File names must fit 255 UTF-8 bytes, without slash, control or direction characters. Text cannot contain NUL.

For the CLI, send `{"folder":null,"name":"notes.txt","text":"first line\n"}` on stdin to `gentrix files-create-review PROJECT_ID --instance BOOT KEEPER`. Replace `null` with a folder’s Files `key` for a subdirectory. Send the same draft to `gentrix files-create PROJECT_ID OPERATION REVIEW --instance BOOT KEEPER` using the returned operation and review. Keep the ID. Older nodes that cannot read these operations will block private storage.

If the result is unknown **do not submit again**. Choose **Check receipt** in the retained draft, or pass the same draft on stdin to `gentrix files-create-inspect PROJECT_ID OPERATION REVIEW --instance BOOT KEEPER`. This compares the receipt with the exact draft locally and sends only an inspection request. A match proves creation, not that the file still exists or has the same contents. The draft stays read-only until discarded. **Operations** or `gentrix inspect OPERATION` can show a recorded version without the draft. Neither the file name nor the text is in the receipt.

**Find file…** (**/** or **Ctrl+F** in the tree) looks beyond expanded folders. Type part of a relative path, press Enter to search, then Enter on a result to reveal that exact version in the tree. Changing the query or selection while holding Enter or the button cancels that action. Escape cancels without changing the tree. Search ignores case and uses the current **Hidden** setting. It reads names and metadata, not contents. To read text, press Enter again in Files.

**Up** (**Alt+Up**) selects the parent. Choose any ancestor from the path dropdown, or **Project root** to clear the selection and return to the top. **Copy path** offers the local host path and the path relative to the saved project. These are plain text, not shell commands or mentions. Names with invalid UTF-8, control characters or formatting marks cannot be copied as paths. Copying does not open the file or check that it still exists.

For the same lookup send `{"query":"notes/first","hidden":false}` on stdin to `gentrix files-find PROJECT_ID [--instance BOOT KEEPER]`. Use 1–256 characters. Each match has a display path and a `key` usable with `files-read`. The scan stops at 32 matches plus one check for more, 512 folders, 32,768 entries overall or an oversized directory (`limited`). Inaccessible or overly deep entries (over 16 path components) count toward `skipped`. Neither partial result proves a name is absent.

Reopening or refreshing Files rechecks the root, expanded folders, selected revision and scroll position without reopening file contents. Replaced directories stay collapsed. Each window remembers up to 32 local project trees, restoring up to 32 pages per tree. Changing **Hidden** starts a fresh tree for just that project.

Send `{}` on stdin to `gentrix files PROJECT_ID [--instance BOOT KEEPER]` for the root. For a child directory send `{"folder":KEY}` using the entry’s `key` object. Use `"hidden":true` for dotfiles. Continue with the same folder, visibility, returned `revision` and next `offset` (in steps of 128). If the listing changed, start again. Send a file’s `key` directly to `gentrix files-read PROJECT_ID [--instance BOOT KEEPER]` for up to 64 KiB of UTF-8 text. Neither command runs Git or a project tool.

**Changes** in the workspace header or **Search → Actions** opens a resizable side panel. It follows the active pane’s saved project across tabs, splits and Back, not the title or current shell directory. Switch between **Working** and **Staged**. Use **Refresh** after an edit or branch change. Closing discards the panel’s snapshots; no shell or Git write is requested.

**Files** and **Changes** remember separate widths in this window. Drag the divider or focus it and use Left/Right to move it in that direction, including in right-to-left layouts. Double-click resets only the visible panel. Escape during a drag restores the previous width without closing the panel. Otherwise Escape clears a Changes filter or returns to the control you came from.

When space is tight, the divider’s tooltip and screen reader description give the visible width. The slider value is the preferred width, restored when you widen the window. Drag inward or use an arrow to narrow the panel from its visible edge. Pressing another mouse button or losing the drag cancels the change. This also applies to workspace navigation. If both panels won’t fit beside the terminal, Files or Changes opens over it as a sheet rather than squeezing the navigation buttons.

In narrow windows the inspector opens over the workspace instead of squeezing the terminal. Returning focus to the terminal puts the sheet away without closing the tree. Choose **Files** or **Changes** again to bring it back. Widening the window restores the side panel at its preferred width without moving focus. **Close** or Escape dismisses it in both layouts.

Press `/` from either change list to filter the completed snapshot. Each word must match a displayed path, previous name or state, ignoring case. The filter reads no file contents. `F3` and `Shift+F3` cycle through matches; Down enters the list. Escape clears a search before closing. The inspector remembers filters separately for each local project and view in this window, not in the profile.

**Hide tests** and **Hide generated** use path names only, not file contents or Git attributes. Tests include `test/`, `tests/`, `__tests__/`, `test_*`, `*.test.*`, `*_test.*` and `*.spec.*`. Generated includes `generated/`, `__generated__/`, `*.generated.*`, `*.min.js` and `*.min.css`. Matching ignores case. Neither switch hides conflicts or a rename across categories. **Show N** reveals the hidden matches without clearing your search. The totals above the list always include hidden changes.

**Tree** groups the same changes by folder. Counts show matching files over total files, not subfolders. A deleted file and a replacement folder with the same name are separate. A folder is not a file selection: private reads, comparisons and reveal require a file row. Search temporarily opens matching branches; clearing it restores your folds. Switch back to the list without changing the selected file or conflict side.

Returning to Changes rechecks the checkout and restores the selected row, scroll position and staged comparison choices when the same revision is available. If the selected version or index changed, select a row again. Neither a similar path nor the first remaining change is chosen for you. The last 64 project and view positions stay in this window only.

**Pin** keeps Files and Changes on the verified local project, even when you switch spaces or close and reopen the inspector in this window. Check the pinned machine, source space and root above the list. If the desk or root becomes unavailable, the inspector does not substitute another project. Uncheck **Pin** to follow the active pane again. A pin selects a root, not a frozen file version, branch or terminal input grant.

Each window remembers which panel each space showed, including when you closed both. Switching spaces or using Back restores that choice without moving focus into the panel. A visible pin carries into a space with no prior panel choice. It never overrides an explicit close.

**Reveal in Files** on a Changes row expands the path without reading text. A working revision must still match. A staged entry locates the current path, not necessarily the same contents. Missing files are not replaced by a similar name. Hidden paths explicitly turn on **Hidden**. To locate a directory page from the CLI, pass `around` with a single entry’s `name.bytes` instead of a revision and offset. The result includes the page’s actual offset.

**Projects → Add project** previews a local directory and its resolved path. Saving registers that root in the private catalog. It does not run setup, inspect repository contents, open a terminal or change the current space. Identical folder names can coexist at different roots. A second path to the same directory does not create another project.

Select a saved root and choose **Organize…** to pin it to the top, add an alias, describe a goal or tag it. Filter Projects by those words, including for roots with no open panes. These details follow the project ID through path repairs. They stay on this device, outside the portable profile, and never change the folder, a shell destination or a task name. **Clear fields → Save details** removes them. If another window has saved first, copy any edits you want to keep, cancel and refresh before trying again. Unavailable details do not block ordinary project use.

Choose an **Icon** and color to distinguish similar names. Filter by the words, for example `amber diamond`. The pane preview also spells out the icon. Choose **None** to remove it. For `project-organize` include `"mark":{"icon":"diamond","color":"amber"}` in `details`. Icons: `circle`, `square`, `diamond`, `triangle`, `hexagon`. Colors: `blue`, `teal`, `green`, `amber`, `coral`, `rose`, `violet`, `slate`. No image file or URL is read.

Enter a **Group** such as `Studio/Review` to nest projects. Each root belongs to at most one group. These names aren’t directories. **Choose groups…** can check a whole branch or individual roots. Applied filters remember the checked project IDs, not the group name. Select a heading and choose **Edit group…** to review a rename, move, merge or removal. This review includes every descendant, even hidden or unchecked projects. Clear the destination to ungroup them without removing any projects. **Undo group** reverses the last batch before another personal edit.

Use `details.group` in `project-organize` (omit or clear it for no group). Up to six names separated by `/`, each 1–32 UTF-8 bytes, no surrounding spaces, `.` or `..`. To change only membership across roots, use `gentrix project-group REVISION --instance BOOT KEEPER` with `{"changes":[{"project":"PROJECT_ID","root":"/home/me/work","group":"Studio/Review"}]}` on stdin. A group exists only while it has members. As with visibility, undo uses the returned revision and `undo` object.

**Visibility…** lists all saved roots, even outside the filter. Check the IDs and paths, then choose **Hide**, **Archive** or **Restore**. These are personal Projects filters, not task lifecycle actions. Neither hide nor archive stops or settles work, deletes anything, or removes questions. **Usual** includes the current project and shows how many others are put away. Typing a search, selecting groups explicitly or using **Needs you** includes put-away matches. **Hidden** and **Archived** each restrict the list to that category even when searching. **Any visibility** includes both. Scope and text filters still apply. **Undo visibility** reverses the latest batch while the dialog is open, provided no newer edit or path change intervened.

For the same operation, pass `gentrix project-visibility REVISION --instance BOOT KEEPER` JSON on stdin: `{"changes":[{"project":"PROJECT_ID","root":"/home/me/work","visibility":"archived"}]}`. Use the revision from `projects --personal` (`none` for null). The optional `organization.visibility` map contains only `hidden` and `archived` entries; use `shown` to restore. One unknown ID, repeated project, stale path or stale revision refuses the entire batch. To undo a change, send the returned `undo` object to the same command with the returned revision.

**Order…** shows all roots, including those outside the filter. Drag a row onto its new position, use **Move up** or **Move down**, or press Ctrl+Up/Down. Pinned roots stay above unpinned roots. **Catalog order** previews the default within each group. Choose **Save order** to apply. New roots follow the saved rows. **Undo order** and **Undo visibility** share one step; a later edit supersedes it.

Use `gentrix project-order REVISION --instance BOOT KEEPER` with `{"roots":[{"project":"PROJECT_ID","root":"/home/me/work"}],"reset":false}` on stdin. Include every saved ID and its exact root once in the desired order. To reset, use `reset:true` and the `catalogOrder` sequence from `projects --personal`. A changed catalog requires a new review. The returned `undo` object, when present, is input to the same command with the returned revision.

**Work board…** shows one card per saved project, including roots with no open terminal. Add a delivery column, select a card, check its root and ID, choose **Move to** and press **Move card**. Rename, reorder or remove empty columns. **Unassigned** is always available. The board starts with the Projects filter. **Include projects outside current filter** also reveals hidden and archived roots; counts show visible/total. Review all changes, including filtered cards, before **Save board**. **Undo board** restores the previous columns and membership. The Projects search also matches delivery names. These are local labels: even a column called Delivered cannot answer a question, stop work or update an external tracker.

For `gentrix project-board REVISION --instance BOOT KEEPER`, send `{"roots":[{"project":"PROJECT_ID","root":"/home/me/work"}],"columns":[{"name":"Review","projects":["PROJECT_ID"]}]}` on stdin. Include every current root once, then the complete ordered board. A project may appear in at most one column; omit its ID from the columns to unassign it. Use up to 12 distinct names of at most 48 UTF-8 bytes each. Read `organization.columns` (absent means no custom columns) and the revision from `projects --personal`. Submit the returned `undo` with the new revision to reverse a change.

With a running desk, `gentrix projects --personal` returns the catalog in pinned order and `organization` (null if unavailable). Its `v1` entries are keyed by project ID. Use `gentrix project-organize PROJECT REVISION --instance BOOT KEEPER` with the returned device revision (`none` only when null). Send JSON on stdin, for example `{"root":"/home/me/work","details":{"alias":"Compiler","pinned":true,"goal":"Ship parser","tags":["review"]}}`. Use the exact saved root. Text is single-line UTF-8: alias up to 80 bytes, goal 256, up to eight distinct tags of 32 bytes each without commas. Use empty strings, an empty tag list and `false` to clear. Ordinary `gentrix projects` keeps the original names and order.

In **Import workspace…**, **Find checkouts…**, **Worktrees…** and **Previous copies…**, press Ctrl+F to filter the displayed columns without rescanning. Down enters the results; Up from the first match returns to the filter. A screen reader gets the filtered position and the other visible columns with the first cell, so equal workspace names can be distinguished by path. Hiding the selection clears it and its review. If you scroll the choice out of view, the first action shows it again. Check the row and repeat to proceed.

For a local `.code-workspace` file, choose **Import workspace… → Preview file**. Relative paths start in the file’s resolved directory. Check the original path, the actual folder and any **external** label. A workspace name is only a hint. Links to one directory count once. On a duplicate, **Show row** or Enter selects its first entry, clearing the filter only if it hides that entry. Press Enter again to review. For a missing folder, enter its current absolute path to review that directory instead. Gentrix does not rewrite the file or remember replacement rules.

Choose **Review as project…** and then **Save project** for each folder you want. To resume partway through, preview the file again and choose **All states → New**. This shows only new folders, even if a saved folder has “new” in its name. **Missing** lists paths you can locate separately. Counts in the menu are source rows before text filtering, not distinct projects: several saved rows can point to one project. Text search narrows the chosen state.

Preview reads only the selected regular file (up to 256 KiB, 128 folders, UTF-8 JSON with comments and trailing commas) and directory metadata. Remote workspaces are refused. The **State** column explains skipped entries such as URIs, variable expansion and invalid paths. Filter by that reason to find them. Unsupported rows omit the name and path, even if a URI entry also supplies a local path. Tasks, launch instructions, extensions and settings are ignored.

With a running desk use `gentrix project-import FILE`, then `gentrix project-import FILE --review ROW PIN` with the one-based row and pin from that preview. For a missing entry append `--locate /absolute/directory`. Both commands accept `--instance BOOT KEEPER`. Use the returned `source` and `review` with `project-add`. Saving checks the reviewed directory again; it no longer depends on the workspace file.

To look for existing checkouts, enter their parent directory and choose **Find checkouts…**. This checks visible direct children for a `.git` file or directory without opening file contents or running Git. A marker does not prove a working repository. Hidden entries, links, other mounts and unsupported names are skipped. Over 8,192 entries or 64 candidates, no partial list is shown. Choose a narrower directory or enter a project path directly.

Select a candidate and choose **Review as project…**. The original folder, marker and catalog membership are checked again. **Save project** records only the reviewed directory, not a Git registration or commit. For the same checks with a running desk use `gentrix project-discover PATH`, then `gentrix project-discover PATH --review NAME PIN` using that row’s exact name and pin. Both accept `--instance BOOT KEEPER`. Use the resulting `source` and `review` with `project-add`, not the discovery pin.

Use `gentrix project-review PATH`, then `gentrix project-add PATH REVIEW` with the exact `review` value. `gentrix projects` lists saved IDs, full paths and availability. **Open shell** or `gentrix project-open PROJECT SPACE` is a separate launch. It checks the saved directory identity and opens the shell there, not at a replacement directory or at home. A missing root stays listed. Directory adoption requires a filesystem that reports creation time.

**Projects → Add project → Clone locally…** makes an independent checkout from a saved local project. Choose a named branch with a commit and an unused absolute destination outside saved roots. Its existing parent must be yours, writable, not a symlink and not writable by others. Check the branch, exact commit, destination and private staging path before starting. Send the copy to the background to keep typing, then reopen **Clone locally…** in this window to check the result. **Review as project…** and **Save project** are separate. Nothing opens a terminal or runs setup.

The copy contains the files and history reachable from that commit, including any secrets committed in the past. It excludes staged, unstaged and untracked edits, other branch and tag refs, remotes, hooks, logins and project settings outside Git. Submodules and LFS objects aren’t fetched. There is no link back to the source or network request. This is not a backup of your working directory. A detached or unborn branch and a source missing required history can’t be copied this way.

After closing the window or restarting, open **Projects → Add project → Previous copies…**. Pick an operation and enter its original absolute destination. **Check folder** verifies the directory, Git metadata directory, branch and commit, not uncommitted edits. A copy can match even if the publisher stopped before confirming success. Its receipt stays **unknown**. You can review and save the verified directory without repeating the copy. An older or interrupted operation without a recorded directory cannot be checked this way.

Offline, `gentrix project-clone receipts` lists operation IDs, times when available and outcomes without paths or branch names. Use `gentrix project-clone verify OPERATION /absolute/destination` to check a specific checkout without starting services. Add `--instance BOOT KEEPER` to check the current project catalog and get a directory review. An existing match has an `existing` project ID. A missing receipt is not proof the operation never ran.

On Linux x86-64 this uses the installed Git with a 60-second transfer limit, a 256 MiB packed input limit and at most 100,000 checkout entries, 128 path components and 256 MiB of file contents before line-ending conversion. Large objects and files requiring encoding or ident expansion can be refused. The final name is never replaced. A failed or interrupted copy can leave a private `.gentrix-clone-…` directory. Check both locations before any cleanup; don’t treat partial data as a finished checkout.

With a running desk, use `gentrix project-clone review PROJECT /absolute/new-folder --instance BOOT KEEPER`. Keep the returned JSON private. Pass the exact `request` object on stdin to `gentrix project-clone apply REVIEW --instance BOOT KEEPER`, using the returned `review`. If the reply is lost, use `inspect` instead of `apply` with the same arguments and input. The last 64 device-local receipts distinguish published, failed and uncertain work. **Unknown** is not permission to retry. **Changed** means the copy no longer verifies. Only a published, still matching, unregistered directory offers a `projectReview` for `project-add`.

If you moved a folder, select its **missing** or **changed** entry in **Projects → Repair path…**. Enter the new path to the original directory, choose **Review**, check both paths and select **Update path**. Gentrix checks device, inode and creation time. A copy, a symlink to the new path or another saved project’s path cannot replace the original. If the old path has been reused, the replacement is left alone.

If a save or path update loses its reply, Projects reads the original journal entry once. A matching receipt confirms the change and refreshes the catalog. If the result is still unknown, do not repeat it. Open **Operations** in the same window, select the recent **Save project** or **Repair project path** request and choose **Read journal**. A recorded change identifies the project without listing private paths. Check **Projects** for its current location. Keep the operation ID for use in another window.

The project ID stays the same. Future project shells use the updated path in every local window. Repair does not move files, run setup, restart processes or change terminal control. Refresh other windows before using the new location. Recheck route matches and create a new draft at the new path rather than redirecting a kept draft.

With a running desk, use `gentrix project-repair review PROJECT PATH --instance BOOT KEEPER`. Check `request.project.root` and `request.root`, then pass the exact `request` object on stdin to `gentrix project-repair apply REVIEW --instance BOOT KEEPER` using the returned `review` value. If the reply is lost, use `gentrix inspect OPERATION` with `request.operation`. A receipt records that update, not the current location; check `gentrix projects` before taking another action.

Select an available root and choose **Inspect checkout…** (`gentrix checkout PROJECT_ID [--instance BOOT KEEPER]`) to read the branch or detached HEAD, base commit and Git directories. A new branch with no commit is marked unborn. Linked worktrees have separate metadata but share a repository. This reads only the selected root, never a parent checkout. It does not check for edits, run setup, fetch missing objects or create a worktree. Listing and saving projects do not run Git.

Inspection uses `/usr/bin/git` (2.46 or newer) and `/usr/bin/timeout`. Use a main checkout or a registered linked worktree with owner-controlled Git directories. A symlinked `.git`, unsupported separate Git directory, missing object or inconsistent registration cannot be used as a verified base.

**Working files…** inside **Inspect checkout…** shows unstaged changes, unresolved conflicts and untracked paths reported by Git. `gentrix working PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]` uses the `pin` from `gentrix checkout`. The first Git status letter is the index, the second is the working file; `??` means untracked. Names are escaped for display, with exact bytes in Base64. This is not a file snapshot. The check omits staged-only paths, ignored files and edits inside submodules. It does not infer that work is safe to discard.

Working status runs only on Linux x86-64 with the process guard available. Git runs without system or global configuration, optional index writes, helper processes or networking. Its ignore rules can differ from a configured shell. A Git warning, a required external filter, a changing index, over 256 status records or more than 256 KiB of status output prevents a partial answer. No automatic retry or less restricted read is attempted.

Select **Read private text…** for the working file, not the stored Git object. For `gentrix working-read PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]` send `{"path":"…","version":"…"}` on stdin using `path.bytes` and the non-null `version` from the same row. The reader checks the index, status and file identity again, including size and change times. This version is a metadata fingerprint, not a content hash. Only single-link regular files under the saved root on the same mount qualify. It never follows symlinks. Binary, non-UTF-8 and over-64 KiB files return no text. Reopen Working files to see newer revisions.

**Compare to index…** shows the exact index object against raw working bytes. The result can differ from Git’s normalized text. F3 and Shift+F3 move between hunks. Untracked files and deletions have an absent side. Unmerged files have no single index version; use **Staged changes…** for conflict pairs. `gentrix working-diff PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]` takes the same JSON as `working-read`; for a deletion use `deletion` as the `version`. Two-sided text comparisons use GNU `/usr/bin/diff` on anonymous memory files, without creating Git objects or named temporary files. Each side is limited to 64 KiB and the diff to 8,192 lines.

Private comparisons show added and removed line counts for the selected pair. Choose an old/new line range to jump directly to a hunk. **Side by side** aligns those same hunks without reopening the file or reading Git again. Blank rows fill gaps. The two sides scroll vertically together and horizontally independently. Hunk navigation preserves horizontal position. Switch back to **Unified** to see the original ordering.

**Fold hunk** (**Ctrl+.**) keeps the selected range in both layouts but removes its body from the displayed and copyable text. Counts still describe the entire comparison. F3 and Shift+F3 visit folded ranges without expanding them. **Expand all** clears the folds for this pair and spacing rule. The inspector remembers up to 16 folded comparisons per project and view in this window, without saving patch text. A checkout dialog keeps its own folds only until its change list closes.

**Ignore spacing changes** compares both full versions again, ignoring trailing whitespace and changes to the width of whitespace runs. It does not remove every space. A filtered comparison with no hunks is not byte equality. Switch the option off to recheck the exact pair. If the file, index or checkout changed, reopen the comparison instead. For `working-diff` and `staged-diff`, append `--ignore-space-change` before `--instance`. The response reports `spacing` (`exact` or `ignore_changes`); `same_ignoring_spacing` means the rule suppressed all differences. Additions and deletions still show the entire file.

Choose **Staged changes…** inside **Inspect checkout…** to compare the index against that base. Select a path for object IDs and modes, or the three numbered stages of a conflict. Missing stages are marked absent. Only identical-content renames are paired. Submodule entries show commit pointers, not changes inside the submodule. **An empty list does not mean a clean worktree.** Unstaged, untracked and intent-to-add files are outside this comparison.

Use `gentrix staged PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]` with `pin` from `gentrix checkout`. Each path has an escaped `display` and Base64 `bytes`. No patch or file contents are returned. A locked, changed or unavailable index, more than 256 changes, an index over 64 MiB or a Git response over 256 KiB yields no partial result. Reinspect the checkout if its base changed.

To inspect one stored version, select a path, choose **Staged**, **Base** or a conflict stage, then **Read private text…**. This is the Git object, not the current file. A symbolic link shows its stored target text; no link or submodule is followed. Binary, non-UTF-8 and over-64-KiB objects show size and reason only. A changed index requires a fresh comparison, even if the selected path still exists.

For `gentrix staged-read PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]`, pipe a JSON object on stdin (8 KiB maximum). Supply `index` from the comparison, `path` from the row’s `path.bytes` even for a rename, `side` (`base`, `staged`, `stage1`, `stage2` or `stage3`), and the corresponding `oid`. Output can contain private text.

**Compare privately…** opens a unified diff for one staged path or a pair of conflict stages. Minus is the first version, plus the second. Use **F3** and **Shift+F3** for the next and previous hunk. Absent sides, empty files and unchanged objects are distinguished. A mode change or exact rename can have no text changes.

For `gentrix staged-diff PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]`, pipe `index`, `path` and `comparison` as JSON on stdin (8 KiB maximum). Use `base_staged` for resolved paths or `ours_theirs`, `base_ours` or `base_theirs` for conflicts. This private read uses the same limits per version as **Read private text…**. A diff over 8,192 lines or a Git response over 256 KiB returns no partial patch.

**Projects → Worktrees…** lists up to 64 existing Git registrations, including missing directories. Git’s **Locked** protects registration, not file contents. **Prunable** is a report, not an action. Select an available unsaved worktree and choose **Review as project…**. Review rechecks the directory, registration, branch and base. **Save project** records only the reviewed directory. It never pins a commit, launches a shell or changes Git. Open the saved project separately to work there.

For the same review, use `gentrix worktrees PROJECT_ID`, then `gentrix worktree-review PROJECT_ID PIN` with that row’s `pin`. Both accept `--instance BOOT KEEPER`. Use the returned `source` and `review` with `project-add`. On a stale review, list again and choose the intended registration. Unsupported path bytes are escaped and cannot be adopted from this list. Git output over 256 KiB or more than 64 registrations returns no partial list.

Moving a project tab keeps its binding. New splits in that tab start at the verified project root, not the shell’s current subdirectory. A different `--cwd` is refused. Ordinary tabs remain independent of the project list.

**Projects** also shows original panes across local spaces. It opens on the current project or **No project**, not on a matching folder name. Use **All projects** to compare groups. Filter by folder, host, space, purpose, pane alias, fixed tab name, layout state or ID. Counts reflect matching original tabs and panes, not agents or pending requests. This is a snapshot; use **Refresh** for a fresh one.

Choose **Choose groups…** to combine saved projects and **No project**. Check the roots and IDs, press Space to toggle a group, then choose **Filter originals**. Search, checked branches and **Needs you** narrow that set, even to zero results. **Refresh** and returning to a visit keep the chosen IDs. This filter selects no shell destination. Select a single root to leave the set, or choose **All projects** to clear it.

Paste a full ID or use `task:`, `pane:`, `run:`, `tab:`, `space:` or `project:` with an ID prefix. Use `name:` to search text that looks like an address. If several visible panes share the address or the same private name, choose a pane before **Go to original**. An ID search doesn’t need a branch check, even if you previously checked branches.

**Check branches** adds the last checked local branch to the filter and list. It checks **all saved roots**, including hidden projects and those without a pane. Try a branch fragment and a space name together. This reads local HEAD metadata without running Git, changing branches or selecting a newly visible match. **Refresh** clears those names. With a running desk use `gentrix projects --branches [--instance BOOT KEEPER]`. The result distinguishes named, detached, plain, unavailable and unchecked roots. No new checks start after three seconds.

**Check tools** samples local foreground executable names for original panes, including hidden and parked work. Combine a tool and space name in the filter. Background processes, command arguments, titles and terminal text are not tool matches. A name is not proof of agent identity. Refresh clears the sample. Returning to a word-filtered visit with a foreground observation requires a fresh check; even a new process with the same name needs a new selection.

**Check questions** asks local Gents for open questions and checks their saved task links across all projects. **Needs you** narrows the current results to panes linked to an active question. Two panes can point to the same question: the total counts it once. Moved tasks appear in their current location; parked tabs stay parked. A link is a return point, not proof the shell runs an agent. Questions without a current pane still appear in **Question Inbox**. No question text opens and nothing is marked read or answered.

Counts reflect the check time and exclude local snoozes. Check again after a snooze expires. **Refresh** clears the check. Returning to a filtered visit requires **Check questions** again before the old result can be selected. If a check fails, counts are unknown, not zero. Clear **Needs you** to see unfiltered panes.

Choose **Matching questions…** beside the total to review the distinct questions across the filtered Projects results. No pane selection is required. A question linked to several matching panes appears once. For just one pane, select it and choose **Linked questions…**, including on a parked tab.

**Refresh** in either Inbox checks only the counted revisions. Already closed or changed revisions drop out. Choose **Read private question** separately to see its text. Escape returns to the Projects selection. To include new requests, use **Check questions** again.

**Check links** looks up saved Gents session references for the original panes without contacting Gents. **Gather** appears only when a matching pane has a link. It compares the distinct sessions across the filtered results, not just the highlighted pane. Select a session to see its full identity and all matching paths at open, including parked tabs. Neither the link nor the agent’s readiness proves that the terminal is running an agent.

From **Agents**, press Space or right-click a pin and choose **Gather visible pins…** to compare the pins shown in this window instead. **Search → Actions → Gather pinned sessions** includes all this window’s pins, even those hidden by the rail filter. Gather checks the local Gents session list. **Not listed** means the exact identity wasn’t returned; **Unknown** means the check failed. A newer session of the same name cannot fill that row.

**Gather all sessions…** in Work or a scoped Gather opens a separate comparison across projects and unpinned sessions. It uses the first successful listing from local Gents, even when that listing is empty. Refresh checks those exact identities only. To include new arrivals, release and reopen the comparison. A failed listing is not an empty list. Your earlier filters and checked rows stay in place.

In that comparison, **Check questions** samples active questions once. It doesn’t start notification delivery. **Needs you** excludes snoozed questions. Counts outside the listing are shown separately. If the check fails or the Gents identity changes, counts become unknown and an active **Needs you** filter stays narrow. Retry the check or clear the filter to see all listed sessions.

**Preview original…** checks the current location of a linked task. Choose a path first when several panes refer to the same session. A pin offers **Saved tasks…** instead, even when Gents is offline. Escape returns to the comparison. **Jump** leaves it for the exact original; Back returns to the starting pane. There’s no automatic recovery of a parked tab.

In Gather, press Space on rows to choose a set, then use **Chosen only**. If you checked questions, **Needs you** filters by that sample. **Matching questions…** rechecks only the distinct revisions counted for the visible sessions, not just the highlighted row. Escape returns to the comparison. F5 in Gather refreshes session metadata, not the original links or question counts.

**Release** or Escape returns to the previous view. No terminal output, draft, message or question text opens. Nothing is started, marked read, answered or resized.

**Focus**, beside Projects, keeps read-only Gents links in this window. Check rows in Gather and choose **Add to Focus**. Only visible checked rows count. Adding a session twice keeps its existing view and reading position. From a pin’s menu, **Add to Focus** opens the desk directly. A link is independent of its pin. Neither path attaches a terminal or takes editing or resize control.

**Home link…** checks the local history reference saved for the pane you left when entering Focus. It never guesses from the terminal title. In **Linked history**, choose **Add to Focus** to keep that session and its recorded task path, even offline. This also works from Activity or a recovery card. The path is where the reference was saved, not necessarily where the task is now. **Preview original…** checks the destination before you jump. An existing reader keeps its original paths and selection.

No pins yet? In Focus choose **Sessions…** to open Work, then **Read sessions**. Select a row, **Inspect exact session**, then **Add to Focus**. Close Work to see the link. From a link, **Inspect…** checks that same identity again. If the runtime changed, Work keeps the original identifiers visible and won’t open another session of the same name.

In **Agents**, use the arrows to reach a pin and press **Shift+F** to add it. In Focus, hovering a pin also shows **Add** or **Kept**. Click **Add** or press **Shift+F** from the pin list while pointing at that row. If a touchscreen is connected when you enter Focus, those buttons stay beside the visible pins. Tap **Add** to keep that session without opening it. A terminal or text field keeps its own keystrokes. Enter still inspects the session.

You can also drag a pin from **Agents** into an empty Focus desk or onto the highlighted edge of a link. Dragging an already linked pin moves the existing view. A drop in the middle does nothing. Escape cancels.

With two or more links, drag a Focus grip onto an edge to place the link there, or onto the middle to swap. Escape cancels. Click the grip or press Enter on it to choose a target and side, rotate a pair, resize it or balance all pairs. Hover or use the arrow keys to preview the layout: **A** is the selected link, **B** the target. **Resize pair…** or a divider’s **Set divider share…** previews the physical left or top share (10–90%) after minimum sizes. Select another divider by its path to adjust a larger group. Nothing moves until **Apply share**. On a divider, use arrows to resize, Shift for fine steps or Enter to center. Only this window’s Focus layout changes. The original tabs and terminal sizes stay put.

Gather’s **Focus** column shows which sessions this window already keeps, even if Gents is offline. In Focus, **Refresh** checks session metadata. **Gather…** compares the links. For links added from Projects, choose an original on the link and use **Preview original…** to check its current location. Only **Jump** leaves Focus. **Saved tasks…** checks the local journal, including for pins without an original path.

**Back**, **Forward** and **Last task** return to the task, not a read-only overlay. Reopen Focus to recover that visit’s selected originals, text selections and reading positions. The current layout and link list stay yours. Removing and adding a link again starts a new reader, even for the same session.

Use **F6** to explore tabs without leaving Focus. Press **Esc** or **F6** on the strip to return to the same reader, or **Enter** to open the chosen tab. In a narrow window the Focus controls wrap into two rows. Returning to Focus puts the Files or Changes sheet away.

From the reader, press **Esc** or choose **Exit Focus** to return home without discarding the links. Removing the last link or confirming **Clear…** also returns home. Neither ends a session. Closing the window forgets the links.

For scripts, `gentrix gents linked-sessions --layout REV --instance BOOT KEEPER` returns each saved `scope` and its `tasks` in the current layout. This local check includes parked and ended tabs but not removed panes or earlier keepers. A stale layout or incomplete walk gives no partial list. The result contains private session identities, not prompts or request IDs.

For scripts use `gentrix gents inbox --tasks --layout REV --instance BOOT KEEPER` with the revision and owner from `gentrix tabs`. Each `active` entry has a private revision fingerprint (`key`) and the current `tasks` linked to that question, possibly none. `snoozed` counts open questions hidden locally. This requires Inbox, origin and tab inspection support. No new origin reads start after three seconds. An incomplete check or changed layout produces no counts.

To recheck just those revisions, pass a JSON array of 1–64 distinct keys on stdin to `gentrix gents inbox --selected --instance BOOT KEEPER`. The result contains only currently open matches in Inbox order, not key order. This checks issuer state, not whether a task is still present or a question is now snoozed.

Use **Refresh** or `F5` in the project and pane lists or filter. You can keep reading and filtering while the two lists update. If the selected pane moved, disappeared or its tab changed, choose a row again. A failed refresh leaves the previous pane list available for reading, not for jumping or launching.

The project and pane lists scroll independently. If the selected row is out of view, the first action shows it. Check the project ID and root before opening a shell, or the exact pane before jumping, then repeat the action. Scrolling away and back during a press cancels it. Showing the pane this way preserves your earlier reading position for **Back**.

Press `/` to filter, Down or Enter to focus the pane list, then release Enter on the selected pane to **Go to original**. Changing the selection or filter during the press cancels the jump. The map highlights the selected split. Escape clears the filter before closing. A jump rechecks the placement without starting a shell or taking input; **Back** returns to the previous pane. A parked tab must be recovered separately. **Open shell** remains a separate action on an available registered root.

After **Go to original**, reopen **Projects** on that visit, including after **Back** or **Forward**. The window remembers the filter, text selection, group and reading positions in both lists. It won’t select a different pane if the placement or root changed. A filtered visit with a checked branch needs **Check branches** again before restoring its match. Cancelling a preview doesn’t change the return point.

### Start a new tab or split in a working directory

**New tab → Terminal → Choose folder…** or **Search → Actions → New tab in folder** offers the current pane’s directory or a directory you choose. **Review folder** shows the resolved path, host shell and destination space. **Open new tab** starts a separate, unbound shell. It does not adopt a project, replay terminal input or run project setup. The shell’s own startup files still apply.

For **Split**, select a side or **Window**, then **Open here… → Terminal → Choose folder…**. **Use here** updates the preview only. **Review folder…** lets you check the anchor’s current directory or choose a different one. **Open new pane** starts the shell beside that exact anchor. Project tabs use their verified project root instead. **Open host shell** on an ordinary, unbound tab defaults to Home.

**Settings → Workspace → Starting folder** sets the initial choice for **Choose folder** on this device: the focused pane’s original process, Home, or a fixed local folder. Review, then **Save on device**. This is independent of the profile draft and is never included in profile exports. A fixed folder is checked again before launching. If it moved, was replaced or its alias now leads elsewhere, choose a folder or review the setting again. An empty space has no focused pane; enter a folder instead. Explicit paths, **Plain shell at Home**, project roots and automatic startup are unaffected.

`gentrix starting-folder` returns the private choice and revision without starting services. Use `gentrix starting-folder review REV fixed /absolute/path`, then `gentrix starting-folder save REV fixed /absolute/path --review TOKEN`. Substitute `home` or `pane` for `fixed /absolute/path` to stop storing a fixed folder. Use `none` for the first revision. For Home or a fixed folder, use `--preferred REV` with the **saved** revision in both `directory-review` and `allocate`. For the focused pane use its exact `--from` address. A preference review never authorizes a launch.

**Original process** uses the folder of the program that started the pane. A foreground tool can change folders without moving its parent shell. **Review folder** shows both local paths when Gentrix can verify them. Select **Foreground tool** and review again to use that folder instead. In a pipeline this means the separate foreground process group leader, not an arbitrary child. If that leader is gone or cannot be verified, choose another source. The selection is checked again on confirmation. A changed folder never falls back to Home. Terminal titles, escape sequences and remote URIs are not folder evidence.

Folder and new-space reviews identify the Host program and its source. Gentrix requests no login flag or extra arguments. Only an **unset** `SHELL` selects `/bin/sh`. An empty, relative or non-UTF-8 override never selects a substitute. An explicit command after `--` keeps its own program and arguments. The check tests whether the file is executable, not whether an interpreter or startup script will succeed. No program runs during review.

Shell reviews show programs and folders in double quotes. A line break appears as `\n`, a literal backslash as `\\` and a direction override such as U+202E as `\u202e`. This is display notation, not a shell command. The launch uses the actual filename.

For `directory-review`, check `shell.status` and use only a non-null `review`. An invalid or unavailable shell still allows inspection of matching live panes. For `space-plan`, a failed shell check offers an empty space instead; review that choice before creating it. A changed choice invalidates the previous token.

Confirmation rechecks the program’s source, file identity, size and change time. Replacing the executable or redirecting a link to another file requires a new review, even at the same path. **Finish request…** also rechecks this information for pending launches, including first shells. Older reminders without matching evidence remain available for inspection and dismissal, not approval. This is a local check, not a guarantee against changes after confirmation.

In either folder review, **Limit memory for this shell and its children** opts into a separate terminal owner and a capped workload. Enter the reclaim threshold, hard memory limit and swap limit in whole MiB. Reclaim must be positive and below the hard limit. Zero swap disables swap for this workload. Exceeding a limit can end work. The review shows requested limits; the keeper must verify them before starting the shell. This requires user systemd and cgroup v2. Failure never starts an ordinary shell instead.

For the CLI, use `gentrix directory-review SPACE --from task:ID --target JSON` with the exact address from `gentrix address PANE`, or `gentrix directory-review SPACE --cwd PATH`. Use the returned instance, space and layout revision with `gentrix allocate BOOT KEEPER SPACE LAYOUT_REV` followed by the same folder arguments and `--review TOKEN`. Directory review also accepts a trailing `--instance BOOT KEEPER`. For an interrupted request, Operations needs the reviewed folder, not a fresh lookup of the process.

Use `--foreground task:ID --target JSON` in place of `--from task:ID --target JSON` in both commands to select the foreground group leader. The review’s `cwd` is the selected location. `otherProcess` is for comparison only; it never authorizes a launch. A replacement tool needs its own review, even in the same folder.

With `shell.split_directory`, include the same `PANE SIDE TAB_REV` before the folder arguments in both commands. The token only applies to this split, not another side, pane or new tab. For `--from` and `--foreground`, use the anchor’s own task and target.

With `shell.managed` and `run.managed`, put `--managed HIGH_MIB MAX_MIB SWAP_MIB` immediately after `SPACE` in `directory-review` and after `LAYOUT_REV` in `allocate`, before any split arguments. The review returns `budget` in bytes. Changing or omitting the limits invalidates the review. If interrupted, check **Operations**. A verified unreserved request can only finish with its original limits and starting folder.

To keep a saved project binding, select the root in **Projects → Capped shell…**, or use **Split → Open here… → Capped project shell…** inside the project. Check the project ID, saved root and limits before opening. An existing tab’s project can’t be changed by splitting it. **Open shell** and **Plain shell in project** still start without a separate cap.

If the profile was rejected or the terminal default is Bay, **Projects** disables both shell buttons. You can still inspect roots and, in a writable window, add or organize them. Close Projects, check **Settings → Workspace**, then reopen Projects to use the updated default. A change never queues a launch.

On the CLI, use `--project ID` instead of `--cwd PATH` in both managed commands. This requires `shell.managed_project`, plus `shell.managed_project_split` and `pane.split` for a split. **Finish request…** rechecks the original project and limits without asking for a directory. A missing or replaced root won’t start a shell elsewhere.

```sh
gentrix directory-review SPACE PANE right TAB_REV --cwd PATH --instance BOOT KEEPER
gentrix allocate BOOT KEEPER SPACE LAYOUT_REV PANE right TAB_REV --cwd PATH --review TOKEN
```

### Organize local spaces

**New space** (`Alt+N`) asks for a name on the current machine. Space names are private layout metadata, not shell commands. Home and newly created spaces stay on the rail even when empty. **New tab** targets the selected space; splits always belong to their tab. The rail shows the last visited open layout, not a capture of the terminal. It counts parked tabs separately. **Empty** means no open or parked tabs. Opening a space with only parked tabs shows the launcher, not a recovered terminal.

Right-click a space or focus it and press Space → **Rename space…**. You can also use **Search → Actions → Rename space** on the active space. Check the old name and ID before confirming. Unlike a window’s tab label, a space name changes for everyone on this keeper. Home is fixed. Names must be unique ignoring case, with no controls or surrounding whitespace, up to 96 UTF-8 bytes. A case-only change is allowed. Renaming never opens the space, moves a tab, recovers parked work or changes input control. If the layout changed, refresh and review again.

Choose **Check preview branch** in that same menu to read local HEAD for the saved project in the pictured tab, even in a read-only window. This doesn’t enter the space, run Git or check other tabs. **Last:** is a snapshot, not a live feed. Recheck after switching branches or choose **Clear branch hint**. Changing the previewed tab or shared layout clears the hint. A space with only parked tabs has no open preview; use Search → Branches instead.

For scripts, take the instance, space ID and desk revision from `gentrix spaces`. Pipe the exact new name **without a newline** to `gentrix space-rename BOOT KEEPER SPACE LAYOUT_REV [--operation ID]`. The `renamed_space` receipt and desk-wide `space_renamed` event contain no names. Inspect the original operation after a lost reply; check the live list for the current name. A rename advances the desk revision, not individual tab revisions. Clients without `space.rename` must upgrade to read a layout containing renames.

**Settings → Tabs → Spaces rail** changes only the rail. **Layout order** starts with Home, followed by spaces in creation order. **By name** ignores case. **Recently visited in this window** puts the active space first, followed by previous visits, then unvisited spaces in layout order. Previews don’t count. Each window starts its own history. To stage the preference in a draft, use `gentrix config tab-display sort=recent < draft.toml` (`manual`, `name` or `recent`). Tab order, Search and move destinations keep their own order.

In **Spaces**, arrows, Home, End and Page Up/Down move the focus outline without switching spaces. The selected row stays on the active space. Release Enter to open the focused space, or Escape to return to the active one. Background updates keep the outline on the same space. If the rail reorders or the previewed tab, its layout or the tab counts change while you hold Enter or the mouse button, check the updated row and choose again. Tab changes in other spaces don’t cancel your choice.

Opening another space from the rail adds a **Back** point for the current pane, minimized tray or empty launcher. **Back** and **Forward** return to the tray if all panes were minimized and the original pane is still hidden. Choosing a pane explicitly in Search still restores it. Browsing, reselecting the active space and background updates leave **Forward** intact. If a launcher now contains a new task, returning stops with a notice instead of selecting that task.

The selected row briefly underlines when you enter a different space. **Subtle** fades the line in place. **Still** and reduced motion skip it. You can type immediately.

New spaces start empty by default. Inside the space, open a plain shell at Home, review a folder or choose a project. **Search** finds existing work; **Parked** appears when there are held tabs. The launcher is not a tab. Returning to an empty space or parking its last tab never starts a program.

In **Settings → Workspace**, choose **Show launcher** to turn off automatic startup without losing the preferred tool. Choose **Plain shell** to request one shell when you create a space. Review the program and directory in **New space**. Changing the setting does not start anything or replace an existing tab.

If startup changes before creation, **New space** keeps your name and shows the new plan. Check it before confirming again. No space or shell was created. The CLI returns a nonzero exit with `{"refused":"startup_changed","plan":…}` in this case only. A lost reply or an unconfirmed shell is not an invitation to retry.

- **Terminal default** is separate. If the profile specifies a Bay, you must explicitly choose Host to use a local shell. Unavailable tools and rejected profiles never authorize a substitute. On a blocked first start, repair Settings and choose a launch action yourself.
- To stage the same change without saving, run `gentrix config workspace new_spaces=shell < draft.toml`. Use `new_spaces=launcher` to disable it. Add `environment=Host` only to change the terminal default. Omit both choices to inspect the current draft. Review the returned `source` with `config plan -` before applying.

For the same review in a script, run `gentrix space-plan` on the running desk, then `gentrix space-new --review TOKEN NAME` with its `review` value. The JSON receipt identifies the space and, when launched, the pane and separate startup operation. Use `--remember` before `NAME` to retain a private shell reminder until dismissed. Creation and launch are separate effects: if saving the reminder fails, the space remains and the shell isn’t requested. If a shell was requested but not confirmed, inspect that operation instead of retrying. A reviewed request never starts a missing service.

Drag a tab to another space in the rail. Pause until **Release to review**, then release to open **Move tab** with that destination selected. Quick drops and Escape cancel. You can also use **Move tab** on the active tab. Review every pane and whether any open tabs will remain before confirming. In move and park reviews, `emptiesSource` means no **open** tabs will remain. Parked tabs stay in their space. Moving changes only membership on the same keeper. The PTYs, working directories, drafts, tasks and writer grants stay in place. A changed layout requires a fresh review. Recover a parked tab before moving it.

For more than one tab choose **Select tabs…** on a tab’s menu, or press **F6** then **Shift+M**. Shift selects a range, Ctrl-click toggles individual tabs and Ctrl+A selects all. **Review move…** lists the selected tabs in this window’s order. Confirm to move the whole selection together or none. The current tab stays active if selected; otherwise the first selected tab opens.

If no selected tab is in view, **Review move…** or **Review park…** shows the first selected tab. Press again to review the full selection, including tabs outside the viewport. Changing the selection or scrolling while holding the button cancels that press.

**Copy request** in a Move or Park review copies the verified read for `gentrix observe`, not a command to move tabs or release writers. The request includes the destination ID for a move and the complete ordered selection for a group. A Park read checks the current profile default, not the duration you entered. The clipboard contains IDs and revisions, not program names, project paths or terminal text; running the read can disclose those program names and paths.

For scripts, `gentrix spaces` lists IDs, names and tab membership. `gentrix space-new NAME` creates an empty space and prints its ID. `gentrix open --space ID` opens there; omitting `--space` uses Home. Run `gentrix move-review TAB REV DEST` and pass its `tab`, `revision`, `source`, `destination` and `layout` to `gentrix move TAB REV SOURCE DEST LAYOUT_REV`. A lost reply is not a reason to move again: inspect the printed operation ID.

`gentrix spaces --explain SPACE` counts open, parked and ended tabs separately without listing names, member IDs or terminal text. A split counts once. An empty launcher means no **open** tabs, not necessarily no jobs. Add `--layout REV` to reject any layout change since your observation, even in another space.

Append `--instance BOOT KEEPER` to `spaces`, `space-plan`, `space-new`, `move-review`, `move` and `move-tabs-review` to require the same local keeper throughout. Use the `instance` from the original listing, even if you open another window. A pinned command never starts replacement services.

If a tab move reply is lost, the desktop checks the operation once on that keeper without moving anything again. It follows the destination only if every selected tab is still there at the recorded revision. If the lookup also fails, use **Operations → Inspect receipt**. A later receipt proves the move happened, not where the tab is now.

With `tab.move_many`, use `gentrix move-tabs-review DEST TAB REV TAB REV ...` for 2–128 distinct live tabs from one space. Check the machine, both spaces, project roots and pane IDs. Use the returned instance, spaces, layout revision and ordered pairs with `gentrix move-tabs BOOT KEEPER SOURCE DEST LAYOUT_REV [--operation ID] TAB REV TAB REV ...`. One operation covers every member. Each tab gets its own move event with that ID. Older keepers do not support grouped moves.

### Split and park a tab

`gentrix tabs` lists the live layout with tab IDs and revisions. Each `open` creates a new tab. `gentrix split PANE right REV -- /bin/sh -i` adds a real terminal to that tab (also `left`, `above`, `below`). Supply the tab's current revision, not a pane or frame number. `--operation ID` before `--` lets a script recover a split receipt.

For a background split, run `gentrix split-review TAB REV ANCHOR SIDE --instance BOOT KEEPER`. Check the original tab in `before`, the anchor’s task and project, and `after.children` in left-to-right or top-to-bottom order. Only that leaf would change. The preview does not check project files, reserve capacity or predict a window’s divider sizes.

To launch, pass just the returned `placement` object as one argument to `gentrix split --placement JSON --operation ID -- /program args...`. This pins the original keeper, tab, revision, occupant and edge. Even if the anchor moves to a tab with the same revision, the request will not follow it. A project split inherits its checked project root. For an uncertain result, inspect the operation before deciding what to do next.

Use **Park tab** in the desktop to review the running jobs and choose the hold duration. Cancel keeps the writers. Confirming waits for queued input receipts and releases this window’s writers before parking. If the park fails after release, refresh and inspect the terminals before choosing **Resume input**. Recovering from **Parked** in the same window retains the selected pane, split sizes and held text selections, and requests fresh writers.

To park several tabs together, use **Select tabs… → Review park…** or **Park other unpinned tabs…** on the tab to keep. The latter keeps that tab and every pin in this window. A selection that includes a pin cannot park. Check every tab and pane before confirming. One duration applies to the whole selection. If a tab changes or a writer still has control, none park. Recover tabs individually, in any order.

The footer shows the confirmed operation ID. With **Expressive** motion the active tab’s split outlines fold toward **Parked** and return on recovery. Background tabs and groups only highlight the shelf. No terminal text is copied into the effect. **Subtle** uses a short highlight without travel. **Still**, reduced motion and hidden shelf buttons use the text receipt alone. Typing dismisses the effect without waiting for it.

**Parked** shows this space’s holds. Choose **All parked** to search across local spaces. When a deadline passes the button shows the number due across all spaces. **Needs review** filters to those tabs. A deadline does not end work or change your selection. Read-only windows and desks with blocked storage can inspect the shelf without recovering or ending tabs.

**Check questions** checks local Gents across spaces, not just overdue tabs. **Needs you** filters the list to holds with active questions at check time. A question linked to several splits in one tab counts once. **Linked questions…** checks just that tab’s counted revisions. Reading the list does not recover the tab, change its deadline or grant input. If the selected tab drops out of the results, choose another before recovering or ending anything.

Find a parked tab by this window’s fixed tab name or a pane alias. The preview shows which pane owns the alias. **Recover** still restores the whole tab with its previous selection. If the selected row has scrolled out of view, **Recover** and **Review End now…** reveal it first. Check the preview and repeat the action.

While Parked is open, a hold recovered or replaced elsewhere stops counting toward **Needs review** and **Needs you**. If that row drops out of a filter, no other tab is selected. Clear the filter to inspect the original **Hold changed** row. You cannot recover or end it from that row. Other holds stay available. On disconnect the counts become unknown. Refresh the desk and reopen Parked before acting.

From **Search** or **All tabs**, select a parked result and choose **Review in Parked…**. This checks the original hold and shows only that whole tab. Cancel returns to the same search. **Recover** restores the whole tab and reveals the pane you chose, even if minimized. If another window already recovered and parked it again, close Search and refresh the desk before reviewing the new hold. In Parked, use `name:` to search names or aliases that look like addresses.

After a successful jump, **Back** returns to your previous draft. **Forward** restores the recovered pane and search, with a Parked filter changed to Open. If you keep typing at the original terminal while recovery is in flight, the tab can still recover, but the desk won’t switch to it or add a return point.

Select a whole tab and release Enter in the search field or results to recover it in its original space. If a program match arrives after your search, use Down to select it. Changing the search, scope or selection cancels a held action. Enter on a button operates that button, not the search result.

**Review End now** opens a separate, irreversible review. Cancel is focused. Check each pane and save your work before confirming. If the scope is uncertain or changes, recover and inspect it instead. The receipt distinguishes a signal request from an observed exit.

If a reply to **End now**, **Stop job** or **Remove finished pane** is lost, the desktop checks that operation once on the original keeper. It never repeats the action. If the result stays unknown, use **Operations → Inspect receipt** or `gentrix inspect OPERATION --instance BOOT KEEPER` before taking further action. Emergency stops have a separate, volatile receipt.

**At review** keeps the original process state and exit code beside **Result**. Use Up and Down in the process list to inspect the exact pane, run and path through the shared dividers. The solid outline follows the inspected pane. **End now still applies to the whole tab.** Changing rows, withdrawing consent or opening another dialog cancels a held confirmation. Emergency review identifies one run without inferring a divider path.

The dashed cells in the review diagram mark the layout in scope. Their fill disappears only after a confirmed End or pane removal. A partial End leaves the tab parked. Check each result: an individual job may already have received a signal.

For scripts, inspect `gentrix park-review TAB REV` and disconnect writers and size controllers first. `gentrix park TAB REV` holds the whole layout, including every split. Output continues but a new writer or resize requires recovery. `gentrix parked` shows the holds. Use `gentrix recover TAB REV HOLD_OPERATION` with the **parked** revision and original hold operation. Recovery restores eligibility for a new grant, never an old writer.

Append `--instance BOOT KEEPER` to `tabs`, `parked`, `park-review`, `park-tabs-review`, `park` or `recover` to require the original keeper. If a Park or Recover reply is lost, the desktop checks the operation once on that keeper without repeating the request. **Operations** lists the last 16 Park, Recover, End, Stop job, Remove pane, tab move, pane move and arrangement requests in this window, including unconfirmed ones. Choose **Inspect receipt** to check the original request; use **Refresh** on the desk to see current placement. A receipt alone does not mean the tab is still there.

With `tab.park_many`, `gentrix park-tabs-review TAB REV TAB REV ...` reviews 2–128 live tabs in one space. Use the same ordered pairs and the reviewed placement with `gentrix park-tabs BOOT KEEPER SOURCE LAYOUT_REV DURATION [--operation ID] TAB REV TAB REV ...`. All members share one hold operation and acceptance time, but each has its own parked revision. Inspect the operation if the reply is lost. Retrying that ID with an identical request returns the original receipt, not a new hold.

**Settings → Alerts** stages the badge or grouped summary, question routing, grouping interval and optional local quiet hours. **Review changes** updates your draft; **Apply** saves it without starting Inbox checks. Other notification routes keep their order. For the same offline edit use `gentrix config alerts alerts=grouped questions=on coalesce_ms=800 quiet_hours=22:00-07:30 < draft.toml`. Use `quiet_hours=off` to remove the interval, or `questions=off` to keep questions out of summaries without hiding the count.

**Settings → Recovery** stages the defaults for future holds and empty Bays. Review the draft and choose **Apply** to save. Existing holds keep their deadlines. The empty-Bay setting is portable policy only: Bay hosting is not available here. To prepare the same edit without saving, run `gentrix config recovery park_seconds=900 bay_empty_seconds=unlimited < draft.toml`.

In either Recovery or a one-time Park review, enter whole seconds, minutes or hours. Use **−**/**+** or the Up/Down keys to step by one. The preview converts the value to seconds (1–2,147,483,647). **Unlimited** has no deadline. A one-time override starts only when accepted and never changes the saved default.

The default is 600 seconds. Set `navigation.park_seconds` in a schema 1 `~/.config/gentrix/gentrix.toml` (or under `XDG_CONFIG_HOME`), or append `90`, `5m`, `2h` or `unlimited` to one park command. Expired holds appear under `needsReview`: this prototype cannot verify unsaved terminal work and **never kills it on a timer**. `gentrix saved` shows a dated read-only layout checkpoint. `interrupted` means a different keeper, not a live attachment. No program, keystroke, screen contents or writer permission is restored from it.

**Remove a finished split.** Choose × on the pane, **Remove finished pane…** in Search, or `gentrix close-pane TAB REV PANE` in an interactive terminal. `pane.close` opens the review; imported shortcuts start unchecked. Only a split with a confirmed exit, drained output and no control grants can be removed. Cancel is the default. To keep the layout, park the whole tab instead.

Removal is irreversible in all windows. It sends no signal, never removes the last pane and leaves sibling jobs and drafts alone. Activity shows **Pane removed** separately from exit. Use `gentrix capture task:ID` for retained output while the original keeper is running. A removed pane’s ID, task and output still count toward that keeper’s limits.

**Stop one job without closing its pane.** Right-click a terminal → **Review Stop job…**. Check the pane ID before **Release input and inspect**. This releases only that pane’s writer. Save your work before confirming. Cancel is the default. After release, use **Resume input** if you cancel or the job keeps running. The tab and its other writers stay in place.

The CLI equivalent is `gentrix stop TAB REV PANE` in an interactive terminal. Obtain the exact IDs and tab revision from `gentrix tabs`. This needs `run.stop`, an open tab and an ordinary journal slot. Release input and size control first. A review expires after 60 seconds. A changed grant, output frame or tab, a child process or uncertain foreground identity blocks the request. Confirmation requests SIGTERM on the original leader only. No process group, forced kill or automatic retry.

A `signal` event and the operation receipt report the request, not exit. If the reply is lost, use `gentrix inspect OPERATION`. Check `gentrix wait PANE SECONDS --exit` separately, or omit `--exit` to wait for output to drain as well. A signal handler may leave the program running. Even after exit the pane and its retained output remain available.

`gentrix end TAB REV HOLD_OPERATION` reviews the entire parked tab in a terminal. Enter cancels. Only confirm after inspecting each job and saving your work. The review expires after a minute. A changed frame, a stale hold, an unverified foreground process or a detected child blocks the request. Gentrix can request SIGTERM on the reviewed leaders only, never a forced kill. `requested` is **not** proof of exit: use `wait` on each pane. A partial result lists individual outcomes and keeps the hold for inspection.

On a cold return, `gentrix tabs` and `gentrix desk` report the previous checkpoint under `interrupted`, separate from the empty live layout. Above the live launcher, choose a saved space and tab. Select any pane in the saved split to inspect its original placement and task reference. On narrow windows or deep splits, the panes appear as a list. These are read-only records, not terminals. A missing saved focus never selects a substitute.

**Dismiss layout notice** hides the dated notice and saved panes in this window only. **Show saved layout** brings back the same selection, even after Refresh. Dismissing doesn’t delete history, start a shell, change a hold or hide storage warnings.

**Interrupted layout** opens the full tree, including empty spaces and parked tabs. When all placements were ended, removed or have a recorded ordinary leader exit and drained output, look for **Saved layout** instead. A stop request alone is not an exit. On an older checkpoint, a known Stop result and an independently recorded ordinary exit with drained output appear together. The saved focus then reports `exited`. A missing receipt, unknown signal result, signal death or unconfirmed drain still needs review.

Changing, clearing or folding the selection cancels a held button, including **Review new shell…**. The timestamp is UTC. A fallback means a newer generation was incomplete; even a complete checkpoint cannot prove that later work survived. Check process and external results separately before repeating any action.

After starting new work, use **Earlier layouts…** to inspect the displaced tree, even after closing all windows. Select a generation and choose **Inspect layout…**. Gentrix keeps the last saved placement per earlier keeper, newest first, up to eight complete layouts or 512 KiB total in the private catalog. New edits in the same keeper do not use additional slots. Older placements can expire. History fallback means a newer history generation was incomplete; it is separate from a fallback within a selected tree. No older tree can authorize a launch.

**Find saved pane** counts placements that still need review in this checkpoint. Use **Next** or **Previous** (F3 or Shift+F3 in the tree) to reveal each one, even in folded spaces. Choose a narrower group to find signal exits, unavailable terminal owners, memory reports, pending decisions or missing observations. Groups can overlap. A memory report concerns the recorded scope, not necessarily the process that exited. Moving between panes doesn’t check history, acknowledge a request or start a job.

To find a pane in **this checkpoint**, press **Ctrl+F** in the tree. Paste a full ID, or use `task:`, `pane:`, `run:`, `tab:`, `space:` or `project:` and an ID prefix. Results include settled panes and list removed panes at their original placement. A tab or space can match several panes. Enter in the field reveals a match without checking evidence. F3 and Shift+F3 cycle the results. Escape clears the address and restores your folds and review group. Screen readers announce the count; focus a pane to inspect its full IDs. This search reads no live jobs or other checkpoints.

In a saved tree, press Enter on a pane to check recovery evidence when available, or Ctrl+C to copy the task address. If the selected pane or generation is offscreen, the first action brings it into view. Check it before repeating the action. Scrolling or changing the selection cancels a held action. Leaving **Earlier layouts** or changing rows during a check cancels the read, even if you return to the same generation.

With `layout.earlier`, `gentrix tabs` lists dates, original instances, generations and counts under `earlierLayouts.entries` when available. Use `gentrix recovery-history SERIAL ORIGINAL_BOOT ORIGINAL_KEEPER --instance BOOT KEEPER` with the selected entry and the **current** live instance. Add `--remember` before `--instance` to check this device’s saved focus against that tree. For one retained pane, add `--earlier` immediately after the generation in `recovery-evidence`. The ordinary evidence command still rejects a replaced checkpoint. A stale selection never switches to another tree.

`gentrix recovery-find task:ID --instance BOOT KEEPER` (`layout.find_task`) looks up one exact address across the interrupted layout and retained keepers. Substitute `pane:ID` or `run:ID` on nodes with `layout.find_target`. Use a full ID, not a prefix. It returns the matching checkpoint, target and generation, not terminal text or private links. `earlier` selects the evidence command above; `historyFallback` warns that a newer history generation was incomplete. Missing, ambiguous and current tasks do not open a saved layout.

**Same boot ID** means the saved and current keepers reported the same Linux boot identity, not that a job survived. **Different boot ID** means their boot-relative times cannot be compared. Check the original and current IDs in **Check recovery evidence…** or **Operations**. Neither result proves an exit or the cause of an interruption. An earlier keeper’s operation cannot be finished on this one.

A checkpoint can predate a confirmed **End** or **Remove pane**. The tree keeps the original placement and shows later decisions beside the affected panes. `gentrix saved` and `recovery-evidence` report these separately under `later`. An End is not an exit. A stop request does not close the pane, and a reservation without a receipt does not prove the request reached the process. Review those operations before taking further action. **Review new shell…** is unavailable for these panes.

**Check recovery evidence…** compares the selected pane with the current interrupted checkpoint and looks for a unique local launch receipt. It works in a read-only window. A launch receipt confirms neither exit nor work done by the program. A missing receipt is unknown, not permission to retry. For an adopted project, the check verifies the original directory’s identity now. It does not run project setup, inspect file contents, contact a provider or verify backups.

On that card, **Check text copy…** checks an encrypted file you choose against the original task and run. It works independently of the local Saved text collection. The card keeps the last completed check in this window, with the check time separate from the snapshot time, frame and history gaps. **Check again** refreshes the launch evidence only. A readable text copy doesn’t establish backup freshness or a successful restore. **Read copy…** is a separate choice.

For local evidence, choose **Saved text…**, select a snapshot and choose **Show on card**. This shows when the list was checked, the original save time and gaps, and the source and date of a text restore if recorded. It doesn’t open terminal text. The observation stays on this card until you choose another snapshot or close the card. Check the list again for changes. Neither a local text restore nor a readable separate copy verifies your workspace files.

**Copy vs selected snapshot** compares those two checks on either an interrupted layout or an unavailable terminal owner’s card. It distinguishes the same snapshot, a restored copy of the same original save, and separate saves of the same frame. Earlier or later refers to the terminal frame, not the file date. The parsed PTY byte count includes invisible controls; a resize can change the frame without adding bytes. A failed copy check clears the comparison. Neither check proves you have the last output.

With `layout.losses`, `saved` lists `observedLosses` separately from `observedExits`. **Terminal owner unavailable** means the original keeper saw the connection close. If it also observed a leader exit or drained output, those facts remain visible. If the keeper disappeared before recording the loss, the outcome can remain unknown. A recorded loss does not offer **Review new shell…**. Inspect linked history and any pending work before starting anything separately.

Use `gentrix recovery-evidence task:ID SERIAL --target JSON --instance BOOT KEEPER` with the **saved** task, target and generation and the **current** boot and keeper from `gentrix tabs`. This requires `layout.interrupted` on the node. It does not dispatch, reconcile pending work or authorize a new shell. If a newer checkpoint replaces the one you selected, the check refuses rather than looking up another task.

With `layout.references`, this check distinguishes a saved Gents request from a separately saved recovery folder. `references.gents` and `references.folder` report `recorded`, `missing` or `mismatch` to the installed client. An absent field means unavailable, not missing. No conversation ID or saved folder path is returned by this reference check. **Linked history…** and **Recovery folder…** inspect the exact references separately. A saved reference does not establish current availability or authorize resuming work.

From the recovery card, choose **Linked history… → Check request** or **Recovery folder… → Check now**. Choose **Show on card** to keep the dated result and its private identifiers or path alongside your other checks. Request, folder and file checks have separate tabs when more than one is shown. **Check again** refreshes local launch and project evidence, not these past checks. Clear one check or close the card to remove it. No conversation text is included, and an ended request does not prove the task succeeded.

To save a location before an interruption, right-click a tab → **Recovery folder…** → **Review current folder…**. Check the selected task and its leader’s current folder. **Save folder** records one permanent private reference, not a copy of the files. It does not follow later directory changes. **Check now** compares the host, filesystem, directory and Git checkout at that root, not parent repositories.

For either a folder or a Gents history link, the window keeps the operation ID in **Operations**. If a save reply is lost, Gentrix checks the exact receipt once without repeating the save. If still unknown, choose **Inspect receipt**. The desktop receipt identifies the task and run without displaying a path or conversation ID. The CLI’s `gentrix inspect OPERATION` returns the full private record.

On an interrupted layout or a lost terminal’s recovery card, choose **Recovery folder… → Check now → Check one file…**. This works even without an adopted project. The folder must match the saved host, filesystem, directory and checkout again when you check the file. An interrupted layout can also check a file directly under a matching adopted project. Check the displayed folder before entering a relative path: the two roots can differ.

Supply a SHA-256 from a trusted copy to compare it, or leave the reference blank to see the digest, size and modification time. The paths, files and reference digest stay local to the client. Gentrix does not save or upload them.

To check a restored file without calculating a digest, select **Compare with a separate local file instead**, enter the absolute path to that copy and choose **Compare files**. The result shows the check time, both modification times and both SHA-256 digests. Two paths to the same file don’t count. Matching files don’t establish when the backup was made or whether the rest of the project can be restored. No file is written.

After a successful check, **Show on card** keeps the result, paths and digests on this recovery card only. **Check again** refreshes launch and directory evidence without reopening either file. The past check still names the original folder, even after a path repair. Choose **Clear file check**, show another result or close the card to remove it.

If you change the file path or digest while holding **Check file**, release and press again. This also applies if you undo the edit. Opening another dialog cancels a held recovery check, private lookup or task-reference copy. If another window repairs the project path, close the old file check and choose **Check again** on the card. Verify the new root before opening another check.

For the CLI, insert `--file PROJECT_ID` before `--target` and send JSON such as `{"root":"/home/me/project","path":"src/main.rs"}` on stdin. Use the exact `root` from the preceding evidence check to reject a repaired path. Omitting it checks the project’s current location. Optional `sha256` is 64 hexadecimal digits. `file.matches` is `null` without a reference. The check accepts a regular file up to 16 MiB beneath the pinned root, without symlinks, additional hard links, mount crossings or dot components. It requires Linux `openat2` and permission to read without updating access time. A changed file, directory or checkpoint can invalidate the observation; this is not a filesystem snapshot.

For a saved leader folder instead, use `gentrix recovery-folder check task:ID --target JSON --instance BOOT KEEPER`. Verify `state` is `available`. Use `request.operation` as `SAVED_ID` in `gentrix recovery-folder file task:ID --target JSON --operation SAVED_ID --instance BOOT KEEPER`. Send the same JSON on stdin, with `root` **required** and equal to `request.entry.path`. Use the current keeper and original target even after a reboot. The response identifies the saving operation but does not include paths or file contents.

To compare two files on the CLI, provide `root` and `path` as above and add `"copy":"/absolute/path/to/restored/file"` instead of `sha256`. The same 16 MiB limit applies to each file. Use the real path to the copy, without links or dot components. Its parent must report directory creation time. `file.copy` contains the second observation and `file.matches` compares the digests. If either file can’t be verified, neither digest is returned.

**Removed panes** shows the recorded leader exit, output drain, original placement and removal operation separately from the saved tree. The layout checkpoint does not contain terminal text. **Retired tabs** identifies tabs emptied by moving their last pane. Neither retiring a tab nor requesting End proves a job exited.

**Review new shell…** is a separate choice on an interrupted pane while the live desk is still empty. Review the machine, shell, arguments, folder, environment and operation. A saved recovery folder must still match. A saved project requires its original directory, and a different saved working folder blocks the proposal. Only when neither is recorded does the proposal use your current Home folder. Only a valid Host / Plain shell profile is eligible. The shell can run its own startup files. Cancel starts nothing. Confirming opens a new task in the live Home space, not the old program, conversation or command. The previous snapshot moves to **Earlier layouts…**.

The proposal shows whether the program came from `SHELL` or the default `/bin/sh` (only when unset). Gentrix requests no login flag. A missing, invalid or non-executable shell blocks review. After repairing the file, choose **Review again**. Confirmation and **Finish request…** recheck the source and the file’s identity and change time. A replaced program or an older review without that evidence cannot authorize a launch. This check does not run the program, verify an interpreter or prevent a later change before execution.

For automation, run `gentrix recovery-review task:ID SERIAL --target JSON --instance BOOT KEEPER` with the **saved** task, generation and target, but the **live** instance. Inspect the proposal or `blocked` reason. This requires `shell.first_slot`: two windows cannot both start the first reviewed shell, even with different operation IDs. To accept that exact proposal, run `gentrix recovery-shell task:ID SERIAL OPERATION REVIEW --target JSON --instance BOOT KEEPER`. If the result is uncertain, inspect the operation; do not request another launch.

The new shell does not inherit the previous job’s limits. For a separate memory cap, check **Limit memory for this shell and its children**, set the MiB values and choose **Review again**. Confirm the limits, folder and machine before **Start capped shell**. On the CLI insert `--managed HIGH_MIB MAX_MIB SWAP_MIB` immediately before `--target` in **both** commands. This requires `run.managed` and `shell.managed`, plus `shell.managed_project` for an adopted project. No automatic fallback to a shell without those limits. **Finish request…** rechecks the original limits with the same operation and checkpoint.

If the launch reply is lost, the window checks the original operation once. A receipt can confirm the launch but does not grant input. A changed placement, intervening gesture or unconfirmed result keeps the reminder for inspection. Check **Operations** before requesting input or starting anything else.

If the window closes before the new shell is confirmed, check **Operations → Independent shell reminder**. The reminder identifies the interrupted task (`recoveryTask`), not a command to run. **Finish request…** requires verified absence on the original desk, the same interrupted checkpoint, folder, shell and profile, and a still-empty live layout. Re-enter the starting folder when prompted. An older reminder that cannot distinguish an independent shell from a regular launch on an interrupted desk is for inspection only.

### Save terminal text privately

Right-click a tab → **Save terminal text…** to preview its selected pane. Check **Screen** and **Recent history**, then choose **Save encrypted snapshot** or close to cancel. **Settings → Data health → Saved text…** lists snapshots on this device. Choose **Read snapshot…** to see one or review its permanent removal. **Interrupted layout → Saved text…** shows only the selected run and never offers discard. Opening either list may prompt for keyring access.

By default, terminal output stays in memory. To keep **one** text snapshot, run `gentrix archive review task:ID --target JSON` using the task and target from `gentrix address PANE`. Inspect `text` before saving. It can contain passwords, commands, drafts and other secrets. The preview itself is private: don't put it in logs or shell arguments. For that exact cut, pipe only the returned `review` string to `gentrix archive save task:ID --target JSON`. No automatic saving or input replay. A changed cut or changed collection needs a new review.

The snapshot contains the ordinary screen and up to 256 preceding physical rows, not images, formatting, an alternate screen or program state. `wrapped` connects history rows; `omittedRows` counts older retained rows outside this snapshot and `historyGap` indicates earlier history loss. Limit: 128 KiB including JSON encoding. Oversized cuts are refused, not silently shortened. `savedUnixMs` dates the local observation, not later output or the time of exit.

Desktop saves normally include terminal cell boundaries for rectangular selections. If only the boundaries push a snapshot over 128 KiB, choose **Review text only…** to check a fresh screen and history without them. This keeps all the text in that cut and the same encryption, but cannot restore a rectangle. Nothing is saved until you approve the new preview. A full collection never replaces an older snapshot.

For cell boundaries on the CLI, append `--cells` to **both** `archive review` and `archive save`. In the returned text, `cells.columns` gives the grid width, `cells.screen` has one span list per physical screen row and each history row has `spans`. Each exception is `[column, width, UTF-16 units]`; other cells use one unit per column. Older readers may report snapshots with cell boundaries as unavailable.

Append `--explain` to `archive review` to distinguish a full `collection`, a `capture` too large even without maps, or `cells` that push the cut over the limit. In these cases the result is just `{"limit":"…"}`, with no text or approval. For `cells`, review and save without `--cells` for text only. Other refusals still fail.

The **Screen** reader joins recorded soft wraps, including spaces at the break. A saved selection or search match instead shows physical rows to preserve its position. In `archive read`, `screen` still uses physical lines. Optional `screenWraps` lists zero-based screen rows that continue onto the next row. Without it, every screen break stays separate. Older versions may report a snapshot with this new field as unavailable. Use the current version to read or manage it.

On Linux the first save creates a random device key using `/usr/bin/secret-tool` (libsecret), `/usr/bin/timeout` and your session's Secret Service. Use a trusted, protected login collection. Your keyring may prompt for access. Eight independent XChaCha20-Poly1305 encrypted slots live in `$XDG_STATE_HOME/gentrix-output` (default `~/.local/state/gentrix-output`). Keep both that folder and the keyring. A missing key, unavailable service or damaged record never causes a plaintext fallback. If access fails, unlock the original keyring and check the original files. Do not replace them. This is not protection against programs running as your user, rollback of local storage or loss of the device.

- `gentrix archive list` shows dates, IDs, task identities and cut boundaries without printing terminal text. `gentrix archive read ID` returns the saved text as inert JSON. Both work without a keeper or node. Check the list after an uncertain save; do not automatically submit again.
- `gentrix archive list task:ID --target JSON` restricts the list to the exact original terminal. Use the saved target for an interrupted task. An unreadable slot cannot be attributed to any run, so `unavailable` still covers the collection. An empty partial result does not rule out a missing snapshot.
- In **Saved text**, press Ctrl+F for **Find in saved text…**. **Scan** checks the list’s scope again, even offline. Press Down to choose a snapshot, then Enter to open it read-only at the first match. **Return to match** restores that selection after scrolling. Closing the search leaves your original snapshot and saved position alone. Separate files and live output aren’t searched.
- Pipe 1–4096 UTF-8 bytes without controls or a trailing newline to `gentrix archive search [task:ID --target JSON]`. Spaces and case count. A result includes `start` and exclusive `end` as zero-based physical rows and UTF-16 columns. Recorded soft wraps join, including across the history/screen boundary. Older snapshots have no wrap flags within the screen. No snippets or query are returned. Check `scanned`, `partialHistory` (snapshots with omitted or lost history) and `unavailable` before interpreting a miss.
- In **Saved text**, check the selected task, run, frame, missing rows and restore origin before opening private text. The same frame can be saved more than once. Ctrl+C in the list copies just the snapshot ID. F5 refreshes. If the selected snapshot disappears or you discard it, choose another before reading again.
- Enter on a snapshot opens it. From a recovery card, Enter instead shows its metadata on the card; choose **Read snapshot…** separately to see text. An offscreen selection is shown first. If another Gentrix dialog interrupts the read, close the canceled preview and open it again when ready.
- No automatic eviction. At capacity, inspect `gentrix archive discard-review ID`, then pipe only its `review` string to `gentrix archive discard ID`. This permanently removes that snapshot from the collection, not live history, the keyring key, filesystem remnants or other copies.
- To keep one separate copy, choose **Read snapshot… → Save encrypted copy…**. Review the folder before saving. This creates `gentrix-saved-text.json` without replacing another file. An intact snapshot can still be copied if a different slot is damaged. The file does **not** include the key. Keep the original login keyring; losing the key makes every copy unreadable.
- Verify the separate file with **Saved text… → Check encrypted copy…**. Compare the task, run, frame and time before choosing **Read copy…**. This works even after local discard or loss of the collection. It checks readability now, not freshness. Nothing is imported, run or restored to a pane. This is a copy of the saved text only, not a backup of a job or its files.
- From a specific run’s **Saved text…**, **Check encrypted copy…** accepts only that task and original terminal, even if the collection is damaged. A different frame can be read but cannot restore a saved selection. Check the frame, omitted rows and earlier history loss before opening.
- To bring a copy back into **Settings → Data health → Saved text…**, choose **Check encrypted copy… → Check file → Review restore…**. Confirm the task, run, frame, gaps and original save time. **Restore snapshot** uses one free slot, with a new ID. It reads back the encrypted record before reporting success. No eviction, replacement, command replay or job recovery. The interrupted layout and recovery card stay read-only.
- Keep the separate file outside the `gentrix-output` directory. The original keyring entry must still unlock the copy. An empty device collection gets a new key on confirmation. A damaged or full collection blocks restore, not independent reading. A copy of a restored snapshot still counts as the same original. Separately saved snapshots of the same frame are distinct. Older Gentrix versions may report a restored slot as unavailable; use the current version to manage it.
- If the result is uncertain, refresh **Saved text**. Compare **Restored from** with the checked snapshot ID before trying again. The restore date is separate from the original save date. Discarding that slot removes its restore record, not the separate file.
- Offline CLI: `gentrix archive export review ID DIRECTORY`, then pipe just its `review` to `gentrix archive export save ID DIRECTORY`. Run `gentrix archive check-copy FILE` and pipe just that new `review` to `gentrix archive read-copy FILE` to see private text. Use an owner-only regular file, not a symlink or hard link. Recheck if you move or replace the copy.
- To restore offline, send the `check-copy` review on stdin to `gentrix archive restore review FILE`. Inspect the destination and cut, then send **that new review** to `gentrix archive restore save FILE`. Recheck after a file or collection change. `archive list` reports `restored.source`, `original` and `restoredUnixMs` for restored entries without printing text.
- A damaged or missing slot is counted under `unavailable`. Read intact snapshots separately. Changes are blocked until the original set is recovered. An incomplete first setup or unreadable header blocks the collection, not terminal use.

To exercise the protected path, set `GENTRIX_TEST_KEYRING` to an absolute `gnome-keyring-daemon` executable and run `python3 -B tests/archive.py`. Add `GENTRIX_TEST_ARCHIVE_QT=1` after building the desktop to test keyboard review, cold viewing and discard. The tests start a separate session bus and temporary login collection, never the desktop's keyring.

### Choose a return point

**Recovery focus** is optional and local to this device. Focus a pane, right-click its tab and choose **Recovery focus…**. Review the task and pane before saving. A normal desktop restart selects that exact occupant, even after a move, and opens the workspace without requesting input. Use **Request input** when ready. A parked tab stays parked. On a cold return, open **Interrupted layout** to inspect the matching saved row. A folder-specific start or read-only window ignores the choice. Review or forget it in **Settings → Data health**.

Choose **Show output bytes since this save** to include a private counter. On a warm return, check the number of PTY bytes received since you saved focus. This includes control sequences, not resizes. It isn't an unread-message count. **Output closed** means no more PTY output, not proof of a successful exit. Opening the desk doesn't reset the count. Reopen **Recovery focus** to update or remove it.

If the keeper reports a lost terminal owner, an open return point selects the original pane for **Recovery details…**, not input. A parked return point stays parked. On a warm return `recoveryFocus.ownerUnavailable: true` is separate from the tab state. A tracked open pane then reports `outputSinceSave: null`, not zero bytes.

**Save current docked proportions** remembers the share of every divider in this tab, not absolute pixels. Review the percentages and pane counts on each side before saving. If the window starts in one-pane mode, widen it to restore the proportions, subject to pane minimums. After keeper loss, the interrupted pane cards and map use the same proportions without starting jobs. Only the exact tab revision qualifies. After a tab change the pane can still be found, but the old proportions are skipped. This never saves a floating window position, changes the terminal grid or grants size control.

For scripts, add `--dividers JSON` to `recovery-focus save` with `{"tab":"…","revision":"3","pairs":[{"fork":"2","incoming":5600},{"fork":"3","incoming":4000}]}`. Use the tab ID and revision from `address` and include every divider in split order. Each `incoming` is in hundredths of a percent (1–9999). A stale or incomplete set leaves the previous choice intact. Omit the option on replacement to remove saved proportions. In `desk --remember`, `recoveryFocus.dividers` is `null` when the pane matched but the tree changed.

To remember where you were reading, enter **Review**, scroll or select text, then choose **Save this Review position** in **Recovery focus**. Only the frame number, scroll position and selection coordinates are added. On the same live frame, the desk opens in Review. For a rectangle, the arrow keys extend the same corner you were moving. Esc clears the rectangle; Esc again leaves Review. Changed output or a resize can expire the position. Gentrix never searches for similar text. Reopen **Recovery focus** to keep, replace or remove a saved position.

After a cold start, use **Interrupted layout → Saved text…**. If only the terminal owner was lost, open **Recovery details… → Saved text…** or **Check text copy…**. Each check from the owner-loss card looks up the current device position for that exact task and run. Open a separately saved snapshot marked **Same frame** to highlight the saved selection. A different frame is still readable, but has no selection.

For a rectangle, choose **Copy rectangle** or press Ctrl+C in the highlighted view. Copy keeps whole characters and one line per selected row, without filling short rows. Direction and control marks are copied as displayed. After using Find or moving the cursor, **Saved position** restores the rectangle. Without the original cell boundaries, the reader locates the first available row of the selection without guessing at its columns.

`gentrix recovery-focus position task:ID --target JSON` works offline. It returns only `position`, or `null` if no position matches that task and full target. Busy or damaged storage is an error, not a missing position. You can still open saved text independently.

For scripts, `--position JSON` takes `{"frame":"42","start":[0,-2],"end":[5,-2],"top":-3,"left":0}`. Pairs are UTF-16 offsets and physical rows. With `"rectangle":true`, pairs are zero-based terminal columns and physical rows, from the fixed corner to the moving corner, both inclusive. Row 0 starts the screen; negative rows count backwards into history. `top` uses the same rows and `left` is the horizontal scroll offset in pixels. Omitting the option on replacement removes the position.

`gentrix recovery-focus` shows the local choice or `null`. Use `gentrix recovery-focus save none task:ID --target JSON` with the exact target from `address`. Append `--track-output` to include the current `parsed` byte count. `gentrix desk --remember` reports `recoveryFocus.outputSinceSave` for a matching open pane: `newBytes` and `eof`, or `null` if the change couldn't be verified. To replace an existing choice, use its `revision` instead of `none`. `gentrix recovery-focus forget REV` clears only that revision, even offline. No titles, terminal text, paths, typed text or grants are stored.

### Native Linux client

With the services above running, the Qt client can open the same terminals as the CLI. Build with Qt 6 Widgets, Concurrent and Test development packages, PCRE2-16 (`libpcre2-dev` on Ubuntu), pkg-config, CMake 3.22+ and a C++20 compiler:

```sh
cargo build --locked -p gentrix-desktop
cmake -S desktop/qt -B target/qt -DCMAKE_RUNTIME_OUTPUT_DIRECTORY="$PWD/target/debug"
cmake --build target/qt --parallel 2
python3 -B tests/desktop.py
target/debug/gentrix-qt
```

Run `gentrix-qt` without arguments to start the local desk. A clean first start opens one host shell at home. A previous checkpoint is not an instruction to relaunch. **New tab** lets you choose where to start a host shell. **Parked** recovers a held layout. These launch controls currently support host shells only.

On Qt 6.8 or newer, Guided setup steps and Park, Recover and End results request a screen-reader announcement. The active desk announces shell placement and pane moves, including when you need to choose where to type next. Operation IDs remain available for inspection rather than being read aloud automatically. Earlier Qt clients still show the text.

For the Linux accessibility check, run `GENTRIX_TEST_ATSPI=1 python3 -B tests/accessibility.py`. It uses a private Xvfb display, session bus and AT-SPI registry. It checks announcement and focus events, Files and Changes toggles, same-named Search results across a move, divider adjustments, 10,000-entry map navigation, dead keys across pane and window changes, terminal selection, park, recovery and End, not speech output or Wayland. Set the same flag in the isolated Gents rc8 test environment to check Focus, filtered Gather, read-only selection and return to the original writer through AT-SPI. Requires a Qt xcb client with AT-SPI announcements, Xvfb with XTest, xauth, setxkbmap, dbus-run-session, gdbus, AT-SPI services under `/usr/lib`, and Python dbus, GI/Atspi, Xlib and Pillow.

To include native input-method checks, stage Fcitx and Pinyin with `bash lab/desktop/engineering/frontier/interaction/stage.sh target/pinyin` on x86-64 Linux. Also set `GENTRIX_TEST_FCITX_PREFIX="$PWD/target/pinyin/usr"` for the accessibility run. This uses Bubblewrap with user namespaces and a disposable profile, not your desktop input method. The check selects and cancels candidates, switches panes during composition and compares bytes recorded by two raw terminal programs.

For the Linux sleep-request checks, run `GENTRIX_TEST_PRIVATE_MOUNTS=1 GENTRIX_QT_CAPTURE=/tmp/gentrix-power python3 -B tests/power.py` with private user and mount namespaces, dbus-python, PyGObject, libsystemd and the native test binary. A private D-Bus issuer passes real pipe descriptors. The tests do not inhibit the workstation, change its policy or exercise physical suspend.

For Linux idle diagnostics, run `GENTRIX_TEST_IDLE=1 python3 -B tests/idle.py` separately with libseccomp and readable procfs counters. It blocks new IPv4 and IPv6 sockets and starts a private local desk. JSON lines separate node, keeper, child and read-only rescue processes. The same desk grows from 1 to 10 to 100 idle PTYs with 128 history rows each. Zero, one and four viewers watch the same PTY. A separate run checks 100 viewer cycles and samples after cache release. No Qt renderer or remote transport is included.

For directional costs, the same raw PTY runs detached, with one quiet rescue writer, with 32 input bytes acknowledged outside the terminal and with 32 output-only redraws. `phase` and `steps` identify the workload. Each active step waits for the actual receiving end. The target interval is 250 ms; use the reported intervals, not the target, for comparisons. The child’s CPU includes handling the measurement pipes. No-echo input must leave the display frame and parsed output unchanged.

Memory is in KiB. Summing RSS or shared pages counts shared mappings repeatedly; PSS apportions them. Disk byte counters are Linux process I/O charges, not file sizes. Scheduler runs are not wakeups; `wakeups` is null without enabled kernel scheduler statistics. Compare the measured intervals and post-release trends, not an absolute memory budget. An unchanged descriptor count alone does not prove the absence of a memory leak.

For native Wayland, run `GENTRIX_TEST_WAYLAND=1 python3 -B tests/wayland.py` with the Qt Wayland client, Sway, swaymsg, grim, wtype and Pillow. A private headless compositor moves the desk to a 125% output and removes that output with Search open. The check returns to the original window if the compositor hides its workspace, checks input in a real terminal and compares the guest size and grants. It does not exercise a physical monitor or GPU.

For short input diagnostics, run `GENTRIX_TEST_PIXELS=1 python3 -B tests/pixels.py` with the Qt xcb client, Xvfb, XTest, xauth, Python Xlib and libseccomp. Each JSON line uses monotonic nanoseconds. These are software framebuffer observations, **not** physical presentation or a comparison against another terminal.

- `cold` starts with an empty home, no running services and IP sockets disabled. It observes a new Qt window, service files, an interactive `/bin/sh` initialization signal, a visible prompt marker and a typed calculation. `reattach` starts another client with a different calculation in that same shell. Elapsed times start at client launch and include observation delays (window and marker checks use 20 ms polling). A socket appearing does not prove readiness. `clientCpu` and `majorFaults` are the Qt process’s CPU time and major page fault count through answer verification. This is not a cold filesystem or machine boot.
- `quiet`, `redraw` and `flood` join an existing 120×40 PTY, first with a silent challenge, then scheduled keystrokes. Compare `received` and `pixel` with `injected` for each key, not with `planned`. Event times are relative to the first scheduled echo. A null `pixel` means that color was not sampled, not proof of a lost key or dropped presentation. The check requires exact delivery, intermediate progress and the final visible echo.
- `siblings` repeats that input schedule with 29 other tabs printing and an unread rescue terminal. It checks the background jobs made progress during typing, the same input and size grants survived, and the stalled viewer caught up to the final output.
- The display check switches the private X server to a smaller RandR mode while Search owns keyboard focus, then expands it. It checks window bounds and exact guest input, not hardware hotplug or compositor behavior.

The first local desk offers **Quiet start** and **Guided setup** without blocking the terminal. Quiet start shows this window’s leader, shortcut help, Search, Split right and, if bound, Oldest active question. The hints follow shortcut changes. Showing or dismissing them doesn’t check for questions or start an agent.

Choose **Guided setup** and press **Next** to see a split, review a working diff, follow a sample Gents question to its linked task, find the original pane among similar results and preview a shortcut import. No project or agent is required. Practice never opens your checkout, contacts Gents, starts a sample program or applies the example.

At **Back in Studio**, keep **Shortcut import** or choose **Agent tools**, **Remote machine**, **Bay Draft** or **Skip**. Back from an example returns to this choice. These examples explain missing prerequisites, not whether a provider is running. `gentrix guide example remote` and `gentrix guide example bay` print the built-in routes and Session Map without opening your settings, project matches or bookmark library.

Use **Next**, **Back**, **Pause** or **Replay**. Close or Esc pauses too. Resume or replay from **Search → Actions and settings → Guided setup** or **Settings → Customize → Guided setup**. Practice uses this window’s active shortcuts and leaves the unsaved appearance draft in place. Only a versioned position and revision are kept in private device state, not the search, terminal contents or profile. `gentrix guide` reads that position offline. If a different window has moved ahead, this one can continue without overwriting it.

Use `gentrix-qt --cwd ./work` to start in a specific directory instead. A clean desk opens the shell there. On an existing desk, review matching process directories across spaces, **View pane** without requesting input, or start a separate **New host shell** in the Home space. A match is a recent observation of the original process, not proof of a particular project or agent session. Recover parked matches separately. A missing or unverifiable folder never falls back to home. This option doesn't adopt a project and cannot be combined with pane IDs or `--read-only`.

`gentrix desk --remember --cwd PATH` uses the same first-start rule. On an existing desk it returns `directory` with the resolved `cwd`, matching targets, unknown count and, when available, a `review` token. For an additional shell, use `gentrix allocate BOOT KEEPER SPACE LAYOUT_REV --cwd PATH --review TOKEN` with the returned `directory.source` and Home space. A changed shell, directory identity or layout requires another review.

**Split** previews all four placements beside the focused pane. Left and Right are physical sides, even when the interface reads right to left. Pick a side or use **Best fit** to select Right or Below based on room for two terminals. Set the new pane’s share of this pair (10–90%), then choose **Open host shell**. The percentage applies only in this window, subject to minimum pane sizes. Other windows see the same new pane with their own divider sizes. Cancel leaves the layout and jobs alone.

**Window** (`Alt+Shift+W`, action `split.window`) previews a new floating pane inside the workspace. Unlike **Float this pane**, it leaves the original pane in place. The preview names the shared dock position, Right or Below. Other windows and recovery use that tile. The percentage controls its share when docked, not the floating frame size. If you keep typing before a launch reply arrives, the new shell stays tiled without taking focus or input.

Use **Copy request** in Split to check the new pane’s shared placement with `gentrix observe`. For **Window**, this copies the dock side, not the floating rectangle. Neither the local percentage nor the chosen folder or limits are included. If you choose an existing pane, copy its transfer request in **Review move…** instead. Changing the choice or share while holding a button cancels that press.

In Actions, **F1** on a directional split offers a `split-review` command for that exact side. For **Window**, choose the placement first: the dock side depends on the available space.

To bring an existing job here, pick a side or **Window**, then choose **Open here… → Existing tab**. Select a pane, choose **Use here**, then **Review move…**. Only other open tabs in this space and project are eligible. Unpin a tab before moving its last pane. Cancel the review to change the placement, share or source. Confirming moves the same pane without launching a shell. The move affects all windows; only this one applies the chosen floating or tiled view.

If the profile selects Bay or can’t be loaded, **Split** is available only when another eligible pane can move here. **Open here…** lists existing work only. **F1** in Actions explains the transfer instead of offering a new-shell preview. Moving a pane doesn’t change its environment or repair the profile.

Drag a divider to resize this window’s layout. Both the tab and space maps follow the drag; Escape before release undoes it. Press `F6`, then `R` on a tab to focus the divider beside its active pane. Use axis arrows, Shift for finer steps, Home/End for limits and Enter or double-click to center that pair. Escape returns to the pane. Right-click a divider for sizing controls.

Dividers expose their current position and reachable limits in pixels from the left or top, including in right-to-left layouts. Assistive adjustments use the same limits as the keyboard. Losing capture, changing layout direction or resizing the split during a drag cancels the preview. Widening the window restores the preferred proportions, not the temporary minimum sizes.

On the focused tab, press `B` for **Balance visible splits** or `E` for **Emphasize active pane**. Review each affected pair before applying. Balance centers visible dividers. Emphasize grows the active tile toward two thirds of each pair along its path without hiding its neighbors. If a pane needs more room, **Minimum size** identifies the side and its limit in pixels. Enlarge the window and review again for more room. A change to pane sizes or limits invalidates the old review.

Right-click a divider and choose **Set divider share…**, press `F6` then `Shift+R` or bind `pane.share`. Pick a visible divider by its ID and path. Set the **Left share** for columns or **Top share** for rows (10–90%). This is a share of that pair, not the whole tab. The preview shows the actual split after minimum sizes are applied. The sides stay physical even in a right-to-left window. Hidden dividers aren’t available until their panes are visible again.

Choose **Replay change** to see all affected tiles move together in the **After** map. **Now** stays fixed. Editing the proposal or starting the check stops playback. Replay never moves a real divider or resizes a terminal. **Subtle** fades the final layout in place. **Still** and reduced motion keep both maps and the percentage table without playback.

To propose a change from a script, use **Show operation → Window → Copy window JSON**. Pass the snapshot (up to 1 MiB) on standard input and name the window, selected tab, tab revision and visible divider. Use `left` for columns and `top` for rows, even when the incoming branch is on the other side.

```sh
gentrix window-share "$window" "$tab" "$rev" "$fork" top 60 < window.json
```

Copy the resulting compact JSON unchanged. In the original window, open **Set divider share → Paste proposal**. Check the actual percentage after minimum sizes and any shared terminal effects before pressing **Apply share**. A different window, keeper, tab revision, divider position or minimum size requires a fresh proposal. The CLI runs offline. It never opens a window, sends terminal input or applies the change. The proposal identifies a destination, not a trusted sender.

**May resize for everyone** lists the pane IDs and proposed tile sizes in pixels for terminals set to fit automatically. Only listed panes that actually change size can trigger a resize. The program may redraw on every viewer. Undo can resize only those same panes while the original size grants and automatic fitting are active. Leaving Review or acquiring a new grant cannot add a pane to an earlier approval.

**Apply share**, **Balance** and **Emphasize** check the original tab and listed size controllers before moving a divider. If another window changes that tab, a listed pane loses automatic fitting or the keeper can't verify the tab, close the review and start again. Changes to other tabs don't invalidate the proposal. Escape or editing the percentage during the check cancels it.

Press `F6` then `Ctrl+Z` to undo the last balance, emphasis or percentage change in this window before another divider, tiling or visibility edit. Undo restores your preferred proportions even if the window was too narrow to show them. By default these changes do not resize the underlying PTYs.

Click a terminal’s **columns × rows** to inspect its actual grid. Request size control separately from input. Set dimensions or preview a fit to the pane, then apply the resize. Only the size controller can opt into fitting on committed divider moves. A drag preview or cancelled move never resizes the PTY. Closing the dialog keeps control; release it before parking or resizing from another client. A disconnected controller must request a new grant.

In the same dialog, **Text in this view** changes just this pane’s text (8–64 px), including in Review or as an observer. **Use profile** returns to the current profile size. A local size lasts for the life of the view; changes to the profile font family still apply. You can also use Ctrl+wheel over the text unless the program is receiving mouse reports. Zooming never requests control, edits the profile or resizes the PTY. A later **Fit pane** uses the new text size.

**Fit text** estimates a text size for the displayed columns and rows in the current viewport. In Review it uses the held screen, even if another window resized the live grid. If even 8 px won't fit, enlarge the pane. This is a one-time local zoom, not automatic fitting. **Fit pane** does the opposite: it proposes a new shared grid for the current text size.

If another dialog covers a control while you press it, review and press again. This applies to size control, releasing input and acknowledging interrupted paste. Changing the proposed dimensions during a press also cancels **Apply resize**, even if you change them back.

To size the shared grid for several readers, take size control, leave automatic divider fitting off and choose **Fit viewers…**. Check the numbered windows to include. Only live **View in new window** readers of this terminal in this app are eligible, outside Review and not minimized. **Apply resize** uses the smallest column and row counts across this view and the checked readers, subject to terminal limits. A closed viewer or changed fit requires a new review. Resizing or zooming a viewer later has no effect on the shared grid.

Press `F6`, then `Z` on the tab to zoom its active pane in this window. The maps still show the full layout. Repeat to restore it, or press Escape in the zoomed terminal. Escape cancels composition or exits Review first. When there’s nothing to dismiss it goes to the foreground program.

With **Expressive** motion, four corners trace the pane’s expansion or return to its tile or floating frame. **Subtle** fades them in place. **Still** and system reduced motion skip them. The view changes immediately. Typing, composing, changing focus or resizing clears the cue without taking input. Try **Zoom pane** in the Appearance sample.

When a screen disappears or the usable display area shrinks, Gentrix fits normal windows and open dialogs back into view, down to their minimum size. A window that still fits stays put. The window manager handles maximized and full-screen windows; Wayland controls placement. Display changes do not request a PTY resize.

Right-click a terminal and choose **Float this pane**, or press `F6` then `F` for the active pane. Repeat or choose **Dock** to return it to its place. Every pane can float, even the only pane in a tab. Drag the header to move, or drag an edge or corner to resize. Escape cancels a drag. For keyboard control, press `F6` then `Shift+F`, use arrows to move or Shift+arrows to resize, and Enter to return to the terminal. Selecting a float raises it. Zoom, narrow layouts, minimizing and moving to a new tab preserve its position. Splitting beside a floating pane docks it when the split is confirmed.

Search → Actions and profile bindings use the same controls: `pane.float`, `pane.moveFloat`, `pane.minimize`, `pane.minimizeAll`, `pane.restoreAll`, `pane.emphasize` and `pane.undoSizes`. These affect only this window. If all panes are minimized, use Actions or focus the tab and press U. `pane.rotate` and `pane.transfer` open reviews for shared layout changes.

Drag the pane grip onto another tab, choose **Move pane to tab…** from the terminal menu, or press `F6` then `T`. Choose a new tab for a split, or choose a pane and side in another open tab in the same space and project. Review both layouts before moving. Moving the last pane removes the empty source tab; unpin it first. Escape cancels. This placement changes in all windows, but the running job and input owner stay the same. If the result is uncertain, inspect the operation ID in **Operations** rather than moving again.

Choose **Move and follow** to focus the pane at its confirmed destination. **Move only** keeps you on your current work. If the pane you’re typing into moves, input pauses here instead of going to its replacement. Select a pane or press `F6` to continue. Both choices use the same shared move; only this window’s focus differs. A newer gesture wins over either choice.
Right-click a terminal and choose **Minimize pane in this window**, or press `F6` then `N` for the active pane. `Shift+N` on the tab minimizes all panes, including the last one. The remaining splits expand. This keeps jobs, selections and input grants in place; it does not Park the tab or change other windows.

Choose a pane on the minimized strip or open its count menu to see all of them. **Updated** means the view changed while hidden. **Finished** and **Offline** are separate states. Drag **Move** to a corner, click it to cycle, or focus it and use arrow keys. **Restore all** or `F6` then `U` restores the split layout. Jumping to an exact pane from Search restores just that pane.

The keeper continues reading output and answering terminal queries while a pane is hidden. [Window rendering](#adjust-rendering-in-this-window) limits how often busy hidden panes update, so intermediate titles can be skipped. Showing a pane resumes live updates without replaying input or leaving Review.

`gentrix reconnect BOOT KEEPER` uses the two IDs from `layout.instance` in a prior `gentrix tabs` result. It can restart a missing node and read the current layout, but never starts a keeper, launches a shell or requests a writer. A different boot or keeper is not a continuation.

Tabs and splits opened elsewhere appear automatically. They start as views in this window: **Request input** asks for a writer without taking it from another client. Layout updates wait for composition, menus and reviews to finish. If the node stops, **Refresh** reconnects the layout and disconnected terminals; **Reconnect view** checks a single terminal. Both can start a missing node, never a keeper or a job. Held output stays held. Leave Review before requesting input again. A read-only window or a view with unconfirmed input stays read-only; nothing is resent. A replacement keeper needs a new window.

A broken underline marks a tab with offline views, even before you open it. The tab’s description lists the affected pane IDs. **No frame received** means the workspace couldn’t load the original terminal yet, not that the job exited. **Reconnect view** checks the exact occupant from the layout, even if the first connection failed. It never replays a writer request. A failed view stays marked until a reader connects or an interruption is confirmed.

On a desk with more than 30 panes across spaces (including parked tabs), an ordinary initial window asks for input only on the first open tab’s root. Other new views load when shown. Choose **Request input** to type. Hidden readers can disconnect without ending jobs; returning checks the original keeper and terminal before showing new output. Review keeps its selection. A writer or size controller keeps its connection when hidden. Already open terminals don’t surrender control if the desk grows. Multiple windows and explicit grants still share the local service limit.

Select the terminal’s **Writer** or **Read-only** button to check who owns input and size. **Refresh** takes a new sample. View IDs identify connections, not people. Each grant has its own generation. `gentrix controls PANE [--target JSON]` reports the exact target, grants, dimensions, output closure and a separate paste observation (`null` when unavailable). It does not attach, capture output or acknowledge an interruption.

**This view** compares the frame displayed in the terminal with the latest frame received by this window. They can differ during Review. **Last full transfer** is the most recent complete screen received, including the initial join. Later updates can change just a few rows. **Last catch-up** records the most recent jump over intermediate frames in this view, not lost input or a gap in saved text. Use **Resources** to check retained history separately. These numbers are local to this view and refresh on request.

If the connection or terminal owner is lost, **Cached frame** marks the screen left in the pane. The program caret disappears; you can still select text in Review. **First shown** is when this view first displayed that frame, not when the program wrote it or when contact was lost. Open **Terminal controls** or choose **Refresh** there to check its age, including time asleep. A held screen keeps its own time even if newer output arrives. Reconnecting to the same frame does not make it newer.

To let another window type, finish or clear any draft inside the program first. Leave Review, open **Writer**, confirm the draft check and choose **Release input**. Wait for confirmation. The program and size controller stay in place. This does not select a successor: use **Request input** or **Resume input** in the intended window. A voluntary release stays in effect through Park and Recover in this window until you explicitly request input. Closing the review alone changes nothing.

Keep the desktop executable alongside `gentrix` and `gentrix-node`. To attach just to named panes, use `gentrix-qt PANE...`. Use `--read-only` to observe without opening a job. `F6` focuses the strip. Arrows explore, `Ctrl`+Left/Right reorders this window, Enter selects. `Ctrl+Shift+S` enters text selection, `Ctrl+Shift+C` copies, Escape returns to input. `Ctrl+Shift+W` closes the window, not the jobs.

Workspace tabs follow the last focused pane’s reported title (`App · …`) when available. It is untrusted program text, not an address. Missing, unsafe or oversized titles fall back to **Terminal**. Right-click **Rename tab…**, press `F6` then `F2`, or bind `tab.rename` to set a fixed name of up to 50 characters in this window. Clear it to follow the active pane again. Names can repeat. The outer window title stays address-based.

To distinguish individual splits, focus one and choose **Name pane in this window…** from the tab menu or Actions (`pane.alias`). The alias follows the pane when it moves. **Search** and **Projects** match it even under a fixed tab name. On the strip, a fixed tab name wins, then the active pane’s alias, then the program title. Clear the alias and save to remove it. Aliases use the same 50-character limit as tab names. Neither changes the shared purpose, `label:` lookup or layout. Closing the window forgets both.

**Tab icon** in Rename tab adds a shape beside the live map, even with **Maps only**. Changing just the icon keeps the current naming rule. **More tabs** and screen readers identify the shape. It follows the tab in this window, not its position or another tab with the same name. Choose **No icon** to remove it.

In **Rename tab**, press and release Enter to save. If the text changes or another dialog opens during a press, check the name and press again. A fixed name needs more than spaces, combining marks or joiners alone. Control and direction marks aren’t allowed. Enter during text composition doesn’t save the name.

When tabs overflow, the arrows count partly or fully hidden tabs on each side. Click an arrow, scroll over the strip, or hold a dragged tab over an arrow to reveal more without switching terminals. A long tab fits between the arrows. With short IDs enabled, the name shortens first. Resizing keeps the tab you explored in view. `F6` then Home or End explores the first or last tab. `F6` then `M` opens **More tabs**. The list keeps its order while open. In either view, release Enter or Space to open the focused tab. Moving focus or losing the tab during the press cancels the choice rather than opening a different job.

If another window changes a tab’s splits, **More tabs** marks its preview **Updated**. A press already in progress on that tab is cancelled. Review the new layout and press again. A change to a different tab doesn’t cancel your choice.

While **More tabs** is open, its screen-reader description tracks the strip’s current hidden counts as you resize. A change to the highlighted layout or loss of the highlighted tab is announced without its name or ID. An unavailable row retains the original ID for inspection but can’t be opened or copied.

Left and Right follow the displayed tabs, including on a mirrored horizontal strip. When dragging a tab, wait for the insertion line before releasing. Releasing before the line appears or pressing another mouse button cancels the move. If another tab takes its place, move the pointer to choose a new destination. If the held tab or marked tab leaves the space, the drag is cancelled.

**Settings → Tabs** previews the strip using the current draft. Choose top, bottom, left or right. Stretch horizontal tabs evenly or use their natural widths. For a vertical strip, set its preferred width (140–400 logical pixels). Tab text can be 75–150% of the system size. Restore defaults changes the preview; **Review changes** and **Apply** publish it.

- Choose a name with its short ID, the name alone or just the tab’s current position. Moving or pinning a tab changes its position, not its identity. **More tabs** and selection reviews retain names and IDs. Screen readers get the full name and short ID even in position mode. The description includes the position, tab count, title source and full ID.
- **Smart name and ID** (`tab_labels="smart"`) keeps the short ID and removes common leading spinner frames from live titles. A shell name like `bash`, a title starting with `/`, `~/`, `./` or `../`, or a title containing `@` shows as **Terminal**. Fixed names stay literal. This reduces changes on the strip and in its spoken label, not exposure: **More tabs**, Rename and Search still use the original title.
- **Maps only** (`tab_labels="maps"`) hides the text on each tab. Mini maps and Detailed maps still follow the live splits. Hover for the full name, use `F6` then `M` to compare named tabs, or hold a shortcut modifier for position hints. Screen readers keep the name and ID.
- Select status items and move the most important ones up. Open tab, open pane and parked tab counts refer to this space only. The clock shows local time. Narrow the window to move lower priorities into overflow. Leave all items unchecked to hide optional status. The machine, warnings and **Review…** for saved launch reminders remain available separately.
- **View mode** and **Pane position** follow the active tab in this window, even when the tab strip is hidden. View shows **Zoomed** for explicit zoom, **Compact** when only one pane fits, otherwise **Tiled** or **Floating** for the active pane. Position follows the same order as Next pane, skipping minimized panes. **All minimized** is different from **No tab** in an empty space. Neither has an active pane.
- **Park reviews** shows how many timed holds are due in this space. `1/2 due` means one of two deadlines has passed. Unlimited holds count toward **Parked tabs**, not the fraction. **No deadline** means all holds here are unlimited. **No holds** means none are parked here. **Check time** or **Check holds** means the count is unavailable. Refresh the desk to check again. The **Parked** button still flags due tabs across all spaces. Deadlines never end work.
- `gentrix config tab-display tab_labels=position status_order=view,position,reviews,parked,panes,clock < draft.toml` stages those choices. Use `status_order=` to clear the list.

Set visibility to always, multiple tabs only, hover, or hidden. **F6** or **Tabs · F6** reveals even a lone or hidden strip. With hover, point at that button without clicking. Escape returns to the terminal or Focus reader. The machine label, workspace actions and warnings remain available. On a vertical strip use Up/Down, Ctrl+Up/Down or the arrow controls above and below. Sideways scrolling skips vertical tabs.

For a file-based edit, `gentrix config tab-display tab_edge=bottom tab_fill=even tab_visibility=multiple < draft.toml` returns a proposed `source` without saving. See `[navigation]` in `examples/gentrix.toml`. Set `tab_wheel` to `"standard"` (default), `"deliberate"`, `"fast"` or `"off"`. This changes only the workspace tab strip, not terminal scrolling.

Hide or show the workspace rail with the arrow beside Gentrix, `F6` then `S`, or `leader s` (`sidebar.toggle`). Drag its divider or focus it and use Left/Right. Escape cancels a drag and double-click restores the default width. Width and visibility belong to this window. Narrow windows fold the rail and move excess commands into **Actions**. The header shows the current machine and space, even when exploring other rows or folding Spaces. Hover for the full names and space ID. `Ctrl+Shift+P` still opens Search.

When a focused command moves into **Actions**, keyboard focus follows it to the menu button. Widen the window while focus is still there to return to the command. If the row changes or you switch tasks during a menu choice, open **Actions** again before choosing.

If the split layout no longer fits, this window shows one pane at a time. **Previous pane** and **Next pane** cycle through the layout, as do `leader [` and `leader ]`. Direction keys mapped to pane navigation also cycle in this view. Widen the window to restore the dividers. Explicit zoom stays on until you restore it. Crossing into or out of the single-pane view cancels an open split preview, not the running jobs.

**Find** (`Ctrl+Shift+F`, binding `terminal.find`) holds this pane and reads retained history for that exact screen. Enter and Shift+Enter step through matches without sending input. `Ctrl+Shift+C` copies the selected match with its original case. Both search and copy join soft wraps but preserve real line breaks. Escape closes Find, F3 and Shift+F3 still step through completed results, and Escape again resumes live output. If the frame changed before paging finished, Find reports screen-only results rather than mixing snapshots. Alternate screens never include primary history.

Find starts with literal text and **Smart case**: uppercase in the query makes case significant. Choose **Match case** or **Ignore case** to override it. **Regex** uses PCRE2 on logical lines: `^error: .+$` finds whole lines and `\n` matches a hard line break. It counts nonempty, non-overlapping matches. Narrow the pattern if it exceeds the work limits or 65,536 matches. No partial count is shown. The query and options stay private to this pane and window.

In **Review** or a read-only view, `Ctrl+A` selects the held screen and its retained history. Right-click for the same action. Check the scope below the pane before copying: earlier rows may have been lost, a changed frame limits selection to the screen, and an alternate screen never includes hidden shell history. `Ctrl+A` in live input still goes to the program. Reopening Find recalls the last query for this pane in this window.

Double-click a word or path, or triple-click a logical line. Drag to extend by the same unit. In **Review**, `Alt+W` selects a word and `Alt+L` selects a line across soft wraps. **Copy…** (`Alt+P`) previews the held selection, including indentation and hard line breaks. You can insert breaks at soft wraps, remove trailing spaces or change the final newline. `Ctrl+Shift+C` still copies the displayed selection directly. Neither action reads a newer screen or tries to identify a shell prompt.

Right-click **Capture output…** or press `Alt+P` in Review, even without a selection. Choose the selection, the entire held screen grid, the grid before the program's visible cursor (excluding its cell), or retained history plus the grid. Moving the Review cursor does not change the program cursor. If the frame expires before history arrives, choose the grid explicitly. Check for earlier output loss: this is displayed text, not a recording of terminal bytes. Alternate screens exclude primary history.

Copy is plain text by default. Choose **Styled HTML** in the preview to include the displayed colors and emphasis alongside the same plain text. The preview reflects your wrap and whitespace choices. Text that looks like markup stays literal; the clipboard includes no embedded images, links or terminal control sequences. Choose the format again after changing scope. If an older host or a size limit prevents a complete style read, plain text remains available rather than mixing styled and unstyled rows.

**Last marked command** and **Last marked output** use the most recent completed OSC 133 prompt, input, output and end marks (`pane.marked`). The CLI equivalents are `gentrix capture PANE --command` and `gentrix capture PANE --output`. They join soft wraps and preserve hard line breaks, including a final newline at a marker. These are the cells still displayed or retained between guest marks, not a transcript, shell history, hidden command metadata or proof of execution. A new running command, missing marks, lost endpoints, reflow, an alternate screen or an expired frame can make a range unavailable. Each range is limited to 512 physical rows, 131,072 grid cells and 64 KiB of cell text; there is no partial copy or fallback to another command.

For a rectangle, Alt-drag or enter **Review**, position the cursor and press `Alt+R`. Use arrows to extend. Copy includes every touched cluster in full, even if the edge crosses a wide character. Rows stay separate; short rows aren't padded. Escape clears the rectangle first. Older hosts without `viewport.cells` still support ordinary text selection.

Right-click a character → **Inspect link…** or position the cursor in **Review** and press `Alt+I`. This reads the explicit OSC 8 address, not a guess based on the displayed text. **Copy address** copies the encoded destination without opening it. Treat it as private and untrusted. If output changes before lookup, return to live output and choose the cell again. A loaded address stays pinned while its dialog is open.

`gentrix link PANE FRAME ROW COLUMN [--target JSON]` returns the same address as JSON. Use `frame` from `gentrix list`, zero-based screen coordinates and terminal columns, not character offsets. Row `-1` is the most recent retained history row. Requires `pane.link`. Only printable ASCII URIs up to 2,048 bytes are returned. Normal viewport, history and capture reads don't include hidden destinations.

For **Keyboard copy**, press `Alt+K` in Review or use the pane menu. The row and terminal column refer to the held output, including available history. Start a motion with a count (`3w`, `20j`, `12gg`). Use arrows or `h j k l`, `w b e` for words (uppercase skips punctuation), `{ }` for paragraphs, `0` and `$` for logical line edges, `gg` and `G` for first and last rows. Page Up/Down move a screen; `H M L` go to its top, middle or bottom.

`f` then a character finds it on this logical line; `t` stops just before it. Use `F` or `T` backwards, `;` to repeat and `,` to reverse. `v` starts a selection including the cursor, `V` selects logical lines, `Ctrl+V` selects a rectangle. Shift+arrows also extend. `o` swaps ends. `y` copies, reports the byte count and returns to Review. Escape cancels a pending motion, then clears the selection, then restores your prior selection and view without copying. Escape again resumes live output.

The desktop displays live palette and RGB colors, text styles and cursor shapes. The keeper encodes keys using the program's current modes, including application arrows and Kitty keyboard disambiguation, repeats and releases. Ordinary shell shortcuts still send control bytes. AltGr and IME commits send text, not synthetic key sequences. When a native scan code is available, releasing Shift first still pairs a key release with its original press. Modifier-only events and physical layout variants are not reported. Hosts without `terminal.key` can still be viewed, but the desktop won't take input control there.

While you compose, the desktop keeps the input-method caret in view, including in right-to-left text. Long compositions scroll within a temporary overlay, not the terminal grid. Choose a candidate before switching panes. Clicking another pane or leaving the window cancels unfinished composition without sending it to either program. A pending dead key also clears on focus changes or entry to Review, even if no accent was visible.

When a program requests mouse reporting, the focused writer sends clicks, drags and wheel steps on its current grid. **Hold Shift before pressing** to select locally or open the pane menu. Shift+Alt-drag selects a rectangle. To keep the mouse local in this pane, Shift+right-click and clear **Send mouse to program when requested**. Review, read-only views and the scrollbar stay local. Releasing Shift mid-drag does not change the recipient. Pixel reporting requires explicit launch cell dimensions; older hosts without `terminal.mouse` keep local selection.

Right-click a live writer outside Review for **shared** terminal actions. Enter cancels the review. From an interactive terminal use `gentrix terminal PANE clear|clear-above|purge|reset`; the CLI must be able to claim input control. A changed frame invalidates the review.

- **Clear view** scrolls visible text, including any prompt, into bounded history. Older rows can be lost. An unfinished command can still run if you press Return, even though it is no longer visible.
- **Clear above prompt** (`clear-above`) erases visible rows above the current prompt in place, **without saving them to history**. It requires a shell-reported OSC 133 primary prompt and input boundary, not a guess from text. Alternate screens, mouse tracking, hidden or wrapping cursors, ambiguous marks and reflow without a fresh prompt are refused. Guest markers describe the display, not the identity or readiness of a program. This action needs the separate `terminal.clear_prompt` capability.
- **Purge retained history** discards scrollback, not the current grid or modes. Neither clear nor purge is available on an alternate screen or midway through a control sequence.
- **Reset terminal** discards both screens, scrollback and incomplete sequences and restores emulator defaults. Use it for stuck modes. The program may need to redraw; its own TTY settings do not change.

None sends input, signals or restarts the job. These actions cannot erase copies, other clients' held output or the shell's command history.

`gentrix describe` lists `terminal.maintain` only when the connected node and keeper both support it. With a compatible older keeper the commands stay unavailable, while existing shells can still be viewed and used. Never restart the keeper to enable a menu action: that would interrupt its jobs.

**Settings → Appearance → Type…** previews terminal text and input methods without a shell connection. Check the resolved face, cell advance and line spacing. Change the font size, adjust **Padding** or resize the preview to see about how many columns and rows fit in the sample, not the live terminal. Type or move the caret to inspect the character just before it (the first character at line start). The preview shows up to eight Unicode values and the font Qt used, including fallback or a missing glyph. Finish composing first. **Use in preview** returns only the font, size and padding to Appearance. Review the draft and apply it to change live terminal views. This does not resize the shared PTY or take control.

`appearance.padding` sets the space inside the terminal frame, in logical pixels (0–32, normally 4). The panel border and its gutter stay in place even at 0. `gentrix config appearance padding=12 < draft.toml` stages the same change. Importing the whole Appearance group resets an omitted padding choice to 4; profiles with no padding setting keep their existing portable intent.

`appearance.font` accepts `"bundled-mono-1"` (Commit Mono, SIL OFL 1.1), `"system-mono"` or an installed fixed-width family. Missing or unsuitable faces fall back visibly to the system fixed font. `appearance.size` defaults to 14 logical pixels. The desktop displays 8–64 px without replacing a saved value outside that range. `gentrix config appearance "font=My Mono" size=20 < draft.toml` stages the same changes. `--local-font` opts into private font names for `config desktop`, `desk` or `tabs`.

On a mapped screen, the caret and input-method popup follow the program’s column even on the second half of a wide character. Review, accessible text and Capture keep the character whole. Text shaping still uses Qt's document layout, not exact cell positioning for every font or script.

The native desktop displays inline Kitty RGB, RGBA and static PNG images on the active terminal screen with `viewport.images`. A late viewer receives the current placements, not replayed terminal output. The terminal’s accessible description reports the number of image placements or says when images were omitted. Review holds both the screen and that description of its images. Find, Copy, Capture and saved layouts do not include image pixels. Programs must send the data directly. Files, temporary files, shared memory, animation playback and sixel are not supported. If no cell size was supplied, placement uses an 8×16 logical cell; terminal size reports still say the physical pixels are unknown.

For Kitty PNG (`f=100`), the keeper accepts up to 4 MiB of encoded data and decodes it to 8-bit RGBA before storage. A single decoded PNG must fit the visible layer limits below. The desktop never opens an image path or decodes the guest’s PNG. Older keepers may support raw pixels only.

The terminal allows 4 MiB of stored images per screen and a 128 KiB Kitty control string. Use chunked transfers. A visible layer can contain 32 placements and 16 distinct sources, each up to 4096 pixels on either side, with 2 MiB of pixel data in total. An unrepresentable layer is omitted as a whole, not mixed with an old image. Older viewers receive the text grid only.

### Relocatable developer packages

After building, use `python3 -B tools/package-linux.py host` and optionally `python3 -B tools/package-linux.py desktop` (Python 3.12+, GNU binutils, pkg-config). Extract the tar files from `target/packages` in the same fresh private directory. The host runs from `bin/gentrix` without Qt. The desktop adds `bin/gentrix-qt` and needs compatible system Qt 6 Widgets, Concurrent, platform plugins and PCRE2-16. Keep the host directory in place while sessions are running; do not install over live executables.

`python3 -B tests/package.py` checks both packages in a disposable home with IPv4/IPv6 sockets disabled via libseccomp. The archives carry hashes and build/dependency inventories for local evaluation. They are not public releases: the [DefraDB workspace license declaration](https://github.com/sourcenetwork/defradb.rs/blob/v0.20.0/Cargo.toml#L43-L50) alone does not qualify the prebuilt kit and its transitive dependencies for redistribution.

## Try the design lab

[Download the project ZIP](https://github.com/shahzadlone/gentrix/archive/refs/heads/main.zip), extract it and open **`design/spaces.html`** in your browser. Keep the folder together. No install, build or account required.

Or serve a clean checkout locally. Start at the repository root so the handbook can reach the example profile and research files:

```sh
git clone https://github.com/shahzadlone/gentrix.git
cd gentrix
python3 lab/serve.py
```

Open **[Spaces + Agents](http://localhost:8080/design/spaces.html)** by default or the [full design lab](http://localhost:8080/design/studio.html). The shortcuts below use this local server. If you opened the ZIP directly, open the matching file in `design/` instead.

| Start here | Try this |
| :--- | :--- |
| [First launch](http://localhost:8080/design/spaces.html#welcome) | Pick **Quiet start** or [Guided setup](http://localhost:8080/design/spaces.html#guided). Choose **Next** to tour a split, Git changes, agent navigation and search without typing. Reopen from **Customize**. |
| [Search with preview](http://localhost:8080/design/spaces.html#search) | Find **Linux checks** and inspect its split on Studio before jumping. Or open [Leader keys](http://localhost:8080/design/spaces.html#leader) and press **A**, then **L**. |
| [Review queue](http://localhost:8080/design/spaces.html#queue) | Filter to **Linux checks**, open the agent, reply and use **Back**. This tab spans machines. [Alerts](http://localhost:8080/design/spaces.html#settings/alerts) adds optional grouped summaries to quiet badges. |
| [Original design review](http://localhost:8080/design/review.html#A1) | Compare the nine earlier alternatives. Post comments and use **Review & copy** to share a recap. Feedback stays in this browser, not the repository. |
| [Full desktop](http://localhost:8080/design/desktop.html) | Inspect the Ridgeline page, review the adjacent agent’s patch, split another browser and follow the live tab map. Customize changes the palette, background and navigation. |
| [New space](http://localhost:8080/design/spaces.html#new-space) | Type “Notes”, switch from Laptop to Studio and create the space there. In the [empty space](http://localhost:8080/design/spaces.html#start), pick Terminal → Host or Bay → shell or agent, Browser, Files or More tools. **Alt+N** opens the same picker. **Machines → Next space** preselects a machine once. |
| [Park a tab](http://localhost:8080/design/spaces.html#shelf) | Keep your default, choose Unlimited like detaching a terminal, or set a custom time for this tab only. Search **All tabs → Parked** to recover it. |
| [Mixed Bay desk](http://localhost:8080/design/spaces.html#bay-desk) | Change the trail in the local browser, type a draft in OMP and park Pulse. Recover the guest shell, agent and browser view together. |
| [Recovery](http://localhost:8080/design/spaces.html#settings/recovery) | Set both timers to 5 seconds and try a new sample Bay. Park the Pulse tab. Search **All tabs → Parked** to recover it, or watch the independent empty-Bay countdown start. The defaults are 600 seconds each. |
| [Bay terminal](http://localhost:8080/design/spaces.html#terminal) · [Split](http://localhost:8080/design/spaces.html#terminal/split) | Start OMP in a Bay. Split beside it, choose Bay again to share it, or choose Host. |
| [Bay defaults](http://localhost:8080/design/spaces.html#bay-settings) · [New Bay](http://localhost:8080/design/spaces.html#bay-new) | Try a machine preference, override it in Gentrix or choose once. Compare immediate edits with the storage cost of a persistent Draft. |
| [Bay console](http://localhost:8080/design/spaces.html#bay-console) · [Command guide](http://localhost:8080/design/handbook.html#bay-console) | Select **Sidebar experiment → Changes** and review `review.txt` before Apply. Try a checkpoint or a separate shell. These are browser examples, not a connection to a real Bay installation. |
| [One prompt, four models](http://localhost:8080/design/spaces.html#crew) | Read the model and effort requests. Press Enter once in Gents. Compare the four native harness assignments in Gather or keep their tabs together in Focus. |
| [Machine map](http://localhost:8080/design/spaces.html#machines) · [Bay handoff](http://localhost:8080/design/spaces.html#bay) | Try a shared tab or move a whole Space. Protect the checkout and non-Git data, resume an interrupted copy and verify the destination layout before hiding the source. [Three ways to cross machines](research/source.md#three-ways-to-cross-machines). |
| Compare tab lifecycles: [A · Close + Undo](http://localhost:8080/design/tabs-undo.html) · [B · Visible shelf](http://localhost:8080/design/tabs-shelf.html) · [C · Working set](http://localhost:8080/design/tabs-working.html) | Write a draft, put Preview away and bring it back. Try pinning, moving, detaching and ending a session separately. These are proposals, not defaults. |
| [Video walkthrough](http://localhost:8080/design/handbook.html#desktop-film) | Jump to a chapter: Gents at 0:11, Parked at 0:40, moving a tab at 0:50, peer messages at 1:02, Files at 1:26, machine links at 1:45 or Bay at 1:51. |
| [Files](http://localhost:8080/design/files.html) · [Changes](http://localhost:8080/design/changes.html) · [Walkthrough](http://localhost:8080/design/file-guide.html) | Keep a preview, compare both sides of sidebar.ts and review a simulated commit. Return from a handbook tab without closing it. |
| [Ask a peer](http://localhost:8080/design/messages.html) | Press Enter in Gents to ask Index rebuild on Studio. Follow the receipt and reply from Pi. Also try “Open a browser on the right” from a normal agent prompt. |
| [Spaces + Agents](http://localhost:8080/design/spaces.html#desk) | Write a draft in Gents. Hover over **Linux checks** to locate the split on Studio. Click to jump, then return to the draft with **Back**. |
| [Gather and Release](http://localhost:8080/design/spaces.html#gather) | Open **Projects → Gather** or use the direct link. Switch from the sidebar reviewers to **Needs you** or **All agents**. Choose individuals, then **Release**. The original layout and draft stay intact. |
| [Focus](http://localhost:8080/design/spaces.html#focus) | Three agents, three machines, initially read-only. **Edit here** takes control if the other view is clean. Leave a draft and try **Clear Focus**. |
| [Arrange panes](http://localhost:8080/design/spaces.html#arrange) | Hold a header and drag to another pane, drag a seam, or click the grip for precise arrangement. |
| [Navigation settings](http://localhost:8080/design/spaces.html#settings) · [Projects](http://localhost:8080/design/spaces.html#projects) · [Inbox](http://localhost:8080/design/spaces.html#agents/inbox) | Preview both tab styles and two agent views. Try them temporarily or save defaults. Open Projects to gather a selection. Inbox marks each sub-agent and reveals its parent in the preview. |
| [Machine map](http://localhost:8080/design/spaces.html#machines) | Find a route, compare Map and List, or turn off local placement for the next run. Existing views stay open. |
| [Compare navigation](http://localhost:8080/design/navigation.html) | Switch between Projects, Sessions, Tasks, Agents and Custom without changing the workspace. **Tune E** adjusts grouping and detail. **Make default** saves the sidebar view in this browser. |
| [Mixed workspace](http://localhost:8080/design/mixed.html) | Put Gents beside two browsers. Drag a divider, press `Ctrl C` in the agent pane to return to its shell, then resume. |
| [One prompt, four harnesses](http://localhost:8080/design/delegates.html) | Press `Enter` once, then **Tile open tabs**. Write a finding in any child and watch it return to the parent. The lab reads the bullet list; you supply the reports. |
| [Guided review](http://localhost:8080/design/presentation.html) | Start **Play tour**, interrupt with **Discuss**, take notes and return to the original thread. Voice depends on local browser support. |
| [Bring your shortcuts](http://localhost:8080/design/bindings.html) | Preview a tmux, Rex, T3, Orca or Herdr mapping. Review conflicts and export a [TOML profile](design/profiles.md). Imported commands never run. |
| [Appearance](http://localhost:8080/design/themes.html) | Hover to preview a palette. Switch themes without resetting the background. Choose **Panels → Still** to turn off motion. |
| [Visual handbook](http://localhost:8080/design/handbook.html) | Follow illustrated walkthroughs, or press `F1` on a control in the workspace for its guide. |

**In the full design lab:** `Alt T` opens a new tab. `Alt Shift` + an arrow chooses where to split before you pick a tool. `Alt O` searches open tabs by name or ID. Reloading clears study tabs and notes; appearance can persist in browser storage.

<details>
<summary>Watch a 16-second Focus demo</summary>

![Hover to locate an agent, collect reviewers in Focus, take control and return to the original layout](design/spaces-tour.gif)

These are browser captures from the offline study. No agent starts, switches machines or receives your draft.

</details>

## Engineering workbooks

**[Start with the GUI field guide](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-gui-field-guide.html)** · [Offline copy](research/desktop-guide.html) · [Decision record](research/desktop.md) · [Compare Herdr, Rex, T3 Code and Orca](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-gui-field-guide.html#peers)

Rust owns the sessions. Compare **the same four-pane workspace** in Qt Widgets, egui + AccessKit and GPUI. Qt Widgets leads the next engineering build. No production toolkit has been selected.

| Explore offline | What to try in the browser |
|---|---|
| [What to build](research/desktop-campaign.html) | [Decision and limits](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-architecture-decision.html) · [Visible latency](research/desktop-campaign.html#visible) · [Shared agents](research/desktop-campaign.html#dispatch) · [Bay transfer](research/desktop-campaign.html#bay) · [Run the campaign](research/desktop-trial.md#architecture-decision-campaign) |
| [Did it happen twice?](research/desktop-interruptions.html) | [Crash a split](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-interrupted-work.html#allocation) · [Two busy agents](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-interrupted-work.html#pressure) · [Cooperative pane](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-interrupted-work.html#workspace) · [Android return](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-interrupted-work.html#android) · [Replay](research/desktop-trial.md#did-it-happen-twice) |
| [Keep working during a review](research/desktop-live.html) | [Type beside Gents](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-live-workspace.html#workspace) · [Mixed panes](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-live-workspace.html#guests) · [Agent reboot](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-live-workspace.html#power) · [Handset exercise](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-handset.html) · [Replay](research/desktop-trial.md#keep-working-during-a-review) |
| [Three spaces, one runtime](research/desktop-runtime.html) | [Native workspace tour](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-native-runtime.html#workspace) · [Delayed phone approval](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-native-runtime.html#phone) · [Cold boot](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-native-runtime.html#cold) · [Replay](research/desktop-trial.md#three-spaces-one-runtime) |
| [One workspace](research/desktop-slice.html) | [Desktop and phone review](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-one-workspace.html#review) · [Lost reply](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-one-workspace.html#cut) · [One tap, two deliveries](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-one-workspace.html#wire) · [Replay](research/desktop-trial.md#one-workspace) |
| [Who can act?](research/desktop-ownership.html) | [Tool approvals](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-who-can-act.html#gents) · [Concurrent writes](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-who-can-act.html#receipt) · [Terminal history](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-who-can-act.html#terminal) · [Try the phone check](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-who-can-act.html#field) · [Replay](research/desktop-trial.md#who-can-act) |
| [After a restart](research/desktop-resumption.html) | [Fork a Gents conversation](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-after-a-restart.html#gents) · [Recover a note on Android](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-after-a-restart.html#phone) · [Compare storage](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-after-a-restart.html#receipt) · [Inspect Unicode and history loss](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-after-a-restart.html#terminal) · [Replay](research/desktop-trial.md#after-a-restart) |
| [Session continuity](research/desktop-session.html) | [Resize Vim](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-session-continuity.html#terminal) · [Recover the Gents reader](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-session-continuity.html#guest) · [Follow an Android note after a lost reply](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-session-continuity.html#phone) · [Replay](research/desktop-trial.md#session-continuity) |
| [Workspace limits](research/desktop-frontier.html) | [Check the next terminal write](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-limits.html#terminal) · [Explore Gents GUI](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-limits.html#gents) · [Interrupt an authenticated read](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-limits.html#phone) · [Replay all five](research/desktop-trial.md#workspace-limits) |
| [One live workspace](research/desktop-joined.html) | [Follow the native window](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-joined-workspace.html#workspace) · [Interrupt Gents review](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-joined-workspace.html#review) · [Read without the desktop](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-joined-workspace.html#handoff) · [Run on Linux](research/desktop-trial.md#joined-workspace) |
| [Integration trials](research/desktop-advance.html) | [Try two views of one approved row](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-integration-trials.html#sdk) · [See the terminal selection](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-integration-trials.html#surface) · [Follow a lost phone reply](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-integration-trials.html#roam) |
| [Native workbench](research/desktop-workbench.html) | [Open a CSV beside a real shell](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-native-workbench.html#studio) · [Share one row with a phone reader](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-native-workbench.html#phone) · [Recover from DefraDB](research/desktop-workbench.html#catalog) · [Run on Linux](research/desktop-trial.md#native-workbench) |
| [Workspace rehearsal](research/desktop-dress.html) | [Scrub docking and parking](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-rehearsal.html#studio) · [Compare installs and updates](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-rehearsal.html#shipping) · [Follow a phone handoff](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-rehearsal.html#phone) |
| [One terminal, three windows](research/desktop-surface.html) | [Compare live clients](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-native-terminal-surface.html) · [Switch panes mid-word](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-native-terminal-surface.html#input) · [Recover a Gents renderer](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-native-terminal-surface.html#guests) |
| [Workspace specialization](research/desktop-specialization.html) | [Compare all 16 builds](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-specialization.html#decision) · [Follow a draft through a crash and interrupted park](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-specialization.html#workspace) · [Take over from a phone](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-workspace-specialization.html#phone) |
| [GPUI revisited](research/desktop-gpui.html) | [Try the phone-to-home walkthrough](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-gpui-revisited.html#phone) or [scrub a GPUI workspace](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-gpui-revisited.html#workspace). See why one Park click vanished and another triggered Recover. |
| [Native controls](research/desktop-controls.html) | [Explore 16 independent builds](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-native-controls.html#studio) from Source to Inbox, resize, park and return. [Change the requirements](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-native-controls.html#decision) to see which candidates remain. |
| [Living workspace](research/desktop-engineering.html) | [Scrub a real park and return](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-living-workspace.html#tour), inspect Gents and Pi Roam panes, then compare motion and typing across all 15 candidates plus an independent Qt Quick build. |
| [Session engineering](research/desktop-foundations.html) | [Choose a failure](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-session-engineering.html#fault). Follow two shells through controller loss, examine a virtual power cut and compare the terminal engines and both catalogs. |
| [Desktop qualification](research/desktop-crossing.html) | [Compare the input paths](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-desktop-qualification.html#compare) for a moving window, screen reader, composed text, installation and rollback. |
| [Workspace endurance](research/desktop-endurance.html) | [Scrub the recorded traces](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-workspace-endurance.html#timelines). Compare memory and response times, inspect failed interactions and see how one keypress can arrive twice. |

## Inside Gentrix

- **[What we’re building first](design/build.md)** — leave a shell mid-command, replace the coordinator and finish it once. [Runtime design](design/runtime-v1.md) · [Gents navigation](research/gents-navigation.md) · [Gents sessions](research/gents-session.md) · [Herdr comparisons](research/peer-benchmarks.md).

- **[Interaction decisions](design/decisions.md)** — selected defaults, small behaviors to preserve, open questions and regression walkthroughs. [Studio](design/decisions-studio.md) · [Sessions and machines](design/decisions-sessions.md).
- **[Interaction design](design/product.md)** — how a shell grows into a workspace, what gets attention and how tools behave on smaller screens.
- **[Master requirements](FEATURES.md)** — 89 workflow groups. The [landing map](design/landing.md) connects each one to a surface, dependencies and acceptance scenarios.
- **[Technical decisions](PLAN.md#technical-planning-baseline)** — a Gentrix-owned Rust runtime, engineering prototypes first. [Architecture research](research/architecture.md) · [Runtime contract](design/architecture.md) · [Platforms and clients](research/platforms.md).
- **[Implementation plan](PLAN.md)** — eight stages, acceptance scenarios and proposed performance gates.
- **[Source stack review](research/source.md)** — where Gents, Bay and Defra fit, and why terminal byte transport stays separate from durable catalog data.

<details>
<summary>Earlier GUI studies · demonstrations, offline copies and reproduction instructions</summary>

- **[Does a quiet pane stay sharp?](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-display-scaling-and-accessibility.html#compare)** Compare 15 desktop clients, [interrupt a zoom](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-display-scaling-and-accessibility.html#zoom) and [inspect look-alike agent titles](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-display-scaling-and-accessibility.html#stream). Includes native Wayland scale changes, accessibility events and stalled GPU readers. [Offline report](research/desktop-adaptation.html) · [Methods](research/desktop-trial.md#desktop-adaptation).
- **[Undo a park halfway through](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-interruptions-and-undo.html#motion)**. Scrub the measured frames, switch clients and compare three ways back. [Seven studies across 15 clients](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-interruptions-and-undo.html#compare) cover interrupted gestures, keyboard focus, guest previews, graphics memory, terminal history and agent recovery. [Offline report](research/desktop-assurance.html) · [Reproduce](research/desktop-trial.md#desktop-interruptions).
- **[Which agent got your click?](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-input-and-draft-resilience.html#hit)** Replay a split in motion. [Compare all 15 clients](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-input-and-draft-resilience.html#compare) through Pinyin input, GPU buffer reuse, parking, lost terminal windows and interrupted agent delivery. [Offline report](research/desktop-resilience.html) · [Reproduce](research/desktop-trial.md#desktop-resilience).
- **[Can a late key reach the wrong agent?](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-workspace-handoffs.html#handoff)** Replay a switch, a round trip or a park. [Compare 15 hosts](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-workspace-handoffs.html#compare) through a frozen window, interrupted save, file review and terminal recovery. [Offline report](research/desktop-proof.html) · [Reproduce](research/desktop-trial.md#workspace-handoffs).
- **[Where did the next keystroke go?](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-workspace-continuity.html#compare)** Compare 15 desktop clients, [replay a Gents crash](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-workspace-continuity.html#checkpoint) and see why a parked browser can still burn CPU. [Offline report](research/desktop-continuity.html) · [Reproduce](research/desktop-trial.md#workspace-continuity).
- **[Try Prism](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-live-composition-deadlines.html#prism)** — scrub the shader, [compare typing deadlines](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-live-composition-deadlines.html#explore) and inspect two live panes through a renderer crash. [Offline report](research/desktop-composition.html) · [Reproduce the experiments](research/desktop-trial.md#live-composition).
- **[Try the motion desk](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-motion-and-input.html#studio)** — fold a tab into Parked, reverse it mid-flight, compare permanent endings and trace the cursor. Inspect native editors, screen-reader output, GPU surfaces and stress failures across 15 hosts. [Offline HTML](research/desktop-effects.html) · [Reproduce](research/desktop-trial.md#motion-and-interaction).
- **[One desk, fifteen hosts](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-fifteen-host-comparison.html)** — compare 45 workspace captures, switch between structured text, Gents components and a Pi Roam bridge fixture, and inspect the cost of a renderer failure. [Offline HTML](research/desktop-matrix.html) · [Replay](research/desktop-trial.md#native-workspace-matrix).
- **[Beyond the shell · 15 presenters, five integrated hosts](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-gents-composer-integration.html)** — resize two real Gents composers above Vim, lose a renderer and see which drafts return. Compare optimized input, accessible rows, Bay recovery and resident memory. [Offline HTML](research/desktop-wide.html) · [GUI pane contract](design/gui-panes.md) · [Methods](research/desktop-trial.md#wide-desktop-trials).
- **[Under load · five desktop clients](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-failure-trials-under-load.html)** — unplug a virtual display, follow a missing keystroke and see why a verified Bay clone is safer than an early handoff. Includes crash recovery, accessible input and repeated load measurements. [Offline HTML](research/desktop-fieldwork.html) · [Reproduce](research/desktop-trial.md#desktop-fieldwork).
- **[What survives? Three workspace trials](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-workspace-transfers.html)** — replay a changed JSON selection, a live divider drag and an interrupted Bay snapshot download. See which drafts survived across five desktop clients. [Offline HTML](research/desktop-workflows.html) · [Reproduce](research/desktop-trial.md#five-client-workflows).
- **[Beyond the terminal](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-semantic-pane-selection.html)** — try the selection handoff and compare Electron, GPUI, GTK 4, Qt Quick and Rune over 150,000 rows. All five [remain in evaluation](PLAN.md#desktop-experiment-policy). [Standalone HTML](research/desktop-panes.html) · [investigation tabs](design/decisions-sessions.md#s07c--investigation-tabs).
- **[Runtime and desktop experiments](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/recovery/gentrix-desktop-recovery-runtime-and-storage.html)** — kill a Rust control process, compare SQLite and DefraDB.rs at six crash boundaries, inspect 144 GPUI drags and follow misplaced Pinyin input. [Standalone HTML](research/desktop-next.html) · [reproduce](research/desktop-trial.md#runtime-and-desktop-follow-up).
- **[Desktop and browser comparison](research/desktop.md)** — earlier [Linux experiments](research/desktop-trial.md) with Rune + CEF, Electron, GTK + WebKitGTK, Qt Quick + WebEngine and five terminal profiles.
  **Download and open offline:** [decision brief](https://github.com/shahzadlone/gentrix/raw/refs/heads/main/research/desktop-brief.html) · [full interactive report](https://github.com/shahzadlone/gentrix/raw/refs/heads/main/research/desktop-lab.html). Replay the measured divider motion, inspect captures and export the samples. Each HTML file stands alone.
- **[Desktop field trials](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-wayland-input-trials.html)** — move a workspace between Wayland outputs, follow a misplaced character across terminals, inspect browser downloads and compare six load traces. Includes offline upgrades, rollback and licensing. [Download the standalone report](https://github.com/shahzadlone/gentrix/raw/refs/heads/main/research/desktop-qualification.html) · [Reproduce](research/desktop-trial.md#desktop-qualification).
- **[Browser boundaries](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/interaction/gentrix-desktop-interaction-browser-pane-boundaries.html)** — scrub through 252 measured drags, compare live layout with a resize preview and see what happens when a browser renderer stops. [Download for offline use](https://github.com/shahzadlone/gentrix/raw/refs/heads/main/research/desktop-boundaries.html) · [Reproduce the experiments](research/desktop-trial.md#browser-boundaries).
- **[Three working desktop prototypes](research/desktop-trial.md#integrated-workspace)** — [open the interactive comparison](https://raw.githack.com/shahzadlone/notes/main/artifacts/gentrix/desktop/evaluation/gentrix-desktop-evaluation-qt-electron-rune-prototypes.html) or [download one offline file](https://github.com/shahzadlone/gentrix/raw/refs/heads/main/research/desktop-prototypes.html). Follow the same Vim buffer, unsent Codex prompt and two browser drafts through Qt Quick, Electron and Rune. See what survives parking versus replacing the desktop.

</details>

## Weave

The three strokes of the Gentrix **G** double as a motion system. The workspace mark rests after entry. Tool tabs keep their own identities.

| Stitch · opening | Signal · activity | Orbit · waiting |
| :---: | :---: | :---: |
| <img src="design/marks/stitch.svg" width="76" alt="Three strokes draw the G"> | <img src="design/marks/signal.svg" width="76" alt="A pulse follows the strokes"> | <img src="design/marks/orbit.svg" width="76" alt="Two arcs orbit the G"> |
| [SVG](design/marks/stitch.svg) · [GIF](design/marks/stitch.gif) | [SVG](design/marks/signal.svg) · [GIF](design/marks/signal.gif) | [SVG](design/marks/orbit.svg) · [GIF](design/marks/orbit.gif) |

[Motion kit](http://localhost:8080/design/marks.html) · [Weave SVG](design/marks/weave.svg) · [512 px icon](design/marks/weave.png) · [Static banner](design/marks/gentrix.png)

## Research ledger

The [interactive feature map](http://localhost:8080/design/feature-map.html) connects **1,053 evidence records** to design decisions: 514 Include, 281 Adapt, 237 Gate and 21 Avoid. These are not counts of shipped features. Browse the [four-product master index](FEATURES.md#four-product-index), search a capability or open [the Rex selection example](http://localhost:8080/design/feature-map.html#R156). Expand **behavior and limits** to compare the evidence with the Gentrix design. Each [inventory row](inventory.csv) links back to its source. The export includes those references and can list the same record under multiple workflows.

<details>
<summary>Sources, video coverage and limits</summary>

| Evidence | Numbered feature / constraint records | Video reviews | What to read first |
|---|---:|---:|---|
| [T3 Code](research/t3.md) | 292 | 10 | T189–T198 [video crosswalk](research/comparisons.md#tv03--full-walkthrough-crosswalk); T43–T62 turn control; T91–T101 review; T120–T152 remote; T199–T216 routes; T217–T292 provider, handoff, preview and mobile details |
| [Orca](research/orca.md) | 331 | 10 | O01–O27 workspaces; O86–O117 agents; O118–O147 orchestration and bots; O221–O331 terminal, editor, devices, phone, skills and job recovery |
| [Herdr](research/herdr.md) | 246 | 17 | H27–H39 status; H65–H88 core; H89–H139 desktop; H159–H197 desktop panels and machines; H198–H246 TUI navigation, input, agents and resume |
| [Rex](research/rex.md) | 184 | 14 | R06–R12 mirroring and parking; R32–R38 undo; R56–R62 restore; R73–R83 host-aware conveniences; R84–R109 control; R141–R157 [the Rex test](FEATURES.md#the-rex-test); R158–R184 service and client details |
| [Additional comparisons](research/comparisons.md) | — | 3 | [T3 vs Orca: 31:53 walkthrough and navigation audit](research/comparisons.md#c3--t3-code-vs-orca-after-a-month); runtime vs worktree vs chat; compositing vs mirroring. TV04 and TV09 in the T3 dossier also compare products and are counted only there. |

**Source deep dives:** [Herdr](research/herdr-audit.md) · [Orca](research/orca-audit.md) · [T3 Code](research/t3-audit.md) · [Rex](research/rex-audit.md). These follow existing records down to file trees, Git review, peer delivery and agent-controlled layouts. The [agent and recovery cases](PLAN.md#agents-and-human-attention) distinguish message receipts from work completion, stopping a wait from stopping an agent, and reachable reviewers from the full requested roster. Rex evidence is limited to published contracts and public adapter source. The desktop exercises use in-memory examples, not a real repository or agent transport.

**Engineering studies** (separate from the feature counts): [Herdr, Orca, T3 and Rex](research/workbenches.md) · [tmux, Zellij, WezTerm and shpool](research/multiplexers.md) · [Ghostty VT and alternatives](research/terminal-engines.md) · [Gents, DefraDB and Bay](research/integrations.md). Source inspection and small host experiments are not product benchmarks.

**Method and limits.** The 54 reviewed videos include 53 YouTube recordings and RV15 on X. Review used time-distributed decoded frames and available captions/transcripts, chapters and selected detail frames, not uninterrupted audiovisual playback. OV08, OV10 and HV15 lacked usable captions. RV14 is a separate inaccessible livestream, not counted. [Rex RV01–RV06](research/rex.md#video-evidence) are six Mitchell Hashimoto YouTube uploads; RV07 is an interview and RV15 is his X post. Each dossier has video IDs, evidence levels, links and observations. Public docs, changelogs, releases, published protocols and available code anchor the claims. The Gentrix lab does not benchmark the competing commercial products. Source revisions can be ahead of releases; comparisons can lag current features. This is a broad, dated inventory, not proof that every undocumented option or future behavior has been discovered.

</details>

<details>
<summary>Rebuild the map, render the artwork and run the small experiments</summary>

For a new source record, append a numbered row in `research/<tool>.md`, add the same ID to `inventory.csv` with the dossier line and HTTPS references, update the family ranges in `FEATURES.md` and record the choice in `design/decisions/<tool>.json`. Map new requirements and scenarios through `design/landing.md` and `PLAN.md`. Run `python3 lab/build_map.py`, then `python3 lab/build_map.py --check` to check dossier locations, crosswalks, coverage, dependency order, scenario IDs and freshness. To regenerate the artwork from Weave and the bundled fonts, install `rsvg-convert` and run `uv run lab/weave.py`.

The [example profile](examples/gentrix.toml) shows portable navigation, appearance, bindings and layout settings.

```sh
python3 lab/probes.py
python3 lab/interleavings.py
python3 lab/continuity.py
```

Six checks cover actual Linux PTY descriptor lifetime, Git worktree file/registry behavior, loopback port collision and profile comparison/validation. The finite model covers 12 competing decision orderings and 1,024 snapshot cut/chunk split pairs. The ID-only model accepted conflicting or stale effects in all 12 cases; the serialized revision check admitted none of those invalid outcomes. The replay model preserved the original bytes and refused a gap. These are bounded design results, not measurements of a production terminal, real peer consensus or two physical machines. See [experiment limits](PLAN.md#experiments-supplied-in-this-project).

Three [continuity probes](research/platforms.md#what-was-measured) exercise pending terminal input, a stalled viewer during output and a stale SQLite decision. They test OS and database behavior, not an implemented Gentrix host.

The [paired catalog experiment](research/integrations.md#paired-catalog-probe) runs the same edits, conflicts and forced restarts against SQLite and a released DefraDB.rs library. Includes artifact verification, first measurements and remaining decision gates.

</details>
