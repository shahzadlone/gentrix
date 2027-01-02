use super::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

pub fn create(client: &mut Client, args: &[String]) -> io::Result<()> {
    let (operation, [name]) = operation(args)? else {
        return Err(invalid());
    };
    println!("{}", create_empty(client, operation, name)?.space);
    Ok(())
}

fn create_empty(
    client: &mut Client,
    operation: OperationId,
    name: &str,
) -> io::Result<CreatedSpace> {
    let action = Action::CreateSpace {
        operation,
        instance: client.instance(),
        name: name.into(),
    };
    eprintln!("operation {operation}");
    let Outcome::CreatedSpace(created) = tabs::checked(client, action)? else {
        return Err(invalid());
    };
    if created.instance != client.instance() {
        return Err(invalid());
    }
    Ok(created)
}

pub(super) fn rename(client: &mut Client, args: &[String]) -> io::Result<()> {
    use gentrix_core::layout::MAX_SPACE_NAME_BYTES;

    let [space, layout, options @ ..] = args else {
        return Err(invalid());
    };
    let (operation, []) = operation(options)? else {
        return Err(invalid());
    };
    let instance = client.instance();
    let space = space.parse().map_err(io::Error::other)?;
    let expected = revision(layout)?;
    if !client.supports("space.rename") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }

    // Keep the exact bytes for replay. The keeper checks the name and its
    // uniqueness against the pinned layout, not against a second snapshot.
    let mut name = String::with_capacity(MAX_SPACE_NAME_BYTES + 1);
    if io::stdin()
        .take((MAX_SPACE_NAME_BYTES + 1) as u64)
        .read_to_string(&mut name)
        .is_err()
        || name.len() > MAX_SPACE_NAME_BYTES
    {
        return print_outcome(Outcome::Refused(Refusal::Invalid));
    }
    eprintln!("operation {operation}");
    let outcome = client.request(Action::RenameSpace {
        operation,
        instance,
        space,
        expected,
        name,
    })?;
    match &outcome {
        Outcome::RenamedSpace(receipt)
            if receipt.operation == operation
                && receipt.instance == instance
                && receipt.space == space
                && expected.next() == Ok(receipt.revision) => {}
        Outcome::Refused(Refusal::Exhausted) => tabs::capacity_advice(instance, false),
        Outcome::Refused(_) => {}
        _ => {
            return Err(io::Error::other(
                "Unexpected space rename receipt; inspect the operation",
            ));
        }
    }
    print_outcome(outcome)
}

// Bind the displayed startup policy to the executing keeper and the actual
// launch inputs. The operation ID is deliberately not part of the preview.
fn startup(instance: Instance) -> io::Result<(Value, Option<(Launch, ShellProbe)>)> {
    use config::NewSpace;
    let mut plan = json!({"instance":instance});
    let mut launch = None;
    match config::workspace() {
        Err(_) => plan["mode"] = json!("rejected"),
        Ok(settings) => {
            let mode = NewSpace::from_settings(&settings);
            plan["mode"] = json!(mode);
            if mode != NewSpace::Empty {
                plan["tool"] = settings["startup"].clone();
                plan["environment"] = settings["environment"].clone();
            }
            if mode == NewSpace::Shell {
                let program = shell().ok();
                let probe = shell_probe(program.as_deref());
                plan["program"] = json!(program);
                plan["shell"] = probe.info();
                if probe.file.is_some() {
                    let shell = tabs::home_shell(instance, Client::operation_id()?)?;
                    plan["cwd"] = json!(shell.cwd);
                    launch = Some((shell, probe));
                } else {
                    plan["mode"] = json!(NewSpace::Unavailable);
                }
            }
        }
    }
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, &plan)?;
    if let Some((_, probe)) = &launch {
        serde_json::to_writer(&mut hash, &probe.file)?;
    }
    plan["review"] = json!(format!("{:x}", hash.finalize()));
    Ok((plan, launch))
}

pub(super) fn plan(client: &Client) -> io::Result<()> {
    print_private(&startup(client.instance())?.0)
}

pub(super) fn reviewed_create(
    client: &mut Client,
    review: &str,
    name: &str,
    mode: reminders::Startup,
) -> io::Result<()> {
    let (plan, launch) = startup(client.instance())?;
    if plan["review"] != review {
        // Only this pre-creation refusal can return a replacement proposal.
        // A partial creation or an uncertain reply must not enable a retry.
        print_private(&json!({"refused":"startup_changed", "plan":plan}))?;
        return Err(io::Error::other("New space settings changed; review again"));
    }
    // Only a fresh creation can start a tool. Never follow an explicitly
    // replayed creation receipt, an inspection, or a visit with another open.
    let operation = Client::operation_id()?;
    let created = create_empty(client, operation, name)?;
    let space = created.space;
    let mut receipt = json!({"space":space, "operation":operation, "mode":plan["mode"]});
    if let Some((launch, probe)) = launch {
        let id = launch.operation;
        let remember = mode.remembers();
        let action = if remember {
            reminders::remember(client, Allocation {
                launch, origin: ShellOrigin::SpaceStartup, space, layout: created.revision,
                placement: None, project: None, directory: None, scratch: None, budget: None,
            }, Some(probe)).map_err(|reason| io::Error::other(format!(
                "Space {space} created. Shell not started. Cannot save private reminder: {reason}"
            )))?
        } else {
            Action::OpenIn { launch, space }
        };
        mode.report(id, created.instance, space, "space")?;
        receipt["startupOperation"] = json!(id);
        match opened(client, action) {
            Ok(target) => {
                receipt["pane"] = json!(target.pane);
                if remember {
                    receipt["allocation"] = json!({"operation":id, "target":target});
                }
            }
            Err(reason) => {
                return Err(io::Error::other(format!(
                    "Space {space} created. Shell not confirmed ({reason}). Inspect operation {id}; no retry."
                )));
            }
        }
    }
    println!("{receipt}");
    Ok(())
}

pub(super) fn names(layout: &Layout) -> impl Iterator<Item = (SpaceId, &str)> {
    std::iter::once((layout.space, "Home"))
        .chain(layout.spaces.iter().map(|s| (s.id, s.name.as_str())))
}

pub fn list(client: &mut Client) -> io::Result<()> {
    let (layout, _) = tabs::tabs(client)?;
    let spaces: Vec<_> = names(&layout)
        .map(|(id, name)| {
            let tabs: Vec<_> = layout
                .tabs
                .iter()
                .filter(|t| t.space.unwrap_or(layout.space) == id)
                .map(|t| t.id)
                .collect();
            serde_json::json!({"id":id,"name":name,"tabs":tabs})
        })
        .collect();
    println!(
        "{}",
        serde_json::json!({"instance":layout.instance,"revision":layout.revision,"spaces":spaces})
    );
    Ok(())
}

pub(super) fn layout_pin(args: &[String]) -> io::Result<Option<Revision>> {
    match args {
        [] => Ok(None),
        [flag, value] if flag == "--layout" => {
            let n = value.parse::<u64>().map_err(|_| invalid())?;
            if n.to_string() != *value {
                return Err(invalid());
            }
            Ok(Some(Revision(n)))
        }
        _ => Err(invalid()),
    }
}

pub(super) fn explain(client: &mut Client, space: &str, args: &[String]) -> io::Result<()> {
    let space = space.parse().map_err(io::Error::other)?;
    let revision = layout_pin(args)?;
    if !client.supports("space.list") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let (layout, _) = tabs::tabs(client)?;
    if layout.instance != client.instance() || revision.is_some_and(|r| r != layout.revision) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    if !gentrix_core::layout::has_space(&layout, space) {
        return print_outcome(Outcome::Refused(Refusal::Missing));
    }
    let (mut open, mut parked, mut ended) = (0usize, 0usize, 0usize);
    for tab in &layout.tabs {
        if tab.space.unwrap_or(layout.space) != space {
            continue;
        }
        // Ended tabs retain their hold. A split is still only one tab.
        if tab.end.is_some() {
            ended += 1;
        } else if tab.hold.is_some() {
            parked += 1;
        } else {
            open += 1;
        }
    }
    println!(
        "{}",
        json!({"instance":layout.instance, "revision":layout.revision, "space":space,
        "open":open, "parked":parked, "ended":ended})
    );
    Ok(())
}

pub(super) fn version(id: &str, revision: &str) -> io::Result<TabVersion> {
    Ok(TabVersion {
        tab: id.parse().map_err(io::Error::other)?,
        revision: Revision(revision.parse().map_err(|_| invalid())?),
    })
}

pub(super) fn tab_set(
    client: &Client,
    capability: &str,
    args: &[String],
) -> io::Result<Vec<TabVersion>> {
    if !client.supports(capability) {
        return Err(io::Error::other(format!("Unsupported: {capability}")));
    }
    let invalid_set = || {
        io::Error::other(format!(
            "Invalid selection: expected 2 to {MAX_TAB_SET} distinct tabs with positive revisions"
        ))
    };
    let (pairs, rest) = args.as_chunks::<2>();
    if !rest.is_empty() || pairs.len() > MAX_TAB_SET {
        return Err(invalid_set());
    }
    let tabs = pairs
        .iter()
        .map(|[id, rev]| version(id, rev))
        .collect::<io::Result<Vec<_>>>()?;
    validate_tab_set(&tabs).map_err(|_| invalid_set())?;
    Ok(tabs)
}

pub fn review(client: &mut Client, id: &str, revision: &str, destination: &str) -> io::Result<()> {
    review_move(client, destination, &[version(id, revision)?], None)
}

pub(super) fn review_tabs(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [destination, pairs @ ..] = args else {
        return Err(invalid());
    };
    let (pin, pairs) = review_source(pairs)?;
    let tabs = tab_set(client, "tab.move_many", pairs)?;
    review_move(client, destination, &tabs, pin)
}

pub(super) type SourcePin = Option<(SpaceId, Revision)>;

pub(super) fn review_source(args: &[String]) -> io::Result<(SourcePin, &[String])> {
    let [flag, source, revision, rest @ ..] = args else {
        return Ok((None, args));
    };
    if flag != "--source" {
        return Ok((None, args));
    }
    let id = source.parse().map_err(io::Error::other)?;
    let revision = Revision(revision.parse().map_err(|_| invalid())?);
    Ok((Some((id, revision)), rest))
}

pub(super) fn review_selection<T>(
    layout: &Layout,
    versions: &[TabVersion],
    pin: SourcePin,
    mut review: impl FnMut(&TabVersion, &Tab) -> io::Result<T>,
) -> io::Result<(SpaceId, bool, Vec<T>)> {
    if pin.is_some_and(|(_, revision)| revision != layout.revision) {
        return Err(io::Error::other("Stale layout; refresh and review again"));
    }
    let mut source = None;
    let mut members = Vec::with_capacity(versions.len());
    for expected in versions {
        let tab = layout
            .tabs
            .iter()
            .find(|t| t.id == expected.tab && t.revision == expected.revision)
            .ok_or_else(|| io::Error::other("Stale or unknown tab; refresh and review again"))?;
        if tab.hold.is_some() || tab.end.is_some() {
            return Err(io::Error::other("Tab is already parked or ended"));
        }
        let space = tab.space.unwrap_or(layout.space);
        if pin.is_some_and(|(id, _)| id != space) {
            return Err(io::Error::other(
                "Stale source space; refresh and review again",
            ));
        }
        if *source.get_or_insert(space) != space {
            return Err(io::Error::other("Select tabs from the same source space"));
        }
        members.push(review(expected, tab)?);
    }
    let source = source.ok_or_else(invalid)?;
    // Every selected tab is distinct, visible and in this source.
    let visible = layout
        .tabs
        .iter()
        .filter(|t| {
            t.space.unwrap_or(layout.space) == source && t.hold.is_none() && t.end.is_none()
        })
        .count();
    Ok((source, visible == versions.len(), members))
}

fn review_move(
    client: &mut Client,
    destination: &str,
    versions: &[TabVersion],
    pin: SourcePin,
) -> io::Result<()> {
    let destination: SpaceId = destination.parse().map_err(io::Error::other)?;
    if tabs::storage(client)?.is_some() {
        return Err(io::Error::other("Storage blocked; cannot move tabs"));
    }
    let (layout, _) = tabs::tabs(client)?;
    let mut catalog = None;
    let details = |expected: &TabVersion, tab: &Tab| {
        if tab.space.unwrap_or(layout.space) == destination {
            return Err(io::Error::other("Tab is already in that space"));
        }
        let mut member = json!(expected);
        member["panes"] = Value::Array(tab.targets().map(|target| json!(target.pane)).collect());
        if let Some(id) = layout
            .tasks
            .iter()
            .find(|b| b.run == tab.root.run)
            .and_then(|b| b.project)
        {
            let projects = match &catalog {
                Some(projects) => projects,
                None => catalog.insert(projects::catalog(client)?),
            };
            let project = projects
                .iter()
                .find(|p| p.id == id)
                .ok_or_else(|| io::Error::other("Missing"))?;
            member["project"] = json!({"id":id, "root":project.root});
        }
        Ok(member)
    };
    let (source, empties_source, mut members) = review_selection(&layout, versions, pin, details)?;
    // Looking up project roots crosses the original layout snapshot.
    if catalog.is_some() && tabs::tabs(client)?.0.revision != layout.revision {
        return Err(io::Error::other("Stale layout; refresh and review again"));
    }
    let name = |id| {
        names(&layout)
            .find_map(|(space, name)| (space == id).then_some(name))
            .ok_or_else(|| io::Error::other("Stale or unknown space; refresh and review again"))
    };
    let mut review = if members.len() == 1 {
        members.pop().unwrap()
    } else {
        let mut review = json!({});
        review["tabs"] = Value::Array(members);
        review
    };
    review["instance"] = json!(layout.instance);
    review["layout"] = json!(layout.revision);
    review["source"] = json!(source);
    review["destination"] = json!(destination);
    review["sourceName"] = json!(name(source)?);
    review["destinationName"] = json!(name(destination)?);
    review["emptiesSource"] = json!(empties_source);
    println!("{review}");
    Ok(())
}

pub(super) fn versions_advanced(
    layout: Revision,
    before: &[TabVersion],
    updated: Revision,
    after: &[TabVersion],
) -> bool {
    layout.0.checked_add(before.len() as u64) == Some(updated.0)
        && before.len() == after.len()
        && before
            .iter()
            .zip(after)
            .all(|(a, b)| a.tab == b.tab && a.revision.next() == Ok(b.revision))
}

pub(super) fn move_tabs(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [source, destination, layout, options @ ..] = args else {
        return Err(invalid());
    };
    let (operation, pairs) = operation(options)?;
    let request = MoveTabs {
        operation,
        instance: client.instance(),
        source: source.parse().map_err(io::Error::other)?,
        destination: destination.parse().map_err(io::Error::other)?,
        layout: Revision(layout.parse().map_err(|_| invalid())?),
        tabs: tab_set(client, "tab.move_many", pairs)?,
    };
    // Replay depends only on the pinned request, not today's layout or storage state.
    eprintln!("operation {operation}");
    let outcome = tabs::checked(client, Action::MoveTabs(request.clone()))?;
    let Outcome::MovedTabs(receipt) = &outcome else {
        return Err(invalid());
    };
    if receipt.instance != request.instance
        || receipt.source != request.source
        || receipt.destination != request.destination
        || !versions_advanced(request.layout, &request.tabs, receipt.layout, &receipt.tabs)
    {
        return Err(io::Error::other(
            "Unexpected move receipt; inspect the operation",
        ));
    }
    println!("{}", serde_json::to_string(&outcome)?);
    Ok(())
}

pub fn parse_move(args: &[String]) -> io::Result<(OperationId, Change)> {
    let [source, destination, layout, options @ ..] = args else {
        return Err(invalid());
    };
    let (operation, []) = operation(options)? else {
        return Err(invalid());
    };
    let change = Change::Move {
        source: source.parse().map_err(io::Error::other)?,
        destination: destination.parse().map_err(io::Error::other)?,
        layout: Revision(layout.parse().map_err(|_| invalid())?),
    };
    Ok((operation, change))
}
