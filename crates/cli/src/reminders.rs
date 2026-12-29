//! Device-local bookmarks, not a second operation journal. A fingerprint
//! can reject changed launch inputs, never reproduce them or prove absence.
use super::*;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    collections::HashSet,
    fs::{self, File, OpenOptions},
    io::{ErrorKind, Write},
    os::{
        fd::AsRawFd,
        unix::fs::{MetadataExt, OpenOptionsExt},
    },
    path::PathBuf,
};

const LIMIT: usize = 128;
const BYTES: u64 = 128 * 1024;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Reminder {
    operation: OperationId,
    instance: Instance,
    space: SpaceId,
    layout: Revision,
    placement: Option<Placement>,
    project: Option<ProjectId>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    proof: Option<Proof>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Proof {
    origin: ShellOrigin,
    fingerprint: String,
}

// Older desktops can still inspect and dismiss these reminders. Their
// untagged home-shell fingerprint can never authorize a directory launch.
const DIRECTORY: &str = "directory:";

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    v1: Vec<Reminder>,
}

fn damaged() -> io::Error {
    io::Error::other("Private reminders are damaged or unsupported; no changes made")
}

struct Store {
    dir: File,
    root: PathBuf,
    book: Book,
}

impl Store {
    fn open() -> io::Result<Self> {
        let path = env::var_os("XDG_STATE_HOME")
            .filter(|s| !s.is_empty())
            .map(PathBuf::from)
            .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".local/state")))
            .ok_or_else(|| io::Error::other("set XDG_STATE_HOME"))?
            .join("gentrix-desktop");
        gentrix_local::private_dir(&path)?;
        let dir = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_DIRECTORY)
            .open(path)?;
        dir.lock()?;
        let root = PathBuf::from(format!("/proc/self/fd/{}", dir.as_raw_fd()));
        let meta = dir.metadata()?;
        // SAFETY: geteuid has no preconditions.
        if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o077 != 0 {
            return Err(damaged());
        }
        let book = match OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(root.join("reminders"))
        {
            Err(e) if e.kind() == ErrorKind::NotFound => Book { v1: Vec::new() },
            Err(e) => return Err(e),
            Ok(file) => {
                let stat = file.metadata()?;
                if !stat.is_file()
                    || stat.uid() != meta.uid()
                    || stat.mode() & 0o077 != 0
                    || stat.nlink() != 1
                    || stat.len() > BYTES
                {
                    return Err(damaged());
                }
                let mut bytes = Vec::with_capacity(stat.len() as usize);
                file.take(BYTES + 1).read_to_end(&mut bytes)?;
                let (seal, body) = bytes.split_at_checked(32).ok_or_else(damaged)?;
                if bytes.len() as u64 > BYTES || Sha256::digest(body)[..] != *seal {
                    return Err(damaged());
                }
                let book: Book = serde_json::from_slice(body).map_err(|_| damaged())?;
                let mut seen = HashSet::new();
                if book.v1.len() > LIMIT
                    || book.v1.iter().any(|r| {
                        !seen.insert(r.operation)
                            || r.placement.is_some_and(|p| p.anchor.instance != r.instance)
                    })
                {
                    return Err(damaged());
                }
                book
            }
        };
        Ok(Self { dir, root, book })
    }

    fn publish(&self) -> io::Result<()> {
        let stage = self.root.join("reminders.stage");
        // A crash before rename cannot have sent the request. Under the
        // directory lock this file never belongs to another live writer.
        match fs::remove_file(&stage) {
            Ok(()) => (),
            Err(e) if e.kind() == ErrorKind::NotFound => (),
            Err(e) => return Err(e),
        }
        let body = serde_json::to_vec(&self.book)?;
        if body.len() as u64 + 32 > BYTES {
            return Err(damaged());
        }
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&stage)?;
        file.write_all(&Sha256::digest(&body))?;
        file.write_all(&body)?;
        file.sync_all()?;
        fs::rename(stage, self.root.join("reminders"))?;
        self.dir.sync_all()?;
        File::open(self.root.join(".."))?.sync_all()
    }

    fn save(reminder: Reminder) -> io::Result<()> {
        let mut store = Self::open()?;
        if store.book.v1.len() == LIMIT {
            return Err(io::Error::other(
                "Private reminders full. Review Operations before opening another terminal.",
            ));
        }
        if store
            .book
            .v1
            .iter()
            .any(|r| r.operation == reminder.operation)
        {
            return Err(io::Error::other("Duplicate operation"));
        }
        store.book.v1.push(reminder);
        store.publish()
    }
}

pub(super) fn local(args: &[String]) -> io::Result<()> {
    match args {
        [] => {
            let reminders = Store::open()?
                .book
                .v1
                .into_iter()
                .map(|mut reminder| {
                    let directory = reminder
                        .proof
                        .take()
                        .is_some_and(|p| p.fingerprint.starts_with(DIRECTORY));
                    let mut entry = serde_json::json!(reminder);
                    if directory {
                        entry["needsDirectory"] = true.into();
                    }
                    entry
                })
                .collect::<Vec<_>>();
            println!("{}", serde_json::json!({"reminders":reminders}));
        }
        [command] if command == "count" => {
            let count = Store::open()?.book.v1.len();
            println!("{}", serde_json::json!({"count":count}));
        }
        [command, id, boot, keeper] if command == "dismiss" => {
            let operation: OperationId = id.parse().map_err(io::Error::other)?;
            let instance = Instance {
                boot: boot.parse().map_err(io::Error::other)?,
                keeper: keeper.parse().map_err(io::Error::other)?,
            };
            dismiss(operation, instance)?;
            println!("{}", serde_json::json!({"dismissed":operation}));
        }
        _ => return Err(invalid()),
    }
    Ok(())
}

pub(super) fn dismiss(operation: OperationId, instance: Instance) -> io::Result<()> {
    let mut store = Store::open()?;
    let Some(index) = store
        .book
        .v1
        .iter()
        .position(|r| r.operation == operation && r.instance == instance)
    else {
        return Err(io::Error::other("No matching reminder"));
    };
    store.book.v1.remove(index);
    store.publish()
}

fn fingerprint(request: &Allocation) -> io::Result<String> {
    Ok(format!(
        "{:x}",
        Sha256::digest(serde_json::to_vec(request)?)
    ))
}

/// Save before sending. A draining pre-finish keeper still understands
/// ordinary opens, but its reminders can only be inspected or dismissed.
pub(super) fn remember(client: &Client, request: Allocation) -> io::Result<Action> {
    let proof = if client.supports("operation.finish") {
        Some(Proof {
            origin: request.origin,
            fingerprint: if request.directory.is_some() {
                format!("{DIRECTORY}{}", fingerprint(&request)?)
            } else {
                fingerprint(&request)?
            },
        })
    } else {
        None
    };
    let reviewed = proof.is_some();
    Store::save(Reminder {
        operation: request.launch.operation,
        instance: request.launch.instance,
        space: request.space,
        layout: request.layout,
        placement: request.placement,
        project: request.project.as_ref().map(|p| p.id),
        proof,
    })?;
    if reviewed {
        return Ok(Action::Allocation {
            request: Box::new(request),
            check: false,
        });
    }
    let Allocation {
        launch,
        placement,
        space,
        project,
        origin,
        ..
    } = request;
    Ok(match (placement, project) {
        (Some(placement), Some(project)) => Action::SplitProject {
            launch,
            placement,
            project,
        },
        (None, Some(project)) => Action::OpenProject {
            launch,
            space,
            project,
        },
        (Some(placement), None) => Action::Split { launch, placement },
        (None, None) if origin == ShellOrigin::Initial => Action::Initialize(launch),
        (None, None) => Action::OpenIn { launch, space },
    })
}

pub(super) fn initial_waiting(instance: Instance) -> io::Result<bool> {
    Ok(Store::open()?.book.v1.into_iter().any(|r| {
        r.instance == instance && r.proof.is_some_and(|p| p.origin == ShellOrigin::Initial)
    }))
}

fn original(operation: OperationId, instance: Instance) -> io::Result<Reminder> {
    Store::open()?
        .book
        .v1
        .into_iter()
        .find(|r| r.operation == operation && r.instance == instance)
        .ok_or_else(|| io::Error::other("No matching reminder on this keeper"))
}

pub(super) fn finish(
    client: &mut Client,
    op: &str,
    review: Option<&str>,
    options: &[String],
) -> io::Result<()> {
    let folder = match options {
        [] => None,
        [flag, path] if flag == "--cwd" => Some(folder::Folder::resolve(client, path)?),
        _ => return Err(invalid()),
    };
    let operation = op.parse().map_err(io::Error::other)?;
    let instance = client.instance();
    let ticket = original(operation, instance)?;
    let proof = ticket
        .proof
        .ok_or_else(|| io::Error::other("Earlier reminder: inspection only"))?;
    let stale = || io::Error::other("Stale launch review. Inspect the original operation.");
    let expected = proof.fingerprint.strip_prefix(DIRECTORY);
    if expected.is_some() && folder.is_none() {
        return Err(io::Error::other(
            "Supply the original starting folder with --cwd PATH. Nothing sent.",
        ));
    }
    if !client.supports("operation.finish") {
        return Err(io::Error::other("Unsupported"));
    }
    let workspace = config::workspace()?;
    if workspace["environment"] != "Host"
        || (proof.origin != ShellOrigin::Manual && workspace["startup"] != "Plain shell")
        || (proof.origin == ShellOrigin::SpaceStartup && workspace["auto_start"] != true)
    {
        return Err(io::Error::other("Startup policy changed. Nothing sent."));
    }
    let mut launch = tabs::home_shell(instance, operation)?;
    let project = ticket
        .project
        .map(|id| projects::resolve(client, id))
        .transpose()?;
    if let Some(p) = &project {
        launch.cwd.clone_from(&p.root);
    }
    if let Some(folder) = &folder {
        folder.apply(&mut launch);
    }
    let request = Box::new(Allocation {
        launch,
        origin: proof.origin,
        space: ticket.space,
        layout: ticket.layout,
        placement: ticket.placement,
        project,
        directory: folder.map(|f| f.identity),
    });
    let token = fingerprint(&request)?;
    if token != expected.unwrap_or(&proof.fingerprint) || review.is_some_and(|value| value != token)
    {
        return Err(stale());
    }
    // A missing inspect reply, local file or pending-list entry is never
    // enough. Both owners must affirm this exact request is unreserved.
    let expected = Outcome::Unreserved {
        operation,
        instance,
    };
    if tabs::checked(
        client,
        Action::Allocation {
            request: request.clone(),
            check: true,
        },
    )? != expected
    {
        return Err(stale());
    }
    if review.is_none() {
        println!(
            "{}",
            serde_json::json!({
                "operation":operation, "instance":instance, "review":token,
                "origin":proof.origin, "space":ticket.space, "layout":ticket.layout,
                "placement":ticket.placement, "project":ticket.project,
                "program":request.launch.program, "cwd":request.launch.cwd,
            })
        );
        return Ok(());
    }
    // Dismissal while reviewing cancels eligibility. Do not hold the
    // private file lock over a dispatch, which may block or lose its reply.
    if original(operation, instance)?
        .proof
        .is_none_or(|p| p.fingerprint != proof.fingerprint)
    {
        return Err(stale());
    }
    eprintln!("operation {operation} · inspect this ID if the result is unknown");
    let result = client.request(Action::Allocation {
        request,
        check: false,
    })?;
    println!("{}", serde_json::to_string(&result)?);
    match result {
        Outcome::Opened(target) if target.instance == instance => Ok(()),
        Outcome::Refused(reason) => Err(io::Error::other(format!("{reason:?}"))),
        _ => Err(stale()),
    }
}

pub(super) fn allocate(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [boot, keeper, space, revision, rest @ ..] = args else {
        return Err(invalid());
    };
    let instance = Instance {
        boot: boot.parse().map_err(io::Error::other)?,
        keeper: keeper.parse().map_err(io::Error::other)?,
    };
    let space: SpaceId = space.parse().map_err(io::Error::other)?;
    let stale = || io::Error::other("Stale desktop placement. Refresh before opening a terminal.");
    let matches_revision = |actual: Revision, text: &str| {
        !text.starts_with('+')
            && (text.len() == 1 || !text.starts_with('0'))
            && text.parse() == Ok(actual.0)
    };
    if client.instance() != instance {
        return Err(stale());
    }
    let (layout, _) = tabs::tabs(client)?;
    if layout.instance != instance
        || !matches_revision(layout.revision, revision)
        || (layout.space != space && !layout.spaces.iter().any(|s| s.id == space))
    {
        return Err(stale());
    }
    let mut folder = None;
    let (placement, project) = match rest {
        [] => (None, None),
        [flag, path, review, token] if flag == "--cwd" && review == "--review" => {
            let directory = folder::Folder::resolve(client, path)?;
            directory.verify(&layout, space, &shell(), token)?;
            folder = Some(directory);
            (None, None)
        }
        [flag, id] if flag == "--project" => (None, Some(id.parse().map_err(io::Error::other)?)),
        [pane, side, expected] => {
            let pane: PaneId = pane.parse().map_err(io::Error::other)?;
            let (tab, anchor) = layout
                .tabs
                .iter()
                .find_map(|t| {
                    t.targets()
                        .find(|target| target.pane == pane)
                        .map(|target| (t, target))
                })
                .ok_or_else(stale)?;
            if tab.space.unwrap_or(layout.space) != space
                || tab.hold.is_some()
                || tab.end.is_some()
                || !matches_revision(tab.revision, expected)
                || anchor.instance != instance
            {
                return Err(stale());
            }
            let binding = layout
                .tasks
                .iter()
                .find(|b| b.run == anchor.run)
                .ok_or_else(stale)?;
            (
                Some(Placement {
                    tab: tab.id,
                    anchor,
                    expected: tab.revision,
                    side: tabs::side(side)?,
                }),
                binding.project,
            )
        }
        _ => return Err(invalid()),
    };
    let operation = Client::operation_id()?;
    let mut launch = tabs::home_shell(instance, operation)?;
    if let Some(folder) = &folder {
        folder.apply(&mut launch);
    }
    let binding = project
        .map(|id| projects::resolve(client, id))
        .transpose()?;
    if let Some(root) = &binding {
        launch.cwd.clone_from(&root.root);
    }
    let action = remember(
        client,
        Allocation {
            launch,
            origin: ShellOrigin::Manual,
            space,
            layout: layout.revision,
            placement,
            project: binding,
            directory: folder.map(|f| f.identity),
        },
    )
    .map_err(|e| {
        io::Error::other(format!(
            "Cannot save private reminder. Nothing started. {e}"
        ))
    })?;
    eprintln!("operation {operation} · Check Operations before repeating this request.");
    let target = opened(client, action)?;
    if target.instance != instance {
        return Err(stale());
    }
    println!(
        "{}",
        serde_json::json!({"operation":operation,"target":target})
    );
    Ok(())
}
