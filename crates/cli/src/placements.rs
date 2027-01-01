use super::*;
use serde::Serialize;
use std::collections::{HashMap, HashSet};

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct TaskPlacement {
    pub task: TaskId,
    pub target: Target,
    pub space: SpaceId,
    tab: TabId,
    tab_revision: Revision,
    pub state: &'static str,
}

/// Layout order first, then removed panes at their original placement. The
/// containing tab may have moved or retired since a pane was removed.
pub(super) fn visit(
    layout: &Layout,
    mut each: impl FnMut(TaskPlacement) -> io::Result<()>,
) -> io::Result<()> {
    gentrix_core::layout::validate(layout).map_err(|e| io::Error::other(format!("{e:?}")))?;
    let bindings: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b.task)).collect();
    let mut observe = |target: Target, space, tab, tab_revision, state| {
        each(TaskPlacement {
            task: *bindings.get(&target.run).ok_or_else(invalid)?,
            target,
            space,
            tab,
            tab_revision,
            state,
        })
    };
    for tab in &layout.tabs {
        let state = if tab.end.is_some() {
            "ended"
        } else if tab.hold.is_some() {
            "parked"
        } else {
            "open"
        };
        let space = tab.space.unwrap_or(layout.space);
        for target in tab.targets() {
            observe(target, space, tab.id, tab.revision, state)?;
        }
    }
    for pane in &layout.closed {
        observe(pane.target, pane.space, pane.tab, pane.revision, "removed")?;
    }
    Ok(())
}

#[derive(Serialize)]
struct Explanation {
    instance: Instance,
    revision: Revision,
    status: &'static str,
    candidates: Vec<TaskPlacement>,
}

// Never follow a failed resolve with an implicit search: a second lookup
// could observe a different membership. This explicit preview uses one cut.
pub(super) fn explain(client: &mut Client, value: &str) -> io::Result<()> {
    let (layout, matches) = if let Some(label) = value.strip_prefix("label:") {
        validate_purpose(label).map_err(|e| io::Error::other(format!("{e:?}")))?;
        let Outcome::Destinations { layout, purposes } =
            tabs::checked(client, Action::Destinations {})?
        else {
            return Err(invalid());
        };
        let matches = purposes
            .into_iter()
            .filter_map(|(task, purpose)| (purpose == label).then_some(task))
            .collect::<HashSet<_>>();
        (*layout, matches)
    } else if let Some(prefix) = value.strip_prefix("task:") {
        if !(1..=32).contains(&prefix.len()) || !prefix.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(io::Error::other("Expected 1..32 hexadecimal task digits"));
        }
        let (layout, _) = tabs::tabs(client)?;
        let prefix = prefix.to_ascii_lowercase();
        let matches = layout
            .tasks
            .iter()
            .filter_map(|b| b.task.to_string().starts_with(&prefix).then_some(b.task))
            .collect();
        (layout, matches)
    } else {
        return Err(invalid());
    };
    if layout.instance != client.instance() {
        return Err(io::Error::other("Stale keeper"));
    }
    let mut candidates = Vec::with_capacity(matches.len());
    visit(&layout, |place| {
        if matches.contains(&place.task) {
            candidates.push(place);
        }
        Ok(())
    })?;
    if candidates.len() != matches.len() {
        return Err(invalid());
    }
    let report = Explanation {
        instance: layout.instance,
        revision: layout.revision,
        status: match candidates.len() {
            0 => "missing",
            1 => "unique",
            _ => "ambiguous",
        },
        candidates,
    };
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, &report)?;
    writeln!(out)
}
