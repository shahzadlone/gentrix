Object.assign(guides, {
  A01: {
    q: 'Can I open a shell here without setting up a project or an agent?',
    tip: 'Start in the current folder, open a scratch shell or rejoin a running terminal without signing in.',
    how: 'Launch Gentrix from the directory you want, or choose a folder or Scratch in the launcher. Check the machine, folder and shell profile before opening the prompt. Dismiss the shortcut hint to get straight to work; no network, Git repository or model is required. To pick up a running command, select its existing terminal instead of starting another shell.',
    demo: 'Start on studio · offline',
    rows: [['Current folder', '~/Ridgeline'], ['Profile', 'Local zsh · no agent'], ['Already running', 'Trail preview · pane 7']],
    actions: [
      ['Open shell here', 'New prompt in ~/Ridgeline', 'A fresh zsh shell opens beside the running preview. The shortcut hint sits above the prompt, outside the input line.', 'Dismiss hint', 'The prompt keeps focus. Open Shortcuts from the menu whenever you need the key list again.'],
      ['Rejoin pane 7', 'Trail preview is still running', 'The existing terminal shows the last request to localhost:5173. There is no second server or new prompt.', 'Return to launcher', 'The preview keeps running on studio. Choose Open shell here for a separate prompt in the same folder.']
    ]
  },
  A02: {
    q: 'How do I bring in an existing checkout if some of its old paths have moved?',
    tip: 'Preview imported roots and conversations, repair missing links and adopt existing checkouts without rerunning setup.',
    how: 'In the sidebar, choose Add project and pick an existing folder, start a background clone or import a project map. Review the source, proposed names, roots and unsupported fields before saving. Relink missing folders or save just the matched entries and return to the import for the rest. A copied conversation is for reading, not an exact session resume; adoption never runs setup for you.',
    demo: 'Import Ridgeline from a project map',
    rows: [['Matched root', '~/Ridgeline · studio'], ['Missing checkout', '~/old/trail-hero'], ['Conversation', 'Bay Draft · transcript only']],
    actions: [
      ['Locate trail-hero', 'One checkout matches the branch', 'The folder ~/work/trail-hero contains feat/trail-hero on studio. Compare it with the missing path before changing the map.', 'Use this folder', 'Both roots are ready to save. The original path stays in the import details so you can correct the match before saving.'],
      ['Save matched root only', 'Ridgeline added without setup', 'Only ~/Ridgeline appears in the sidebar. The missing checkout and its transcript remain in the import report.', 'Resume import', 'The report reopens at the unresolved path. Ridgeline is already linked, so saving the remaining entry will not add it again.']
    ]
  },
  A03: {
    q: 'How do I start a task without creating a second checkout by mistake?',
    tip: 'Review the machine, agent, base and workspace before starting; fix a branch conflict without losing your draft.',
    how: 'Choose New task, describe the work and optionally attach a ticket or pick a preset. Expand the target to check the machine, agent, isolation, base and suggested branch. If the branch is in use, inspect its task or edit the draft before choosing Create. For queued starts or model comparisons, check each destination separately.',
    demo: 'New task · Trail page redesign',
    rows: [['Intent', 'Tighten the hero spacing · RID-42'], ['Target', 'studio · Gents · new worktree'], ['From main', 'feat/trail-hero · in use']],
    actions: [
      ['Inspect existing task', 'Trail hero already owns this branch', 'Task T42 has feat/trail-hero checked out at ~/work/trail-hero. Its preview is running; nothing new has started.', 'Open T42', 'The existing workspace comes forward. Return to New task to edit the saved intent if this needs separate work.'],
      ['Edit suggested branch', 'feat/trail-spacing is available', 'The draft still includes RID-42, Gents and main. Creating it will use a separate worktree on studio, not the edits in T42.', 'Create spacing task', 'One start is queued for feat/trail-spacing. If setup fails, reopen this request to correct the target rather than queueing another start.']
    ]
  },
  A04: {
    q: 'Can I put a task in my review list without moving it out of its project?',
    tip: 'Pin a filtered view or move a task between groups; both point to the same task and unread count.',
    how: 'Open Group by in the sidebar to switch between manual folders and views filtered by tags, goals or status. Pin a view for quick access, or drag a task into a nested group to change its home. Include hidden or archived tasks explicitly when you need them. Use Undo after a move; a live reorder does not change which task you picked.',
    demo: 'Organize the Ridgeline sidebar',
    rows: [['Selected task', 'T42 · Trail page redesign'], ['Home', 'Ridgeline / Design'], ['Tag', 'Review · 1 unread request']],
    actions: [
      ['Pin Review view', 'T42 appears in two places', 'The pinned view lists T42 by tag. Its home is still Design and the sidebar total is still one unread request.', 'Unpin Review', 'The shortcut disappears. The Review tag and the original task are unchanged.'],
      ['Move to Design / Ready', 'T42 moved into Ready', 'A newer update moved another row to the top, but the drop followed T42. The Review filter still finds it.', 'Undo move', 'T42 returns to its previous position in Design, with its unread request intact.']
    ]
  },
  A05: {
    q: 'If I archive a task, what keeps running and what can I get back?',
    tip: 'Check live jobs, unsaved work and retained history before archiving, stopping or deleting anything.',
    how: 'Open the task menu and choose Put away to see running jobs, local changes, retained commits and disk use. Snooze a reminder to defer it, detach to leave work running or archive to remove the task from the active list. Restore it from Archived. Stopping a job, deleting a worktree and purging history are separate decisions; review the retention window and recovery options for each.',
    demo: 'Put away Trail page redesign',
    rows: [['Running on studio', 'Preview · localhost:5173'], ['Worktree', '640 MB · src/hero.css modified'], ['History', '2 local commits · 8 turns']],
    actions: [
      ['Archive and keep running', 'Trail is out of the active list', 'The preview still serves requests. The worktree, two commits and conversation remain available in Archived.', 'Restore task', 'Trail returns to the active list and reconnects to the same preview. No command is restarted.'],
      ['Review worktree deletion', 'One edit is outside the commits', 'Deleting this checkout would lose the local change in src/hero.css. The two branch commits and conversation are separate from the 640 MB checkout.', 'Keep and inspect edit', 'Deletion is cancelled. The file diff opens so you can save the change before reconsidering cleanup.'],
      ['Review stop scope', 'Only the preview would stop', 'Stopping the server would interrupt the page on port 5173. It would not archive the task, remove files or free the checkout space.', 'Keep preview running', 'The stop request is dismissed. Detach instead to leave the preview available without watching its terminal.']
    ]
  },
  A06: {
    q: 'How can I find a buried task, peek at it and get back to my exact spot?',
    tip: 'Search inside collapsed groups, preview without marking read and return with your filter and zoom intact.',
    how: 'Open Search and type an ID, alias, machine, path, branch or words from a prompt or output. Preview a match without leaving your pane or marking it read. Press Enter to focus the selected ID in its window, even if more results arrive. Use Back to restore your filter and zoom; if a target has gone, inspect its retained evidence instead.',
    demo: 'Search across two windows',
    rows: [['Starting view', 'Beacon · retention · zoomed'], ['Search', 'studio · feat/trail-hero'], ['Match', 'T42 · Design collapsed · 1 unread']],
    actions: [
      ['Peek at T42', 'Trail diff in the preview', 'The match shows the spacing change in src/hero.css. Focus stays in Search and the request is still unread.', 'Dismiss preview', 'The result stays selected. Close Search to continue in the zoomed Beacon pane.'],
      ['Focus T42', 'Ridgeline window in front', 'A newer result arrived while Search was open. Enter still focused T42 and expanded its group, not the new first row.', 'Go back', 'Beacon regains focus with the retention filter, original scroll position and zoom restored.'],
      ['Open prior run R16', 'Only the last output remains', 'Run R16 has ended. Its retained log shows the last preview request, not a live terminal input line.', 'Return to results', 'The branch search is intact. Choose the live T42 pane to work without replaying R16.']
    ]
  },
  A07: {
    q: 'Can I summon a terminal over another app without showing it in a presentation?',
    tip: 'Set the overlay’s screen, edge and hide behavior, and check whether your system can exclude it from sharing.',
    how: 'In Settings, open Quick terminal and choose a global shortcut, machine, profile, display, edge and size. Pin the overlay or let it hide when focus moves away; dismissing it leaves the shell running. Check presentation privacy before sharing, and share just the other app if window exclusion is unavailable. The whole-app toggle is a separate shortcut.',
    demo: 'Quick terminal over a slide deck',
    rows: [['Profile', 'studio · zsh'], ['Position', 'Laptop · top 35% · hide on blur'], ['Presentation', 'Window exclusion unavailable']],
    actions: [
      ['Show on laptop', 'Shell drops from the top edge', 'The studio prompt overlays the laptop display. It could be visible in a full-display share on this system.', 'Refocus slides', 'The overlay hides without closing zsh. Use the global shortcut to bring back the same prompt.'],
      ['Review sharing options', 'Full-display capture can include the shell', 'Gentrix cannot exclude this overlay here. Pick the slide deck window in your sharing app rather than relying on automatic hiding.', 'Hide overlay', 'The presentation stays in front. Check the share preview before reopening the terminal; hiding it did not change the capture source.']
    ]
  },
  A08: {
    q: 'How do I link to the right task when two panes have the same name?',
    tip: 'Copy a stable task address or target an exact pane and run without relying on tab names or keyboard focus.',
    how: 'Open the task menu and choose Copy address. Use the task address for a durable link, or include the machine, pane and run for a particular session. If a label matches twice, choose the exact ID; a command’s calling terminal can differ from the pane you are watching. Moving a pane to another window does not change the running program’s identity.',
    demo: 'Resolve “Preview” on studio',
    rows: [['Task', 'T42 · Trail page redesign'], ['Calling terminal', 'Preview · pane 7 · run R17'], ['Focused terminal', 'Preview · pane 9 · run R21']],
    actions: [
      ['Resolve by label', 'Two panes named Preview', 'Gentrix selects neither pane automatically. Pane 7 called the operation, while pane 9 has keyboard focus.', 'Copy pane 7 address', 'The reference identifies studio, T42, pane 7 and R17. If R17 ends, it will not silently point to a later run.'],
      ['Copy task address', 'Link points to studio and T42', 'No window, pane or run is pinned. This address follows Trail page redesign rather than either Preview tab.', 'Open after moving tabs', 'The link resolves to T42 in its new window. Copy a pane address instead if the recipient needs one particular running program.']
    ]
  },
  B01: {
    q: 'How do I start in the same folder and tell whether a command or the shell exited?',
    tip: 'Inherit a verified working folder, choose an interactive shell or one command, and inspect each job’s exit status.',
    how: 'In Terminal, choose New shell and check the machine, profile and login environment. Inherit the active directory only when verified; otherwise choose a folder on that machine. Pick an interactive prompt or run one command with Keep open for its output. Open Jobs to distinguish the shell, foreground command and children before stopping anything.',
    demo: 'New terminal beside the preview',
    rows: [['Verified directory', 'studio · ~/work/trail-hero'], ['Shell profile', 'zsh · login environment'], ['Current job', 'Preview · foreground · 1 child']],
    actions: [
      ['Open sibling shell', 'Independent prompt in trail-hero', 'The new zsh shell inherits the verified folder, not the running preview command. The original shell still has a foreground job.', 'Inspect original jobs', 'Jobs shows the preview and its child under the first shell. Return to the sibling prompt to type without interrupting either.'],
      ['Run CSS check once', 'Check exited with status 1', 'The check reports an invalid value in src/hero.css. Keep open preserves the output, but the finished command is not a live shell.', 'Open prompt here', 'A fresh prompt opens in the verified folder beside the retained error. Fix the value before starting a new check.']
    ]
  },
  B02: {
    q: 'Can I rearrange or zoom a split without losing my selection or restarting work?',
    tip: 'Move, resize, stack or zoom live panes and restore the previous layout without starting another process.',
    how: 'Use the layout picker to split in any direction, or drag a pane onto an edge to nest it and onto a tab group to stack it. Resize at a seam with the mouse or arrow keys, or enter a percentage. Zoom the active pane for a closer look and restore it to recover the split. On compact screens, switch tabs to reach the same running panes.',
    demo: 'Arrange the Trail workspace',
    rows: [['Left · 60%', 'Editor · src/hero.css · active'], ['Right · 40%', 'Preview log · 3 lines selected'], ['Below preview', 'Shell · studio · pane 7']],
    actions: [
      ['Zoom editor', 'The stylesheet fills the window', 'The right-hand panes are out of sight, not closed. The preview continues collecting output behind the zoomed editor.', 'Restore split', 'The 60/40 split and nested shell return. The editor is active and the same three log lines are selected.'],
      ['Drag preview out', 'Live log in a second window', 'The selected lines move with the preview. Pane 7 occupies the freed space without opening another shell.', 'Snap preview back', 'The log returns above pane 7 with its original selection and running process.'],
      ['Stack right panes', 'Preview and shell share a tab strip', 'The right column now shows the preview with a Shell tab beside it. Switching tabs changes the view, not which jobs run.', 'Split shell below', 'Pane 7 returns below the preview. Drag the horizontal seam to give the shell more room.']
    ]
  },
  B03: {
    q: 'How do I get a plain terminal without losing track of the machine or pending requests?',
    tip: 'Hide the rail, name tabs and prioritize status items while keeping the execution machine and requests in reach.',
    how: 'Open Settings, then Appearance, and collapse the rail or choose Split maps for smaller tab labels. Pick a fixed name and icon for a tab, or let it follow the program title. Order status items by priority and preview a narrow window. Lower-priority items move to overflow first; the execution machine and unresolved requests remain accessible.',
    demo: 'Fit Trail into a narrow window',
    rows: [['Width', '72 columns · rail open'], ['Live title', 'vite · localhost:5173'], ['Status', 'studio · 1 request · branch · clock']],
    actions: [
      ['Collapse rail', 'More space for the prompt', 'The project tree disappears. The studio label and request indicator remain visible above the shell.', 'Open request', 'The pending file decision opens without answering it. Dismiss the panel to return to the same compact shell.'],
      ['Name tab Trail', 'Trail replaces the changing title', 'The fixed tab name stays readable as the foreground program changes. The machine label still says studio.', 'Use live title', 'The tab follows the program again and shows vite · localhost:5173. The underlying task name never changed.'],
      ['Prioritize branch', 'Branch stays ahead of the clock', 'At 72 columns the clock moves into overflow. The machine and pending request still have their own controls.', 'Show overflow', 'The clock is available here. Move it up in Appearance to trade places with the branch at this width.']
    ]
  },
  B04: {
    q: 'Can I watch a terminal from my phone without shrinking it or taking over input?',
    tip: 'Pan a private spectator view, request size control explicitly and check typing permission separately.',
    how: 'Open Viewers in the terminal header and join as a spectator. Scroll, select or pan locally without changing the shared grid. To resize the program, request size control and wait for confirmation; that alone does not grant typing rights. After a disconnect, confirm current control and input permissions before typing again.',
    demo: 'Watch studio from a phone',
    rows: [['Shared grid', '144 × 44 · desktop controls size'], ['Phone viewport', '46 × 22 · spectator'], ['Input', 'Desktop only']],
    actions: [
      ['Pan to right edge', 'Phone shows columns 99–144', 'The rightmost test results are visible on the phone. The desktop selection and the program’s 144-column grid do not move.', 'Follow live cursor', 'The phone recenters on the active line. Pan away again to inspect another column without taking control.'],
      ['Request size control', 'Desktop approval pending', 'The grid stays at 144 × 44 until the desktop confirms. Approval would reflow the program for every viewer, but would not let the phone type.', 'Approve on desktop', 'The phone now controls a 46 × 22 grid. Input stays on the desktop; return size control there to restore the larger grid.']
    ]
  },
  B05: {
    q: 'Why does a terminal look different when I rejoin from another device?',
    tip: 'Inspect color, key and image support and see what a limited viewer can display without disturbing a live program.',
    how: 'Open Compatibility in the terminal to compare the host’s terminal description with the viewer’s colors, keyboard protocol and graphics support. Rejoin the live screen to recover the current cursor and full-screen view rather than replaying startup. If a capability is unavailable, inspect the fallback or switch to a supported viewer. For a remote shell, check the terminal description on the remote machine too.',
    demo: 'Rejoin a full-screen Trail editor',
    rows: [['Active screen', 'Alternate · cursor 38:12'], ['studio desktop', 'True color · inline images'], ['Tablet', '256 colors · no inline images']],
    actions: [
      ['Join on tablet', 'Editor restored at line 38', 'The cursor is at column 12 and colors use the tablet palette. The hero image is marked unavailable instead of printing graphic control bytes.', 'View on desktop', 'The desktop displays the retained hero image in the same editor session. No file is reopened or command repeated.'],
      ['Inspect keyboard support', 'Extended keys are unavailable here', 'The tablet uses standard terminal keys. An editor shortcut that depends on an extended key report cannot be distinguished on this viewer.', 'Use editor menu', 'The editor’s Find command opens without the unsupported chord. Close Find to return to the original cursor position.']
    ]
  },
  B06: {
    q: 'How can I copy a wrapped error while the terminal is still scrolling?',
    tip: 'Find text across soft wraps, hold your place and preview exact or cleaned output before copying.',
    how: 'Open Find in the terminal and search across wrapped lines; use Next to move between matches. Select a logical line or a rectangle with the keyboard or mouse, using the selection override if the program handles mouse input. In Copy, preview the range and choose exact text, cleaned text or just the command’s output. If older lines are missing, narrow the range or use a retained log before clearing the view.',
    demo: 'Capture a streaming CSS error',
    rows: [['Find', 'Invalid gap · match 2 of 4'], ['At line 812', 'src/hero.css:38 · 3 visual rows'], ['History', 'Lines 300–940 · still receiving']],
    actions: [
      ['Select logical line', 'One error, not three lines', 'The selection follows line 812 as new output arrives. The copy preview joins the soft wraps and keeps the source indentation.', 'Copy exact text', 'The clipboard gets one logical line with its original spacing. Jump to live output when you are ready to leave the match.'],
      ['Preview clean output', 'Only the check results are selected', 'The preview omits the shell prompt and command, keeping the filename, line number and error. The live buffer is unchanged.', 'Copy clean output', 'The selected results are ready to paste. Reopen Copy and choose Exact if the original spacing matters.'],
      ['Select from line 1', 'Lines 1–299 are missing', 'The oldest available line is 300. A capture of this buffer would omit the start of the check.', 'Limit to available lines', 'The preview explicitly starts at 300. Cancel and open the saved job log if you need the earlier output too.']
    ]
  },
  B07: {
    q: 'How do I check a font, multilingual input and low-motion settings before applying them?',
    tip: 'Try a theme and font fallback in a sample pane, test composed text and check status without relying on color.',
    how: 'Open Settings, then Appearance, and choose the whole app or a single layout. Preview your theme, font, line height, cursor and padding in the sample pane. Try an accented character and your input method, then check low motion and text labels for status. If a font is missing, preview a fallback or discard the override without changing other layouts.',
    demo: 'Tune the Ridgeline reading layout',
    rows: [['Scope', 'Reading layout only'], ['Requested font', 'Iosevka · unavailable on studio'], ['Sample', 'Café · 山道 · waiting for review']],
    actions: [
      ['Preview system mono', 'Fallback shown at 15 px', 'The sample uses the system monospace font and a fallback for 山道. The unavailable font is still named so you can tell what changed.', 'Apply to Reading', 'Only Reading uses the fallback and new size. Remove its font override to inherit the app settings again.'],
      ['Test text input', 'Composition stays in the sample', 'The accent combines into é and the input method shows 山道 before committing it. Nothing is sent to the live terminal.', 'Discard sample', 'The sample clears without changing the font or sending a keystroke to the shell.'],
      ['Preview low motion', 'Steady cursor and labeled status', 'The cursor stops blinking and the waiting state has a text label that remains readable without its amber color.', 'Revert preview', 'The sample returns to the current motion and cursor settings. No layout preference was saved.']
    ]
  },
  B08: {
    q: 'Why does my editor receive a shortcut instead of Gentrix, and how do I change it?',
    tip: 'Record a chord, see which mode wins and send literal keys through to a nested editor without trapping yourself.',
    how: 'Open Settings, then Shortcuts, and record the keys with the intended pane focused. Inspect the active prefix, mode and winning binding before changing it. Use Send literal for a one-time pass-through, or bind the action in a temporary mode with a reachable exit. If a custom map blocks navigation, open safe mode to restore access and repair it.',
    demo: 'Resolve Ctrl+B in the Trail editor',
    rows: [['Focused pane', '7 · nested editor'], ['Normal mode', 'Ctrl+B · editor wins'], ['Layout mode', 'Ctrl+B then S · split · Esc exits']],
    actions: [
      ['Enter Layout mode', 'Gentrix is waiting for the chord', 'The mode banner shows Ctrl+B then S for a split and Esc to cancel. Normal editor bindings remain unchanged outside this mode.', 'Press Ctrl+B then S', 'A sibling pane opens and the temporary mode ends. Close the empty split to return to a single editor.'],
      ['Send literal Ctrl+B', 'The editor receives Ctrl+B once', 'Gentrix bypasses its own chord handler for this key. The editor moves back one character instead of opening a split.', 'Return to shortcuts', 'The inspector still shows the editor as the normal-mode winner. No permanent binding was added.'],
      ['Remove the only exit', 'Cannot save a mode with no way out', 'The proposed Layout map would trap the next keystrokes. The working map stays active.', 'Keep Esc to exit', 'Esc remains available to cancel the prefix or leave Layout mode. The rest of the draft can still be edited.']
    ]
  },
  B09: {
    q: 'If I close the last pane while a server is running, can I undo it?',
    tip: 'Preview the jobs in scope and the live undo countdown; after the hold ends, only retained history can reopen.',
    how: 'Choose Close from the pane menu and check whether you selected one pane, a split group or the last pane in the session. Review the running jobs and grace interval before closing. While the countdown is visible, Undo returns held work to its former position. Stop now skips that protection; after a process ends, opening history does not bring it back.',
    demo: 'Close the last Trail pane',
    rows: [['Scope', 'Pane 7 · last in session'], ['Running', 'Preview · localhost:5173 · 1 child'], ['Live hold', '30 seconds · retain output']],
    actions: [
      ['Close with hold', 'Preview still running · 30 s to undo', 'The session is empty, but the hidden job and its child still serve port 5173 during the countdown.', 'Undo close', 'Pane 7 reopens at its former position, attached to the same preview and any output received during the hold.'],
      ['Review Stop now', 'No live undo for two processes', 'Confirming will stop the preview and its child immediately. The retained output will remain readable, but the page will stop responding.', 'Confirm stop', 'The server and child have ended. Open history to inspect their last output or deliberately start a new preview.'],
      ['Let hold expire', 'The 30-second hold has ended', 'The held job has stopped and the live Undo control is gone. The last request and exit record remain available.', 'Open retained output', 'A read-only log opens at the last request. Returning to the empty session does not restart the preview.']
    ]
  },
  B10: {
    q: 'Can I use a terminal before all its old output has loaded?',
    tip: 'Open the current screen first, page in older output on demand and see when a viewer has fallen behind.',
    how: 'Open the pane and check the live indicator; the current screen can be ready while older history is still loading. Scroll up to request earlier lines, or open Diagnostics to inspect viewer lag, gaps and storage limits. An inactive pane can stop drawing while its command continues producing output. If a gap appears, return to the live screen or check a retained log rather than assuming the missing lines were blank.',
    demo: 'Rejoin the busy Trail build',
    rows: [['Current screen', 'Ready · line 48,210'], ['History cache', 'From line 12,001 · 64 MB limit'], ['Tablet viewer', '3.2 s behind · desktop live']],
    actions: [
      ['Load earlier output', 'History stops at line 12,001', 'The cache reached its storage limit. Older lines are marked missing while the desktop keeps receiving new build output.', 'Jump to live', 'The current screen returns without waiting for older pages. The missing range stays marked for anyone reviewing the log.'],
      ['Catch up tablet', 'Tablet receives a current screen', 'The slow viewer resumes from a fresh screen and follows subsequent updates in order. The build did not pause to wait for the tablet.', 'Inspect skipped range', 'Diagnostics shows which updates were skipped in the live view. Read the cached lines for that interval before relying on the summary.'],
      ['Park build pane', 'Rendering paused, build still running', 'The inactive view stops drawing and releases its display buffer. Output continues to drain into the bounded history while the editor stays active.', 'Reopen build', 'The latest screen appears first. Scroll up for earlier output; reopening did not launch a second build.']
    ]
  }
});
