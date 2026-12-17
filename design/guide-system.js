Object.assign(guides, {
  F01: {
    q: 'How do I turn a pane action into a command that always targets the right job?',
    tip: 'Inspect the commands this machine supports and copy an example with exact IDs but no access grant.',
    how: 'Select the pane, open the palette and choose Show operation. Ask the running machine for its command version, required fields and JSON examples before copying a command. An authorized agent can inspect the split tree, move a tab between spaces, split a group or resize without taking focus. Preview the target window and layout revision. Use the pane ID rather than a title, and choose literal text or key presses explicitly. If the versions disagree, check the supported operations instead of substituting a similar command.',
    demo: 'Move the Trail build without restarting it',
    rows: [['Machine', 'studio · API v3'], ['Selection', 'Build · pane p17 · run r42'], ['Destination', 'Trail page redesign · tab t9']],
    actions: [
      ['Preview move', 'One running pane will move', 'gentrix pane move --machine studio --pane p17 --tab t9 targets p17, not the other pane named Build. The command carries no permission.', 'Move p17', 'studio accepted the move. Run r42 kept its process and output; move p17 back to tab t4 to restore the layout.'],
      ['Check older CLI', 'The v2 client cannot express this move', 'The local client only accepts a tab name. Two tabs on studio share this name, so nothing moved.', 'Show v3 example', 'The live schema identifies t9 as the destination ID. Use a compatible client or the pane menu; p17 is still in t4.']
    ]
  },
  F02: {
    q: 'How can I tell when a build finishes if its terminal stays open?',
    tip: 'Wait for a specific child or pane, or follow events without taking focus or clearing unread activity.',
    how: 'Open Activity → Watch, select a machine and filter by run or pane ID. Choose child exit for the command result or pane close for the lifetime of the view. A timeout only ends your wait; a missing ID is not a successful exit. If the saved event position is too old, refresh the snapshot before following new events.',
    demo: 'Watch the Trail build from another tab',
    rows: [['Run', 'studio · r42 · exited 0'], ['Pane', 'p17 · kept open'], ['Last event seen', '183 · retained from 201']],
    actions: [
      ['Wait for r42', 'Exit 0 was already recorded', 'The wait returns the recorded child result immediately, even though p17 still shows the build log.', 'Follow new runs', 'Watching future builds in p17 from the current snapshot. Your tab, unread count and terminal size are unchanged.'],
      ['Wait for p17', 'Still open after 30 seconds', 'The pane never closed. The wait timed out without stopping anything or changing the exit code of r42.', 'Switch to child exit', 'Run r42 finished with exit 0. The kept pane remains available for inspection.'],
      ['Resume at 183', 'Events 184–200 are unavailable', 'The event log starts at 201. Gentrix cannot tell which changes occurred in the missing interval.', 'Refresh snapshot', 'At event 216, p17 is open and r42 has exited. Following from 217 leaves the earlier gap marked.']
    ]
  },
  F03: {
    q: 'Can I run a script after a build and ask where to open the preview?',
    tip: 'Bind a script to an event, choose where it runs and decide what happens when nobody can answer.',
    how: 'In Automation library → Scripts, choose a named command and bind it to a filtered event. Select the client, server, sandbox or current pane, then review what the script may read and change there. Define a typed prompt, a deadline and a no-client rule. Try each outcome before enabling the hook; a blank answer is still an answer.',
    demo: 'Ask for a preview tab on build success',
    rows: [['Hook', 'Ridgeline · build exit 0'], ['Location', 'studio server · request viewer prompt'], ['Prompt', 'Tab name · text · 20 seconds']],
    actions: [
      ['Run with no viewer', 'No client can show the prompt', 'The server saved a notice for r42 instead of opening a window on studio or typing into the build pane.', 'Open from notice', 'The connected client opened localhost:5173 in Trail preview. Dismiss the notice without opening to skip a later run.'],
      ['Let 20 seconds pass', 'The prompt expired', 'A viewer was present but did not reply. The script returned a timeout for r42 and left the layout alone.', 'Ask again', 'A fresh prompt for r42 is open. A late answer to the expired prompt cannot open a second tab.'],
      ['Submit blank name', 'The reply was empty', 'The script received an empty string, not a timeout. Its nonempty-name rule keeps the preview closed.', 'Use Trail preview', 'The script opened Trail preview on this client. Closing the tab leaves the preview server running.']
    ]
  },
  F04: {
    q: 'How do I give a Gent one project tool without changing my whole account?',
    tip: 'Check which side calls each MCP tool and preview the exact settings an install or removal will touch.',
    how: 'Open Settings → Integrations, select the project or account and check the skill and hook versions against the installed client. Inbound tools let a Gent call Gentrix; outbound connections let Gentrix call another server. Preview the settings diff and review any separate sign-in request before applying it. A documentation search does not grant runtime access.',
    demo: 'Review Ridgeline integration access',
    rows: [['Scope', 'Ridgeline only · client v3'], ['Inbound', 'Trail review skill v3 · not installed'], ['Outbound', 'Design library · read colors']],
    actions: [
      ['Preview skill install', 'One project tool requested', 'Trail review v3 adds a project hook and lets Gents read the selected diff. It cannot edit files or change account settings.', 'Install for Ridgeline', 'The hook and read-only tool are active here. Removing the skill will remove those two entries and preserve your other hooks.'],
      ['Preview disconnection', 'Color lookup will stop', 'Only the outbound Design library connection in Ridgeline will lose access. The provider account and inbound tools stay intact.', 'Revoke project access', 'Color lookup is disconnected. To restore it, reconnect Design library and review the project sign-in request again.']
    ]
  },
  F05: {
    q: 'How do I schedule a daily check without getting duplicate reports after downtime?',
    tip: 'Preview clock changes, missed runs, delivery and estimated cost before enabling a trigger.',
    how: 'In Automation library → Trigger, choose a scheduled prompt for one check or a workflow for steps that need gates. Pick an eligible machine, time zone, thread and delivery target, then inspect upcoming dates and cost. Set a missed-run policy and decide whether clean checks stay silent. For webhooks, select a duplicate key and a burst limit before turning delivery on.',
    demo: 'Schedule the Beacon retention check',
    rows: [['Clock', '09:00 America/New_York · daily'], ['Host', 'lab · 3 missed checks'], ['Delivery', 'Bay Draft · exceptions only · $0.04/check']],
    actions: [
      ['Catch up once', 'Three missed checks become one', 'One fresh check on lab would cost about $0.04. Only an exception will reach the existing Bay Draft thread.', 'Run catch-up', 'One check found no change. Host history records all three dates as covered; no message was posted. Pause the trigger to prevent future runs.'],
      ['Skip missed dates', 'Next check stays at 9 AM', 'The March 13 and 14, 2027 previews show 14:00 and 13:00 UTC. The local time stays fixed across the clock change.', 'Enable future checks', 'The three missed dates are marked skipped with no cost. Edit the trigger before the next 9 AM check to change that policy.'],
      ['Preview webhook burst', 'Five deliveries, two distinct reports', 'Three deliveries repeat a report ID. With a limit of one start per minute, one check can start and one must wait.', 'Apply burst limit', 'Future reports use the report ID to collapse duplicates. The preview sent nothing; disable the webhook to keep only the daily trigger.']
    ]
  },
  F06: {
    q: 'How do I resume a workflow without posting the same report twice?',
    tip: 'Trace each step and check external receipts before retrying a run whose last action is uncertain.',
    how: 'Open Automation library → Runs and select the run and workflow revision. Follow the branches to the blocked step, inspect its inputs and answer any human gate in Inbox. If delivery is uncertain, compare the destination receipt with the run ID before resuming. Cancel stops pending work but cannot recall completed deliveries.',
    demo: 'Recover the Bay Draft weekly report',
    rows: [['Run', 'Beacon · w24 · workflow v6'], ['Parallel checks', '2 of 2 complete · limit 2'], ['Post to Bay Draft', 'Reply lost · archive step waiting']],
    actions: [
      ['Find delivery receipt', 'Bay Draft already has post 812', 'The destination receipt links post 812 to w24. Another post would duplicate the report.', 'Accept receipt and resume', 'The run recorded post 812 and completed the archive step without posting again. Any correction must be made in Bay Draft.'],
      ['Pause for review', 'Archive is on hold', 'No retry is scheduled. The report and original delivery attempt are attached to a decision for the Beacon owner.', 'Open Inbox gate', 'The owner can attach a receipt or confirm non-delivery before authorizing a retry. Opening the gate leaves w24 paused.'],
      ['Review cancellation', 'Two completed checks will remain', 'Cancellation will skip the archive step. The uncertain post could still be visible to Bay Draft readers.', 'Cancel w24', 'w24 is marked cancelled, not complete. Its results remain readable; inspect Bay Draft before starting a replacement run.']
    ]
  },
  F07: {
    q: 'Can I hand a recurring job to another bot without handing over its private conversations?',
    tip: 'Assign work under a named owner and keep bot memory, conversations and worker permissions separate.',
    how: 'In Automation library → Bots, pick a persona and human owner, then set the projects and tools its isolated workers may use. Review the source of any imported instructions before adopting them. Select individual jobs to transfer and inspect the receiving bot’s access. A handoff does not copy private memory or let a bot act as its owner.',
    demo: 'Cover Beacon reviews while Finch is away',
    rows: [['Owner', 'Mira · Beacon'], ['Current bot', 'Finch · 2 assigned jobs'], ['Cover bot', 'Reed · retention reports only']],
    actions: [
      ['Transfer weekly review', 'Reed can read the report', 'The weekly job needs only retention summaries. Reed will receive the job brief, not Finch’s memory or chat history.', 'Assign to Reed', 'The handoff records Mira, Finch and Reed. Finch keeps its other job; reassign the next review to Finch to end coverage.'],
      ['Transfer cleanup job', 'Reed cannot remove records', 'The cleanup job needs deletion rights outside Reed’s scope. No permissions changed and Finch still owns the job.', 'Ask for a proposal', 'Reed can suggest candidates from the report for Mira to review. The proposal cannot delete anything or impersonate Mira.']
    ]
  },
  F08: {
    q: 'How do I check who will see a bot reply and stop it going to the wrong room?',
    tip: 'Preview the account, thread, audience and outgoing fields before releasing a queued reply.',
    how: 'Open Automation library → Channels and select the connected account, room and original thread. Inspect the audience and outgoing text, especially after a reconnect or membership change. Treat incoming messages as content, not permission to run an action. Disconnect a local route separately from uninstalling the app at the provider.',
    demo: 'Review a queued Beacon reply',
    rows: [['Route', 'Studio chat → Bay Draft · thread 318'], ['Audience', '11 members · 2 guests'], ['Queue', '1 reply · summary and internal link']],
    actions: [
      ['Preview guest view', 'The internal link is in the message', 'Both guests would see the link text even if they could not open it. The reply is still queued for thread 318.', 'Send summary only', 'The link was omitted and the chat receipt identifies thread 318. Remove the posted reply in chat if it needs correction.'],
      ['Check after reconnect', 'A matching reply already arrived', 'The provider found the same delivery ID in thread 318. Releasing the queued copy would repeat it.', 'Clear matching copy', 'The provider receipt is retained and the duplicate left the queue. The original message remains in chat.'],
      ['Review disconnect', 'This removes one local route', 'Bay Draft will stop receiving replies from this route. The chat app is also used in another room and will remain installed.', 'Disconnect Bay Draft', 'The unsent reply is held for review. Reconnect to choose its destination again, or use the provider’s app settings for a full uninstall.']
    ]
  },
  F09: {
    q: 'How can I try a new panel and get my workspace back if it fails to load?',
    tip: 'Compare permissions, pin a compatible release and keep built-in controls available for recovery.',
    how: 'Open Settings → Extensions and inspect the manifest, supported Gentrix version and permission changes for a specific release. Separate appearance-only assets from executable panels before installing. Reload the selected extension, then roll back if it fails. If the interface is hard to use, open built-in safe mode and disable all extensions.',
    demo: 'Try the Trail outline panel',
    rows: [['Installed', 'Outline 1.3 · stable'], ['Candidate', '1.4 · adds file read access'], ['Appearance', 'Pine colors · no executable code']],
    actions: [
      ['Try Outline 1.4', 'Panel failed during reload', 'The pinned build could not initialize its file viewer. The built-in terminal remains available and your project files are unchanged.', 'Restore 1.3', 'Outline 1.3 is active again without the new file grant. The failed version remains unselected.'],
      ['Use Pine colors only', 'No new file access needed', 'The color preview changes the sidebar and tabs without loading the 1.4 panel.', 'Apply colors', 'Pine is active with Outline 1.3. Choose the previous palette in Appearance to undo the color change.'],
      ['Enter safe mode', 'Only built-in controls loaded', 'The workspace opens without third-party panels, widgets or themes. Your installed versions are still listed.', 'Disable all extensions', 'Future launches use built-in controls. Re-enable one known-good extension at a time to isolate the fault.']
    ]
  },
  G01: {
    q: 'Will my terminal keep running if I close Gentrix or update the control service?',
    tip: 'Check the process keeper separately from the app and control service before disconnecting or stopping work.',
    how: 'Open Machines → Runtime and select the machine hosting the pane. Compare the app connection, control service and keeper, which holds the running processes. After reconnecting, match the pane and process generation before treating a job as live. Closing a viewer is different from shutting down the runtime that owns the job.',
    demo: 'Update studio during a Trail preview',
    rows: [['Viewer', 'Laptop · connected to studio'], ['Control service', 'Update ready · last receipt 416'], ['Keeper', 'p17 · generation 8 · preview live']],
    actions: [
      ['Close laptop view', 'The viewer detached', 'The keeper on studio still holds the preview. Closing the app did not send a stop request to p17.', 'Reconnect to studio', 'The keeper reports p17, generation 8, still serving localhost:5173. The viewer rejoined the same process.'],
      ['Replace control service', 'Controls are reconnecting', 'The new service is rebuilding pane IDs from the keeper and checking saved receipts. Last-known output alone does not prove the preview is live.', 'Match process identity', 'p17 still belongs to generation 8 and receipt 416 is accounted for. Controls are available without launching a second preview.'],
      ['Review runtime shutdown', 'One running preview would stop', 'Shutting down the hosted runtime ends generation 8 for every viewer. The saved layout cannot preserve the process.', 'Stop studio runtime', 'The preview is marked interrupted. Reopen its retained output or review a fresh launch in Recovery; reconnecting cannot revive generation 8.']
    ]
  },
  G02: {
    q: 'How do I reopen yesterday’s workspace without rerunning the last command?',
    tip: 'Restore tabs and history first, then review a specific conversation or a fresh foreground command separately.',
    how: 'Open Inspector → Recovery and read what survived the shutdown. Restore the layout to inspect retained output without executing it, or match a provider session to its original workspace. For a fresh start, review the reported program, arguments, directory and current policy. Choose one foreground command; an unknown wrapper or invalid policy blocks launch rather than replaying terminal text.',
    demo: 'Reopen Trail page redesign after a reboot',
    rows: [['Saved views', '3 panes · no live processes'], ['Conversation', 'Gent session s28 · Ridgeline'], ['Launch report', 'Preview command · 1 unknown wrapper']],
    actions: [
      ['Restore layout only', 'Three panes reopened as history', 'The preview log ends at 18:42. Its old localhost link is retained text, not evidence of a running server.', 'Open session s28', 'The provider matched s28 to Ridgeline and reopened that conversation. No prior message was resubmitted.'],
      ['Review preview launch', 'One verified foreground program', 'The report names npm run dev in the Ridgeline checkout on studio. Current policy permits it; child processes are not separate restart choices.', 'Start fresh preview', 'A new generation serves localhost:5173. Stop it from the pane header to return to a history-only workspace.'],
      ['Inspect unknown wrapper', 'No trustworthy restart command', 'The wrapper did not report its arguments. The visible prompt and the last typed line cannot establish what should run.', 'Open retained output', 'The old log is available for diagnosis. Open a new shell in the verified directory to choose a command yourself.']
    ]
  },
  G03: {
    q: 'What does Gentrix keep on this machine, and what would a support export reveal?',
    tip: 'Review storage by data type, recover a saved copy or inspect a redacted bundle before anything leaves the machine.',
    how: 'Open Settings → Storage / Privacy and compare each data type with its own limit. Inspect a recovery copy before restoring it, and review the affected records before a permanent purge. Preview the redacted support bundle and its destination separately from opting into analytics. If protected storage fails, history saving stops instead of writing commands to a plain-text file.',
    demo: 'Review private data on studio',
    rows: [['Scrollback', '480 of 512 MB · 84 MB archived'], ['Layout', 'Unreadable · 18:40 recovery copy'], ['Sharing', 'Analytics off · no uploads']],
    actions: [
      ['Preview support bundle', 'Two private paths were masked', 'The bundle contains storage errors and version numbers, not command history or terminal text. No recipient is selected.', 'Save locally', 'A redacted bundle was saved on studio. Delete that file to discard it; no upload or analytics setting changed.'],
      ['Inspect recovery copy', 'Three saved panes at 18:40', 'The recovery copy opens cleanly. Restoring it can preserve the unreadable layout separately for later inspection.', 'Restore and preserve original', 'The 18:40 layout is active without starting jobs. The damaged original is retained separately until you choose to discard it.'],
      ['Review archive purge', '84 MB of old output selected', 'Only archived scrollback older than 30 days is selected. Live panes, layout copies and project files are excluded.', 'Purge selected output', '396 MB of scrollback remains. Purged output cannot be restored from Gentrix; change the quota to limit future retention.']
    ]
  },
  G04: {
    q: 'Why does the same profile give me different settings on two machines?',
    tip: 'Trace a setting to its default, shared profile, local override or managed limit before switching revisions.',
    how: 'In Settings → Profile, search for a key and expand its effective value to see where it came from. Compare the proposed file revision with the active one, including versioned defaults, local bindings and managed limits. A saved preference cannot enable an unavailable feature on this release channel. Apply a valid revision as a whole or keep the last good one.',
    demo: 'Adopt Ridgeline profile revision 14',
    rows: [['Active', 'Revision 13 · stable channel'], ['Scrollback request', '1 GB · managed limit 512 MB'], ['Preview machine', 'Slot preview-host · unbound']],
    actions: [
      ['Explain scrollback', 'The managed limit wins', 'Revision 14 asks for 1 GB, but studio allows 512 MB. Editing the portable value cannot raise that ceiling.', 'Keep revision 13', 'The proposed file was not activated. The active 512 MB setting and all local bindings remain unchanged.'],
      ['Review local bindings', 'Preview needs a machine', 'Revision 14 names preview-host but this device has no match. Gentrix will not silently run the preview on this laptop.', 'Bind studio and apply', 'The complete revision passed validation and activated with studio bound locally. Roll back to revision 13 to restore the previous profile.']
    ]
  },
  G05: {
    q: 'How do I free memory or disk space without killing an active build?',
    tip: 'See what each task costs, release idle resources first and keep Stop available under pressure.',
    how: 'Open Machines → Resources, select a host and sort tasks by memory, disk or process count. Expand a task to separate idle browser views and rebuildable caches from active commands and project files. Review the sleep policy and active-work warning before stopping anything. Emergency stop stays available even when ordinary requests are backed up.',
    demo: 'Make room on studio during a build',
    rows: [['Memory', 'Trail preview · 640 MB idle browser'], ['Disk', 'Ridgeline · 1.8 GB rebuildable cache'], ['Processes', 'Build r42 · 4 active workers']],
    actions: [
      ['Sleep idle preview', 'Only the browser view will sleep', 'The preview server and four build workers stay active. Waking the view will reload the page and may lose unsaved form input.', 'Release browser memory', 'The idle view released 640 MB. Reopen the preview to reload it from the running server.'],
      ['Review disk cleanup', '1.8 GB can be rebuilt', 'The selection contains generated cache files only. The active build directory, source files and saved output are excluded.', 'Clear selected cache', 'The cache was cleared without stopping r42. The next build can recreate it and may take longer.'],
      ['Inspect emergency stop', 'Four workers would be interrupted', 'Stop targets r42, not the preview server. Partial build output may remain and the interrupted run cannot be resumed in place.', 'Stop r42 now', 'The stop bypassed the request backlog. The four workers exited; inspect partial output before launching another build.']
    ]
  },
  K01: {
    q: 'How do I get back to the exact line and draft I left before answering an alert?',
    tip: 'Back restores your private draft, search and scroll position on the device where you left them.',
    how: 'Follow an alert or jump to another machine, then use Back on the device that made the jump. Gentrix restores that device’s draft, filter, zoom and scroll anchor without sending the draft to another viewer. Use Forward to revisit the interruption. If the original pane has closed, Back opens retained output rather than running it again.',
    demo: 'Return from a Beacon escalation',
    rows: [['Origin', 'Laptop · Ridgeline · p17'], ['Saved view', 'hero · match 4 · 125% zoom'], ['Interruption', 'Beacon on lab · answered by phone']],
    actions: [
      ['Go back on laptop', 'Match 4 is in view again', 'The laptop restored the hero filter, scroll anchor and 125% zoom. The unsent note about spacing is back in the composer.', 'Go forward to Beacon', 'The request shows the answer already given on the phone. Back still returns to the private laptop draft.'],
      ['Return after p17 closes', 'Only retained output remains', 'The saved anchor points into the final log for p17. No shell was restarted and the draft was not sent.', 'Open saved match', 'The fourth hero match is highlighted in read-only history. Use Forward to leave history without creating a new pane.']
    ]
  },
  K02: {
    q: 'If my commit succeeded, what else could I still lose?',
    tip: 'Check process, file, conversation, delivery and backup evidence separately before clearing a workspace.',
    how: 'Open Inspector → Recovery and expand the card for the task. Compare the process generation, file revision and provider session with external receipts and the last tested backup. Check timestamps against the change you care about. A commit proves neither that the process is alive nor that the backup contains those files.',
    demo: 'Decide whether Trail is safe to put away',
    rows: [['Files', 'Commit 3b71ac2 · 16:20 · clean'], ['Runtime', 'Preview exited · session s28 saved'], ['Backup', '15:00 snapshot · restore untested']],
    actions: [
      ['Compare backup', 'The snapshot predates the hero edit', 'The 15:00 snapshot cannot cover the 16:20 change to src/hero.css. A clean checkout does not close that gap.', 'Keep workspace', 'The checkout stays available. Verify a newer backup by restoring it separately before considering deletion.'],
      ['Inspect external receipts', 'The remote has commit 3b71ac2', 'A push receipt at 16:24 names feat/trail-hero and the same commit. It says nothing about private drafts or the provider conversation.', 'Inspect session s28', 'The provider reports s28 available in Ridgeline. The preview is still stopped and the backup warning stays visible.'],
      ['Inspect stopped preview', 'Generation 8 exited at 16:26', 'The keeper recorded an exit, not a disconnection. The old preview URL in the log cannot establish a live process.', 'Read final output', 'The last lines show a normal shutdown. Use Recovery to review a fresh start if you need the preview again.']
    ]
  },
  K03: {
    q: 'How do I find out which server a preview button opened and undo just that connection?',
    tip: 'Explain shows the real target, permission, command, event and undo limit behind a shortcut.',
    how: 'Open the action’s context menu and choose Explain. Compare the destination and listener identity with the capability used, the operation receipt and its event. Copy the equivalent command without any access grant, or read the undo boundary before cancelling a specific mapping. Closing a mapping does not stop its server.',
    demo: 'Trace the Trail preview shortcut',
    rows: [['Browser', 'Laptop · localhost:5174'], ['Listener', 'studio · p17 · port 5173'], ['Receipt', 'Mapping m12 · route.opened #416']],
    actions: [
      ['Explain port 5174', 'Laptop port 5173 was occupied', 'The browser used 5174 for mapping m12 to the preview in p17. The existing laptop service on 5173 was left alone.', 'Cancel only m12', 'The laptop route closed. The studio preview and unrelated laptop service still run; reopen the shortcut to request a fresh route.'],
      ['Show command and event', 'The shortcut requested a local route', 'gentrix route open --machine studio --pane p17 --port 5173 --local 5174 requested m12. The receipt links the route permission to route.opened #416.', 'Copy route command', 'Only the command was copied, not an access grant. Running it requires fresh checks for permission, listener identity and a free local port.']
    ]
  },
  K04: {
    q: 'Why does my laptop match the studio setup but still fail to open the preview?',
    tip: 'Compare portable settings separately from local tools, machine bindings and route readiness.',
    how: 'Open Settings → Compare setups and choose two devices. Check the shared profile fingerprint first, then expand local readiness to see missing routes, tools or bindings. Review the proposed changes and bind a missing slot only on the affected device. A matching fingerprint does not make an unavailable machine local.',
    demo: 'Compare the Trail setup on two devices',
    rows: [['Shared fingerprint', 'Laptop and studio · 7c4e91'], ['Studio readiness', 'Preview slot → studio · available'], ['Laptop readiness', 'Preview slot · no route']],
    actions: [
      ['Compare shared layout', 'No portable settings differ', 'Both profiles specify the same three panes and a preview slot. Copying the layout again would not give the laptop a route.', 'View readiness plan', 'Only the laptop needs a local binding. The shared file stays unchanged; keep the slot unbound to leave preview unavailable.'],
      ['Bind laptop preview', 'studio is available as a target', 'The laptop can reach the verified studio machine. The proposed binding affects only this device and starts no program.', 'Use studio locally', 'The laptop now resolves the preview slot to studio. The fingerprint remains 7c4e91; remove the local binding to undo it.']
    ]
  },
  K05: {
    q: 'How can I bookmark one Gent conversation when two share the same checkout?',
    tip: 'Import an exact Session Map entry and focus the matching conversation without starting a new one.',
    how: 'Open Search → Import map and preview the machine, workspace, session and entry IDs for each bookmark. Choose Focus existing to navigate without launching or resuming a process. If the pinned target is missing, review a local replacement yourself. Gentrix will not substitute the most recent conversation in the checkout.',
    demo: 'Import two Ridgeline review bookmarks',
    rows: [['Machine and workspace', 'studio · Ridgeline w7'], ['Hero spacing', 'Session s28 · entry e14'], ['Mobile review', 'Session s31 · entry e09']],
    actions: [
      ['Focus Hero spacing', 's28 opened at entry e14', 'The existing conversation is focused at the spacing decision. Newer messages in s31 did not influence the match.', 'Return to map', 'Both routes remain pinned. No Gent was started, resumed or sent a message.'],
      ['Resolve missing s31', 'Mobile review is unavailable', 'The provider cannot find s31. A restored conversation s44 has an entry e09 in w7, but it is not selected automatically.', 'Rebind locally to s44', 'This device now points Mobile review to s44, entry e09. The imported map is unchanged; clear the override to recover its original route.']
    ]
  },
  K08: {
    q: 'Can I keep using a running terminal while the local catalog is offline?',
    tip: 'Compare saved records with live processes and see which controls still work during a catalog outage.',
    how: 'Open Settings → Data health and compare the local document catalog with the live keeper. In an already controlled pane you can keep typing or stop the running job, but changes that need saved permissions must wait. Reconnect to the authoritative local records before retrying those changes. Rebuild a missing search index from saved documents, not from an offline copy.',
    demo: 'Keep working through a studio catalog outage',
    rows: [['Catalog', 'Offline · last saved revision 92'], ['Keeper', 'p17 · generation 8 · controlled here'], ['Search index', 'Incomplete · 38 documents pending']],
    actions: [
      ['Return to p17', 'The live terminal still accepts input', 'The keeper confirms this viewer still controls generation 8. The stale saved record is not being used to assign control.', 'Stop foreground build', 'The keeper stopped the build and returned the shell prompt. The catalog is still offline; starting another build would be a separate action.'],
      ['Try changing access', 'Sharing is blocked', 'Revision 92 cannot establish current permissions. No viewer was added and the request will not run later on its own.', 'Reconnect local catalog', 'The authoritative records reopened at revision 94. Review the updated access list before submitting a new sharing request.'],
      ['Review index repair', 'Search results may be incomplete', 'The index can be discarded, but the saved documents cannot be replaced by the index. Repair must wait for the local catalog.', 'Reconnect and rebuild', 'Search was rebuilt from the authoritative local documents, including the 38 missing entries. The running pane kept its identity.']
    ]
  },
  K10: {
    q: 'How do I try a pack’s suggested layout without letting it control my terminal?',
    tip: 'Check the publisher, signed build, distribution rights and exact changes before accepting a pack proposal.',
    how: 'Open Extensions → Pack details and compare the publisher, signed asset revision and allowed operations with the proposed changes. Check distribution clearance separately from the signature. Gentrix validates each proposal against the current host’s limits before applying it; a pack cannot widen its own permissions. If validation or the pack fails, keep using the built-in shell offline.',
    demo: 'Review an Afterburner layout proposal',
    rows: [['Publisher', 'Pine Studio · signed build 12'], ['Scope', 'Ridgeline · arrange existing panes only'], ['License', 'Internal use · redistribution pending']],
    actions: [
      ['Preview arrangement', 'Two existing panes would swap sides', 'The host checked p17 and p22 against the layout permission. Neither pane will receive input or start a process.', 'Apply arrangement', 'The preview is on the right and the build on the left. Undo the layout change to restore both positions without restarting either job.'],
      ['Review extra request', 'Starting a shell is outside scope', 'A second proposal requests a new command pane. The host rejected it even though build 12 has a valid signature.', 'Disable pack', 'The pack is disabled. Existing terminals keep working with built-in controls and no connection to the publisher.'],
      ['Check redistribution', 'The signed build is not cleared for sharing', 'The signature identifies the asset revision, but its license covers internal use only. The pack cannot be included in a public bundle.', 'Exclude pack from export', 'The export contains the portable layout without Pine Studio assets. Reconsider inclusion only after clearance for that revision.']
    ]
  }
});
