//! A pinned starting directory or an explicitly selected adopted project.
//! No automatic adoption, project discovery or paths in launch reminders.
use super::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::HashMap, fs, os::unix::fs::MetadataExt};

pub(super) mod preference;

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct Leader {
    task: TaskId,
    target: Target,
    tab: TabId,
    tab_revision: Revision,
    project: Option<ProjectId>,
    pid: u32,
    #[serde(skip_serializing_if = "Option::is_none")]
    foreground: Option<Foreground>,
}

#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct Foreground {
    pid: u32,
    started_ticks: Revision,
}

fn live(client: &mut Client, target: Target) -> io::Result<Status> {
    let status = client.wait(target, 0)?;
    if status.target != target || status.exit.is_some() || status.eof {
        return Err(io::Error::other(
            "Original pane changed or no longer live. Review again or choose a directory.",
        ));
    }
    Ok(status)
}

// Never guess at a pipeline member. Only the controlling terminal's distinct
// foreground group leader, observed in this task's tree and session, qualifies.
fn tool_process(client: &mut Client, status: &Status) -> io::Result<(fs::File, Foreground)> {
    let unavailable = || {
        io::Error::other(
            "No separate foreground group leader with a verified folder. Review again or choose a directory.",
        )
    };
    let group = status
        .foreground
        .filter(|&g| g > 0 && g as u32 != status.pid)
        .filter(|_| client.supports("run.processes"))
        .ok_or_else(unavailable)?;
    let pid = group as u32;
    // Pin the PID object across the keeper's ancestry check and cwd read.
    // A recycled number cannot redirect this descriptor to the next job.
    let handle = fs::File::open(format!("/proc/{pid}")).map_err(|_| unavailable())?;
    let target = status.target;
    let Outcome::Processes(tree) = tabs::checked(client, Action::Processes { target })? else {
        return Err(unavailable());
    };
    if tree.status.target != target
        || tree.status.pid != status.pid
        || tree.status.foreground != Some(group)
        || tree.status.exit.is_some()
        || tree.status.eof
    {
        return Err(unavailable());
    }
    let process = tree
        .processes
        .iter()
        .find(|p| {
            p.pid == pid
                && p.group == group
                && p.session > 0
                && p.session as u32 == status.pid
                && !matches!(p.state.as_str(), "Z" | "X" | "x")
        })
        .ok_or_else(unavailable)?;
    Ok((
        handle,
        Foreground {
            pid,
            started_ticks: process.started_ticks,
        },
    ))
}

fn tool_folder(client: &mut Client, status: &Status) -> io::Result<(Folder, Foreground)> {
    let (handle, tool) = tool_process(client, status)?;
    let mut directory = Folder::resolve(
        client,
        &format!("{}/cwd", gentrix_local::project::descriptor(&handle)),
    )?;
    // The descriptor number is private to this CLI invocation, not an identity.
    directory.source = format!("/proc/{}/cwd", tool.pid);
    Ok((directory, tool))
}

// This is a process observation. Do not follow the path, check a mount,
// consult Git, or turn the sample into a directory review.
fn observed_cwd(path: &str) -> Option<String> {
    let cwd = fs::read_link(path)
        .ok()?
        .into_os_string()
        .into_string()
        .ok()?;
    (cwd.starts_with('/') && !cwd.ends_with(" (deleted)")).then_some(cwd)
}

fn folder_status(client: &mut Client, target: Target) -> io::Result<Option<Status>> {
    match client.request(Action::Wait { target, millis: 0 })? {
        Outcome::Status(s) if s.target == target => Ok(Some(s)),
        Outcome::Refused(Refusal::Offline | Refusal::Busy) => Ok(None),
        Outcome::Refused(reason) => Err(io::Error::other(format!("{reason:?}"))),
        _ => Err(invalid()),
    }
}

fn process_folders(client: &mut Client, target: Target) -> io::Result<(Value, Value)> {
    let unavailable = || json!({"state":"unavailable"});
    let exited = || json!({"state":"exited"});
    let Some(before) = folder_status(client, target)? else {
        return Ok((unavailable(), unavailable()));
    };
    if before.exit.is_some() {
        return Ok((exited(), exited()));
    }
    let pid = before.pid;
    let cwd = observed_cwd(&format!("/proc/{pid}/cwd"));
    let foreground = if before.foreground == Some(pid as i32) {
        json!({"state":"same"})
    } else if !before.eof
        && let Ok((handle, tool)) = tool_process(client, &before)
        && let Some(cwd) = observed_cwd(&format!(
            "{}/cwd",
            gentrix_local::project::descriptor(&handle)
        ))
    {
        json!({"state":"observed", "pid":tool.pid, "startedTicks":tool.started_ticks, "cwd":cwd})
    } else {
        unavailable()
    };
    // The owner records exit before reusing the PID is possible in a
    // subsequent live status. Never expose a path across that boundary.
    let Some(after) = folder_status(client, target)? else {
        return Ok((unavailable(), unavailable()));
    };
    if after.exit.is_some() {
        return Ok((exited(), exited()));
    }
    if after.pid != pid {
        return Err(io::Error::other("Stale original process"));
    }
    let leader = cwd.map_or_else(
        unavailable,
        |cwd| json!({"state":"observed", "pid":pid, "cwd":cwd}),
    );
    let foreground = if after.foreground == before.foreground && !after.eof {
        foreground
    } else {
        unavailable()
    };
    Ok((leader, foreground))
}

#[derive(serde::Serialize)]
pub(super) struct Sample {
    task: TaskId,
    target: Target,
    starting: String,
    leader: Value,
    foreground: Value,
}

impl Sample {
    pub(super) fn matches(&self, query: &str) -> bool {
        self.starting.contains(query)
            || [&self.leader, &self.foreground].iter().any(|process| {
                process["cwd"]
                    .as_str()
                    .is_some_and(|cwd| cwd.contains(query))
            })
    }

    pub(super) fn unavailable(&self) -> bool {
        self.leader["state"] == "unavailable" || self.foreground["state"] == "unavailable"
    }
}

pub(super) fn sample(
    client: &mut Client,
    task: TaskId,
    target: Target,
) -> io::Result<Result<Sample, Refusal>> {
    if target.instance != client.instance() {
        return Ok(Err(Refusal::Stale));
    }
    let starting = match client.request(Action::StartingFolder { task, target })? {
        Outcome::StartingFolder {
            task: found,
            target: original,
            starting,
        } if found == task && original == target && starting.starts_with('/') => starting,
        Outcome::Refused(reason) => return Ok(Err(reason)),
        _ => return Err(invalid()),
    };
    let (leader, foreground) = process_folders(client, target)?;
    Ok(Ok(Sample {
        task,
        target,
        starting,
        leader,
        foreground,
    }))
}

pub(super) fn inspect(client: &mut Client, task: TaskId, target: Target) -> io::Result<()> {
    match sample(client, task, target)? {
        Ok(sample) => print_private(&sample),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}

impl Leader {
    // The other folder is context, not a second approval. Do not read it on
    // dispatch or invalidate the selected folder just because the other moved.
    fn alternative(&self, client: &mut Client) -> io::Result<Option<Value>> {
        let before = live(client, self.target)?;
        if before.pid != self.pid {
            return Ok(None);
        }
        let (pid, folder) = if self.foreground.is_some() {
            (
                self.pid,
                Folder::resolve(client, &format!("/proc/{}/cwd", self.pid))?,
            )
        } else {
            let (folder, tool) = tool_folder(client, &before)?;
            (tool.pid, folder)
        };
        let after = live(client, self.target)?;
        Ok(
            (after.pid == self.pid && after.foreground == before.foreground)
                .then(|| json!({"pid":pid, "cwd":folder.root})),
        )
    }
}

pub(super) struct Folder {
    source: String,
    root: String,
    pub identity: DirectoryIdentity,
    pub placement: Option<Placement>,
    pub budget: Option<MemoryBudget>,
    project: Option<ProjectId>,
    scratch: Option<OperationId>,
    leader: Option<Leader>,
    preference: Option<String>,
}

impl Folder {
    pub fn resolve(client: &Client, path: &str) -> io::Result<Self> {
        if !client.supports("shell.directory") || !client.supports("operation.finish") {
            return Err(io::Error::other(
                "Unsupported: keeper cannot pin the starting folder",
            ));
        }
        let source = std::path::absolute(path)?
            .into_os_string()
            .into_string()
            .map_err(|_| invalid())?;
        let (folder, identity) = gentrix_local::project::review(source).map_err(|reason| {
            io::Error::other(format!(
                "Starting folder unavailable ({reason:?}). No shell requested."
            ))
        })?;
        Ok(Self {
            source: folder.source,
            root: folder.root,
            identity,
            placement: None,
            budget: None,
            project: None,
            scratch: None,
            leader: None,
            preference: None,
        })
    }

    pub fn proposal(
        client: &mut Client,
        layout: &Layout,
        space: SpaceId,
        source: &[String],
    ) -> io::Result<Self> {
        let (budget, source) = managed_options(client, source)?;
        if budget.is_some()
            && let [at @ .., flag, id] = source
            && flag == "--project"
        {
            let id = id.parse().map_err(io::Error::other)?;
            let placement = match at {
                [] => None,
                [pane, side, revision] => {
                    let (placement, project) =
                        reminders::split(layout, space, pane, side, revision)?;
                    if project != Some(id) {
                        return Err(io::Error::other(
                            "Stale: split anchor belongs to a different project",
                        ));
                    }
                    Some(placement)
                }
                _ => return Err(invalid()),
            };
            require_project(client, placement.is_some())?;
            let project = projects::resolve(client, id)?;
            gentrix_local::project::pin(&project).map_err(|_| {
                io::Error::other("Stale: project root is missing or changed. Review again.")
            })?;
            return Ok(Self {
                source: format!("project:{id}"),
                root: project.root,
                identity: project.identity,
                placement,
                budget,
                project: Some(id),
                scratch: None,
                leader: None,
                preference: None,
            });
        }
        let mut directory = Self::placed(client, layout, space, source)?;
        directory.budget = budget;
        Ok(directory)
    }

    fn placed(
        client: &mut Client,
        layout: &Layout,
        space: SpaceId,
        source: &[String],
    ) -> io::Result<Self> {
        let [pane, side, revision, folder @ ..] = source else {
            return Self::from_source(client, layout, space, source);
        };
        if pane.starts_with("--") {
            return Self::from_source(client, layout, space, source);
        }
        if !client.supports("shell.split_directory") || !client.supports("pane.split") {
            return Err(io::Error::other(
                "Unsupported: keeper cannot split in a chosen folder",
            ));
        }
        let (placement, project) = reminders::split(layout, space, pane, side, revision)?;
        if project.is_some() {
            return Err(io::Error::other(
                "Split this tab at its project root, or use New tab in folder.",
            ));
        }
        let mut directory = Self::from_source(client, layout, space, folder)?;
        if directory.scratch.is_some() {
            return Err(invalid());
        }
        if directory
            .leader
            .as_ref()
            .is_some_and(|leader| leader.target != placement.anchor)
        {
            return Err(io::Error::other(
                "Stale: the current directory must come from the split anchor. Review again.",
            ));
        }
        directory.placement = Some(placement);
        Ok(directory)
    }

    fn from_source(
        client: &mut Client,
        layout: &Layout,
        space: SpaceId,
        source: &[String],
    ) -> io::Result<Self> {
        let (task, target, foreground) = match source {
            [flag, revision] if flag == "--preferred" => {
                return preference::resolve(client, revision);
            }
            [flag, path] if flag == "--cwd" && !path.is_empty() => {
                return Self::resolve(client, path);
            }
            [flag, operation, path] if flag == "--scratch" => {
                if !client.supports("shell.scratch") {
                    return Err(io::Error::other(
                        "Unsupported scratch origin. No shell requested.",
                    ));
                }
                let operation = operation.parse().map_err(io::Error::other)?;
                let identity = scratch::identity(operation, path)?;
                let mut folder = Self::resolve(client, path)?;
                folder.scratch = Some(operation);
                if folder.root != *path || folder.identity != identity {
                    return Err(io::Error::other("Scratch folder changed. Nothing started."));
                }
                return Ok(folder);
            }
            [flag, selector_text, pin, value]
                if matches!(flag.as_str(), "--from" | "--foreground") && pin == "--target" =>
            {
                let Selector::Task(task) = selector(selector_text, false)? else {
                    return Err(invalid());
                };
                (
                    task,
                    serde_json::from_str::<Target>(value)?,
                    flag == "--foreground",
                )
            }
            _ => return Err(invalid()),
        };
        let stale = || {
            io::Error::other(
                "Original pane changed or no longer live. Review again or choose a directory.",
            )
        };
        let location = client.resolve(Selector::Task(task))?;
        if location.task != task
            || location.target != target
            || location.space != space
            || location.closed.is_some()
            || location.ended
            || location.parked
        {
            return Err(stale());
        }
        let before = live(client, target)?;
        let pid = before.pid;
        let (mut directory, tool) = if foreground {
            let (folder, tool) = tool_folder(client, &before)?;
            (folder, Some(tool))
        } else {
            (Self::resolve(client, &format!("/proc/{pid}/cwd"))?, None)
        };
        let after = live(client, target)?;
        if after.pid != pid
            || (foreground && after.foreground != before.foreground)
            || tabs::tabs(client)?.0.revision != layout.revision
        {
            return Err(stale());
        }
        directory.leader = Some(Leader {
            task,
            target,
            pid,
            foreground: tool,
            tab: location.tab,
            tab_revision: location.tab_revision,
            project: location.project,
        });
        Ok(directory)
    }

    pub fn allocate(self, mut launch: Launch, space: SpaceId, layout: Revision) -> Allocation {
        launch.cwd.clone_from(&self.root);
        Allocation {
            launch,
            space,
            layout,
            origin: ShellOrigin::Manual,
            placement: self.placement,
            directory: self.project.is_none().then_some(self.identity),
            scratch: self.scratch,
            project: self.project.map(|id| Project {
                id,
                root: self.root,
                identity: self.identity,
            }),
            budget: self.budget,
        }
    }

    pub fn matches(&self, request: &Allocation) -> bool {
        request.directory == Some(self.identity) && request.launch.cwd == self.root
    }

    pub fn apply(&self, launch: &mut Launch) {
        launch.cwd.clone_from(&self.root);
    }

    fn token(
        &self,
        layout: &Layout,
        space: SpaceId,
        program: &str,
        shell: &ShellProbe,
    ) -> io::Result<String> {
        let intent = (
            "gentrix.v2.shell.directory",
            layout.instance,
            space,
            layout.revision,
            program,
            shell,
            &self.source,
            &self.root,
            self.identity,
        );
        let mut hash = Sha256::new();
        serde_json::to_writer(&mut hash, &intent)?;
        if let Some(operation) = self.scratch {
            serde_json::to_writer(&mut hash, &("shell.scratch", operation))?;
        }
        if let Some(revision) = &self.preference {
            serde_json::to_writer(&mut hash, &("starting-folder", revision))?;
        }
        if let Some(leader) = &self.leader {
            serde_json::to_writer(&mut hash, leader)?;
        }
        if let Some(placement) = self.placement {
            serde_json::to_writer(&mut hash, &placement)?;
        }
        if let Some(budget) = self.budget {
            serde_json::to_writer(&mut hash, &("shell.managed", budget))?;
        }
        Ok(format!("{:x}", hash.finalize()))
    }

    pub fn verify(
        &self,
        layout: &Layout,
        space: SpaceId,
        program: &str,
        token: &str,
    ) -> io::Result<ShellProbe> {
        let probe = shell_probe(Some(program));
        if probe.file.is_none() || self.token(layout, space, program, &probe)? != token {
            return Err(io::Error::other(
                "Starting folder, program or desk changed. Review again.",
            ));
        }
        Ok(probe)
    }

    pub fn offer(
        &self,
        client: &mut Client,
        layout: &Layout,
        space: SpaceId,
        writable: bool,
    ) -> io::Result<Value> {
        let program = shell().ok();
        let probe = shell_probe(program.as_deref());
        let mut matches = Vec::new();
        let mut unknown = 0;
        if !layout.tabs.is_empty() {
            // Inspect only the leader's directory identity, not argv, directory
            // names or descendants. The keeper records exit before PID reuse;
            // bracket the observations so a reused PID can never be a match.
            let (before, _) = client.inventory()?;
            let observations: HashMap<_, _> = before
                .iter()
                .filter(|s| s.exit.is_none())
                .map(|s| {
                    let same = fs::metadata(format!("/proc/{}/cwd", s.pid)).ok().map(|m| {
                        m.dev() == self.identity.device.0 && m.ino() == self.identity.inode.0
                    });
                    (s.target.pane, (s.target, s.pid, same))
                })
                .collect();
            let (after, unavailable) = client.inventory()?;
            unknown += unavailable.len();
            for status in after {
                if status.exit.is_some() {
                    continue;
                }
                match observations.get(&status.target.pane) {
                    Some(&(target, pid, Some(same)))
                        if target == status.target && pid == status.pid =>
                    {
                        if same {
                            matches.push(target);
                        }
                    }
                    _ => unknown += 1,
                }
            }
        }
        let review = program
            .as_deref()
            .filter(|_| writable && probe.file.is_some() && config::check_host(false).is_ok())
            .map(|path| self.token(layout, space, path, &probe))
            .transpose()?;
        Ok(json!({
            "source":self.source, "cwd":self.root, "program":program, "shell":probe.info(),
            "matches":matches, "unknown":unknown, "review":review,
        }))
    }
}

// A local drop offers three independent actions. Never call the startup
// allocator: even an empty desk must first ask which action the user wants.
pub(super) fn choices(client: &mut Client, path: &str, space: &str) -> io::Result<()> {
    let space: SpaceId = space.parse().map_err(io::Error::other)?;
    if path.is_empty() {
        return Err(invalid());
    }
    if tabs::storage(client)?.is_some() {
        return Err(io::Error::other("StorageBlocked"));
    }
    let (layout, _) = tabs::tabs(client)?;
    let name = spaces::names(&layout)
        .find(|(id, _)| *id == space)
        .ok_or_else(|| io::Error::other("Stale"))?
        .1;
    let folder = Folder::resolve(client, path)?;
    let directory = folder.offer(client, &layout, space, true)?;
    let action = Action::ReviewProject {
        path: folder.source.clone(),
    };
    let Outcome::ProjectReview(review) = tabs::checked(client, action)? else {
        return Err(invalid());
    };
    let (mut local, identity) = gentrix_local::project::review(folder.source)
        .map_err(|reason| io::Error::other(format!("{reason:?}")))?;
    local.existing = review.existing;
    if identity != folder.identity
        || local != *review
        || tabs::tabs(client)?.0.revision != layout.revision
    {
        return Err(io::Error::other(
            "Stale: folder or placement changed. Review again.",
        ));
    }
    print_private(
        &json!({"directory":directory, "projectReview":review, "instance":layout.instance,
        "layout":layout.revision, "space":space, "spaceName":name}),
    )
}

pub(super) fn managed_options<'a>(
    client: &Client,
    options: &'a [String],
) -> io::Result<(Option<MemoryBudget>, &'a [String])> {
    match options {
        [flag, high, max, swap, rest @ ..] if flag == "--managed" => {
            require_managed(client)?;
            Ok((Some(gentrix_local::scope::budget(high, max, swap)?), rest))
        }
        _ => Ok((None, options)),
    }
}

pub(super) fn require_project(client: &Client, split: bool) -> io::Result<()> {
    if client.supports("shell.managed_project")
        && client.supports("operation.finish")
        && client.supports("project.open")
        && (!split
            || client.supports("shell.managed_project_split") && client.supports("pane.split"))
    {
        Ok(())
    } else {
        Err(io::Error::other(
            "Unsupported: capped project shell. No uncapped fallback.",
        ))
    }
}

pub(super) fn require_managed(client: &Client) -> io::Result<()> {
    if client.supports("shell.managed") && client.supports("run.managed") {
        Ok(())
    } else {
        Err(io::Error::other(
            "Unsupported: reviewed managed shell. No uncapped fallback.",
        ))
    }
}

pub(super) fn review(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [id, source @ ..] = args else {
        return Err(invalid());
    };
    let space: SpaceId = id.parse().map_err(io::Error::other)?;
    config::check_host(false)?;
    if tabs::storage(client)?.is_some() {
        return Err(io::Error::other(
            "Storage unavailable. Repair it before requesting a new shell.",
        ));
    }
    let (layout, _) = tabs::tabs(client)?;
    let name = spaces::names(&layout)
        .find(|(s, _)| *s == space)
        .ok_or_else(|| io::Error::other("Unknown destination space"))?
        .1;
    let directory = Folder::proposal(client, &layout, space, source)?;
    let program = shell().ok();
    let probe = shell_probe(program.as_deref());
    let review = program
        .as_deref()
        .filter(|_| probe.file.is_some())
        .map(|path| directory.token(&layout, space, path, &probe))
        .transpose()?;
    let mut preview = json!({
        "instance":layout.instance, "layout":layout.revision, "space":space, "spaceName":name,
        "cwd":directory.root, "program":program, "shell":probe.info(), "leader":directory.leader, "review":review,
    });
    if let Some(operation) = directory.scratch {
        preview["scratch"] = json!(operation);
    }
    if let Some(revision) = &directory.preference {
        preview["preference"] = json!(revision);
    }
    if let Some(leader) = &directory.leader {
        preview["otherProcess"] = leader.alternative(client).ok().flatten().into();
    }
    if let Some(placement) = directory.placement {
        preview["placement"] = json!(placement);
    }
    if let Some(budget) = directory.budget {
        preview["budget"] = json!(budget);
    }
    if let Some(project) = directory.project {
        preview["project"] = json!(project);
    }
    print_private(&preview)
}
