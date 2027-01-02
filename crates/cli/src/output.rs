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
        Outcome::Output(p) if p.target == target => Ok(p),
        _ => Err(invalid()),
    }
}

fn resume(target: Target, parsed: u64) -> String {
    format!(
        "{}:{}:{}:{}:{}:{}:{parsed}",
        target.instance.boot,
        target.instance.keeper,
        target.pane,
        target.occupant.0,
        target.run,
        target.attempt
    )
}

fn counters(p: OutputProgress, after: Option<u64>) -> serde_json::Value {
    serde_json::json!({
        "target":p.target, "resume":resume(p.target, p.parsed.0), "parsed":p.parsed,
        "newBytes":after.map(|n| Revision(p.parsed.0 - n)), "eof":p.eof
    })
}

pub fn cursor(client: &mut Client, target: Target) -> io::Result<()> {
    println!("{}", counters(progress(client, target, None, 0)?, None));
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

// The history API numbers rows from the oldest. Pin the count and every
// subsequent page to this viewport, even across the history/screen seam.
pub(super) fn recent(
    client: &mut Client,
    grid: &Grid,
    count: u32,
) -> Result<(Vec<HistoryRow>, Option<bool>), Refusal> {
    if count == 0 || grid.modes.alternate {
        return Ok((Vec::new(), None));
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
                styled: false,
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
        start += rows.len() as u32;
        history.extend(rows);
        if start == retained {
            return Ok((history, Some(gap)));
        }
    }
}

fn history_count(rows: &str) -> io::Result<u32> {
    let count = rows.parse::<u32>().map_err(|_| invalid())?;
    if !(1..=64).contains(&count) {
        return Err(io::Error::other("expected 1..64 recent history rows"));
    }
    Ok(count)
}

// The renderer reports a cluster boundary in UTF-16, not a byte or column
// offset. Include padding before the cursor but never its own cell.
fn before_cursor(grid: &Grid) -> io::Result<(usize, &str)> {
    let caret = grid
        .cursor
        .ok_or_else(|| io::Error::other("Program cursor hidden; no text captured"))?;
    let row = usize::from(caret.row);
    let text = &grid.rows[row].text;
    let mut units = caret.utf16;
    for (i, c) in text.char_indices() {
        if units == 0 {
            return Ok((row, &text[..i]));
        }
        units = units
            .checked_sub(c.len_utf16() as u32)
            .ok_or_else(invalid)?;
    }
    if units != 0 {
        return Err(invalid());
    }
    Ok((row, text))
}

pub(super) fn capture(client: &mut Client, target: Target, options: &[String]) -> io::Result<()> {
    let args = pinned(target, options)?;
    let (args, frame) = match args {
        [rest @ .., flag, value] if flag == "--frame" => {
            if args.len() == options.len() {
                return Err(io::Error::other("--frame requires --target JSON"));
            }
            (rest, Some(revision(value)?))
        }
        _ => (args, None),
    };
    if args.is_empty() {
        let snapshot = client.snapshot(target, None)?.ok_or_else(invalid)?;
        if frame.is_some_and(|f| f != snapshot.frame) {
            return Err(io::Error::other(gentrix_client::Refused(Refusal::Gap)));
        }
        return writeln!(io::stdout().lock(), "{}", snapshot.text);
    }
    if let [option] = args
        && matches!(option.as_str(), "--command" | "--output")
    {
        let scope = if option == "--command" {
            MarkedScope::Command
        } else {
            MarkedScope::Output
        };
        let cut = client
            .marked(target, frame, scope, false)?
            .map_err(|reason| {
                io::Error::other(format!("Marked display range unavailable: {reason:?}"))
            })?;
        return io::stdout().lock().write_all(cut.into_text().as_bytes());
    }
    let (args, count, before) = match args {
        [flag, n, rest @ ..] if flag == "--recent" => (rest, history_count(n)?, false),
        [flag, rest @ ..] if flag == "--before-cursor" => (rest, 0, true),
        _ => (args, 0, false),
    };
    let (mut logical, mut trim) = (false, false);
    for flag in args {
        match flag.as_str() {
            "--logical" if !logical => logical = true,
            "--trim-tail" if !trim => trim = true,
            _ => return Err(invalid()),
        }
    }
    let grid = client.viewport(target, None)?.ok_or_else(invalid)?;
    if frame.is_some_and(|f| f != grid.frame) {
        return Err(io::Error::other(gentrix_client::Refused(Refusal::Gap)));
    }
    if count != 0 && grid.modes.alternate {
        return Err(io::Error::other(
            "No primary history on the alternate screen; omit --recent for screen only",
        ));
    }
    let cursor = before.then(|| before_cursor(&grid)).transpose()?;
    let (history, gap) = recent(client, &grid, count)
        .map_err(|reason| io::Error::other(gentrix_client::Refused(reason)))?;
    if gap == Some(true) {
        eprintln!(
            "History gap: older output was lost or cleared; showing only retained rows and screen"
        );
    }
    // Finish every fallible read before emitting any private text. Delay only
    // line breaks so trim-tail never needs a second copy of the entire cut.
    let mut out = io::BufWriter::new(io::stdout().lock());
    let mut breaks = 0usize;
    let mut any = false;
    let rows = history
        .iter()
        .map(|r| (r.text.as_str(), r.wrapped))
        .chain(screen_rows(&grid).take(cursor.map_or(grid.rows.len(), |(row, _)| row)))
        .map(|(text, wrapped)| (text, !logical || !wrapped))
        .chain(cursor.map(|(_, text)| (text, false)));
    for (text, newline) in rows {
        if !text.is_empty() {
            for _ in 0..breaks {
                out.write_all(b"\n")?;
            }
            breaks = 0;
            out.write_all(text.as_bytes())?;
            any = true;
        }
        if newline {
            breaks += 1;
        }
    }
    if trim {
        breaks = usize::from(any && breaks > 0);
    }
    for _ in 0..breaks {
        out.write_all(b"\n")?;
    }
    out.flush()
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
            if flag == "--after" && check_pin(target, rest, observe)?.is_empty() =>
        {
            let (_, value) = cursor.rsplit_once(':').ok_or_else(invalid)?;
            let n = value.parse::<u64>().map_err(|_| invalid())?;
            if *cursor != resume(target, n) {
                if observe {
                    report_refusal(Refusal::Stale);
                }
                return Err(io::Error::other("Stale or invalid output cursor"));
            }
            let p = advance(
                client,
                target,
                OutputMark::Parsed(Revision(n)),
                Instant::now() + timeout,
            )?;
            return finish(
                counters(p, Some(n)),
                observe,
                "bytes",
                p.parsed.0 > n,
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
        let (history, gap) = recent(client, &grid, count)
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
                "target":target, "frame":grid.frame, "resume":resume(target, grid.parsed.0),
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
