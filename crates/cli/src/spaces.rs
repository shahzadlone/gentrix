use super::*;

pub fn create(client: &mut Client, args: &[String]) -> io::Result<()> {
    let (operation, [name]) = operation(args)? else {
        return Err(invalid());
    };
    let action = Action::CreateSpace {
        operation,
        instance: client.instance(),
        name: name.clone(),
    };
    eprintln!("operation {operation}");
    let Outcome::CreatedSpace(created) = tabs::checked(client, action)? else {
        return Err(invalid());
    };
    println!("{}", created.space);
    Ok(())
}

fn names(layout: &Layout) -> impl Iterator<Item = (SpaceId, &str)> {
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

pub fn review(client: &mut Client, id: &str, revision: &str, destination: &str) -> io::Result<()> {
    let id: TabId = id.parse().map_err(io::Error::other)?;
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    let destination: SpaceId = destination.parse().map_err(io::Error::other)?;
    if tabs::storage(client)?.is_some() {
        return Err(io::Error::other("Storage blocked; cannot move this tab"));
    }
    let (layout, _) = tabs::tabs(client)?;
    let tab = layout
        .tabs
        .iter()
        .find(|t| t.id == id && t.revision == expected)
        .ok_or_else(|| io::Error::other("Stale or unknown tab; refresh and review again"))?;
    if tab.hold.is_some() || tab.end.is_some() {
        return Err(io::Error::other("Tab is already parked or ended"));
    }
    let source = tab.space.unwrap_or(layout.space);
    if source == destination {
        return Err(io::Error::other("Tab is already in that space"));
    }
    let name = |id| {
        names(&layout)
            .find_map(|(space, name)| (space == id).then_some(name))
            .ok_or_else(|| io::Error::other("Stale or unknown space; refresh and review again"))
    };
    let empties_source = !layout
        .tabs
        .iter()
        .any(|t| t.id != id && t.space == tab.space && t.hold.is_none() && t.end.is_none());
    let panes: Vec<_> = tab.targets().map(|target| target.pane).collect();
    let mut review = serde_json::json!({
        "instance":layout.instance, "layout":layout.revision, "tab":id, "revision":expected,
        "source":source, "destination":destination, "sourceName":name(source)?,
        "destinationName":name(destination)?, "emptiesSource":empties_source, "panes":panes
    });
    if let Some(id) = layout
        .tasks
        .iter()
        .find(|b| b.run == tab.root.run)
        .and_then(|b| b.project)
    {
        let project = projects::resolve(client, id)?;
        review["project"] = serde_json::json!({"id":id, "root":project.root});
    }
    println!("{review}");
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
