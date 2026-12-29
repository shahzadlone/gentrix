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

// Bind the displayed startup policy to the executing keeper and the actual
// launch inputs. The operation ID is deliberately not part of the preview.
fn startup(instance: Instance) -> io::Result<(Value, Option<Launch>)> {
    let mut plan = json!({"instance":instance, "mode":"empty"});
    let mut launch = None;
    match config::workspace() {
        Err(_) => plan["mode"] = json!("rejected"),
        Ok(settings) if settings["auto_start"] == true => {
            plan["tool"] = settings["startup"].clone();
            plan["environment"] = settings["environment"].clone();
            if settings["startup"] == "Plain shell" && settings["environment"] == "Host" {
                let shell = tabs::home_shell(instance, Client::operation_id()?)?;
                plan["mode"] = json!("shell");
                plan["program"] = json!(shell.program);
                plan["cwd"] = json!(shell.cwd);
                launch = Some(shell);
            } else {
                plan["mode"] = json!("unavailable");
            }
        }
        Ok(_) => {}
    }
    plan["review"] = json!(format!("{:x}", Sha256::digest(serde_json::to_vec(&plan)?)));
    Ok((plan, launch))
}

pub(super) fn plan(client: &Client) -> io::Result<()> {
    println!("{}", startup(client.instance())?.0);
    Ok(())
}

pub(super) fn reviewed_create(
    client: &mut Client,
    review: &str,
    name: &str,
    remember: bool,
) -> io::Result<()> {
    let (plan, launch) = startup(client.instance())?;
    if plan["review"] != review {
        return Err(io::Error::other("New space settings changed; review again"));
    }
    // Only a fresh creation can start a tool. Never follow an explicitly
    // replayed creation receipt, an inspection, or a visit with another open.
    let operation = Client::operation_id()?;
    let created = create_empty(client, operation, name)?;
    let space = created.space;
    let mut receipt = json!({"space":space, "operation":operation, "mode":plan["mode"]});
    if let Some(launch) = launch {
        let id = launch.operation;
        let action = if remember {
            reminders::remember(client, Allocation {
                launch, origin: ShellOrigin::SpaceStartup, space, layout: created.revision,
                placement: None, project: None,
            }).map_err(|reason| io::Error::other(format!(
                "Space {space} created. Shell not started. Cannot save private reminder: {reason}"
            )))?
        } else {
            Action::OpenIn { launch, space }
        };
        eprintln!("startup operation {id}");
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
