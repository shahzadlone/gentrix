//! Initialize only the reviewed, saved plain folder. Git sees a new staging
//! directory, not the user's files. Only an intact, unborn .git is published.
use super::*;
use crate::folder_creation::{absent, output};
use gentrix_local::project::files::{beneath, display_control, hash};
use private::creation::{Approval, Ledger, State};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{ffi::CString, os::unix::fs::DirBuilderExt};

const LOG: Ledger<Witness> = Ledger::new(private::PROJECT_INITS);

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Witness {
    destination: String,
    directory: DirectoryIdentity,
    metadata: DirectoryIdentity,
}

fn destination(operation: OperationId, root: &str) -> Result<String, Refusal> {
    hash(("gentrix.init.destination.v1", operation, root))
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    instance: Instance,
    operation: OperationId,
    previous: OperationId,
    project: Project,
    branch: String,
    stage: String,
}

fn stage_name(operation: OperationId) -> String {
    format!(".gentrix-init-{operation}")
}

fn saved(client: &mut Client, id: ProjectId) -> Result<Project, Refusal> {
    let mut projects = catalog(client)?;
    let index = projects
        .iter()
        .position(|p| p.id == id)
        .ok_or(Refusal::Missing)?;
    let project = projects.swap_remove(index);
    let path = Path::new(&project.root);
    if projects.iter().any(|other| {
        project.identity == other.identity
            || path.starts_with(&other.root)
            || Path::new(&other.root).starts_with(path)
    }) {
        return Err(Refusal::Conflict);
    }
    Ok(project)
}

impl Request {
    fn token(&self) -> Result<String, Refusal> {
        hash(("gentrix.v1.project-init", self))
    }

    fn check_root(&self, client: &mut Client) -> Result<File, Refusal> {
        if tabs::storage(client)
            .map_err(|_| Refusal::Offline)?
            .is_some()
        {
            return Err(Refusal::StorageBlocked);
        }
        if saved(client, self.project.id)? != self.project {
            return Err(Refusal::Stale);
        }
        let path = Path::new(&self.project.root);
        if path.components().any(|part| part.as_os_str() == ".git")
            || self.project.root.chars().any(display_control)
        {
            return Err(Refusal::Denied);
        }
        let state = private::state_home()
            .and_then(fs::canonicalize)
            .map_err(|_| Refusal::StorageBlocked)?;
        let runtime = env::var_os("XDG_RUNTIME_DIR").ok_or(Refusal::Offline)?;
        let sockets = fs::canonicalize(runtime)
            .map_err(|_| Refusal::Offline)?
            .join("gentrix");
        // A new checkout must not cover the private library or a live socket.
        for private in [state, sockets] {
            if path.starts_with(&private) || private.starts_with(path) {
                return Err(Refusal::Denied);
            }
        }
        let pin = project::pin(&self.project)?;
        let root = File::open(project::descriptor(&pin)).map_err(|_| Refusal::Denied)?;
        let meta = root.metadata().map_err(|_| Refusal::Denied)?;
        // SAFETY: geteuid takes no arguments.
        if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o722 != 0o700 {
            return Err(Refusal::Denied);
        }
        // Check existence only. Do not run Git or follow a gitfile/symlink.
        for dir in path.ancestors().skip(1) {
            absent(&dir.join(".git"))?;
        }
        absent(&Path::new(&project::descriptor(&root)).join(".git"))?;
        Ok(root)
    }

    fn plan(&self, client: &mut Client) -> Result<File, Refusal> {
        let name = &self.branch;
        if name.len() > 255
            || name.starts_with('-')
            || name.starts_with("refs/")
            || matches!(name.as_str(), "@" | "HEAD")
        {
            return Err(Refusal::Invalid);
        }
        branch::validate(name)?;
        let component = stage_name(self.operation);
        if self.stage.len() + "/.git".len() >= 4096
            || Path::new(&self.project.root).join(&component).as_os_str() != self.stage.as_str()
        {
            return Err(Refusal::Invalid);
        }
        let root = self.check_root(client)?;
        absent(&Path::new(&project::descriptor(&root)).join(component))?;
        Ok(root)
    }

    fn matches(&self, checkout: &Checkout, metadata: DirectoryIdentity) -> bool {
        checkout.common == checkout.worktree
            && checkout.worktree.identity == metadata
            && checkout.commit.is_none()
            && checkout.object_format == "sha1"
            && checkout
                .branch
                .as_deref()
                .and_then(|b| b.strip_prefix("refs/heads/"))
                == Some(&self.branch)
    }

    fn publish(&self, client: &mut Client, root: File) -> Result<DirectoryIdentity, Refusal> {
        let component = stage_name(self.operation);
        let path = Path::new(&project::descriptor(&root)).join(&component);
        project::pin(&self.project)?;
        fs::DirBuilder::new()
            .mode(0o700)
            .create(&path)
            .map_err(|e| match e.kind() {
                io::ErrorKind::AlreadyExists => Refusal::Conflict,
                _ => Refusal::StorageBlocked,
            })?;
        let pin = beneath(&root, &CString::new(component).unwrap())?;
        let stage = File::open(project::descriptor(&pin)).map_err(|_| Refusal::Denied)?;
        let meta = stage.metadata().map_err(|_| Refusal::Denied)?;
        if !meta.is_dir() || meta.mode() & 0o777 != 0o700 {
            return Err(Refusal::Denied);
        }
        let (location, identity) = project::review_directory(self.stage.clone(), &stage)?;
        if location.root != self.stage {
            return Err(Refusal::Stale);
        }
        absent(&Path::new(&project::descriptor(&stage)).join(".git"))?;
        let git = Git::open(
            &self.stage,
            identity,
            Instant::now() + Duration::from_secs(5),
        )?;
        git.initialize(&stage, &self.branch, "sha1")?;
        let snapshot = git.observe()?.ok_or(Refusal::Stale)?;
        let metadata = snapshot.worktree.identity;
        if !self.matches(&snapshot, metadata) {
            return Err(Refusal::Stale);
        }
        // The container is private; keep the published metadata private too.
        let admin = project::pin_directory(&snapshot.worktree.path, metadata)?;
        let admin = File::open(project::descriptor(&admin)).map_err(|_| Refusal::Denied)?;
        use std::os::unix::fs::PermissionsExt;
        admin
            .set_permissions(fs::Permissions::from_mode(0o700))
            .map_err(|_| Refusal::StorageBlocked)?;
        for entry in [
            c"HEAD",
            c"config",
            c"objects/info",
            c"objects/pack",
            c"objects",
            c"refs/heads",
            c"refs/tags",
            c"refs",
        ] {
            let child = beneath(&admin, entry)?;
            OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_NONBLOCK)
                .open(project::descriptor(&child))
                .and_then(|file| file.sync_all())
                .map_err(|_| Refusal::StorageBlocked)?;
        }
        admin.sync_all().map_err(|_| Refusal::StorageBlocked)?;
        LOG.prepared(
            self.operation,
            &self.token()?,
            Witness {
                destination: destination(self.operation, &self.project.root)?,
                directory: self.project.identity,
                metadata,
            },
        )?;
        self.check_root(client)?;
        if git.observe()?.as_ref() != Some(&snapshot) {
            return Err(Refusal::Stale);
        }
        project::pin(&self.project)?;
        project::pin_directory(&self.stage, identity)?;
        publish_directory(&stage, c".git", &root, c".git")?;
        // Never remove recursively, including on failure. The directory must
        // still be ours and empty. After publication, ambiguity stays unknown.
        stage.sync_all().map_err(|_| Refusal::Unknown)?;
        project::pin_directory(&self.stage, identity).map_err(|_| Refusal::Unknown)?;
        fs::remove_dir(path)
            .and_then(|_| root.sync_all())
            .map_err(|_| Refusal::Unknown)?;
        project::pin(&self.project).map_err(|_| Refusal::Unknown)?;
        project::pin_directory(&format!("{}/.git", self.project.root), metadata)
            .map_err(|_| Refusal::Unknown)?;
        Ok(metadata)
    }
}

fn execute(client: &mut Client, args: &[String]) -> Result<Value, Refusal> {
    if !client.supports("project.inspect") {
        return Err(Refusal::Unsupported);
    }
    match args {
        [cmd, id, branch] if cmd == "review" => {
            let project = saved(client, id.parse().map_err(|_| Refusal::Invalid)?)?;
            let operation = Client::operation_id().map_err(|_| Refusal::Offline)?;
            let request = Request {
                instance: client.instance(),
                operation,
                previous: LOG.revision()?,
                stage: format!("{}/{}", project.root, stage_name(operation)),
                project,
                branch: branch.clone(),
            };
            request.plan(client)?;
            Ok(json!({"review":request.token()?,"request":request}))
        }
        [cmd, proof] if cmd == "apply" || cmd == "inspect" => {
            let request: Request = project_file::text_request()?;
            if request.instance != client.instance() || request.token()? != *proof {
                return Err(Refusal::Stale);
            }
            let state = LOG.run(
                client,
                Approval {
                    operation: request.operation,
                    previous: request.previous,
                    review: proof,
                },
                cmd == "inspect",
                |client| request.plan(client),
                |root, client| request.publish(client, root),
            )?;
            let state = match state {
                None => "missing",
                Some(State::Failed) => "failed",
                Some(State::Unknown) => "unknown",
                Some(State::Published(metadata)) => {
                    if let Ok(Some(snapshot)) = inspect(&request.project)
                        && request.matches(&snapshot, metadata)
                        && catalog(client)?.contains(&request.project)
                    {
                        "published"
                    } else {
                        "changed"
                    }
                }
            };
            Ok(
                json!({"operation":request.operation,"root":request.project.root,"branch":request.branch,"state":state}),
            )
        }
        _ => Err(Refusal::Invalid),
    }
}

fn verify(operation: &str, root: &str) -> Result<Value, Refusal> {
    let operation = operation.parse().map_err(|_| Refusal::Invalid)?;
    let (receipt, witness) = LOG.witness(operation)?;
    if destination(operation, root)? != witness.destination {
        return Err(Refusal::Stale);
    }
    project::pin_directory(root, witness.directory)?;
    project::pin_directory(&format!("{root}/.git"), witness.metadata)?;
    Ok(json!({"operation":operation,"root":root,"receipt":receipt}))
}

pub(crate) fn offline(args: &[String]) -> io::Result<()> {
    output(match args {
        [cmd] if cmd == "receipts" => LOG.history(),
        [cmd, op, root] if cmd == "verify" => verify(op, root),
        _ => Err(Refusal::Invalid),
    })
}

pub(crate) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    output(execute(client, args))
}
