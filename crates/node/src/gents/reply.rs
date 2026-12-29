//! rc8 selects output independently of the request lifecycle. The latest
//! transcript row, a live stream and a retained diagnostic are not answers.
use super::*;
use GentsReplySelection as Selection;

#[derive(Deserialize)]
struct Envelope {
    request: Request,
    output: Output,
}

#[derive(Deserialize)]
struct Request {
    request_doc_id: String,
    request_id: String,
    node_did: String,
    requester_did: String,
    agent_did: String,
    session_id: String,
    lifecycle_state: String,
    terminalized_at: Option<String>,
}

#[derive(Deserialize)]
struct Output {
    kind: Selection,
    header: Option<Header>,
    message: Option<Message>,
    presentation: Option<Presentation>,
}

#[derive(Deserialize)]
struct Header {
    node_did: String,
    requester_did: String,
    session_id: String,
    request_doc_id: String,
    role: String,
    sequence: u32,
    created_at: String,
    outcome: String,
    publication: Publication,
}

#[derive(Deserialize)]
struct Publication {
    kind: String,
}

#[derive(Deserialize)]
struct Message {
    role: String,
}

#[derive(Deserialize)]
struct Presentation {
    // The pinned CLI renders just visible text for an assistant message.
    // Never fall back to raw blocks, reasoning, tool calls or failure_reason.
    body_markdown: String,
}

impl Output {
    fn selected(self, request: &Request) -> Result<GentsReplyMessage, GentsIssue> {
        let header = self.header.ok_or(InvalidResponse)?;
        if header.node_did != request.node_did
            || header.requester_did != request.requester_did
            || header.session_id != request.session_id
            || header.request_doc_id != request.request_doc_id
            || header.role != "assistant"
            || self.message.ok_or(InvalidResponse)?.role != "assistant"
        {
            return Err(IdentityChanged);
        }
        let recovered = match header.publication.kind.as_str() {
            "request_execution" => false,
            "request_recovery" => true,
            _ => return Err(InvalidResponse),
        };
        let partial = match header.outcome.as_str() {
            "complete" => false,
            "partial" => true,
            _ => return Err(InvalidResponse),
        };
        if !identifier(&header.created_at) {
            return Err(InvalidResponse);
        }
        let content = self.presentation.ok_or(InvalidResponse)?.body_markdown;
        if content.len() > 32 * 1024 {
            return Err(Limit);
        }
        Ok(GentsReplyMessage {
            sequence: header.sequence,
            created_at: header.created_at,
            recovered,
            partial,
            content,
        })
    }
}

fn project(key: GentsMessageKey, doc: &str, envelope: Envelope) -> Result<GentsReply, GentsIssue> {
    let Envelope { request, output } = envelope;
    if request.request_doc_id != doc
        || request.request_id != key.request_id
        || request.node_did != key.scope.node_did
        || request.agent_did != key.scope.agent_did
        || request.requester_did != key.scope.requester_did
        || request.session_id != key.scope.session_id
    {
        return Err(IdentityChanged);
    }
    let terminal = match request.lifecycle_state.as_str() {
        "completed" | "interrupted" | "superseded" | "dead" | "failed" => true,
        "workspaceBindingPending"
        | "pending"
        | "claimed"
        | "processing"
        | "waitingForBackend"
        | "resumingBackend" => false,
        _ => return Err(InvalidResponse),
    };
    if request
        .terminalized_at
        .as_deref()
        .is_some_and(|s| !terminal || !identifier(s))
    {
        return Err(InvalidResponse);
    }
    let selection = output.kind;
    let message = match selection {
        Selection::TerminalNoMessage | Selection::TerminalMessage if !terminal => {
            return Err(InvalidResponse);
        }
        Selection::TerminalMessage => Some(output.selected(&request)?),
        _ => None,
    };
    Ok(GentsReply {
        key,
        document_id: request.request_doc_id,
        lifecycle: request.lifecycle_state,
        terminalized_at: request.terminalized_at,
        selection,
        message,
    })
}

pub(super) fn read(reader: &Reader, key: GentsMessageKey) -> Result<GentsReply, GentsIssue> {
    let before = message::resolve(reader, &key)?;
    let envelope = reader.query(
        &[
            "utils",
            "debug",
            "response",
            "show",
            "--node-did",
            &key.scope.node_did,
            "--request-id",
            &key.request_id,
        ],
        RequestUnavailable,
    )?;
    let reply = project(key, &before.doc, envelope)?;
    let after = message::resolve(reader, &reply.key)?;
    if after.doc != before.doc {
        return Err(IdentityChanged);
    }
    if after.lifecycle_state != reply.lifecycle {
        return Err(ReplyChanged);
    }
    exact(reader, &reply.key.scope)?;
    reader.recheck()?;
    Ok(reply)
}

#[cfg(test)]
mod tests;
