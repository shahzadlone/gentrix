//! Never put the new file's name or contents in the process arguments.
use super::*;
use base64::{Engine, engine::general_purpose::STANDARD};
use serde::Serialize;

#[derive(Serialize)]
struct Review {
    instance: Instance,
    operation: OperationId,
    project: ProjectId,
    path: String,
    bytes: Revision,
    review: String,
}

#[derive(Serialize)]
struct Created {
    instance: Instance,
    operation: OperationId,
    project: ProjectId,
    selection: FileKey,
}

pub(super) fn run(
    client: &mut Client,
    id: &str,
    confirmation: Option<(&str, &str)>,
) -> io::Result<()> {
    if !client.supports("files.create") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let instance = client.instance();
    let project = id.parse().map_err(io::Error::other)?;
    let (operation, review) = match confirmation {
        Some((id, token))
            if token.len() == 64
                && token
                    .bytes()
                    .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f')) =>
        {
            (
                id.parse().map_err(io::Error::other)?,
                Some(token.to_owned()),
            )
        }
        Some(_) => return print_outcome(Outcome::Refused(Refusal::Invalid)),
        None => (Client::operation_id()?, None),
    };
    // Leave room for JSON escapes (including six bytes per control) and
    // the full directory key, but never let excess input reach the service.
    const LIMIT: u64 = 416 << 10;
    let mut input = Vec::new();
    io::stdin().take(LIMIT + 1).read_to_end(&mut input)?;
    if input.len() as u64 > LIMIT {
        return print_outcome(Outcome::Refused(Refusal::Exhausted));
    }
    let draft = match decode::<FileDraft>(&input) {
        Ok(draft) => draft,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    drop(input);
    let mut relative = Vec::new();
    if let Some(folder) = &draft.folder {
        if folder.path.len() > 5464 || STANDARD.decode_vec(&folder.path, &mut relative).is_err() {
            return print_outcome(Outcome::Refused(Refusal::Invalid));
        }
        relative.push(b'/');
    }
    relative.extend_from_slice(draft.name.as_bytes());
    let bytes = Revision(draft.text.len() as u64);
    let action = Action::CreateFile {
        request: Box::new(CreateFile {
            instance,
            operation,
            project,
            draft,
        }),
        review,
    };
    let binding = confirmation.map(|_| {
        eprintln!("operation {operation} · if unknown, inspect this ID; do not resubmit");
        gentrix_local::digest(&action)
    });
    match client.request(action)? {
        Outcome::FileCreateReview {
            instance: owner,
            operation: op,
            project: scope,
            review,
        } if binding.is_none() && owner == instance && op == operation && scope == project => {
            print_private(&Review {
                instance,
                operation,
                project,
                path: STANDARD.encode(relative),
                bytes,
                review,
            })
        }
        Outcome::FileCreated(result)
            if binding.is_some_and(|digest| result.valid(instance, operation, project, digest)) =>
        {
            let selection = FileKey {
                path: STANDARD.encode(relative),
                version: result.version,
            };
            print_private(&Created {
                instance,
                operation,
                project,
                selection,
            })
        }
        refused @ Outcome::Refused(_) => print_outcome(refused),
        _ => Err(io::Error::other(
            "Unexpected create receipt; inspect the operation",
        )),
    }
}
