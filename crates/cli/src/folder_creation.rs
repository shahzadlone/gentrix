//! Exclusive creation for named project folders and dated scratch work.
//! The receipt domains, eligibility to launch and catalog decisions are separate.
use super::*;
use gentrix_local::project::{
    self,
    files::{beneath, display_control, hash},
};
use private::creation::{Approval, Ledger, State};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    ffi::CString,
    fs::{self, File},
    os::unix::fs::{DirBuilderExt, MetadataExt},
    path::Path,
    time::{SystemTime, UNIX_EPOCH},
};

#[derive(Clone, Copy)]
pub(super) enum Purpose {
    Scratch,
    Project,
}

impl Purpose {
    fn ledger(self) -> Ledger<Witness> {
        Ledger::new(match self {
            Self::Scratch => private::SCRATCH,
            Self::Project => private::PROJECT_FOLDERS,
        })
    }

    fn name(
        self,
        created: Revision,
        operation: OperationId,
        named: &str,
    ) -> Result<String, Refusal> {
        match self {
            Self::Scratch => leaf(created, operation),
            Self::Project => {
                if named.trim().is_empty()
                    || named.len() > 255
                    || named.contains('/')
                    || matches!(named, "." | "..")
                    || named.eq_ignore_ascii_case(".git")
                    || named.chars().any(display_control)
                {
                    return Err(Refusal::Invalid);
                }
                Ok(named.to_owned())
            }
        }
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Witness {
    destination: String,
    directory: DirectoryIdentity,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    instance: Instance,
    operation: OperationId,
    previous: OperationId,
    created: Revision,
    parent: DirectoryIdentity,
    root: String,
}

fn leaf(created: Revision, operation: OperationId) -> Result<String, Refusal> {
    let stamp = libc::time_t::try_from(created.0).map_err(|_| Refusal::Invalid)?;
    let mut out = std::mem::MaybeUninit::uninit();
    // SAFETY: gmtime_r initializes the caller's tm only on success.
    let date = unsafe {
        if libc::gmtime_r(&stamp, out.as_mut_ptr()).is_null() {
            return Err(Refusal::Invalid);
        }
        out.assume_init()
    };
    if !(70..=8099).contains(&date.tm_year) {
        return Err(Refusal::Invalid);
    }
    Ok(format!(
        "Scratch-{:04}-{:02}-{:02}-{operation}",
        date.tm_year + 1900,
        date.tm_mon + 1,
        date.tm_mday
    ))
}

fn destination(purpose: Purpose, operation: OperationId, root: &str) -> Result<String, Refusal> {
    let domain = match purpose {
        Purpose::Scratch => "gentrix.scratch.destination.v1",
        Purpose::Project => "gentrix.project-folder.destination.v1",
    };
    hash((domain, operation, root))
}

pub(super) fn absent(path: &Path) -> Result<(), Refusal> {
    match fs::symlink_metadata(path) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(()),
        Ok(_) => Err(Refusal::Conflict),
        Err(_) => Err(Refusal::Denied),
    }
}

impl Request {
    fn token(&self, purpose: Purpose) -> Result<String, Refusal> {
        let domain = match purpose {
            Purpose::Scratch => "gentrix.v1.scratch",
            Purpose::Project => "gentrix.v1.project-folder",
        };
        hash((domain, self))
    }

    fn plan(&self, purpose: Purpose, client: &mut Client) -> Result<File, Refusal> {
        if tabs::storage(client)
            .map_err(|_| Refusal::Offline)?
            .is_some()
        {
            return Err(Refusal::StorageBlocked);
        }
        let root = Path::new(&self.root);
        let parent = root.parent().ok_or(Refusal::Invalid)?;
        let name = purpose.name(self.created, self.operation, project::name(&self.root))?;
        if !root.is_absolute()
            || self.root.len() >= 4096
            || self.root.chars().any(display_control)
            || parent.join(&name).as_os_str() != self.root.as_str()
            || parent.components().any(|part| part.as_os_str() == ".git")
        {
            return Err(Refusal::Invalid);
        }
        let pin = project::pin_directory(parent.to_str().ok_or(Refusal::Invalid)?, self.parent)?;
        let dir = File::open(project::descriptor(&pin)).map_err(|_| Refusal::Denied)?;
        let meta = dir.metadata().map_err(|_| Refusal::Denied)?;
        // SAFETY: geteuid takes no arguments.
        if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o722 != 0o700 {
            return Err(Refusal::Denied);
        }
        let state = private::state_home()
            .and_then(fs::canonicalize)
            .map_err(|_| Refusal::StorageBlocked)?;
        let runtime = env::var_os("XDG_RUNTIME_DIR").ok_or(Refusal::Offline)?;
        let sockets = fs::canonicalize(runtime)
            .map_err(|_| Refusal::Offline)?
            .join("gentrix");
        if root.starts_with(state) || root.starts_with(sockets) {
            return Err(Refusal::Denied);
        }
        let projects = match client
            .request(Action::Projects {})
            .map_err(|_| Refusal::Offline)?
        {
            Outcome::Projects(items) => items,
            Outcome::Refused(reason) => return Err(reason),
            _ => return Err(Refusal::Invalid),
        };
        if projects.iter().any(|p| {
            p.identity == self.parent
                || root.starts_with(&p.root)
                || Path::new(&p.root).starts_with(root)
        }) {
            return Err(Refusal::Conflict);
        }
        // Check marker existence only, including files, symlinks and broken links.
        for ancestor in parent.ancestors() {
            absent(&ancestor.join(".git"))?;
        }
        absent(&Path::new(&project::descriptor(&dir)).join(name))?;
        Ok(dir)
    }

    fn create(&self, purpose: Purpose, parent: File) -> Result<DirectoryIdentity, Refusal> {
        let path = Path::new(&self.root);
        let base = path
            .parent()
            .and_then(Path::to_str)
            .ok_or(Refusal::Invalid)?;
        let name = path
            .file_name()
            .and_then(|s| s.to_str())
            .ok_or(Refusal::Invalid)?;
        let component = CString::new(name).map_err(|_| Refusal::Invalid)?;
        let proof = self.token(purpose)?;
        let destination = destination(purpose, self.operation, &self.root)?;
        project::pin_directory(base, self.parent)?;
        fs::DirBuilder::new()
            .mode(0o700)
            .create(Path::new(&project::descriptor(&parent)).join(name))
            .map_err(|e| match e.kind() {
                io::ErrorKind::AlreadyExists => Refusal::Conflict,
                _ => Refusal::StorageBlocked,
            })?;
        // From mkdir onward the effect may be visible. Never undo by name,
        // retry creation, or turn missing durability evidence into failure.
        let child = beneath(&parent, &component).map_err(|_| Refusal::Unknown)?;
        let meta = child.metadata().map_err(|_| Refusal::Unknown)?;
        if !meta.is_dir() || meta.mode() & 0o777 != 0o700 {
            return Err(Refusal::Unknown);
        }
        let (review, directory) =
            project::review_directory(self.root.clone(), &child).map_err(|_| Refusal::Unknown)?;
        if review.root != self.root {
            return Err(Refusal::Unknown);
        }
        purpose
            .ledger()
            .prepared(
                self.operation,
                &proof,
                Witness {
                    destination,
                    directory,
                },
            )
            .map_err(|_| Refusal::Unknown)?;
        parent.sync_all().map_err(|_| Refusal::Unknown)?;
        project::pin_directory(&self.root, directory).map_err(|_| Refusal::Unknown)?;
        Ok(directory)
    }
}

impl Purpose {
    pub(super) fn verify(
        self,
        operation: OperationId,
        root: &str,
    ) -> Result<(&'static str, DirectoryIdentity), Refusal> {
        let (receipt, witness) = self.ledger().witness(operation)?;
        if witness.destination != destination(self, operation, root)? {
            return Err(Refusal::Stale);
        }
        project::pin_directory(root, witness.directory).map_err(|_| Refusal::Stale)?;
        Ok((receipt, witness.directory))
    }

    fn adoption(
        self,
        client: &mut Client,
        operation: OperationId,
        root: &str,
    ) -> Result<Value, Refusal> {
        let (status, expected) = self.verify(operation, root)?;
        if status != "published" {
            return Err(Refusal::Unknown);
        }
        let (mut local, identity) = project::review(root.to_owned())?;
        if identity != expected || local.root != root {
            return Err(Refusal::Stale);
        }
        let action = Action::ReviewProject {
            path: root.to_owned(),
        };
        let remote = match client.request(action).map_err(|_| Refusal::Offline)? {
            Outcome::ProjectReview(review) => review,
            Outcome::Refused(reason) => return Err(reason),
            _ => return Err(Refusal::Invalid),
        };
        local.existing = remote.existing;
        if local != *remote {
            return Err(Refusal::Stale);
        }
        Ok(json!({"operation":operation,"projectReview":local}))
    }

    fn execute(self, client: &mut Client, args: &[String]) -> Result<Value, Refusal> {
        if !client.supports("project.inspect") {
            return Err(Refusal::Unsupported);
        }
        let log = self.ledger();
        match args {
            [cmd, operation, root] if matches!(self, Self::Project) && cmd == "adoption" => self
                .adoption(
                    client,
                    operation.parse().map_err(|_| Refusal::Invalid)?,
                    root,
                ),
            [cmd, base, rest @ ..] if cmd == "review" => {
                let name = match (self, rest) {
                    (Self::Scratch, []) => "",
                    (Self::Project, [name]) => name,
                    _ => return Err(Refusal::Invalid),
                };
                let (review, parent) = project::review(base.clone())?;
                if review.root != *base {
                    return Err(Refusal::Denied);
                }
                let operation = Client::operation_id().map_err(|_| Refusal::Offline)?;
                let created = Revision(
                    SystemTime::now()
                        .duration_since(UNIX_EPOCH)
                        .map_err(|_| Refusal::Offline)?
                        .as_secs(),
                );
                let root = Path::new(base)
                    .join(self.name(created, operation, name)?)
                    .into_os_string()
                    .into_string()
                    .map_err(|_| Refusal::Invalid)?;
                let request = Request {
                    instance: client.instance(),
                    operation,
                    previous: log.revision()?,
                    created,
                    parent,
                    root,
                };
                request.plan(self, client)?;
                Ok(json!({"review":request.token(self)?, "request":request}))
            }
            [cmd, proof] if cmd == "apply" || cmd == "inspect" => {
                let request: Request = project_file::text_request()?;
                if request.instance != client.instance() || request.token(self)? != *proof {
                    return Err(Refusal::Stale);
                }
                let key = Approval {
                    operation: request.operation,
                    previous: request.previous,
                    review: proof,
                };
                let state = log.run(
                    client,
                    key,
                    cmd == "inspect",
                    |client| request.plan(self, client),
                    |parent, _| request.create(self, parent),
                )?;
                let state = match state {
                    None => "missing",
                    Some(State::Unknown) => "unknown",
                    Some(State::Failed) => "failed",
                    Some(State::Published(id))
                        if project::pin_directory(&request.root, id).is_ok() =>
                    {
                        "published"
                    }
                    Some(State::Published(_)) => "changed",
                };
                Ok(json!({"state":state, "root":request.root, "operation":request.operation}))
            }
            _ => Err(Refusal::Invalid),
        }
    }

    pub(super) fn run(self, client: &mut Client, args: &[String]) -> io::Result<()> {
        output(self.execute(client, args))
    }

    pub(super) fn offline(self, args: &[String]) -> io::Result<()> {
        output(match args {
            [cmd] if cmd == "receipts" => self.ledger().history(),
            [cmd, operation, root] if cmd == "verify" => {
                let id = operation.parse().map_err(io::Error::other)?;
                self.verify(id, root)
                    .map(|(receipt, _)| json!({"operation":id,"receipt":receipt,"root":root}))
            }
            _ => Err(Refusal::Invalid),
        })
    }
}
pub(super) fn output(result: Result<Value, Refusal>) -> io::Result<()> {
    match result {
        Ok(report) => print_private(&report),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}
