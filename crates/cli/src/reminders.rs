//! Device-local bookmarks, not a second operation journal. A fingerprint
//! can reject changed launch inputs, never reproduce them or prove absence.
use super::*;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::HashSet;

const LIMIT: usize = 128;

#[derive(Clone, Copy)]
pub(super) enum Startup {
    Plain,
    Remember,
    Announce,
}

impl Startup {
    pub(super) fn parse(args: &[String]) -> (Self, &[String]) {
        match args {
            [save, flag, rest @ ..] if save == "--remember" && flag == "--announce" => {
                (Self::Announce, rest)
            }
            [save, rest @ ..] if save == "--remember" => (Self::Remember, rest),
            _ => (Self::Plain, args),
        }
    }

    pub(super) fn remembers(self) -> bool {
        !matches!(self, Self::Plain)
    }

    pub(super) fn report(
        self,
        operation: OperationId,
        instance: Instance,
        space: SpaceId,
        kind: &'static str,
    ) -> io::Result<()> {
        if matches!(self, Self::Announce) {
            announce(operation, instance, space, kind)
        } else {
            eprintln!("startup operation {operation}");
            Ok(())
        }
    }
}

// Only after private publication, before dispatch. This identifies a request,
// not a target, receipt, or permission to write to a terminal.
fn announce(
    operation: OperationId,
    instance: Instance,
    space: SpaceId,
    kind: &'static str,
) -> io::Result<()> {
    let line = serde_json::json!({"launchPending": {
        "operation": operation, "instance": instance, "space": space, "kind": kind
    }});
    let mut stderr = io::stderr().lock();
    writeln!(stderr, "{line}")?;
    stderr.flush()
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Reminder {
    operation: OperationId,
    instance: Instance,
    space: SpaceId,
    layout: Revision,
    placement: Option<Placement>,
    project: Option<ProjectId>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    proof: Option<Proof>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Proof {
    origin: ShellOrigin,
    fingerprint: String,
}

// Older desktops can still inspect and dismiss these reminders. Their
// untagged home-shell fingerprint can never authorize a directory launch.
const DIRECTORY: &str = "directory:";
// Older readers can inspect and dismiss a tagged reminder, but cannot
// mistake an interrupted-layout review for an ordinary manual allocation.
const RECOVERY: &str = "recovery:";
const MANUAL: &str = "manual:";
const SCRATCH: &str = "scratch:";
// Keep the v1 book readable by older clients. Their untagged fingerprint
// check cannot complete a managed request as a plain shell.
const MANAGED: &str = "managed:";

impl Proof {
    fn scope(&self) -> &str {
        self.fingerprint
            .strip_prefix(DIRECTORY)
            .unwrap_or(&self.fingerprint)
    }

    fn budget(&self) -> io::Result<(Option<MemoryBudget>, &str)> {
        let scope = self.scope();
        let Some(tag) = scope.strip_prefix(MANAGED) else {
            return Ok((None, scope));
        };
        let mut fields = tag.splitn(4, ':');
        let [Some(high), Some(max), Some(swap), Some(digest)] =
            [fields.next(), fields.next(), fields.next(), fields.next()]
        else {
            return Err(io::Error::other("Damaged managed launch reminder"));
        };
        Ok((Some(gentrix_local::scope::budget(high, max, swap)?), digest))
    }

    fn scratch(scope: &str) -> io::Result<(Option<OperationId>, &str)> {
        let Some(suffix) = scope.strip_prefix(SCRATCH) else {
            return Ok((None, scope));
        };
        let (id, digest) = suffix.split_once(':').ok_or_else(invalid)?;
        Ok((Some(id.parse().map_err(io::Error::other)?), digest))
    }

    fn recovery(scope: &str) -> Option<(TaskId, &str)> {
        let (task, digest) = scope.strip_prefix(RECOVERY)?.split_once(':')?;
        Some((task.parse().ok()?, digest))
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    v1: Vec<Reminder>,
}

struct Store {
    record: private::Record,
    book: Book,
}

impl Store {
    fn open() -> io::Result<Self> {
        let record = private::REMINDERS.open()?;
        let book = record.read()?.unwrap_or(Book { v1: Vec::new() });
        let mut seen = HashSet::new();
        if book.v1.len() > LIMIT
            || book.v1.iter().any(|r| {
                !seen.insert(r.operation)
                    || r.placement.is_some_and(|p| p.anchor.instance != r.instance)
            })
        {
            return Err(io::Error::other(
                "Private reminders are damaged or unsupported; no changes made",
            ));
        }
        Ok(Self { record, book })
    }

    fn publish(&self) -> io::Result<()> {
        self.record.publish(&self.book)
    }

    fn save(reminder: Reminder) -> io::Result<()> {
        let mut store = Self::open()?;
        if store.book.v1.len() == LIMIT {
            return Err(io::Error::other(
                "Private reminders full. Review Operations before opening another terminal.",
            ));
        }
        if store
            .book
            .v1
            .iter()
            .any(|r| r.operation == reminder.operation)
        {
            return Err(io::Error::other("Duplicate operation"));
        }
        store.book.v1.push(reminder);
        store.publish()
    }
}

pub(super) fn local(args: &[String]) -> io::Result<()> {
    match args {
        [] => {
            let reminders = Store::open()?
                .book
                .v1
                .into_iter()
                .map(|mut reminder| {
                    let proof = reminder.proof.take();
                    let mut entry = serde_json::json!(reminder);
                    if let Some(proof) = proof {
                        let (budget, scope) = proof.budget()?;
                        if let Some(budget) = budget {
                            entry["budget"] = serde_json::json!(budget);
                        }
                        if proof.fingerprint.starts_with(DIRECTORY) {
                            entry["needsDirectory"] = true.into();
                        }
                        if let (Some(id), _) = Proof::scratch(scope)? {
                            entry["scratch"] = serde_json::json!(id);
                        }
                        if let Some((task, _)) = Proof::recovery(scope) {
                            entry["recoveryTask"] = serde_json::json!(task);
                        }
                    }
                    Ok(entry)
                })
                .collect::<io::Result<Vec<_>>>()?;
            println!("{}", serde_json::json!({"reminders":reminders}));
        }
        [command] if command == "count" => {
            let count = Store::open()?.book.v1.len();
            println!("{}", serde_json::json!({"count":count}));
        }
        [command, id, boot, keeper] if command == "dismiss" => {
            let operation: OperationId = id.parse().map_err(io::Error::other)?;
            let instance = Instance {
                boot: boot.parse().map_err(io::Error::other)?,
                keeper: keeper.parse().map_err(io::Error::other)?,
            };
            dismiss(operation, instance)?;
            println!("{}", serde_json::json!({"dismissed":operation}));
        }
        _ => return Err(invalid()),
    }
    Ok(())
}

pub(super) fn dismiss(operation: OperationId, instance: Instance) -> io::Result<()> {
    let mut store = Store::open()?;
    let Some(index) = store
        .book
        .v1
        .iter()
        .position(|r| r.operation == operation && r.instance == instance)
    else {
        return Err(io::Error::other("No matching reminder"));
    };
    store.book.v1.remove(index);
    store.publish()
}

fn fingerprint(request: &Allocation, shell: &ShellProbe) -> io::Result<String> {
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &("gentrix.v2.allocation", request, shell))?;
    Ok(format!("{:x}", hash.finalize()))
}

// Preserve the observation used to approve the request, even when a space
// creation or a private reminder write separates that check from dispatch.
enum Approval<'a> {
    Host(Option<ShellProbe>),
    Recovery(TaskId, &'a str),
}

/// Save before sending. A draining pre-finish keeper still understands
/// ordinary opens, but its reminders can only be inspected or dismissed.
pub(super) fn remember(
    client: &Client,
    request: Allocation,
    shell: Option<ShellProbe>,
) -> io::Result<Action> {
    remember_as(client, request, Approval::Host(shell))
}

fn remember_as(client: &Client, request: Allocation, approval: Approval<'_>) -> io::Result<Action> {
    if request.budget.is_some() {
        folder::require_managed(client)?;
        if request.project.is_some() {
            folder::require_project(client, request.placement.is_some())?;
        }
        if !client.supports("operation.finish") {
            return Err(io::Error::other(
                "Unsupported managed request. No uncapped fallback.",
            ));
        }
    }
    let proof = if client.supports("operation.finish") {
        let mut fingerprint = match approval {
            Approval::Recovery(task, token) => format!("{RECOVERY}{task}:{token}"),
            Approval::Host(shell) => {
                let probe = shell.unwrap_or_else(|| shell_probe(Some(&request.launch.program)));
                let mut digest = fingerprint(&request, &probe)?;
                if request.origin == ShellOrigin::Manual
                    && request.placement.is_none()
                    && (request.project.is_some() || request.directory.is_some())
                {
                    digest.insert_str(0, MANUAL);
                }
                digest
            }
        };
        if let Some(id) = request.scratch {
            fingerprint = format!("{SCRATCH}{id}:{fingerprint}");
        }
        if let Some(budget) = request.budget {
            fingerprint = format!(
                "{MANAGED}{}:{}:{}:{fingerprint}",
                budget.high.0 >> 20,
                budget.max.0 >> 20,
                budget.swap.0 >> 20
            );
        }
        if request.directory.is_some() {
            fingerprint.insert_str(0, DIRECTORY);
        }
        Some(Proof {
            origin: request.origin,
            fingerprint,
        })
    } else {
        None
    };
    let reviewed = proof.is_some();
    Store::save(Reminder {
        operation: request.launch.operation,
        instance: request.launch.instance,
        space: request.space,
        layout: request.layout,
        placement: request.placement,
        project: request.project.as_ref().map(|p| p.id),
        proof,
    })?;
    if reviewed {
        return Ok(Action::Allocation {
            request: Box::new(request),
            check: false,
        });
    }
    let Allocation {
        launch,
        placement,
        space,
        project,
        origin,
        ..
    } = request;
    Ok(match (placement, project) {
        (Some(placement), Some(project)) => Action::SplitProject {
            launch,
            placement,
            project,
        },
        (None, Some(project)) => Action::OpenProject {
            launch,
            space,
            project,
        },
        (Some(placement), None) => Action::Split { launch, placement },
        (None, None) if origin == ShellOrigin::Initial => Action::Initialize(launch),
        (None, None) => Action::OpenIn { launch, space },
    })
}

pub(super) fn initial_waiting(instance: Instance) -> io::Result<bool> {
    Ok(Store::open()?.book.v1.into_iter().any(|r| {
        r.instance == instance && r.proof.is_some_and(|p| p.origin == ShellOrigin::Initial)
    }))
}

fn original(operation: OperationId, instance: Instance) -> io::Result<Reminder> {
    Store::open()?
        .book
        .v1
        .into_iter()
        .find(|r| r.operation == operation && r.instance == instance)
        .ok_or_else(|| io::Error::other("No matching reminder on this keeper"))
}

pub(super) fn finish(
    client: &mut Client,
    op: &str,
    review: Option<&str>,
    options: &[String],
) -> io::Result<()> {
    let folder = match options {
        [] => None,
        [flag, path] if flag == "--cwd" => Some(folder::Folder::resolve(client, path)?),
        _ => return Err(invalid()),
    };
    let operation = op.parse().map_err(io::Error::other)?;
    let instance = client.instance();
    let ticket = original(operation, instance)?;
    let proof = ticket
        .proof
        .ok_or_else(|| io::Error::other("Earlier reminder: inspection only"))?;
    let stale = || io::Error::other("Stale launch review. Inspect the original operation.");
    if proof.fingerprint.starts_with(DIRECTORY) && folder.is_none() {
        return Err(io::Error::other(
            "Supply the original starting folder with --cwd PATH. Nothing sent.",
        ));
    }
    if !client.supports("operation.finish") {
        return Err(io::Error::other("Unsupported"));
    }
    let (budget, scope) = proof.budget()?;
    if budget.is_some() {
        folder::require_managed(client)?;
        if ticket.project.is_some() {
            folder::require_project(client, ticket.placement.is_some())?;
        }
    }
    let recovery = Proof::recovery(scope);
    let (request, token, probe) = if let Some((task, digest)) = recovery {
        let (request, probe) = recovery::finish_request(client, task, operation, digest, budget)?;
        if request.origin != proof.origin
            || request.placement != ticket.placement
            || request.layout != ticket.layout
            || request.space != ticket.space
            || request.project.as_ref().map(|p| p.id) != ticket.project
            || request.directory.is_some() != folder.is_some()
            || folder.is_some_and(|f| !f.matches(&request))
        {
            return Err(stale());
        }
        (request, digest, probe)
    } else {
        let (scratch, scope) = Proof::scratch(scope)?;
        if scratch.is_some() && !client.supports("shell.scratch") {
            return Err(io::Error::other(
                "Unsupported scratch origin. Nothing sent.",
            ));
        }
        let expected = scope.strip_prefix(MANUAL);
        // Untagged project/directory reminders on an interrupted desk may
        // predate source binding. They cannot prove which review was used.
        if expected.is_none()
            && proof.origin == ShellOrigin::Manual
            && ticket.placement.is_none()
            && (ticket.project.is_some() || folder.is_some())
            && !matches!(tabs::checked(client, Action::Saved {})?, Outcome::Saved(Some(saved)) if saved.layout.instance == instance)
        {
            return Err(io::Error::other(
                "Earlier recovery reminder: inspection only",
            ));
        }
        let workspace = config::workspace()?;
        if workspace["environment"] != "Host"
            || (proof.origin != ShellOrigin::Manual && workspace["startup"] != "Plain shell")
            || (proof.origin == ShellOrigin::SpaceStartup && workspace["auto_start"] != true)
        {
            return Err(io::Error::other("Startup policy changed. Nothing sent."));
        }
        let mut launch = tabs::home_shell(instance, operation)?;
        let project = ticket
            .project
            .map(|id| projects::resolve(client, id))
            .transpose()?;
        if let Some(p) = &project {
            launch.cwd.clone_from(&p.root);
        }
        if let Some(folder) = &folder {
            folder.apply(&mut launch);
        }
        let request = Box::new(Allocation {
            launch,
            origin: proof.origin,
            space: ticket.space,
            layout: ticket.layout,
            placement: ticket.placement,
            project,
            directory: folder.map(|f| f.identity),
            scratch,
            budget,
        });
        let token = expected.unwrap_or(scope);
        let probe = shell_probe(Some(&request.launch.program));
        if probe.file.is_none() || fingerprint(&request, &probe)? != token {
            return Err(stale());
        }
        verify_absence(client, &request)?;
        (request, token, probe)
    };
    if review.is_some_and(|value| value != token) {
        return Err(stale());
    }
    if review.is_none() {
        let mut report = serde_json::json!({
            "operation":operation, "instance":instance, "review":token,
            "origin":proof.origin, "space":ticket.space, "layout":ticket.layout,
            "placement":ticket.placement, "project":ticket.project,
            "program":request.launch.program, "cwd":request.launch.cwd,
            "args":request.launch.args, "shell":probe.info(),
        });
        if let Some((task, _)) = recovery {
            report["recoveryTask"] = serde_json::json!(task);
        }
        if let Some(budget) = request.budget {
            report["budget"] = serde_json::json!(budget);
        }
        if let Some(id) = request.scratch {
            report["scratch"] = serde_json::json!(id);
        }
        return print_private(&report);
    }
    // Dismissal while reviewing cancels eligibility. Do not hold the
    // private file lock over a dispatch, which may block or lose its reply.
    if original(operation, instance)?
        .proof
        .is_none_or(|p| p.fingerprint != proof.fingerprint)
    {
        return Err(stale());
    }
    eprintln!("operation {operation} · inspect this ID if the result is unknown");
    let result = client.request(Action::Allocation {
        request,
        check: false,
    })?;
    println!("{}", serde_json::to_string(&result)?);
    match result {
        Outcome::Opened(target) if target.instance == instance => Ok(()),
        Outcome::Refused(reason) => {
            if reason == Refusal::Exhausted {
                tabs::capacity_advice(instance, false);
            }
            Err(io::Error::other(format!("{reason:?}")))
        }
        _ => Err(stale()),
    }
}

pub(super) fn verify_absence(client: &mut Client, request: &Allocation) -> io::Result<()> {
    let expected = Outcome::Unreserved {
        operation: request.launch.operation,
        instance: request.launch.instance,
    };
    if tabs::checked(
        client,
        Action::Allocation {
            request: Box::new(request.clone()),
            check: true,
        },
    )? != expected
    {
        return Err(io::Error::other(
            "Stale launch review. Inspect the original operation.",
        ));
    }
    Ok(())
}

fn matches_revision(actual: Revision, text: &str) -> bool {
    !text.starts_with('+')
        && (text.len() == 1 || !text.starts_with('0'))
        && text.parse() == Ok(actual.0)
}

fn stale_placement() -> io::Error {
    io::Error::other("Stale desktop placement. Refresh before opening a terminal.")
}

pub(super) fn split(
    layout: &Layout,
    space: SpaceId,
    pane: &str,
    side: &str,
    expected: &str,
) -> io::Result<(Placement, Option<ProjectId>)> {
    let pane: PaneId = pane.parse().map_err(io::Error::other)?;
    let (tab, anchor) = layout
        .tabs
        .iter()
        .find_map(|t| {
            t.targets()
                .find(|target| target.pane == pane)
                .map(|target| (t, target))
        })
        .ok_or_else(stale_placement)?;
    if tab.space.unwrap_or(layout.space) != space
        || tab.hold.is_some()
        || tab.end.is_some()
        || !matches_revision(tab.revision, expected)
        || anchor.instance != layout.instance
    {
        return Err(stale_placement());
    }
    let binding = layout
        .tasks
        .iter()
        .find(|b| b.run == anchor.run)
        .ok_or_else(stale_placement)?;
    Ok((
        Placement {
            tab: tab.id,
            anchor,
            expected: tab.revision,
            side: tabs::side(side)?,
        },
        binding.project,
    ))
}

pub(super) fn allocate(client: &mut Client, args: &[String]) -> io::Result<()> {
    let (progress, args) = match args {
        [flag, rest @ ..] if flag == "--announce" => (true, rest),
        _ => (false, args),
    };
    let [boot, keeper, space, revision, rest @ ..] = args else {
        return Err(invalid());
    };
    let instance = Instance {
        boot: boot.parse().map_err(io::Error::other)?,
        keeper: keeper.parse().map_err(io::Error::other)?,
    };
    let space: SpaceId = space.parse().map_err(io::Error::other)?;
    if client.instance() != instance {
        return Err(stale_placement());
    }
    let (layout, _) = tabs::tabs(client)?;
    if layout.instance != instance
        || !matches_revision(layout.revision, revision)
        || (layout.space != space && !layout.spaces.iter().any(|s| s.id == space))
    {
        return Err(stale_placement());
    }
    if let [flag, id, review, token] = rest
        && flag == "--program"
        && review == "--review"
    {
        let operation = id.parse().map_err(io::Error::other)?;
        let action = match program_tab::confirm(client, &layout, space, operation, token) {
            Ok(action) => action,
            Err(reason) => return print_outcome(Outcome::Refused(reason)),
        };
        // Keep the original seat for inspection, never enough to replay
        // the command or authorize a substitute shell after a missing ACK.
        let (placement, project, kind) = match &action {
            Action::ProgramSplit(request) => (
                Some(request.placement),
                request.project.as_ref().map(|project| project.id),
                "split",
            ),
            Action::ProgramTab { .. } => (None, None, "tab"),
            _ => return Err(invalid()),
        };
        Store::save(Reminder {
            operation,
            instance,
            space,
            layout: layout.revision,
            placement,
            project,
            proof: None,
        })?;
        return dispatch_open(client, action, operation, instance, space, kind, progress);
    }
    let mut launch = tabs::home_shell(instance, Client::operation_id()?)?;
    let (placement, project) = match rest {
        [] => (None, None),
        [source @ .., review, token] if review == "--review" => {
            let directory = folder::Folder::proposal(client, &layout, space, source)?;
            let probe = directory.verify(&layout, space, &launch.program, token)?;
            return submit(
                client,
                directory.allocate(launch, space, layout.revision),
                Approval::Host(Some(probe)),
                progress,
            );
        }
        [flag, id] | [flag, id, _] if flag == "--project" => {
            (None, Some(id.parse().map_err(io::Error::other)?))
        }
        [pane, side, expected] => {
            let (placement, project) = split(&layout, space, pane, side, expected)?;
            (Some(placement), project)
        }
        _ => return Err(invalid()),
    };
    let binding = project
        .map(|id| projects::resolve(client, id))
        .transpose()?;
    if let Some(root) = &binding {
        if let [flag, _, expected] = rest
            && flag == "--project"
            && *expected != root.root
        {
            return Err(io::Error::other(
                "Stale: project moved. Review the new path before starting a shell.",
            ));
        }
        launch.cwd.clone_from(&root.root);
    }
    submit(
        client,
        Allocation {
            launch,
            origin: ShellOrigin::Manual,
            space,
            layout: layout.revision,
            placement,
            project: binding,
            budget: None,
            directory: None,
            scratch: None,
        },
        Approval::Host(None),
        progress,
    )
}

pub(super) fn dispatch(
    client: &mut Client,
    request: Allocation,
    task: TaskId,
    review: &str,
) -> io::Result<()> {
    submit(client, request, Approval::Recovery(task, review), false)
}

fn submit(
    client: &mut Client,
    request: Allocation,
    approval: Approval<'_>,
    progress: bool,
) -> io::Result<()> {
    let operation = request.launch.operation;
    let instance = request.launch.instance;
    let space = request.space;
    let split = request.placement.is_some();
    let action = remember_as(client, request, approval).map_err(|e| {
        io::Error::other(format!(
            "Cannot save private reminder. Nothing started. {e}"
        ))
    })?;
    dispatch_open(
        client,
        action,
        operation,
        instance,
        space,
        if split { "split" } else { "tab" },
        progress,
    )
}

fn dispatch_open(
    client: &mut Client,
    action: Action,
    operation: OperationId,
    instance: Instance,
    space: SpaceId,
    kind: &'static str,
    progress: bool,
) -> io::Result<()> {
    if progress {
        announce(operation, instance, space, kind)?;
    } else {
        eprintln!("operation {operation} · Check Operations before repeating this request.");
    }
    let target = opened(client, action)?;
    if target.instance != instance {
        return Err(io::Error::other(
            "Stale launch result. Inspect the original operation.",
        ));
    }
    println!(
        "{}",
        serde_json::json!({"operation":operation,"target":target})
    );
    Ok(())
}
