//! An explicit, client-local scan, not an index. Neither the request to the
//! keeper nor the response to the desktop contains the search string.
use super::*;

pub(crate) mod folders;
pub(crate) mod prompts;

#[derive(Default)]
pub(super) struct Scope {
    pub(super) projects: Option<Vec<ProjectFilter>>,
    pub(super) space: Option<SpaceId>,
    pub(super) tab: Option<TabId>,
    pub(super) state: Option<State>,
    revision: Option<Revision>,
    recent: u32,
    marked: Option<MarkedScope>,
}

#[derive(Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub(super) enum State {
    Open,
    Parked,
    Ended,
}

impl Scope {
    pub(super) fn placement(args: &[String]) -> io::Result<Self> {
        let scope = Self::parse(args)?;
        if scope.marked.is_some() || scope.recent != 0 {
            return Err(invalid());
        }
        Ok(scope)
    }

    fn parse(mut args: &[String]) -> io::Result<Self> {
        let mut scope = Self::default();
        while !args.is_empty() {
            if matches!(args[0].as_str(), "--command" | "--output")
                && scope.marked.is_none()
                && scope.recent == 0
            {
                scope.marked = Some(if args[0] == "--command" {
                    MarkedScope::Command
                } else {
                    MarkedScope::Output
                });
                args = &args[1..];
                continue;
            }
            let [flag, value, rest @ ..] = args else {
                return Err(invalid());
            };
            match flag.as_str() {
                "--projects" if scope.projects.is_none() => {
                    let mut projects = Vec::new();
                    for entry in value.split(',') {
                        let project = ProjectFilter::parse(entry)?;
                        if projects.len() == 256 || projects.contains(&project) {
                            return Err(invalid());
                        }
                        projects.push(project);
                    }
                    scope.projects = Some(projects);
                }
                "--space" if scope.space.is_none() => {
                    scope.space = Some(value.parse().map_err(io::Error::other)?)
                }
                "--tab" if scope.tab.is_none() => {
                    scope.tab = Some(value.parse().map_err(io::Error::other)?)
                }
                "--state" if scope.state.is_none() => {
                    scope.state = Some(match value.as_str() {
                        "open" => State::Open,
                        "parked" => State::Parked,
                        "ended" => State::Ended,
                        _ => return Err(invalid()),
                    })
                }
                "--layout" if scope.revision.is_none() => {
                    let n = value.parse::<u64>().map_err(|_| invalid())?;
                    if n.to_string() != *value {
                        return Err(invalid());
                    }
                    scope.revision = Some(Revision(n));
                }
                "--recent" if scope.marked.is_none() && scope.recent == 0 => {
                    scope.recent = value.parse().map_err(|_| invalid())?;
                    if !(1..=64).contains(&scope.recent) {
                        return Err(io::Error::other("Expected 1..64 recent rows"));
                    }
                }
                _ => return Err(invalid()),
            }
            args = rest;
        }
        Ok(scope)
    }

    pub(super) fn validate(&self, layout: &Layout) -> Result<(), Refusal> {
        if self.revision.is_some_and(|r| r != layout.revision) {
            return Err(Refusal::Stale);
        }
        if self
            .space
            .is_some_and(|id| !gentrix_core::layout::has_space(layout, id))
        {
            return Err(Refusal::Missing);
        }
        // An exact tab is a placement guard. Don't report an empty search
        // if it was removed, moved out of scope, parked or ended.
        if let Some(id) = self.tab
            && self
                .matching_tabs(layout, |run| layout.tasks.iter().find(|b| b.run == run))
                .next()
                .is_none()
        {
            return Err(if layout.tabs.iter().any(|tab| tab.id == id) {
                Refusal::Stale
            } else {
                Refusal::Missing
            });
        }
        Ok(())
    }

    fn includes(&self, project: Option<ProjectId>) -> bool {
        self.projects
            .as_ref()
            .is_none_or(|filters| filters.iter().any(|filter| filter.matches(project)))
    }

    pub(super) fn tabs<'a>(
        &self,
        layout: &'a Layout,
        bindings: &HashMap<RunId, &'a Binding>,
    ) -> impl Iterator<Item = (&'a Tab, SpaceId, State)> {
        self.matching_tabs(layout, move |run| bindings.get(&run).copied())
    }

    fn matching_tabs<'a>(
        &self,
        layout: &'a Layout,
        binding: impl Fn(RunId) -> Option<&'a Binding>,
    ) -> impl Iterator<Item = (&'a Tab, SpaceId, State)> {
        layout.tabs.iter().filter_map(move |tab| {
            if self.tab.is_some_and(|id| id != tab.id) {
                return None;
            }
            let space = tab.space.unwrap_or(layout.space);
            let state = if tab.end.is_some() {
                State::Ended
            } else if tab.hold.is_some() {
                State::Parked
            } else {
                State::Open
            };
            if self.space.is_some_and(|s| space != s) || self.state.is_some_and(|s| state != s) {
                return None;
            }
            // Split and transfer require the same project throughout a tab.
            // Check every member before admitting the tab to a private scan;
            // a missing binding is not evidence of an unbound launch.
            if self.projects.is_some()
                && !tab
                    .targets()
                    .all(|target| binding(target.run).is_some_and(|b| self.includes(b.project)))
            {
                return None;
            }
            Some((tab, space, state))
        })
    }
}

#[derive(Serialize)]
pub(crate) struct Point {
    row: i32,
    column: usize,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Hit {
    task: TaskId,
    target: Target,
    space: SpaceId,
    tab: TabId,
    tab_revision: Revision,
    state: State,
    frame: Revision,
    #[serde(flatten)]
    position: Position,
}

#[derive(Serialize)]
#[serde(untagged, rename_all_fields = "camelCase")]
enum Position {
    Output {
        alternate: bool,
        history_rows: usize,
        history_gap: Option<bool>,
        start: Point,
        end: Point,
    },
    Command {
        command_start: usize,
        command_end: usize,
    },
    MarkedOutput {
        output_start: usize,
        output_end: usize,
    },
}

#[derive(Serialize)]
#[serde(untagged, rename_all_fields = "camelCase")]
enum Coverage {
    Output {
        history_gaps: usize,
        alternate_screens: usize,
    },
    Command {
        missing_commands: usize,
        unsupported_commands: usize,
    },
    MarkedOutput {
        missing_outputs: usize,
        unsupported_outputs: usize,
    },
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Report<'a> {
    instance: Instance,
    revision: Revision,
    #[serde(skip_serializing_if = "Option::is_none")]
    projects: Option<&'a [ProjectFilter]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    tab: Option<TabId>,
    eligible: usize,
    scanned: usize,
    unavailable: usize,
    limited: bool,
    #[serde(flatten)]
    coverage: Coverage,
    results: Vec<Hit>,
}

// Keep physical row boundaries until after the literal search. A start at a
// soft wrap belongs to the next row, an exclusive end to the preceding row.
pub(crate) fn first_literal<'a>(
    history: &'a [HistoryRow],
    screen: impl Iterator<Item = (&'a str, bool)>,
    needle: &str,
) -> Option<(Point, Point)> {
    let mut joined = String::new();
    let mut starts = Vec::new();
    let mut rows = history
        .iter()
        .map(|r| (r.text.as_str(), r.wrapped))
        .chain(screen)
        .enumerate()
        .peekable();
    while let Some((index, (text, wrapped))) = rows.next() {
        let row = index as i32 - history.len() as i32;
        if starts.is_empty() && !wrapped {
            if let Some(at) = text.find(needle) {
                let column = text[..at].encode_utf16().count();
                return Some((
                    Point { row, column },
                    Point {
                        row,
                        column: column + needle.encode_utf16().count(),
                    },
                ));
            }
            continue;
        }
        starts.push(joined.len());
        joined.push_str(text);
        if wrapped && rows.peek().is_some() {
            continue;
        }
        if let Some(at) = joined.find(needle) {
            let point = |offset: usize, index: usize| Point {
                row: row + 1 - (starts.len() - index) as i32,
                column: joined[starts[index]..offset].encode_utf16().count(),
            };
            let end = at + needle.len();
            return Some((
                point(at, starts.partition_point(|n| *n <= at) - 1),
                point(end, starts.partition_point(|n| *n < end) - 1),
            ));
        }
        starts.clear();
        joined.clear();
    }
    None
}

// A refused observation is not a miss. Keep other panes' results only for
// per-frame failures, never for a broken transport or a mismatched target.
fn unavailable(reason: Refusal) -> bool {
    matches!(
        reason,
        Refusal::Gap | Refusal::Busy | Refusal::Exhausted | Refusal::Offline
    )
}

pub(crate) fn scan(client: &mut Client, args: &[String]) -> io::Result<()> {
    let scope = Scope::parse(args)?;
    let bytes = output::read_literal()?;
    let query = bytes.as_str();
    let (layout, _) = tabs::tabs(client)?;
    if let Err(reason) = scope.validate(&layout) {
        return print_outcome(Outcome::Refused(reason));
    }
    // A missing mark never expands the read to a screen or an unfinished input line.
    let mut view = if scope.marked.is_some() {
        if !client.supports("pane.marked") {
            return print_outcome(Outcome::Refused(Refusal::Unsupported));
        }
        None
    } else {
        let view = Client::text_view()?;
        if view.instance() != layout.instance {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
        Some(view)
    };
    let tasks: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b)).collect();
    let mut report = Report {
        instance: layout.instance,
        revision: layout.revision,
        projects: scope.projects.as_deref(),
        tab: scope.tab,
        eligible: 0,
        scanned: 0,
        unavailable: 0,
        limited: false,
        coverage: match scope.marked {
            Some(MarkedScope::Command) => Coverage::Command {
                missing_commands: 0,
                unsupported_commands: 0,
            },
            Some(MarkedScope::Output) => Coverage::MarkedOutput {
                missing_outputs: 0,
                unsupported_outputs: 0,
            },
            None => Coverage::Output {
                history_gaps: 0,
                alternate_screens: 0,
            },
        },
        results: Vec::new(),
    };
    let marked = scope
        .marked
        .map(|kind| (kind, query.encode_utf16().count()));
    let deadline = Instant::now() + Duration::from_secs(3);
    for (tab, space, state) in scope.tabs(&layout, &tasks) {
        for target in tab.targets() {
            report.eligible += 1;
            if report.eligible > 64 || Instant::now() >= deadline {
                report.limited = true;
                continue;
            }
            let observed = match &mut report.coverage {
                Coverage::Command {
                    missing_commands: missing,
                    unsupported_commands: unsupported,
                }
                | Coverage::MarkedOutput {
                    missing_outputs: missing,
                    unsupported_outputs: unsupported,
                } => {
                    let (kind, units) = marked.unwrap();
                    let cut = match client.marked(target, None, kind, false)? {
                        Ok(cut) => cut,
                        Err(Refusal::Missing) => {
                            *missing += 1;
                            continue;
                        }
                        Err(Refusal::Unsupported) => {
                            *unsupported += 1;
                            continue;
                        }
                        Err(reason) if unavailable(reason) => {
                            report.unavailable += 1;
                            continue;
                        }
                        Err(reason) => return print_outcome(Outcome::Refused(reason)),
                    };
                    let frame = cut.frame;
                    let text = zeroize::Zeroizing::new(cut.into_text());
                    text.find(query).map(|at| {
                        let start = text[..at].encode_utf16().count();
                        let end = start + units;
                        let position = match kind {
                            MarkedScope::Command => Position::Command {
                                command_start: start,
                                command_end: end,
                            },
                            MarkedScope::Output => Position::MarkedOutput {
                                output_start: start,
                                output_end: end,
                            },
                        };
                        (frame, position)
                    })
                }
                Coverage::Output {
                    history_gaps,
                    alternate_screens,
                } => {
                    let grid = match view.as_mut().unwrap().viewport(target, None) {
                        Ok(Some(grid)) => grid,
                        Ok(None) => return Err(invalid()),
                        Err(error)
                            if error
                                .get_ref()
                                .and_then(|e| e.downcast_ref::<gentrix_client::Refused>())
                                .is_some_and(|r| unavailable(r.0)) =>
                        {
                            report.unavailable += 1;
                            continue;
                        }
                        Err(error) => return Err(error),
                    };
                    let output::Recent {
                        rows: history, gap, ..
                    } = match output::recent(client, &grid, scope.recent, false) {
                        Ok(result) => result,
                        Err(reason) if unavailable(reason) => {
                            report.unavailable += 1;
                            continue;
                        }
                        Err(reason) => return print_outcome(Outcome::Refused(reason)),
                    };
                    *history_gaps += usize::from(gap == Some(true));
                    *alternate_screens += usize::from(grid.modes.alternate);
                    first_literal(&history, output::screen_rows(&grid), query).map(
                        |(start, end)| {
                            (
                                grid.frame,
                                Position::Output {
                                    alternate: grid.modes.alternate,
                                    history_rows: history.len(),
                                    history_gap: gap,
                                    start,
                                    end,
                                },
                            )
                        },
                    )
                }
            };
            report.scanned += 1;
            if let Some((frame, position)) = observed {
                report.results.push(Hit {
                    task: tasks.get(&target.run).ok_or_else(invalid)?.task,
                    target,
                    space,
                    tab: tab.id,
                    tab_revision: tab.revision,
                    state,
                    frame,
                    position,
                });
            }
        }
    }
    let (after, _) = tabs::tabs(client)?;
    if after.instance != layout.instance || after.revision != layout.revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print(&report)
}
