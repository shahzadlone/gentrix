//! Native reads are pinned by identity, never by a session label or row index.
//! Keep private input out of error messages, including serde field diagnostics.
use super::*;

pub(super) const KEY_LIMIT: usize = 8192;

fn stdin(limit: usize) -> io::Result<Vec<u8>> {
    let mut bytes = Vec::new();
    io::stdin().take(limit as u64 + 1).read_to_end(&mut bytes)?;
    if bytes.len() > limit {
        return Err(invalid());
    }
    Ok(bytes)
}

pub(super) fn input<T: serde::de::DeserializeOwned>(limit: usize) -> io::Result<T> {
    decode(&stdin(limit)?).map_err(|_| invalid())
}

fn scope(value: &str) -> io::Result<GentsScope> {
    if value == "--stdin" {
        input(KEY_LIMIT)
    } else {
        decode(value.as_bytes()).map_err(|_| invalid())
    }
}

pub(super) fn other(outcome: Outcome) -> io::Result<()> {
    match outcome {
        Outcome::GentsUnavailable(issue) => {
            println!("{}", serde_json::json!({"refused":issue}));
            Err(io::Error::other(format!("Gents: {issue:?}")))
        }
        Outcome::Refused(_) => print_outcome(outcome),
        _ => Err(invalid()),
    }
}

fn physical(client: &mut Client, verb: &str, args: &[String]) -> io::Result<()> {
    let key = match args {
        [flag] if flag == "--stdin" => {
            let key: GentsMessageKey = input(KEY_LIMIT)?;
            if key.document_id.as_ref().is_none_or(String::is_empty) {
                return Err(invalid());
            }
            key
        }
        [value, id, stamp, rest @ ..] if value != "--stdin" => GentsMessageKey {
            scope: scope(value)?,
            request_id: id.clone(),
            created_at: stamp.clone(),
            document_id: match rest {
                [] => None,
                [flag, doc] if flag == "--document" => Some(doc.clone()),
                _ => return Err(invalid()),
            },
        },
        _ => return Err(invalid()),
    };
    let request = Box::new(key.clone());
    let action = match verb {
        "message" => Action::GentsMessage(request),
        "reply" => Action::GentsReply(request),
        "tools" => Action::GentsTools(request),
        "usage" => Action::GentsUsage(request),
        _ => return Err(invalid()),
    };
    let matches = |returned: &GentsMessageKey, document: &str| {
        *returned == key && key.document_id.as_ref().is_none_or(|id| id == document)
    };
    match client.request(action)? {
        Outcome::GentsMessage(body) if verb == "message" && body.key == key => print_private(&body),
        Outcome::GentsTools(page) if verb == "tools" && matches(&page.key, &page.document_id) => {
            print_private(&page)
        }
        Outcome::GentsUsage(page) if verb == "usage" && matches(&page.key, &page.document_id) => {
            print_private(&page)
        }
        Outcome::GentsReply(body)
            if verb == "reply"
                && matches(&body.key, &body.document_id)
                && (body.selection == GentsReplySelection::TerminalMessage)
                    == body.message.is_some() =>
        {
            print_private(&body)
        }
        outcome => other(outcome),
    }
}

fn question(client: &mut Client, args: &[String]) -> io::Result<()> {
    let key = match args {
        [flag] if flag == "--stdin" => input(KEY_LIMIT)?,
        [value, doc, stamp] if value != "--stdin" => GentsQuestionKey {
            scope: scope(value)?,
            document_id: doc.clone(),
            updated_at: stamp.clone(),
        },
        _ => return Err(invalid()),
    };
    let expected = key.clone();
    match client.request(Action::GentsQuestion(Box::new(key)))? {
        Outcome::GentsQuestion(body)
            if body.scope == expected.scope
                && body.item.document_id == expected.document_id
                && body.item.updated_at == expected.updated_at =>
        {
            print_private(&body)
        }
        outcome => other(outcome),
    }
}

pub(super) fn verify_origin(origin: &GentsOrigin, route: &GentsRoutedQuestion) -> io::Result<()> {
    if origin.request.scope != route.scope
        || origin.question != route.item
        || origin.request.request_id != route.item.request_id
        || origin.request.document_id.is_none()
        || origin.links.len() > usize::from(GENTS_REQUEST_LIMIT)
    {
        return Err(invalid());
    }
    Ok(())
}

#[derive(serde::Serialize)]
struct LinkedRequest {
    link: Box<GentsLink>,
    status: Box<GentsProgress>,
}

// An exact native CLI handoff, never an execution grant. Keep private
// identifiers off the Gentrix command line and do not accept user argv.
fn continuation(client: &mut Client, args: &[String], linked: bool) -> io::Result<()> {
    use gentrix_local::project::files::{display_control, hash};
    let confirm = match args {
        [] => None,
        [flag, token]
            if flag == "--confirm"
                && token.strip_prefix("sha256:").is_some_and(|hex| {
                    hex.len() == 64 && hex.bytes().all(|b| b.is_ascii_hexdigit())
                }) =>
        {
            Some(token.as_str())
        }
        _ => return Err(invalid()),
    };
    if !client.supports("gents.continuation")
        || linked && (!client.supports("gents.link") || !client.supports("gents.link_check"))
    {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let (scope, evidence) = if linked {
        // A saved target can predate the current keeper. Match the complete
        // immutable record locally before asking Gents about any document.
        let expected: GentsLink = input(KEY_LIMIT)?;
        let task = expected.task;
        let target = expected.target;
        let Some(record) =
            gents_link::linked(client, task, target).inspect_err(report_wait_error)?
        else {
            return print_outcome(Outcome::Refused(Refusal::Missing));
        };
        if *record != expected {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
        match client.request(Action::GentsLinkCheck { task, target })? {
            Outcome::GentsProgress { link, status }
                if *link == expected
                    && status.observed_unix_ms.0 != 0
                    && gents_terminal(&status.lifecycle) == Some(status.terminal)
                    && (status.terminal || status.terminalized_at.is_none()) =>
            {
                (expected.entry.scope, Some(LinkedRequest { link, status }))
            }
            result => return other(result),
        }
    } else {
        (input(KEY_LIMIT)?, None)
    };
    let result = client.request(Action::GentsContinuation(Box::new(scope.clone())))?;
    let Outcome::GentsContinuation(snapshot) = result else {
        return other(result);
    };
    let GentsContinuation {
        adapter,
        binary_id,
        home,
        session,
        readiness,
    } = *snapshot;
    let executable = adapter.executable.ok_or_else(invalid)?;
    if session.scope != scope
        || adapter.installation != scope.installation
        || adapter.execute_access != Some(true)
        || !home.starts_with('/')
        || !executable.starts_with('/')
        || scope.session_id.is_empty()
        || scope.session_id.starts_with('-')
        || [&executable, &home, &scope.session_id]
            .iter()
            .any(|s| s.chars().any(display_control))
    {
        return Err(invalid());
    }
    let instance = client.instance();
    let blocked = if session.state != "open" {
        Some("session_not_open")
    } else if session.agent != AgentReadiness::Ready {
        Some("agent_not_ready")
    } else {
        None
    };
    let review = if blocked.is_none() {
        let original = hash((
            "gentrix.gents.continuation.v1",
            instance,
            &binary_id,
            &adapter.sha256,
            &executable,
            &home,
            &session,
            &readiness,
        ))
        .map_err(|_| invalid())?;
        // A new observation time is expected. A changed request, lifecycle
        // or end time invalidates a review even if the session looks equal.
        Some(match &evidence {
            None => original,
            Some(LinkedRequest { link, status }) => hash((
                "gentrix.gents.continuation.linked.v1",
                original,
                link,
                &status.lifecycle,
                status.terminal,
                &status.terminalized_at,
            ))
            .map_err(|_| invalid())?,
        })
    } else {
        None
    };
    let command = if let Some(token) = confirm {
        if review.as_deref() != Some(token) {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
        let word = |s: &str| format!("'{}'", s.replace('\'', "'\\''"));
        Some(format!(
            "{} --home {} --continue {}",
            word(&executable),
            word(&home),
            word(&scope.session_id)
        ))
    } else {
        None
    };
    #[derive(serde::Serialize)]
    #[serde(rename_all = "camelCase")]
    struct Review {
        instance: Instance,
        session: GentsSession,
        readiness: String,
        executable: String,
        home: String,
        build: String,
        sha256: String,
        observed_unix_ms: Revision,
        blocked: Option<&'static str>,
        review: Option<String>,
        command: Option<String>,
        #[serde(flatten)]
        evidence: Option<LinkedRequest>,
    }
    print_private(&Review {
        evidence,
        instance,
        session,
        readiness,
        executable,
        home,
        build: adapter.build,
        sha256: adapter.sha256,
        observed_unix_ms: adapter.observed_unix_ms,
        blocked,
        review,
        command,
    })
}

pub(super) fn read(client: &mut Client, args: &[String], pinned: bool) -> io::Result<()> {
    let Some((verb, args)) = args.split_first() else {
        return Err(invalid());
    };
    let verb = verb.as_str();
    let mut expected = None;
    let mut pin = Vec::new();
    let action = match (verb, args) {
        ("adapter", []) => {
            if !client.supports("gents.adapter") {
                return print_outcome(Outcome::Refused(Refusal::Unsupported));
            }
            Action::GentsAdapter {}
        }
        ("runtime", []) => {
            if !client.supports("gents.runtime") {
                return print_outcome(Outcome::Refused(Refusal::Unsupported));
            }
            Action::GentsRuntime {}
        }
        ("continuation", [flag, rest @ ..]) if pinned && flag == "--stdin" => {
            return continuation(client, rest, false);
        }
        ("continuation", [mode, flag, rest @ ..])
            if pinned && mode == "--linked" && flag == "--stdin" =>
        {
            return continuation(client, rest, true);
        }
        ("list", []) => Action::GentsList {},
        ("inbox", []) => Action::GentsInbox {},
        ("question-state", []) => {
            pin = stdin(KEY_LIMIT)?;
            Action::GentsQuestionState(decode(&pin).map_err(|_| invalid())?)
        }
        ("origin", []) if pinned => {
            if !client.supports("gents.origin") {
                return print_outcome(Outcome::Refused(Refusal::Unsupported));
            }
            pin = stdin(KEY_LIMIT)?;
            Action::GentsOrigin(decode(&pin).map_err(|_| invalid())?)
        }
        ("question", args) => return question(client, args),
        ("message" | "reply" | "usage" | "tools", args) => return physical(client, verb, args),
        ("show" | "questions" | "queue", [value]) => {
            let scope = Box::new(scope(value)?);
            expected = Some(scope.as_ref().clone());
            match verb {
                "show" => Action::GentsShow(scope),
                "questions" => Action::GentsQuestions(scope),
                _ => Action::GentsQueue(scope),
            }
        }
        ("requests" | "updates", [value, rest @ ..]) => {
            let limit = match rest {
                [] => GENTS_REQUEST_LIMIT,
                [flag, n] if flag == "--limit" => n
                    .parse::<u8>()
                    .ok()
                    .filter(|v| (1..=GENTS_REQUEST_LIMIT).contains(v))
                    .ok_or_else(|| io::Error::other("Invalid request limit: expected 1..64"))?,
                _ => return Err(invalid()),
            };
            let scope = Box::new(scope(value)?);
            expected = Some(scope.as_ref().clone());
            Action::GentsRequests {
                scope,
                limit,
                updates: verb == "updates",
            }
        }
        _ => return Err(invalid()),
    };
    match client.request(action)? {
        Outcome::GentsAdapter(adapter) if verb == "adapter" => {
            let negotiated: Vec<_> = gentrix_local::METHODS
                .iter()
                .copied()
                .filter(|name| name.starts_with("gents.") && client.supports(name))
                .collect();
            print_private(
                &serde_json::json!({"instance":client.instance(), "adapter":adapter, "negotiated":negotiated}),
            )
        }
        Outcome::GentsRuntime(status) if verb == "runtime" => print_private(&status),
        Outcome::GentsInbox(page) if verb == "inbox" => print_private(&page),
        Outcome::GentsQuestions(page)
            if verb == "questions" && Some(&page.scope) == expected.as_ref() =>
        {
            print_private(&page)
        }
        Outcome::GentsQueue(page) if verb == "queue" && Some(&page.scope) == expected.as_ref() => {
            print_private(&page)
        }
        Outcome::GentsHistory(page)
            if matches!(verb, "requests" | "updates")
                && Some(&page.scope) == expected.as_ref()
                && page
                    .requests
                    .iter()
                    .all(|r| r.update.is_some() == (verb == "updates")) =>
        {
            print_private(&page)
        }
        Outcome::Gents(view)
            if (verb == "list" && !view.exact)
                || (verb == "show"
                    && view.exact
                    && view.sessions.len() == 1
                    && Some(&view.sessions[0].scope) == expected.as_ref()) =>
        {
            print_private(&view)
        }
        Outcome::GentsOrigin(origin) if verb == "origin" => {
            verify_origin(&origin, &serde_json::from_slice(&pin)?)?;
            print_private(&origin)
        }
        Outcome::GentsQuestionState(state)
            if verb == "question-state"
                && state.pin == serde_json::from_slice::<GentsQuestionPin>(&pin)? =>
        {
            print_private(&state)
        }
        outcome => other(outcome),
    }
}
