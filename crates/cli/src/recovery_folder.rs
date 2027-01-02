//! A human-selected recovery location is not a launch instruction. Keep the
//! private saved path readable even when its machine or mount is unavailable.
use super::*;
use gentrix_local::recovery_folder::{binding, leader, machine, observe};
use serde_json::json;
use sha2::{Digest, Sha256};

pub(super) fn saved(
    client: &mut Client,
    task: TaskId,
    target: Target,
) -> io::Result<Option<Box<FolderLink>>> {
    match client.request(Action::SavedFolder { task, target })? {
        Outcome::SavedFolder(record) if record.task == task && record.target == target => {
            Ok(Some(record))
        }
        Outcome::Refused(Refusal::Missing) => Ok(None),
        Outcome::Refused(reason) => Err(io::Error::other(format!("Folder lookup: {reason:?}"))),
        _ => Err(invalid()),
    }
}

// Check from outside in. Never probe a path on a different machine or
// inspect Git metadata until the exact working directory has been proved.
pub(super) fn check(folder: &RecoveryFolder) -> &'static str {
    let Ok(host) = machine() else {
        return "machine_unavailable";
    };
    if host != folder.machine {
        return "machine_changed";
    }
    let current = match observe(folder.path.clone(), host) {
        Ok(current) => current,
        Err(Refusal::Missing) => return "missing",
        Err(Refusal::Invalid | Refusal::Stale) => return "directory_changed",
        Err(_) => return "unavailable",
    };
    if current.filesystem != folder.filesystem {
        return "filesystem_changed";
    }
    if current.path != folder.path || current.identity != folder.identity {
        return "directory_changed";
    }
    match checkout::recovery_pin(&folder.path, folder.identity) {
        Err(_) => "checkout_unavailable",
        Ok(pin) if pin != folder.checkout => "checkout_changed",
        Ok(_) => "available",
    }
}

fn capture(client: &mut Client, task: TaskId, target: Target) -> io::Result<FolderLink> {
    let address = client.resolve(Selector::Task(task))?;
    let stale = || io::Error::other("Stale: original leader or task placement unavailable");
    if address.target != target
        || address.task != task
        || address.parked
        || address.ended
        || address.closed.is_some()
    {
        return Err(stale());
    }
    let live = |client: &mut Client| -> io::Result<u32> {
        client
            .inventory()?
            .0
            .into_iter()
            .find(|p| p.target == target && p.exit.is_none() && !p.eof)
            .map(|p| p.pid)
            .ok_or_else(stale)
    };
    let pid = live(client)?;
    let mut entry =
        leader(pid).map_err(|reason| io::Error::other(format!("Leader folder: {reason:?}")))?;
    if live(client)? != pid {
        return Err(stale());
    }
    entry.checkout = checkout::recovery_pin(&entry.path, entry.identity)
        .map_err(|reason| io::Error::other(format!("Cannot verify checkout: {reason:?}")))?;
    Ok(FolderLink {
        operation: Client::operation_id()?,
        task,
        target,
        space: address.space,
        project: address.project,
        tab: address.tab,
        tab_revision: address.tab_revision,
        entry,
    })
}

fn token(link: &FolderLink) -> String {
    format!("{:x}", Sha256::digest(binding(link)))
}

pub(super) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    if !client.supports("layout.folder") {
        return print_outcome(Outcome::Refused(Refusal::Unsupported));
    }
    let instance = client.instance();
    match args {
        [verb, task, flag, exact, options @ ..] if flag == "--target" => {
            let operation = match (verb.as_str(), options) {
                ("review" | "show" | "check", []) => None,
                ("file", [flag, id]) if flag == "--operation" => {
                    Some(id.parse::<OperationId>().map_err(io::Error::other)?)
                }
                _ => return Err(invalid()),
            };
            let Selector::Task(task) = selector(task, false)? else {
                return Err(invalid());
            };
            let target: Target = serde_json::from_str(exact)?;
            if verb != "review" {
                let Some(request) = saved(client, task, target)? else {
                    return print_outcome(Outcome::Refused(Refusal::Missing));
                };
                if let Some(id) = operation {
                    if request.operation != id {
                        return print_outcome(Outcome::Refused(Refusal::Stale));
                    }
                    return recovery::folder_file(client, &request);
                }
                return if verb == "show" {
                    print_private(&request)
                } else {
                    let state = check(&request.entry);
                    print_private(&json!({"request":request,"state":state}))
                };
            }
            let request = Box::new(capture(client, task, target)?);
            let operation = request.operation;
            let preview = json!({"request":request,"review":token(&request)});
            match client.request(Action::SaveFolder {
                request,
                check: true,
            })? {
                Outcome::Unreserved {
                    operation: id,
                    instance: owner,
                } if id == operation && owner == instance => print_private(&preview),
                result @ Outcome::Refused(_) => print_outcome(result),
                _ => Err(invalid()),
            }
        }
        [verb, review] if verb == "save" => {
            let mut bytes = Vec::new();
            io::stdin().take(16385).read_to_end(&mut bytes)?;
            if bytes.len() > 16384 {
                return Err(invalid());
            }
            let request: Box<FolderLink> = decode(&bytes).map_err(|_| invalid())?;
            if request.target.instance != instance || token(&request) != *review {
                return print_outcome(Outcome::Refused(Refusal::Stale));
            }
            if let Some(prior) = saved(client, request.task, request.target)? {
                return if prior == request {
                    print_private(&prior)
                } else {
                    print_outcome(Outcome::Refused(Refusal::Conflict))
                };
            }
            if check(&request.entry) != "available" {
                return print_outcome(Outcome::Refused(Refusal::Stale));
            }
            eprintln!(
                "operation {} · inspect this ID if the result is unknown",
                request.operation
            );
            match client.request(Action::SaveFolder {
                request,
                check: false,
            })? {
                Outcome::SavedFolder(record) if token(&record) == *review => print_private(&record),
                result @ Outcome::Refused(_) => print_outcome(result),
                _ => Err(invalid()),
            }
        }
        _ => Err(invalid()),
    }
}
