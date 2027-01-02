//! Read-only waits and captures. Text is matched locally against individual committed cuts;
//! only the original target and progress counters go to the wait service.
use super::*;
use gentrix_client::Grid;

pub(super) fn progress(
    client: &mut Client,
    target: Target,
    after: Option<OutputMark>,
    millis: u32,
) -> io::Result<OutputProgress> {
    match bounded_wait(
        client,
        Action::WaitOutput {
            target,
            after,
            millis,
        },
    )? {
        Outcome::Output(p)
            if p.target == target
                && p.bells.is_some() == matches!(after, Some(OutputMark::Bells(_)))
                && p.bells.is_none_or(|n| n <= p.parsed) =>
        {
            Ok(p)
        }
        _ => Err(invalid()),
    }
}

fn resume(target: Target, count: u64, bells: bool) -> String {
    format!(
        "{}{}:{}:{}:{}:{}:{}:{count}",
        if bells { "bells:" } else { "" },
        target.instance.boot,
        target.instance.keeper,
        target.pane,
        target.occupant.0,
        target.run,
        target.attempt
    )
}

fn counters(p: OutputProgress, after: Option<u64>) -> serde_json::Value {
    if let Some(bells) = p.bells {
        return serde_json::json!({
            "target":p.target, "resume":resume(p.target, bells.0, true), "bells":bells,
            "newBells":after.map(|n| Revision(bells.0 - n)), "eof":p.eof
        });
    }
    serde_json::json!({
        "target":p.target, "resume":resume(p.target, p.parsed.0, false), "parsed":p.parsed,
        "newBytes":after.map(|n| Revision(p.parsed.0 - n)), "eof":p.eof
    })
}

pub fn cursor(client: &mut Client, target: Target, bells: bool) -> io::Result<()> {
    let mark = bells.then_some(OutputMark::Bells(Revision(0)));
    println!("{}", counters(progress(client, target, mark, 0)?, None));
    Ok(())
}

fn finish(
    mut cut: serde_json::Value,
    observe: bool,
    until: &str,
    matched: bool,
    eof: bool,
) -> io::Result<()> {
    if observe {
        cut["until"] = until.into();
        cut["observed"] = matched.into();
        cut["outcome"] = (if matched {
            "match"
        } else if eof {
            "eof"
        } else {
            "deadline"
        })
        .into();
    } else if !matched {
        return Err(if eof {
            io::Error::other("end of output without a match")
        } else {
            io::ErrorKind::TimedOut.into()
        });
    }
    println!("{cut}");
    Ok(())
}

fn advance(
    client: &mut Client,
    target: Target,
    mark: OutputMark,
    deadline: Instant,
) -> io::Result<OutputProgress> {
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        let millis = remaining.as_millis().min(5000) as u32;
        let p = progress(client, target, Some(mark), millis)?;
        let (now, then) = match mark {
            OutputMark::Frame(n) => (p.frame, n),
            OutputMark::Parsed(n) => (p.parsed, n),
            OutputMark::Bells(n) => (p.bells.ok_or_else(invalid)?, n),
        };
        if now < then {
            return Err(io::Error::other(gentrix_client::Refused(Refusal::Gap)));
        }
        if now > then || p.eof || millis == 0 || Instant::now() >= deadline {
            return Ok(p);
        }
    }
}

fn validate_literal(query: &str) -> io::Result<()> {
    if query.is_empty() || query.len() > 4096 || query.chars().any(char::is_control) {
        return Err(io::Error::other(
            "Expected 1..4096 literal UTF-8 bytes without controls or trailing newline",
        ));
    }
    Ok(())
}

pub(super) fn read_literal() -> io::Result<zeroize::Zeroizing<String>> {
    let mut query = zeroize::Zeroizing::new(String::with_capacity(4097));
    io::stdin()
        .take(4097)
        .read_to_string(&mut query)
        .map_err(|_| io::Error::other("Expected UTF-8 on stdin"))?;
    validate_literal(&query)?;
    Ok(query)
}

struct Pattern<'a> {
    text: &'a str,
    physical: bool,
    line: bool,
    partial: String,
}

impl Pattern<'_> {
    fn matches(&self, row: &str) -> bool {
        if self.line {
            row == self.text
        } else {
            row.contains(self.text)
        }
    }

    fn row(&mut self, text: &str, wrapped: bool) -> bool {
        if self.physical || (!wrapped && self.partial.is_empty()) {
            return self.matches(text);
        }
        self.partial.push_str(text);
        if wrapped {
            return false;
        }
        let found = self.matches(&self.partial);
        self.partial.clear();
        found
    }
}

pub(super) fn cell_option(args: &[String]) -> (&[String], bool) {
    match args {
        [rest @ .., flag] if flag == "--cells" => (rest, true),
        _ => (args, false),
    }
}

#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Cells {
    pub columns: u16,
    screen: Vec<Vec<CellSpan>>,
}

impl Cells {
    pub(super) fn from_screen(grid: Grid, text: &str) -> Result<Self, Refusal> {
        let columns = grid.size.cols;
        let mut screen = Vec::with_capacity(grid.rows.len());
        let mut lines = text.split('\n');
        for row in grid.rows {
            let spans = match std::sync::Arc::try_unwrap(row) {
                Ok(row) => row.spans,
                Err(row) => row.spans.clone(),
            }
            .ok_or(Refusal::Unsupported)?;
            validate_spans(lines.next().ok_or(Refusal::Gap)?, columns, &spans)?;
            screen.push(spans);
        }
        if lines.next().is_some() {
            return Err(Refusal::Gap);
        }
        Ok(Self { columns, screen })
    }
}

// Positions read back through capture/evidence use physical lines. Omit
// cursor padding and painted blanks only at the end of a logical line.
pub(super) fn screen_rows(grid: &Grid) -> impl Iterator<Item = (&str, bool)> {
    grid.rows.iter().enumerate().map(|(i, row)| {
        if row.wrapped && i + 1 < grid.rows.len() {
            (row.text.as_str(), true)
        } else {
            (row.text.trim_end_matches(' '), false)
        }
    })
}

#[derive(Default)]
pub(super) struct Recent {
    pub rows: Vec<HistoryRow>,
    pub gap: Option<bool>,
    pub omitted: u32,
}

// The history API numbers rows from the oldest. Pin the count and every
// subsequent page to this viewport, even across the history/screen seam.
pub(super) fn recent(
    client: &mut Client,
    grid: &Grid,
    count: u32,
    styled: bool,
) -> Result<Recent, Refusal> {
    if count == 0 || grid.modes.alternate {
        return Ok(Recent::default());
    }
    if styled && !client.supports("pane.styled") {
        return Err(Refusal::Unsupported);
    }
    let mut start = 0;
    let mut meta = None;
    let mut history = Vec::new();
    loop {
        let limit = if meta.is_none() { 1 } else { count as u16 };
        let (frame, retained, gap, offset, rows) = match client
            .request(Action::History {
                target: grid.target,
                frame: Some(grid.frame),
                start,
                count: limit,
                styled,
            })
            .map_err(|_| Refusal::Offline)?
        {
            Outcome::History {
                frame,
                retained,
                gap,
                start,
                rows,
            } => (frame, retained, gap, start, rows),
            Outcome::Refused(reason) => return Err(reason),
            _ => return Err(Refusal::Invalid),
        };
        if frame != grid.frame
            || offset != start
            || start > retained
            || rows.len() > usize::from(limit)
            || rows.len() > (retained - start) as usize
            || (rows.is_empty() && start != retained)
            || *meta.get_or_insert((retained, gap)) != (retained, gap)
        {
            return Err(Refusal::Gap);
        }
        if start == 0 && retained > count {
            start = retained - count;
            continue;
        }
        if styled {
            for row in &rows {
                validate_paints(&row.text, row.paint.as_deref().ok_or(Refusal::Exhausted)?)?;
                validate_spans(
                    &row.text,
                    grid.size.cols,
                    row.spans.as_deref().ok_or(Refusal::Unsupported)?,
                )?;
            }
        }
        start += rows.len() as u32;
        history.extend(rows);
        if start == retained {
            return Ok(Recent {
                rows: history,
                gap: Some(gap),
                omitted: retained.saturating_sub(count),
            });
        }
    }
}

pub(super) fn history_count(rows: &str) -> io::Result<u32> {
    let count = rows.parse::<u32>().map_err(|_| invalid())?;
    if !(1..=64).contains(&count) {
        return Err(io::Error::other("expected 1..64 recent history rows"));
    }
    Ok(count)
}

pub fn wait(
    client: &mut Client,
    target: Target,
    seconds: &str,
    args: &[String],
    observe: bool,
) -> io::Result<()> {
    let timeout = Duration::from_secs(seconds.parse::<u32>().map_err(|_| invalid())?.into());
    let (count, literal, options) = match args {
        [flag, cursor, rest @ ..]
            if matches!(flag.as_str(), "--after" | "--after-bell")
                && check_pin(target, rest, observe)?.is_empty() =>
        {
            let bells = flag == "--after-bell";
            let (_, value) = cursor.rsplit_once(':').ok_or_else(invalid)?;
            let n = value.parse::<u64>().map_err(|_| invalid())?;
            if *cursor != resume(target, n, bells) {
                if observe {
                    report_refusal(Refusal::Stale);
                }
                return Err(io::Error::other("Stale or invalid output cursor"));
            }
            let (mark, until) = if bells {
                (OutputMark::Bells(Revision(n)), "bells")
            } else {
                (OutputMark::Parsed(Revision(n)), "bytes")
            };
            let p = advance(client, target, mark, Instant::now() + timeout)?;
            return finish(
                counters(p, Some(n)),
                observe,
                until,
                p.bells.unwrap_or(p.parsed).0 > n,
                p.eof,
            );
        }
        [flag, text, rest @ ..] if flag == "--screen" => (0, Some(text), rest),
        [flag, rows, text, rest @ ..] if flag == "--recent" => {
            (history_count(rows)?, Some(text), rest)
        }
        [input, flag, rest @ ..] if input == "--stdin" && flag == "--screen" => (0, None, rest),
        [input, flag, rows, rest @ ..] if input == "--stdin" && flag == "--recent" => {
            (history_count(rows)?, None, rest)
        }
        _ => return Err(invalid()),
    };
    // Check the full destination and flags before accepting private input.
    // A literal in the original argument form can still be an option name.
    let (mut physical, mut line) = (false, false);
    for option in check_pin(target, options, observe)? {
        match option.as_str() {
            "--physical" if !physical => physical = true,
            "--line" if !line => line = true,
            _ => return Err(invalid()),
        }
    }
    let input;
    let text = if let Some(value) = literal {
        validate_literal(value)?;
        value.as_str()
    } else {
        input = read_literal()?;
        input.as_str()
    };
    let mut pattern = Pattern {
        text,
        physical,
        line,
        partial: String::new(),
    };
    let deadline = Instant::now() + timeout;
    let mut grid = client.viewport(target, None)?.ok_or_else(invalid)?;
    let mut existing = true;
    loop {
        let Recent {
            rows: history, gap, ..
        } = recent(client, &grid, count, false)
            .map_err(|reason| io::Error::other(gentrix_client::Refused(reason)))?;
        let mut rows = history
            .iter()
            .map(|r| (&r.text, r.wrapped))
            .chain(grid.rows.iter().map(|r| (&r.text, r.wrapped)));
        let matched = rows.any(|(text, wrapped)| pattern.row(text, wrapped))
            || pattern.matches(&pattern.partial);
        let mut ended = false;
        if !matched {
            pattern.partial.clear();
            let p = advance(client, target, OutputMark::Frame(grid.frame), deadline)?;
            if p.frame > grid.frame && Instant::now() < deadline {
                grid = client
                    .viewport(target, Some(&grid))?
                    .filter(|g| g.frame >= p.frame)
                    .ok_or_else(invalid)?;
                existing = false;
                continue;
            }
            // Never claim EOF without checking the final frame. If the
            // deadline won, report only the last fully searched cut.
            ended = p.frame == grid.frame && p.eof;
        }
        return finish(
            serde_json::json!({
                "target":target, "frame":grid.frame, "resume":resume(target, grid.parsed.0, false),
                "existing":matched && existing, "alternate":grid.modes.alternate, "historyRows":history.len(),
                "historyGap":gap, "physical":pattern.physical, "line":pattern.line
            }),
            observe,
            if count == 0 { "screen" } else { "recent" },
            matched,
            ended,
        );
    }
}
