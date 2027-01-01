//! Search only explicit, immutable links. Neither the query nor the match
//! list goes to Gents. Never use the newest request or a terminal snapshot.
use super::*;
use crate::placements::{self, TaskPlacement};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use zeroize::Zeroizing;

#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Pin {
    link: String,
    sample: String,
}

impl Pin {
    fn new(binding: [u8; 32], digest: [u8; 32]) -> Self {
        let mut hash = Sha256::new();
        hash.update(b"gentrix.gents.linked-input.v1\0");
        hash.update(binding);
        hash.update(digest);
        Self {
            link: format!("{:x}", Sha256::digest(binding)),
            sample: format!("{:x}", hash.finalize()),
        }
    }
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Match {
    #[serde(flatten)]
    placement: TaskPlacement,
    pin: Pin,
    prompt_start: usize,
    prompt_end: usize,
}

#[derive(Serialize)]
struct Results {
    instance: Instance,
    revision: Revision,
    eligible: usize,
    unlinked: usize,
    scanned: usize,
    documents: usize,
    unavailable: usize,
    issues: Vec<GentsIssue>,
    limited: bool,
    results: Vec<Match>,
}

fn supported(client: &Client) -> bool {
    client.supports("gents.link") && client.supports("gents.message")
}

fn linked(client: &mut Client, task: TaskId, target: Target) -> io::Result<Option<Box<GentsLink>>> {
    match client.request(Action::GentsLinked { task, target })? {
        Outcome::GentsLinked(link)
            if link.task == task && link.target == target && link.entry.document_id.is_some() =>
        {
            Ok(Some(link))
        }
        Outcome::Refused(Refusal::Missing) => Ok(None),
        Outcome::Refused(reason) => Err(io::Error::other(gentrix_client::Refused(reason))),
        _ => Err(invalid()),
    }
}

fn message(
    client: &mut Client,
    key: &GentsMessageKey,
) -> io::Result<Result<Zeroizing<String>, GentsIssue>> {
    match client.request(Action::GentsMessage(Box::new(key.clone())))? {
        Outcome::GentsMessage(body) if body.key == *key && body.content.len() <= 32 * 1024 => {
            Ok(Ok(Zeroizing::new(body.content)))
        }
        Outcome::GentsUnavailable(issue) => Ok(Err(issue)),
        Outcome::Refused(reason) => Err(io::Error::other(gentrix_client::Refused(reason))),
        _ => Err(invalid()),
    }
}

#[derive(Clone, Copy)]
struct Found {
    start: usize,
    digest: [u8; 32],
}

pub(crate) fn scan(client: &mut Client, args: &[String]) -> io::Result<()> {
    let scope = Scope::parse(args)?;
    if scope.command || scope.recent != 0 {
        return Err(invalid());
    }
    if !supported(client) || !client.supports("tab.inspect") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let mut bytes = Zeroizing::new(Vec::with_capacity(4097));
    let query = literal(&mut bytes)?;
    let units = query.encode_utf16().count();
    let (layout, _) = tabs::tabs(client)?;
    if scope.revision.is_some_and(|r| r != layout.revision) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    if scope
        .space
        .is_some_and(|id| !gentrix_core::layout::has_space(&layout, id))
    {
        return print_outcome(Outcome::Refused(Refusal::Missing));
    }
    let state = scope.state.map(|state| match state {
        State::Open => "open",
        State::Parked => "parked",
        State::Ended => "ended",
    });
    let mut report = Results {
        instance: layout.instance,
        revision: layout.revision,
        eligible: 0,
        unlinked: 0,
        scanned: 0,
        documents: 0,
        unavailable: 0,
        issues: Vec::new(),
        limited: false,
        results: Vec::new(),
    };
    // A single rc8 read already has a six-second deadline. Do not let a
    // large desk multiply that wait. Keep only offsets, not private text.
    let deadline = Instant::now() + Duration::from_millis(1500);
    let mut seen = Vec::<(GentsMessageKey, Result<Option<Found>, GentsIssue>)>::new();
    placements::visit(&layout, |placement| {
        if placement.state == "removed"
            || state.is_some_and(|s| s != placement.state)
            || scope.space.is_some_and(|s| s != placement.space)
        {
            return Ok(());
        }
        report.eligible += 1;
        if report.eligible > 64 || Instant::now() >= deadline {
            report.limited = true;
            return Ok(());
        }
        let Some(link) = linked(client, placement.task, placement.target)? else {
            report.unlinked += 1;
            return Ok(());
        };
        let binding = gentrix_local::history_binding(&link);
        let observation = if let Some((_, value)) = seen.iter().find(|(key, _)| key == &link.entry)
        {
            *value
        } else {
            if seen.len() == 8 || Instant::now() >= deadline {
                report.limited = true;
                return Ok(());
            }
            let result = message(client, &link.entry)?.map(|text| {
                text.find(query).map(|at| Found {
                    start: text[..at].encode_utf16().count(),
                    digest: Sha256::digest(text.as_bytes()).into(),
                })
            });
            seen.push((link.entry, result));
            result
        };
        match observation {
            Ok(hit) => {
                report.scanned += 1;
                if let Some(hit) = hit {
                    report.results.push(Match {
                        placement,
                        pin: Pin::new(binding, hit.digest),
                        prompt_start: hit.start,
                        prompt_end: hit.start + units,
                    });
                }
            }
            Err(issue) => {
                report.unavailable += 1;
                if !report.issues.contains(&issue) {
                    report.issues.push(issue);
                }
            }
        }
        Ok(())
    })?;
    report.documents = seen.len();
    let (after, _) = tabs::tabs(client)?;
    if after.instance != layout.instance || after.revision != layout.revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&report)
}

pub(crate) fn read(client: &mut Client, task: &str, target: Target) -> io::Result<()> {
    let Selector::Task(task) = selector(task, false)? else {
        return Err(invalid());
    };
    if !supported(client) {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    if target.instance != client.instance() {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let mut bytes = Vec::new();
    io::stdin().take(513).read_to_end(&mut bytes)?;
    if bytes.len() > 512 {
        return Err(invalid());
    }
    let pin: Pin = decode(&bytes).map_err(|_| invalid())?;
    let Some(link) = linked(client, task, target)? else {
        return print_outcome(Outcome::Refused(Refusal::Missing));
    };
    let binding = gentrix_local::history_binding(&link);
    if pin.link != format!("{:x}", Sha256::digest(binding)) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let text = match message(client, &link.entry)? {
        Ok(text) => text,
        Err(issue) => {
            print_private(&serde_json::json!({"refused": issue}))?;
            return Err(io::Error::other(format!("Gents: {issue:?}")));
        }
    };
    if pin != Pin::new(binding, Sha256::digest(text.as_bytes()).into()) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    #[derive(Serialize)]
    struct Prompt<'a> {
        task: TaskId,
        target: Target,
        pin: Pin,
        prompt: &'a str,
    }
    print_private(&Prompt {
        task,
        target,
        pin,
        prompt: &text,
    })
}
