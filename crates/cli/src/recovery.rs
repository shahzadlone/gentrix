//! Inspect an interrupted task or review a separate, independent host shell.
//! Saved evidence may supply an adopted root, never argv, input or authority.
use super::*;
use serde_json::json;
use sha2::{Digest, Sha256};

mod file;

// A saved leader folder is independent of adoption and checkpoint retention.
// The caller must have inspected the exact binding, not just a task ID.
pub(super) fn folder_file(client: &mut Client, link: &FolderLink) -> io::Result<()> {
    let file = match file::request() {
        Ok(file) => file,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    let folder = &link.entry;
    if file.root.as_ref() != Some(&folder.path) || recovery_folder::check(folder) != "available" {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let sample = match file.observe(&folder.path, folder.identity) {
        Ok(sample) => sample,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if recovery_folder::check(folder) != "available"
        || recovery_folder::saved(client, link.task, link.target)?.as_deref() != Some(link)
    {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&json!({
        "instance":client.instance(),
        "evidence":{"key":{"task":link.task,"target":link.target},"operation":link.operation},
        "file":sample
    }))
}

fn serial(value: &str) -> io::Result<Revision> {
    let serial = Revision(value.parse().map_err(|_| invalid())?);
    if value != serial.0.to_string() {
        return Err(invalid());
    }
    Ok(serial)
}

pub(super) fn find(client: &mut Client, address: &str) -> io::Result<()> {
    let target = if let Some(id) = address.strip_prefix("pane:") {
        RecoveryTarget::Pane(id.parse().map_err(io::Error::other)?)
    } else if let Some(id) = address.strip_prefix("run:") {
        RecoveryTarget::Run(id.parse().map_err(io::Error::other)?)
    } else {
        let Selector::Task(task) = selector(address, false)? else {
            return Err(invalid());
        };
        return lookup(
            client,
            "layout.find_task",
            Action::FindRecovery(task),
            |key| key.task == task,
        );
    };
    lookup(
        client,
        "layout.find_target",
        Action::FindRecoveryTarget(target),
        |key| target.matches(key.target),
    )
}

fn lookup(
    client: &mut Client,
    capability: &str,
    action: Action,
    matches: impl Fn(InterruptedKey) -> bool,
) -> io::Result<()> {
    if !client.supports(capability) {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let (key, earlier, fallback) = match client.request(action)? {
        Outcome::RecoveryMatch {
            key,
            earlier,
            history_fallback,
        } if matches(key) && key.target.instance != client.instance() => {
            (key, earlier, history_fallback)
        }
        Outcome::Refused(reason) => return print_outcome(Outcome::Refused(reason)),
        _ => return Err(invalid()),
    };
    // Selection does not authorize following the task to another cut.
    let request = if earlier {
        Action::EarlierLayout {
            serial: key.serial,
            instance: key.target.instance,
        }
    } else {
        Action::Saved {}
    };
    match client.request(request)? {
        Outcome::Saved(Some(cut))
            if cut.serial == key.serial
                && cut.layout.instance == key.target.instance
                && cut
                    .layout
                    .tasks
                    .iter()
                    .any(|b| b.task == key.task && b.run == key.target.run)
                && (cut
                    .layout
                    .tabs
                    .iter()
                    .flat_map(Tab::targets)
                    .any(|t| t == key.target)
                    || cut.layout.closed.iter().any(|p| p.target == key.target)) =>
        {
            print_private(
                &json!({"instance":client.instance(), "checkpoint":cut, "match":key,
                "earlier":earlier, "historyFallback":fallback, "readOnly":true}),
            )
        }
        Outcome::Saved(_) => print_outcome(Outcome::Refused(Refusal::Stale)),
        Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason)),
        _ => Err(invalid()),
    }
}

pub(super) fn history(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [generation, boot, keeper, options @ ..] = args else {
        return Err(invalid());
    };
    let remember = match options {
        [] => false,
        [flag] if flag == "--remember" => true,
        _ => return Err(invalid()),
    };
    let serial = serial(generation)?;
    let instance = Instance {
        boot: boot.parse().map_err(io::Error::other)?,
        keeper: keeper.parse().map_err(io::Error::other)?,
    };
    if !client.supports("layout.earlier") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    match client.request(Action::EarlierLayout { serial, instance })? {
        Outcome::Saved(Some(cut))
            if cut.serial == serial
                && cut.layout.instance == instance
                && instance != client.instance() =>
        {
            let focus = if remember {
                focus::project(
                    focus::load(),
                    &cut.layout,
                    &cut.later,
                    &cut.observed_exits,
                    &cut.observed_losses,
                    None,
                )
            } else {
                None
            };
            print_private(
                &json!({"instance":client.instance(), "checkpoint":cut, "recoveryFocus":focus, "readOnly":true}),
            )
        }
        Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason)),
        _ => Err(invalid()),
    }
}

pub(super) fn evidence(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [task, generation, options @ .., flag, exact] = args else {
        return Err(invalid());
    };
    let Selector::Task(task) = selector(task, false)? else {
        return Err(invalid());
    };
    let serial = serial(generation)?;
    if flag != "--target" {
        return Err(invalid());
    }
    let key = InterruptedKey {
        task,
        target: serde_json::from_str(exact)?,
        serial,
    };
    let (request, options) = match options {
        [flag, rest @ ..] if flag == "--earlier" => {
            if !client.supports("layout.earlier") {
                return print_outcome(Outcome::Refused(Refusal::Unsupported));
            }
            (
                Action::EarlierEvidence as fn(InterruptedKey) -> Action,
                rest,
            )
        }
        _ => (Action::Interrupted as fn(InterruptedKey) -> Action, options),
    };
    let check = match options {
        [] => None,
        [mode, id] if mode == "--file" => {
            let id: ProjectId = id.parse().map_err(io::Error::other)?;
            match file::request() {
                Ok(check) => Some((id, check)),
                Err(reason) => return print_outcome(Outcome::Refused(reason)),
            }
        }
        _ => return Err(invalid()),
    };
    let record = match client.request(request(key))? {
        Outcome::Interrupted(record)
            if record.key == key && key.target.instance != client.instance() =>
        {
            record
        }
        Outcome::Refused(reason) => return print_outcome(Outcome::Refused(reason)),
        _ => return Err(invalid()),
    };
    if let Some((id, check)) = check {
        if record.project != Some(id) {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
        let project = projects::resolve(client, id)?;
        let file = match check.observe(&project.root, project.identity) {
            Ok(result) => result,
            Err(reason) => return print_outcome(Outcome::Refused(reason)),
        };
        // A repair can preserve both the project ID and the checkpoint.
        // Recheck the catalog binding as well as the file and checkpoint.
        if projects::resolve(client, id)? != project {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
        return match client.request(request(key))? {
            Outcome::Interrupted(fresh) if fresh == record => print_private(&json!({
                "instance":client.instance(), "evidence":record, "file":file
            })),
            Outcome::Refused(reason) => print_outcome(Outcome::Refused(reason)),
            _ => print_outcome(Outcome::Refused(Refusal::Stale)),
        };
    }
    // Directory lookup is a separate observation on this machine. Never
    // walk a project or run setup on the catalog writer or at startup.
    let mut root_state = None;
    let mut root = None;
    if let Some(id) = record.project {
        root_state = Some("unavailable");
        if client.supports("project.inspect")
            && let Ok(project) = projects::resolve(client, id)
        {
            root_state = Some(gentrix_local::project::state(&project));
            root = Some(project.root);
        }
    }
    let requests = describe::observe::references(client, &record);
    print_private(
        &json!({"instance":client.instance(), "evidence":record, "rootState":root_state, "root":root, "requests":requests}),
    )
}

pub(super) fn run(client: &mut Client, args: &[String], apply: bool) -> io::Result<()> {
    let [task, serial, action @ .., flag, exact] = args else {
        return Err(invalid());
    };
    let Selector::Task(task) = selector(task, false)? else {
        return Err(invalid());
    };
    let (operation, confirmation, options) = match (apply, action) {
        (false, options) => (Client::operation_id()?, None, options),
        (true, [id, token, options @ ..]) => (
            id.parse().map_err(io::Error::other)?,
            Some(token.as_str()),
            options,
        ),
        _ => return Err(invalid()),
    };
    let (budget, rest) = folder::managed_options(client, options)?;
    if !rest.is_empty() || flag != "--target" {
        return Err(invalid());
    }
    let selection = (serde_json::from_str(exact)?, serial.as_str());
    match prepare(
        client,
        task,
        operation,
        Some(selection),
        confirmation,
        budget,
    )? {
        Plan::Review(report) => print_private(&report),
        Plan::Launch(request, review, _) => reminders::dispatch(client, *request, task, &review),
    }
}

enum Plan {
    Review(serde_json::Value),
    Launch(Box<Allocation>, String, ShellProbe),
}

// A reminder carries the original review digest and source task, not a path
// or a command. Derive its exact target again only from the current saved tree.
pub(super) fn finish_request(
    client: &mut Client,
    task: TaskId,
    operation: OperationId,
    review: &str,
    budget: Option<MemoryBudget>,
) -> io::Result<(Box<Allocation>, ShellProbe)> {
    match prepare(client, task, operation, None, Some(review), budget)? {
        Plan::Launch(request, _, probe) => Ok((request, probe)),
        Plan::Review(_) => Err(invalid()),
    }
}

fn prepare(
    client: &mut Client,
    task: TaskId,
    operation: OperationId,
    selection: Option<(Target, &str)>,
    confirmation: Option<&str>,
    budget: Option<MemoryBudget>,
) -> io::Result<Plan> {
    let instance = client.instance();
    let stale = || {
        io::Error::other("Stale recovery evidence. Inspect Operations before starting new work.")
    };
    let Outcome::Saved(Some(saved)) = tabs::checked(client, Action::Saved {})? else {
        return Err(stale());
    };
    let binding = saved
        .layout
        .tasks
        .iter()
        .find(|b| b.task == task)
        .ok_or_else(stale)?;
    let target = saved
        .layout
        .tabs
        .iter()
        .filter(|tab| tab.end.is_none())
        .flat_map(Tab::targets)
        .find(|t| t.run == binding.run)
        .ok_or_else(stale)?;
    if saved.layout.instance == instance
        || target.instance != saved.layout.instance
        || selection.is_some_and(|(expected, serial)| {
            expected != target || saved.serial.0.to_string() != serial
        })
        || saved.later.iter().any(|decision| decision.target == target)
        || saved
            .observed_losses
            .iter()
            .any(|loss| loss.target == target)
        || saved
            .observed_exits
            .iter()
            .any(|fact| fact.target == target)
    {
        return Err(stale());
    }
    let (live, _) = tabs::tabs(client)?;
    if live.instance != instance || !live.tabs.is_empty() || !live.spaces.is_empty() {
        return Err(stale());
    }
    let mut report = json!({
        "task":task, "target":target, "serial":saved.serial, "fallback":saved.fallback,
        "instance":instance, "space":live.space, "layout":live.revision, "project":binding.project,
    });
    let blocked = |mut report: serde_json::Value, reason: &str| {
        if confirmation.is_some() {
            return Err(io::Error::other(format!("{reason}. Nothing requested.")));
        }
        report["blocked"] = reason.into();
        Ok(Plan::Review(report))
    };
    if !client.supports("layout.folder") {
        return blocked(report, "This node cannot verify saved folder references");
    }
    let folder = recovery_folder::saved(client, task, target)?;
    if let Some(link) = &folder {
        if link.project != binding.project {
            return Err(stale());
        }
        let state = recovery_folder::check(&link.entry);
        report["folderState"] = state.into();
        report["cwd"] = link.entry.path.as_str().into();
        if state != "available" {
            return blocked(
                report,
                "Saved working folder not verified. No Home substitution",
            );
        }
    }
    let project = if let Some(id) = binding.project {
        if budget.is_some() && folder::require_project(client, false).is_err() {
            return blocked(
                report,
                "This keeper cannot start a capped project shell. No uncapped fallback",
            );
        }
        let root = projects::resolve(client, id)?;
        if folder.as_ref().is_some_and(|link| {
            link.entry.path != root.root || link.entry.identity != root.identity
        }) {
            return blocked(
                report,
                "Saved working folder differs from the project root. No folder substitution",
            );
        }
        let state = gentrix_local::project::state(&root);
        report["rootState"] = state.into();
        report["cwd"] = root.root.as_str().into();
        if state != "available" {
            return blocked(
                report,
                "Original project root not verified. No Home substitution",
            );
        }
        Some(root)
    } else {
        None
    };
    if !client.supports("layout.losses") {
        return blocked(
            report,
            "This node cannot verify recorded terminal owner losses",
        );
    }
    if !client.supports("layout.exits") {
        return blocked(report, "This node cannot verify recorded leader exits");
    }
    if !client.supports("layout.later") {
        return blocked(
            report,
            "This node cannot check later stop and removal decisions",
        );
    }
    if !client.supports("operation.finish") {
        return blocked(report, "This keeper cannot verify a reviewed launch");
    }
    if !client.supports("shell.first_slot") {
        return blocked(
            report,
            "This keeper cannot exclude competing first launches",
        );
    }
    let Ok(policy) = config::workspace() else {
        return blocked(report, "Profile invalid or unavailable");
    };
    if policy["environment"] != "Host" || policy["startup"] != "Plain shell" {
        return blocked(
            report,
            "Requires Host and Plain shell in the active profile",
        );
    }
    let mut launch = match tabs::home_shell(instance, operation) {
        Ok(launch) => launch,
        Err(_) if shell().is_err() => {
            report["shell"] = shell_probe(None).info();
            return blocked(report, "SHELL must be an absolute UTF-8 program path");
        }
        Err(_) => return blocked(report, "Home folder unavailable"),
    };
    let directory = if let Some(root) = &project {
        launch.cwd.clone_from(&root.root);
        None
    } else if let Some(link) = &folder {
        launch.cwd.clone_from(&link.entry.path);
        Some(link.entry.identity)
    } else {
        if !launch.cwd.starts_with('/') {
            return blocked(report, "No absolute Home folder");
        }
        let Ok(home) = folder::Folder::resolve(client, &launch.cwd) else {
            return blocked(report, "Home folder could not be pinned");
        };
        home.apply(&mut launch);
        Some(home.identity)
    };
    let request = Allocation {
        launch,
        origin: ShellOrigin::Manual,
        space: live.space,
        layout: live.revision,
        placement: None,
        project,
        directory,
        scratch: None,
        budget,
    };
    if request.validate().is_err()
        || request.launch.program.chars().any(|c| {
            c.is_control() || matches!(c, '\u{2028}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
        })
    {
        return blocked(report, "Invalid host shell path");
    }
    let probe = shell_probe(Some(&request.launch.program));
    report["shell"] = probe.info();
    let Some(file) = &probe.file else {
        report["program"] = request.launch.program.into();
        return blocked(
            report,
            "Host shell unavailable. No substitute shell requested",
        );
    };
    let scope = (
        "gentrix.v2.recovery-shell",
        &report["shell"],
        file,
        task,
        target,
        saved.serial,
        saved.saved_unix_ms,
        saved.fallback,
        saved.layout.revision,
        &folder,
        &policy,
        &request,
    );
    let review = format!("{:x}", Sha256::digest(serde_json::to_vec(&scope)?));
    if confirmation.is_some_and(|token| token != review) {
        return Err(stale());
    }
    // The same non-mutating admission check used by Finish verifies both
    // owners, the available slot, directory identity and placement revision.
    reminders::verify_absence(client, &request)?;
    if confirmation.is_some() {
        return Ok(Plan::Launch(Box::new(request), review, probe));
    }
    if let Some(budget) = budget {
        report["budget"] = json!(budget);
    }
    report["operation"] = json!(operation);
    report["review"] = review.into();
    report["program"] = request.launch.program.into();
    report["cwd"] = request.launch.cwd.into();
    report["args"] = json!(request.launch.args);
    report["environment"] = "Host".into();
    report["startup"] = "Plain shell".into();
    Ok(Plan::Review(report))
}
