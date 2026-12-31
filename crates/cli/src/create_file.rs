//! Never put the new file's name or contents in the process arguments.
use super::*;
use base64::{Engine, engine::general_purpose::STANDARD};
use serde::Serialize;

#[derive(Serialize)]
struct Review {
    instance: Instance,
    operation: OperationId,
    project: ProjectId,
    root: String,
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

pub(super) enum Mode<'a> {
    Review,
    Create(&'a str, &'a str),
    Inspect(&'a str, &'a str),
}

pub(super) fn run(client: &mut Client, id: &str, mode: Mode<'_>) -> io::Result<()> {
    if !client.supports("files.create") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let instance = client.instance();
    let project = id.parse().map_err(io::Error::other)?;
    let (operation, review) = match mode {
        Mode::Create(id, token) | Mode::Inspect(id, token)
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
        Mode::Review => (Client::operation_id()?, None),
        _ => return print_outcome(Outcome::Refused(Refusal::Invalid)),
    };
    let draft = match project_file::text_request::<FileDraft>() {
        Ok(draft) => draft,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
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
    // Inspection reconstructs the original binding locally. Send only the ID,
    // never a creation request, even if no reservation exists on this desk.
    let (request, binding) = match mode {
        Mode::Review => (action, None),
        Mode::Create(..) => {
            eprintln!("operation {operation} · if unknown, inspect this ID; do not resubmit");
            let binding = gentrix_local::digest(&action);
            (action, Some(binding))
        }
        Mode::Inspect(..) => (
            Action::Inspect { operation },
            Some(gentrix_local::digest(&action)),
        ),
    };
    match client.request(request)? {
        Outcome::FileCreateReview {
            instance: owner,
            operation: op,
            project: scope,
            root,
            review,
        } if binding.is_none() && owner == instance && op == operation && scope == project => {
            let root = match root {
                Some(root) => root,
                // Older nodes have immutable project paths.
                None if !client.supports("project.relocate") => {
                    projects::resolve(client, project)?.root
                }
                None => return Err(invalid()),
            };
            print_private(&Review {
                instance,
                operation,
                project,
                root,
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
        _ if matches!(mode, Mode::Inspect(..)) => {
            print_outcome(Outcome::Refused(Refusal::Conflict))
        }
        _ => Err(io::Error::other(
            "Unexpected create receipt; inspect the operation",
        )),
    }
}
