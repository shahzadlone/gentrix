Object.assign(guides, {
  E14: {
    q: 'Where will the next agent run if my workstation goes offline?',
    tip: 'Map and List show the same routes. The local switch changes placement for new runs, not existing sessions.',
    how: 'Open Machines from Spaces. Find a checkout, inspect its host, compare Map and List and check the next-run target. Local environment off means remote only. Repair the unavailable route or choose another eligible destination explicitly. Inspecting a route does not grant access.',
    demo: 'Decide where the next review can start',
    rows: [['Laptop', 'Local · shell open'], ['Studio', 'Remote · ci/linux'], ['Lab', 'Remote · offline']],
    actions: [
      ['Exclude Laptop', 'Only Studio is eligible', 'The existing local shell stays open. Nothing has launched.', 'Disconnect Studio', 'No eligible remote remains. The review waits for a choice; it never silently starts on Laptop.'],
      ['Find ci/linux', 'Studio owns the checkout', 'Map highlights the connection to Studio, not the similarly named work on Laptop.', 'Switch to List', 'The same host and route remain selected without opening or moving a pane.']
    ]
  },
  E01: {
    q: 'How do I save my studio machine and tell why it won’t connect?',
    tip: 'Check the SSH destination, Gentrix service and version for one machine without interrupting the others.',
    how: 'In Machines → Add, choose an SSH alias and check the resolved hostname, account and project path. Answer connection prompts there, then check the Gentrix service and version before connecting. If the host is unavailable, open its diagnostics rather than changing another machine or pairing a browser.',
    demo: 'Add the studio machine',
    rows: [['SSH alias', 'studio → studio.lan'], ['Project path', '~/work/Ridgeline'], ['Service', 'Installed · stopped']],
    actions: [
      ['Start service', 'Studio is ready', 'The service started without a desktop. Its version matches this client and the project path is readable.', 'Save and connect', 'Studio is saved and Ridgeline opens there. Disconnect from Machines to leave the service running without a viewer.'],
      ['Inspect SSH route', 'Studio uses the office VPN', 'The alias resolves to studio.lan through the VPN. The host answered, but its Gentrix service is stopped.', 'Save without connecting', 'Studio stays in Machines as disconnected. Start its service when needed; the lab connection stays open.']
    ]
  },
  E02: {
    q: 'How do I let a teammate watch one task without handing over my keyboard?',
    tip: 'Approve a named device for a time-limited view, inspect its route and revoke it separately from your own access.',
    how: 'Open Machines → Share, pick the task and invited person, then set View only and an expiry. Check the requesting device name and connection route before approving it. Viewing never grants control. Revoke the share to end access; signing out of your own device is a separate action.',
    demo: 'Share Trail page redesign',
    rows: [['Audience', 'Mina · mina-tablet'], ['Access', 'View only · 20 minutes'], ['Route', 'Approved relay · certificate valid']],
    actions: [
      ['Approve tablet', 'Mina can watch Trail', 'The tablet can see this task through the relay for 20 minutes. Your keyboard and other tasks remain private.', 'Revoke now', 'The tablet disconnects and the invitation no longer works. Your own studio connection remains active.'],
      ['Require direct connection', 'No direct route yet', 'The tablet is outside the studio VPN. With relay access disabled, the request stays pending and no output is shared.', 'Cancel invitation', 'The pending request is withdrawn. Joining the VPN later will not grant Mina access.']
    ]
  },
  E03: {
    q: 'Should I attach, move or fork when I want to work on another machine?',
    tip: 'Watch work where it runs, hand off the only writable copy or start an independent fork with selected files.',
    how: 'From the task menu, choose Move work and compare the destination’s capacity with the task’s needs. Attach leaves execution in place; Fork copies selected work into a new task. For Move, wait for the source to go idle and become read-only before the destination takes control. After a break, resume from the transfer receipt rather than starting another writer.',
    demo: 'Place Trail page redesign',
    rows: [['Source', 'studio · idle · writable'], ['Destination', 'lab · 4 cores · 8 GB free'], ['Changes', 'src/hero.css · 1 nested task']],
    actions: [
      ['Attach from lab', 'Studio still runs Trail', 'Lab shows a read-only view of the live task. No history or files moved and studio still owns input.', 'Detach lab', 'The lab view closes. The original task and its nested work keep running on studio.'],
      ['Move to lab', 'Handoff interrupted', 'Studio is read-only. Lab received the edits and history, but the nested task has no receipt yet. Neither side accepts edits.', 'Resume from receipt', 'Lab verifies the remaining task and acknowledges the handoff before accepting edits. Studio stays read-only; use Move work again to return.'],
      ['Fork selected file', 'Independent lab task', 'Trail experiment starts with a copy of src/hero.css. The nested task, original history and control stay on studio.', 'Discard lab fork', 'Only Trail experiment is removed. No changes were merged into the original checkout.']
    ]
  },
  E04: {
    q: 'How do I use a remote path with spaces without running it as a command?',
    tip: 'Browse on the shell’s machine, change directory there or insert a quoted path at the cursor without pressing Enter.',
    how: 'In Terminal → Go to / Insert, check the machine and shell, then complete a partial path or show hidden entries. Choose Go to for a directory, Insert for the prompt or Copy for escaped text only. Paths containing hidden control characters cannot be inserted. Use Forget beside a recent path to remove it from this machine’s list.',
    demo: 'Choose a directory on studio',
    rows: [['Shell', 'studio · zsh · ~/work/Ridgeline'], ['At cursor', 'assets/Tra'], ['Recent match', 'assets/Trail Maps']],
    actions: [
      ['Go to directory', 'Studio changed folders', 'The shell is now in ~/work/Ridgeline/assets/Trail Maps. Your laptop’s working directory did not change.', 'Return to Ridgeline', 'The studio shell returns to the project root. Trail Maps is still available in studio’s recent paths.'],
      ['Insert at cursor', 'Quoted path in the prompt', 'The partial name becomes \'assets/Trail Maps\' at the cursor. The shell has not received Enter.', 'Undo completion', 'The original partial name is back at the cursor. Nothing ran and the working directory is unchanged.'],
      ['Copy escaped path', 'Path copied for zsh', 'The clipboard contains the quoted relative directory name. The current prompt is untouched.', 'Forget recent path', 'Trail Maps is removed from studio’s recents only. The directory and clipboard text are unchanged.']
    ]
  },
  E05: {
    q: 'Where does my screenshot go if I switch tasks halfway through a drop?',
    tip: 'Keep a drop tied to its original prompt or Gents draft, even if the upload finishes while another task is open.',
    how: 'Drop or paste into Composer or Terminal and check the named task before continuing. A shell that can read the source can use a quoted path; a remote target needs the file itself. Watch transfer progress and verify the destination before attaching or inserting. If focus changes or the link breaks, reopen the completed transfer for the original target before it expires.',
    demo: 'Drop a screenshot into Gents',
    rows: [['Original target', 'studio · Trail · Gents draft'], ['Upload', 'hero.png · 1.8 of 2 MB'], ['Now viewing', 'Beacon · lab terminal']],
    actions: [
      ['Finish upload', 'Verified, not attached', 'The checksum matches. Studio holds hero.png for 30 minutes, but the Beacon prompt receives nothing.', 'Return and attach', 'The image is attached to the original Trail draft, not sent. Remove the attachment before sending to take it out.'],
      ['Cancel transfer', 'Partial upload removed', 'Studio discarded the incomplete image. Both prompts and the original screenshot are unchanged.', 'Reopen original draft', 'Trail is focused with no attachment. Drop hero.png again here to restart the transfer.']
    ]
  },
  E06: {
    q: 'How do I choose which screen opens a link or file from studio?',
    tip: 'Choose the receiving device and app, keep edited downloads intact and release temporary sign-in routes.',
    how: 'Use the link menu → Preview / Open to inspect a link, then choose the intended viewer and app. If several viewers are present, select one explicitly rather than opening on every screen. Download a separate copy when the local file has edits. A temporary sign-in return route belongs only to the device that started it and closes on completion or cancellation.',
    demo: 'Handle a studio open request',
    rows: [['Request', 'Trail design review · hero.pdf'], ['Viewers', 'Laptop · tablet'], ['Laptop copy', 'hero.pdf · annotated locally']],
    actions: [
      ['Preview on tablet', 'Review on the tablet only', 'The tablet displays the studio PDF in a preview. No laptop window opens and nothing is saved over your annotations.', 'Close preview', 'The tablet returns to Trail. The source PDF and laptop annotations remain separate.'],
      ['Download to laptop', 'Local annotations detected', 'Downloads already contains an edited hero.pdf. Gentrix offers hero (2).pdf instead of replacing it.', 'Save separate copy', 'Downloads now contains both PDFs. Reveal hero (2).pdf to compare it or remove just the new copy.'],
      ['Open in laptop browser', 'Review site needs sign-in', 'Only the laptop browser opens. The temporary return route points back to this laptop, not the tablet.', 'Cancel sign-in', 'The return route closes immediately. Reopen the request on the intended device to start again.']
    ]
  },
  E07: {
    q: 'How do I move a folder of assets without replacing someone else’s edits?',
    tip: 'Preview paths, conflicts, link handling and space before copying a batch, then resume only missing files.',
    how: 'In Files → Transfer, select source folders and patterns, then check the full destination path on the receiving machine. Review the file list, free space, metadata and symbolic link policy before staging. Resolve conflicts before publishing; after a disconnect, resume verified parts where supported or clear the staging area yourself.',
    demo: 'Copy Trail assets to lab',
    rows: [['Source', 'studio · assets/trail/ · 24 files'], ['Target', 'lab · /work/Ridgeline/assets/trail/'], ['Preview', '36 MB of 80 MB free · map.svg differs']],
    actions: [
      ['Skip map.svg', '23 files staged', 'Lab verified the new files in a temporary folder. The edited map.svg is excluded and no project files have changed yet.', 'Publish 23 files', 'The new assets are in the lab folder. The existing map.svg is untouched; the transfer receipt lists the skipped path.'],
      ['Keep both maps', 'Interrupted after 18 files', 'The incoming map is named map-studio.svg. Lab has 18 verified files in staging and supports resuming the other six.', 'Resume remaining six', 'All 24 files are ready for review. Publish to keep both maps or clear staging to leave the project unchanged.'],
      ['Transfer without files', 'File copying excluded', 'The transfer contains the folder selection and path rules only. No images, links or metadata will be written to lab.', 'Restore file selection', 'The 24-file preview returns with map.svg still unresolved. Nothing has been uploaded.']
    ]
  },
  E08: {
    q: 'How do I open studio’s localhost preview when my laptop already uses port 5173?',
    tip: 'Open the right machine’s listener on a free local port while keeping the full page address. Copying starts nothing.',
    how: 'Click the terminal URL and open Services to check the emitting machine, process and port. If several listeners match, choose the one you meant and wait for it to be ready. Accept a free viewer port or request just the mapped URL; copying the original text alone creates no route. If the process restarts, recheck the listener before reusing a route.',
    demo: 'Open the Trail preview',
    rows: [['Studio link', 'localhost:5173/trail?mode=dark#map'], ['Listener', 'studio · Vite · PID 842'], ['Laptop', '5173 busy · 5174 free']],
    actions: [
      ['Open on 5174', 'Trail opened on this laptop', 'The browser shows localhost:5174/trail?mode=dark#map through a route to studio. Your local app on 5173 is untouched.', 'Stop preview route', 'The laptop tab loses its connection to studio. Both Vite on studio and the laptop app on 5173 keep running.'],
      ['Get mapped URL only', 'Route ready, no browser opened', 'This viewer can use localhost:5174/trail?mode=dark#map until the route closes. There are no connected tabs yet.', 'Release unused port', 'The route closes and 5174 is free. Click the original link again to request a fresh mapping.'],
      ['Copy original link', 'Original address copied', 'The clipboard still says localhost:5173/trail?mode=dark#map. Pasting it into the laptop browser would reach the laptop app.', 'Inspect studio listener', 'Services highlights Vite on studio at port 5173. No forward was created; select Open to route it deliberately.']
    ]
  },
  E09: {
    q: 'Can I reclaim a forward after sleep without closing someone else’s route?',
    tip: 'Check a route’s direction, owner, destination and expiry before reconnecting it or freeing the port.',
    how: 'In Services → Routes, open the named TCP or socket route and read the arrow from listener to destination. Check the owning session and expiry, especially for reverse routes that expose a viewer service to a host. Verify ownership before reclaiming or closing an orphan. A moved task needs a new binding; no credentials travel with the old one.',
    demo: 'Recover the Trail preview route',
    rows: [['Forward', 'Laptop :5174 → studio :5173'], ['Owner', 'Trail · laptop session 12'], ['State', 'Orphaned after sleep · 9 min left']],
    actions: [
      ['Verify and reclaim', 'Session 12 still owns the route', 'Studio confirms the original listener and the same task. The laptop can reconnect for the remaining nine minutes.', 'Reconnect preview', 'Trail is reachable again on laptop port 5174. Close this route in Services to release it early.'],
      ['Review closure', 'One orphan belongs to you', 'Session 12 matches. Closing the Trail forward will release laptop port 5174 without stopping the studio service or other routes.', 'Close Trail only', 'The forward is gone. Reopen the studio link to allocate a new port if you need the preview again.']
    ]
  },
  E10: {
    q: 'How do I hear remote audio without accidentally sharing my microphone?',
    tip: 'Choose playback and microphone access separately, see who owns capture and stop it when the connection breaks.',
    how: 'Open Services → Audio and check the route owner, device and supported formats. Select playback alone to listen, or explicitly allow microphone access for the named task and watch for the live indicator. A missing driver or denied permission leaves that direction off. After an interruption, check the device again before restarting capture.',
    demo: 'Choose audio for Trail review',
    rows: [['Owner', 'Trail review · studio'], ['Playback', 'Laptop headphones · 48 kHz'], ['Input', 'Laptop microphone · off']],
    actions: [
      ['Listen only', 'Playback in headphones', 'Studio audio plays at 48 kHz on this laptop. The microphone is off and studio receives no input.', 'Stop playback', 'The headphones are released from the route. Neither direction is active.'],
      ['Request microphone', 'Laptop permission required', 'Trail review requests the laptop microphone at 48 kHz. No sound leaves the laptop while the prompt is open.', 'Allow for this review', 'The live mic indicator names studio and Trail review. Stop capture releases the mic immediately; a lost link also ends capture.'],
      ['Keep microphone blocked', 'Input permission denied', 'Studio cannot record from this laptop. Playback is still available and no substitute microphone was selected.', 'Review device access', 'The laptop privacy panel identifies the blocked microphone. Changing permission alone does not start a recording.']
    ]
  },
  E11: {
    q: 'Can I review work on my phone without shrinking the terminal on my desktop?',
    tip: 'Swipe between task views, answer Inbox requests and keep offline drafts without taking over the desktop.',
    how: 'Open the mobile drawer → Task and tap or swipe between terminal, chat, files and review. Use Inbox to answer a request, or edit a draft offline and review it again after reconnecting. In the terminal, flick an arrow once or hold to repeat without navigating back. Request control before resizing the host; a reader can pan around the existing screen instead.',
    demo: 'Check Trail from a phone',
    rows: [['Desktop owner', 'studio · 132 × 40'], ['Inbox', 'Gents · review src/hero.css'], ['Phone', 'Viewing · draft unsent']],
    actions: [
      ['Review in Inbox', 'Gents wants a decision', 'The diff changes the hero height from 60 to 90 viewport units. The desktop keeps its size while you review the mobile crop.', 'Request a smaller crop', 'Gents receives the request for a smaller crop. The current change is not approved, and the Inbox item clears on both screens.'],
      ['Edit offline draft', 'Saved on this phone', '“Keep the trailhead visible” is editable offline. It has not been sent to Gents or posted in the terminal.', 'Reconnect and review', 'The draft reopens beside the current Trail conversation. Edit or discard it before choosing Send; reconnection sends nothing.'],
      ['Request control', 'Desktop still owns input', 'Studio has not granted the phone control. No keystrokes or resize requests reach the terminal.', 'Stay in reader mode', 'The request is withdrawn. Pan or select text on the phone while studio stays at 132 × 40.']
    ]
  },
  E12: {
    q: 'How can I tell whether the terminal I see after reconnecting is still live?',
    tip: 'Read timestamped output while offline, then verify the session, input owner and preview routes before typing.',
    how: 'Open the task banner → Recovery to distinguish a lost link from an intentional detach, sleeping host, reboot or incompatible service. Scroll the last output and check its age; it is not a live prompt. Reconnect only to the matching session and verify who owns input. Restore matching routes separately, without resizing another viewer’s desktop or replaying commands.',
    demo: 'Recover Trail after phone sleep',
    rows: [['Last output', '14:32 · 3 minutes ago'], ['Cached session', 'studio · Trail · generation 6'], ['Phone', 'Control suspended · preview offline']],
    actions: [
      ['Check live session', 'Same task, different controller', 'Studio confirms generation 6, but the laptop now owns input. The phone can read live output without changing the terminal size.', 'Rejoin as reader', 'The phone follows new lines. The laptop keeps control; request a handoff separately if you need to type.'],
      ['Check preview route', 'Listener has changed', 'The old Vite process is gone. A different process now uses 5173, so the phone has not reopened the cached address.', 'Find Trail preview', 'Services shows Trail’s new Vite listener on studio port 5175 for review. The stale route stays closed.'],
      ['Read cached output', 'Snapshot from 14:32', 'The final build lines remain searchable and scrollable. Input is disabled and the timestamp stays visible.', 'Return to recovery', 'The cached view stays available until a live session is verified. No command was resent or task restarted.']
    ]
  },
  E13: {
    q: 'How do I check which shell, paths and shortcuts work on this machine?',
    tip: 'Check support per build for shell profiles, drive mappings, shortcuts and services instead of relying on an OS badge.',
    how: 'Open Machines → Compatibility and choose the host build and viewer you actually use. Compare native shell profiles with WSL paths, then inspect shortcut, clipboard and host service support separately. If a desktop integration is unavailable in headless mode, use the listed alternative rather than assuming the terminal is unavailable too.',
    demo: 'Check a Windows studio host',
    rows: [['Host', 'studio · Windows 11 · headless'], ['Profiles', 'PowerShell · WSL Ubuntu'], ['Project', 'D:\\work\\Ridgeline']],
    actions: [
      ['Compare WSL paths', 'Drive D is mounted in Ubuntu', 'The WSL profile resolves the project to /mnt/d/work/Ridgeline. The PowerShell profile retains D:\\work\\Ridgeline.', 'Use WSL for next shell', 'The next shell starts in the mapped directory. Choose PowerShell again to return to native paths; existing shells are unchanged.'],
      ['Check shortcuts', 'Viewer reserves the shortcut', 'The browser handles Ctrl+W before the Windows terminal can receive it. The terminal menu offers Send key instead.', 'Inspect Send key', 'Ctrl+W is available as an explicit terminal action. Nothing was sent while inspecting it; close the menu to cancel.'],
      ['Check host services', 'No desktop clipboard', 'This headless build supports terminal sessions through ConPTY but cannot reach a signed-in Windows desktop clipboard.', 'Use viewer copy', 'Copy now targets selected output on this viewer, subject to its clipboard permission. The host clipboard stays untouched.']
    ]
  },
  K09: {
    q: 'How do I know which shared records actually reached a teammate’s machine?',
    tip: 'Compare local saves with each peer’s acceptance receipt, review rejected records and revoke future access.',
    how: 'Open Machines → Shared data and choose a team manifest, peer and records to replicate. Check the peer’s role against Vera policy; a selection filter does not grant access. Compare Saved here with each peer’s accepted, pending and rejected records. A newer offline copy cannot take control, and revoking access cannot erase copies already delivered.',
    demo: 'Share Beacon review records',
    rows: [['Manifest', 'Beacon · 3 records saved here'], ['Lab · reviewer', '2 accepted · retention policy rejected'], ['Tablet · offline', '1 pending · older role']],
    actions: [
      ['Inspect lab rejection', 'Retention policy stayed local', 'Lab accepted the review notes and Bay Draft summary. Vera excludes the retention policy from the reviewer role.', 'Exclude retention policy', 'The next lab sync includes only the two accepted records. The local policy and rejection receipt remain available.'],
      ['Review tablet update', 'Writer handoff not authorized', 'The tablet has a newer offline edit, but its previous role no longer permits a handoff. Beacon’s current owner remains in control.', 'Keep for comparison', 'The tablet edit is listed separately for review. It does not overwrite the accepted record or restore the old role.'],
      ['Revoke lab access', 'Two copies already delivered', 'The lab reviewer will lose future updates. The accepted notes and Bay Draft summary cannot be recalled.', 'Confirm revocation', 'The lab channel closes and outstanding transfers stop. Sharing again requires a fresh role approval; prior receipts remain visible.']
    ]
  }
});
