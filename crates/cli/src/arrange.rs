use super::*;

pub(super) fn parse(client: &mut Client, args: &[String]) -> io::Result<Arrangement> {
    let mut pane = |value: &str| -> io::Result<PaneId> {
        match selector(value, false)? {
            Selector::Pane(id) => Ok(id),
            task => Ok(client.resolve(task)?.target.pane),
        }
    };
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

pub(super) fn review(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [id, revision, action @ ..] = args else {
        return Err(invalid());
    };
    let id: TabId = id.parse().map_err(io::Error::other)?;
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    let arrangement = parse(client, action)?;
    if tabs::storage(client)?.is_some() {
        return Err(io::Error::other("Storage blocked; cannot arrange this tab"));
    }
    let before = tabs::tabs(client)?
        .0
        .tabs
        .into_iter()
        .find(|tab| tab.id == id)
        .ok_or_else(|| io::Error::other("Stale or unknown tab; refresh and review again"))?;
    let mut after = before.clone();
    gentrix_core::layout::arrange(&mut after, expected, arrangement)
        .map_err(|reason| io::Error::other(format!("{reason:?}")))?;
    println!("{}", serde_json::to_string(&Review { before, after })?);
    Ok(())
}
