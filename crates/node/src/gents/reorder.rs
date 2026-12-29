//! rc8 generates its own edit command ID. A failed CLI call can still leave
//! a signed command at the issuer. Only a new durable reservation authorizes
//! one invocation; neither inspection nor reconnection may repeat it.
use super::*;
use crate::{Decision, NativePhase, Transaction, Writer};
use gentrix_local::{Channel, digest};

pub(super) fn enabled() -> bool {
    std::env::var_os("GENTRIX_GENTS_QUEUE_EDITS").as_deref() == Some(std::ffi::OsStr::new("1"))
}

#[derive(Deserialize)]
struct Receipt {
    version: u8,
    command_id: String,
    command_digest: String,
    requester_did: String,
    node_did: String,
    session_id: String,
    outcome: String,
    request_doc_ids: Vec<String>,
    request_ids: Vec<String>,
}

impl Receipt {
    // The pinned CLI checks signed issuer receipts. Never persist the intent
    // JSON, credentials, signature, reason text or message bodies here.
    fn outcome(
        self,
        request: &GentsReorder,
        binding: [u8; 32],
        count: usize,
    ) -> Result<Outcome, Refusal> {
        let scope = &request.queue.scope;
        if self.version != 3
            || self.node_did != scope.node_did
            || self.session_id != scope.session_id
            || self.requester_did != scope.requester_did
            || self.request_ids.len() != self.request_doc_ids.len()
        {
            return Err(Refusal::Unknown);
        }
        if self.outcome == "rejected" && self.request_ids.is_empty() {
            return Ok(Outcome::Refused(Refusal::Conflict));
        }
        if self.outcome != "applied" || self.request_ids.len() != count {
            return Err(Refusal::Unknown);
        }
        let receipt = GentsReordered {
            instance: request.instance,
            operation: request.operation,
            binding,
            command_id: self.command_id,
            command_digest: self.command_digest,
            replacements: self
                .request_ids
                .into_iter()
                .zip(self.request_doc_ids)
                .map(|(request_id, document_id)| GentsReplacement {
                    request_id,
                    document_id,
                })
                .collect(),
        };
        if !receipt.valid(request.instance, request.operation, binding)
            || receipt.replacements.iter().any(|new| {
                request.queue.entries.iter().any(|prior| {
                    new.document_id == prior.document_id || new.request_id == prior.request_id
                })
            })
        {
            return Err(Refusal::Unknown);
        }
        Ok(Outcome::GentsReordered(Box::new(receipt)))
    }
}

pub(crate) fn reorder(
    client: &Channel,
    writer: &Writer,
    instance: Instance,
    request: Box<GentsReorder>,
    check: bool,
) -> Outcome {
    let action = Action::GentsReorder {
        request,
        check: false,
    };
    let binding = digest(&action);
    let Action::GentsReorder { request, .. } = action else {
        unreachable!()
    };
    execute(client, writer, instance, &request, binding, check).unwrap_or_else(Outcome::Refused)
}

fn execute(
    client: &Channel,
    writer: &Writer,
    instance: Instance,
    request: &GentsReorder,
    binding: [u8; 32],
    check: bool,
) -> Result<Outcome, Refusal> {
    if request.instance != instance {
        return Err(Refusal::Stale);
    }
    let operation = request.operation;
    // An exact retry returns historical evidence even after a signed move
    // replaced all the selected IDs or the adapter was disabled.
    if !check {
        match writer.native(operation, binding, NativePhase::Lookup)? {
            Decision::Known(Outcome::Refused(Refusal::Missing)) => (),
            Decision::Known(known) => return Ok(known),
            _ => unreachable!(),
        }
    }
    if !enabled() {
        return Err(Refusal::Denied);
    }
    let order = request.order()?;
    let mut cache = READER.try_lock().map_err(|_| Refusal::Busy)?;
    let reader = Reader::open(client, &mut cache).map_err(|_| Refusal::Offline)?;
    let fresh = (|| {
        let mut view = read(&reader, Some(&request.queue.scope))?;
        let session = view.sessions.pop().ok_or(SessionUnavailable)?;
        if session.agent != AgentReadiness::Ready {
            return Err(RequestUnavailable);
        }
        queue::read(&reader, session)
    })()
    .map_err(|error| match error {
        IdentityChanged | QueueChanged | SessionUnavailable => Refusal::Stale,
        _ => Refusal::Offline,
    })?;
    if fresh != request.queue {
        return Err(Refusal::Stale);
    }
    let phase = if check {
        NativePhase::Check
    } else {
        NativePhase::Reserve
    };
    let intent = match writer.native(operation, binding, phase)? {
        Decision::Known(known) => return Ok(known),
        Decision::Dispatch(intent) if !check => intent,
        _ => unreachable!(),
    };
    let result: Receipt = reader
        .reorder(&fresh, &order)
        .map_err(|_| Refusal::Unknown)?;
    reader.recheck().map_err(|_| Refusal::Unknown)?;
    let outcome = result.outcome(request, binding, order.len())?;
    match writer
        .apply(Transaction::Publish(
            operation,
            intent,
            Box::new(outcome),
            None,
        ))
        .map_err(|_| Refusal::Unknown)?
    {
        Decision::Known(known) => Ok(known),
        _ => unreachable!(),
    }
}
