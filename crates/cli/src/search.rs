use super::*;
use serde::Serialize;
use std::collections::HashMap;
use std::io::Write;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Destination<'a> {
    task: TaskId,
    purpose: Option<&'a str>,
    space: SpaceId,
    space_name: &'a str,
    tab: TabId,
    target: Target,
    project: Option<ProjectId>,
    root: Option<&'a str>,
    parked: bool,
    ended: bool,
}

impl Destination<'_> {
    fn matches(&self, query: &str) -> bool {
        query.is_empty()
            || "local".contains(query)
            || self
                .purpose
                .is_some_and(|s| s.to_lowercase().contains(query))
            || self.space_name.to_lowercase().contains(query)
            || self.root.is_some_and(|s| s.to_lowercase().contains(query))
            || format!("task:{}", self.task).contains(query)
            || self.target.pane.to_string().contains(query)
            || self.target.run.to_string().contains(query)
            || self.tab.to_string().contains(query)
            || self.space.to_string().contains(query)
            || self
                .project
                .is_some_and(|id| id.to_string().contains(query))
    }
}

#[derive(Serialize)]
struct Search<'a> {
    layout: &'a Layout,
    results: Vec<Destination<'a>>,
}

fn print(data: &impl Serialize) -> io::Result<()> {
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, data)?;
    writeln!(out)
}

pub fn list(client: &mut Client, query: &str) -> io::Result<()> {
    let Outcome::Destinations { layout, purposes } =
        tabs::checked(client, Action::Destinations {})?
    else {
        return Err(invalid());
    };
    let query = query.trim().to_lowercase();
    let purposes: HashMap<_, _> = purposes.into_iter().collect();
    let bindings: HashMap<_, _> = layout.tasks.iter().map(|b| (b.run, b)).collect();
    // A catalog outage can hide root names, but not live task identities.
    let projects = if layout.tasks.iter().any(|b| b.project.is_some()) {
        match client.request(Action::Projects {})? {
            Outcome::Projects(p) => p,
            Outcome::Refused(Refusal::StorageBlocked | Refusal::Busy | Refusal::Unknown) => vec![],
            _ => return Err(invalid()),
        }
    } else {
        vec![]
    };
    let mut results = Vec::new();
    for tab in &layout.tabs {
        let space_name = match tab.space {
            None => "Home",
            Some(id) => {
                &layout
                    .spaces
                    .iter()
                    .find(|s| s.id == id)
                    .ok_or_else(invalid)?
                    .name
            }
        };
        for target in tab.targets() {
            let binding = bindings.get(&target.run).ok_or_else(invalid)?;
            let candidate = Destination {
                task: binding.task,
                purpose: purposes.get(&binding.task).map(String::as_str),
                space: tab.space.unwrap_or(layout.space),
                space_name,
                tab: tab.id,
                target,
                project: binding.project,
                root: binding
                    .project
                    .and_then(|id| projects.iter().find(|p| p.id == id))
                    .map(|p| p.root.as_str()),
                parked: tab.hold.is_some(),
                ended: tab.end.is_some(),
            };
            if candidate.matches(&query) {
                results.push(candidate);
            }
        }
    }
    print(&Search {
        layout: &layout,
        results,
    })
}

pub fn evidence(client: &mut Client, value: &str) -> io::Result<()> {
    let Selector::Task(task) = selector(value, false)? else {
        return Err(invalid());
    };
    let location = client.resolve(Selector::Task(task))?;
    let cut = client
        .snapshot(location.target, None)?
        .ok_or_else(invalid)?;
    #[derive(Serialize)]
    struct Evidence {
        task: TaskId,
        target: Target,
        frame: Revision,
        finished: bool,
        text: String,
    }
    print(&Evidence {
        task,
        target: location.target,
        frame: cut.frame,
        finished: cut.finished,
        text: cut.text,
    })
}
