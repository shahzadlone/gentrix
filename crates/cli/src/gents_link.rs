//! Human-selected physical request, never a latest-session query. Private
//! references travel on stdin; only the explicit review digest is echoed.
use super::*;
use serde_json::json;
use sha2::{Digest, Sha256};

fn refusal(result: Outcome) -> io::Result<()> {
    match result {
        Outcome::GentsUnavailable(issue) => {
            print_private(&json!({"refused":issue}))?;
            Err(io::Error::other(format!("Gents: {issue:?}")))
        }
        Outcome::Refused(_) => print_outcome(result),
        _ => Err(invalid()),
    }
}

pub(super) fn linked(
    client: &mut Client,
    task: TaskId,
    target: Target,
) -> io::Result<Option<Box<GentsLink>>> {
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

// A task records one physical request. Several requests and tasks can
// lead back to a single session. Do not expose the messages or treat the
// saved placement as the current home of the terminal.
pub(super) fn sessions(client: &mut Client, revision: Revision) -> io::Result<()> {
    #[derive(serde::Serialize)]
    struct Group {
        scope: GentsScope,
        tasks: Vec<TaskId>,
    }
    #[derive(serde::Serialize)]
    struct Report {
        instance: Instance,
        revision: Revision,
        sessions: Vec<Group>,
    }
    if !client.supports("tab.inspect") || !client.supports("gents.link") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let instance = client.instance();
    let (layout, _) = tabs::tabs(client)?;
    if layout.instance != instance || layout.revision != revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let deadline = Instant::now() + Duration::from_secs(3);
    let mut groups = std::collections::BTreeMap::<_, Vec<_>>::new();
    placements::visit(&layout, |place| {
        if place.state == "removed" {
            return Ok(());
        }
        if Instant::now() >= deadline {
            return Err(io::Error::other(gentrix_client::Refused(
                Refusal::Exhausted,
            )));
        }
        if let Some(link) = linked(client, place.task, place.target)? {
            if link.project != place.project {
                return Err(io::Error::other(gentrix_client::Refused(Refusal::Stale)));
            }
            groups.entry(link.entry.scope).or_default().push(place.task);
        }
        Ok(())
    })?;
    let (after, _) = tabs::tabs(client)?;
    if after.instance != instance || after.revision != revision {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&Report {
        instance,
        revision,
        sessions: groups
            .into_iter()
            .map(|(scope, tasks)| Group { scope, tasks })
            .collect(),
    })
}

pub(super) fn session_links(client: &mut Client) -> io::Result<()> {
    if !client.supports("gents.session_links") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let key: GentsScope = gents::input(gents::KEY_LIMIT)?;
    match client.request(Action::GentsSessionLinks(Box::new(key.clone())))? {
        Outcome::GentsSessionLinks { scope, links }
            if *scope == key
                && links.len() <= usize::from(GENTS_REQUEST_LIMIT)
                && links
                    .iter()
                    .all(|link| link.entry.scope == key && link.entry.document_id.is_some())
                && links
                    .windows(2)
                    .all(|pair| pair[0].operation < pair[1].operation) =>
        {
            #[derive(serde::Serialize)]
            struct Report {
                scope: Box<GentsScope>,
                links: Vec<GentsLink>,
            }
            print_private(&Report { scope, links })
        }
        result => refusal(result),
    }
}

pub(super) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    let method = if args.first().is_some_and(|verb| verb == "link-check") {
        "gents.link_check"
    } else {
        "gents.link"
    };
    if !client.supports(method) {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let instance = client.instance();
    let (request, token) = match args {
        [verb, task, flag, exact]
            if flag == "--target"
                && matches!(verb.as_str(), "link-review" | "linked" | "link-check") =>
        {
            let Selector::Task(task) = selector(task, false)? else {
                return Err(invalid());
            };
            let target: Target = serde_json::from_str(exact)?;
            if verb == "link-check" {
                return match client.request(Action::GentsLinkCheck { task, target })? {
                    Outcome::GentsProgress { link, status }
                        if link.task == task
                            && link.target == target
                            && gents_terminal(&status.lifecycle) == Some(status.terminal) =>
                    {
                        print_private(&json!({"link":link,"status":status}))
                    }
                    result => refusal(result),
                };
            }
            if verb == "linked" {
                return match client.request(Action::GentsLinked { task, target })? {
                    Outcome::GentsLinked(record)
                        if record.task == task && record.target == target =>
                    {
                        print_private(&record)
                    }
                    result => refusal(result),
                };
            }
            let address = client.resolve(Selector::Task(task))?;
            if address.target != target
                || address.task != task
                || address.parked
                || address.ended
                || address.closed.is_some()
            {
                return print_outcome(Outcome::Refused(Refusal::Stale));
            }
            (
                Box::new(GentsLink {
                    operation: Client::operation_id()?,
                    task,
                    target,
                    space: address.space,
                    project: address.project,
                    tab: address.tab,
                    tab_revision: address.tab_revision,
                    entry: gents::input(gents::KEY_LIMIT)?,
                }),
                None,
            )
        }
        [verb, token] if verb == "link" => (gents::input(gents::KEY_LIMIT)?, Some(token)),
        _ => return Err(invalid()),
    };
    let binding = gentrix_local::history_binding(&request);
    let review = format!("{:x}", Sha256::digest(binding));
    if request.target.instance != instance || token.is_some_and(|t| *t != review) {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let operation = request.operation;
    let check = token.is_none();
    let preview = check.then(|| json!({"request":request, "review":review}));
    if !check {
        eprintln!("operation {operation} · inspect this ID if the result is unknown");
    }
    let result = client.request(Action::GentsLink { request, check })?;
    match (result, preview) {
        (
            Outcome::Unreserved {
                operation: id,
                instance: owner,
            },
            Some(preview),
        ) if id == operation && owner == instance => print_private(&preview),
        (Outcome::GentsLinked(record), None)
            if gentrix_local::history_binding(&record) == binding =>
        {
            print_private(&record)
        }
        (result, _) => refusal(result),
    }
}
