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

pub(super) fn capture(task: TaskId, target: Target) -> Result<Text, Refusal> {
    let mut client = Client::connect().map_err(|_| Refusal::Offline)?;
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
    let screen = match client
        .request(Action::Capture { target })
        .map_err(|_| Refusal::Offline)?
    {
        Outcome::Snapshot {
            frame: seen, text, ..
        } if seen == frame => text,
        Outcome::Refused(reason) => return Err(reason),
        _ => return Err(Refusal::Gap),
    };
    let mut bytes = screen.len();
    if bytes > MAX_BYTES {
        return Err(Refusal::Exhausted);
    }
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
                    row.spans = None;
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
        screen,
        history,
    };
    // Bound encoded JSON too, including quoting, wrapped rows and metadata.
    if serde_json::to_vec(&text)
        .map_err(|_| Refusal::Invalid)?
        .len()
        > MAX_BYTES
    {
        return Err(Refusal::Exhausted);
    }
    Ok(text)
}
