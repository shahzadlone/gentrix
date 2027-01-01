//! An explicit, client-local scan, not an index. Neither the request to the
//! keeper nor the response to the desktop contains the search string.
use super::*;
use gentrix_client::Grid;

pub(crate) mod prompts;

#[derive(Default)]
struct Scope {
    space: Option<SpaceId>,
    state: Option<State>,
    revision: Option<Revision>,
    recent: u32,
    command: bool,
}

#[derive(Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
enum State {
    Open,
    Parked,
    Ended,
}

impl Scope {
    fn parse(mut args: &[String]) -> io::Result<Self> {
        let mut scope = Self::default();
        while !args.is_empty() {
            if args[0] == "--command" && !scope.command && scope.recent == 0 {
                scope.command = true;
                args = &args[1..];
                continue;
            }
            let [flag, value, rest @ ..] = args else {
                return Err(invalid());
            };
            match flag.as_str() {
                "--space" if scope.space.is_none() => {
                    scope.space = Some(value.parse().map_err(io::Error::other)?)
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
                "--recent" if !scope.command && scope.recent == 0 => {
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
}

#[derive(Serialize)]
struct Point {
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
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Report {
    instance: Instance,
    revision: Revision,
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
fn first(grid: &Grid, history: &[HistoryRow], needle: &str) -> Option<(Point, Point)> {
    let mut joined = String::new();
    let mut starts = Vec::new();
    let rows = history
        .iter()
        .map(|r| (r.text.as_str(), r.wrapped))
        // Screen evidence trims cursor padding and painted trailing spaces.
        .chain(
            grid.rows
                .iter()
                .map(|r| (r.text.trim_end_matches(' '), r.wrapped)),
        );
    let last = history.len() + grid.rows.len() - 1;
    for (index, (text, wrapped)) in rows.enumerate() {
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
        if wrapped && index != last {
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

fn literal(bytes: &mut Vec<u8>) -> io::Result<&str> {
    io::stdin().take(4097).read_to_end(bytes)?;
    let query = std::str::from_utf8(bytes).map_err(|_| io::Error::other("Expected UTF-8"))?;
    if query.is_empty() || query.len() > 4096 || query.chars().any(char::is_control) {
        return Err(io::Error::other(
            "Expected 1..4096 literal UTF-8 bytes on stdin without controls or trailing newline",
        ));
    }
    Ok(query)
}

pub(crate) fn scan(client: &mut Client, args: &[String]) -> io::Result<()> {
    let scope = Scope::parse(args)?;
    let mut bytes = zeroize::Zeroizing::new(Vec::with_capacity(4097));
    let query = literal(&mut bytes)?;
    let (layout, _) = tabs::tabs(client)?;
    if scope.revision.is_some_and(|r| r != layout.revision) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    if scope
        .space
        .is_some_and(|s| !gentrix_core::layout::has_space(&layout, s))
    {
        return print_outcome(Outcome::Refused(Refusal::Missing));
    }
    // Command search never requests a viewport. In particular, a missing
    // mark cannot silently expand the read to an unfinished input line.
    let mut view = if scope.command {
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
    let tasks: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b.task)).collect();
    let mut report = Report {
        instance: layout.instance,
        revision: layout.revision,
        eligible: 0,
        scanned: 0,
        unavailable: 0,
        limited: false,
        coverage: if scope.command {
            Coverage::Command {
                missing_commands: 0,
                unsupported_commands: 0,
            }
        } else {
            Coverage::Output {
                history_gaps: 0,
                alternate_screens: 0,
            }
        },
        results: Vec::new(),
    };
    let deadline = Instant::now() + Duration::from_secs(3);
    for tab in &layout.tabs {
        let space = tab.space.unwrap_or(layout.space);
        let state = if tab.end.is_some() {
            State::Ended
        } else if tab.hold.is_some() {
            State::Parked
        } else {
            State::Open
        };
        if scope.space.is_some_and(|s| space != s) || scope.state.is_some_and(|s| state != s) {
            continue;
        }
        for target in tab.targets() {
            report.eligible += 1;
            if report.eligible > 64 || Instant::now() >= deadline {
                report.limited = true;
                continue;
            }
            let observed = match &mut report.coverage {
                Coverage::Command {
                    missing_commands,
                    unsupported_commands,
                } => {
                    let cut = match client.marked(target, None, MarkedScope::Command, false)? {
                        Ok(cut) => cut,
                        Err(Refusal::Missing) => {
                            *missing_commands += 1;
                            continue;
                        }
                        Err(Refusal::Unsupported) => {
                            *unsupported_commands += 1;
                            continue;
                        }
                        Err(
                            Refusal::Gap | Refusal::Busy | Refusal::Exhausted | Refusal::Offline,
                        ) => {
                            report.unavailable += 1;
                            continue;
                        }
                        Err(reason) => return print_outcome(Outcome::Refused(reason)),
                    };
                    let frame = cut.frame;
                    let text = zeroize::Zeroizing::new(cut.into_text());
                    text.find(query).map(|at| {
                        let command_start = text[..at].encode_utf16().count();
                        let command_end = command_start + query.encode_utf16().count();
                        (
                            frame,
                            Position::Command {
                                command_start,
                                command_end,
                            },
                        )
                    })
                }
                Coverage::Output {
                    history_gaps,
                    alternate_screens,
                } => {
                    let Some(grid) = view.as_mut().unwrap().viewport(target, None)? else {
                        return Err(invalid());
                    };
                    let (history, gap) = match output::recent(client, &grid, scope.recent) {
                        Ok(result) => result,
                        Err(Refusal::Gap | Refusal::Busy | Refusal::Exhausted) => {
                            report.unavailable += 1;
                            continue;
                        }
                        Err(reason) => return print_outcome(Outcome::Refused(reason)),
                    };
                    *history_gaps += usize::from(gap == Some(true));
                    *alternate_screens += usize::from(grid.modes.alternate);
                    first(&grid, &history, query).map(|(start, end)| {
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
                    })
                }
            };
            report.scanned += 1;
            if let Some((frame, position)) = observed {
                report.results.push(Hit {
                    task: *tasks.get(&target.run).ok_or_else(invalid)?,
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
