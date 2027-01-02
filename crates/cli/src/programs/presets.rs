//! An alias and literal arguments are a draft, not a launch or a native
//! integration. Keep even names and file identities inside the sealed record.
use crate::{
    private,
    protection::{Envelope, Protection, Purpose},
    *,
};
use gentrix_local::project::{
    executable,
    files::{display_control, hash},
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

const MAX: usize = 32;

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Preset {
    name: String,
    icon: String,
    program: String,
    args: Vec<String>,
}

impl Preset {
    fn valid(&self) -> bool {
        !self.name.is_empty()
            && self.name.len() <= 96
            && self.name.trim() == self.name
            && !self.name.chars().any(display_control)
            && matches!(
                self.icon.as_str(),
                "terminal" | "agent" | "build" | "test" | "editor" | "server"
            )
            && self.program.starts_with('/')
            && self.program.len() <= super::MAX_PATH
            && !self.program.chars().any(display_control)
            && super::valid_args(&self.args)
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Definition {
    preset: Preset,
    executable: String,
    format: String,
    version: String,
}

impl Definition {
    fn inspect(&self) -> &'static str {
        match executable::pin(&self.preset.program) {
            Ok(file) if file.version == self.version => "verified",
            Ok(_) => "changed",
            Err(Refusal::Missing) => "missing",
            Err(Refusal::Denied) => "denied",
            Err(Refusal::Unsupported) => "unsupported",
            Err(_) => "unavailable",
        }
    }
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    id: OperationId,
    definition: Definition,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Book {
    revision: OperationId,
    entries: Vec<Entry>,
}

fn storage<T>(r: io::Result<T>) -> Result<T, Refusal> {
    r.map_err(|e| {
        if e.kind() == io::ErrorKind::WouldBlock {
            Refusal::Busy
        } else {
            Refusal::StorageBlocked
        }
    })
}

fn fresh() -> Result<OperationId, Refusal> {
    Client::operation_id().map_err(|_| Refusal::Offline)
}

// Never hold the shared desktop directory lock over a keyring prompt. Check
// the original directory and entire envelope again before publishing a write
// or presenting decrypted data from a possibly superseded lookup.
struct Registry {
    area: (u64, u64),
    original: Option<Envelope>,
    protection: Option<Protection>,
    revision: Option<OperationId>,
    entries: Vec<Entry>,
}

impl Registry {
    fn load() -> Result<Self, Refusal> {
        let record = storage(private::PROGRAMS.try_open())?;
        let area = storage(record.identity())?;
        let original = storage(record.read::<Envelope>())?;
        drop(record);
        let Some(sealed) = &original else {
            return Ok(Self {
                area,
                original,
                protection: None,
                revision: None,
                entries: Vec::new(),
            });
        };
        let (protection, book) = Protection::programs::<Book>(sealed)?;
        if book.entries.len() > MAX
            || book.entries.iter().enumerate().any(|(i, entry)| {
                !entry.definition.preset.valid()
                    || book.entries[..i].iter().any(|old| old.id == entry.id)
            })
        {
            return Err(Refusal::StorageBlocked);
        }
        let result = Self {
            area,
            original,
            protection: Some(protection),
            revision: Some(book.revision),
            entries: book.entries,
        };
        result.current()?;
        Ok(result)
    }

    fn current(&self) -> Result<private::Record, Refusal> {
        let record = storage(private::PROGRAMS.try_open())?;
        if storage(record.identity())? != self.area
            || storage(record.read::<Envelope>())? != self.original
        {
            return Err(Refusal::Stale);
        }
        Ok(record)
    }

    fn publish(mut self) -> Result<OperationId, Refusal> {
        let revision = fresh()?;
        let protection = match self.protection.take() {
            Some(key) => key,
            None => {
                let key = Protection::create(Purpose::Programs)?;
                // First publication may have waited for interactive keyring
                // setup after reviewing the path. Don't save a stale binding.
                let first = &self.entries[0].definition;
                if first.inspect() != "verified" {
                    return Err(Refusal::Stale);
                }
                key
            }
        };
        let book = Book {
            revision,
            entries: std::mem::take(&mut self.entries),
        };
        let sealed = protection.seal("presets", &book)?;
        storage(self.current()?.publish(&sealed))?;
        Ok(revision)
    }

    fn position(&self, id: OperationId) -> Result<usize, Refusal> {
        self.entries
            .iter()
            .position(|entry| entry.id == id)
            .ok_or(Refusal::Missing)
    }

    fn description(&self, id: Option<OperationId>, data: &Definition) -> Value {
        json!({"revision":self.revision, "id":id, "preset":data.preset, "executable":data.executable,
               "format":data.format, "version":data.version})
    }

    fn token(
        &self,
        action: &str,
        id: Option<OperationId>,
        data: &Definition,
    ) -> Result<String, Refusal> {
        hash((
            "gentrix.programs.review.v1",
            action,
            self.area,
            self.revision,
            id,
            data,
        ))
    }

    fn save(
        mut self,
        id: Option<OperationId>,
        preset: Preset,
        confirm: Option<&str>,
    ) -> Result<Value, Refusal> {
        let index = id.map(|id| self.position(id)).transpose()?;
        if index.is_none() && self.entries.len() >= MAX {
            return Err(Refusal::Exhausted);
        }
        let name = preset.name.to_lowercase();
        if self.entries.iter().any(|entry| {
            Some(entry.id) != id && entry.definition.preset.name.to_lowercase() == name
        }) {
            return Err(Refusal::Conflict);
        }
        let file = executable::pin(&preset.program)?;
        let definition = Definition {
            preset,
            executable: file.path,
            format: file.format.into(),
            version: file.version,
        };
        let token = self.token("save", id, &definition)?;
        let Some(approval) = confirm else {
            let mut review = self.description(id, &definition);
            review["review"] = token.into();
            return Ok(review);
        };
        if approval != token {
            return Err(Refusal::Stale);
        }
        let saved = match index {
            Some(i) => {
                self.entries[i].definition = definition;
                self.entries[i].id
            }
            None => {
                let id = fresh()?;
                self.entries.push(Entry { id, definition });
                id
            }
        };
        Ok(json!({"revision":self.publish()?, "id":saved}))
    }

    fn remove(mut self, id: OperationId, confirm: Option<&str>) -> Result<Value, Refusal> {
        let index = self.position(id)?;
        let data = &self.entries[index].definition;
        let token = self.token("remove", Some(id), data)?;
        let Some(approval) = confirm else {
            let mut review = self.description(Some(id), data);
            review["review"] = token.into();
            return Ok(review);
        };
        if approval != token {
            return Err(Refusal::Stale);
        }
        self.entries.remove(index);
        // Even an empty registry keeps a fresh authenticated revision.
        Ok(json!({"revision":self.publish()?, "removed":id}))
    }
}

fn id(value: &str) -> Result<OperationId, Refusal> {
    value.parse().map_err(|_| Refusal::Invalid)
}

fn original(rev: &str) -> Result<Registry, Refusal> {
    let expected = if rev == "none" { None } else { Some(id(rev)?) };
    let registry = Registry::load()?;
    if registry.revision != expected {
        return Err(Refusal::Stale);
    }
    Ok(registry)
}

fn execute(args: &[String]) -> Result<Value, Refusal> {
    match args {
        [list] if list == "presets" => {
            let registry = Registry::load()?;
            let entries = registry.entries.iter().map(|entry| {
                let preset = &entry.definition.preset;
                json!({"id":entry.id, "name":preset.name, "icon":preset.icon, "argumentCount":preset.args.len()})
            }).collect::<Vec<_>>();
            Ok(json!({"revision":registry.revision, "entries":entries}))
        }
        [read, rev, key] if read == "preset" => {
            let id = id(key)?;
            let registry = original(rev)?;
            let definition = &registry.entries[registry.position(id)?].definition;
            let mut details = registry.description(Some(id), definition);
            details["state"] = definition.inspect().into();
            Ok(details)
        }
        [verb, rev, rest @ ..] if matches!(verb.as_str(), "preset-review" | "preset-save") => {
            let (token, rest) = match (verb.as_str(), rest) {
                ("preset-review", rest) => (None, rest),
                ("preset-save", [token, rest @ ..]) => (Some(token.as_str()), rest),
                _ => return Err(Refusal::Invalid),
            };
            let key = match rest {
                [] => None,
                [key] => Some(id(key)?),
                _ => return Err(Refusal::Invalid),
            };
            let preset: Preset = super::source()?;
            if !preset.valid() {
                return Err(Refusal::Invalid);
            }
            original(rev)?.save(key, preset, token)
        }
        [verb, rev, key] if verb == "preset-remove-review" => {
            let id = id(key)?;
            original(rev)?.remove(id, None)
        }
        [verb, rev, key, token] if verb == "preset-remove" => {
            let id = id(key)?;
            original(rev)?.remove(id, Some(token))
        }
        _ => Err(Refusal::Invalid),
    }
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    match execute(args) {
        Ok(result) => print_private(&result),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}
