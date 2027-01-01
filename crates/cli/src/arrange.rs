use super::*;

fn direction(arg: &str) -> Option<ArrangementDirection> {
    match arg {
        "undo" => Some(ArrangementDirection::Undo),
        "redo" => Some(ArrangementDirection::Redo),
        _ => None,
    }
}

pub(super) fn change(client: &mut Client, args: &[String]) -> io::Result<Change> {
    if let [action, source] = args
        && let Some(direction) = direction(action)
    {
        return Ok(Change::RestoreArrangement {
            direction,
            source: source.parse().map_err(io::Error::other)?,
        });
    }
    Ok(Change::Arrange(parse(client, args)?))
}

fn parse(client: &mut Client, args: &[String]) -> io::Result<Arrangement> {
    if let [action, source, side, fork] = args
        && action == "group"
    {
        if !client.supports("pane.arrange_group") || !client.supports("pane.arrange") {
            return Err(io::Error::other(
                "Unsupported: pane.arrange_group requires pane.arrange",
            ));
        }
        let id = fork.parse::<u64>().map_err(|_| invalid())?;
        if id < 2 || fork.starts_with(['+', '0']) {
            return Err(invalid());
        }
        return Ok(Arrangement::PlaceGroup {
            pane: pane_id(client, source)?,
            side: tabs::side(side)?,
            fork: Revision(id),
        });
    }
    let mut pane = |value: &str| pane_id(client, value);
    match args {
        [action] if action == "rotate" => Ok(Arrangement::Rotate),
        [action, first, second] if action == "swap" => Ok(Arrangement::Swap {
            first: pane(first)?,
            second: pane(second)?,
        }),
        [action, source, side, anchor] if action == "place" => Ok(Arrangement::Place {
            pane: pane(source)?,
            anchor: pane(anchor)?,
            side: tabs::side(side)?,
        }),
        _ => Err(invalid()),
    }
}

#[derive(serde::Serialize)]
struct Review {
    before: Tab,
    after: Tab,
}

#[derive(serde::Serialize)]
struct HistoryReview {
    before: Tab,
    #[serde(flatten)]
    review: Box<ArrangementReview>,
}

fn current(client: &mut Client, id: TabId) -> io::Result<Tab> {
    tabs::tabs(client)?
        .0
        .tabs
        .into_iter()
        .find(|tab| tab.id == id)
        .ok_or_else(|| io::Error::other("Stale or unknown tab; refresh and review again"))
}

pub(super) fn review(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [id, revision, action @ ..] = args else {
        return Err(invalid());
    };
    let id: TabId = id.parse().map_err(io::Error::other)?;
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    if let [name] = action
        && let Some(direction) = direction(name)
    {
        let Outcome::ArrangementReview(review) = tabs::checked(
            client,
            Action::ReviewArrangement {
                tab: id,
                expected,
                direction,
            },
        )?
        else {
            return Err(invalid());
        };
        let before = current(client, id)?;
        if before.revision != expected {
            return Err(io::Error::other("Stale: tab changed during review"));
        }
        if review.after.id != id
            || Ok(review.after.revision) != expected.next()
            || review.direction != direction
            || review.after.root.instance != client.instance()
        {
            return Err(invalid());
        }
        println!(
            "{}",
            serde_json::to_string(&HistoryReview { before, review })?
        );
        return Ok(());
    }
    let arrangement = parse(client, action)?;
    if tabs::storage(client)?.is_some() {
        return Err(io::Error::other("Storage blocked; cannot arrange this tab"));
    }
    let before = current(client, id)?;
    let mut after = before.clone();
    gentrix_core::layout::arrange(&mut after, expected, arrangement)
        .map_err(|reason| io::Error::other(format!("{reason:?}")))?;
    println!("{}", serde_json::to_string(&Review { before, after })?);
    Ok(())
}
