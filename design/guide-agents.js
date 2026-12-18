Object.assign(guides, {
  K13: {
    q: 'Can I work with several agents without moving their original panes?',
    tip: 'Add read-only links to Focus. Edit here transfers control explicitly. A draft or uncertain connection blocks transfer.',
    how: 'Choose Focus and add an agent from the picker or rail. Drag a header to an edge to split or the center to swap. Click its grip for precise placement. Visit the original through its path. Exit keeps the set; Clear returns control and restores parked originals.',
    demo: 'Review Linux checks in Focus',
    rows: [['Home', 'Studio / Gentrix / Checks'], ['Editor', 'Original'], ['Focus', 'Reader · same Codex session']],
    actions: [
      ['Edit here', 'Focus now edits', 'The original is read-only. Neither the process nor its working directory moved.', 'Park original', 'A return card keeps the original split available. Returning control restores the pane.'],
      ['Start a draft at home', 'Unsent input stays private', 'Focus sees the same public output, not the original editor’s draft.', 'Try to take control', 'Transfer is blocked. Go to the draft and finish or erase it before trying again.']
    ]
  },
  K14: {
    q: 'How do I compare agents briefly and get back to my draft?',
    tip: 'Projects → Gather opens a read-only board. Release returns to the desk; Add to Focus keeps the links.',
    how: 'Find a project or choose All projects, narrow the results, then Gather the matching online agents. Choose individuals or use a preset across projects. Every tile has an origin. Jump to an original only when you intend to change your destination.',
    demo: 'Inspect reviews from two machines',
    rows: [['Project', 'Gentrix · Laptop and Studio'], ['Agents', 'Three online'], ['Draft', 'Private to its editor']],
    actions: [
      ['Gather three', 'Three readers, no new runs', 'The board excludes the draft. Reading a question does not resolve it.', 'Release', 'The board closes. The previous pane, draft and scroll position are retained.'],
      ['Filter Needs you', 'Only matching requests remain', 'Keyboard review is ready, but Linux checks needs a decision.', 'Add selection to Focus', 'Linux checks has one linked view. The original is still the editor until an explicit handoff.']
    ]
  },
  C01: {
    q: 'How can I tell whether my agent finished or just went quiet?',
    tip: 'Check who reported a status and when, even if a shell or another program has taken over the terminal.',
    how: 'Open Activity on the task row and compare the foreground program with the last report. A direct report or agent event takes precedence over an optional guess from terminal activity. Idle at startup is not a completed turn. If the program changes, correct the label or leave it unknown and keep using the terminal.',
    demo: 'Trail page redesign · Activity',
    rows: [['Foreground', 'studio · shell → Gents'], ['Agent report', 'Idle at startup · 12 s ago'], ['Completed turns', 'None reported']],
    actions: [
      ['Inspect idle report', 'Waiting for the first prompt', 'Gents reported ready before it received any work. There is no completion event to clear from the Inbox.', 'Show terminal', 'The original pane opens at the empty prompt. You can return to Activity without starting a turn.'],
      ['Follow foreground changes', 'A different program has the pane', 'Gents exited and the shell opened an editor. The old idle report stays in history; the editor reports no status.', 'Mark as editing', 'Activity shows Editing as your correction for this program. Clear the correction to return to Unknown.']
    ]
  },
  C02: {
    q: 'How do I find the oldest request that actually needs me?',
    tip: 'Sort by time waiting for you, peek at the original prompt and jump back without losing your place.',
    how: 'In Inbox, filter to Needs me and sort by oldest actionable request. Expand a parent task to separate approvals from failures, background work and waits on other people. Glance shows the evidence without answering; open the source to respond or set a reminder. Back restores your previous pane and filter.',
    demo: 'Inbox · Waiting for you',
    rows: [['Ridgeline', 'Approve CSS edit · 18 min'], ['Beacon', 'Retention check failed · 6 min'], ['Filtered out', 'Bay Draft · waiting on reviewer']],
    actions: [
      ['Glance at CSS edit', 'One file needs permission', 'The prompt covers src/hero.css lines 28–36. Glancing leaves it unread and pending on both the task and its parent.', 'Open original request', 'The exact request opens beside the diff. Back returns to the oldest-first list; opening the request did not grant permission.'],
      ['Remind me in 15 min', 'CSS request set aside', 'The pending edit moves to Reminders. The Beacon failure is now first, and Gents is still waiting for an answer.', 'Undo reminder', 'The CSS request returns with its original waiting time. No second request or reminder remains.']
    ]
  },
  C03: {
    q: 'How do I get one useful alert instead of a banner on every screen?',
    tip: 'Test a delivery route, hide prompt text and see why focus or quiet hours suppressed an alert.',
    how: 'Open Inbox → Delivery and choose an agent, event type and destination. Set quiet hours and decide whether the alert may include prompt text, then test the route. Gentrix suppresses alerts for work already in focus and groups repeat reports of the same event. Open an alert to see the request revision it refers to, not a newer prompt.',
    demo: 'Gents approvals · Alert delivery',
    rows: [['Route', 'Desktop, then phone · titles only'], ['Quiet hours', '22:00–07:00 · studio time'], ['Current event', 'Edit #42 · revision 2 · in focus']],
    actions: [
      ['Test desktop banner', 'Banner suppressed by focus', 'You are looking at edit #42. Delivery records the test without sounding a chime or forwarding the same alert to your phone.', 'Test in background', 'One test banner shows only the task title. Opening it returns to revision 2 without answering the request.'],
      ['Preview 23:00 delivery', 'Quiet hours cover both devices', 'At 23:00 the request stays in Inbox without a banner or sound. Repeat reports still count as one event.', 'Remind at 07:00', 'One reminder is set for this revision if still pending. Cancel it in Inbox without changing quiet hours.']
    ]
  },
  C04: {
    q: 'Can I run my own agent if Gentrix has no chat integration for it?',
    tip: 'Compare installed agents on the chosen machine and see which controls each actually supports.',
    how: 'Choose Start agent from the task menu and check the machine, installed command and account before launch. Select an integration to see its chat, permission, steering and usage controls. For an unsupported command, use the raw terminal and answer prompts there; Gentrix does not turn printed text into chat controls.',
    demo: 'Ridgeline · Start agent on studio',
    rows: [['Workspace', 'feat/trail-hero'], ['Gents', 'Installed · Studio team account'], ['Custom CLI', 'Local reviewer · terminal only']],
    actions: [
      ['Inspect Gents', 'Native chat available', 'The installed integration supports turn history, one-time decisions and steering. This account reports tokens but not a price per turn.', 'Start in Work', 'Gents opens on feat/trail-hero with the Studio team account. No prompt has been sent; close the idle session to choose again.'],
      ['Inspect local reviewer', 'Prompts stay in the terminal', 'The reviewer is installed on studio but has no integration for decisions, usage or steering. Its own settings govern permission prompts.', 'Open raw terminal', 'The reviewer opens in the Ridgeline checkout. Use its native exit command to return to the shell and choose a different agent.']
    ]
  },
  C05: {
    q: 'Will switching from chat to a terminal start a new conversation?',
    tip: 'See whether Continue in changes the view or copies selected context into a separate session.',
    how: 'In Work, open Continue in and look for Same session or New session beside each destination. Check whether you must exit first and review any summary, omitted turns and attachments before copying. If the destination cannot continue, return to the original session with its draft intact.',
    demo: 'Continue the Trail page discussion',
    rows: [['Source', 'Gents · session T84 · 12 turns'], ['Draft', 'Keep the mobile heading on two lines'], ['Attachments', '2 screenshots · 1 test log']],
    actions: [
      ['Switch to terminal', 'Same session · T84', 'The terminal shows the running Gents process, not a second agent. Your unsent text stays in the Work composer.', 'Return to Work', 'All 12 turns and the draft are back in view. No history was copied and no prompt was submitted.'],
      ['Preview side question', 'New session · summary only', 'The proposed handoff includes the heading constraint and the last two turns. Ten earlier turns, three attachments and the unsent draft are excluded.', 'Open separate draft', 'A new draft contains only the reviewed context. Discard it to return to T84; the original conversation is unchanged.']
    ]
  },
  C06: {
    q: 'How do I show the agent just the CSS lines and note I mean?',
    tip: 'Preview exact ranges, quoted task text and attachments before any of them leave the composer.',
    how: 'In Work → Add context, choose a file range, quote a task message or attach a paste. Check the outgoing preview: a path mention is different from embedding file contents, and a large paste may appear as a separate file. Remove unwanted items or stash the draft before sending. Inserting skill text lets you edit it without invoking the skill.',
    demo: 'Compose · Fix the Trail heading',
    rows: [['Recipient', 'Gents · Ridgeline · T84'], ['Selection', 'src/hero.css:28–36'], ['Task quote', 'Design review · “Keep two lines”']],
    actions: [
      ['Preview selected lines', 'Nine lines and one quote', 'The message embeds only lines 28–36 and the selected review sentence. The rest of the stylesheet and review thread are absent.', 'Use path instead', 'The CSS excerpt is replaced by its path and line numbers. Reattach the range if the recipient cannot read this checkout.'],
      ['Attach pasted output', 'Test output added as a file', 'The 48 KB paste appears as heading-test.txt beside the range and quote. The question stays editable above the attachments.', 'Remove test output', 'Only the pasted file is removed. The original selection, quote and question are still in the unsent draft.']
    ]
  },
  C15: {
    q: 'Can I message an agent already working in a different space?',
    tip: 'Choose the existing session. A note, a queued turn and an accepted interruption have different receipts.',
    how: 'In the normal prompt, type “Ask Index rebuild on Studio to check the cold run” and press Enter. A unique authorized match needs no form. If several match, choose in the thread. The recipient sees an attributed card. Follow its source, return with Back or reply to that exact conversation. Steering requires permission and an eligible active turn. This never types into a shell.',
    demo: 'Two spaces · one question',
    rows: [['Sender', 'Laptop / Notes / Reviewer'], ['Recipient', 'Studio / Gentrix / Manager · turn 12'], ['Question', 'Does the fix include the empty header?']],
    actions: [
      ['Queue a question', 'Notes / Reviewer → Manager · held', 'Manager is typing. The question is stored, not injected. Its sender and first line are visible without opening the conversation.', 'Expand after the draft clears', 'Manager receives the next turn. The draft survives. Reply targets Notes / Reviewer, not whichever agent is now selected.'],
      ['Steer an eligible turn', 'Manager accepted context · turn 12', 'The linked adapter acknowledged the exact turn. Search can reveal the folded message. No shell text, Enter or approval was sent.', 'Visit sender and return', 'The source opens at Notes / Reviewer. Back restores the same Manager conversation and scroll position.'],
      ['Try a raw shell', 'No message adapter', 'A terminal address alone cannot accept a model message. The draft is still yours.', 'Keep as an Inbox note', 'The note is readable by the user. No agent receipt, new process or raw input was generated.']
    ]
  },
  C07: {
    q: 'Should I queue a follow-up or change what the agent is doing now?',
    tip: 'Queue after the current turn, steer that turn explicitly or check an uncertain send before trying again.',
    how: 'Open Delivery in the composer. Queue is the default: edit, reorder, hold or cancel a message before it leaves. Use Steer now only to change the named active run; automatic messages wait while you type. If the connection drops during a send, check its receipt before considering another attempt.',
    demo: 'Delivery · Trail layout pass',
    rows: [['Active run', 'T84 · turn 12 · editing CSS'], ['Your draft', 'Keep the tablet layout unchanged'], ['Automation', '1 test report held while typing']],
    actions: [
      ['Queue after turn 12', 'Follow-up waiting', 'The tablet constraint is next in line, ahead of the held test report. It will not change the current CSS edit.', 'Move back to draft', 'The follow-up leaves the queue before delivery. Its text is editable again and the automatic report stays held while you type.'],
      ['Steer turn 12 now', 'Steering received by turn 12', 'Gents acknowledges the tablet constraint on the active turn. It is not queued again, and edits already made are not reversed.', 'Inspect current diff', 'The tablet rule was already changed. Review that hunk separately before deciding whether to restore it.'],
      ['Inspect interrupted send', 'Delivery unknown', 'The connection dropped after submission but before a receipt arrived. Gentrix keeps the exact text and destination without resending.', 'Check receipt on reconnect', 'Gents reports one accepted message for turn 12. The pending marker clears and no duplicate is queued.']
    ]
  },
  C08: {
    q: 'If I rewind a turn, will it also undo the file edits and review comment?',
    tip: 'Compare conversation, file and external effects at a checkpoint before choosing what to rewind.',
    how: 'Open a turn menu in Work and expand the tool results to see what changed. Pick a checkpoint and compare its conversation and file effects separately; a posted comment is outside the checkout. Fork to try a different prompt without replacing the original thread. Review any later edits before restoring files.',
    demo: 'Turn 12 · Before the heading change',
    rows: [['Checkpoint', 'End of turn 11'], ['File effect', 'src/hero.css · 1 changed hunk'], ['External effect', 'Review comment #38 posted']],
    actions: [
      ['Fork from turn 11', 'Alternate conversation ready', 'The fork ends before the heading change. It still sees the current checkout, and comment #38 remains posted.', 'Edit the fork prompt', '“Try a smaller heading at 390 px” is an unsent draft in the fork. Close it to return to the original turn 12.'],
      ['Preview file restore', 'One CSS hunk would revert', 'The checkpoint can restore the old heading size without rewinding the conversation. It cannot retract comment #38.', 'Restore CSS hunk', 'The heading returns to its turn 11 size. Turn 12 remains visible with its diff, so you can review and reapply the change.']
    ]
  },
  C09: {
    q: 'Can I approve one edit without granting access to the whole project?',
    tip: 'Check the exact request and who enforces it; a second device cannot answer a settled request again.',
    how: 'Open the inline request or its Inbox entry and read the proposed action, scope and permission mode. Choose Allow once or Deny; cancel the dialog to leave the request unanswered. Remember a rule only if the provider can enforce that exact scope, and revoke it in permissions. If another client answered first, inspect the receipt rather than trying again.',
    demo: 'Request #42 · Edit the Trail heading',
    rows: [['Issuer and enforcer', 'Gents · T84 · ask before edits'], ['Action', 'src/hero.css:31 · 48px → 42px'], ['Scope', 'One patch · revision 2']],
    actions: [
      ['Allow once', 'One patch authorized', 'Gents accepted the decision for revision 2 only. No rule covers future edits, and permission alone does not prove the write succeeded.', 'Check file result', 'The diff shows 42px on line 31. Restore that hunk in Changes to undo the edit; the receipt stays in history.'],
      ['Deny this patch', 'Edit refused', 'Gents received a denial for this patch. The heading remains 48px and no permanent block was added.', 'Draft an alternative', '“Try 44px instead” is ready for review. Sending it would require a fresh decision for any new patch.'],
      ['Check other device', 'Already denied on phone', 'The phone submitted the first accepted answer for revision 2. The desktop controls are now read-only; a late approval cannot override it.', 'Open decision receipt', 'The receipt links the phone decision to request #42. Ask Gents for a new proposal if the change is still needed.']
    ]
  },
  C10: {
    q: 'How do I delegate a review without losing track of helpers or their services?',
    tip: 'Pin a helper to a role and base, trace its evidence and see what will survive stopping the parent.',
    how: 'In Work → Delegate, choose the role, base revision, destination and owner before launch. Expand the tree to distinguish native helpers from separate Gentrix jobs and inspect dependencies, output and failures. Compare the linked reports rather than treating disagreement as a pass. Before stopping the parent, review which descendants it owns and move any service you need into its own pane.',
    demo: 'Trail page redesign · Helper tree',
    rows: [['Parent', 'Gents T84 · studio · base 7ac41d2'], ['Native helper', 'Layout reviewer · read only'], ['Owned job', 'Preview · localhost:5173']],
    actions: [
      ['Delegate mobile review', 'Second reader on the same base', 'A read-only mobile reviewer joins T84 on studio at 7ac41d2. It waits for the preview job before capturing the 390px layout.', 'Compare reports', 'The desktop report passes; the mobile screenshot shows a clipped heading. Both sources remain linked so you can reopen the disputed layout.'],
      ['Preview stopping T84', 'Preview would stop too', 'The parent owns the layout reviewer and preview job. Closing the parent with its children would take localhost:5173 offline.', 'Adopt preview in a pane', 'The running preview now belongs to its own studio pane. The parent is still active; review the updated stop list or stop the preview separately.']
    ]
  },
  C11: {
    q: 'How do I resume the exact conversation after my machine wakes up?',
    tip: 'Match the native session and workspace or open retained history without replaying old prompts.',
    how: 'Open Recovery → Conversation and match the machine, workspace and native session ID, not just the task name. Resume only when the installed integration recognizes that session in that workspace. If it is unavailable, inspect history or start a separate attempt and choose what to copy. Old output stays separate and is never submitted as a prompt automatically.',
    demo: 'Recover · Trail page redesign',
    rows: [['Saved session', 'Gents T84 · studio · paused'], ['Workspace', 'Ridgeline · feat/trail-hero'], ['Last output', 'Turn 12 · heading diff']],
    actions: [
      ['Match and resume T84', 'Native session found', 'Gents confirms T84 in the saved Ridgeline workspace. The paused conversation reopens at turn 12 without sending the last prompt again.', 'Show last output', 'The heading diff is marked as earlier output. Return to the empty composer to continue when ready.'],
      ['Open history only', 'Read-only record', 'The saved turns and diff are available even if the Gents integration is missing. No program starts on studio.', 'Prepare a new attempt', 'A separate draft opens with the workspace preselected and no history attached. Copy a selected quote or discard it and return to T84.']
    ]
  },
  C12: {
    q: 'Whose quota did I hit, and can I wait instead of switching accounts?',
    tip: 'See the account, machine, reported usage and reset window before authorizing a different payer.',
    how: 'Open Activity → Usage and choose the machine and account behind the run. Check the provider report and reset window; an unknown price is not zero. Keep work paused if the limit is reached or the cost is unclear, even after sleep. Review and confirm a different payer explicitly rather than relying on automatic fallback.',
    demo: 'T84 · Paused at the team limit',
    rows: [['Account', 'studio · Studio team · Gents'], ['Provider report', '50 of 50 turns · resets 14:00 UTC'], ['This conversation', '18k of 64k tokens · cost unknown']],
    actions: [
      ['Wait for team reset', 'Paused on the team account', 'The draft and account choice survive sleep. Reaching 14:00 UTC prompts a fresh usage check, not an automatic paid turn.', 'Review refreshed limits', 'The provider now reports 50 turns available. Cost is still unknown, so the draft remains paused for your review.'],
      ['Review personal account', 'Different payer · not switched', 'The personal account on studio reports 12 turns available at $0.08 per turn. Only the next follow-up is selected; team history stays attributed to the team.', 'Confirm one personal turn', 'The reviewed follow-up runs once against the personal account. Future turns return to the paused team account; an accepted charge cannot be undone here.']
    ]
  },
  C13: {
    q: 'Can I dictate a prompt, fix the wording and send only the text?',
    tip: 'Choose where speech is transcribed and edit the result before inserting it into a draft.',
    how: 'Open Microphone in the composer and choose the input device and local or hosted transcription. Check where audio will travel before recording; sharing remote audio does not start transcription. Stop when the recording indicator is on, correct the transcript and insert it into the draft. Losing control stops capture, and playing back a reply never turns on the microphone.',
    demo: 'Voice · Trail layout note',
    rows: [['Input', 'Laptop microphone · off'], ['Transcription', 'On this device · Ridgeline vocabulary'], ['Destination', 'Gents T84 · unsent draft']],
    actions: [
      ['Dictate locally', 'Recording on this device', 'The microphone indicator is live. Local transcription hears “Keep the trail title on two lines.” No audio is being sent to studio.', 'Stop and edit', 'Capture ends and the editable preview reads “Keep the Trail title on two lines.” Insert the text or discard it without sending.'],
      ['Review hosted route', 'Audio would leave this device', 'The hosted transcriber would receive microphone audio, not just the resulting words. The microphone stays off until recording is authorized.', 'Keep local transcription', 'The hosted route is dismissed. No audio was uploaded, and the local vocabulary remains selected.'],
      ['Play previous reply', 'Playback only', 'The speakers read “The heading wraps at 390 pixels.” The microphone stays off and the draft is untouched.', 'Stop playback', 'Speech stops at the current sentence. Replay the reply from Work without granting recording access.']
    ]
  },
  C14: {
    q: 'Can one prompt start several models in their own harnesses?',
    tip: 'Ask once, inspect each delegate and compare its report without leaving the parent.',
    how: 'Name the models, harnesses and effort in one request. The parent checks each route, shares only its assignment and starts authorized sessions in parallel. Open a child by ID or tile them. Watch who needs input, which reports disagree and which are missing. Never treat a finished parent turn as a finished group.',
    demo: 'One code review · four independent assignments',
    rows: [['Parent', 'Codex · medium · studio'], ['Requested', 'Codex high, Muse xhigh, Antigravity, Claude'], ['Access', 'Same revision · verified read-only workspace']],
    actions: [
      ['Start review', 'Parent waiting · 4 active', 'All four routes are authorized. The parent yields its turn while separate sessions review the same base. Open a child without changing the parent model.', 'Compare results', 'Three agree; one disputes the layout fix at 390px. The summary links to all four reports and flags the disagreement. No change is applied.'],
      ['Lose a launch receipt', 'Three confirmed · one unknown', 'Do not assume failure or start a second billable session. Look up the assignment on the owning host.', 'Reconcile by ID', 'The host returns the existing fourth session. Its result routes to the same group, without replaying any prompt.'],
      ['One harness signed out', 'One blocked · no fallback', 'The binary is installed but its selected account is unavailable. Other authorized assignments retain their receipts.', 'Review next step', 'Sign in on the correct host, then retry just this assignment. A different account or model requires an explicit choice.']
    ]
  },
  K07: {
    q: 'Why did a Gents approval disappear after I answered in another window?',
    tip: 'Trace a native request back to its Gents turn, helper job and decision receipt across windows.',
    how: 'In Work → Native request, check the Gents session, turn and issuer against the original prompt. Gentrix checks with Gents for an existing answer before offering controls. If the request was handled elsewhere, open its receipt; if the issuer is offline, wait for a fresh status instead of answering again. Follow the linked delegation to see exactly which job requested access.',
    demo: 'Gents · Reconcile native request #58',
    rows: [['Session', 'T84 · turn 13 · studio'], ['Delegation', 'Mobile reviewer · job 6'], ['Native request', '#58 · open Trail preview']],
    actions: [
      ['Check with Gents', 'Answered in native chat', 'Gents records a one-time approval at 10:42 for job 6. The pending entry clears from Inbox without opening the preview a second time.', 'Read receipt #58', 'The receipt links the original issuer, turn 13 and job 6. Reopen the job to inspect its result, not to repeat the approval.'],
      ['Trace job 6', 'Mobile reviewer requested a preview', 'The delegation links job 6 to the Trail preview on localhost:5173. Its Gentrix tools are limited to this task, not every pane on studio.', 'Open job output', 'One 390px capture is linked to the request. Return to turn 13 to review the screenshot without relaunching the helper.']
    ]
  },
  K11: {
    q: 'How do I share a failing test and screenshot without passing along stale evidence?',
    tip: 'Check each capture against the current revision and remove individual items before sharing.',
    how: 'Open Work → Add context → Evidence and select the relevant terminal lines, browser capture and diff hunk. Inspect the source, capture revision and destination for each item. An older capture keeps its original revision; remove or recapture it rather than presenting it as current. Preview the remaining items before sending.',
    demo: 'Evidence for Gents T84 · Current revision b812ef4',
    rows: [['Test output', 'heading-wrap · lines 91–96 · b812ef4'], ['CSS hunk', 'src/hero.css:28–36 · b812ef4'], ['Screenshot', '.trail-title · 390px · 7ac41d2']],
    actions: [
      ['Inspect older screenshot', 'Captured before the CSS edit', 'The 390px image shows .trail-title at 7ac41d2. It cannot establish whether the failure still appears at b812ef4.', 'Recapture selection', 'The tray now shows a new 390px image from localhost:5173 at b812ef4. The earlier image remains in capture history under its old revision.'],
      ['Remove screenshot', 'Only test lines and CSS remain', 'The draft excludes the older image. The six selected test lines and one CSS hunk still carry their original source links.', 'Preview for Gents T84', 'The outgoing preview shows two items at b812ef4, not the full log or stylesheet. Add the image back from history if needed; nothing has been sent.']
    ]
  },
  K12: {
    q: 'How can I run several reviewers without getting five separate decisions to make?',
    tip: 'Limit writers per checkout and group reports by decision without hiding disagreement or missing evidence.',
    how: 'Open Delegate → Limits and set the number of writers per checkout and decisions you can review at once. Check machine headroom and agent quota separately; spare quota does not free a busy checkout. Open each grouped decision to compare sources and request missing evidence before accepting it. A finished helper is not automatically a vote in favor.',
    demo: 'Ridgeline · Review the heading breakpoint',
    rows: [['Checkout', 'feat/trail-hero · 1 of 1 writers'], ['Review capacity', '1 of 1 decisions · 5 helpers finished'], ['Studio capacity', '2 agent slots free · 1 GB available']],
    actions: [
      ['Compare five reports', 'One decision · evidence split', 'Three reports favor 640px, one shows clipping at 640px and one lacks a screenshot. The dissent and missing capture are visible beside the proposed breakpoint.', 'Request missing capture', 'The fifth reviewer gets a request for a 390px screenshot in the same decision. The breakpoint stays undecided and the other reports remain attached.'],
      ['Queue a second writer', 'Waiting for the checkout', 'Two agent slots are available, but the first writer still owns feat/trail-hero and your review slot is full. No competing change starts.', 'Withdraw queued writer', 'The second assignment is removed before launch. The active writer and the existing review keep their slots.']
    ]
  }
});
