use super::*;

// The capability registry drives both negotiation and live help. A method
// can still require a separate view, writer/size lease or user review.
macro_rules! methods {
    ($($name:literal => ($usage:literal, $effect:literal, $result:literal, $storage:literal)),+ $(,)?) => {
        pub const METHODS: &[&str] = &[$($name),+];
        fn describe(name: &str, fault: Option<StorageFault>) -> Method {
            let (usage, effect, result, durable) = match name {
                $($name => ($usage, $effect, $result, $storage)),+,
                _ => unreachable!("only negotiated capabilities are described"),
            };
            Method { capability: name.into(), usage: usage.into(), effect: effect.into(),
                     result: result.into(), blocked: durable && fault.is_some() }
        }
    };
}

methods! {
    "describe" => ("describe [--examples [task:ID --target JSON | space:ID]] [--instance BOOT KEEPER]", "Read negotiated capabilities; grants are separate", "Description", false),
    "gents.runtime" => ("gents runtime [--instance BOOT KEEPER]", "Check local Gents rc8 runtime identity, readiness and runnable agent count. No session list, pairing or model request", "GentsRuntime or GentsUnavailable", false),
    "gents.read" => ("gents list | gents show SCOPE_JSON [--instance BOOT KEEPER]", "Ask the configured local rc8 CLI for existing session metadata. No launch, send or approval. Availability requires an explicit read", "Gents or GentsUnavailable", false),
    "gents.link" => ("gents link-review|linked task:ID --target JSON | gents link REVIEW (all require --instance BOOT KEEPER)", "Review one physical request key on stdin, bind the reviewed request on stdin once, or inspect a task’s private history reference. No content, launch, delivery or approval", "Review, GentsLinked, or GentsUnavailable", true),
    "gents.link_check" => ("gents link-check task:ID --target JSON --instance BOOT KEEPER", "Check the recorded physical request with Gents. No message, reply, launch, delivery or approval", "GentsProgress or GentsUnavailable", true),
    "gents.origin" => ("gents origin --instance BOOT KEEPER", "Verify one open Inbox route on stdin, its physical request and all saved task references. No content, selection or delivery", "GentsOrigin or GentsUnavailable", true),
    "gents.requests" => ("gents requests SCOPE_JSON [--limit 1..64] [--instance BOOT KEEPER]", "Check exact native scope and inspect recent physical request metadata. No content, approvals or queue changes", "GentsHistory or GentsUnavailable", false),
    "gents.updates" => ("gents updates SCOPE_JSON [--limit 1..64] [--instance BOOT KEEPER]", "Inspect physical requests with document IDs and completion timestamps. No private content, read marks or question changes", "GentsHistory with update evidence or GentsUnavailable", false),
    "gents.inbox" => ("gents inbox [--instance BOOT KEEPER]", "List up to 64 open agent questions across local Gents sessions, oldest first. Metadata only; does not answer or acknowledge", "GentsInbox or GentsUnavailable", false),
    "gents.questions" => ("gents questions SCOPE_JSON [--instance BOOT KEEPER]", "List up to 64 open agent questions in this session. No private question text, acknowledgements or plugin approvals", "GentsQuestions or GentsUnavailable", false),
    "gents.question" => ("gents question SCOPE_JSON DOCUMENT_ID UPDATED_AT [--instance BOOT KEEPER]", "Read one private question and its options at the listed revision. No answer, dismissal or grant", "GentsQuestion or GentsUnavailable", false),
    "gents.question_state" => ("gents question-state [--instance BOOT KEEPER]", "Read issuer resolution for scope, item and sourceHash on stdin. No answer text, submission or dismissal", "GentsQuestionState or GentsUnavailable", false),
    "gents.queue" => ("gents queue SCOPE_JSON [--instance BOOT KEEPER]", "Read up to 64 pending user messages in issuer order. Return physical IDs and compatible groups, never message text or an edit grant", "GentsQueue or GentsUnavailable", false),
    "gents.reorder" => ("gents queue-review QUEUE_JSON SOURCE_DOC DEST_DOC | gents queue-move REQUEST_JSON REVIEW (both require --instance BOOT KEEPER)", "Opt-in: replace a compatible range with signed messages in the reviewed order. An unknown result is not permission to retry", "Review or GentsReordered; inspect the operation ID", true),
    "gents.message" => ("gents message SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER] | gents search-linked [--space ID] [--state STATE] [--layout REV] --instance BOOT KEEPER | gents linked-prompt task:ID --target JSON --instance BOOT KEEPER", "Read private input for one exact physical request, up to 32 KiB. Linked search also requires gents.link and reads each distinct saved prompt once. Literal or match pin on stdin; no delivery or read mark", "Private input, linked match positions or unavailable evidence", false),
    "gents.reply" => ("gents reply SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]", "Observe canonical output for one exact request. Only selected terminal assistant text, up to 32 KiB; never live text, reasoning or tool records", "GentsReply or GentsUnavailable", false),
    "gents.usage" => ("gents usage SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]", "Observe model, token counters and reported limits for up to 64 calls on one request. No prompts, price or payer inference", "GentsUsage or GentsUnavailable", false),
    "gents.tools" => ("gents tools SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]", "Read up to 64 tool records for one request. No arguments, outputs, commands or approval actions", "GentsTools or GentsUnavailable", false),
    "run.open" => ("open [--operation ID] [--grid COLSxROWS] [-- /program args...]", "Launch a new tab at 80x24 by default; no implicit focus or undo", "Opened; opened event", true),
    "run.managed" => ("managed HIGH_MIB MAX_MIB SWAP_MIB [--operation ID] [--space ID] [--purpose TEXT] [--cwd PATH] -- /program args...", "Launch one program under an independent terminal owner with a verified workload budget. User systemd is required; never falls back to ordinary open", "Opened and opened event; inspect placement with memory. Unavailable owners are not proof of exit", true),
    "terminal.cell_pixels" => ("open | split | project-open [--grid COLSxROWS] [--cell-pixels WIDTHxHEIGHT]", "Set cell pixels before exec; unknown by default. Requires the launch method, grants no resize control", "PTY and terminal reports use the same metrics", true),
    "space.initialize" => ("desk", "Launch once on a pristine host desk", "Opened or Unchanged", true),
    "project.inspect" => ("projects [--branches] | project-review PATH | project-discover PATH [--review NAME PIN] | project-import FILE [--review ROW PIN [--locate DIRECTORY]] | search-branches [--branch TEXT] [--space ID] [--layout REV]", "Inspect roots, workspace folder lists, direct child checkout markers or local HEAD hints. No setup or Git commands", "Projects, folder candidates, project review or branch observations", true),
    "project.adopt" => ("project-add PATH REVIEW [--operation ID]", "Save this exact local root without launching", "Adopted", true),
    "project.relocate" => ("project-repair review PROJECT PATH | project-repair apply REVIEW (both require --instance BOOT KEEPER; pass request JSON on stdin to apply)", "Change the shared catalog path for the same moved directory. No file, process, grant or layout changes", "Review or ProjectRelocated; inspect the operation ID", true),
    "files.create" => ("files-create-review PROJECT | files-create PROJECT OPERATION REVIEW (both require --instance BOOT KEEPER and draft JSON on stdin)", "Review and create one private UTF-8 file in an existing project folder. No overwrite or automatic retry", "Review or FileCreated; inspect the operation ID", true),
    "project.open" => ("project-open PROJECT SPACE [--operation ID]", "Open a shell at the verified project root", "Opened; opened event", true),
    "space.list" => ("spaces [--explain SPACE [--layout REV]] | move-review TAB REV DEST (both accept --instance BOOT KEEPER)", "Inspect spaces and membership. With --explain, count tabs in one space without listing names or members", "Named spaces and placement or scoped tab counts", false),
    "space.create" => ("space-new [--operation ID] NAME | space-plan | space-new --review TOKEN [--remember] NAME (all accept --instance BOOT KEEPER)", "Create an empty space, preview startup preferences, or apply that review to a fresh creation", "CreatedSpace; optional shell requires space.open", true),
    "space.open" => ("open [--operation ID] --space ID [-- /program args...]", "Launch a new tab in an exact local space", "Opened; opened event", true),
    "tab.move" => ("move TAB REV SOURCE DEST LAYOUT_REV [--operation ID] [--instance BOOT KEEPER]", "Reparent the reviewed tab on this keeper without moving its processes", "Changed; moved event", true),
    "tab.move_many" => ("move-tabs-review DEST TAB REV TAB REV ... [--instance BOOT KEEPER] | move-tabs BOOT KEEPER SOURCE DEST LAYOUT_REV [--operation ID] TAB REV TAB REV ...", "Move 2–128 reviewed tabs from one space together, or none. No process or grant changes", "MovedTabs; one moved event per tab with the same operation", true),
    "tab.park_many" => ("park-tabs-review TAB REV TAB REV ... [--instance BOOT KEEPER] | park-tabs BOOT KEEPER SOURCE LAYOUT_REV DURATION [--operation ID] TAB REV TAB REV ...", "Park 2–128 whole tabs together or none. Recover each tab separately", "ParkedTabs; one changed event per tab with the same hold", true),
    "pane.arrange" => ("arrange TAB REV [--operation ID] rotate | swap A B | place PANE SIDE ANCHOR", "Rearrange existing panes within one live tab; no launch, input or size change", "Changed; rearranged event", true),
    "pane.arrange_history" => ("arrange-review TAB REV undo|redo | arrange TAB REV [--operation ID] undo|redo SOURCE [--instance BOOT KEEPER]", "Review or restore a shared layout (requires pane.arrange). Up to 16 live arrangements per tab; no job or grant change", "ArrangementReview or Changed; rearranged event", true),
    "pane.transfer" => ("move-pane-review SOURCE_TAB SOURCE_REV PANE new | move-pane-review SOURCE_TAB SOURCE_REV PANE beside DEST_TAB DEST_REV ANCHOR SIDE | move-pane BOOT KEEPER LAYOUT_REV SOURCE_TAB SOURCE_REV PANE keep|retire new NEW_TAB --operation ID | move-pane BOOT KEEPER LAYOUT_REV SOURCE_TAB SOURCE_REV PANE keep|retire beside DEST_TAB DEST_REV ANCHOR SIDE --operation ID", "Move a live pane within its space and project, without changing its job or grants. Retire an empty source only when joining another tab. SIDE is left, right, above or below", "TransferredPane; one transferred event per tab with the same operation", true),
    "pane.split" => ("split PANE left|right|above|below REV [-- /program args...]", "Launch beside an exact anchor at the tab revision", "Opened; opened event", true),
    "tab.inspect" => ("tabs | parked | park-review TAB REV | address --explain task:PREFIX (all accept --instance BOOT KEEPER)", "Read live layout and holds; park-review also observes jobs and paste status", "Tabs", false),
    "tab.edit" => ("park TAB REV [--operation ID] [DURATION] | recover TAB REV [--operation ID] HOLD (both accept --instance BOOT KEEPER)", "Hold or recover the entire tab; input and size stay separate", "Changed; changed event", true),
    "tab.end" => ("end TAB REV HOLD", "Interactive review; irreversible leader SIGTERM requests", "Changed with per-member results, not proof of exit", true),
    "run.stop" => ("stop TAB REV PANE", "Interactive review; request SIGTERM only for one verified live leader. The pane stays open", "Changed with one stop result, not proof of exit", true),
    "run.emergency" => ("emergency-stop TAB REV PANE | emergency-stop temporary:PANE | emergency-inspect KEEPER PANE REVIEW", "Explicit interactive SIGTERM request independent of storage. No layout or hold change", "Volatile latest emergency receipt for this job, not proof of exit", false),
    "pane.close" => ("close-pane TAB REV PANE", "Irreversible interactive review of one finished split after exit and EOF. No signal", "Changed with closed pane; closed event", true),
    "layout.saved" => ("saved [--instance BOOT KEEPER]", "Read dated layout evidence without relaunch. The saved keeper may differ from the live one", "Saved", true),
    "layout.find_task" => ("recovery-find task:ID --instance BOOT KEEPER", "Locate one exact task in interrupted and earlier layouts. Installed client only. No label matching, launch or reconciliation", "Unique generation and original target, or refusal", true),
    "layout.earlier" => ("tabs | recovery-history SERIAL BOOT KEEPER --instance BOOT KEEPER | recovery-evidence task:ID SERIAL --earlier [--file PROJECT_ID] --target JSON --instance BOOT KEEPER", "List dated earlier layouts or inspect one exact displaced keeper. Installed client only. Never launch or reconcile", "Earlier layouts, saved layout or interrupted evidence", true),
    "layout.folder" => ("recovery-folder review|show|check task:ID --target JSON | recovery-folder save REVIEW (all require --instance BOOT KEEPER)", "Review and save the exact leader folder, inspect its private identity, or explicitly compare the machine, filesystem and Git checkout. No directory creation, project adoption, launch or retry", "Review, SavedFolder or location check", true),
    "layout.interrupted" => ("recovery-evidence task:ID SERIAL [--file PROJECT_ID] --target JSON --instance BOOT KEEPER", "Read one interrupted task’s placement and local launch receipt. Project checks use project.inspect; --file reads one explicitly named file locally (JSON on stdin). No reconciliation or launch", "Interrupted evidence; missing receipt is unknown, not permission to retry", true),
    "layout.later" => ("saved | recovery-evidence task:ID SERIAL --target JSON --instance BOOT KEEPER", "Compare a cold checkpoint with later published end, removal and signal receipts without changing saved placement", "Later decisions are not a live inventory or permission to restart", true),
    "layout.exits" => ("saved | recovery-evidence task:ID SERIAL --target JSON --instance BOOT KEEPER", "Compare leader exits and terminal drain observed for exact published openings with the saved layout", "Missing evidence means unknown. A signal is not evidence of who sent it", true),
    "layout.losses" => ("saved | recovery-evidence task:ID SERIAL --target JSON --instance BOOT KEEPER", "Identify a lost managed terminal owner in the interrupted checkpoint, separately from the leader result", "A lost connection does not establish child exit or permission to restart", true),
    "layout.references" => ("recovery-evidence task:ID SERIAL --target JSON --instance BOOT KEEPER", "Check for a saved Gents request and recovery folder on the selected interrupted task. Requires layout.interrupted and an installed review client", "Reference status only. No native IDs, folder contents, availability check or resume", true),
    "storage.status" => ("storage [--instance BOOT KEEPER] | health [--redacted] [--instance BOOT KEEPER]", "Read the last known storage fault; health compares saved and live layout observations without starting services", "Storage or health report; redacted excludes identifiers, time and content", false),
    "storage.stage" => ("storage --explain [--instance BOOT KEEPER] | health [--redacted] [--instance BOOT KEEPER]", "Show where this node first blocked durable work. A deadline does not establish the outcome of a request", "Optional storage stage; no paths or error text. Requires storage.status", false),
    "storage.footprint" => ("footprint [--instance BOOT KEEPER]", "Measure private catalog and layout files without reading contents or starting services", "File counts, logical and allocated bytes; not a quota, backup or freshness check", true),
    "storage.capacity" => ("footprint --capacity [--instance BOOT KEEPER]", "Check the filesystems hosting the verified catalog and layout directories without scanning files or testing writes", "Available bytes and inodes when reported, read-only mount flag. May share space; not a quota or a write guarantee", false),
    "storage.temporary" => ("temporary | temporary-open BOOT KEEPER FAULT OPERATION NAME", "List keeper-only sessions or explicitly start a named /bin/sh during the exact storage fault. No durable receipt or automatic replay", "Temporaries or Opened; temporary:PANE addresses a live terminal", false),
    "journal.status" => ("journal [--instance BOOT KEEPER]", "Inspect shared operation capacity and protected recovery reserves", "Journal", true),
    "operation.pending" => ("pending", "Read unreceipted reservations in order without reconciling, dispatching or retrying", "Pending with original instance and sameKeeper flag", true),
    "run.inspect" => ("list | inspect OPERATION", "Read live jobs or reconcile a receipt; inspect needs storage", "Inventory or original outcome", false),
    "task.resolve" => ("address PANE|task:ID|label:TEXT [--target JSON] [--instance BOOT KEEPER]", "Resolve an exact identity without a grant. Duplicate labels are ambiguous", "Located", false),
    "task.search" => ("search [QUERY|task:PREFIX|label:TEXT|name:TEXT] | address --explain label:TEXT [--instance BOOT KEEPER]", "Preview live locations. Exact purposes count removed panes; address --explain lists their IDs without attaching", "Destinations", false),
    "run.processes" => ("jobs PANE [--target JSON]", "Observe process ancestry without argv or environment", "Processes with completeness flag", false),
    "run.resources" => ("jobs PANE --resources [--target JSON] | resources [--instance BOOT KEEPER]", "Sample Linux process ancestry, cumulative CPU ticks and approximate RSS without attaching. Comparing tasks requires tab.inspect; retention is separate", "Process details or per-task samples with units, intervals and coverage", false),
    "run.memory" => ("memory [PANE [--target JSON]] [--instance BOOT KEEPER]", "Sample Linux host and keeper or task leader memory without attaching or changing policy", "Headroom, pressure stalls and visible cgroup v2 controls; not proof of isolation or cause of exit", false),
    "run.pressure" => ("pressure [PANE [--target JSON]] [--instance BOOT KEEPER]", "Read the shared Linux memory monitor without polling the terminal or starting a job", "Sustained host and group episodes, recovery and signal coverage; no policy changes", false),
    "pressure.follow" => ("pressure --alerts [--after REV] --instance BOOT KEEPER", "Read current memory warnings or wait for the next change on an unattached stream. Requires run.pressure", "One current set by host and group, not a history of earlier warnings", false),
    "build.gate" => ("build-gate [defer|allow REV] --instance BOOT KEEPER", "Inspect or change admission for new gentrix builds on this keeper. Changes require the installed client", "Volatile revision and deferred state. No process is stopped, queued or resumed", false),
    "build.track" => ("build HIGH_MIB MAX_MIB SWAP_MIB -- /absolute/program [ARGS...]", "Admit one installed verifier in a separate user scope before program exec. Requires an open task, run.memory and build.gate", "Linked build charges in memory samples until the scope empties; no stop grant or command history", false),
    "build.pressure" => ("pressure [PANE] | pressure --alerts --instance BOOT KEEPER", "Include separately admitted build groups in pressure observations. Requires run.pressure", "Build origins and sampled pressure, not permission to stop the initiating task", false),
    "pane.retention" => ("retention PANE [--target JSON]", "Read scrollback counts, gaps and viewport cache use without reading text or renewing the cache", "Retention for one keeper frame; encoded bytes are not total memory", false),
    "viewport.release" => ("release-cache PANE CACHED_FRAME EVICTIONS --target JSON", "Drop only the encoded viewport sampled by retention. May require a full repaint. No stop, history loss or grant change", "CacheReleased: bytes removed from the keeper cache, not RSS. Stale after expiry, replacement or release", false),
    "viewport.cache" => ("cache [--instance BOOT KEEPER]", "Observe the shared encoded viewport budget without reading or refreshing any terminal", "ViewportCache: encoded row and image bytes, capacity, idle timeout and cache bypasses; not RSS", false),
    "view.attach" => ("attach PANE [--read-only]", "Join or detach a view; detach never ends the job", "Attached or Accepted", false),
    "terminal.input" => ("send PANE", "Acquire a writer and send exact stdin once; no undo", "Written prefix in bytes", false),
    "terminal.key" => ("input kind=key: action:u8 modifiers:u8 code:u16be text:utf8", "Encode one writer gesture in the program's current mode; requires terminal.input", "Keyed: bytes written and whether to send release", false),
    "terminal.mouse" => ("input kind=mouse: epoch:u64be action:u8 button:u8 modifiers:u8 col:u16be row:u16be x:u8 y:u8", "Report on the active viewport mouse route; requires terminal.input", "Written: encoded byte count, zero if ignored", false),
    "terminal.paste" => ("paste PANE [--bracketed] | paste-status PANE [--target JSON] | ack-paste PANE GENERATION [--target JSON]", "Insert validated text or acknowledge one interrupted writer generation; never replays", "Staged, Written, PasteStopped, PasteState or Accepted", false),
    "terminal.maintain" => ("terminal PANE clear|purge|reset", "Review a shared view clear, history purge or full emulator reset; requires terminal.input and the exact frame. No PTY input or signal", "Status at the new frame; never retry an unknown result", false),
    "terminal.clear_prompt" => ("terminal PANE clear-above", "Erase only visible rows above an OSC 133 prompt; requires terminal.input and the exact primary frame", "Status or refusal if no safe boundary; no PTY input", false),
    "terminal.resize" => ("resize PANE COLS ROWS", "Acquire size independently of input; change PTY geometry", "Status; program event on change", false),
    "pane.capture" => ("capture PANE | evidence task:ID [--target JSON]", "Read a visible text cut without taking control; evidence reports same-frame exit and retention when available", "Snapshot", false),
    "pane.marked" => ("capture PANE --command|--output | search-output --command | command-at PANE FRAME --target JSON --instance BOOT KEEPER", "Read the last completed OSC 133 command or output from retained display cells. Command search uses stdin and returns positions only", "Marked range at one frame, Missing, Gap, Unsupported or Exhausted; never a partial range", false),
    "pane.link" => ("link PANE FRAME ROW COLUMN [--target JSON]", "Inspect an untrusted OSC 8 destination at one held cell. Negative rows address history. Never opens the link", "Private URI at that exact frame, Missing, Gap, Invalid, Unsupported or Exhausted", false),
    "viewport.v1" => ("viewport {target, after}", "Read styled damage from a frame or request a full cut", "Viewport plus binary rows or Unchanged", false),
    "viewport.follow" => ("follow {target, after}", "Wait on an unattached stream for a committed frame or final exit; disconnect to cancel. Requires viewport.v1", "Viewport plus binary rows or Gap", false),
    "viewport.cells" => ("viewport | history", "Include sparse terminal column and UTF-16 spans in negotiated rows", "Cluster boundaries; requires viewport.v1 or pane.history", false),
    "viewport.title" => ("viewport", "Include a bounded, untrusted program title on live viewport cuts only", "Optional plain text; requires viewport.v1; never an address", false),
    "viewport.echo" => ("viewport", "Report observed canonical PTY echo for cursor decoration", "Live cut only; requires viewport.v1; not a grant or a guarantee about future input", false),
    "viewport.images" => ("viewport", "Include active inline Kitty RGB or RGBA placements, not files or shared memory; requires viewport.v1", "Binary raster sources after rows, reuse at exact base, or explicit omission; absence clears the layer", false),
    "pane.history" => ("history PANE [FRAME START COUNT] [--target JSON]", "Read retained rows pinned to one frame", "History or Gap", false),
    "pane.styled" => ("Capture output → Styled HTML", "Request resolved cell styles with pane.history or pane.marked at a held frame", "UTF-16 paints or explicitly unstyled rows when over budget", false),
    "program.wait" => ("wait [--observe] PANE SECONDS [--target JSON] [--instance BOOT KEEPER] | controls PANE [--target JSON]", "Wait for exit and output drain, or sample input and size grants without attaching", "Status, observation or control snapshot; paste evidence requires terminal.paste", false),
    "program.exit" => ("wait [--observe] PANE SECONDS --exit [--target JSON] [--instance BOOT KEEPER]", "Wait for leader exit only; output may remain open", "Status or observation; offline is not an exit", false),
    "program.reports" => ("reports PANE [--target JSON]", "Read private, unverified OSC 7501 records for this terminal. No approval, input or acknowledgment", "ProgramReports with leader exit and EOF; empty means unknown", false),
    "program.blocked" => ("search-blocked SPACE [--layout REV] [--instance BOOT KEEPER]", "List tasks here and those reporting blocked elsewhere. Read counts, age and loss outside the chosen space; no report text or acknowledgment", "Unverified OSC 7501 claims with scan coverage; absence is unknown", false),
    "output.wait" => ("output-cursor PANE [--target JSON] | wait-output [--observe] PANE SECONDS (--after CURSOR | (--screen TEXT | --recent ROWS TEXT | --stdin --screen | --stdin --recent ROWS) [--physical] [--line]) [--target JSON] (both accept --instance BOOT KEEPER)", "Observe PTY byte or frame progress without attaching; text uses viewport.v1 and recent rows also require pane.history", "With --observe: match, deadline or EOF; Gap and owner loss remain errors. Not a readiness report", false),
    "events.subscribe" => ("events [--tab TAB] | events --after CURSOR [--wait MS] [--explain] | wait-close [--observe] TAB SECONDS | wait-close [--observe] --pane PANE|task:ID SECONDS [--target JSON] (needs pane.close; all accept --instance BOOT KEEPER)", "Observe layout and program changes without attaching; retirement by transfer is not End", "Observation or Events; Gap requires a new snapshot", false),
    "events.follow" => ("events --after CURSOR --wait-change [--explain] [--instance BOOT KEEPER]", "Wait for one nonempty page on an unattached stream; disconnect to cancel. Requires events.subscribe", "Events; Gap requires a new snapshot", false),
    "events.review_due" => ("events --after CURSOR [--wait MS] [--explain] [--instance BOOT KEEPER]", "Observe a parked tab reaching its review deadline. Requires events.subscribe", "ReviewDue; inspect current holds separately. No signal or grant", false),
    "run.interruptions" => ("tabs | events [--tab TAB]", "Include unavailable PTY owners and their last program observations. Requires tab.inspect or events.subscribe", "Boot-clock contact and loss observations, not exit or cause", false),
    "run.oom" => ("events --explain | saved | recovery-evidence task:ID SERIAL --target JSON --instance BOOT KEEPER", "Report direct OOM evidence from the original managed scope, separately for the workload and terminal owner", "A scope event is not a proof of which process was killed. No inference from signal or memory usage", false),
    "run.oomd" => ("events --after CURSOR --explain | saved", "Include systemd-oomd scope reports and reasons with run.oom when received during the original invocation", "A targeted scope, not a verified victim. Missing evidence means unknown", false),
    "operation.finish" => ("finish-review OPERATION [--cwd PATH] | finish OPERATION REVIEW [--cwd PATH]", "Check keeper and catalog for absence, then explicitly complete the original reviewed shell allocation only. Requires its launch method", "Unreserved or Opened; never a new operation", true),
    "shell.first_slot" => ("recovery-review task:ID SERIAL --target JSON --instance BOOT KEEPER", "Only one reviewed allocation may claim an empty desk while the first launch is in flight. Requires operation.finish and the launch method", "Review or refusal; never a grant", true),
    "shell.directory" => ("desk [--remember] --cwd PATH | directory-review SPACE FOLDER | allocate BOOT KEEPER SPACE LAYOUT_REV FOLDER --review TOKEN", "Pin a host folder (--cwd PATH or --from task:ID --target JSON) without adopting it. Requires operation.finish and the launch method", "Opened or directory review", true),
    "shell.split_directory" => ("directory-review SPACE PANE SIDE TAB_REV FOLDER | allocate BOOT KEEPER SPACE LAYOUT_REV PANE SIDE TAB_REV FOLDER --review TOKEN", "Split an unbound tab in a chosen folder or the anchor’s working directory. Requires operation.finish, shell.directory and pane.split", "Opened or directory review with placement", true),
    "shell.managed" => ("directory-review SPACE --managed HIGH_MIB MAX_MIB SWAP_MIB [PANE SIDE TAB_REV] FOLDER | allocate BOOT KEEPER SPACE LAYOUT_REV --managed HIGH_MIB MAX_MIB SWAP_MIB [PANE SIDE TAB_REV] FOLDER --review TOKEN", "Pin the workload limits of a new Host shell in a reviewed directory. Requires run.managed, operation.finish and the corresponding directory launch capabilities", "Budget in bytes and review, or Opened. Never falls back to an uncapped shell", true),
    "operation.cancel" => ("cancel OPERATION", "Cancel a reservation only before dispatch", "Accepted or Conflict", true),
}

impl Channel {
    pub fn description(
        &self,
        instance: Instance,
        fault: Option<StorageFault>,
    ) -> io::Result<Outcome> {
        let interactive =
            |s: &str| matches!(s, "tab.end" | "run.stop" | "pane.close" | "run.emergency");
        let review = self.methods.iter().any(|s| interactive(s)) && self.review_client()?;
        let methods = self
            .methods
            .iter()
            .filter(|s| review || !interactive(s))
            .map(|s| describe(s, fault))
            .collect();
        Ok(Outcome::Description(Box::new(Description {
            version: VERSION,
            instance,
            limits: self.limits,
            storage_fault: fault,
            methods,
        })))
    }
}
