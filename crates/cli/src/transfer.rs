use super::*;
use serde_json::json;

fn supported(client: &Client) -> io::Result<()> {
    if !client.supports("pane.transfer") {
        return Err(io::Error::other("Unsupported: pane.transfer"));
    }
    Ok(())
}

fn beside(
    args: &[String],
    pane: impl FnOnce(&str) -> io::Result<PaneId>,
) -> io::Result<PaneDestination> {
    let [kind, tab, revision, anchor, side] = args else {
        return Err(invalid());
    };
    if kind != "beside" {
        return Err(invalid());
    }
    Ok(PaneDestination::Beside {
        tab: spaces::version(tab, revision)?,
        anchor: pane(anchor)?,
        side: tabs::side(side)?,
    })
}

pub(super) fn review(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [tab, revision, pane, destination @ ..] = args else {
        return Err(invalid());
    };
    supported(client)?;
    if tabs::storage(client)?.is_some() {
        return Err(io::Error::other("Storage blocked; cannot move a pane"));
    }
    let source = spaces::version(tab, revision)?;
    let pane = pane_id(client, pane)?;
    let destination = match destination {
        [kind] if kind == "new" => PaneDestination::New {
            tab: TabId::new(gentrix_local::nonce()?).unwrap(),
        },
        args => beside(args, |anchor| pane_id(client, anchor))?,
    };
    let (mut layout, _) = tabs::tabs(client)?;
    let from = layout
        .tabs
        .iter()
        .find(|t| t.id == source.tab)
        .ok_or_else(|| io::Error::other("Stale or unknown tab; refresh and review again"))?;
    let request = TransferPane {
        operation: Client::operation_id()?,
        instance: client.instance(),
        layout: layout.revision,
        source,
        pane,
        retire: from.splits.is_empty(),
        destination,
    };
    let space = from.space.unwrap_or(layout.space);
    let project = layout
        .tasks
        .iter()
        .find(|binding| binding.run == from.root.run)
        .and_then(|binding| binding.project);
    let mut review = json!({
        "request": request,
        "before": {
            "source": from,
            "destination": layout.tabs.iter().find(|t| t.id == destination.id()),
        },
        "space": space,
        "spaceName": spaces::names(&layout).find_map(|(id, name)| (id == space).then_some(name))
            .ok_or_else(invalid)?,
    });
    gentrix_core::layout::transfer_pane(&mut layout, request)
        .map_err(|reason| io::Error::other(format!("{reason:?}")))?;
    review["after"] = json!({
        "source": layout.tabs.iter().find(|t| t.id == source.tab),
        "destination": layout.tabs.iter().find(|t| t.id == destination.id()).ok_or_else(invalid)?,
    });
    if let Some(id) = project {
        let project = projects::resolve(client, id)?;
        review["project"] = json!({"id": id, "root": project.root});
    }
    println!("{review}");
    Ok(())
}

pub(super) fn apply(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [
        layout,
        tab,
        revision,
        pane,
        mode,
        destination @ ..,
        flag,
        operation,
    ] = args
    else {
        return Err(invalid());
    };
    if flag != "--operation" {
        return Err(invalid());
    }
    supported(client)?;
    // Exact retries must work even when the source no longer exists. Never
    // resolve a task, look up current tabs or allocate IDs during commitment.
    let request = TransferPane {
        operation: operation.parse().map_err(io::Error::other)?,
        instance: client.instance(),
        layout: Revision(layout.parse().map_err(|_| invalid())?),
        source: spaces::version(tab, revision)?,
        pane: pane.parse().map_err(io::Error::other)?,
        retire: match mode.as_str() {
            "keep" => false,
            "retire" => true,
            _ => return Err(invalid()),
        },
        destination: match destination {
            [kind, id] if kind == "new" => PaneDestination::New {
                tab: id.parse().map_err(io::Error::other)?,
            },
            args => beside(args, |anchor| anchor.parse().map_err(io::Error::other))?,
        },
    };
    eprintln!("operation {}", request.operation);
    let outcome = client.request(Action::TransferPane(request))?;
    match &outcome {
        Outcome::TransferredPane(receipt) if request.receipt().as_ref() == Ok(receipt.as_ref()) => {
        }
        Outcome::Refused(Refusal::Exhausted) => tabs::capacity_advice(client.instance(), false),
        Outcome::Refused(_) => {}
        _ => {
            return Err(io::Error::other(
                "Unexpected pane move receipt; inspect the operation",
            ));
        }
    }
    print_outcome(outcome)
}
