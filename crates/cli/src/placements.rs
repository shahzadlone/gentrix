use super::*;
use serde::Serialize;
use std::collections::{HashMap, HashSet};

pub(super) fn inherited_task() -> Option<TaskId> {
    env::var("GENTRIX_TASK")
        .ok()?
        .strip_prefix("task:")?
        .parse()
        .ok()
}

// A copied task reference selects a candidate, not the caller. Redirected
// descriptors and foreground process groups do not change a kernel session.
pub(super) fn calling_session(target: Target, status: &Status) -> bool {
    // SAFETY: getsid(0) queries this process's own kernel session.
    let sid = unsafe { libc::getsid(0) };
    sid > 0
        && sid as u32 == status.pid
        && status.target == target
        && status.exit.is_none()
        && !status.eof
}

pub(super) fn caller(client: &mut Client) -> io::Result<Location> {
    let task = inherited_task().ok_or_else(|| {
        io::Error::other("No calling Gentrix task; select an exact task explicitly")
    })?;
    let location = client.resolve(Selector::Task(task))?;
    // A parked terminal may still run its own inspection. This is not
    // permission to launch a build, take a writer or recover the tab.
    if location.task != task
        || location.ended
        || location.closed.is_some()
        || !calling_session(location.target, &client.wait(location.target, 0)?)
    {
        return Err(io::Error::other(
            "Caller is not in the live task's terminal session",
        ));
    }
    Ok(location)
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct TaskPlacement {
    pub task: TaskId,
    pub target: Target,
    pub space: SpaceId,
    pub tab: TabId,
    tab_revision: Revision,
    pub state: &'static str,
    #[serde(skip)]
    pub(super) project: Option<ProjectId>,
}

// Search accepts an empty suffix to list all occupants of that kind;
// address --explain additionally requires 1..32 literal hex digits.
pub(super) struct IdPrefix<'a> {
    field: &'a str,
    digits: &'a str,
}

impl<'a> IdPrefix<'a> {
    pub(super) fn parse_search(value: &'a str) -> Option<Self> {
        let mut prefix = Self::parse(value)?;
        prefix.digits = prefix.digits.trim_start();
        Some(prefix)
    }

    fn parse(value: &'a str) -> Option<Self> {
        let (field, digits) = value.split_once(':')?;
        matches!(field, "task" | "pane" | "run" | "tab" | "space" | "project")
            .then_some(Self { field, digits })
    }

    fn includes(&self, id: impl std::fmt::Display) -> bool {
        use std::io::Write;
        if self.digits.is_empty() {
            return true;
        }
        let mut hex = [0u8; 32];
        write!(&mut hex[..], "{id}").expect("fixed-width identifier");
        hex.get(..self.digits.len())
            .is_some_and(|s| s.eq_ignore_ascii_case(self.digits.as_bytes()))
    }

    pub(super) fn matches_space(&self, space: SpaceId) -> bool {
        self.field == "space" && self.includes(space)
    }

    pub(super) fn matches(
        &self,
        task: TaskId,
        target: Target,
        space: SpaceId,
        tab: TabId,
        project: Option<ProjectId>,
    ) -> bool {
        match self.field {
            "task" => self.includes(task),
            "pane" => self.includes(target.pane),
            "run" => self.includes(target.run),
            "tab" => self.includes(tab),
            "space" => self.includes(space),
            "project" => project.is_some_and(|id| self.includes(id)),
            _ => unreachable!(),
        }
    }
}

/// Layout order first, then removed panes at their original placement. The
/// containing tab may have moved or retired since a pane was removed.
pub(super) fn visit(
    layout: &Layout,
    mut each: impl FnMut(TaskPlacement) -> io::Result<()>,
) -> io::Result<()> {
    gentrix_core::layout::validate(layout).map_err(|e| io::Error::other(format!("{e:?}")))?;
    let bindings: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b)).collect();
    let mut observe = |target: Target, space, tab, tab_revision, state| {
        let binding = bindings.get(&target.run).ok_or_else(invalid)?;
        each(TaskPlacement {
            task: binding.task,
            project: binding.project,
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
    enum Filter<'a> {
        Purpose(HashSet<TaskId>),
        Id(IdPrefix<'a>),
    }
    let (layout, filter) = if let Some(label) = value.strip_prefix("label:") {
        validate_purpose(label).map_err(|e| io::Error::other(format!("{e:?}")))?;
        let Outcome::Destinations {
            layout, purposes, ..
        } = tabs::checked(client, Action::Destinations {})?
        else {
            return Err(invalid());
        };
        let matches = purposes
            .into_iter()
            .filter_map(|(task, purpose)| (purpose == label).then_some(task))
            .collect::<HashSet<_>>();
        (*layout, Filter::Purpose(matches))
    } else if let Some(prefix) = IdPrefix::parse(value) {
        if !(1..=32).contains(&prefix.digits.len())
            || !prefix.digits.bytes().all(|b| b.is_ascii_hexdigit())
        {
            return Err(io::Error::other("Expected 1..32 hexadecimal ID digits"));
        }
        let (layout, _) = tabs::tabs(client)?;
        (layout, Filter::Id(prefix))
    } else {
        return Err(invalid());
    };
    if layout.instance != client.instance() {
        return Err(io::Error::other("Stale keeper"));
    }
    let mut candidates = Vec::new();
    visit(&layout, |place| {
        let include = match &filter {
            Filter::Purpose(tasks) => tasks.contains(&place.task),
            Filter::Id(prefix) => prefix.matches(
                place.task,
                place.target,
                place.space,
                place.tab,
                place.project,
            ),
        };
        if include {
            candidates.push(place);
        }
        Ok(())
    })?;
    if let Filter::Purpose(tasks) = filter
        && candidates.len() != tasks.len()
    {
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
