//! Copy one local branch, not the source checkout, credentials or worktree.
//! Stage on the destination filesystem; never expose a partial final tree or
//! remove a directory after losing track of its owner.
mod pack;
mod receipts;

use super::*;
use gentrix_local::project::files::{beneath, display_control, hash};
use receipts::State;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    ffi::CString,
    os::{fd::AsRawFd, unix::fs::DirBuilderExt},
};

#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Request {
    instance: Instance,
    operation: OperationId,
    previous: OperationId,
    project: ProjectId,
    source: String,
    pin: String,
    branch: String,
    commit: String,
    root: String,
    stage: String,
    parent: DirectoryIdentity,
}

impl Request {
    fn token(&self) -> Result<String, Refusal> {
        hash(("gentrix.v1.local-clone", self))
    }

    fn matches(&self, copy: &Checkout) -> bool {
        copy.branch.as_ref() == Some(&self.branch)
            && copy.commit.as_ref() == Some(&self.commit)
            && copy.common == copy.worktree
    }
}

struct Plan {
    request: Request,
    source: Project,
    snapshot: Checkout,
    parent: File,
    stage: CString,
    name: CString,
}

fn catalog(client: &mut Client) -> Result<Vec<Project>, Refusal> {
    match client
        .request(Action::Projects {})
        .map_err(|_| Refusal::Offline)?
    {
        Outcome::Projects(projects) => Ok(projects),
        Outcome::Refused(reason) => Err(reason),
        _ => Err(Refusal::Invalid),
    }
}

fn source<'a>(catalog: &'a [Project], id: ProjectId, root: &Path) -> Result<&'a Project, Refusal> {
    if catalog
        .iter()
        .any(|p| root.starts_with(&p.root) || Path::new(&p.root).starts_with(root))
    {
        return Err(Refusal::Conflict);
    }
    catalog.iter().find(|p| p.id == id).ok_or(Refusal::Missing)
}

fn prepare(
    client: &mut Client,
    id: ProjectId,
    root: &str,
    operation: OperationId,
    previous: OperationId,
) -> Result<Plan, Refusal> {
    if tabs::storage(client)
        .map_err(|_| Refusal::Offline)?
        .is_some()
    {
        return Err(Refusal::StorageBlocked);
    }
    let path = Path::new(root);
    let base = path
        .parent()
        .and_then(|p| p.to_str())
        .ok_or(Refusal::Invalid)?;
    let leaf = path
        .file_name()
        .and_then(|p| p.to_str())
        .ok_or(Refusal::Invalid)?;
    if !path.is_absolute()
        || root.len() >= 4096
        || root.chars().any(display_control)
        || leaf.starts_with('.')
        || leaf.len() > 255
        || path
            .components()
            .any(|part| part.as_os_str() == ".git" || part == std::path::Component::ParentDir)
        || Path::new(base).join(leaf).as_os_str() != root
    {
        return Err(Refusal::Invalid);
    }
    let projects = catalog(client)?;
    let project = source(&projects, id, path)?;
    let (review, identity) = project::review(base.to_owned())?;
    if review.root != base || identity == project.identity {
        return Err(Refusal::Denied);
    }
    let pinned = project::pin_directory(base, identity)?;
    let parent = File::open(project::descriptor(&pinned)).map_err(|_| Refusal::Denied)?;
    let meta = parent.metadata().map_err(|_| Refusal::Denied)?;
    // SAFETY: geteuid takes no arguments and reads only the effective UID.
    if meta.uid() != unsafe { libc::geteuid() } || meta.mode() & 0o722 != 0o700 {
        return Err(Refusal::Denied);
    }
    let name = CString::new(leaf).map_err(|_| Refusal::Invalid)?;
    match fs::symlink_metadata(Path::new(&project::descriptor(&parent)).join(leaf)) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => (),
        Ok(_) => return Err(Refusal::Conflict),
        Err(_) => return Err(Refusal::Denied),
    }
    let stage = format!(".gentrix-clone-{operation}");
    let staging = Path::new(base).join(&stage);
    if staging.as_os_str().len() >= 4096 {
        return Err(Refusal::Invalid);
    }
    let snapshot = inspect(project)?.ok_or(Refusal::Unsupported)?;
    let branch = snapshot.branch.as_ref().ok_or(Refusal::Unsupported)?;
    let short = branch.strip_prefix("refs/heads/").ok_or(Refusal::Invalid)?;
    if short.is_empty() || short.starts_with('-') || short.chars().any(display_control) {
        return Err(Refusal::Invalid);
    }
    let commit = snapshot.commit.as_ref().ok_or(Refusal::Unsupported)?;
    let request = Request {
        instance: client.instance(),
        operation,
        previous,
        project: id,
        source: project.root.clone(),
        pin: snapshot.pin(project),
        branch: branch.clone(),
        commit: commit.clone(),
        root: root.to_owned(),
        stage: staging.to_str().unwrap().to_owned(),
        parent: identity,
    };
    Ok(Plan {
        request,
        source: project.clone(),
        snapshot,
        parent,
        name,
        stage: CString::new(stage).unwrap(),
    })
}

impl Plan {
    fn publish(&self, client: &mut Client) -> Result<DirectoryIdentity, Refusal> {
        let request = &self.request;
        let path = Path::new(&request.root);
        let base = path.parent().unwrap().to_str().unwrap();
        project::pin_directory(base, request.parent)?;
        let stage =
            Path::new(&project::descriptor(&self.parent)).join(self.stage.to_str().unwrap());
        fs::DirBuilder::new()
            .mode(0o700)
            .create(&stage)
            .map_err(|e| match e.kind() {
                io::ErrorKind::AlreadyExists => Refusal::Conflict,
                _ => Refusal::StorageBlocked,
            })?;
        let handle = beneath(&self.parent, &self.stage)?;
        let meta = handle.metadata().map_err(|_| Refusal::Denied)?;
        if !meta.is_dir() || meta.mode() & 0o777 != 0o700 {
            return Err(Refusal::Denied);
        }
        let (location, identity) = project::review_directory(request.stage.clone(), &handle)?;
        if location.root != request.stage {
            return Err(Refusal::Stale);
        }
        pack::transfer(
            &self.source,
            &self.snapshot,
            &handle,
            Instant::now() + Duration::from_secs(60),
        )?;
        let copy = inspect_directory(&request.stage, identity)?.ok_or(Refusal::Stale)?;
        if !request.matches(&copy) {
            return Err(Refusal::Stale);
        }
        receipts::prepared(request, identity, &copy)?;
        if inspect_directory(&request.stage, identity)?.as_ref() != Some(&copy)
            || inspect(&self.source)?.as_ref() != Some(&self.snapshot)
            || source(&catalog(client)?, request.project, path)? != &self.source
        {
            return Err(Refusal::Stale);
        }
        if tabs::storage(client)
            .map_err(|_| Refusal::Offline)?
            .is_some()
        {
            return Err(Refusal::StorageBlocked);
        }
        project::pin_directory(base, request.parent)?;
        project::pin_directory(&request.stage, identity)?;
        // SAFETY: both names are single terminated components. Both sides of
        // the no-replace rename use the same still-open directory descriptor.
        let fd = self.parent.as_raw_fd();
        if unsafe {
            libc::renameat2(
                fd,
                self.stage.as_ptr(),
                fd,
                self.name.as_ptr(),
                libc::RENAME_NOREPLACE,
            )
        } < 0
        {
            return Err(match io::Error::last_os_error().raw_os_error() {
                Some(libc::EEXIST | libc::ENOTEMPTY) => Refusal::Conflict,
                Some(libc::ENOSYS | libc::EINVAL) => Refusal::Unsupported,
                _ => Refusal::StorageBlocked,
            });
        }
        // After publication an unconfirmed result must remain unknown.
        self.parent.sync_all().map_err(|_| Refusal::Unknown)?;
        project::pin_directory(&request.root, identity).map_err(|_| Refusal::Unknown)?;
        Ok(identity)
    }
}

fn result(client: &mut Client, request: &Request, state: Option<State>) -> Result<Value, Refusal> {
    let mut offer = None;
    let status = match state {
        None => "missing",
        Some(State::Unknown) => "unknown",
        Some(State::Failed) => "failed",
        Some(State::Published(identity)) => {
            if let Ok(Some(copy)) = inspect_directory(&request.root, identity)
                && request.matches(&copy)
                && let Ok((review, current)) = project::review(request.root.clone())
                && review.root == request.root
                && current == identity
            {
                if !catalog(client)?
                    .iter()
                    .any(|p| p.identity == current || p.root == request.root)
                {
                    offer = Some(review);
                }
                "published"
            } else {
                "changed"
            }
        }
    };
    Ok(
        json!({"state":status, "operation":request.operation, "root":request.root, "projectReview":offer}),
    )
}

fn execute(client: &mut Client, args: &[String]) -> Result<Value, Refusal> {
    if !client.supports("project.inspect") {
        return Err(Refusal::Unsupported);
    }
    match args {
        [cmd, operation, root] if cmd == "verify" => {
            receipts::verify(operation, root, Some(client))
        }
        [cmd, id, root] if cmd == "review" => {
            let operation = Client::operation_id().map_err(|_| Refusal::Offline)?;
            let plan = prepare(
                client,
                id.parse().map_err(|_| Refusal::Invalid)?,
                root,
                operation,
                receipts::revision()?,
            )?;
            Ok(json!({"review":plan.request.token()?, "request":plan.request}))
        }
        [cmd, proof] if cmd == "apply" || cmd == "inspect" => {
            let request: Request = project_file::text_request()?;
            if request.instance != client.instance() || request.token()? != *proof {
                return Err(Refusal::Stale);
            }
            let prior = receipts::lookup(&request, proof, false)?;
            if prior.is_some() || cmd == "inspect" {
                return result(client, &request, prior);
            }
            // Another client may have published this exact operation while
            // we were checking the destination. A receipt beats a collision.
            let plan = match prepare(
                client,
                request.project,
                &request.root,
                request.operation,
                request.previous,
            ) {
                Ok(plan) => plan,
                Err(reason) => {
                    return match receipts::lookup(&request, proof, false)? {
                        Some(state) => result(client, &request, Some(state)),
                        None => Err(reason),
                    };
                }
            };
            if plan.request != request {
                return Err(Refusal::Stale);
            }
            if let Some(state) = receipts::lookup(&request, proof, true)? {
                return result(client, &request, Some(state));
            }
            let identity = match plan.publish(client) {
                Ok(identity) => identity,
                Err(Refusal::Unknown) => return Err(Refusal::Unknown),
                Err(reason) => {
                    receipts::finish(&request, proof, State::Failed)?;
                    return Err(reason);
                }
            };
            let state = State::Published(identity);
            receipts::finish(&request, proof, state)?;
            result(client, &request, Some(state))
        }
        _ => Err(Refusal::Invalid),
    }
}

pub(crate) fn offline(args: &[String]) -> io::Result<()> {
    output(match args {
        [cmd] if cmd == "receipts" => receipts::history(),
        [cmd, operation, path] if cmd == "verify" => receipts::verify(operation, path, None),
        _ => Err(Refusal::Invalid),
    })
}

pub(crate) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    output(execute(client, args))
}

fn output(result: Result<Value, Refusal>) -> io::Result<()> {
    match result {
        Ok(report) => print_private(&report),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}
