use super::*;

fn proof(request: &ScratchPromotion) -> Result<String, Refusal> {
    hash(("gentrix.v1.scratch.promote", request))
}

fn inspect(client: &mut Client, action: Action) -> Result<Outcome, Refusal> {
    match client.request(action).map_err(|_| Refusal::Offline)? {
        Outcome::Refused(reason) => Err(reason),
        outcome => Ok(outcome),
    }
}

fn project_review(
    client: &mut Client,
    folder: &ScratchFolder,
) -> Result<(ProjectReview, Option<Project>), Refusal> {
    let (mut local, identity) = project::review(folder.starting.clone())?;
    if local.root != folder.starting || identity != folder.directory {
        return Err(Refusal::Stale);
    }
    let action = Action::ReviewProject {
        path: folder.starting.clone(),
    };
    let Outcome::ProjectReview(review) = inspect(client, action)? else {
        return Err(Refusal::Invalid);
    };
    local.existing = review.existing;
    if local != *review {
        return Err(Refusal::Stale);
    }
    let Some(id) = review.existing else {
        return Ok((local, None));
    };
    // Ordinary adoption detects collisions on either path or identity. A
    // binding needs both to match the original run, under the reviewed ID.
    let Outcome::Projects(catalog) = inspect(client, Action::Projects {})? else {
        return Err(Refusal::Invalid);
    };
    let saved = catalog
        .into_iter()
        .find(|p| p.id == id && p.root == folder.starting && p.identity == identity)
        .ok_or(Refusal::Stale)?;
    project::pin(&saved)?;
    Ok((local, Some(saved)))
}

fn review(client: &mut Client, task: TaskId, target: Target) -> Result<Value, Refusal> {
    let folder = origin(client, task, target)?.ok_or(Refusal::Missing)?;
    let Outcome::Tabs { layout, .. } = inspect(client, Action::Tabs {})? else {
        return Err(Refusal::Invalid);
    };
    gentrix_core::layout::validate(&layout)?;
    let tab = layout
        .tabs
        .iter()
        .find(|tab| tab.targets().any(|member| member == target))
        .ok_or(Refusal::Stale)?;
    if layout.instance != target.instance || tab.hold.is_some() || tab.end.is_some() {
        return Err(Refusal::Stale);
    }
    let bindings: std::collections::HashMap<_, _> =
        layout.tasks.iter().map(|b| (b.run, b)).collect();
    let mut members = Vec::with_capacity(tab.splits.len() + 1);
    for member in tab.targets() {
        let binding = bindings.get(&member.run).ok_or(Refusal::Stale)?;
        if binding.project.is_some() || (member == target && binding.task != task) {
            return Err(Refusal::Stale);
        }
        members.push(json!({"task":binding.task,"target":member}));
    }
    let space = tab.space.unwrap_or(layout.space);
    let (project_review, saved) = project_review(client, &folder)?;
    let operation = Client::operation_id().map_err(|_| Refusal::Offline)?;
    let (request, review) = match saved {
        Some(saved) => {
            let request = ScratchPromotion {
                operation,
                origin: folder.operation,
                task,
                target,
                space,
                tab: tab.id,
                expected: tab.revision,
                project: saved.id,
                pin: project::fingerprint(&saved),
            };
            let action = Action::PromoteScratch {
                request: Box::new(request),
                check: true,
            };
            match inspect(client, action)? {
                Outcome::Unreserved {
                    operation: found,
                    instance,
                } if found == operation && instance == target.instance => {}
                _ => return Err(Refusal::Invalid),
            }
            (Some(request), Some(proof(&request)?))
        }
        None => (None, None),
    };
    Ok(json!({
        "task":task, "target":target, "space":space, "tab":tab.id,
        "expected":tab.revision, "origin":folder.operation, "root":folder.starting,
        "members":members, "operation":operation, "projectReview":project_review,
        "request":request, "review":review,
    }))
}

fn promote(client: &mut Client, token: &str) -> Result<Value, Refusal> {
    let request: ScratchPromotion = project_file::request()?;
    if request.target.instance != client.instance() || proof(&request)? != token {
        return Err(Refusal::Stale);
    }
    let revision = request
        .expected
        .0
        .checked_add(1)
        .ok_or(Refusal::Exhausted)?;
    // Leave replay to the node: a published operation has already changed
    // the tab, so checking its original preconditions here would hide it.
    let action = Action::PromoteScratch {
        request: Box::new(request),
        check: false,
    };
    match client.request(action).map_err(|_| Refusal::Unknown)? {
        Outcome::PromotedScratch(receipt)
            if receipt.request == request && receipt.revision == Revision(revision) =>
        {
            Ok(json!({"promoted_scratch":receipt}))
        }
        Outcome::Refused(reason) => Err(reason),
        _ => Err(Refusal::Unknown),
    }
}

pub(super) fn execute(client: &mut Client, args: &[String]) -> Result<Value, Refusal> {
    if !client.supports("project.promote") || !client.supports("run.scratch") {
        return Err(Refusal::Unsupported);
    }
    match args {
        [cmd, value, flag, exact] if cmd == "promote-review" && flag == "--target" => {
            let Selector::Task(task) = selector(value, false).map_err(|_| Refusal::Invalid)? else {
                return Err(Refusal::Invalid);
            };
            let target = serde_json::from_str(exact).map_err(|_| Refusal::Invalid)?;
            review(client, task, target)
        }
        [cmd, token] if cmd == "promote" => promote(client, token),
        _ => Err(Refusal::Invalid),
    }
}
