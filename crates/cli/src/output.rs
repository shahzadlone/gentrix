//! Read-only waits. Text is matched locally against individual committed cuts;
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
        false,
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

fn report(p: OutputProgress, after: Option<u64>) {
    println!(
        "{}",
        serde_json::json!({
            "target":p.target, "resume":resume(p.target, p.parsed.0), "parsed":p.parsed,
            "newBytes":after.map(|n| Revision(p.parsed.0 - n)), "eof":p.eof
        })
    );
}

pub fn cursor(client: &mut Client, target: Target) -> io::Result<()> {
    report(progress(client, target, None, 0)?, None);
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
        if now > then {
            return Ok(p);
        }
        if now < then {
            return Err(io::Error::other("Gap"));
        }
        if p.eof {
            return Err(io::Error::other("end of output without a match"));
        }
        if millis == 0 || Instant::now() >= deadline {
            return Err(io::ErrorKind::TimedOut.into());
        }
    }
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

pub fn wait(client: &mut Client, target: Target, seconds: &str, args: &[String]) -> io::Result<()> {
    let deadline =
        Instant::now() + Duration::from_secs(seconds.parse::<u32>().map_err(|_| invalid())?.into());
    let (count, text, options) = match args {
        [flag, cursor, rest @ ..] if flag == "--after" && pinned(target, rest)?.is_empty() => {
            let (_, value) = cursor.rsplit_once(':').ok_or_else(invalid)?;
            let n = value.parse::<u64>().map_err(|_| invalid())?;
            if *cursor != resume(target, n) {
                return Err(io::Error::other("Stale or invalid output cursor"));
            }
            let p = advance(client, target, OutputMark::Parsed(Revision(n)), deadline)?;
            report(p, Some(n));
            return Ok(());
        }
        [flag, text, rest @ ..] if flag == "--screen" => (0, text, rest),
        [flag, rows, text, rest @ ..] if flag == "--recent" => {
            let count = rows.parse::<u32>().map_err(|_| invalid())?;
            if !(1..=64).contains(&count) {
                return Err(io::Error::other("expected 1..64 recent history rows"));
            }
            (count, text, rest)
        }
        _ => return Err(invalid()),
    };
    if text.is_empty() || text.len() > 4096 || text.chars().any(char::is_control) {
        return Err(io::Error::other(
            "expected 1..4096 UTF-8 bytes without controls",
        ));
    }
    let mut pattern = Pattern {
        text,
        physical: false,
        line: false,
        partial: String::new(),
    };
    // Consume the literal first: "--target" is also valid screen text.
    for option in pinned(target, options)? {
        match option.as_str() {
            "--physical" if !pattern.physical => pattern.physical = true,
            "--line" if !pattern.line => pattern.line = true,
            _ => return Err(invalid()),
        }
    }
    let mut grid = client.viewport(target, None)?.ok_or_else(invalid)?;
    let mut existing = true;
    loop {
        let (history, gap) = recent(client, &grid, count)
            .map_err(|reason| io::Error::other(format!("{reason:?}")))?;
        let mut rows = history
            .iter()
            .map(|r| (&r.text, r.wrapped))
            .chain(grid.rows.iter().map(|r| (&r.text, r.wrapped)));
        if rows.any(|(text, wrapped)| pattern.row(text, wrapped))
            || pattern.matches(&pattern.partial)
        {
            println!(
                "{}",
                serde_json::json!({
                    "target":target, "frame":grid.frame, "resume":resume(target, grid.parsed.0),
                    "existing":existing, "alternate":grid.modes.alternate, "historyRows":history.len(),
                    "historyGap":gap, "physical":pattern.physical, "line":pattern.line
                })
            );
            return Ok(());
        }
        pattern.partial.clear();
        let p = advance(client, target, OutputMark::Frame(grid.frame), deadline)?;
        if Instant::now() >= deadline {
            return Err(io::ErrorKind::TimedOut.into());
        }
        // Progress already established a later frame. Use the damage stream
        // rather than copying the entire screen on every change.
        grid = client
            .viewport(target, Some(&grid))?
            .filter(|g| g.frame >= p.frame)
            .ok_or_else(invalid)?;
        existing = false;
    }
}
