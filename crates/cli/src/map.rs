//! Session Map is a portable tree, not a command source. A local entry can
//! point to one presentation on this device. No presenter is a launch plan.
mod tree;

use super::*;
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{
    collections::{BTreeMap, HashSet},
    fs::OpenOptions,
    io::Read,
    os::unix::fs::OpenOptionsExt,
};
use tree::{Entry, Kind, Tree};

const MAX_BYTES: u64 = 4 << 20;

#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
enum Binding {
    Terminal {
        task: TaskId,
        target: Target,
        space: SpaceId,
        project: Option<ProjectId>,
    },
    Gents {
        space: SpaceId,
        scope: Box<GentsScope>,
    },
    Request {
        space: SpaceId,
        entry: Box<GentsMessageKey>,
    },
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    revision: Option<OperationId>,
    v1: Tree,
    bindings: BTreeMap<String, Binding>,
}

fn changed() -> io::Error {
    io::Error::other("Session map changed. Read it again before continuing.")
}

impl Book {
    fn open() -> io::Result<(private::Record, Self)> {
        let file = private::MAP.open()?;
        let book = match file.read::<Self>()? {
            None => Self {
                revision: None,
                v1: Tree {
                    version: 1,
                    entries: Vec::new(),
                },
                bindings: BTreeMap::new(),
            },
            Some(book) => {
                book.v1.validate()?;
                let locals: HashSet<_> = book
                    .v1
                    .entries
                    .iter()
                    .filter(|e| e.kind == Kind::Local)
                    .map(|e| &e.id)
                    .collect();
                if book.revision.is_none() || book.bindings.keys().any(|id| !locals.contains(id)) {
                    return Err(io::Error::other(
                        "Invalid saved session map. No changes made.",
                    ));
                }
                book
            }
        };
        Ok((file, book))
    }

    fn entry(&self, id: &str, expected: &str) -> io::Result<&Entry> {
        if self.revision != Some(expected.parse().map_err(|_| changed())?) {
            return Err(changed());
        }
        self.v1
            .entries
            .iter()
            .find(|e| e.id == id)
            .ok_or_else(changed)
    }

    fn publish(&mut self, file: &private::Record) -> io::Result<()> {
        self.revision = Some(Client::operation_id()?);
        file.publish(self)
    }
}

fn digest(data: &impl Serialize) -> io::Result<String> {
    let mut hash = Sha256::new();
    serde_json::to_writer(&mut hash, data)?;
    Ok(format!("{:x}", hash.finalize()))
}

fn print(data: &impl Serialize) -> io::Result<()> {
    serde_json::to_writer(io::stdout().lock(), data)?;
    println!();
    Ok(())
}

pub(super) fn example() -> io::Result<serde_json::Value> {
    let tree: Tree = serde_json::from_str(
        r#"{"version":1,"entries":[
        {"id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","kind":"local","name":"Notes"},
        {"id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","kind":"bay","name":"Checks","bay_id":"review"}
    ]}"#,
    )?;
    tree.validate()?;
    Ok(serde_json::to_value(tree)?)
}

fn import(path: &str, proof: Option<&str>) -> io::Result<()> {
    let path = std::path::absolute(path)?;
    let source = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(&path)?;
    let stat = source.metadata()?;
    if !stat.is_file() || stat.len() > MAX_BYTES {
        return Err(io::Error::other(
            "Choose a regular Session Map v1 file up to 4 MiB.",
        ));
    }
    let mut bytes = Vec::with_capacity(stat.len() as usize);
    source.take(MAX_BYTES + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err(io::Error::other("Map exceeds 4 MiB"));
    }
    if bytes.iter().find(|b| !b.is_ascii_whitespace()) != Some(&b'{') {
        return Err(io::Error::other("Expected a Session Map v1 object."));
    }
    let candidate: Tree = serde_json::from_slice(&bytes)
        .map_err(|_| io::Error::other("Expected Session Map v1 JSON with portable fields only."))?;
    candidate.validate()?;
    let (file, mut book) = Book::open()?;
    let review = digest(&(
        "gentrix.map.merge.v1",
        file.identity()?,
        &path,
        &book,
        &candidate,
    ))?;
    if proof.is_some_and(|token| token != review) {
        return Err(changed());
    }
    let base = book.v1.entries.len();
    let order = book.v1.merge(candidate)?;
    if serde_json::to_vec(&book.v1)?.len() as u64 > MAX_BYTES {
        return Err(io::Error::other("Combined map exceeds 4 MiB."));
    }
    if proof.is_some() && base < book.v1.entries.len() {
        book.publish(&file)?;
    }
    drop(file);
    let added: Vec<_> = book.v1.entries[base..].iter().map(|e| &e.id).collect();
    if proof.is_some() {
        return print(&json!({"revision":book.revision, "added":added}));
    }
    // The candidate may contain unchanged rows in a different order.
    #[derive(Serialize)]
    struct Preview<'a> {
        review: String,
        entries: Vec<&'a Entry>,
        added: Vec<&'a String>,
    }
    let entries = order.iter().map(|&i| &book.v1.entries[i]).collect();
    print(&Preview {
        review,
        entries,
        added,
    })
}

fn local(args: &[String]) -> io::Result<()> {
    let (file, mut book) = Book::open()?;
    match args {
        [verb] if verb == "list" => {
            drop(file);
            #[derive(Serialize)]
            struct Summary<'a> {
                entries: &'a [Entry],
                revision: Option<OperationId>,
                bindings: BTreeMap<&'a str, &'static str>,
            }
            let bindings = book
                .bindings
                .iter()
                .map(|(id, b)| {
                    (
                        id.as_str(),
                        match b {
                            Binding::Terminal { .. } => "terminal",
                            Binding::Gents { .. } => "gents",
                            Binding::Request { .. } => "request",
                        },
                    )
                })
                .collect();
            print(&Summary {
                entries: &book.v1.entries,
                revision: book.revision,
                bindings,
            })
        }
        [verb, id, rev] if verb == "inspect" => {
            drop(file);
            print(
                &json!({"entry":book.entry(id,rev)?, "revision":book.revision,"binding":book.bindings.get(id)}),
            )
        }
        [verb, id, rev] if verb == "forget" => {
            book.entry(id, rev)?;
            book.bindings.remove(id).ok_or_else(changed)?;
            book.publish(&file)?;
            drop(file);
            print(&json!({"revision":book.revision}))
        }
        _ => Err(invalid()),
    }
}

fn locate(client: &mut Client, task: TaskId, target: Target) -> io::Result<Location> {
    let location = client.resolve(Selector::Task(task))?;
    if location.task != task
        || location.target != target
        || location.ended
        || location.parked
        || location.closed.is_some()
        || !client
            .inventory()?
            .0
            .iter()
            .any(|s| s.target == target && s.exit.is_none() && !s.eof)
    {
        return Err(io::Error::other(
            "Original terminal unavailable. Check Activity or review a new binding.",
        ));
    }
    if let Some(id) = location.project {
        let projects = projects::catalog(client)?;
        let project = projects.iter().find(|p| p.id == id).ok_or_else(changed)?;
        gentrix_local::project::pin(project).map_err(|_| {
            io::Error::other("Project directory missing or replaced. No focus change.")
        })?;
    }
    Ok(location)
}

fn workspace(client: &mut Client, space: SpaceId) -> io::Result<()> {
    let (layout, _) = tabs::tabs(client)?;
    if !spaces::names(&layout).any(|(id, _)| id == space) {
        return Err(io::Error::other(
            "Original workspace unavailable. Review a new binding.",
        ));
    }
    Ok(())
}

fn native(client: &mut Client, space: SpaceId, scope: &GentsScope) -> io::Result<Box<GentsView>> {
    workspace(client, space)?;
    match client.request(Action::GentsShow(Box::new(scope.clone())))? {
        Outcome::Gents(view)
            if view.exact && view.sessions.len() == 1 && view.sessions[0].scope == *scope =>
        {
            workspace(client, space)?;
            Ok(view)
        }
        Outcome::GentsUnavailable(issue) => Err(io::Error::other(format!(
            "Gents: {issue:?}. Verify the original session or rebind."
        ))),
        _ => Err(io::Error::other("Could not verify this exact Gents scope.")),
    }
}

fn physical(
    client: &mut Client,
    space: SpaceId,
    key: &GentsMessageKey,
) -> io::Result<Box<GentsProgress>> {
    if key.document_id.as_ref().is_none_or(String::is_empty) {
        return Err(invalid());
    }
    if !client.supports("gents.request_check") {
        return Err(io::Error::other(
            "This host cannot verify physical Gents bookmarks. No session substituted.",
        ));
    }
    workspace(client, space)?;
    match client.request(Action::GentsRequestCheck(Box::new(key.clone())))? {
        Outcome::GentsRequestStatus { entry, status } if *entry == *key => {
            workspace(client, space)?;
            Ok(status)
        }
        Outcome::GentsUnavailable(issue) => Err(io::Error::other(format!(
            "Gents: {issue:?}. Verify the original request or rebind."
        ))),
        _ => Err(io::Error::other(
            "Could not verify this exact Gents request.",
        )),
    }
}

fn presenter<T: serde::de::DeserializeOwned>(value: &str) -> io::Result<T> {
    if value == "--stdin" {
        gents::input(gents::KEY_LIMIT)
    } else {
        decode(value.as_bytes()).map_err(|_| invalid())
    }
}

fn live(client: &mut Client, args: &[String]) -> io::Result<()> {
    let [verb, id, rev, rest @ ..] = args else {
        return Err(invalid());
    };
    // Never hold the shared private directory lock across IPC, a project
    // lookup or a Gents query. Fence their results again before publication.
    let original = {
        let (_file, mut book) = Book::open()?;
        if book.entry(id, rev)?.kind != Kind::Local {
            return Err(io::Error::other(
                "Only a local entry can have a local presenter.",
            ));
        }
        book.bindings.remove(id)
    };
    if verb == "resolve" && rest.is_empty() {
        let result = match &original {
            None => {
                return Err(io::Error::other(
                    "No presenter. Review a local binding first.",
                ));
            }
            Some(Binding::Terminal {
                task,
                target,
                space,
                project,
            }) => {
                let l = locate(client, *task, *target)?;
                if l.space != *space || l.project != *project {
                    return Err(io::Error::other("Workspace changed. Review a new binding."));
                }
                json!({"location":{"task":l.task,"space":l.space,"tab":l.tab,"tabRevision":l.tab_revision,"target":l.target}})
            }
            Some(Binding::Gents { space, scope }) => json!({"gents":native(client,*space,scope)?}),
            Some(Binding::Request { space, entry }) => {
                let status = physical(client, *space, entry)?;
                json!({"request":{"space":space,"entry":entry},"status":status})
            }
        };
        let (file, book) = Book::open()?;
        book.entry(id, rev)?;
        if book.bindings.get(id) != original.as_ref() {
            return Err(changed());
        }
        drop(file);
        return print(&result);
    }
    let (proposal, proof) = match (verb.as_str(), rest) {
        ("review", _) => (rest, None),
        ("bind", [fields @ .., token]) => (fields, Some(token)),
        _ => return Err(invalid()),
    };
    let (binding, placement) = match proposal {
        [kind, task, pin] if kind == "terminal" => {
            let task = task.parse().map_err(io::Error::other)?;
            let target = presenter(pin)?;
            let l = locate(client, task, target)?;
            (
                Binding::Terminal {
                    task,
                    target,
                    space: l.space,
                    project: l.project,
                },
                Some((l.tab, l.tab_revision)),
            )
        }
        [kind, workspace, pin] if kind == "request" && pin == "--stdin" => {
            let space = workspace.parse().map_err(io::Error::other)?;
            let entry = gents::input(gents::KEY_LIMIT)?;
            physical(client, space, &entry)?;
            (
                Binding::Request {
                    space,
                    entry: Box::new(entry),
                },
                None,
            )
        }
        [kind, workspace, pin] if kind == "gents" => {
            let space = workspace.parse().map_err(io::Error::other)?;
            let scope = presenter(pin)?;
            native(client, space, &scope)?;
            (
                Binding::Gents {
                    space,
                    scope: Box::new(scope),
                },
                None,
            )
        }
        _ => return Err(invalid()),
    };
    let (file, mut book) = Book::open()?;
    let entry = book.entry(id, rev)?;
    if book.bindings.get(id) != original.as_ref() {
        return Err(changed());
    }
    let review = digest(&(
        "gentrix.map.presenter.v1",
        file.identity()?,
        client.instance(),
        rev,
        entry,
        &original,
        &binding,
        placement,
    ))?;
    if let Some(token) = proof {
        if token != &review {
            return Err(changed());
        }
        book.bindings.insert(id.clone(), binding);
        book.publish(&file)?;
        drop(file);
        print(&json!({"revision":book.revision}))
    } else {
        drop(file);
        print(&json!({"entry":entry,"previous":original,"binding":binding,"review":review}))
    }
}

pub(super) fn offline(args: &[String]) -> io::Result<()> {
    report(match args {
        [verb, path] if verb == "preview" => import(path, None),
        [verb, path, token] if verb == "import" => import(path, Some(token)),
        [verb, ..] if matches!(verb.as_str(), "list" | "inspect" | "forget") => local(args),
        _ => Err(invalid()),
    })
}

pub(super) fn run(client: &mut Client, args: &[String]) -> io::Result<()> {
    report(live(client, args))
}

fn report(result: io::Result<()>) -> io::Result<()> {
    if let Err(e) = &result {
        let reason = if e.kind() == io::ErrorKind::InvalidInput || e.to_string().len() > 256 {
            "Invalid map request or input. No action taken.".into()
        } else {
            e.to_string()
        };
        print(&json!({"refused":reason}))?;
    }
    result
}
