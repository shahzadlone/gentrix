//! The review contains no message text. Give the client the exact physical
//! order that will be signed and the operation to inspect before it commits.
use super::*;
use sha2::{Digest, Sha256};

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    queue: GentsQueue,
    source: String,
    destination: String,
}

#[derive(serde::Serialize)]
struct Review<'a> {
    request: &'a GentsReorder,
    order: Vec<&'a str>,
    review: String,
}

pub(super) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    let instance = client.instance();
    let (request, confirmation) = match args {
        [verb, rest @ ..] if verb == "queue-review" => {
            let selection: Selection = match rest {
                [flag] if flag == "--stdin" => gents::input(CONTROL_MAX)?,
                [queue, source, destination] => Selection {
                    queue: decode(queue.as_bytes()).map_err(|_| invalid())?,
                    source: source.clone(),
                    destination: destination.clone(),
                },
                _ => return Err(invalid()),
            };
            (
                Box::new(GentsReorder {
                    operation: Client::operation_id()?,
                    instance,
                    queue: selection.queue,
                    source: selection.source,
                    destination: selection.destination,
                }),
                None,
            )
        }
        [verb, request, token] if verb == "queue-move" => {
            let request = if request == "--stdin" {
                gents::input(CONTROL_MAX)?
            } else {
                decode(request.as_bytes()).map_err(|_| invalid())?
            };
            (request, Some(token))
        }
        _ => return Err(invalid()),
    };
    if !client.supports("gents.reorder") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    if request.instance != instance {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    let operation = request.operation;
    let mut action = Action::GentsReorder {
        request,
        check: false,
    };
    let binding = gentrix_local::digest(&action);
    let review = format!("{:x}", Sha256::digest(binding));
    let Action::GentsReorder { request, check } = &mut action else {
        unreachable!()
    };
    let order = match request.order() {
        Ok(order) => order,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if let Some(token) = confirmation {
        if *token != review {
            return print_outcome(Outcome::Refused(Refusal::Stale));
        }
        let count = order.len();
        eprintln!(
            "operation {operation} · inspect this ID if the result is unknown; do not resubmit"
        );
        let outcome = client.request(action)?;
        match &outcome {
            Outcome::GentsReordered(receipt)
                if receipt.valid(instance, operation, binding)
                    && receipt.replacements.len() == count => {}
            Outcome::Refused(_) => {}
            _ => {
                return Err(io::Error::other(
                    "Unexpected queue receipt; inspect the operation",
                ));
            }
        }
        print_outcome(outcome)
    } else {
        *check = true;
        let preview = serde_json::to_string(&Review {
            request,
            order,
            review,
        })?;
        match client.request(action)? {
            Outcome::Unreserved {
                operation: id,
                instance: owner,
            } if id == operation && owner == instance => {
                println!("{preview}");
                Ok(())
            }
            refused @ Outcome::Refused(_) => print_outcome(refused),
            _ => Err(invalid()),
        }
    }
}
