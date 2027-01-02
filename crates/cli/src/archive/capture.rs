use super::*;

const MAX_ROWS: u32 = 256;
const MAX_BYTES: usize = 128 << 10;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub(super) struct Cut {
    pub task: TaskId,
    pub target: Target,
    pub frame: Revision,
    pub parsed: Revision,
    pub history_gap: bool,
    pub omitted_rows: u32,
    pub saved_rows: u32,
    pub bytes: usize,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Text {
    pub cut: Cut,
    pub history: Vec<HistoryRow>,
    pub screen: String,
    // Physical rows stay addressable. Absent in older snapshots, where no
    // screen join can be proven, and on screens without soft breaks.
    #[serde(default, rename = "screenWraps", skip_serializing_if = "Vec::is_empty")]
    screen_wraps: Vec<u16>,
    // Only an explicit map distinguishes one unit per column from unknown
    // widths. History carries the same sparse spans on each HistoryRow.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    cells: Option<Cells>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Cells {
    columns: u16,
    screen: Vec<Vec<CellSpan>>,
}

impl Text {
    pub(super) fn screen_rows(&self) -> impl Iterator<Item = (&str, bool)> {
        let mut wraps = self.screen_wraps.iter().copied().peekable();
        self.screen
            .split('\n')
            .enumerate()
            .map(move |(i, row)| (row, wraps.next_if_eq(&(i as u16)).is_some()))
    }
}

struct Screen {
    text: String,
    wraps: Vec<u16>,
    cells: Option<Cells>,
}

fn screen(client: &mut Client, first: &Retention, cells: bool) -> Result<Screen, Refusal> {
    let grid = client
        .viewport(first.target, None)
        .map_err(|error| {
            error
                .get_ref()
                .and_then(|e| e.downcast_ref::<gentrix_client::Refused>())
                .map_or(Refusal::Offline, |r| r.0)
        })?
        .ok_or(Refusal::Gap)?;
    if grid.frame != first.frame || grid.parsed != first.parsed || grid.modes.alternate {
        return Err(Refusal::Gap);
    }
    let mut text = String::new();
    let mut wraps = Vec::new();
    for (i, (row, wrapped)) in output::screen_rows(&grid).enumerate() {
        if i != 0 {
            text.push('\n');
        }
        if wrapped {
            wraps.push(i as u16);
        }
        text.push_str(row);
        if text.len() > MAX_BYTES {
            return Err(Refusal::Exhausted);
        }
    }
    let cells = if cells {
        let columns = grid.size.cols;
        let mut screen = Vec::with_capacity(grid.rows.len());
        for (row, line) in grid.rows.into_iter().zip(text.split('\n')) {
            let spans = match std::sync::Arc::try_unwrap(row) {
                Ok(row) => row.spans,
                Err(row) => row.spans.clone(),
            }
            .ok_or(Refusal::Unsupported)?;
            validate_spans(line, columns, &spans)?;
            screen.push(spans);
        }
        Some(Cells { columns, screen })
    } else {
        None
    };
    Ok(Screen { text, wraps, cells })
}

fn sample(client: &mut Client, target: Target) -> Result<Retention, Refusal> {
    match client
        .request(Action::Retention { target })
        .map_err(|_| Refusal::Offline)?
    {
        Outcome::Retention(sample) if sample.target == target => Ok(sample),
        Outcome::Refused(reason) => Err(reason),
        _ => Err(Refusal::Stale),
    }
}

pub(super) fn capture(task: TaskId, target: Target, cells: bool) -> Result<Text, Refusal> {
    let mut client = Client::text_view().map_err(|_| Refusal::Offline)?;
    if client.instance() != target.instance {
        return Err(Refusal::Stale);
    }
    let location = client
        .resolve(Selector::Task(task))
        .map_err(|_| Refusal::Stale)?;
    if location.target != target
        || location.task != task
        || location.closed.is_some()
        || location.ended
    {
        return Err(Refusal::Stale);
    }
    let first = sample(&mut client, target)?;
    if first.alternate {
        return Err(Refusal::Unsupported);
    }
    let frame = first.frame;
    let screen = screen(&mut client, &first, cells)?;
    let mut bytes = screen.text.len();
    let omitted_rows = first.history_rows.saturating_sub(MAX_ROWS);
    let saved_rows = first.history_rows - omitted_rows;
    let mut history = Vec::with_capacity(saved_rows as usize);
    let mut start = omitted_rows;
    while start < first.history_rows {
        let count = (first.history_rows - start).min(64) as u16;
        match client
            .request(Action::History {
                target,
                frame: Some(frame),
                start,
                count,
                styled: false,
            })
            .map_err(|_| Refusal::Offline)?
        {
            Outcome::History {
                frame: seen,
                start: from,
                gap,
                retained,
                rows,
            } if seen == frame
                && start == from
                && retained == first.history_rows
                && gap == first.history_gap
                && (1..=usize::from(count)).contains(&rows.len()) =>
            {
                start += rows.len() as u32;
                for mut row in rows {
                    bytes += row.text.len();
                    if bytes > MAX_BYTES {
                        return Err(Refusal::Exhausted);
                    }
                    if let Some(cells) = &screen.cells {
                        let spans = row.spans.as_deref().ok_or(Refusal::Unsupported)?;
                        validate_spans(&row.text, cells.columns, spans)?;
                    } else {
                        row.spans = None;
                    }
                    row.paint = None;
                    history.push(row);
                }
            }
            Outcome::Refused(reason) => return Err(reason),
            _ => return Err(Refusal::Gap),
        }
    }
    // Parsed PTY bytes and committed presentation can advance independently.
    let last = sample(&mut client, target)?;
    if last.frame != frame
        || last.parsed != first.parsed
        || last.alternate
        || last.history_rows != first.history_rows
        || last.history_gap != first.history_gap
    {
        return Err(Refusal::Gap);
    }
    let cut = Cut {
        task,
        target,
        frame,
        parsed: first.parsed,
        history_gap: first.history_gap,
        omitted_rows,
        saved_rows,
        bytes,
    };
    let text = Text {
        cut,
        screen: screen.text,
        screen_wraps: screen.wraps,
        cells: screen.cells,
        history,
    };
    // Count quoting, rows and maps without allocating another plaintext copy.
    serde_json::to_writer(EncodedLimit(MAX_BYTES), &text).map_err(|_| Refusal::Exhausted)?;
    Ok(text)
}

struct EncodedLimit(usize);

impl io::Write for EncodedLimit {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.0 = self
            .0
            .checked_sub(buf.len())
            .ok_or(io::ErrorKind::FileTooLarge)?;
        Ok(buf.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}
