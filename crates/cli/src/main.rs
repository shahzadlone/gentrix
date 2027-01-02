mod archive;
mod arrange;
mod attention;
mod build;
mod capture;
mod cells;
mod checkout;
mod completed;
mod completions;
mod config;
mod create_file;
mod describe;
mod events;
mod files;
mod focus;
mod folder;
mod folder_creation;
mod gents;
mod gents_link;
mod gents_move;
mod guide;
mod health;
mod import_json;
mod keys;
mod map;
mod omp;
mod output;
mod placements;
mod private;
mod private_copy;
mod program_tab;
mod program_wait;
mod programs;
mod project_file;
mod projects;
mod protection;
mod recovery;
mod recovery_folder;
mod reminders;
mod reporter;
mod resources;
mod scratch;
mod screen;
mod search;
mod spaces;
mod tabs;
mod terminal;
mod transfer;
mod window_share;
use gentrix_client::Client;
use gentrix_protocol::*;
use std::{
    env,
    io::{self, Read, Write},
    time::{Duration, Instant},
};

const USAGE: &str = "Gentrix · local runtime\n\
  gentrix help\n\
  gentrix omp scan | omp read  (local v3 JSONL history only, exact path or page request on stdin; no OMP startup)\n\
  gentrix omp references  (private local task and branch index only; keyring may prompt)\n\
  gentrix omp read-prefix  (saved branch only, ignoring one incomplete final record; scope and revision on stdin)\n\
  gentrix omp linked | omp check | omp unlink-review | omp unlink REVIEW  (exact private reference on stdin; keyring may prompt)\n\
  gentrix omp link-review --instance BOOT KEEPER | omp link REVIEW --instance BOOT KEEPER  (exact task, source and branch on stdin)\n\
  gentrix programs [--stdin]  (offline; local executable checks only, or one JSON command on stdin)\n\
  gentrix programs presets | programs preset REV ID  (local encrypted names or one program and its arguments; keyring may prompt)\n\
  gentrix programs preset-review REV [ID] | programs preset-save REV REVIEW [ID]  (private JSON on stdin; initial REV is none)\n\
  gentrix programs preset-remove-review REV ID | programs preset-remove REV ID REVIEW\n\
  gentrix completions bash|zsh|fish  (temporary script on stdout; no profile changes)\n\
  gentrix completions bash|zsh|fish review DIRECTORY | completions bash|zsh|fish install DIRECTORY REVIEW\n\
  gentrix config [--file PATH] init|show|desktop|check [--strict] [SOURCE]|explain KEY|export --exact\n\
  gentrix config [--file PATH] backup review DIRECTORY | backup save DIRECTORY REVIEW  (exact disk bytes, even if rejected)\n\
  gentrix config export draft  (TOML on stdin) | export bindings  (JSON: source draft, incoming profile to update)\n\
  gentrix config export review DIRECTORY | config export save DIRECTORY REVIEW  (reviewed TOML on stdin)\n\
  gentrix config [--file PATH] plan SOURCE|apply SOURCE PLAN|plan --previous|rollback PLAN\n\
  gentrix config [--file PATH] plan --editor -  (stdin draft; JSON location on validation failure)\n\
  gentrix config [--file PATH] compare ORIGINAL DRAFT    (three-way source changes against disk)\n\
  gentrix config compare-setups LEFT.json RIGHT.json   (offline report conflicts and device checks)\n\
  gentrix config migrate request FORMAT SECTION ... | migrate check SECTION ...  (reply TOML on stdin)\n\
      FORMAT: tmux | rex | t3 | orca | herdr | gentrix | other\n\
      SECTION: bindings | appearance | workspace | bay | navigation\n\
  gentrix config import stage [GROUP ...]   (stdin JSON: source and incoming TOML; no writes)\n\
  gentrix config [--file PATH] import plan FILE GROUP ...\n\
      GROUP: appearance | auto_start | startup | environment | bay | navigation\n\
  gentrix config shortcuts read tmux|rex|t3|orca|herdr|gentrix SOURCE\n\
  gentrix config [--file PATH] shortcuts plan merge|replace ROWS.json|reset\n\
  gentrix config shortcuts stage merge|replace|reset -\n\
  gentrix config keys | config list-keys [KEY=VALUE ...]\n\
  gentrix config appearance [KEY=VALUE ...] | config tab-display [KEY=VALUE ...]\n\
  gentrix config recovery [park_seconds=N|unlimited] [bay_empty_seconds=N|unlimited]\n\
  gentrix config workspace [new_spaces=launcher|shell] [environment=Host]\n\
  gentrix config alerts [alerts=badges|grouped] [questions=on|off] [coalesce_ms=N] [quiet_hours=HH:MM-HH:MM|off]\n\
      list-keys, appearance, tab-display, recovery, workspace and alerts read a profile draft on stdin without saving it\n\
  gentrix start                    (start or verify local services)\n\
  gentrix build HIGH_MIB MAX_MIB SWAP_MIB -- /absolute/program [ARGS...]  (inside a live task; requires a verified user scope)\n\
  gentrix power [never REV|continuous REV|active REV --target JSON] --instance BOOT KEEPER  (local sleep only; does not change screen lock)\n\
  gentrix build-gate [defer|allow REV] --instance BOOT KEEPER  (new Gentrix builds only; no queue)\n\
  gentrix reconnect BOOT KEEPER    (show tabs; restart only a missing coordinator)\n\
  gentrix desk [--local-font|--workspace-ui] [--remember] [--cwd PATH]  (initialize a clean local desk or review existing work)\n\
  gentrix desk --workspace-ui --remember --announce [--cwd PATH]  (report a pending shell on stderr before dispatch)\n\
  gentrix desk [--local-font|--workspace-ui] --no-launch  (start services and show work, never request an initial shell)\n\
  gentrix tabs --workspace-ui  (includes private font family and built-in recovery shortcuts)\n\
  gentrix tabs --local-font | config desktop --local-font  (includes private font family)\n\
  gentrix guide [set none|REV quiet|split|pair|changes|question|source|search|return|shortcuts|harness|remote|bay|done]  (device only)\n\
  gentrix guide example remote|bay  (built-in sample only; no connections or saved matches)\n\
  gentrix starting-folder  (private initial choice for tab and split folder reviews)\n\
  gentrix starting-folder review REV CHOICE | starting-folder save REV CHOICE --review TOKEN\n\
      CHOICE = pane or home or fixed /absolute/directory. Use none for the first revision.\n\
  gentrix recovery-focus [save none|REV task:ID --target JSON [--track-output] [--position JSON] [--dividers JSON] | forget REV]  (device only)\n\
  gentrix recovery-focus position task:ID --target JSON  (offline; exact reading position or null)\n\
  gentrix archive review task:ID --target JSON [--cells] [--explain]  (report a limit instead of Exhausted)\n\
  gentrix archive save task:ID --target JSON [--cells]  (review on stdin; local encrypted screen and recent history)\n\
  gentrix archive status  (offline; verify saved text slots, no snapshot IDs or text; keyring may prompt)\n\
  gentrix archive list [task:ID --target JSON] | archive read|discard-review|discard ID  (offline)\n\
  gentrix archive search [task:ID --target JSON]  (offline; literal on stdin, first location per snapshot, no snippets)\n\
  gentrix archive export review|save ID DIRECTORY  (one encrypted copy; save takes review on stdin)\n\
  gentrix archive check-copy|read-copy FILE  (offline; read-copy takes review on stdin)\n\
  gentrix archive restore review|save FILE  (stdin: check-copy review, then restore review; new encrypted slot only)\n\
      save and discard require the exact review on stdin\n\
  gentrix recovery-history SERIAL ORIGINAL_BOOT ORIGINAL_KEEPER [--remember] --instance BOOT KEEPER\n\
  gentrix recovery-find task:ID|pane:ID|run:ID --instance BOOT KEEPER\n\
  gentrix recovery-evidence task:ID SERIAL [--earlier] [--file PROJECT_ID] --target JSON --instance BOOT KEEPER\n\
      --file reads JSON on stdin: path, optional sha256, optional absolute copy path (requires root)\n\
  gentrix recovery-folder review|show|check task:ID --target JSON --instance BOOT KEEPER\n\
  gentrix recovery-folder file task:ID --target JSON --operation SAVED_ID --instance BOOT KEEPER  (root, path, optional sha256 and optional copy on stdin)\n\
  gentrix recovery-folder save REVIEW --instance BOOT KEEPER  (reviewed request on stdin)\n\
  gentrix recovery-review task:ID SERIAL [--managed HIGH_MIB MAX_MIB SWAP_MIB] --target JSON --instance BOOT KEEPER\n\
  gentrix recovery-shell task:ID SERIAL OPERATION REVIEW [--managed HIGH_MIB MAX_MIB SWAP_MIB] --target JSON --instance BOOT KEEPER\n\
  gentrix spaces [--instance BOOT KEEPER]\n\
  gentrix space-new [--operation ID] NAME [--instance BOOT KEEPER]\n\
  gentrix space-rename BOOT KEEPER SPACE LAYOUT_REV [--operation ID]\n\
      New name on stdin: 1..96 UTF-8 bytes, no controls, newline or surrounding whitespace. Home is fixed.\n\
  gentrix spaces --explain SPACE [--layout REV] [--instance BOOT KEEPER]\n\
  gentrix space-plan [--startup empty|shell] [--instance BOOT KEEPER]\n\
  gentrix space-suggest --instance BOOT KEEPER  (available name only; no reservation)\n\
  gentrix space-submit REVIEW --instance BOOT KEEPER  (submit one background space; exact name on stdin, no newline)\n\
  gentrix space-drafts | space-drafts check OPERATION --instance BOOT KEEPER | space-drafts dismiss OPERATION\n\
  gentrix space-new --review TOKEN [--remember] NAME [--instance BOOT KEEPER]\n\
  gentrix space-new --announce --review TOKEN --remember NAME [--instance BOOT KEEPER]\n\
  gentrix projects [--branches|--personal|--checkouts] [--instance BOOT KEEPER]\n\
  gentrix project-checkouts preview PIN|save REVIEW --instance BOOT KEEPER  (JSON: mode and exceptions on stdin)\n\
  gentrix project-review PATH [--instance BOOT KEEPER]\n\
  gentrix project-review PATH --matches SPACE --instance BOOT KEEPER  (project, matching live panes and a separate host shell offer; no launch)\n\
  gentrix project-organize PROJECT REVISION|none [--instance BOOT KEEPER]   (JSON: root and details on stdin)\n\
  gentrix project-visibility|project-group REVISION|none [--instance BOOT KEEPER]   (JSON: changes on stdin)\n\
  gentrix project-order REVISION|none [--instance BOOT KEEPER]   (JSON: ordered roots and reset on stdin)\n\
  gentrix project-board REVISION|none [--instance BOOT KEEPER]   (JSON: saved roots and delivery columns on stdin)\n\
  gentrix project-discover PATH [--review NAME PIN] [--instance BOOT KEEPER]  (direct child checkout markers only)\n\
  gentrix project-import FILE [--review ROW PIN [--locate DIRECTORY]] [--instance BOOT KEEPER]  (local .code-workspace folders only)\n\
  gentrix project-clone review PROJECT ABSOLUTE_DEST | project-clone apply|inspect REVIEW  (--instance BOOT KEEPER required; pass request JSON on stdin to apply or inspect)\n\
  gentrix project-clone receipts | project-clone verify OPERATION ABSOLUTE_DEST [--instance BOOT KEEPER]  (offline unless checking the catalog)\n\
  gentrix project-init review PROJECT_ID BRANCH | project-init apply|inspect REVIEW  (--instance BOOT KEEPER required; pass request JSON on stdin to apply or inspect)\n\
  gentrix project-init receipts | project-init verify OPERATION ABSOLUTE_ROOT  (offline; directory identity only)\n\
  gentrix files PROJECT_ID [--instance BOOT KEEPER]  (directory request on stdin; {} for root)\n\
  gentrix files-find PROJECT_ID [--instance BOOT KEEPER]  (query and hidden on stdin; file names only)\n\
  gentrix files-check PROJECT_ID [--instance BOOT KEEPER]  (path and version on stdin; metadata only)\n\
  gentrix files-current PROJECT_ID [--instance BOOT KEEPER]  (metadata at a kept path; no content)\n\
  gentrix files-diff PROJECT_ID [--ignore-space-change] [--instance BOOT KEEPER]  (kept text and reviewed disk selection on stdin)\n\
  gentrix files-create-review PROJECT_ID --instance BOOT KEEPER  (folder, name and text on stdin)\n\
  gentrix files-create PROJECT_ID OPERATION REVIEW --instance BOOT KEEPER  (same draft on stdin)\n\
  gentrix files-create-inspect PROJECT_ID OPERATION REVIEW --instance BOOT KEEPER  (verify receipt against draft on stdin; never create)\n\
  gentrix files-read PROJECT_ID [--bytes] [--instance BOOT KEEPER]  (key on stdin; private text or complete base64 bytes up to 64 KiB)\n\
  gentrix files-read PROJECT_ID --table-source [--instance BOOT KEEPER]  (key on stdin; complete base64 UTF-8 without NUL up to 8 MiB)\n\
  gentrix files-read PROJECT_ID --photo [--instance BOOT KEEPER]  (key on stdin; oriented RGB preview from a JPEG up to 8 MiB and 16 MP)\n\
  gentrix files-read PROJECT_ID --archive [INDEX ...] [--instance BOOT KEEPER]  (key on stdin; list ZIP or tar, up to two nested archives)\n\
  gentrix files-read PROJECT_ID --archive-member INDEX [INDEX ...] [--instance BOOT KEEPER]  (key on stdin; one-based indices, base64 up to 64 KiB)\n\
  gentrix checkout PROJECT_ID [--instance BOOT KEEPER]  (read Git identity and base only)\n\
  gentrix working PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]  (unstaged and untracked paths, no file contents)\n\
  gentrix working-read PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]  (path, version on stdin; private text)\n\
  gentrix working-diff PROJECT_ID CHECKOUT_PIN [--ignore-space-change] [--instance BOOT KEEPER]  (path, version on stdin; private index to working hunks)\n\
  gentrix staged PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]  (staged paths and conflict stages only)\n\
  gentrix staged-read PROJECT_ID CHECKOUT_PIN [--instance BOOT KEEPER]  (index, path, side, oid on stdin; private text)\n\
  gentrix staged-diff PROJECT_ID CHECKOUT_PIN [--ignore-space-change] [--instance BOOT KEEPER]  (index, path, comparison on stdin; private hunks)\n\
  gentrix worktrees PROJECT_ID [--checkout PIN] [--instance BOOT KEEPER]  (Git registrations, no creation or pruning)\n\
  gentrix worktree-review PROJECT_ID PIN [--instance BOOT KEEPER]  (review one directory for adoption)\n\
  gentrix route [report|details] [--instance BOOT KEEPER]\n\
  gentrix route review ID PROJECT | route bind ID PROJECT REVIEW [--instance BOOT KEEPER]\n\
  gentrix route saved | route forget ID REV  (private workspace matches, no launch)\n\
  gentrix map list | map preview FILE | map import FILE REVIEW | map inspect ENTRY REV | map forget ENTRY REV\n\
  gentrix map review ENTRY REV terminal TASK TARGET_JSON | map review ENTRY REV gents SPACE SCOPE_JSON\n\
  gentrix map bind ENTRY REV terminal TASK TARGET_JSON REVIEW | map bind ENTRY REV gents SPACE SCOPE_JSON REVIEW\n\
      use --stdin instead of TARGET_JSON or SCOPE_JSON for private input (up to 8192 bytes)\n\
  gentrix map review ENTRY REV request SPACE --stdin | map bind ENTRY REV request SPACE --stdin REVIEW\n\
  gentrix map resolve ENTRY REV  (review, bind and resolve accept --instance BOOT KEEPER)\n\
  gentrix project-add PATH REVIEW [--operation ID] [--instance BOOT KEEPER]\n\
  gentrix project-repair review PROJECT PATH --instance BOOT KEEPER\n\
  gentrix project-repair apply REVIEW --instance BOOT KEEPER  (request JSON on stdin; same moved directory only)\n\
  gentrix project-open PROJECT_ID SPACE_ID [--operation ID] [DISPLAY]\n\
  gentrix open [--operation ID] [--wait SECONDS] [DISPLAY] [--space ID] [--purpose TEXT] [--cwd PATH] [-- /absolute/program args...]\n\
  gentrix managed HIGH_MIB MAX_MIB SWAP_MIB [--operation ID] [--wait SECONDS] [DISPLAY] [--space ID] [--purpose TEXT] [--cwd PATH] -- /absolute/program [ARGS...]\n\
  --wait: open, split or managed prints opened and leader exit observations as JSON lines; status 124 on deadline, no stop\n\
  DISPLAY: [--grid COLSxROWS] [--cell-pixels WIDTHxHEIGHT] (default 80x24, pixels unknown)\n\
  gentrix address PANE|task:ID|label:TEXT|--caller [--target JSON] [--instance BOOT KEEPER]\n\
  gentrix address --explain label:TEXT|task:PREFIX|pane:PREFIX|run:PREFIX|tab:PREFIX|space:PREFIX|project:PREFIX [--instance BOOT KEEPER]  (task candidates only)\n\
  gentrix address --explain --stdin [--instance BOOT KEEPER]  (same selector on stdin, no trailing newline)\n\
  gentrix jobs PANE [--resources | --foreground] [--target JSON]\n\
  gentrix jobs task:ID --folders|--scratch --target JSON\n\
  gentrix search-folders [--scratch] [--stdin] [--space ID] [--tab ID] [--state open|parked|ended] [--projects LIST] [--layout REV] [--instance BOOT KEEPER]  (private paths; --stdin filters by literal case-sensitive substring)\n\
  gentrix resources [--instance BOOT KEEPER]  (compare local task samples without attaching)\n\
  gentrix memory [PANE [--target JSON]] [--instance BOOT KEEPER]  (host and keeper or task leader pressure)\n\
  gentrix pressure [PANE [--target JSON]] [--instance BOOT KEEPER]  (shared sustained memory warnings)\n\
  gentrix pressure --alerts [--after REV] --instance BOOT KEEPER  (wait only for warning changes)\n\
  gentrix retention PANE [--actions] [--target JSON]\n\
  gentrix cache [--instance BOOT KEEPER]\n\
  gentrix task-references task:ID --target JSON  (saved reference status only)\n\
  gentrix release-cache PANE CACHED_FRAME EVICTIONS --target JSON  (encoded viewport only)\n\
  gentrix search [QUERY] [--instance BOOT KEEPER]\n\
      search and browse: words, label:TEXT (exact purpose), name:TEXT (names and paths), or an ID prefix:\n\
      task:PREFIX | pane:PREFIX | run:PREFIX | tab:PREFIX | space:PREFIX | project:PREFIX\n\
      --projects LIST on private scans: 1..256 distinct full project IDs or unbound, separated by commas\n\
  gentrix processes [QUERY] [--space ID] [--tab ID] [--state open|parked] [--projects LIST] [--layout REV] [--instance BOOT KEEPER]\n\
  gentrix evidence task:ID [--target JSON] [--cells]\n\
  gentrix search-blocked SPACE [--projects LIST] [--layout REV] [--instance BOOT KEEPER]\n\
  gentrix search-blocked --open [--project ID|unbound | --projects LIST] [--space SPACE] [--layout REV] [--instance BOOT KEEPER]\n\
  gentrix search-branches [--branch TEXT] [--space ID] [--tab ID] [--state open|parked|ended] [--projects LIST] [--layout REV] [--instance BOOT KEEPER]\n\
  gentrix search-output [--space ID] [--tab ID] [--state open|parked|ended] [--recent 1..64|--command|--output] [--projects LIST] [--layout REV] [--instance BOOT KEEPER]\n\
  gentrix command-at PANE FRAME --target JSON --instance BOOT KEEPER  (one private marked command)\n\
  gentrix output-at PANE FRAME --target JSON --instance BOOT KEEPER  (one private marked output)\n\
      literal case-sensitive text on stdin, no newline; returns positions without text\n\
  gentrix tabs [--instance BOOT KEEPER]\n\
  gentrix parked [--instance BOOT KEEPER]\n\
  gentrix saved [--instance BOOT KEEPER]\n\
  gentrix storage [--explain] [--instance BOOT KEEPER]\n\
  gentrix journal [--instance BOOT KEEPER]\n\
  gentrix describe [--examples [task:ID --target JSON | space:ID | --caller]] [--instance BOOT KEEPER]\n\
  gentrix describe --examples operation:ID --instance BOOT KEEPER\n\
  gentrix describe --schema observe [--instance BOOT KEEPER]  (live JSON Schema for local reads)\n\
  gentrix observe [--file PATH]  (one pinned request; 4096 bytes, 16384 for moveTabs and parkTabs)\n\
  gentrix observe --file PATH --pattern-stdin  (screen or recent wait; separate literal on stdin)\n\
  gentrix health [--redacted|--components|--impact|--limits] [--instance BOOT KEEPER]  (read-only; never starts services)\n\
  gentrix diagnostics investigate [--file FILE]  (offline; redacted JSON from stdin or one private copy; local checks and separate issue drafts)\n\
  gentrix diagnostics review DIRECTORY | diagnostics save DIRECTORY REVIEW  (offline; reviewed redacted JSON on stdin)\n\
  gentrix gents adapter [--instance BOOT KEEPER]  (private binary path, installation and controls; does not run Gents)\n\
  gentrix gents runtime [--instance BOOT KEEPER]  (local rc8 readiness only; no session list)\n\
  gentrix gents continuation --stdin [--confirm REVIEW] --instance BOOT KEEPER  (exact session scope on stdin; manual command only, no launch)\n\
  gentrix gents continuation --linked --stdin [--confirm REVIEW] --instance BOOT KEEPER  (saved link on stdin; check its request, continue the current session, not a rewind)\n\
  gentrix gents list | gents show SCOPE_JSON [--instance BOOT KEEPER]  (read existing sessions only)\n\
  gentrix gents link-review task:ID --target JSON --instance BOOT KEEPER  (exact Gents request key on stdin)\n\
  gentrix gents link REVIEW --instance BOOT KEEPER  (reviewed request on stdin; no launch or delivery)\n\
  gentrix gents linked task:ID --target JSON --instance BOOT KEEPER  (saved reference only)\n\
  gentrix gents session-links --instance BOOT KEEPER  (scope on stdin; saved task references only, no Gents read)\n\
  gentrix gents linked-sessions --layout REV --instance BOOT KEEPER  (group current task references locally, no Gents read)\n\
  gentrix gents link-check task:ID --target JSON --instance BOOT KEEPER  (ask Gents for that request’s status only)\n\
  gentrix gents search-linked [--space ID] [--tab ID] [--state open|parked|ended] [--projects LIST] [--layout REV] --instance BOOT KEEPER  (literal on stdin; reads private linked prompts)\n\
  gentrix gents linked-prompt task:ID --target JSON --instance BOOT KEEPER  (pin on stdin; one verified private prompt)\n\
  gentrix gents requests SCOPE_JSON [--limit 1..64] [--instance BOOT KEEPER]  (physical request metadata only)\n\
  gentrix gents updates SCOPE_JSON [--limit 1..64] [--instance BOOT KEEPER]  (include document and completion evidence)\n\
  gentrix gents read-state [--instance BOOT KEEPER]  (updates snapshot on stdin; local read marks only)\n\
  gentrix gents mark-read|mark-unread REV --instance BOOT KEEPER  (scope and one request on stdin; this device only)\n\
  gentrix gents inbox [--instance BOOT KEEPER]  (all local open agent questions, no text)\n\
  gentrix gents inbox --delivery [--by-session] --instance BOOT KEEPER  (active revision keys and snoozed count, optional private session fingerprints)\n\
  gentrix gents inbox --tasks --layout REV --instance BOOT KEEPER  (active questions and exact local return points, no text)\n\
  gentrix gents inbox --selected --instance BOOT KEEPER  (JSON array of 1..64 question keys on stdin; still-open revisions only)\n\
  gentrix gents attention [--instance BOOT KEEPER]  (inbox questions array on stdin; local snoozes only)\n\
  gentrix gents snooze SECONDS REV --instance BOOT KEEPER | gents restore-question REV --instance BOOT KEEPER\n\
      one inbox row on stdin; changes local attention, never the question\n\
  gentrix gents questions SCOPE_JSON [--instance BOOT KEEPER]  (open agent questions, no text)\n\
  gentrix gents question SCOPE_JSON DOCUMENT_ID UPDATED_AT [--instance BOOT KEEPER]  (one private question)\n\
  gentrix gents question-state [--instance BOOT KEEPER]  (scope, item, sourceHash JSON on stdin; no answer text)\n\
  gentrix gents origin --instance BOOT KEEPER  (one Inbox route on stdin; verified request and linked tasks only)\n\
  gentrix gents queue SCOPE_JSON [--instance BOOT KEEPER]  (physical pending order, no text)\n\
  gentrix gents queue-review QUEUE_JSON SOURCE_DOC DEST_DOC --instance BOOT KEEPER\n\
  gentrix gents queue-move REQUEST_JSON REVIEW --instance BOOT KEEPER  (opt-in signed replacements)\n\
  gentrix gents message SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]  (private text, up to 32 KiB)\n\
  gentrix gents reply SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]  (selected assistant text, up to 32 KiB)\n\
  gentrix gents usage SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]  (observed calls, not a bill)\n\
  gentrix gents tools SCOPE_JSON REQUEST_ID CREATED_AT [--document ID] [--instance BOOT KEEPER]  (tool metadata only)\n\
  For private JSON instead of positional Gents identifiers, use --stdin (8192 bytes):\n\
    show|questions|queue|requests|updates: scope object; requests and updates still accept --limit\n\
    question: {scope, documentId, updatedAt}; message|reply|usage|tools: {scope, requestId, createdAt, documentId}\n\
    queue-review --stdin: {queue, source, destination}; queue-move --stdin REVIEW: returned request (1 MiB each; --instance required)\n\
  gentrix footprint [--capacity] [--instance BOOT KEEPER]  (measure catalog and layout files, or check filesystem space instead)\n\
  gentrix footprint --device [--capacity]  (offline; device record sizes or filesystem space, no content or keyring access)\n\
  gentrix temporary [--instance BOOT KEEPER]  (use temporary:PANE for terminal commands)\n\
  gentrix temporary-open BOOT KEEPER FAULT OPERATION NAME  (explicit temporary /bin/sh, storage faults only)\n\
  gentrix events [--tab TAB|--personal] | events --after CURSOR [--wait MS|--wait-change] [--explain] [--instance BOOT KEEPER]\n\
  gentrix events [--tab TAB|--after CURSOR] --follow [--explain] [--instance BOOT KEEPER]  (JSON lines until cancelled or interrupted)\n\
  gentrix task-state REVISION|none --instance BOOT KEEPER  (JSON task, target, state on stdin; local marks only)\n\
  gentrix wait-close [--observe] TAB SECONDS [--instance BOOT KEEPER]\n\
  gentrix wait-close [--observe] --pane PANE|task:ID SECONDS [--target JSON] [--instance BOOT KEEPER]\n\
  gentrix wait-close --observe --pane operation:ID SECONDS [--target JSON] --instance BOOT KEEPER\n\
  gentrix output-cursor PANE [--bells] [--target JSON] [--instance BOOT KEEPER]\n\
  gentrix wait-output [--observe] PANE SECONDS (--after CURSOR|--after-bell CURSOR) [--target JSON] [--instance BOOT KEEPER]\n\
  gentrix wait-output [--observe] PANE SECONDS (--screen TEXT | --recent ROWS TEXT) [--physical] [--line] [--target JSON] [--instance BOOT KEEPER]\n\
  gentrix wait-output [--observe] PANE SECONDS --stdin (--screen | --recent ROWS) [--physical] [--line] [--target JSON] [--instance BOOT KEEPER]\n\
  gentrix split-review TAB REV ANCHOR left|right|above|below [--instance BOOT KEEPER]\n\
  gentrix split --placement JSON [open options except --space]  (use placement from split-review)\n\
  gentrix split PANE left|right|above|below REV [open options except --space]\n\
  gentrix window-share WINDOW TAB REV FORK left|top PERCENT  (offline proposal; window JSON on stdin)\n\
  gentrix arrange-review TAB REV ACTION [--instance BOOT KEEPER]  (read-only before and after)\n\
  gentrix arrange TAB REV [--operation ID] ACTION [--instance BOOT KEEPER]\n\
  ACTION: rotate (clockwise) | swap PANE PANE | place PANE left|right|above|below ANCHOR\n\
      group PANE left|right|above|below FORK  (place beside this entire split group)\n\
      undo | redo  (apply requires SOURCE operation ID from arrange-review after undo or redo)\n\
  gentrix move-pane-review SOURCE_TAB SOURCE_REV PANE new [--instance BOOT KEEPER]\n\
  gentrix move-pane-review SOURCE_TAB SOURCE_REV PANE beside DEST_TAB DEST_REV ANCHOR SIDE [--instance BOOT KEEPER]\n\
  gentrix move-pane BOOT KEEPER LAYOUT_REV SOURCE_TAB SOURCE_REV PANE keep|retire new NEW_TAB --operation ID\n\
  gentrix move-pane BOOT KEEPER LAYOUT_REV SOURCE_TAB SOURCE_REV PANE keep|retire beside DEST_TAB DEST_REV ANCHOR SIDE --operation ID\n\
      move-pane requires the reviewed pane IDs; SIDE: left|right|above|below\n\
  gentrix move-review TAB REV DEST [--instance BOOT KEEPER]\n\
  gentrix move TAB REV SOURCE DEST LAYOUT_REV [--operation ID] [--instance BOOT KEEPER]\n\
  gentrix move-tabs-review DEST [--source SPACE LAYOUT_REV] TAB REV TAB REV ... [--instance BOOT KEEPER]\n\
  gentrix move-tabs BOOT KEEPER SOURCE DEST LAYOUT_REV [--operation ID] TAB REV TAB REV ...\n\
  gentrix park-review TAB REV [--instance BOOT KEEPER]   (read-only whole-tab preview)\n\
  gentrix park TAB REV [--operation ID] [SECONDS|Nm|Nh|unlimited] [--instance BOOT KEEPER]\n\
  gentrix park-tabs-review [--source SPACE LAYOUT_REV] TAB REV TAB REV ... [--instance BOOT KEEPER]\n\
  gentrix park-tabs BOOT KEEPER SOURCE LAYOUT_REV DURATION [--operation ID] TAB REV TAB REV ...\n\
  gentrix recover TAB REV [--operation ID] HOLD_OPERATION [--instance BOOT KEEPER]\n\
  gentrix end TAB REV HOLD_OPERATION  (interactive review; Cancel by default)\n\
  gentrix stop TAB REV PANE           (interactive SIGTERM review; leaves the pane open)\n\
  gentrix emergency-stop TAB REV PANE | emergency-stop temporary:PANE  (interactive; volatile only)\n\
  gentrix emergency-inspect KEEPER PANE REVIEW\n\
  gentrix close-pane TAB REV PANE     (interactive; finished splits only)\n\
  gentrix list\n\
  gentrix cancel OPERATION\n\
  gentrix pending [--instance BOOT KEEPER]\n\
  gentrix inspect OPERATION [--instance BOOT KEEPER]\n\
  gentrix receipt OPERATION --instance BOOT KEEPER  (published result only; never reconcile)\n\
  gentrix reminders [count | dismiss OPERATION BOOT KEEPER]\n\
  gentrix finish-review OPERATION [--cwd PATH]\n\
  gentrix finish OPERATION REVIEW [--cwd PATH]  (original unreserved shell request only)\n\
  gentrix project-folder review ABSOLUTE_PARENT NAME | project-folder apply|inspect REVIEW  (--instance BOOT KEEPER required; request JSON on stdin to apply or inspect)\n\
  gentrix project-folder adoption OPERATION ABSOLUTE_PATH --instance BOOT KEEPER  (review only)\n\
  gentrix project-folder receipts | project-folder verify OPERATION ABSOLUTE_PATH  (offline; no project or repository created)\n\
  gentrix scratch review ABSOLUTE_PARENT | scratch apply|inspect REVIEW  (--instance BOOT KEEPER required; request JSON on stdin to apply or inspect)\n\
  gentrix scratch receipts | scratch verify OPERATION ABSOLUTE_PATH  (offline; no shell or project created)\n\
  gentrix scratch promote-review task:ID --target JSON | scratch promote REVIEW  (--instance BOOT KEEPER required; request JSON on stdin to promote)\n\
  gentrix scratch retained TAB REV --target JSON --instance BOOT KEEPER  (private top-level names; no file contents or cleanup)\n\
  gentrix directory-review SPACE [BUDGET] [PANE SIDE TAB_REV] FOLDER [--instance BOOT KEEPER]\n\
  gentrix allocate [--announce] BOOT KEEPER SPACE LAYOUT_REV [--project ID [ROOT] | PANE SIDE TAB_REV | [BUDGET] [PANE SIDE TAB_REV] FOLDER --review TOKEN]\n\
  gentrix program-review SPACE LAYOUT_REV --stdin --instance BOOT KEEPER  (private JSON: program, args, cwd; add placement from split-review for a split, use project instead of cwd on bound splits)\n\
  gentrix allocate [--announce] BOOT KEEPER SPACE LAYOUT_REV --program OPERATION --review TOKEN  (same JSON on stdin)\n\
      BUDGET = --managed HIGH_MIB MAX_MIB SWAP_MIB (managed workload; no uncapped fallback)\n\
      FOLDER = --cwd PATH or --scratch OPERATION ABSOLUTE_PATH or --preferred REV or --from task:ID --target JSON or --foreground task:ID --target JSON\n\
      --from: original process; --foreground: separate foreground group leader. Splits require the exact non-project anchor.\n\
               or --project ID with BUDGET (for splits: the anchor's project only)\n\
  gentrix browse [QUERY] [--instance BOOT KEEPER]  (read-only; / filters in place; Ctrl+] returns from preview)\n\
  gentrix attach PANE [--read-only] [--target JSON]  (Ctrl+] detaches)\n\
  gentrix controls PANE [--target JSON]  (read-only input, size, paste and current keyboard modes)\n\
  gentrix send PANE [--generation REV] [--target JSON]  (exact stdin, no added newline)\n\
  gentrix key PANE KEY [--generation REV] [--target JSON]  (one guest key in the current mode; reports encoded bytes)\n\
      Ctrl+, Alt+, Shift+ with an unshifted US key, or optional modifiers with Enter, Escape, Tab,\n\
      Space, Backspace, Insert, Delete, Left, Right, Up, Down, Home, End, PageUp, PageDown, F1–F25 or KP0–KP9\n\
  gentrix paste PANE [--bracketed] [--generation REV] [--target JSON]  (UTF-8 stdin, explicit expected mode)\n\
  gentrix paste PANE [--bracketed] --submit --generation REV --target JSON  (remove one final LF or CRLF, insert then press Enter)\n\
  gentrix paste-status PANE [--target JSON]\n\
  gentrix ack-paste PANE WRITER_GENERATION [--target JSON]\n\
  gentrix reports PANE [--target JSON]  (private OSC 7501 claims, not verified requests)\n\
  gentrix reports PANE --timeline [--target JSON]  (private root transitions, not native turn receipts)\n\
  gentrix reports PANE --explain [--screen] [--target JSON] [--instance BOOT KEEPER]  (compare claims; --screen opts in to one uncertain live-bottom check)\n\
  gentrix reports PANE --reporter [--target JSON]  (private caller-submitted status, session and release history)\n\
  gentrix report --caller | report --stdin  (inside the reporting terminal; submit only from the current foreground group)\n\
  gentrix completed [--instance BOOT KEEPER]  (private retained terminal turn results; does not mark read)\n\
  gentrix completed open|unread --stdin --instance BOOT KEEPER  (one exact turn and receipt revision; device only)\n\
  gentrix history PANE [FRAME START COUNT] [--target JSON] [--cells]\n\
  gentrix link PANE FRAME ROW COLUMN [--target JSON]  (inspect only; row -1 is the latest history row)\n\
  gentrix terminal PANE clear|clear-above|purge|reset  (shared effect; interactive review)\n\
  gentrix capture PANE [--recent 1..64|--before-cursor] [--logical] [--trim-tail] [--no-final-newline]\n\
      [--format text|ansi|html] [--frame REV] [--target JSON]  (--before-cursor already omits the final newline)\n\
  gentrix capture PANE --command|--output [--format text|ansi|html] [--frame REV] [--target JSON]  (--frame requires --target)\n\
  gentrix resize PANE COLS ROWS [--generation REV] [--target JSON]\n\
      --generation requires --target and the free writer generation from controls (size generation for resize)\n\
  gentrix wait [--observe|--status] PANE|task:ID SECONDS [--exit] [--target JSON] [--instance BOOT KEEPER]\n\
  gentrix wait --observe|--status operation:ID SECONDS [--exit] --instance BOOT KEEPER  (published launch only; no retry)\n\
Use a full pane ID or task:ID for PANE and ANCHOR. Open starts missing services. Closing never ends a job.";
fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, USAGE)
}
fn main() -> std::process::ExitCode {
    let mut status = std::process::ExitCode::SUCCESS;
    match run(&mut status) {
        Ok(()) => status,
        Err(e) => {
            eprintln!("gentrix: {e}");
            std::process::ExitCode::FAILURE
        }
    }
}
fn operation(args: &[String]) -> io::Result<(OperationId, &[String])> {
    match args {
        [flag, id, rest @ ..] if flag == "--operation" => {
            Ok((id.parse().map_err(io::Error::other)?, rest))
        }
        _ => Ok((Client::operation_id()?, args)),
    }
}
fn selector(value: &str, allow_label: bool) -> io::Result<Selector> {
    if let Some(id) = value.strip_prefix("task:") {
        return Ok(Selector::Task(id.parse().map_err(io::Error::other)?));
    }
    if let Some(label) = value.strip_prefix("label:") {
        if !allow_label {
            return Err(io::Error::other(
                "resolve the label with address first; use task:ID",
            ));
        }
        return Ok(Selector::Purpose(label.into()));
    }
    Ok(Selector::Pane(value.parse().map_err(io::Error::other)?))
}

fn pane_id(client: &mut Client, value: &str) -> io::Result<PaneId> {
    match selector(value, false)? {
        Selector::Pane(id) => Ok(id),
        task => Ok(client.resolve(task)?.target.pane),
    }
}

fn shell() -> io::Result<String> {
    match env::var("SHELL") {
        Ok(path) if path.starts_with('/') => Ok(path),
        Err(env::VarError::NotPresent) => Ok("/bin/sh".into()),
        _ => Err(io::Error::other(
            "SHELL must be an absolute UTF-8 program path. No substitute shell requested.",
        )),
    }
}

// Only info is displayed. The executable observation stays in local review
// fingerprints; it is neither a durable path nor an open handle across exec.
#[derive(serde::Serialize)]
struct ShellFile(u64, u64, u64, i64, i64);

#[derive(serde::Serialize)]
struct ShellProbe {
    source: &'static str,
    status: &'static str,
    file: Option<ShellFile>,
}

impl ShellProbe {
    fn info(&self) -> serde_json::Value {
        serde_json::json!({
            "source": self.source, "status": self.status,
            "loginRequested": false, "environment": "Host",
        })
    }
}

// A local preflight, not proof that exec will succeed. In particular, do
// not execute a script to test its interpreter or read its startup files.
fn executable_probe(path: &str) -> (&'static str, Option<ShellFile>) {
    use std::os::unix::fs::MetadataExt;
    let meta = match std::fs::metadata(path) {
        Ok(meta) if meta.is_file() => meta,
        Ok(_) => return ("notExecutable", None),
        Err(e) if e.kind() == io::ErrorKind::NotFound => return ("missing", None),
        Err(_) => return ("unavailable", None),
    };
    let path = std::ffi::CString::new(path).expect("a file path contains no NUL");
    // SAFETY: the path is terminated and remains live through access.
    if unsafe { libc::access(path.as_ptr(), libc::X_OK) } != 0 {
        return ("notExecutable", None);
    }
    (
        "executable",
        Some(ShellFile(
            meta.dev(),
            meta.ino(),
            meta.len(),
            meta.ctime(),
            meta.ctime_nsec(),
        )),
    )
}

fn shell_probe(program: Option<&str>) -> ShellProbe {
    let (status, file) = program.map_or(("invalid", None), executable_probe);
    let source = if env::var_os("SHELL").is_some() {
        "SHELL"
    } else {
        "default"
    };
    ShellProbe {
        source,
        status,
        file,
    }
}

#[derive(Default)]
struct Display {
    grid: Option<Size>,
    cell_pixels: Option<CellPixels>,
}
impl Display {
    fn option(&mut self, flag: &str, value: &str) -> io::Result<()> {
        fn dimensions(value: &str) -> io::Result<(u16, u16)> {
            let invalid =
                || io::Error::other("Invalid dimensions: expected two integers like 100x30");
            let (x, y) = value.split_once('x').ok_or_else(invalid)?;
            Ok((
                x.parse().map_err(|_| invalid())?,
                y.parse().map_err(|_| invalid())?,
            ))
        }
        match flag {
            "--grid" if self.grid.is_none() => {
                let (cols, rows) = dimensions(value)?;
                self.grid = Some(Size { cols, rows });
            }
            "--cell-pixels" if self.cell_pixels.is_none() => {
                let (width, height) = dimensions(value)?;
                self.cell_pixels = Some(CellPixels { width, height });
            }
            _ => return Err(invalid()),
        }
        Ok(())
    }

    fn size(&self) -> io::Result<Size> {
        let grid = self.grid.unwrap_or(Size::DEFAULT);
        grid.validate().and_then(|s| s.pixels(self.cell_pixels)).map_err(|_| {
            io::Error::other("Invalid display: 1–512 columns, 1–256 rows, at most 48000 cells; pixel extents must fit 1–65535 per axis")
        })?;
        Ok(grid)
    }
}

fn launch(
    client: &Client,
    args: &[String],
    project: Option<&Project>,
    explicit: bool,
) -> io::Result<(Launch, Option<SpaceId>, Option<Duration>)> {
    let (operation, mut args) = operation(args)?;
    let (mut purpose, mut space, mut wait) = (None, None, None);
    let mut display = Display::default();
    let mut cwd = project.map(|p| std::path::PathBuf::from(&p.root));
    while let [flag, value, rest @ ..] = args {
        match flag.as_str() {
            "--wait" if wait.is_none() => {
                wait = Some(program_wait::timeout(value)?);
                if !client.supports("program.exit") {
                    return Err(io::Error::other(
                        "Unsupported: program.exit; no launch requested",
                    ));
                }
            }
            "--space" if space.is_none() => space = Some(value.parse().map_err(io::Error::other)?),
            "--purpose" if purpose.is_none() => purpose = Some(value.clone()),
            "--cwd" if project.is_some() => {
                return Err(io::Error::other(
                    "A project split inherits its project root",
                ));
            }
            "--cwd" if cwd.is_none() => cwd = Some(std::path::absolute(value)?),
            "--" => break,
            _ => display.option(flag, value)?,
        }
        args = rest;
    }
    let cwd = match cwd {
        Some(path) => path,
        None => env::current_dir()?,
    };
    let (program, args) = match args {
        [] if !explicit => (shell()?, Vec::new()),
        [sep, bin, args @ ..] if sep == "--" => (bin.clone(), args.to_vec()),
        _ => return Err(invalid()),
    };
    let launch = Launch {
        operation,
        instance: client.instance(),
        program,
        args,
        purpose,
        cwd: cwd.into_os_string().into_string().map_err(|_| invalid())?,
        size: display.size()?,
        cell_pixels: display.cell_pixels,
    };
    Ok((launch, space, wait))
}

fn opened(client: &mut Client, action: Action) -> io::Result<Target> {
    let Outcome::Opened(target) = tabs::checked(client, action)? else {
        return Err(invalid());
    };
    Ok(target)
}

fn revision(text: &str) -> io::Result<Revision> {
    let number: u64 = text.parse().map_err(|_| invalid())?;
    if number.to_string() != text {
        return Err(invalid());
    }
    Ok(Revision(number))
}

fn power(client: &mut Client, args: &[String]) -> io::Result<()> {
    let change = match args {
        [] => None,
        [mode, prior] => Some(PowerChange {
            expected: revision(prior)?,
            mode: match mode.as_str() {
                "never" => PowerMode::Never,
                "continuous" => PowerMode::Continuous,
                _ => return Err(invalid()),
            },
        }),
        [mode, prior, flag, json] if mode == "active" && flag == "--target" => Some(PowerChange {
            expected: revision(prior)?,
            mode: PowerMode::Active(serde_json::from_str(json)?),
        }),
        _ => return Err(invalid()),
    };
    if !client.supports("host.power") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let instance = client.instance();
    match client.request(Action::Power { instance, change })? {
        Outcome::Power {
            instance: source,
            power,
        } if source == instance => {
            print_private(&serde_json::json!({"instance":instance, "power":power}))
        }
        Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason)),
        _ => Err(invalid()),
    }
}

fn pinned(target: Target, args: &[String]) -> io::Result<&[String]> {
    check_pin(target, args, false)
}

fn require_target(target: Target, expected: Target, report: bool) -> io::Result<()> {
    if target != expected {
        if report {
            report_refusal(Refusal::Stale);
        }
        return Err(io::Error::other("Stale terminal target"));
    }
    Ok(())
}

fn check_pin(target: Target, args: &[String], report: bool) -> io::Result<&[String]> {
    if let [rest @ .., flag, json] = args
        && flag == "--target"
    {
        require_target(target, serde_json::from_str(json)?, report)?;
        return Ok(rest);
    }
    Ok(args)
}

// Preserve JSON round trips without writing terminal or direction controls.
fn print_private(value: &impl serde::Serialize) -> io::Result<()> {
    let text = serde_json::to_string(value)?;
    let mut out = io::stdout().lock();
    let mut start = 0;
    for (i, c) in text.char_indices() {
        if c.is_control()
            || matches!(c, '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
        {
            out.write_all(&text.as_bytes()[start..i])?;
            write!(out, "\\u{:04x}", c as u32)?;
            start = i + c.len_utf8();
        }
    }
    writeln!(out, "{}", &text[start..])
}

fn bounded_request<T: serde::de::DeserializeOwned>(limit: usize) -> Result<T, Refusal> {
    let mut input = Vec::new();
    io::stdin()
        .take(limit as u64 + 1)
        .read_to_end(&mut input)
        .map_err(|_| Refusal::Invalid)?;
    if input.len() > limit {
        return Err(Refusal::Exhausted);
    }
    gentrix_protocol::decode(&input)
}

fn report_refusal(reason: Refusal) {
    println!("{}", serde_json::json!({"refused":reason}));
}

fn report_wait_error(error: &io::Error) {
    if let Some(reason) = error
        .get_ref()
        .and_then(|e| e.downcast_ref::<gentrix_client::Refused>())
    {
        report_refusal(reason.0);
    }
}

fn bounded_wait(client: &mut Client, action: Action) -> io::Result<Outcome> {
    match client.wait_bounded(action, &io::stdout())? {
        Outcome::Refused(reason) => Err(io::Error::other(gentrix_client::Refused(reason))),
        outcome => Ok(outcome),
    }
}

fn print_outcome(outcome: Outcome) -> io::Result<()> {
    println!("{}", serde_json::to_string(&outcome)?);
    if let Outcome::Refused(reason) = outcome {
        return Err(io::Error::other(format!("{reason:?}")));
    }
    Ok(())
}

fn run(exit_code: &mut std::process::ExitCode) -> io::Result<()> {
    let args: Vec<String> = env::args().skip(1).collect();
    let observation = match args.as_slice() {
        [command, options @ ..] if command == "observe" => match describe::observe::read(options) {
            Ok(request) => Some(request),
            Err(reason) => return print_outcome(Outcome::Refused(reason)),
        },
        _ => None,
    };
    let args = observation.as_ref().map_or(&args, |request| &request.args);
    let Some((command, rest)) = args.split_first() else {
        println!("{USAGE}");
        return Ok(());
    };
    if matches!(command.as_str(), "--help" | "help" | "-h") {
        println!("{USAGE}");
        return Ok(());
    }
    if command == "completions" {
        return completions::run(rest);
    }
    if command == "programs" {
        return programs::inspect(rest);
    }
    if command == "space-drafts" && rest.first().is_none_or(|verb| verb != "check") {
        return spaces::drafts(rest);
    }
    if command == "omp"
        && !matches!(
            rest.first().map(String::as_str),
            Some("link-review" | "link")
        )
    {
        return omp::offline(rest);
    }
    if command == "window-share" {
        return window_share::run(rest);
    }
    if command == "build" {
        return build::run(rest);
    }
    if command == "config" {
        return config::run(rest);
    }
    if matches!(rest, [cmd] if cmd == "receipts") || matches!(rest, [cmd, _, _] if cmd == "verify")
    {
        match command.as_str() {
            "project-clone" => return checkout::clone::offline(rest),
            "project-init" => return checkout::init::offline(rest),
            "scratch" => return folder_creation::Purpose::Scratch.offline(rest),
            "project-folder" => return folder_creation::Purpose::Project.offline(rest),
            _ => (),
        }
    }
    if command == "footprint" && rest.iter().any(|arg| arg == "--device") {
        return match rest {
            [_] => private::usage::show(),
            [a, b] if a == "--capacity" || b == "--capacity" => private::usage::capacity(),
            _ => Err(invalid()),
        };
    }
    if command == "diagnostics" {
        return health::export::run(rest);
    }
    if command == "route"
        && rest
            .first()
            .is_some_and(|s| matches!(s.as_str(), "saved" | "forget"))
    {
        return config::routes::local(rest);
    }
    if command == "map"
        && !rest
            .first()
            .is_some_and(|s| matches!(s.as_str(), "review" | "bind" | "resolve"))
    {
        return map::offline(rest);
    }
    if command == "starting-folder" {
        return folder::preference::run(rest);
    }
    if command == "guide" {
        return guide::run(rest);
    }
    if command == "archive" {
        return archive::run(rest);
    }
    if command == "recovery-focus" {
        return focus::run(rest);
    }
    if command == "reminders" {
        return reminders::local(rest);
    }
    if command == "reconnect" {
        let [boot, keeper] = rest else {
            return Err(invalid());
        };
        let mut client = Client::reconnect(Instance {
            boot: boot.parse().map_err(io::Error::other)?,
            keeper: keeper.parse().map_err(io::Error::other)?,
        })?;
        return tabs::list(
            &mut client,
            tabs::Listing::Tabs,
            config::Presentation::Public,
        );
    }
    if matches!(
        command.as_str(),
        "open" | "managed" | "split" | "project-open" | "allocate" | "program-review"
    ) {
        config::check_host(false)?;
    }
    let (rest, observe_wait, child_status) = match (command.as_str(), rest) {
        ("wait" | "wait-close" | "wait-output", [flag, args @ ..]) if flag == "--observe" => {
            (args, true, false)
        }
        ("wait", [flag, args @ ..]) if flag == "--status" => (args, true, true),
        _ => (rest, false, false),
    };
    // Guard the request on the same verified connection. Pinned commands
    // never bootstrap a missing authority, even for a catalog preview.
    let (rest, expected) = match (command.as_str(), rest) {
        ("move-tabs" | "park-tabs" | "move-pane" | "space-rename", [boot, keeper, args @ ..]) => (
            args,
            Some(Instance {
                boot: boot.parse().map_err(io::Error::other)?,
                keeper: keeper.parse().map_err(io::Error::other)?,
            }),
        ),
        // Consume the full condition before considering a trailing pin.
        // The literal may look like an option, including "--instance".
        ("wait-output", [_, _, flag, tail @ ..])
            if tail.len() < 4 + usize::from(flag == "--recent") =>
        {
            (rest, None)
        }
        (
            "pending"
            | "receipt"
            | "inspect"
            | "projects"
            | "checkout"
            | "project-review"
            | "project-discover"
            | "project-import"
            | "project-clone"
            | "project-init"
            | "project-repair"
            | "project-organize"
            | "project-visibility"
            | "project-group"
            | "project-order"
            | "project-board"
            | "project-checkouts"
            | "project-add"
            | "processes"
            | "resources"
            | "memory"
            | "pressure"
            | "power"
            | "build-gate"
            | "temporary"
            | "finish-review"
            | "finish"
            | "health"
            | "storage"
            | "journal"
            | "saved"
            | "footprint"
            | "cache"
            | "events"
            | "task-state"
            | "completed"
            | "wait"
            | "output-cursor"
            | "wait-output"
            | "wait-close"
            | "recovery-history"
            | "recovery-find"
            | "recovery-evidence"
            | "recovery-folder"
            | "recovery-review"
            | "recovery-shell"
            | "route"
            | "describe"
            | "gents"
            | "tabs"
            | "spaces"
            | "space-plan"
            | "space-suggest"
            | "space-new"
            | "space-submit"
            | "space-drafts"
            | "move-review"
            | "move-tabs-review"
            | "move"
            | "parked"
            | "park-review"
            | "park-tabs-review"
            | "park"
            | "recover"
            | "move-pane-review"
            | "map"
            | "directory-review"
            | "program-review"
            | "reports"
            | "omp"
            | "scratch"
            | "project-folder"
            | "browse"
            | "search"
            | "search-output"
            | "search-folders"
            | "command-at"
            | "output-at"
            | "search-blocked"
            | "search-branches"
            | "address"
            | "split-review"
            | "arrange-review"
            | "arrange"
            | "worktrees"
            | "worktree-review"
            | "staged"
            | "staged-read"
            | "staged-diff"
            | "working"
            | "working-read"
            | "working-diff"
            | "files"
            | "files-read"
            | "files-find"
            | "files-check"
            | "files-current"
            | "files-diff"
            | "files-create-review"
            | "files-create-inspect"
            | "files-create",
            [args @ .., flag, boot, keeper],
        ) if flag == "--instance" => (
            args,
            Some(Instance {
                boot: boot.parse().map_err(io::Error::other)?,
                keeper: keeper.parse().map_err(io::Error::other)?,
            }),
        ),
        _ => (rest, None),
    };
    let expected = expected.or_else(|| observation.as_ref().map(|request| request.instance));
    if matches!(
        command.as_str(),
        "omp" | "space-submit" | "space-drafts" | "space-suggest"
    ) && expected.is_none()
    {
        return print_outcome(Outcome::Refused(Refusal::Invalid));
    }
    if matches!(command.as_str(), "power" | "build-gate") && !rest.is_empty() && expected.is_none()
    {
        return Err(invalid());
    }
    let (rest, presentation) = match (command.as_str(), rest) {
        ("desk" | "tabs", [flag, args @ ..]) if flag == "--local-font" => {
            (args, config::Presentation::LocalFont)
        }
        ("desk" | "tabs", [flag, args @ ..]) if flag == "--workspace-ui" => {
            (args, config::Presentation::Workspace)
        }
        _ => (rest, config::Presentation::Public),
    };
    let no_launch = command == "desk" && matches!(rest, [flag] if flag == "--no-launch");
    let desk = if command == "desk" && !no_launch {
        let (startup, args) = reminders::Startup::parse(rest);
        if matches!(startup, reminders::Startup::Announce)
            && !matches!(presentation, config::Presentation::Workspace)
        {
            return Err(invalid());
        }
        let folder = match args {
            [] => None,
            [flag, path] if flag == "--cwd" && !path.is_empty() => Some(path),
            _ => return Err(invalid()),
        };
        Some((startup, folder))
    } else {
        None
    };
    // The final argument is always a literal space name, even "--announce".
    // Only a prefix on a remembered, reviewed creation can opt in.
    let reviewed_space = match (command.as_str(), rest) {
        ("space-new", [flag, review, name]) if flag == "--review" => {
            Some((review, name, reminders::Startup::Plain))
        }
        ("space-new", [flag, review, save, name]) if flag == "--review" && save == "--remember" => {
            Some((review, name, reminders::Startup::Remember))
        }
        ("space-new", [announce, flag, review, save, name])
            if announce == "--announce" && flag == "--review" && save == "--remember" =>
        {
            Some((review, name, reminders::Startup::Announce))
        }
        ("space-new", [flag, _, ..]) if flag == "--review" || flag == "--announce" => {
            return Err(invalid());
        }
        _ => None,
    };
    let start = matches!(
        command.as_str(),
        "open" | "managed" | "project-add" | "project-open"
    ) || (command == "project-review" && rest.len() == 1)
        || (command == "space-new" && reviewed_space.is_none())
        || (matches!(command.as_str(), "start" | "projects") && rest.is_empty())
        || desk.is_some()
        || no_launch;
    let mut client = if start && expected.is_none() {
        Client::start()
    } else if (command == "attach" && matches!(rest, [_, flag, ..] if flag == "--read-only"))
        || (command == "capture" && capture::needs_grid(rest))
    {
        Client::text_view()
    } else {
        Client::connect()
    }
    .map_err(|e| io::Error::other(format!("cannot connect to gentrix-node: {e}")))?;
    if expected.is_some_and(|owner| client.instance() != owner) {
        report_refusal(Refusal::Stale);
        return Err(io::Error::other("Stale: local keeper changed"));
    }
    if let Some(request) = &observation {
        request.check(&mut client)?;
    }
    // Safe mode can bootstrap the services but must not initialize the
    // desk. Use the same non-allocating projection as an existing client.
    if no_launch {
        return tabs::list(&mut client, tabs::Listing::Tabs, presentation);
    }
    if let Some((review, name, startup)) = reviewed_space {
        return spaces::reviewed_create(&mut client, review, name, startup);
    }
    if let Some((startup, path)) = desk {
        let directory = path
            .map(|p| folder::Folder::resolve(&client, p))
            .transpose()?;
        return tabs::list(
            &mut client,
            tabs::Listing::Desk {
                startup,
                directory: directory.as_ref(),
            },
            presentation,
        );
    }
    match (command.as_str(), rest) {
        ("start", []) => println!("{}", serde_json::to_string(&client.instance())?),
        ("completed", args) => completed::run(&mut client, args, expected.is_some())?,
        ("report", args) => reporter::caller(&mut client, args)?,
        ("power", args) => power(&mut client, args)?,
        ("build-gate", args) => build::gate(&mut client, args)?,
        ("scratch", args) if expected.is_some() => scratch::run(&mut client, args)?,
        ("project-folder", args) if expected.is_some() => {
            folder_creation::Purpose::Project.run(&mut client, args)?
        }
        ("directory-review", args) => folder::review(&mut client, args)?,
        ("program-review", [space, rev, flag]) if expected.is_some() && flag == "--stdin" => {
            program_tab::review(&mut client, space, rev)?;
        }
        ("allocate", args) => reminders::allocate(&mut client, args)?,
        ("recovery-folder", args) if expected.is_some() => recovery_folder::run(&mut client, args)?,
        ("omp", args) if expected.is_some() => omp::bind(&mut client, args)?,
        ("recovery-history", args) if expected.is_some() => recovery::history(&mut client, args)?,
        ("recovery-find", [address]) if expected.is_some() => recovery::find(&mut client, address)?,
        ("recovery-evidence", args) => {
            if expected.is_none() {
                return Err(invalid());
            }
            recovery::evidence(&mut client, args)?;
        }
        ("recovery-review" | "recovery-shell", args) if expected.is_some() => {
            recovery::run(&mut client, args, command == "recovery-shell")?;
        }
        ("finish-review", [op, options @ ..]) => reminders::finish(&mut client, op, None, options)?,
        ("finish", [op, token, options @ ..]) => {
            reminders::finish(&mut client, op, Some(token), options)?
        }
        ("describe", [flag, id])
            if flag == "--examples" && id.starts_with("operation:") && expected.is_none() =>
        {
            return Err(invalid());
        }
        ("describe", args) => describe::run(&mut client, args)?,
        ("map", args) => map::run(&mut client, args)?,
        ("gents", [verb, flag, rev])
            if verb == "linked-sessions" && flag == "--layout" && expected.is_some() =>
        {
            gents_link::sessions(&mut client, Revision(rev.parse().map_err(|_| invalid())?))?;
        }
        ("gents", [verb]) if verb == "session-links" && expected.is_some() => {
            gents_link::session_links(&mut client)?;
        }
        ("gents", args @ [verb, ..])
            if matches!(
                verb.as_str(),
                "link-review" | "link" | "linked" | "link-check"
            ) && expected.is_some() =>
        {
            gents_link::run(&mut client, args)?;
        }
        ("gents", args @ [verb, ..])
            if matches!(verb.as_str(), "queue-review" | "queue-move") && expected.is_some() =>
        {
            gents_move::run(&mut client, args)?;
        }
        ("gents", [verb, args @ ..]) if verb == "search-linked" && expected.is_some() => {
            search::prompts::scan(&mut client, args)?
        }
        ("gents", [verb, task, flag, target])
            if verb == "linked-prompt" && flag == "--target" && expected.is_some() =>
        {
            search::prompts::read(&mut client, task, serde_json::from_str(target)?)?
        }
        ("gents", [verb]) if verb == "read-state" => attention::reads::project()?,
        ("gents", [verb, revision])
            if matches!(verb.as_str(), "mark-read" | "mark-unread") && expected.is_some() =>
        {
            attention::reads::change(&mut client, revision, verb == "mark-read")?;
        }
        ("gents", [verb, tasks, flag, rev])
            if verb == "inbox"
                && tasks == "--tasks"
                && flag == "--layout"
                && expected.is_some() =>
        {
            attention::tasks(&mut client, Revision(rev.parse().map_err(|_| invalid())?))?;
        }
        ("gents", [verb, flag])
            if verb == "inbox" && flag == "--delivery" && expected.is_some() =>
        {
            attention::delivery(&mut client, false)?;
        }
        ("gents", [verb, flag, group])
            if verb == "inbox"
                && flag == "--delivery"
                && group == "--by-session"
                && expected.is_some() =>
        {
            attention::delivery(&mut client, true)?;
        }
        ("gents", [verb, flag])
            if verb == "inbox" && flag == "--selected" && expected.is_some() =>
        {
            attention::selected(&mut client)?;
        }
        ("gents", [verb]) if verb == "attention" => attention::project(&mut client)?,
        ("gents", args @ [verb, ..])
            if matches!(verb.as_str(), "snooze" | "restore-question") && expected.is_some() =>
        {
            attention::change(&mut client, args)?;
        }
        ("gents", args) => gents::read(&mut client, args, expected.is_some())?,
        ("events", args) => events::read(&mut client, args, observation.is_some())?,
        ("task-state", [revision]) if expected.is_some() => {
            events::disposition::change(&mut client, revision)?
        }
        ("wait-close", args) => {
            events::wait_close(&mut client, args, observe_wait, expected.is_some())?
        }
        ("tabs", []) => tabs::list(&mut client, tabs::Listing::Tabs, presentation)?,
        ("parked", []) => tabs::list(
            &mut client,
            tabs::Listing::Parked,
            config::Presentation::Public,
        )?,
        ("spaces", []) => spaces::list(&mut client)?,
        ("spaces", [flag, space, rest @ ..]) if flag == "--explain" => {
            spaces::explain(&mut client, space, rest)?
        }
        ("space-plan", args) => spaces::plan(&client, args)?,
        ("space-suggest", []) => spaces::suggest(&mut client)?,
        ("space-submit", [review]) => spaces::submit(&mut client, review)?,
        ("space-drafts", [check, operation]) if check == "check" => {
            spaces::check_draft(&mut client, operation)?;
        }
        ("space-new", args) => spaces::create(&mut client, args)?,
        ("space-rename", args) if expected.is_some() => spaces::rename(&mut client, args)?,
        ("projects", []) => projects::list(&mut client)?,
        ("projects", [flag]) if flag == "--branches" => checkout::branch::catalog(&mut client)?,
        ("projects", [flag]) if flag == "--personal" => projects::organization::list(&mut client)?,
        ("projects", [flag]) if flag == "--checkouts" => {
            projects::organization::checkouts::show(&mut client, None)?
        }
        ("project-checkouts", [action, token])
            if expected.is_some() && matches!(action.as_str(), "preview" | "save") =>
        {
            projects::organization::checkouts::show(&mut client, Some((action == "save", token)))?
        }
        ("project-organize", [id, revision]) => {
            projects::organization::edit(&mut client, id, revision)?
        }
        ("project-visibility" | "project-group", [revision]) => {
            projects::organization::update(&mut client, revision, command == "project-group")?
        }
        ("project-order", [revision]) => projects::organization::order(&mut client, revision)?,
        ("project-board", [revision]) => projects::organization::board(&mut client, revision)?,
        ("files", [id]) => files::list(&mut client, id)?,
        ("files-find", [id]) => files::search(&mut client, id)?,
        ("files-check", [id]) => files::check(&mut client, id)?,
        ("files-current", [id]) => files::snapshot::current(&mut client, id)?,
        ("files-diff", [id, options @ ..]) => {
            files::snapshot::compare(&mut client, id, checkout::staged::Spacing::parse(options)?)?
        }
        ("files-create-review", [id]) if expected.is_some() => {
            create_file::run(&mut client, id, create_file::Mode::Review)?
        }
        ("files-create-inspect", [id, operation, token]) if expected.is_some() => create_file::run(
            &mut client,
            id,
            create_file::Mode::Inspect(operation, token),
        )?,
        ("files-create", [id, operation, token]) if expected.is_some() => {
            create_file::run(&mut client, id, create_file::Mode::Create(operation, token))?
        }
        ("files-read", [id]) => files::preview(&mut client, id)?,
        ("files-read", [id, flag]) if flag == "--photo" => files::photograph(&mut client, id)?,
        ("files-read", [id, flag, parts @ ..])
            if matches!(flag.as_str(), "--archive" | "--archive-member") =>
        {
            files::inspect_archive(&mut client, id, parts, flag == "--archive-member")?
        }
        ("files-read", [id, flag]) => {
            let mode = match flag.as_str() {
                "--bytes" => files::ByteMode::Raw,
                "--table-source" => files::ByteMode::TableSource,
                _ => return Err(invalid()),
            };
            files::bytes(&mut client, id, mode)?
        }
        ("checkout", [id]) => checkout::show(&mut client, id)?,
        (command @ ("working-diff" | "staged-diff"), [id, pin, options @ ..]) => {
            use checkout::staged::{Query, Spacing};
            let spacing = Spacing::parse(options)?;
            let query = if command == "working-diff" {
                Query::WorkingDiff(spacing)
            } else {
                Query::Diff(spacing)
            };
            checkout::staged::show(&mut client, id, pin, query)?
        }
        ("working-read", [id, pin]) => {
            checkout::staged::show(&mut client, id, pin, checkout::staged::Query::WorkingRead)?
        }
        ("working", [id, pin]) => {
            checkout::staged::show(&mut client, id, pin, checkout::staged::Query::Working)?
        }
        ("staged", [id, pin]) => {
            checkout::staged::show(&mut client, id, pin, checkout::staged::Query::Index)?
        }
        ("staged-read", [id, pin]) => {
            checkout::staged::show(&mut client, id, pin, checkout::staged::Query::Blob)?
        }
        ("worktrees", [id]) => {
            checkout::worktrees::run(&mut client, id, checkout::worktrees::Request::List(None))?
        }
        ("worktrees", [id, flag, pin]) if flag == "--checkout" => checkout::worktrees::run(
            &mut client,
            id,
            checkout::worktrees::Request::List(Some(pin)),
        )?,
        ("worktree-review", [id, pin]) => {
            checkout::worktrees::run(&mut client, id, checkout::worktrees::Request::Review(pin))?
        }
        ("route", args) => config::routes::run(&mut client, args)?,
        ("project-review", [path]) => projects::review(&mut client, path)?,
        ("project-review", [path, flag, space]) if flag == "--matches" && expected.is_some() => {
            folder::choices(&mut client, path, space)?
        }
        ("project-repair", args) if expected.is_some() => projects::repair(&mut client, args)?,
        ("project-clone", args) if expected.is_some() => checkout::clone::run(&mut client, args)?,
        ("project-init", args) if expected.is_some() => checkout::init::run(&mut client, args)?,
        ("project-discover", [path, options @ ..]) => {
            projects::discover::run(&mut client, path, options)?
        }
        ("project-import", [path, options @ ..]) => {
            projects::workspace::run(&mut client, path, options)?
        }
        ("project-add", [path, review, options @ ..]) => {
            projects::add(&mut client, path, review, options)?
        }
        ("project-open", [project, space, options @ ..]) => {
            projects::open(&mut client, project, space, options)?
        }
        ("move-review", [tab, revision, destination]) => {
            spaces::review(&mut client, tab, revision, destination)?
        }
        ("move-tabs-review", args) => spaces::review_tabs(&mut client, args)?,
        ("move-tabs", args) => spaces::move_tabs(&mut client, args)?,
        ("split-review", args) => tabs::review_split(&mut client, args)?,
        ("arrange-review", args) => arrange::review(&mut client, args)?,
        ("move-pane-review", args) => transfer::review(&mut client, args)?,
        ("move-pane", args) => transfer::apply(&mut client, args)?,
        ("park-review", [tab, revision]) => tabs::review_park(&mut client, tab, revision)?,
        ("park-tabs-review", args) => tabs::review_park_tabs(&mut client, args)?,
        ("park-tabs", args) => tabs::park_tabs(&mut client, args)?,
        ("saved", []) => tabs::saved(&mut client)?,
        ("health", args) => health::show(&mut client, args)?,
        ("cache", []) => {
            let Outcome::ViewportCache(sample) =
                tabs::checked(&mut client, Action::ViewportCache {})?
            else {
                return Err(invalid());
            };
            println!("{}", serde_json::to_string(&sample)?);
        }
        ("footprint", args)
            if args.is_empty() || matches!(args, [flag] if flag == "--capacity") =>
        {
            let action = if args.is_empty() {
                Action::Footprint {}
            } else {
                Action::Capacity {}
            };
            let sample = tabs::checked(&mut client, action)?;
            if !matches!(
                (args.is_empty(), &sample),
                (true, Outcome::Footprint { .. }) | (false, Outcome::Capacity { .. })
            ) {
                return Err(invalid());
            }
            println!("{}", serde_json::to_string(&sample)?);
        }
        ("pending", []) => println!(
            "{}",
            serde_json::to_string(&tabs::checked(&mut client, Action::Pending {})?)?
        ),
        ("journal", []) => println!(
            "{}",
            serde_json::to_string(&tabs::checked(&mut client, Action::Journal {})?)?
        ),
        ("storage", args) if args.is_empty() || matches!(args, [flag] if flag == "--explain") => {
            let (fault, stage) = tabs::storage_status(&mut client)?;
            let status = Outcome::Storage {
                fault,
                stage: if args.is_empty() { None } else { stage },
            };
            println!("{}", serde_json::to_string(&status)?);
        }
        ("park" | "recover" | "end" | "stop" | "close-pane" | "move" | "arrange", args) => {
            tabs::change(&mut client, command, args)?
        }
        ("managed", [high, max, swap, args @ ..]) => {
            let budget = gentrix_local::scope::budget(high, max, swap)?;
            if !client.supports("run.managed") {
                return Err(io::Error::other("Unsupported: run.managed; no fallback"));
            }
            let (launch, space, wait) = launch(&client, args, None, true)?;
            let operation = launch.operation;
            eprintln!("operation {operation}");
            let target = match client.request(Action::OpenManaged {
                launch,
                space,
                budget,
            })? {
                Outcome::Opened(target) => target,
                Outcome::Refused(Refusal::LaunchFailed) => {
                    return Err(io::Error::other(
                        "LaunchFailed: independent PTY owner, verified user scopes and executable required. No fallback.",
                    ));
                }
                Outcome::Refused(reason) => {
                    if reason == Refusal::Exhausted {
                        tabs::capacity_advice(client.instance(), false);
                    }
                    return Err(io::Error::other(format!("{reason:?}")));
                }
                _ => return Err(invalid()),
            };
            *exit_code = program_wait::opened(&mut client, operation, target, wait)?;
        }
        ("open" | "split", args) => {
            let (placement, project, args) = match (command.as_str(), args) {
                ("open", args) => (None, None, args),
                ("split", [flag, raw, args @ ..]) if flag == "--placement" => {
                    let (placement, project) = tabs::reviewed_placement(&mut client, raw)?;
                    (Some(placement), project, args)
                }
                ("split", [pane, side, revision, args @ ..]) => {
                    let (placement, project) = tabs::placement(&mut client, pane, side, revision)?;
                    (Some(placement), project, args)
                }
                _ => return Err(invalid()),
            };
            let project = project
                .map(|id| projects::resolve(&mut client, id))
                .transpose()?;
            let (launch, space, wait) = launch(&client, args, project.as_ref(), false)?;
            if space.is_some() && placement.is_some() {
                return Err(io::Error::other("A split inherits its tab's space"));
            }
            let operation = launch.operation;
            eprintln!("operation {operation}");
            let target = if let Some(space) = space {
                opened(&mut client, Action::OpenIn { launch, space })?
            } else if let (Some(placement), Some(project)) = (placement, project) {
                opened(
                    &mut client,
                    Action::SplitProject {
                        launch,
                        placement,
                        project,
                    },
                )?
            } else {
                client.open(launch, placement).inspect_err(|e| {
                    if matches!(
                        e.get_ref()
                            .and_then(|e| e.downcast_ref::<gentrix_client::Refused>()),
                        Some(gentrix_client::Refused(Refusal::Exhausted))
                    ) {
                        tabs::capacity_advice(client.instance(), false);
                    }
                })?
            };
            *exit_code = program_wait::opened(&mut client, operation, target, wait)?;
        }
        ("list", []) => match tabs::checked(&mut client, Action::List {})? {
            Outcome::Inventory(list) => println!("{}", serde_json::to_string(&list)?),
            partial @ Outcome::PartialInventory { .. } => print_outcome(partial)?,
            _ => return Err(invalid()),
        },
        ("emergency-stop", args) => tabs::emergency(&mut client, args)?,
        ("emergency-inspect", [keeper, pane, review]) => {
            if !client.supports("run.emergency") {
                return Err(io::Error::other("Unsupported: run.emergency"));
            }
            let keeper = keeper.parse().map_err(io::Error::other)?;
            let pane = pane.parse().map_err(io::Error::other)?;
            let review = review.parse().map_err(io::Error::other)?;
            let outcome = tabs::checked(
                &mut client,
                Action::InspectEmergency {
                    keeper,
                    pane,
                    review,
                },
            )
            .map_err(|e| {
                io::Error::other(format!(
                    "{e}: no verified emergency receipt. Do not assume no signal was sent"
                ))
            })?;
            if !matches!(&outcome, Outcome::Emergency(r) if !r.durable && r.review == review && r.scope.target.pane == pane
                && r.scope.target.instance == client.instance() && client.instance().keeper == keeper)
            {
                return Err(invalid());
            }
            print_outcome(outcome)?;
        }
        ("temporary", []) => {
            let sessions = client.temporaries()?;
            println!(
                "{}",
                serde_json::json!({
                    "instance":client.instance(), "fault":tabs::storage(&mut client)?,
                    "sessions":sessions, "limit":MAX_TEMPORARIES
                })
            );
        }
        ("temporary-open", [boot, keeper, fault, operation, name]) => {
            tabs::temporary(&mut client, boot, keeper, fault, operation, name)?;
        }
        ("receipt", args) => {
            let ([op], Some(instance)) = (args, expected) else {
                return Err(invalid());
            };
            let operation = op.parse().map_err(io::Error::other)?;
            if !client.supports("operation.receipt") {
                return print_outcome(Outcome::Refused(Refusal::Unsupported));
            }
            let result = match client.request(Action::Receipt { operation })? {
                refusal @ Outcome::Refused(_) => return print_outcome(refusal),
                Outcome::Unpublished {} => None,
                Outcome::RecordedRefusal(reason) => Some(Outcome::Refused(reason)),
                outcome => Some(outcome),
            };
            println!(
                "{}",
                serde_json::json!({
                    "instance":instance, "operation":operation,
                    "state":if result.is_some() { "published" } else { "unpublished" },
                    "outcome":result
                })
            );
        }
        ("inspect" | "cancel", [op]) => {
            let operation = op.parse().map_err(io::Error::other)?;
            let action = if command == "inspect" {
                Action::Inspect { operation }
            } else {
                Action::Cancel { operation }
            };
            print_outcome(client.request(action)?)?;
        }
        ("search-output", args) => search::scan(&mut client, args)?,
        ("search-folders", args) => search::folders::scan(&mut client, args)?,
        ("search-blocked", [space, args @ ..]) => search::blocked(&mut client, space, args)?,
        ("search-branches", args) => search::branches(&mut client, args)?,
        ("browse", []) => screen::browse(client, "")?,
        ("browse", [query]) => screen::browse(client, query)?,
        ("search", []) => search::list(&mut client, "")?,
        ("search", [query]) => search::list(&mut client, query)?,
        ("resources", []) => resources::run(&mut client)?,
        ("memory", []) => resources::memory(&mut client, None)?,
        ("pressure", []) => resources::pressure(&mut client, None)?,
        ("pressure", [flag, args @ ..]) if flag == "--alerts" => {
            if expected.is_none() {
                return Err(invalid());
            }
            resources::alerts(&mut client, args)?;
        }
        ("processes", args) => search::processes(&mut client, args)?,
        ("evidence", [task, args @ ..]) => search::evidence(&mut client, task, args)?,
        ("jobs", [id, mode, flag, pin])
            if matches!(mode.as_str(), "--folders" | "--scratch") && flag == "--target" =>
        {
            let Selector::Task(task) = selector(id, false)? else {
                return Err(invalid());
            };
            let target = serde_json::from_str(pin)?;
            if mode == "--scratch" {
                scratch::inspect(&mut client, task, target)?;
            } else {
                folder::inspect(&mut client, task, target)?;
            }
        }
        ("task-references", [id, flag, pin]) if flag == "--target" => {
            let Selector::Task(task) = selector(id, false)? else {
                return Err(invalid());
            };
            let target: Target = serde_json::from_str(pin)?;
            if target.instance != client.instance() {
                return print_outcome(Outcome::Refused(Refusal::Stale));
            }
            match client.request(Action::TaskReferences { task, target })? {
                Outcome::TaskReferences {
                    task: found,
                    target: original,
                    references,
                } if task == found && target == original => {
                    print_private(
                        &serde_json::json!({"task":task, "target":target, "references":references}),
                    )?;
                }
                Outcome::Refused(reason) => return print_outcome(Outcome::Refused(reason)),
                _ => return Err(invalid()),
            }
        }
        ("address", [flag, value]) if flag == "--explain" => {
            if value == "--stdin" {
                placements::explain(&mut client, &output::read_literal()?)?
            } else {
                placements::explain(&mut client, value)?
            }
        }
        ("address", [value, args @ ..]) => {
            let location = if value == "--caller" {
                placements::caller(&mut client)?
            } else {
                client.resolve(selector(value, true)?).map_err(|error| {
                    if value.starts_with("label:") {
                        io::Error::other(format!(
                            "{error}; inspect exact candidates with address --explain label:TEXT"
                        ))
                    } else {
                        error
                    }
                })?
            };
            if !pinned(location.target, args)?.is_empty() {
                return Err(invalid());
            }
            println!("{}", serde_json::to_string(&location)?);
        }
        (_, [pane, options @ ..]) => {
            let lookup = if command == "wait"
                && let Some(value) = pane.strip_prefix("operation:")
            {
                if !observe_wait || expected.is_none() {
                    return Err(invalid());
                }
                program_wait::published(&mut client, value.parse().map_err(io::Error::other)?)
            } else if let Some(value) = pane.strip_prefix("temporary:") {
                let id: PaneId = value.parse().map_err(io::Error::other)?;
                client.temporaries().and_then(|sessions| {
                    sessions
                        .into_iter()
                        .find(|session| session.target.pane == id)
                        .map(|session| session.target)
                        .ok_or_else(|| io::Error::other(gentrix_client::Refused(Refusal::Missing)))
                })
            } else {
                client
                    .resolve(selector(pane, false)?)
                    .map(|location| location.target)
            };
            let report = |error: &io::Error| {
                if observe_wait {
                    report_wait_error(error);
                }
            };
            let target = lookup.inspect_err(report)?;
            let (options, generation) = match command.as_str() {
                "attach" => (pinned(target, options)?, None),
                "key" | "send" | "paste" | "resize" => {
                    let args = pinned(target, options)?;
                    if let [rest @ .., flag, value] = args
                        && flag == "--generation"
                    {
                        if args.len() == options.len() {
                            return Err(io::Error::other("--generation requires --target JSON"));
                        }
                        (rest, Some(revision(value)?))
                    } else {
                        (args, None)
                    }
                }
                _ => (options, None),
            };
            match (command.as_str(), options) {
                ("controls", args) if pinned(target, args)?.is_empty() => {
                    if client.supports("terminal.controls") {
                        let Outcome::Controls(sample) =
                            tabs::checked(&mut client, Action::Controls { target })?
                        else {
                            return Err(invalid());
                        };
                        if sample.target != target {
                            return Err(invalid());
                        }
                        println!("{}", serde_json::to_string(&sample)?);
                        return Ok(());
                    }
                    let status = client.wait(target, 0)?;
                    if status.target != target {
                        return Err(invalid());
                    }
                    // Independent observations, never input authority. Do not
                    // scan the process tree or read terminal text for a grant.
                    let mut data = serde_json::json!({
                        "target":target,"grants":status.grants,"size":status.size,
                        "eof":status.eof,"paste":null,"modes":null
                    });
                    if client.supports("terminal.paste")
                        && let Ok(Outcome::PasteState(paste)) =
                            client.request(Action::PasteStatus { target })
                    {
                        data["paste"] = serde_json::to_value(paste)?;
                    }
                    println!("{data}");
                }
                (name @ ("paste-status" | "ack-paste"), args) => {
                    let action = match (name, pinned(target, args)?) {
                        ("paste-status", []) => Action::PasteStatus { target },
                        ("ack-paste", [value]) => Action::AcknowledgePaste {
                            target,
                            generation: Revision(value.parse().map_err(|_| invalid())?),
                        },
                        _ => return Err(invalid()),
                    };
                    print_outcome(client.request(action)?)?;
                }
                ("pressure", args) if pinned(target, args)?.is_empty() => {
                    resources::pressure(&mut client, Some(target))?;
                }
                ("memory", args) if pinned(target, args)?.is_empty() => {
                    resources::memory(&mut client, Some(target))?;
                }
                ("jobs", args) => {
                    let args = pinned(target, args)?;
                    let action = match args {
                        [] => Action::Processes { target },
                        [flag] if flag == "--foreground" => Action::Processes { target },
                        [flag] if flag == "--resources" => Action::Resources { target },
                        _ => return Err(invalid()),
                    };
                    let resources = matches!(action, Action::Resources { .. });
                    let Outcome::Processes(mut tree) = tabs::checked(&mut client, action)? else {
                        return Err(invalid());
                    };
                    if tree.status.target != target || tree.sample.is_some() != resources {
                        return Err(invalid());
                    }
                    if !resources && !args.is_empty() {
                        search::foreground(&mut tree);
                    }
                    println!("{}", serde_json::to_string(&tree)?);
                }
                ("reports", args) => {
                    let action = match pinned(target, args)? {
                        [] => Action::Reports { target },
                        [flag] if flag == "--timeline" => Action::ReportTimeline { target },
                        [flag] if flag == "--explain" => {
                            return reporter::explain(&mut client, target, false);
                        }
                        [flag, screen] if flag == "--explain" && screen == "--screen" => {
                            return reporter::explain(&mut client, target, true);
                        }
                        [flag] if flag == "--reporter" => {
                            return reporter::inspect(&mut client, target);
                        }
                        _ => return Err(invalid()),
                    };
                    let timeline = matches!(action, Action::ReportTimeline { .. });
                    match client.request(action)? {
                        Outcome::Reports(sample)
                            if !timeline
                                && sample.target == target
                                && sample.osc7501.len() <= REPORT_LIMIT =>
                        {
                            print_private(&sample)?;
                        }
                        Outcome::ReportTimeline(sample)
                            if timeline && completed::valid(&sample, target) =>
                        {
                            print_private(&sample)?;
                        }
                        Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason))?,
                        _ => return Err(invalid()),
                    }
                }
                ("retention", args) => {
                    resources::inspect(&mut client, target, pinned(target, args)?)?;
                }
                ("release-cache", [frame, evictions, flag, json]) if flag == "--target" => {
                    let pin = CachePin {
                        target: serde_json::from_str(json)?,
                        cached_frame: Revision(frame.parse().map_err(|_| invalid())?),
                        evictions: Revision(evictions.parse().map_err(|_| invalid())?),
                    };
                    if pin.target != target {
                        return print_outcome(Outcome::Refused(Refusal::Stale));
                    }
                    match client.request(Action::ReleaseCache(pin))? {
                        Outcome::CacheReleased(result)
                            if result.pin == pin && result.encoded_bytes > 0 =>
                        {
                            println!("{}", serde_json::to_string(&result)?);
                        }
                        Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason))?,
                        _ => return Err(invalid()),
                    }
                }
                ("link", args) => {
                    let [frame, row, column] = pinned(target, args)? else {
                        return Err(invalid());
                    };
                    let cell = LinkCell {
                        target,
                        frame: Revision(frame.parse().map_err(|_| invalid())?),
                        row: row.parse().map_err(|_| invalid())?,
                        column: column.parse().map_err(|_| invalid())?,
                    };
                    match client.link(cell)? {
                        Ok(uri) => print_outcome(Outcome::Link { cell, uri })?,
                        Err(reason) => print_outcome(Outcome::Refused(reason))?,
                    }
                }
                ("history", args) => {
                    let (args, with_cells) = output::cell_option(args);
                    let (frame, start, count) = match pinned(target, args)? {
                        [] => (None, 0, 64),
                        [frame, start, count] => (
                            Some(Revision(frame.parse().map_err(|_| invalid())?)),
                            start.parse().map_err(|_| invalid())?,
                            count.parse().map_err(|_| invalid())?,
                        ),
                        _ => return Err(invalid()),
                    };
                    let mut page = tabs::checked(
                        &mut client,
                        Action::History {
                            target,
                            frame,
                            start,
                            count,
                            styled: false,
                        },
                    )?;
                    // Keep the text-only CLI contract independent of cell transport.
                    if !with_cells && let Outcome::History { rows, .. } = &mut page {
                        for row in rows {
                            row.spans = None;
                        }
                    }
                    println!("{}", serde_json::to_string(&page)?);
                }
                ("terminal", [operation]) => terminal::review(client, target, operation)?,
                ("output-cursor", args) => {
                    let bells = match pinned(target, args)? {
                        [] => false,
                        [option] if option == "--bells" => true,
                        _ => return Err(invalid()),
                    };
                    output::cursor(&mut client, target, bells)?
                }
                ("wait-output", [seconds, args @ ..]) => {
                    output::wait(&mut client, target, seconds, args, observe_wait)
                        .inspect_err(report)?
                }
                (name @ ("command-at" | "output-at"), [frame, flag, json])
                    if flag == "--target" && expected.is_some() =>
                {
                    if serde_json::from_str::<Target>(json)? != target {
                        return print_outcome(Outcome::Refused(Refusal::Stale));
                    }
                    let frame = Revision(frame.parse().map_err(|_| invalid())?);
                    let scope = if name == "command-at" {
                        MarkedScope::Command
                    } else {
                        MarkedScope::Output
                    };
                    match client.marked(target, Some(frame), scope, false)? {
                        Ok(cut) => {
                            #[derive(serde::Serialize)]
                            #[serde(rename_all = "lowercase")]
                            enum Text {
                                Command(String),
                                Output(String),
                            }
                            #[derive(serde::Serialize)]
                            struct Marked {
                                target: Target,
                                frame: Revision,
                                #[serde(flatten)]
                                text: Text,
                            }
                            print_private(&Marked {
                                target,
                                frame,
                                text: match scope {
                                    MarkedScope::Command => Text::Command(cut.into_text()),
                                    MarkedScope::Output => Text::Output(cut.into_text()),
                                },
                            })?;
                        }
                        Err(reason) => print_outcome(Outcome::Refused(reason))?,
                    }
                }
                ("capture", args) => capture::run(&mut client, target, args)?,
                ("wait", [secs, options @ ..]) => {
                    let exit_only = match check_pin(target, options, observe_wait)? {
                        [] => false,
                        [flag] if flag == "--exit" => true,
                        _ => return Err(invalid()),
                    };
                    let timeout = program_wait::timeout(secs)?;
                    let result =
                        program_wait::wait(&mut client, target, timeout, exit_only, observe_wait)
                            .inspect_err(report)?;
                    if child_status {
                        *exit_code = program_wait::code(result)?;
                    }
                }
                ("key", args) => keys::send(client, target, args, generation)?,
                ("send" | "paste", args) => {
                    let paste = command == "paste";
                    let (bracketed, submit) = match args {
                        [] => (false, false),
                        [flag] if paste && flag == "--bracketed" => (true, false),
                        [flag] if paste && flag == "--submit" => (false, true),
                        [mode, flag] if paste && mode == "--bracketed" && flag == "--submit" => {
                            (true, true)
                        }
                        _ => return Err(invalid()),
                    };
                    if submit {
                        if generation.is_none() {
                            return Err(io::Error::other(
                                "--submit requires --generation REV --target JSON",
                            ));
                        }
                        if !client.supports("terminal.submit") {
                            return Err(io::Error::other(
                                "Paste and Enter unavailable on this host; nothing sent",
                            ));
                        }
                    }
                    // Take no writer while stdin can stall. A writer turn during
                    // the read invalidates this observation even after detach.
                    let mut view = client.attach_idle(target, Right::Write, generation)?;
                    let max = if bracketed { PASTE_MAX } else { INPUT_MAX };
                    let mut buf = Vec::new();
                    // Leave one byte beyond the allowed payload and optional
                    // CRLF so an oversized stream cannot look complete.
                    io::stdin()
                        .take(max as u64 + if submit { 3 } else { 1 })
                        .read_to_end(&mut buf)?;
                    if submit {
                        if buf.ends_with(b"\n") {
                            buf.pop();
                            if buf.ends_with(b"\r") {
                                buf.pop();
                            }
                        }
                        if buf.trim_ascii().is_empty() {
                            return Err(io::Error::other("--submit requires nonblank text"));
                        }
                    }
                    if paste {
                        validate_paste(&buf, bracketed).map_err(|_| {
                            io::Error::other("invalid paste length, UTF-8 or control character")
                        })?;
                    } else if buf.is_empty() || buf.len() > max {
                        return Err(io::Error::other("send expects 1 to 16384 bytes"));
                    }
                    view.grant(Right::Write)?;
                    let n = if submit {
                        view.paste_and_enter(&buf, bracketed).map_err(|e| io::Error::other(format!(
                            "Paste and Enter: {e}; inspect the terminal before further input; not retried"
                        )))?
                    } else if paste {
                        view.paste(&buf, bracketed)?
                    } else {
                        view.send(&buf)?
                    };
                    println!("{n}");
                    view.detach()?;
                    if n != buf.len() {
                        return Err(io::Error::other(format!(
                            "only {n} bytes written; suffix not retried"
                        )));
                    }
                }
                ("resize", [cols, rows]) => {
                    let size = Size {
                        cols: cols.parse().map_err(|_| invalid())?,
                        rows: rows.parse().map_err(|_| invalid())?,
                    }
                    .validate()
                    .map_err(|_| invalid())?;
                    let mut view = client.attach_idle(target, Right::Size, generation)?;
                    view.grant(Right::Size)?;
                    println!("{}", serde_json::to_string(&view.resize(size)?)?);
                    view.detach()?;
                }
                ("attach", []) => screen::attach(client, target, false)?,
                ("attach", [flag]) if flag == "--read-only" => {
                    screen::attach(client, target, true)?
                }
                _ => return Err(invalid()),
            }
        }
        _ => return Err(invalid()),
    }
    Ok(())
}
