use super::*;

fn duration(value: &str) -> io::Result<Option<u32>> {
    if value == "unlimited" {
        return Ok(None);
    }
    let (digits, scale) = match value.as_bytes().last() {
        Some(b's') => (&value[..value.len() - 1], 1),
        Some(b'm') => (&value[..value.len() - 1], 60),
        Some(b'h') => (&value[..value.len() - 1], 3600),
        _ => (value, 1),
    };
    let seconds = digits
        .parse::<u32>()
        .ok()
        .and_then(|n| n.checked_mul(scale))
        .filter(|n| (1..=2_147_483_647).contains(n));
    seconds
        .map(Some)
        .ok_or_else(|| io::Error::other("expected 1..2147483647 seconds or unlimited"))
}
pub(super) fn tabs(client: &mut Client) -> io::Result<(Layout, Revision)> {
    let (layout, now, _) = snapshot(client)?;
    Ok((layout, now))
}
pub(super) fn snapshot(client: &mut Client) -> io::Result<(Layout, Revision, Vec<Program>)> {
    match checked(client, Action::Tabs {})? {
        Outcome::Tabs {
            layout,
            now_ms,
            unavailable,
        } => Ok((layout, now_ms, unavailable)),
        _ => Err(invalid()),
    }
}
// Keep the refusal and any JSON result intact. A new sample can explain
// current constraints but cannot identify the cause of an earlier refusal.
pub(super) fn capacity_advice(instance: Instance, temporary: bool) {
    let Instance { boot, keeper } = instance;
    eprintln!("Check current slots: gentrix health --limits --instance {boot} {keeper}");
    if !temporary {
        eprintln!("Check journal reserves separately: gentrix journal --instance {boot} {keeper}");
    }
}

pub fn checked(client: &mut Client, action: Action) -> io::Result<Outcome> {
    let layout = matches!(
        action,
        Action::CreateSpace { .. }
            | Action::Initialize(_)
            | Action::OpenProject { .. }
            | Action::OpenIn { .. }
            | Action::SplitProject { .. }
            | Action::Split { .. }
            | Action::ProgramTab { .. }
            | Action::ProgramSplit(_)
            | Action::Allocation { .. }
            | Action::ParkTabs(_)
            | Action::MoveTabs(_)
            | Action::Edit(_)
    );
    match client.request(action)? {
        Outcome::Refused(e) => {
            if layout && e == Refusal::Exhausted {
                capacity_advice(client.instance(), false);
            }
            Err(io::Error::other(format!("{e:?}")))
        }
        outcome => Ok(outcome),
    }
}
pub(super) fn storage(client: &mut Client) -> io::Result<Option<StorageFault>> {
    Ok(storage_status(client)?.0)
}
pub(super) fn storage_status(
    client: &mut Client,
) -> io::Result<(Option<StorageFault>, Option<StorageStage>)> {
    let Outcome::Storage { fault, stage } = checked(client, Action::Storage {})? else {
        return Err(invalid());
    };
    if stage.is_some() && (fault.is_none() || !client.supports("storage.stage")) {
        return Err(invalid());
    }
    Ok((fault, stage))
}
pub(super) fn temporary(
    client: &mut Client,
    boot: &str,
    keeper: &str,
    fault: &str,
    operation: &str,
    name: &str,
) -> io::Result<()> {
    let instance = Instance {
        boot: boot.parse().map_err(io::Error::other)?,
        keeper: keeper.parse().map_err(io::Error::other)?,
    };
    let fault = serde_json::from_value(serde_json::Value::String(fault.into()))?;
    let operation = operation.parse().map_err(io::Error::other)?;
    let refused = |reason: Refusal| {
        println!("{}", serde_json::json!(Outcome::Refused(reason)));
        if reason == Refusal::Exhausted {
            capacity_advice(instance, true);
        }
        io::Error::other(format!("{reason:?}"))
    };
    if instance != client.instance() {
        return Err(refused(Refusal::Stale));
    }
    validate_purpose(name).map_err(refused)?;
    if let Err(reason) = config::check_host(true) {
        eprintln!("{reason}");
        return Err(refused(Refusal::Denied));
    }
    match client.request(Action::TemporaryOpen {
        instance,
        operation,
        fault,
        name: name.into(),
    })? {
        Outcome::Opened(target) if target.instance == instance => {
            println!(
                "{}",
                serde_json::json!(Temporary {
                    operation,
                    target,
                    name: name.into()
                })
            );
            Ok(())
        }
        Outcome::Refused(reason) => Err(refused(reason)),
        _ => Err(refused(Refusal::Unknown)),
    }
}

pub(super) fn home_shell(instance: Instance, operation: OperationId) -> io::Result<Launch> {
    Ok(Launch {
        operation,
        instance,
        program: shell()?,
        cwd: env::var("HOME").map_err(|_| io::Error::other("set HOME"))?,
        args: Vec::new(),
        purpose: None,
        size: Size::DEFAULT,
        cell_pixels: None,
    })
}

pub enum Listing<'a> {
    Desk {
        startup: reminders::Startup,
        directory: Option<&'a folder::Folder>,
    },
    Tabs,
    Existing(Option<&'a folder::Folder>),
    Parked,
}

pub fn list(
    client: &mut Client,
    mode: Listing<'_>,
    presentation: config::Presentation,
) -> io::Result<()> {
    let data = report(client, mode, presentation)?;
    if data.get("directory").is_some() || data.get("initialShell").is_some() {
        return print_private(&data);
    }
    println!("{data}");
    Ok(())
}

fn initialize(
    client: &mut Client,
    layout: &Layout,
    startup: reminders::Startup,
    directory: Option<&folder::Folder>,
    presentation: config::Presentation,
) -> io::Result<serde_json::Value> {
    let workspace = matches!(presentation, config::Presentation::Workspace);
    // A blocked desktop must still reach Settings and the local launcher.
    // This is a fresh observation, not a reservation or a retry on repair.
    let blocked = |client: &mut Client| -> io::Result<serde_json::Value> {
        let mut data = report(client, Listing::Existing(directory), presentation)?;
        data["initialBlocked"] = true.into();
        Ok(data)
    };
    if let Err(reason) = config::check_host(true) {
        return if workspace {
            blocked(client)
        } else {
            Err(reason)
        };
    }
    let id = Client::operation_id()?;
    let launch = home_shell(client.instance(), id);
    let mut checked_shell = None;
    if workspace {
        let program = launch.as_ref().ok().map(|launch| launch.program.as_str());
        if program.is_none() && shell().is_ok() {
            let mut data = blocked(client)?;
            data["initialHomeUnavailable"] = true.into();
            return Ok(data);
        }
        let probe = shell_probe(program);
        if probe.file.is_none() {
            let mut data = blocked(client)?;
            data["initialShell"] = serde_json::json!({"program":program,"shell":probe.info()});
            return Ok(data);
        }
        checked_shell = Some(probe);
    }
    let mut launch = launch?;
    if let Some(folder) = directory {
        folder.apply(&mut launch);
    }
    let remember = startup.remembers();
    let action = if remember || directory.is_some() {
        let request = Allocation {
            launch,
            origin: ShellOrigin::Initial,
            space: layout.space,
            layout: layout.revision,
            placement: None,
            project: None,
            directory: directory.map(|d| d.identity),
            scratch: None,
            budget: None,
        };
        if remember {
            reminders::remember(client, request, checked_shell).map_err(|e| io::Error::other(format!("Cannot save private reminder. No shell requested. Refresh to inspect Operations. {e}")))?
        } else {
            Action::Allocation {
                request: Box::new(request),
                check: false,
            }
        }
    } else {
        Action::Initialize(launch)
    };
    startup.report(id, layout.instance, layout.space, "initial")?;
    match checked(client, action)? {
        Outcome::Opened(target) if target.instance == layout.instance => {
            let mut data = report(client, Listing::Tabs, presentation)?;
            if remember {
                data["allocation"] = serde_json::json!({"operation":id,"target":target});
            }
            Ok(data)
        }
        Outcome::Unchanged {} => {
            // The node confirmed this contender never reserved a launch.
            // A failed read, timeout or missing receipt is not equivalent.
            if remember {
                reminders::dismiss(id, layout.instance)?;
            }
            report(client, Listing::Existing(directory), presentation)
        }
        _ => Err(invalid()),
    }
}

fn report(
    client: &mut Client,
    mode: Listing<'_>,
    presentation: config::Presentation,
) -> io::Result<serde_json::Value> {
    let (mut layout, mut now, mut unavailable) = snapshot(client)?;
    let (mut fault, mut stage) = storage_status(client)?;
    let mut interrupted = None;
    let focus = if matches!(mode, Listing::Desk { startup, .. } if startup.remembers()) {
        focus::load()
    } else {
        Ok(None)
    };
    let temporary_count =
        if !matches!(mode, Listing::Parked) && client.supports("storage.temporary") {
            Some(client.temporaries()?.len())
        } else {
            None
        };
    if matches!(mode, Listing::Parked) {
        layout.tabs.retain(|t| t.hold.is_some());
        unavailable.retain(|p| {
            layout
                .tabs
                .iter()
                .any(|t| t.targets().any(|target| target == p.target))
        });
    } else if layout.tabs.is_empty() && layout.spaces.is_empty() && fault.is_none() {
        match client.request(Action::Saved {})? {
            Outcome::Saved(Some(prior)) if prior.layout.instance != layout.instance => {
                interrupted = Some(prior);
            }
            // Another client may have created the first space or job between
            // observations. Its checkpoint is not an interrupted predecessor.
            Outcome::Saved(Some(_)) => (layout, now, unavailable) = snapshot(client)?,
            Outcome::Saved(None) => {
                if let Listing::Desk { startup, directory } = mode
                    && temporary_count.unwrap_or(0) == 0
                    && !reminders::initial_waiting(layout.instance).map_err(|e| {
                        io::Error::other(format!(
                            "Cannot read private reminders. No shell requested. {e}"
                        ))
                    })?
                    && matches!(focus, Ok(None))
                {
                    return initialize(client, &layout, startup, directory, presentation);
                }
            }
            Outcome::Refused(Refusal::StorageBlocked) => {
                (fault, stage) = storage_status(client)?;
                fault.get_or_insert(StorageFault::Unavailable);
            }
            Outcome::Refused(e) => return Err(io::Error::other(format!("{e:?}"))),
            _ => return Err(invalid()),
        }
    }
    let review: Vec<_> = layout
        .tabs
        .iter()
        .filter(|t| t.hold.is_some_and(|h| h.needs_review(now)))
        .map(|t| t.id)
        .collect();
    let mut report = config::presentation(presentation)?;
    if matches!(presentation, config::Presentation::Workspace) {
        report["guide"] = guide::bootstrap();
    }
    if let Listing::Desk {
        directory: Some(folder),
        ..
    }
    | Listing::Existing(Some(folder)) = mode
    {
        report["directory"] = folder.offer(
            client,
            &layout,
            layout.space,
            fault.is_none()
                && interrupted.is_none()
                && (!layout.tabs.is_empty() || !layout.spaces.is_empty()),
        )?;
    }
    if !report["directory"].is_object()
        && let Some(mark) = focus::project(
            focus,
            interrupted.as_ref().map_or(&layout, |saved| &saved.layout),
            interrupted
                .as_ref()
                .map_or(&[], |saved| saved.later.as_slice()),
            interrupted
                .as_ref()
                .map_or(&[], |saved| saved.observed_exits.as_slice()),
            interrupted
                .as_ref()
                .map_or(&[], |saved| saved.observed_losses.as_slice()),
            interrupted
                .is_none()
                .then_some((&mut *client, &unavailable)),
        )
    {
        report["recoveryFocus"] = mark;
    }
    if !unavailable.is_empty() {
        report["unavailable"] = serde_json::to_value(unavailable)?;
    }
    report["layout"] = serde_json::to_value(layout)?;
    report["nowMs"] = serde_json::to_value(now)?;
    report["needsReview"] = serde_json::to_value(review)?;
    if let Some(count) = temporary_count {
        report["temporaryCount"] = count.into();
    }
    // The index contains only dates, identities and counts. Loading a full
    // displaced layout requires a separate exact selection, even on startup.
    if !matches!(mode, Listing::Parked) && fault.is_none() && client.supports("layout.earlier") {
        match client.request(Action::EarlierLayouts {})? {
            Outcome::EarlierLayouts { entries, fallback } => {
                if !entries.is_empty() || fallback {
                    report["earlierLayouts"] =
                        serde_json::json!({"entries":entries, "fallback":fallback});
                }
            }
            Outcome::Refused(Refusal::Denied | Refusal::Unsupported) => (),
            Outcome::Refused(Refusal::StorageBlocked) => {
                (fault, stage) = storage_status(client)?;
                fault.get_or_insert(StorageFault::Unavailable);
            }
            Outcome::Refused(e) => return Err(io::Error::other(format!("{e:?}"))),
            _ => return Err(invalid()),
        }
    }
    report["storageFault"] = serde_json::to_value(fault)?;
    if let Some(stage) = stage {
        report["storageStage"] = serde_json::to_value(stage)?;
    }
    if let Some(prior) = interrupted {
        report["interrupted"] = serde_json::to_value(prior)?;
    }
    Ok(report)
}
pub fn saved(client: &mut Client) -> io::Result<()> {
    let Outcome::Saved(record) = checked(client, Action::Saved {})? else {
        return Err(invalid());
    };
    let evidence = match &record {
        None => "absent",
        Some(r) if r.layout.instance != client.instance() => "interrupted",
        Some(_) => "same_keeper",
    };
    println!(
        "{}",
        serde_json::json!({"evidence":evidence,"readOnly":true,"checkpoint":record})
    );
    Ok(())
}
pub(super) fn side(value: &str) -> io::Result<Side> {
    match value {
        "left" => Ok(Side::Left),
        "right" => Ok(Side::Right),
        "above" => Ok(Side::Above),
        "below" => Ok(Side::Below),
        _ => Err(invalid()),
    }
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct SplitReview<'a> {
    layout_revision: Revision,
    space: SpaceId,
    task: TaskId,
    project: Option<ProjectId>,
    before: &'a Tab,
    placement: Placement,
    after: SplitPair,
}

// The launch hasn't allocated an occupant. Describe only the pair replacing
// the anchor leaf, not a fictitious Target or a window's private weights.
#[derive(serde::Serialize)]
struct SplitPair {
    revision: Revision,
    axis: &'static str,
    children: [&'static str; 2],
}

pub(super) fn review_split(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [tab, revision, anchor, direction] = args else {
        return Err(invalid());
    };
    let id: TabId = tab.parse().map_err(io::Error::other)?;
    let pane: PaneId = anchor.parse().map_err(io::Error::other)?;
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    let side = side(direction)?;
    if !client.supports("pane.split") {
        return Err(io::Error::other("Unsupported: pane.split"));
    }
    if storage(client)?.is_some() {
        return print_outcome(Outcome::Refused(Refusal::StorageBlocked));
    }
    let (layout, _) = tabs(client)?;
    let stale = || io::Error::other("Stale split anchor; review the original tab again");
    let before = layout.tabs.iter().find(|t| t.id == id).ok_or_else(stale)?;
    let anchor = before
        .targets()
        .find(|t| t.pane == pane)
        .ok_or_else(stale)?;
    let placement = Placement {
        tab: id,
        expected,
        anchor,
        side,
    };
    if let Err(reason) = gentrix_core::layout::check_split(before, placement) {
        return print_outcome(Outcome::Refused(reason));
    }
    let binding = layout
        .tasks
        .iter()
        .find(|b| b.run == anchor.run)
        .ok_or_else(stale)?;
    let after = SplitPair {
        revision: Revision(expected.0 + 1), // check_split checked overflow
        axis: match side {
            Side::Left | Side::Right => "horizontal",
            Side::Above | Side::Below => "vertical",
        },
        children: match side {
            Side::Left | Side::Above => ["new", "anchor"],
            Side::Right | Side::Below => ["anchor", "new"],
        },
    };
    print_private(&SplitReview {
        layout_revision: layout.revision,
        space: before.space.unwrap_or(layout.space),
        task: binding.task,
        project: binding.project,
        before,
        placement,
        after,
    })
}

pub(super) fn reviewed_placement(
    client: &mut Client,
    raw: &str,
) -> io::Result<(Placement, Option<ProjectId>)> {
    let placement: Placement = serde_json::from_str(raw)?;
    if placement.anchor.instance != client.instance() {
        return Err(io::Error::other("Stale: local keeper changed"));
    }
    // Resolve the project binding only. The keeper checks the original tab
    // and revision *after* looking for an existing operation receipt.
    let location = client.resolve(Selector::Pane(placement.anchor.pane))?;
    if location.target != placement.anchor {
        return Err(io::Error::other("Stale terminal target"));
    }
    Ok((placement, location.project))
}

pub fn placement(
    client: &mut Client,
    pane: &str,
    direction: &str,
    revision: &str,
) -> io::Result<(Placement, Option<ProjectId>)> {
    let location = client.resolve(selector(pane, false)?)?;
    let side = side(direction)?;
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    Ok((
        Placement {
            tab: location.tab,
            expected,
            anchor: location.target,
            side,
        },
        location.project,
    ))
}
#[derive(serde::Serialize)]
struct Child {
    pid: u32,
    program: Option<String>,
}

#[derive(serde::Serialize)]
struct ParkMember {
    pane: PaneId,
    pid: u32,
    program: Option<String>,
    exit: Option<i32>,
    writer: bool,
    incomplete: bool,
    descendants: usize,
    children: Vec<Child>,
}

fn park_member(client: &mut Client, target: Target) -> io::Result<ParkMember> {
    let Outcome::Processes(tree) = checked(client, Action::Processes { target })? else {
        return Err(invalid());
    };
    let status = tree.status;
    if status.target != target || target.instance != client.instance() {
        return Err(io::Error::other("Stale terminal identity"));
    }
    if status.grants.size.owner.is_some() {
        return Err(io::Error::other(
            "Release terminal size control before parking",
        ));
    }
    let Outcome::PasteState(paste) = checked(client, Action::PasteStatus { target })? else {
        return Err(invalid());
    };
    if paste.interrupted.is_some() {
        return Err(io::Error::other(
            "Resolve the interrupted paste before parking",
        ));
    }

    // A writer (including an in-flight paste) can drain after confirmation.
    // Never attach or take control here. Names come only from executable
    // basenames, not argv, the terminal title, or the contents of the screen.
    let mut member = ParkMember {
        pane: target.pane,
        pid: status.pid,
        program: None,
        exit: status.exit,
        writer: status.grants.writer.owner.is_some(),
        incomplete: tree.incomplete,
        descendants: 0,
        children: Vec::new(),
    };
    for process in tree.processes {
        if process.pid == status.pid {
            member.program = process.executable;
        } else if !matches!(process.state.as_str(), "Z" | "X" | "x") {
            member.descendants += 1;
            // Keep the preview bounded even for 128 busy terminals.
            if member.children.len() < 4 {
                member.children.push(Child {
                    pid: process.pid,
                    program: process.executable,
                });
            }
        }
    }
    Ok(member)
}

fn review_duration(client: &mut Client) -> io::Result<Option<u32>> {
    if storage(client)?.is_some() {
        return Err(io::Error::other("Storage blocked; cannot park this tab"));
    }
    // Do not ask the desktop to drain writers for an already full journal.
    // Only the actual Park reservation decides a race with another client.
    let Outcome::Journal(budget) = checked(client, Action::Journal {})? else {
        return Err(invalid());
    };
    if budget.ordinary_remaining == 0 {
        return Err(io::Error::other(
            "Journal exhausted; remaining slots protect End and Recover",
        ));
    }
    config::park_seconds()
        .map_err(|_| io::Error::other("Cannot read the parking duration; check the profile"))
}

fn park_members(client: &mut Client, tab: &Tab) -> io::Result<Vec<ParkMember>> {
    tab.targets()
        .map(|target| park_member(client, target))
        .collect()
}

pub fn review_park(client: &mut Client, id: &str, revision: &str) -> io::Result<()> {
    let id: TabId = id.parse().map_err(io::Error::other)?;
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    let current = |client: &mut Client| {
        tabs(client)?
            .0
            .tabs
            .into_iter()
            .find(|tab| tab.id == id && tab.revision == expected)
            .ok_or_else(|| io::Error::other("Stale or unknown tab; refresh and review again"))
    };
    let tab = current(client)?;
    if tab.hold.is_some() || tab.end.is_some() {
        return Err(io::Error::other("Tab is already parked or ended"));
    }
    let seconds = review_duration(client)?;
    let members = park_members(client, &tab)?;
    // A split or hold may have raced the per-terminal observations.
    if current(client)? != tab {
        return Err(io::Error::other("Stale tab; refresh and review again"));
    }
    println!(
        "{}",
        serde_json::json!({"tab":id,"revision":expected,"seconds":seconds,"members":members})
    );
    Ok(())
}

#[derive(serde::Serialize)]
struct ParkTabReview {
    #[serde(flatten)]
    version: TabVersion,
    members: Vec<ParkMember>,
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct ParkTabsReview {
    instance: Instance,
    source: SpaceId,
    layout: Revision,
    seconds: Option<u32>,
    empties_source: bool,
    tabs: Vec<ParkTabReview>,
}

pub(super) fn review_park_tabs(client: &mut Client, args: &[String]) -> io::Result<()> {
    let (pin, args) = spaces::review_source(args)?;
    let versions = spaces::tab_set(client, "tab.park_many", args)?;
    let (layout, _) = tabs(client)?;
    let seconds = review_duration(client)?;
    let (source, empties_source, reviewed) =
        spaces::review_selection(&layout, &versions, pin, |version, tab| {
            Ok(ParkTabReview {
                version: *version,
                members: park_members(client, tab)?,
            })
        })?;
    // An unrelated edit can change whether this selection empties its space.
    let (current, _) = tabs(client)?;
    if layout.instance != client.instance()
        || current.instance != layout.instance
        || current.revision != layout.revision
    {
        return Err(io::Error::other("Stale layout; refresh and review again"));
    }
    let review = ParkTabsReview {
        instance: layout.instance,
        source,
        layout: layout.revision,
        seconds,
        empties_source,
        tabs: reviewed,
    };
    println!("{}", serde_json::to_string(&review)?);
    Ok(())
}

pub(super) fn park_tabs(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [source, layout, value, options @ ..] = args else {
        return Err(invalid());
    };
    let (operation, pairs) = operation(options)?;
    let request = ParkTabs {
        operation,
        instance: client.instance(),
        source: source.parse().map_err(io::Error::other)?,
        layout: Revision(layout.parse().map_err(|_| invalid())?),
        seconds: duration(value)?,
        tabs: spaces::tab_set(client, "tab.park_many", pairs)?,
    };
    // Never refresh the layout or duration on a retry of a reviewed operation.
    eprintln!("operation {operation}");
    let outcome = checked(client, Action::ParkTabs(request.clone()))?;
    let Outcome::ParkedTabs(receipt) = &outcome else {
        return Err(invalid());
    };
    let hold = receipt.hold;
    let deadline_matches = match (request.seconds, hold.deadline_ms) {
        (None, None) => true,
        (Some(seconds), Some(deadline)) => {
            deadline.0.checked_sub(hold.accepted_ms.0) == Some(u64::from(seconds) * 1000)
        }
        _ => false,
    };
    if receipt.instance != request.instance
        || receipt.source != request.source
        || hold.operation != operation
        || hold.seconds != request.seconds
        || !deadline_matches
        || !spaces::versions_advanced(request.layout, &request.tabs, receipt.layout, &receipt.tabs)
    {
        return Err(io::Error::other(
            "Unexpected park receipt; inspect the operation",
        ));
    }
    println!("{}", serde_json::to_string(&outcome)?);
    Ok(())
}

pub(super) fn emergency(client: &mut Client, args: &[String]) -> io::Result<()> {
    use std::io::{BufRead, IsTerminal, Write};
    if !client.supports("run.emergency") {
        return Err(io::Error::other("Unsupported: run.emergency"));
    }
    if !io::stdin().is_terminal() || !io::stderr().is_terminal() {
        return Err(io::Error::other(
            "Emergency stop needs an interactive terminal; cancelled",
        ));
    }
    let scope = match args {
        [temporary] => {
            let pane: PaneId = temporary
                .strip_prefix("temporary:")
                .ok_or_else(invalid)?
                .parse()
                .map_err(io::Error::other)?;
            let session = client
                .temporaries()?
                .into_iter()
                .find(|s| s.target.pane == pane)
                .ok_or_else(|| io::Error::other("Missing temporary terminal"))?;
            eprintln!(
                "Temporary shell {:?} · launch {}",
                session.name, session.operation
            );
            EmergencyTarget {
                target: session.target,
                tab: None,
                hold: None,
            }
        }
        [tab, revision, id] => {
            let tab = TabVersion {
                tab: tab.parse().map_err(io::Error::other)?,
                revision: Revision(revision.parse().map_err(|_| invalid())?),
            };
            let id: PaneId = id.parse().map_err(io::Error::other)?;
            let (layout, _) = tabs(client)?;
            let current = layout
                .tabs
                .iter()
                .find(|t| t.id == tab.tab && t.revision == tab.revision && t.end.is_none())
                .ok_or_else(|| io::Error::other("Stale tab"))?;
            let target = current
                .targets()
                .find(|t| t.pane == id)
                .ok_or_else(|| io::Error::other("Stale pane"))?;
            eprintln!(
                "Tab {} · revision {} · Space {}",
                tab.tab,
                tab.revision.0,
                current.space.unwrap_or(layout.space)
            );
            let hold = current.hold.map(|h| h.operation);
            if let Some(hold) = hold {
                eprintln!("Parked · hold {hold} stays in place. Recovery cannot undo a stop.");
            }
            EmergencyTarget {
                target,
                tab: Some(tab),
                hold,
            }
        }
        _ => return Err(invalid()),
    };
    let (review, member) = client.review_emergency(scope).map_err(|reason| {
        io::Error::other(format!(
            "Review blocked: {reason:?}. Check children, input and size control. No signal sent."
        ))
    })?;
    let target = scope.target;
    let pane = target.pane;
    let inspect = format!(
        "gentrix emergency-inspect {} {pane} {review}",
        target.instance.keeper
    );
    eprintln!(
        "Emergency stop · pane {pane} · run {} · PID {} · {:?} · frame {}",
        target.run,
        member.status.pid,
        member.executable.unwrap(),
        member.status.frame.0
    );
    eprintln!(
        "Request SIGTERM for this one leader. Unsaved work can be lost. No forced kill, layout change or durable record."
    );
    eprintln!(
        "Only the latest emergency receipt for this job survives on this keeper. If uncertain do not repeat. Inspect: {inspect}"
    );
    eprint!("To confirm within 60 seconds, type emergency {pane} [Cancel]: ");
    io::stderr().flush()?;
    let mut answer = String::new();
    io::stdin().lock().take(64).read_line(&mut answer)?;
    if answer != format!("emergency {pane}\n") {
        return Err(io::Error::other("cancelled"));
    }
    let receipt = client.emergency_stop(scope, review).map_err(|reason| {
        io::Error::other(format!(
            "Emergency stop: {reason:?}. Do not repeat. Inspect: {inspect}"
        ))
    })?;
    eprintln!(
        "Volatile signal result only. Check exit separately with gentrix wait {}{pane} 0 --exit.",
        if scope.tab.is_some() {
            ""
        } else {
            "temporary:"
        }
    );
    print_outcome(Outcome::Emergency(receipt))
}

fn confirm(
    client: &mut Client,
    tab: TabId,
    expected: Revision,
    scope: ReviewScope,
) -> io::Result<Change> {
    use std::io::{BufRead, IsTerminal, Write};
    if !client.supports(scope.capability()) {
        return Err(io::Error::other(format!(
            "Unsupported: {}",
            scope.capability()
        )));
    }
    if !io::stdin().is_terminal() || !io::stderr().is_terminal() {
        return Err(io::Error::other(
            "This review needs an interactive terminal; cancelled",
        ));
    }
    if !matches!(scope, ReviewScope::Parked(_)) {
        let Outcome::Journal(budget) = checked(client, Action::Journal {})? else {
            return Err(invalid());
        };
        if budget.ordinary_remaining == 0 {
            return Err(io::Error::other("Journal exhausted; no action sent"));
        }
    }
    let Outcome::Review { review, members } = checked(client, scope.request(tab, expected))
        .map_err(|e| {
            let advice = if matches!(scope, ReviewScope::Finished(_)) {
                "only an open split with exit and drained output can be removed. Check grants or park the tab instead"
            } else {
                "inspect the jobs and control grants first"
            };
            io::Error::other(format!("review unavailable ({e}); {advice}"))
        })?
    else {
        return Err(invalid());
    };
    let phrase = match scope {
        ReviewScope::Parked(_) => {
            eprintln!(
                "End parked tab {tab} at revision {}? This cannot be undone.",
                expected.0
            );
            format!("end {tab}")
        }
        ReviewScope::Finished(pane) => {
            let [member] = members.as_slice() else {
                return Err(invalid());
            };
            let s = &member.status;
            if s.target.pane != pane
                || s.target.instance != client.instance()
                || s.exit.is_none()
                || !s.eof
            {
                return Err(invalid());
            }
            eprintln!(
                "Remove this finished split from tab {tab} at revision {}? This cannot be undone. Other panes stay open.",
                expected.0
            );
            format!("close {pane}")
        }
        ReviewScope::Job(pane) => {
            let [member] = members.as_slice() else {
                return Err(invalid());
            };
            if member.status.target.pane != pane
                || member.status.target.instance != client.instance()
                || member.executable.is_none()
                || member.status.exit.is_some()
            {
                return Err(invalid());
            }
            eprintln!(
                "Stop one job in tab {tab} at revision {}? This cannot be undone. The pane stays open.",
                expected.0
            );
            format!("stop {pane}")
        }
    };
    for m in members {
        let s = m.status;
        let pane = s.target.pane;
        match m.executable {
            Some(name) => eprintln!(
                "  {pane} · PID {} · {:?} · frame {} · active",
                s.pid, name, s.frame.0
            ),
            None => eprintln!("  {pane} · already exited ({:?}), output drained", s.exit),
        }
    }
    if matches!(scope, ReviewScope::Finished(_)) {
        eprintln!("Save any output you need. No signal will be sent and no files will be removed.");
    } else {
        eprintln!(
            "SIGTERM will be requested only for the listed active leaders. It does not prove exit."
        );
        eprintln!(
            "Check each pane first. Unsaved work and unfinished input can be lost. No files will be removed by Gentrix."
        );
    }
    eprint!("If you verified the work is saved, type {phrase} within 60 seconds [Cancel]: ");
    io::stderr().flush()?;
    let mut answer = String::new();
    io::stdin().lock().take(64).read_line(&mut answer)?;
    if answer != format!("{phrase}\n") {
        return Err(io::Error::other("cancelled"));
    }
    Ok(scope.confirmed(review))
}

pub fn change(client: &mut Client, cmd: &str, args: &[String]) -> io::Result<()> {
    let [id, revision, options @ ..] = args else {
        return Err(invalid());
    };
    let tab = id.parse().map_err(io::Error::other)?;
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    let (operation, change) = if cmd == "move" {
        spaces::parse_move(options)?
    } else {
        let (operation, options) = operation(options)?;
        let change = match (cmd, options) {
            ("arrange", args) => arrange::change(client, args)?,
            ("park", []) => Change::Park {
                seconds: config::park_seconds()?,
            },
            ("park", [value]) => Change::Park {
                seconds: duration(value)?,
            },
            ("end", [hold]) => confirm(
                client,
                tab,
                expected,
                ReviewScope::Parked(hold.parse().map_err(io::Error::other)?),
            )?,
            ("close-pane", [pane]) => confirm(
                client,
                tab,
                expected,
                ReviewScope::Finished(pane.parse().map_err(io::Error::other)?),
            )?,
            ("stop", [pane]) => confirm(
                client,
                tab,
                expected,
                ReviewScope::Job(pane.parse().map_err(io::Error::other)?),
            )?,
            ("recover", [hold]) => Change::Recover {
                hold: hold.parse().map_err(io::Error::other)?,
            },
            _ => return Err(invalid()),
        };
        (operation, change)
    };
    let request = Edit {
        operation,
        instance: client.instance(),
        tab,
        expected,
        change,
    };
    eprintln!("operation {operation}");
    let outcome = checked(client, Action::Edit(request))?;
    if matches!(
        change,
        Change::Arrange(_) | Change::RestoreArrangement { .. }
    ) && !matches!(&outcome, Outcome::Changed(c) if c.instance == request.instance && c.tab == tab
            && Ok(c.revision) == expected.next() && c.hold.is_none() && c.destination.is_none()
            && c.closed.is_none() && c.stops.is_empty())
    {
        return Err(io::Error::other(
            "Arrangement not confirmed; inspect the operation",
        ));
    }
    if let Change::Close { pane, .. } = change
        && !matches!(&outcome, Outcome::Changed(c) if c.instance == request.instance && c.tab == tab
            && Ok(c.revision) == expected.next() && c.hold.is_none() && c.destination.is_none()
            && c.closed == Some(pane) && c.stops.is_empty())
    {
        return Err(io::Error::other(
            "Unexpected closure receipt; inspect the operation",
        ));
    }
    if let Change::Stop { pane, .. } = change
        && !matches!(&outcome, Outcome::Changed(c) if c.instance == request.instance && c.tab == tab
            && Ok(c.revision) == expected.next() && c.hold.is_none() && c.destination.is_none()
            && c.closed.is_none() && matches!(c.stops.as_slice(), [stop] if stop.pane == pane))
    {
        return Err(io::Error::other(
            "Stop result unknown; inspect the operation before proceeding",
        ));
    }
    println!("{}", serde_json::to_string(&outcome)?);
    Ok(())
}
