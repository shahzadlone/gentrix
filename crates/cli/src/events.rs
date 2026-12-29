use super::*;
use tabs::checked;

fn cursor(value: &str) -> io::Result<EventCursor> {
    let mut fields = value.split(':');
    let keeper = fields
        .next()
        .ok_or_else(invalid)?
        .parse()
        .map_err(io::Error::other)?;
    let counter = fields.next().ok_or_else(invalid)?;
    let sequence = Revision(counter.parse().map_err(|_| invalid())?);
    let tab = fields
        .next()
        .map(str::parse)
        .transpose()
        .map_err(io::Error::other)?;
    if fields.next().is_some() || sequence.0.to_string() != counter {
        return Err(invalid());
    }
    Ok(EventCursor {
        keeper,
        sequence,
        tab,
    })
}

fn observe(client: &mut Client, tab: Option<TabId>) -> io::Result<Box<Observation>> {
    let Outcome::Observation(snapshot) = checked(client, Action::Observe { tab })? else {
        return Err(invalid());
    };
    if snapshot.layout.instance != client.instance()
        || snapshot.cursor.keeper != client.instance().keeper
        || snapshot.cursor.tab != tab
    {
        return Err(invalid());
    }
    Ok(snapshot)
}

fn next(
    client: &mut Client,
    after: EventCursor,
    millis: u32,
) -> io::Result<(EventCursor, Vec<Event>)> {
    let Outcome::Events { cursor, events } = checked(client, Action::Events { after, millis })?
    else {
        return Err(invalid());
    };
    if cursor.keeper != after.keeper || cursor.tab != after.tab || cursor.sequence < after.sequence
    {
        return Err(invalid());
    }
    let mut previous = after.sequence;
    for event in &events {
        if event.sequence <= previous
            || event.sequence > cursor.sequence
            || (after.tab.is_some() && after.tab != event.tab)
        {
            return Err(invalid());
        }
        previous = event.sequence;
    }
    Ok((cursor, events))
}

pub fn read(client: &mut Client, args: &[String]) -> io::Result<()> {
    let (cursor, snapshot, events) = match args {
        [] => {
            let cut = observe(client, None)?;
            (cut.cursor, Some(cut), Vec::new())
        }
        [flag, id] if flag == "--tab" => {
            let cut = observe(client, Some(id.parse().map_err(io::Error::other)?))?;
            (cut.cursor, Some(cut), Vec::new())
        }
        [flag, key, rest @ ..] if flag == "--after" => {
            let millis = match rest {
                [] => 0,
                [option, value] if option == "--wait" => value.parse().map_err(|_| invalid())?,
                _ => return Err(invalid()),
            };
            let (cursor, events) = next(client, cursor(key)?, millis)?;
            (cursor, None, events)
        }
        _ => return Err(invalid()),
    };
    let mut resume = format!("{}:{}", cursor.keeper, cursor.sequence.0);
    if let Some(tab) = cursor.tab {
        resume.push(':');
        resume.push_str(&tab.to_string());
    }
    #[derive(serde::Serialize)]
    struct Page {
        resume: String,
        snapshot: Option<Box<Observation>>,
        events: Vec<Event>,
    }
    println!(
        "{}",
        serde_json::to_string(&Page {
            resume,
            snapshot,
            events
        })?
    );
    Ok(())
}

pub fn wait_close(client: &mut Client, tab: &str, secs: &str) -> io::Result<()> {
    let tab = tab.parse::<TabId>().map_err(io::Error::other)?;
    let timeout = Duration::from_secs(secs.parse::<u32>().map_err(|_| invalid())?.into());
    let start = Instant::now();
    let snapshot = observe(client, Some(tab))?;
    let mut after = snapshot.cursor;
    let mut end = snapshot
        .layout
        .tabs
        .first()
        .filter(|t| t.id == tab)
        .ok_or_else(invalid)?
        .end;
    while end.is_none() {
        let remaining = timeout.saturating_sub(start.elapsed());
        if remaining.is_zero() {
            return Err(io::ErrorKind::TimedOut.into());
        }
        let (cursor, events) = next(client, after, remaining.as_millis().clamp(1, 5000) as u32)?;
        after = cursor;
        end = events.iter().find_map(|event| match event.activity {
            Activity::Changed {
                operation,
                ended: true,
                ..
            } => Some(operation),
            _ => None,
        });
    }
    println!("{}", serde_json::json!({"tab":tab,"end":end}));
    Ok(())
}
