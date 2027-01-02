//! An update is one physical request or its terminal revision. Reading a
//! pending request never consumes its completion. A read isn't a transcript
//! receipt, a question decision or a change to the Gents runtime.
use super::*;
use serde_json::json;
use std::collections::{HashSet, VecDeque};

const KEEP: usize = 500;

#[derive(Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Reads {
    // Independent additions commute. Invalidate outstanding absence tokens
    // on removal, including retention, so a lagging read can't resurrect it.
    forgotten: Option<OperationId>,
    v1: VecDeque<(String, OperationId)>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    scope: GentsScope,
    request: GentsRequest,
}

pub(crate) fn digest(value: &impl Serialize) -> io::Result<String> {
    let mut hash = Sha256::new();
    hash.update(b"gentrix.v1.local-update\0");
    serde_json::to_writer(&mut hash, value)?;
    Ok(format!("{:x}", hash.finalize()))
}

fn identity<'a>(scope: &GentsScope, request: &'a GentsRequest) -> io::Result<(&'a str, String)> {
    let evidence = request.update.as_ref().ok_or_else(invalid)?;
    let finished = gents_terminal(&request.lifecycle).ok_or_else(invalid)?;
    if evidence.document_id.is_empty() || (!finished && evidence.terminalized_at.is_some()) {
        return Err(invalid());
    }
    let key = digest(&(
        scope,
        &request.request_id,
        &request.created_at,
        evidence,
        finished.then_some(&request.lifecycle),
    ))?;
    Ok((&evidence.document_id, key))
}

impl Reads {
    pub(crate) fn load(file: &private::Record) -> io::Result<Self> {
        let reads = file.read::<Self>()?.unwrap_or_default();
        let mut seen = HashSet::new();
        if reads.v1.len() > KEEP
            || reads.v1.iter().any(|(key, _)| {
                key.len() != 64
                    || !key
                        .bytes()
                        .all(|b| b.is_ascii_digit() || matches!(b, b'a'..=b'f'))
                    || !seen.insert(key)
            })
        {
            return Err(io::Error::other("Damaged read marks; no changes made"));
        }
        Ok(reads)
    }

    pub(crate) fn state(&self, key: &str) -> io::Result<(Option<usize>, String)> {
        let index = self.v1.iter().position(|(k, _)| k == key);
        let version = index.map(|i| self.v1[i].1).or(self.forgotten);
        Ok((index, digest(&(key, index.is_some(), version))?))
    }

    pub(crate) fn change(&mut self, key: String, expected: &str, read: bool) -> io::Result<bool> {
        let (index, version) = self.state(&key)?;
        if version != expected || index.is_some() == read {
            return Ok(false);
        }
        let revision = Client::operation_id()?;
        if let Some(i) = index {
            self.v1.remove(i);
            self.forgotten = Some(revision);
        } else {
            if self.v1.len() == KEEP {
                self.v1.pop_front();
                self.forgotten = Some(revision);
            }
            self.v1.push_back((key, revision));
        }
        Ok(true)
    }
}

// Refresh local annotations against the supplied snapshot, not the provider.
pub(crate) fn project() -> io::Result<()> {
    let page: GentsHistory = input(256 << 10)?;
    if page.requests.len() > usize::from(GENTS_REQUEST_LIMIT) {
        return Err(invalid());
    }
    let reads = Reads::load(&private::READS.open()?)?;
    let mut marks = BTreeMap::new();
    let mut ids = HashSet::new();
    let mut unread = 0;
    for request in &page.requests {
        let (doc, key) = identity(&page.scope, request)?;
        let (index, revision) = reads.state(&key)?;
        let mark = json!({"read":index.is_some(), "revision":revision});
        if !ids.insert(&request.request_id) || marks.insert(doc, mark).is_some() {
            return Err(invalid());
        }
        unread += usize::from(index.is_none());
    }
    print_private(&json!({"unread":unread,"marks":marks}))
}

pub(crate) fn change(client: &mut Client, revision: &str, read: bool) -> io::Result<()> {
    let Selection { scope, request } = input(8192)?;
    let (doc, key) = identity(&scope, &request)?;
    // The selected version must still be in the verified history window.
    // Never hold the local directory lock while waiting for the issuer.
    match client.request(Action::GentsRequests {
        scope: Box::new(scope.clone()),
        limit: GENTS_REQUEST_LIMIT,
        updates: true,
    })? {
        Outcome::GentsHistory(page) if page.scope == scope && page.requests.contains(&request) => {}
        Outcome::GentsHistory(_) => return print_outcome(Outcome::Refused(Refusal::Stale)),
        Outcome::Refused(reason) => return print_outcome(Outcome::Refused(reason)),
        Outcome::GentsUnavailable(issue) => {
            println!("{}", json!({"refused":issue}));
            return Err(io::Error::other(format!("Gents: {issue:?}")));
        }
        _ => return Err(invalid()),
    }
    let file = private::READS.open()?;
    let mut reads = Reads::load(&file)?;
    if !reads.change(key, revision, read)? {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    file.publish(&reads)?;
    drop(file);
    print_private(&json!({"documentId":doc,"read":read}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retention_fences_old_additions_without_invalidating_surviving_reads() {
        let mut reads = Reads::default();
        let first = digest(&0).unwrap();
        let stale = reads.state(&first).unwrap().1;
        for i in 0..KEEP {
            let key = digest(&i).unwrap();
            let revision = reads.state(&key).unwrap().1;
            assert!(reads.change(key, &revision, true).unwrap());
        }
        let second = digest(&1).unwrap();
        let undo = reads.state(&second).unwrap().1;
        let last = digest(&KEEP).unwrap();
        let next = reads.state(&last).unwrap().1;
        assert!(reads.change(last.clone(), &next, true).unwrap());
        assert_eq!(reads.v1.len(), KEEP);
        assert!(serde_json::to_vec(&reads).unwrap().len() + 32 <= 64 << 10);
        assert!(reads.state(&first).unwrap().0.is_none());
        assert!(!reads.change(first, &stale, true).unwrap());
        assert!(reads.change(second, &undo, false).unwrap());
        assert!(reads.state(&last).unwrap().0.is_some());
    }
}
