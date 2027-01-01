//! Device-local workspace matches. These are neither portable preferences nor
//! approvals to run a program. Never derive a machine from a name or a path.
use super::*;
use serde::Deserialize;
use serde_json::json;
use std::collections::BTreeMap;

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Binding {
    project: ProjectId,
    scope: String,
}

#[derive(Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Book {
    revision: Option<OperationId>,
    v1: BTreeMap<String, Binding>,
}

impl Book {
    fn open() -> io::Result<(private::Record, Self)> {
        let record = private::ROUTES.open()?;
        let book: Self = record.read()?.unwrap_or_default();
        if book.v1.len() > model::routes::MAX_ROUTES
            || (!book.v1.is_empty() && book.revision.is_none())
            || book.v1.iter().any(|(id, b)| {
                !model::routes::id(id)
                    || b.scope.len() != 64
                    || !b.scope.bytes().all(|c| c.is_ascii_hexdigit())
            })
        {
            return Err(error("Invalid private route bindings"));
        }
        Ok((record, book))
    }

    fn publish(mut self, record: &private::Record, id: &str) -> io::Result<()> {
        self.revision = Some(Client::operation_id()?);
        record.publish(&self)?;
        println!(
            "{}",
            json!({"id":id, "revision":self.revision, "project":self.v1.get(id).map(|b| b.project)})
        );
        Ok(())
    }
}

// Removing a local association must remain possible with a broken profile,
// missing checkout or unavailable keeper. Keep a revision across empty books.
pub(crate) fn local(args: &[String]) -> io::Result<()> {
    let (record, mut book) = Book::open()?;
    match args {
        [cmd] if cmd == "saved" => {
            let bindings: BTreeMap<_, _> =
                book.v1.iter().map(|(key, b)| (key, b.project)).collect();
            println!("{}", json!({"revision":book.revision,"bindings":bindings}));
            Ok(())
        }
        [cmd, id, revision] if cmd == "forget" => {
            if book.revision != Some(revision.parse().map_err(error)?)
                || book.v1.remove(id).is_none()
            {
                return Err(error(
                    "Binding changed or missing; inspect saved routes again",
                ));
            }
            book.publish(&record, id)
        }
        _ => Err(invalid()),
    }
}

// Keep the portable part of a match identical in offline plans and live
// binding checks. The order is part of the stored v1 scope.
fn material<'a>(intent: &'a Value, route: &'a Value) -> [(&'static str, &'a Value); 6] {
    let layout = route["layout"].as_str().unwrap();
    [
        ("place", &route["place"]),
        ("workspace", &route["workspace"]),
        ("entry", &route["entry"]),
        ("layout", &route["layout"]),
        ("layoutDefinition", &intent["layout"][layout]),
        ("environment", &intent["workspace"]["environment"]),
    ]
}

fn scope(path: &Path, intent: &Value, route: &Value, project: &Project) -> io::Result<String> {
    let [place, workspace, entry, layout, tree, environment] =
        material(intent, route).map(|(_, v)| v);
    digest(&(
        "gentrix.route.workspace.v1",
        path,
        &route["id"],
        place,
        workspace,
        entry,
        layout,
        tree,
        environment,
        project,
    ))
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct RouteChange<'a> {
    id: &'a str,
    before: Option<usize>,
    after: Option<usize>,
    match_scope: &'static str,
    fields: Vec<&'static str>,
}

// Positions are one-based, not identities. Match by ID even when labels
// coincide. No project lookup, saved binding or path belongs in this plan.
pub(super) fn changes<'a>(prior: &'a Value, next: &'a Value) -> Vec<RouteChange<'a>> {
    fn rows(intent: &Value) -> &[Value] {
        intent["route"].as_array().map_or(&[], Vec::as_slice)
    }
    let mut old: BTreeMap<_, _> = rows(prior)
        .iter()
        .enumerate()
        .map(|(i, r)| (r["id"].as_str().unwrap(), (i + 1, r)))
        .collect();
    let mut changes = Vec::new();
    for (i, route) in rows(next).iter().enumerate() {
        let id = route["id"].as_str().unwrap();
        let mut change = RouteChange {
            id,
            before: None,
            after: Some(i + 1),
            match_scope: "added",
            fields: Vec::new(),
        };
        if let Some((position, previous)) = old.remove(id) {
            change.before = Some(position);
            let before = material(prior, previous);
            for ((name, a), (_, b)) in before.into_iter().zip(material(next, route)) {
                if a != b {
                    change.fields.push(name);
                }
            }
            change.match_scope = if change.fields.is_empty() {
                "unchanged"
            } else {
                "changed"
            };
            for name in ["label", "tags"] {
                if previous.get(name) != route.get(name) {
                    change.fields.push(name);
                }
            }
            if change.before == change.after && change.fields.is_empty() {
                continue;
            }
        }
        changes.push(change);
    }
    for (id, (position, _)) in old {
        changes.push(RouteChange {
            id,
            before: Some(position),
            after: None,
            match_scope: "removed",
            fields: Vec::new(),
        });
    }
    changes
}

fn unbound(route: &Value) -> &'static str {
    if route["place"] == "local" {
        "unbound"
    } else {
        "unsupported place"
    }
}

// Two identical workspace labels do not make a remote slot local. Use the
// portable schema and an empty binding set, never the device's route book.
pub(crate) fn example() -> io::Result<Value> {
    let profile = resolve(
        r#"schema = 1
[layout.checks]
axis = "columns"
weights = [50, 50]
panes = ["terminal", "changes"]
[[route]]
id = "desk"
label = "Checks"
place = "local"
workspace = "release"
entry = "terminal"
layout = "checks"
[[route]]
id = "runner"
label = "Checks"
place = "lab"
workspace = "release"
entry = "terminal"
layout = "checks"
"#,
    )?;
    let rows: Vec<_> = profile.intent["route"]
        .as_array()
        .unwrap()
        .iter()
        .map(|route| json!({"route":route,"state":unbound(route),"project":null}))
        .collect();
    Ok(json!({"routes": rows}))
}

pub(crate) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    let instance = client.instance();
    let projects = projects::catalog(client)?;
    let file = Source::load(&store::default_path()?)?;
    let intent = resolve(file.current.as_deref().unwrap_or(MINIMAL))?.intent;
    let routes = intent["route"].as_array().map_or(&[][..], Vec::as_slice);
    if args.is_empty() || matches!(args, [mode] if mode == "report" || mode == "details") {
        let (_, book) = Book::open()?;
        let catalog: BTreeMap<_, _> = projects.iter().map(|p| (p.id, p)).collect();
        let mut states = BTreeMap::new();
        let mut rows = Vec::with_capacity(routes.len());
        for route in routes {
            let id = route["id"].as_str().unwrap();
            let prior = book.v1.get(id);
            let state = match prior {
                None => unbound(route),
                Some(_) if route["place"] != "local" => "unsupported place",
                Some(binding) => match catalog.get(&binding.project) {
                    None => "missing project",
                    Some(p) if binding.scope != scope(&file.path, &intent, route, p)? => {
                        "review required"
                    }
                    Some(p) => *states
                        .entry(p.id)
                        .or_insert_with(|| gentrix_local::project::state(p)),
                },
            };
            rows.push(json!({"route":route,"state":state,"project":prior.map(|b|b.project)}));
        }
        if !args.is_empty() {
            let report = setup::Setup::observe(&intent, &rows)?;
            if args[0] == "report" {
                println!("{}", serde_json::to_string(&report)?);
            } else {
                let projects: Vec<_> = projects
                    .iter()
                    .map(|p| json!({"id":p.id,"root":p.root}))
                    .collect();
                let mut saved: BTreeMap<_, _> = book
                    .v1
                    .iter()
                    .map(|(id, b)| (id.as_str(), b.project))
                    .collect();
                for route in routes {
                    saved.remove(route["id"].as_str().unwrap());
                }
                println!(
                    "{}",
                    json!({"instance":instance,"revision":book.revision,"report":report,
                    "routes":rows,"projects":projects,"removed":saved})
                );
            }
        } else {
            println!(
                "{}",
                json!({"instance":instance,"revision":book.revision,"fingerprint":digest(&intent)?,
                "environment":intent["workspace"]["environment"],"routes":rows})
            );
        }
        return Ok(());
    }
    let (id, project, confirmation) = match args {
        [cmd, id, project] if cmd == "review" => (id, project, None),
        [cmd, id, project, proof] if cmd == "bind" => (id, project, Some(proof)),
        _ => return Err(invalid()),
    };
    let route = routes
        .iter()
        .find(|r| r["id"] == *id)
        .ok_or_else(|| error("Missing route ID"))?;
    if route["place"] != "local" {
        return Err(error("Not a local route; no machine substitution"));
    }
    let project: ProjectId = project.parse().map_err(error)?;
    let root = projects
        .iter()
        .find(|p| p.id == project)
        .ok_or_else(|| error("Missing project ID"))?;
    let scope = scope(&file.path, &intent, route, root)?;
    // Do not block private reminder writes on a filesystem probe or IPC.
    if gentrix_local::project::state(root) != "available" {
        return Err(error(
            "Project directory unavailable or changed; no binding saved",
        ));
    }
    let fingerprint = digest(&intent)?;
    let (record, mut book) = Book::open()?;
    if book.v1.len() == model::routes::MAX_ROUTES && !book.v1.contains_key(id) {
        return Err(error(
            "Private route limit reached. Review saved routes before binding another.",
        ));
    }
    let review = digest(&(
        "gentrix.route.review.v1",
        instance,
        &scope,
        &fingerprint,
        book.revision,
    ))?;
    if let Some(proof) = confirmation {
        if proof != &review {
            return Err(error(
                "Stale route review. Inspect this profile and project again",
            ));
        }
        book.v1.insert(id.clone(), Binding { project, scope });
        book.publish(&record, id)
    } else {
        println!(
            "{}",
            json!({"instance":instance, "fingerprint":fingerprint, "review":review, "route":route,
            "environment":intent["workspace"]["environment"], "previous":book.v1.get(id).map(|b| b.project),
            "project":project, "root":root.root, "effect":"Workspace match only. No layout, tool, isolation or execution approved."})
        );
        Ok(())
    }
}
