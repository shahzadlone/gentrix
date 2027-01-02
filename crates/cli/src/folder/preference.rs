//! This device's initial choice in the folder picker. Not a profile path,
//! a project adoption or authority to launch anything.
use super::*;
use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case", tag = "mode", deny_unknown_fields)]
enum Choice {
    Pane,
    Home,
    Fixed {
        source: String,
        root: String,
        identity: DirectoryIdentity,
    },
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
enum Book {
    V1 {
        revision: OperationId,
        choice: Choice,
    },
}

fn read(record: &private::Record) -> io::Result<(String, Choice)> {
    Ok(match record.read()? {
        Some(Book::V1 { revision, choice }) => (revision.to_string(), choice),
        None => ("none".into(), Choice::Pane),
    })
}

fn home() -> io::Result<String> {
    env::var("HOME")
        .ok()
        .filter(|path| path.starts_with('/'))
        .ok_or_else(|| io::Error::other("Home unavailable. Choose another folder."))
}

fn describe(revision: &str, choice: &Choice) -> Value {
    let mut data = match choice {
        Choice::Pane => json!({"mode":"pane"}),
        Choice::Home => json!({"mode":"home"}),
        Choice::Fixed { source, root, .. } => json!({"mode":"fixed", "source":source, "cwd":root}),
    };
    data["revision"] = revision.into();
    data
}

fn stale() -> io::Error {
    io::Error::other("Starting folder changed. Reopen and review again.")
}

pub(crate) fn run(args: &[String]) -> io::Result<()> {
    if args.is_empty() {
        let (revision, choice) = read(&private::STARTING_FOLDER.open()?)?;
        return print_private(&describe(&revision, &choice));
    }
    let (expected, input, token) = match args {
        [verb, rev, input @ ..] if verb == "review" => (rev, input, None),
        [verb, rev, input @ .., flag, token] if verb == "save" && flag == "--review" => {
            (rev, input, Some(token))
        }
        _ => return Err(invalid()),
    };
    // Do not hold the shared private-directory lock while resolving a path.
    let choice = match input {
        [mode] if mode == "pane" => Choice::Pane,
        [mode] if mode == "home" => Choice::Home,
        [mode, path] if mode == "fixed" && path.starts_with('/') => {
            let (folder, identity) =
                gentrix_local::project::review(path.clone()).map_err(|_| {
                    io::Error::other(
                        "Starting folder unavailable. Choose an existing local folder.",
                    )
                })?;
            Choice::Fixed {
                source: folder.source,
                root: folder.root,
                identity,
            }
        }
        _ => return Err(invalid()),
    };
    let record = private::STARTING_FOLDER.open()?;
    let (revision, _) = read(&record)?;
    if revision != *expected {
        return Err(stale());
    }
    let mut hash = Sha256::new();
    serde_json::to_writer(
        &mut hash,
        &(
            "gentrix.v1.starting-folder",
            record.identity()?,
            &revision,
            &choice,
        ),
    )?;
    let review = format!("{:x}", hash.finalize());
    let data = if let Some(token) = token {
        if *token != review {
            return Err(stale());
        }
        let revision = Client::operation_id()?;
        let result = describe(&revision.to_string(), &choice);
        record.publish(&Book::V1 { revision, choice })?;
        result
    } else {
        let mut result = describe(&revision, &choice);
        result["review"] = review.into();
        result
    };
    drop(record);
    print_private(&data)
}

pub(super) fn resolve(client: &Client, expected: &str) -> io::Result<Folder> {
    let (revision, choice) = read(&private::STARTING_FOLDER.open()?)?;
    if revision != expected {
        return Err(stale());
    }
    let mut folder = match choice {
        Choice::Pane => {
            return Err(io::Error::other(
                "Select the current pane with --from or choose a directory.",
            ));
        }
        Choice::Home => Folder::resolve(client, &home()?)?,
        Choice::Fixed {
            source,
            root,
            identity,
        } => {
            let folder = Folder::resolve(client, &source)?;
            if folder.root != root || folder.identity != identity {
                return Err(stale());
            }
            folder
        }
    };
    folder.preference = Some(revision);
    Ok(folder)
}
