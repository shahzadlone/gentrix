Object.assign(guides, {
  D01: {
    q: 'How do I start the Trail redesign without taking my unfinished edits along?',
    tip: 'Compare what each checkout shares, where it starts and which files a new task can change.',
    how: 'In the planned Space → Projects → Workspace step, name the space and choose a folder, shared checkout, worktree, independent clone or protected copy. Check the starting commit separately from the branch you’ll compare against, then review dirty files and the isolation barrier. A branch alone doesn’t confine a Gent. Create once and wait for preparation to finish before sending the first prompt.',
    demo: 'Trail page redesign · Choose a workspace',
    rows: [['Start / compare', 'release/2.4 / main'], ['Original', '2 modified files · 1 staged hunk'], ['Branch', 'feat/trail-hero already exists']],
    actions: [
      ['Plan a worktree', 'That branch is in use', 'The studio checkout owns feat/trail-hero. A new branch can start at release/2.4 without moving the staged hunk or copying local edits.', 'Create feat/trail-layout', 'One worktree is prepared, even if Create is pressed twice. Its first comparison is against main. The original index is untouched.'],
      ['Inspect shared checkout', 'Both tasks would edit the same files', 'The existing branch, uncommitted changes and index belong to one checkout. Switching it to release/2.4 could disturb the other task.', 'Keep the original untouched', 'The shared plan is discarded. No branch switched, no files were stashed and the task name is still filled in.'],
      ['Plan a protected copy', 'Choose the barrier before starting', 'The copy will start from the release commit, excluding local edits. Studio offers a container; the copy itself is not a security boundary.', 'Create with container', 'Preparation finishes in a separate copy under the selected barrier. Nothing is written back to the studio checkout.']
    ]
  },
  D02: {
    q: 'Can I work across the site and its design system without changing the linked originals?',
    tip: 'Give each repository its own checkout policy and see which roots need attention before you edit.',
    how: 'Open Project → Roots and add each repository or existing worktree under its name on this host. Inspect nested repositories, ignored files and links that point outside a root before choosing what to share or copy. Check each result separately; retry a failed root without recreating the others. Open the task’s review list to see which repository owns each change.',
    demo: 'Ridgeline · Prepare three roots on studio',
    rows: [['Site', 'Worktree ready · feat/trail-hero'], ['UI kit', 'Copy paused · icons submodule stale'], ['Photos', 'Link to ../archive · excluded']],
    actions: [
      ['Repair UI kit copy', 'The copied icons don’t match the project', 'The UI kit pins icons at 7be210, but the copy has 5da030. Only the copied submodule needs updating.', 'Retry UI kit at 7be210', 'The kit is ready alongside the existing site worktree. Their changes appear under separate reviews. Photos remain excluded.'],
      ['Inspect photo link', 'The target is outside Ridgeline', 'Following the link would put edits in the shared archive. The Trail page only needs ridge.webp and map.webp.', 'Copy those two photos', 'Both images are local to the task. Edits won’t follow the link back to the archive. The UI kit still needs repair.']
    ]
  },
  D03: {
    q: 'How can I reuse project setup without running every hook a repository suggests?',
    tip: 'Compare local recipes with project suggestions, estimate disk use and retry just the step that failed.',
    how: 'In Project → Recipes, compare repository suggestions with your trusted local settings for this host. Review the environment, startup tabs, first Gent, hooks and disk estimate before approving any changes. If setup stalls, cancel or retry the failed step from its progress row. Review cleanup separately from deleting branches, commits or task history.',
    demo: 'Ridgeline · Studio setup stopped at Preview',
    rows: [['Local recipe', 'Dependencies ready · port 5173 busy'], ['Suggested change', 'Add a cleanup hook on close'], ['Storage', '1.8 GB free · 640 MB needed']],
    actions: [
      ['Inspect port conflict', 'The Docs preview owns 5173', 'The Trail preview can use 5174 on studio. There’s no need to stop Docs or repeat the dependency install.', 'Retry Preview on 5174', 'The Trail tab opens on 5174. Only this run uses the override; the next task still asks for 5173.'],
      ['Compare cleanup hook', 'The suggestion removes more than cached files', 'The local recipe clears generated previews. The repository also proposes removing the task worktree whenever its last tab closes.', 'Keep local cleanup', 'Closing a tab won’t remove the worktree. The suggested hook stays inactive and the failed Preview step remains available to retry.']
    ]
  },
  D04: {
    q: 'What happens to my unsaved changes if a Gent saves the same file?',
    tip: 'Compare your buffer with the latest file on its actual host before deciding what to save.',
    how: 'Toggle Files at the top right beside Changes. Follow the focused folder or pin a root. Select to preview, Keep to pin a file. Use Quick Open and check the host and folder in the breadcrumbs. Reveal the file in an external editor if needed, but return to Compare if another writer saves first. Autosave pauses on that conflict; merge the versions or save your buffer separately. Check encoding and line endings before writing.',
    demo: 'src/hero.css · The file changed on studio',
    rows: [['Your buffer', 'Heading size 48px → 44px'], ['On disk', 'Gent changed top padding 64px → 40px'], ['Format', 'UTF-8 · LF']],
    actions: [
      ['Compare both versions', 'The edits touch different rules', 'Keep the 44px heading from your buffer and the 40px padding from studio. The combined preview has no other changes.', 'Save combined version', 'The latest disk version still matches the comparison. Both edits are saved with LF endings and autosave resumes.'],
      ['Keep my version separately', 'Choose a sibling file on studio', 'src/hero-draft.css is available. It will contain your full unsaved version, including the old padding, without replacing hero.css.', 'Save draft and reload original', 'Your draft opens beside the current hero.css. Copy the heading rule back when ready; the Gent’s version is still intact.']
    ]
  },
  D05: {
    q: 'Can I inspect a generated report without letting it run scripts?',
    tip: 'Switch between source and an isolated preview, with clear limits for large files and active content.',
    how: 'In Files → Preview, check the detected type and choose Raw or Rendered. Use the table, document or media view for supported files; a size notice tells you when only part is shown. Keep HTML and notebook output inert unless you trust the source and explicitly approve active content. If a preview is incomplete, open the full file separately rather than treating the excerpt as the whole report.',
    demo: 'Trail accessibility report · Preview options',
    rows: [['Artifact', 'reports/trail.html · 18 MB'], ['Detected', 'HTML · embedded charts'], ['Preview', 'First 1 MB · scripts off']],
    actions: [
      ['Read raw source', 'The summary is inside the excerpt', 'The source lists three contrast failures. The detailed results extend past the preview limit, so there may be more findings to inspect.', 'Open full file as text', 'The complete HTML opens as text, not a running page. Search for the hero heading without enabling the report’s scripts.'],
      ['Render without scripts', 'The table works without the chart', 'The isolated preview shows a contrast ratio of 3.1:1 for the hero caption. The interactive chart needs permission to run code.', 'Review active content', 'The trust prompt identifies trail.html and its source. No scripts have run; decline to stay with the static table.']
    ]
  },
  D06: {
    q: 'How do I show a Gent the exact spot where the Trail heading gets clipped?',
    tip: 'Attach an element, region or screenshot to a revision and decide who controls the browser.',
    how: 'Open Preview → Inspect in the intended browser profile and reproduce the problem at the affected width. Select an element or drag over a region, capture it and add a note before choosing a recipient. Sending evidence doesn’t hand over the browser; grant control separately and use Take back when you want it returned. Recheck the note against the new revision before resolving it.',
    demo: 'localhost:5173/trail · Narrow-screen review',
    rows: [['Profile', 'Ridgeline preview · 390 × 844'], ['Revision', '9ac72e · heading clipped on line 2'], ['Control', 'You · Trail Gent waiting']],
    actions: [
      ['Pin the heading', 'Note attached to the Trail title', 'The selected heading, 390px viewport and revision 9ac72e accompany “Keep the second line above the photo credit.” No other tab is included.', 'Send to Trail Gent', 'The note is open for review. You still control the browser and can reopen the original capture even if the heading moves.'],
      ['Capture the overlap', 'The crop includes both text blocks', 'The screenshot shows the last word and photo credit touching. It’s tied to this revision rather than a selector that might change.', 'Keep as a private note', 'The crop stays in this review without being sent. Compare it with a new capture before marking the overlap resolved.'],
      ['Hand over this preview', 'Trail Gent controls the preview tab', 'The Gent can now reproduce the clipping by changing the viewport. Your other browser profile is not part of the handoff.', 'Take back control', 'The Gent stops interacting and the tab returns to you at 390px. The recorded evidence stays available for review.']
    ]
  },
  D07: {
    q: 'Can I test the Trail page on a phone without interrupting someone else’s session?',
    tip: 'Check the host, device owner and control permissions before capturing, resetting or releasing a device.',
    how: 'Go to Preview → Devices and select the host before choosing a simulator or pooled device. Check who owns the session and whether you can view, capture or control it; a browser preview grants none of those device permissions. Only install or reset on a device you’re authorized to control, and release it when finished. If a platform is unavailable, check the missing host requirement instead of treating a resized tab as a device test.',
    demo: 'Beacon lab · Pick a mobile test target',
    rows: [['Pixel 8 · lab', 'Yours · capture and control'], ['Pixel 7 · lab', 'Mira’s session · view only'], ['iOS · studio', 'Linux host · no iOS simulator']],
    actions: [
      ['Inspect Pixel 8', 'The title has a clipped accessibility label', 'The screen capture and accessibility tree show only “Ridgeline” where the full Trail title should appear. Reset would clear test state.', 'Save capture and release', 'The capture is attached to the Trail task. Your control session ends and the Pixel returns to the pool without a manual reset.'],
      ['View Mira’s Pixel 7', 'Mira keeps control', 'You can watch the live screen, but cannot tap, capture, install or reset. Opening this view doesn’t reserve the device for you.', 'Leave shared view', 'The viewer closes without ending Mira’s session. Your Pixel 8 reservation remains active.'],
      ['Check iOS availability', 'Studio cannot run this simulator', 'The selected runtime needs a macOS host with the matching simulator installed. Browser emulation on Linux won’t exercise the native app.', 'Show compatible hosts', 'The lab Mac lists an available iPhone 15 simulator. Select it and check access before starting a separate session.']
    ]
  },
  D08: {
    q: 'How do I comment on just the lines a Gent changed without posting to the wrong revision?',
    tip: 'Choose a comparison, anchor a discussion to a range and send it privately or publish it on purpose.',
    how: 'Toggle Changes beside Files at the top right. Inspect staged, unstaged, untracked and conflicted files. Select a path to jump to the hunk. In Compare, choose a turn, checkpoint, working tree, index, branch or hosted review and verify both revisions. Switch between split and unified views, then select the relevant lines; a turn comparison alone doesn’t prove who typed them. Check notices for renamed, binary or shortened files before judging the full change. If the anchor goes stale, locate the new range yourself before sending or publishing.',
    demo: 'Trail review · A comment outlived its lines',
    rows: [['Comparison', 'Turn 6 → Turn 7 · 9ac72e'], ['Draft', 'hero.css:42–46 · Keep the focus ring'], ['Review head', 'b5d812 · file renamed to banner.css']],
    actions: [
      ['Send original evidence', 'The old lines are still useful context', 'The note can go to Trail Gent with the original five lines and revision. It won’t be presented as a comment on the current file.', 'Send privately to Trail Gent', 'The Gent receives the historical excerpt marked outdated. Nothing is posted to the hosted review.'],
      ['Find the current rule', 'The old anchor no longer matches', 'The renamed file now has two focus rules. The split view shows the keyboard rule at banner.css:61–65 and the pointer rule below it.', 'Anchor to 61–65 and publish', 'The review head still matches b5d812. The focus-ring comment is posted on the keyboard rule, with the old range retained as context.']
    ]
  },
  D09: {
    q: 'How do I commit only my heading fix when other edits are in the same file?',
    tip: 'Stage a hunk, review the exact index and stop if anything changes before the commit.',
    how: 'In Changes → Staged, select the heading hunk rather than the whole file and inspect everything already staged. Edit the commit message and respond to signing or hook prompts. If the index changes or a hook rejects the commit, review the updated diff before retrying; don’t stage unrelated edits. Push and publish are separate actions.',
    demo: 'feat/trail-hero · Review a one-hunk commit',
    rows: [['Staged', 'src/hero.css · heading size only'], ['Unstaged', 'Photo spacing · README edits'], ['Message', 'RID-42: Keep Trail title visible on mobile']],
    actions: [
      ['Commit reviewed hunk', 'The heading fix is committed locally', 'Commit 8df210 contains just the approved heading change. The photo spacing and README edits remain in the working tree.', 'Inspect commit diff', 'The diff contains one heading rule and no other files. The branch is one commit ahead; nothing was pushed.'],
      ['Resume a paused commit', 'The index changed during review', 'A second writer staged README after your preview. Gentrix stopped before committing either file or removing anyone’s staged work.', 'Compare staged versions', 'The added README hunk is highlighted beside the original selection. Leave it staged and wait for its owner before retrying the one-hunk commit.'],
      ['Try a shorter message', 'The message hook rejected “Fix”', 'This project requires a ticket ID. No commit was created and the reviewed heading hunk remains staged.', 'Retry with RID-42: Fix Trail title', 'The index still matches, the hook accepts the new subject and the local commit contains only the heading fix.']
    ]
  },
  D10: {
    q: 'How do I update my branch safely when a rebase might conflict?',
    tip: 'Preview branch history, resolve or abort a paused operation and check what protects an old worktree.',
    how: 'Open the branch switcher → Graph, fetch and compare the source and destination before switching, merging, cherry-picking or rebasing. Review which commits would be rewritten, especially on a shared branch. If the operation pauses, inspect both sides and either resolve and continue or abort. Check worktree ownership, locks, open terminals and unpushed commits separately before cleanup.',
    demo: 'feat/trail-hero · Update against main',
    rows: [['Graph', '2 local commits · 3 behind main'], ['Overlap', 'Both branches changed src/hero.css'], ['Old worktree', 'trail-v1 · locked · 1 unpushed commit']],
    actions: [
      ['Rebase onto main', 'Rebase paused at the heading fix', 'Replaying the first local commit conflicts with the new type scale. Continuing would rewrite both local commit IDs; the conflict view shows the original heading beside main’s rule.', 'Abort rebase', 'The branch returns to its two original commits. The conflict is cleared, main is unchanged and no rewritten history was published.'],
      ['Merge main instead', 'Choose a heading rule to continue', 'The merge keeps both branches’ history. The resolution preview combines main’s type scale with the Trail mobile limit of 44px.', 'Accept preview and continue', 'A local merge commit records the combined rule. Both original commit IDs remain in the graph; no remote branch changed.'],
      ['Inspect trail-v1 cleanup', 'Removal blocked by a live owner', 'A studio terminal still owns the locked worktree, and its last commit exists only there. Updating feat/trail-hero won’t release that lock.', 'Show recovery options', 'Leave the tree in place. Its owner can archive the work, verify a restore and close the terminal before reviewing removal again.']
    ]
  },
  D11: {
    q: 'Did my review publish before I lost connection, and which checks still matter?',
    tip: 'Reconcile a lost publish receipt before retrying and watch only fresh review or CI evidence for the current head.',
    how: 'In Changes → Publish, confirm the remote, head, target and order of any dependent reviews. Inspect each step’s receipt after a disconnect and look up the existing review before retrying a missing step. Watch the current head for new comments or checks; repeated reports and results from older commits don’t need another wake-up. Use queue or merge only when the host offers it and its requirements are met.',
    demo: 'Ridgeline · Trail review lost its reply',
    rows: [['Stack', 'Trail hero → type scale #81 → main'], ['Push receipt', 'origin/feat/trail-hero · 8df210'], ['Review creation', 'Connection lost before confirmation']],
    actions: [
      ['Find the hosted review', 'Review #84 already exists', 'The host confirms the same branch, base and head. Only the local receipt is missing; sending Create again could open a duplicate.', 'Reconnect to #84', 'The existing discussion and stack link are restored. The push and creation steps are recorded without submitting either again.'],
      ['Check CI at 8df210', 'One current failure, not three', 'The host lists two notifications for the same narrow-screen failure and a passing run for the previous head. Only the current failure counts.', 'Watch for new evidence', 'A repeat of the same failure stays quiet. When the rebased head b5d812 passes, the watcher reports that result once and keeps the earlier failure in history.']
    ]
  },
  D12: {
    q: 'Can I pick up a tracker issue without accidentally replying on the public ticket?',
    tip: 'Turn an issue into a linked task and check the destination and account permissions before replying.',
    how: 'In Project → Issues, connect the tracker account and filter the board to find the ticket. Open a task from its ID and review the proposed branch name and any link back to the tracker. Choose a local discussion or the original issue as the destination before sending. Assignment, replies and status changes require separate write access; unsupported transitions aren’t offered.',
    demo: 'Ridgeline · Pick up RID-42',
    rows: [['Linear issue', 'RID-42 · Trail heading clips on mobile'], ['Account', 'Studio guest · read only'], ['Draft reply', 'Reproduced at 390px on the Trail page.']],
    actions: [
      ['Start linked task', 'A local task can reference RID-42', 'Trail page redesign will keep the issue URL and suggest rid-42/trail-hero. The guest account can’t assign the issue or add a backlink.', 'Create task with proposed branch', 'The task opens with a return link to RID-42. The issue stays unassigned and its board status is unchanged.'],
      ['Reply inside Gentrix', 'Only the task discussion is selected', 'The draft will go to the Trail task, not to Linear or its subscribers. The issue ID remains visible as context.', 'Send to task discussion', 'The reproduction note appears in the task. No comment or status change was sent to Linear.'],
      ['Check tracker reply access', 'This account can read but not comment', 'The ticket is visible, but posting and moving it to In Progress are unavailable. The draft has not left Gentrix.', 'Keep draft and open RID-42', 'The original ticket opens for review. Your unsent text is preserved until you choose an authorized account or a local destination.']
    ]
  },
  K06: {
    q: 'How do I bring a Bay draft back to my project without overwriting newer work?',
    tip: 'Choose Draft or Live separately from isolation, then check the transfer direction and exact versions before approving.',
    how: 'In the planned Terminal → Bay setup, choose Draft for a persistent copy or Live to edit originals, then select a supported barrier separately. If a barrier is unavailable, choose a capable host; a stopped-only batch action is not a live terminal. Checkpoint the draft and compare it in Changes → Apply: Apply sends changes out to the host, while Absorb brings host changes in. If either version changes, refresh the comparison and approve the new plan; check Bay’s receipt before repeating an interrupted transfer.',
    demo: 'Beacon · Compare Bay Draft with lab originals',
    rows: [['Mode / barrier', 'Draft · Container · lab'], ['Saved plan', 'Draft 12 → host 31 · retention.yml'], ['Current host', '32 · retention changed from 14 to 21 days']],
    actions: [
      ['Apply saved plan', 'Host 31 is no longer current', 'Bay refuses the old transfer. Draft 12 sets retention to 30 days, but someone changed the original to 21 days after the preview.', 'Compare against host 32', 'The updated plan shows 21 → 30 days on the host. Nothing has been written; review that replacement before approving a new Apply.'],
      ['Absorb host changes', 'Both sides changed the same setting', 'The direction is lab → Draft. Bay checkpoints Draft 12 before resolving the conflict between the host’s 21 days and the draft’s 30.', 'Keep 21 days in Draft', 'Draft 13 now matches the host setting. The lab original was never edited; restore the Draft 12 checkpoint to recover the 30-day version.'],
      ['Try a microVM trial', 'The lab host lacks the requested barrier', 'Bay cannot start the trial here. It won’t silently substitute the current container, a plain process or a local shell.', 'Keep the existing Draft', 'The trial is canceled. Draft 12 stays under its original container barrier, and neither the host files nor the saved transfer plan changed.']
    ]
  }
});
