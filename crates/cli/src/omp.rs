//! OMP v3 is an explicitly selected local document, not a command or a
//! shortcut to a running agent. No discovery, provider access or resume.
mod transcript;

use super::*;
use crate::protection::{Collection, Store};
use gentrix_local::project::files::{display_control, hash, version};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{ffi::CString, fs::File, os::unix::fs::MetadataExt, time::UNIX_EPOCH};
use transcript::{Head, Source, Transcript};

const MAX_FILE: u64 = 64 << 20;
const MAX_LINKS: usize = 128;

#[derive(Serialize, Deserialize, Clone, Copy, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Scope {
    task: TaskId,
    target: Target,
}

#[derive(Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Link {
    source: Source,
    head: Head,
    cut: String,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    scope: Scope,
    link: Link,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Scan {
    path: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Page {
    source: Source,
    leaf: String,
    before: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Save {
    scope: Scope,
    // Require explicit null to approve starting a new collection.
    #[serde(deserialize_with = "Deserialize::deserialize")]
    revision: Option<OperationId>,
    source: Source,
    leaf: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Saved {
    scope: Scope,
    revision: OperationId,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Prefix {
    scope: Scope,
    revision: OperationId,
    version: Option<String>,
    before: Option<String>,
}

fn pin(path: &CString) -> Result<File, Refusal> {
    gentrix_local::pin_absolute(path).map_err(|e| match e.raw_os_error() {
        Some(libc::ENOENT | libc::ENOTDIR) => Refusal::Missing,
        Some(libc::ENOSYS | libc::EINVAL) => Refusal::Unsupported,
        Some(libc::EAGAIN | libc::ESTALE) => Refusal::Stale,
        _ => Refusal::Denied,
    })
}

fn inspect<T>(
    path: &str,
    saved_branch: bool,
    read: impl FnOnce(&Transcript<'_>) -> Result<T, Refusal>,
) -> Result<T, Refusal> {
    if path.len() > 4095
        || !path.starts_with('/')
        || !path.ends_with(".jsonl")
        || path.chars().any(display_control)
        || path[1..].split('/').any(|c| matches!(c, "" | "." | ".."))
    {
        return Err(Refusal::Invalid);
    }
    let name = CString::new(path).map_err(|_| Refusal::Invalid)?;
    let file = pin(&name)?;
    // Like a manually selected profile backup, a native OMP file may be
    // readable but must not be writable by anyone else. Never chmod it.
    let (bytes, meta) = private_copy::read_pinned(&file, MAX_FILE, 0o022)?;
    let birth = meta
        .created()
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .ok_or(Refusal::Unsupported)?;
    let book = Transcript::parse(
        path,
        &bytes,
        meta.dev(),
        meta.ino(),
        (birth.as_secs(), birth.subsec_nanos()),
        saved_branch,
    )?;
    let result = read(&book)?;
    // Detect rename-over and appends during parsing, even when the first
    // descriptor still refers to a perfectly readable old transcript.
    let current = pin(&name)?.metadata().map_err(|_| Refusal::Stale)?;
    if version(&current) != version(&meta) {
        return Err(Refusal::Stale);
    }
    Ok(result)
}

fn selected(source: &Source, leaf: &str) -> Result<Link, Refusal> {
    inspect(&source.path, false, |doc| {
        if &doc.source != source {
            return Err(Refusal::Stale);
        }
        let (head, cut) = doc.select(leaf)?;
        Ok(Link {
            source: doc.source.clone(),
            head,
            cut,
        })
    })
}

impl Link {
    fn inspect<T>(
        &self,
        read: impl FnOnce(&Transcript<'_>, (Head, String)) -> Result<T, Refusal>,
    ) -> Result<T, Refusal> {
        inspect(&self.source.path, true, |doc| {
            // Title changes, appends and late writes to other branches do
            // not move the saved end point. Never substitute the new head.
            if doc.source.identity != self.source.identity {
                return Err(Refusal::Stale);
            }
            let (head, cut) = doc.select(&self.head.leaf).map_err(|reason| match reason {
                Refusal::Missing => Refusal::Stale,
                other => other,
            })?;
            if head != self.head || cut != self.cut {
                return Err(Refusal::Stale);
            }
            read(doc, (head, cut))
        })
    }

    fn check(&self) -> Result<Self, Refusal> {
        self.inspect(|doc, (head, cut)| {
            if doc.tail_bytes != 0 {
                return Err(Refusal::Gap);
            }
            Ok(Self {
                source: doc.source.clone(),
                head,
                cut,
            })
        })
    }
}

impl Scope {
    // A live run and an interrupted checkpoint have separate authorities.
    // Neither an executable name nor the OMP file claims a Gentrix task.
    fn verify(self, client: &mut Client) -> Result<(), Refusal> {
        let Self { task, target } = self;
        let live = target.instance == client.instance();
        let (capability, action) = if live {
            ("task.references", Action::TaskReferences { task, target })
        } else {
            ("layout.find_task", Action::FindRecovery(task))
        };
        if !client.supports(capability) {
            return Err(Refusal::Unsupported);
        }
        match client.request(action).map_err(|_| Refusal::Offline)? {
            Outcome::TaskReferences {
                task: id,
                target: original,
                ..
            } if live && id == task && original == target => Ok(()),
            Outcome::RecoveryMatch { key, .. }
                if !live && key.task == task && key.target == target =>
            {
                Ok(())
            }
            Outcome::Refused(Refusal::Missing) => Err(Refusal::Stale),
            Outcome::Refused(reason) => Err(reason),
            _ => Err(Refusal::Stale),
        }
    }
}

struct Links {
    scope: Scope,
    book: Collection<Entry>,
    index: Option<usize>,
}

impl Links {
    fn open() -> Result<Collection<Entry>, Refusal> {
        let book = Collection::<Entry>::open(Store::OmpLinks, MAX_LINKS)?;
        if book
            .entries
            .iter()
            .enumerate()
            .any(|(i, entry)| book.entries[..i].iter().any(|old| old.scope == entry.scope))
        {
            return Err(Refusal::StorageBlocked);
        }
        Ok(book)
    }

    fn load(scope: Scope) -> Result<Self, Refusal> {
        let book = Self::open()?;
        let index = book.entries.iter().position(|entry| entry.scope == scope);
        Ok(Self { scope, book, index })
    }

    fn current(scope: Scope, revision: Option<OperationId>) -> Result<Self, Refusal> {
        let links = Self::load(scope)?;
        if links.book.revision != revision {
            return Err(Refusal::Stale);
        }
        Ok(links)
    }

    fn get(&self) -> Option<&Link> {
        self.index.map(|i| &self.book.entries[i].link)
    }

    fn response(&self, link: Option<&Link>) -> Value {
        json!({"scope":self.scope, "revision":self.book.revision, "link":link})
    }

    fn change(
        mut self,
        mut client: Option<&mut Client>,
        replacement: Option<Link>,
        approval: Option<&str>,
    ) -> Result<Value, Refusal> {
        if self.index.is_none() {
            if replacement.is_none() {
                return Err(Refusal::Missing);
            }
            if self.book.entries.len() == MAX_LINKS {
                return Err(Refusal::Exhausted);
            }
        }
        let scope = self.scope;
        let review = hash((
            "gentrix.omp.link.v1",
            self.book.area,
            self.book.revision,
            client.as_deref().map(Client::instance),
            scope,
            self.get(),
            &replacement,
        ))?;
        let mut reply = self.response(replacement.as_ref());
        let Some(token) = approval else {
            reply["previous"] = json!(self.get());
            reply["review"] = review.into();
            return Ok(reply);
        };
        if token != review {
            return Err(Refusal::Stale);
        }
        if let Some(i) = self.index {
            self.book.entries.swap_remove(i);
        }
        if let Some(link) = replacement {
            self.book.entries.push(Entry { scope, link });
        }
        let revision = self.book.commit(|entries| {
            // First save may have waited in Secret Service after review.
            let saved = entries.first().ok_or(Refusal::Stale)?;
            if saved.link.check()? != saved.link {
                return Err(Refusal::Stale);
            }
            scope.verify(client.take().ok_or(Refusal::Stale)?)
        })?;
        reply["revision"] = json!(revision);
        Ok(reply)
    }
}

fn request<T: serde::de::DeserializeOwned>() -> Result<T, Refusal> {
    bounded_request(32 << 10)
}

fn local(args: &[String]) -> Result<Value, Refusal> {
    match args {
        [verb] if verb == "scan" => {
            let Scan { path } = request()?;
            inspect(&path, false, |doc| doc.scan())
        }
        [verb] if verb == "read" => {
            let Page {
                source,
                leaf,
                before,
            } = request()?;
            inspect(&source.path, false, |doc| {
                if doc.source != source {
                    return Err(Refusal::Stale);
                }
                doc.page(doc.select(&leaf)?, before.as_deref())
            })
        }
        [verb] if verb == "references" => {
            // Reading the index must not probe any of the recorded paths.
            let book = Links::open()?;
            Ok(json!({"revision":book.revision, "entries":book.entries}))
        }
        [verb] if verb == "linked" => {
            let links = Links::load(request()?)?;
            Ok(links.response(links.get()))
        }
        [verb] if verb == "check" => {
            let Saved { scope, revision } = request()?;
            let links = Links::current(scope, Some(revision))?;
            let checked = links.get().ok_or(Refusal::Missing)?.check()?;
            links.book.current()?;
            Ok(links.response(Some(&checked)))
        }
        [verb] if verb == "read-prefix" => {
            let Prefix {
                scope,
                revision,
                version,
                before,
            } = request()?;
            if before.is_some() && version.is_none() {
                return Err(Refusal::Invalid);
            }
            let links = Links::current(scope, Some(revision))?;
            let mut page = links
                .get()
                .ok_or(Refusal::Missing)?
                .inspect(|doc, selected| {
                    if version.as_ref().is_some_and(|v| v != &doc.source.version) {
                        return Err(Refusal::Stale);
                    }
                    if doc.tail_bytes == 0 {
                        return Err(Refusal::Conflict);
                    }
                    let mut page = doc.page(selected, before.as_deref())?;
                    page["tailBytes"] = doc.tail_bytes.into();
                    Ok(page)
                })?;
            links.book.current()?;
            page["scope"] = json!(scope);
            page["revision"] = json!(revision);
            Ok(page)
        }
        [verb] if verb == "unlink-review" => unlink(None),
        [verb, token] if verb == "unlink" => unlink(Some(token)),
        _ => Err(Refusal::Invalid),
    }
}

fn unlink(approval: Option<&str>) -> Result<Value, Refusal> {
    let Saved { scope, revision } = request()?;
    Links::current(scope, Some(revision))?.change(None, None, approval)
}

fn link(client: &mut Client, approval: Option<&str>) -> Result<Value, Refusal> {
    let Save {
        scope,
        revision,
        source,
        leaf,
    } = request()?;
    scope.verify(client)?;
    let links = Links::current(scope, revision)?;
    let replacement = selected(&source, &leaf)?;
    scope.verify(client)?;
    links.change(Some(client), Some(replacement), approval)
}

fn finish(result: Result<Value, Refusal>) -> io::Result<()> {
    match result {
        Ok(value) => print_private(&value),
        Err(reason) => print_outcome(Outcome::Refused(reason)),
    }
}

pub(super) fn offline(args: &[String]) -> io::Result<()> {
    finish(local(args))
}

pub(super) fn bind(client: &mut Client, args: &[String]) -> io::Result<()> {
    finish(match args {
        [verb] if verb == "link-review" => link(client, None),
        [verb, review] if verb == "link" => link(client, Some(review)),
        _ => Err(Refusal::Invalid),
    })
}
