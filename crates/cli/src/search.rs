mod blocked;
mod branches;
mod content;
use super::*;
pub(super) use blocked::blocked;
pub(super) use branches::branches;
pub(super) use content::{first_literal, folders, prompts, scan};
use serde::Serialize;
use std::collections::{HashMap, HashSet};
use std::io::Write;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Destination<'a> {
    #[serde(skip)]
    score: u8,
    task: TaskId,
    purpose: Option<&'a str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    purpose_matches: Option<usize>,
    space: SpaceId,
    space_name: &'a str,
    tab: TabId,
    target: Target,
    project: Option<ProjectId>,
    root: Option<&'a str>,
    parked: bool,
    ended: bool,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    owner_unavailable: bool,
}

// Match the local display name, not an authority. One kernel read per text
// search; no resolver, address lookup or inclusion in the results.
fn local_name() -> String {
    let mut bytes = [0u8; 65]; // Linux UTS nodename plus its terminator.
    if unsafe { libc::gethostname(bytes.as_mut_ptr().cast(), bytes.len()) } != 0 {
        return String::new();
    }
    std::ffi::CStr::from_bytes_until_nul(&bytes)
        .ok()
        .and_then(|name| name.to_str().ok())
        .unwrap_or_default()
        .to_lowercase()
}

// Equal scores retain layout order; the CLI has no window's private focus history.
fn rank(
    query: &str,
    words: &[&str],
    ids: &[String],
    purpose: &str,
    space: &str,
    root: &str,
    machine: &str,
) -> Option<u8> {
    if query.is_empty() || ids.iter().any(|id| id == query) {
        return Some(0);
    }
    let purpose = purpose.to_lowercase();
    if purpose == query {
        return Some(1);
    }
    let space = space.to_lowercase();
    let root = root.to_lowercase();
    if space == query || root == query {
        return Some(2);
    }
    let fields = [
        purpose.as_str(),
        space.as_str(),
        root.as_str(),
        "local",
        machine,
    ];
    if fields.iter().any(|s| s.starts_with(query)) || ids.iter().any(|id| id.starts_with(query)) {
        return Some(3);
    }
    if fields.iter().any(|s| s.contains(query)) || ids.iter().any(|id| id.contains(query)) {
        return Some(4);
    }
    // Match all fragments on this destination. Never assemble an address
    // out of different IDs or splice a token across field boundaries.
    ((2..=32).contains(&words.len())
        && words
            .iter()
            .all(|word| fields.iter().any(|s| s.contains(word))))
    .then_some(5)
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct EmptySpace<'a> {
    #[serde(skip)]
    score: u8,
    space: SpaceId,
    space_name: &'a str,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Search<'a> {
    layout: &'a Layout,
    results: Vec<Destination<'a>>,
    empty_spaces: Vec<EmptySpace<'a>>,
}

fn print(data: &impl Serialize) -> io::Result<()> {
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, data)?;
    writeln!(out)
}

pub fn list(client: &mut Client, query: &str) -> io::Result<()> {
    with_matches(client, query, |search| print(&search))
}

// Freeze the placement shown in the terminal picker, not just the task.
// A subsequent Resolve on the projection connection must still match it.
pub(super) struct Choice {
    pub location: Location,
    pub space_name: String,
    pub layout_revision: Revision,
    pub purpose_matches: Option<usize>,
    pub owner_unavailable: bool,
}

pub(super) fn choices(client: &mut Client, query: &str) -> io::Result<Vec<Choice>> {
    with_matches(client, query, |search| {
        let revisions: HashMap<_, _> = search
            .layout
            .tabs
            .iter()
            .map(|t| (t.id, t.revision))
            .collect();
        search
            .results
            .into_iter()
            .map(|row| {
                let location = Location {
                    task: row.task,
                    project: row.project,
                    purpose: row.purpose.map(str::to_owned),
                    space: row.space,
                    tab: row.tab,
                    tab_revision: *revisions.get(&row.tab).ok_or_else(invalid)?,
                    target: row.target,
                    parked: row.parked,
                    ended: row.ended,
                    closed: None,
                };
                Ok(Choice {
                    location,
                    space_name: row.space_name.to_owned(),
                    layout_revision: search.layout.revision,
                    purpose_matches: row.purpose_matches,
                    owner_unavailable: row.owner_unavailable,
                })
            })
            .collect()
    })
}

fn with_matches<T>(
    client: &mut Client,
    query: &str,
    present: impl FnOnce(Search<'_>) -> io::Result<T>,
) -> io::Result<T> {
    let Outcome::Destinations {
        layout,
        purposes,
        unavailable,
    } = tabs::checked(client, Action::Destinations {})?
    else {
        return Err(invalid());
    };
    if layout.instance != client.instance() {
        return Err(io::Error::other("original keeper changed"));
    }
    // Fold the selector, not the exact purpose. Trailing whitespace is
    // part of a label query and cannot match a valid launch purpose.
    let label = query
        .trim_start()
        .split_once(':')
        .filter(|(key, _)| key.eq_ignore_ascii_case("label"))
        .map(|(_, value)| value);
    let query = if label.is_some() {
        String::new()
    } else {
        query.trim().to_lowercase()
    };
    // Copied addresses never fall through to names. Even the all-zero ID
    // is a failed lookup, not a reason to select a similarly named task.
    let address = placements::IdPrefix::parse_search(&query);
    let exact = (query.len() == 32 && query.bytes().all(|b| b.is_ascii_hexdigit()))
        .then(|| u128::from_str_radix(&query, 16).unwrap());
    let name = query.strip_prefix("name:");
    let query = name.unwrap_or(&query);
    let machine = if query.is_empty() || address.is_some() || exact.is_some() {
        String::new()
    } else {
        local_name()
    };
    let words = if query.contains(char::is_whitespace) && address.is_none() {
        query.split_whitespace().take(33).collect::<Vec<_>>()
    } else {
        Vec::new()
    };
    // A removed pane has no destination row but still participates in
    // address resolution. Count it in this cut, without listing its label.
    let mut counts = HashMap::new();
    let mut by_task = HashMap::with_capacity(purposes.len());
    for (task, purpose) in &purposes {
        *counts.entry(purpose.as_str()).or_insert(0usize) += 1;
        by_task.insert(*task, purpose.as_str());
    }
    let bindings: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b)).collect();
    // A catalog outage can hide root names, but not live task identities.
    let projects = if layout.tasks.iter().any(|b| b.project.is_some()) {
        match client.request(Action::Projects {})? {
            Outcome::Projects(p) => p,
            Outcome::Refused(Refusal::StorageBlocked | Refusal::Busy | Refusal::Unknown) => vec![],
            _ => return Err(invalid()),
        }
    } else {
        vec![]
    };
    let unavailable: HashSet<_> = unavailable.into_iter().collect();
    let mut results = Vec::new();
    let mut occupied = HashSet::new();
    for tab in &layout.tabs {
        let space = tab.space.unwrap_or(layout.space);
        if tab.end.is_none() {
            occupied.insert(space);
        }
        let space_name = match tab.space {
            None => "Home",
            Some(id) => {
                &layout
                    .spaces
                    .iter()
                    .find(|s| s.id == id)
                    .ok_or_else(invalid)?
                    .name
            }
        };
        for target in tab.targets() {
            let binding = bindings.get(&target.run).ok_or_else(invalid)?;
            let purpose = by_task.get(&binding.task).copied();
            if label.is_some() && purpose != label {
                continue;
            }
            if address
                .as_ref()
                .is_some_and(|id| !id.matches(binding.task, target, space, tab.id, binding.project))
            {
                continue;
            }
            let mut candidate = Destination {
                score: 0,
                task: binding.task,
                purpose,
                purpose_matches: purpose.map(|value| counts[value]),
                space,
                space_name,
                tab: tab.id,
                target,
                project: binding.project,
                root: binding
                    .project
                    .and_then(|id| projects.iter().find(|p| p.id == id))
                    .map(|p| p.root.as_str()),
                parked: tab.hold.is_some(),
                ended: tab.end.is_some(),
                owner_unavailable: unavailable.contains(&target.run),
            };
            if address.is_some() || query.is_empty() {
                results.push(candidate);
                continue;
            }
            if let Some(id) = exact {
                if TaskId::new(id) == Some(binding.task)
                    || PaneId::new(id) == Some(target.pane)
                    || RunId::new(id) == Some(target.run)
                    || TabId::new(id) == Some(tab.id)
                    || SpaceId::new(id) == Some(space)
                    || binding
                        .project
                        .is_some_and(|p| ProjectId::new(id) == Some(p))
                {
                    results.push(candidate);
                }
                continue;
            }
            let ids = name.is_none().then(|| {
                [
                    candidate.task.to_string(),
                    target.pane.to_string(),
                    target.run.to_string(),
                    tab.id.to_string(),
                    space.to_string(),
                    binding.project.map(|p| p.to_string()).unwrap_or_default(),
                ]
            });
            if let Some(score) = rank(
                query,
                &words,
                ids.as_ref().map_or(&[], |ids| ids.as_slice()),
                candidate.purpose.unwrap_or("Terminal"),
                space_name,
                candidate.root.unwrap_or_default(),
                &machine,
            ) {
                candidate.score = score;
                results.push(candidate);
            }
        }
    }
    let spaces = std::iter::once((layout.space, "Home"))
        .chain(layout.spaces.iter().map(|s| (s.id, s.name.as_str())));
    let mut empty_spaces = Vec::new();
    for (space, space_name) in spaces {
        if label.is_some() || occupied.contains(&space) {
            continue;
        }
        let score = match (&address, exact) {
            (Some(id), _) => id.matches_space(space).then_some(0),
            (_, Some(id)) => (SpaceId::new(id) == Some(space)).then_some(0),
            _ if name.is_some() || query.is_empty() => {
                rank(query, &words, &[], "", space_name, "", &machine)
            }
            _ => rank(
                query,
                &words,
                &[space.to_string()],
                "",
                space_name,
                "",
                &machine,
            ),
        };
        if let Some(score) = score {
            empty_spaces.push(EmptySpace {
                score,
                space,
                space_name,
            });
        }
    }
    if !query.is_empty() && exact.is_none() && address.is_none() {
        results.sort_by_key(|r| r.score);
        empty_spaces.sort_by_key(|r| r.score);
    }
    present(Search {
        layout: &layout,
        results,
        empty_spaces,
    })
}

#[derive(Clone, Copy, PartialEq, Eq, Serialize)]
enum ProjectFilter {
    #[serde(rename = "unbound")]
    Unbound,
    #[serde(untagged)]
    Bound(ProjectId),
}

impl ProjectFilter {
    fn parse(value: &str) -> io::Result<Self> {
        match value {
            "unbound" => Ok(Self::Unbound),
            _ => Ok(Self::Bound(value.parse().map_err(io::Error::other)?)),
        }
    }

    fn matches(self, project: Option<ProjectId>) -> bool {
        match self {
            Self::Unbound => project.is_none(),
            Self::Bound(id) => project == Some(id),
        }
    }
}

#[derive(Serialize)]
struct ProcessMatch {
    #[serde(skip)]
    score: u8,
    task: TaskId,
    target: Target,
    space: SpaceId,
    tab: TabId,
    parked: bool,
    foreground: Option<i32>,
    processes: Vec<ProcessInfo>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct ProcessSearch<'a> {
    instance: Instance,
    revision: Revision,
    #[serde(skip_serializing_if = "Option::is_none")]
    projects: Option<&'a [ProjectFilter]>,
    space: Option<SpaceId>,
    #[serde(skip_serializing_if = "Option::is_none")]
    tab: Option<TabId>,
    state: Option<content::State>,
    eligible: usize,
    scanned: usize,
    observed: usize,
    incomplete: bool,
    limited: bool,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    unavailable: Vec<TaskId>,
    results: Vec<ProcessMatch>,
}

// The keeper walks parents before children. Start at the leaves to include
// each observed wrapper once, even for pipelines and nested foreground jobs.
// A process group is not evidence of which process sent an OSC record.
pub(super) fn foreground(tree: &mut ProcessTree) {
    let Some(group) = tree.status.foreground else {
        tree.incomplete |= tree.status.exit.is_none();
        tree.processes.clear();
        return;
    };
    let mut visible = HashSet::new();
    for p in tree.processes.iter().rev() {
        if matches!(p.state.as_str(), "Z" | "X" | "x") {
            continue;
        }
        if p.group == group || visible.contains(&p.pid) {
            visible.insert(p.pid);
            if p.pid != tree.status.pid {
                visible.insert(p.parent);
            }
        }
    }
    tree.processes
        .retain(|p| visible.contains(&p.pid) && !matches!(p.state.as_str(), "Z" | "X" | "x"));
    tree.incomplete |=
        visible.len() != tree.processes.len() || (visible.is_empty() && tree.status.exit.is_none());
}

// An explicit process search is separate from the fast task index. Bound
// both the walk and the result even if many tasks have large process trees.
pub(super) fn processes(client: &mut Client, args: &[String]) -> io::Result<()> {
    const LIMIT: usize = 1024;
    let (query, args) = match args {
        [flag, value, rest @ ..] if flag == "--" => (value.as_str(), rest),
        [value, rest @ ..] if !value.starts_with("--") => (value.as_str(), rest),
        _ => ("", args),
    };
    let scope = content::Scope::placement(args)?;
    if scope.state == Some(content::State::Ended) {
        return Err(invalid());
    }
    let (layout, _) = tabs::tabs(client)?;
    if let Err(reason) = scope.validate(&layout) {
        return print_outcome(Outcome::Refused(reason));
    }
    let tasks: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b)).collect();
    let query = query.trim().to_lowercase();
    let pid = query.parse::<u32>().ok();
    let mut report = ProcessSearch {
        instance: layout.instance,
        revision: layout.revision,
        projects: scope.projects.as_deref(),
        space: scope.space,
        tab: scope.tab,
        state: scope.state,
        eligible: 0,
        scanned: 0,
        observed: 0,
        incomplete: false,
        limited: false,
        unavailable: Vec::new(),
        results: Vec::new(),
    };
    let deadline = Instant::now() + Duration::from_secs(3);
    for (tab, place, state) in scope.tabs(&layout, &tasks) {
        if state == content::State::Ended {
            if scope.tab.is_some() {
                return print_outcome(Outcome::Refused(Refusal::Stale));
            }
            continue;
        }
        // Keep counting eligible tasks even after the observation budget
        // runs out. Out-of-scope trees never consume any of that budget.
        report.eligible += 1 + tab.splits.len();
        for target in tab.targets() {
            if report.observed == LIMIT || Instant::now() >= deadline {
                report.limited = true;
                break;
            }
            let task = tasks.get(&target.run).ok_or_else(invalid)?.task;
            let mut tree = match client.request(Action::Processes { target })? {
                Outcome::Processes(tree) => tree,
                Outcome::Refused(Refusal::Offline | Refusal::Unknown) => {
                    report.incomplete = true;
                    report.unavailable.push(task);
                    continue;
                }
                Outcome::Refused(reason) => return Err(io::Error::other(format!("{reason:?}"))),
                _ => return Err(invalid()),
            };
            if tree.status.target != target {
                return Err(invalid());
            }
            report.scanned += 1;
            report.incomplete |= tree.incomplete;
            let remaining = LIMIT - report.observed;
            if tree.processes.len() > remaining {
                tree.processes.truncate(remaining);
                report.limited = true;
            }
            report.observed += tree.processes.len();
            let mut score = u8::MAX;
            tree.processes.retain(|p| {
                if matches!(p.state.as_str(), "Z" | "X" | "x") {
                    return false;
                }
                if query.is_empty() || Some(p.pid) == pid {
                    score = 0;
                    return true;
                }
                let Some(name) = &p.executable else {
                    return false;
                };
                let name = name.to_lowercase();
                let Some(at) = name.find(&query) else {
                    return false;
                };
                score = score.min(if name == query {
                    1
                } else if at == 0 {
                    2
                } else {
                    3
                });
                true
            });
            if !tree.processes.is_empty() {
                report.results.push(ProcessMatch {
                    score,
                    task,
                    target,
                    tab: tab.id,
                    space: place,
                    parked: tab.hold.is_some(),
                    foreground: tree.status.foreground,
                    processes: tree.processes,
                });
            }
        }
    }
    // A topology change invalidates the address projection. Process changes
    // alone are normal: the returned names and PIDs are observations, not keys.
    let (after, _) = tabs::tabs(client)?;
    if after.instance != layout.instance || after.revision != layout.revision {
        return Err(io::Error::other("Layout changed during process search"));
    }
    report.incomplete |= report.limited;
    if !query.is_empty() {
        report.results.sort_by_key(|r| r.score);
    }
    print(&report)
}

// The original capture remains readable on older keepers, under connection
// pressure or if a frame changes during the optional mapped text lookup.
fn evidence_cells(target: Target, frame: Revision, text: &str) -> Option<output::Cells> {
    let mut reader = Client::text_view().ok()?;
    if reader.instance() != target.instance {
        return None;
    }
    let grid = reader.viewport(target, None).ok()??;
    if grid.frame != frame
        || !output::screen_rows(&grid)
            .map(|(row, _)| row)
            .eq(text.split('\n'))
    {
        return None;
    }
    output::Cells::from_screen(grid, text).ok()
}

pub fn evidence(client: &mut Client, value: &str, args: &[String]) -> io::Result<()> {
    let Selector::Task(task) = selector(value, false)? else {
        return Err(invalid());
    };
    let location = client.resolve(Selector::Task(task))?;
    let (args, with_cells) = output::cell_option(args);
    if location.task != task || !pinned(location.target, args)?.is_empty() {
        return Err(invalid());
    }
    let cut = client
        .snapshot(location.target, None)?
        .ok_or_else(invalid)?;
    // A busy terminal can move while we read. Keep the original screen,
    // but never attach a later frame's status or scrollback to it.
    let status = client.wait(location.target, 0)?;
    let same = status.target == location.target && status.frame == cut.frame;
    let history = if same && client.supports("pane.history") {
        match client.request(Action::History {
            target: location.target,
            frame: Some(cut.frame),
            start: 0,
            count: 1,
            styled: false,
        })? {
            Outcome::History {
                frame,
                retained,
                gap,
                start: 0,
                ..
            } if frame == cut.frame => Some((retained, gap)),
            Outcome::Refused(_) => None,
            _ => return Err(invalid()),
        }
    } else {
        None
    };
    #[derive(Serialize)]
    #[serde(rename_all = "camelCase")]
    struct Evidence {
        task: TaskId,
        target: Target,
        frame: Revision,
        finished: bool,
        closed: Option<OperationId>,
        exit: Option<i32>,
        eof: Option<bool>,
        retained: Option<u32>,
        history_gap: Option<bool>,
        text: String,
        #[serde(skip_serializing_if = "Option::is_none")]
        cells: Option<output::Cells>,
    }
    let cells = if with_cells && same && client.supports("viewport.cells") {
        evidence_cells(location.target, cut.frame, &cut.text)
    } else {
        None
    };
    print(&Evidence {
        task,
        target: location.target,
        frame: cut.frame,
        finished: cut.finished,
        closed: location.closed,
        exit: same.then_some(status.exit).flatten(),
        eof: same.then_some(status.eof),
        retained: history.map(|(n, _)| n),
        history_gap: history.map(|(_, gap)| gap),
        text: cut.text,
        cells,
    })
}
