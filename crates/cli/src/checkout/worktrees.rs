//! Worktree list records are hints, never commands or adoption tokens.
use super::*;
use sha2::{Digest, Sha256};
use std::collections::HashSet;

const MAX_ROWS: usize = 64;

#[derive(Serialize)]
struct Row {
    path: String,
    branch: Option<String>,
    commit: Option<String>,
    main: bool,
    bare: bool,
    locked: bool,
    prunable: bool,
    current: bool,
    state: &'static str,
    existing: Option<ProjectId>,
    pin: Option<String>,
}

fn label(bytes: &[u8]) -> (String, bool) {
    match std::str::from_utf8(bytes) {
        Ok(s) if !s.chars().any(char::is_control) => (s.into(), true),
        _ => (bytes.escape_ascii().to_string(), false),
    }
}

fn parse(bytes: &[u8], width: usize) -> Result<Vec<Row>, Refusal> {
    let data = bytes.strip_suffix(b"\0\0").ok_or(Refusal::Invalid)?;
    let mut fields = data.split(|b| *b == 0);
    let mut paths = HashSet::new();
    let mut rows = Vec::new();
    while let Some(record) = fields.next() {
        if rows.len() == MAX_ROWS {
            return Err(Refusal::Exhausted);
        }
        let raw = record
            .strip_prefix(b"worktree ")
            .filter(|s| s.starts_with(b"/"))
            .ok_or(Refusal::Invalid)?;
        if !paths.insert(raw) {
            return Err(Refusal::Invalid);
        }
        let (path, mut supported) = label(raw);
        let (mut head, mut branch) = (None, None);
        let (mut bare, mut detached, mut locked, mut prunable) = (false, false, false, false);
        for field in fields.by_ref() {
            if field.is_empty() {
                break;
            }
            // Lock and prune reasons are arbitrary private text. Never return them.
            match field {
                b"bare" if !bare => bare = true,
                b"detached" if !detached => detached = true,
                _ if !locked && (field == b"locked" || field.starts_with(b"locked ")) => {
                    locked = true
                }
                _ if !prunable && (field == b"prunable" || field.starts_with(b"prunable ")) => {
                    prunable = true
                }
                _ if head.is_none() && field.starts_with(b"HEAD ") => {
                    let oid = &field[5..];
                    if oid.len() != width || !oid.iter().all(u8::is_ascii_hexdigit) {
                        return Err(Refusal::Invalid);
                    }
                    head = Some(oid);
                }
                _ if branch.is_none() && field.starts_with(b"branch refs/heads/") => {
                    let (name, valid) = label(&field[7..]);
                    branch = Some(name);
                    supported &= valid;
                }
                _ => return Err(Refusal::Invalid),
            }
        }
        if bare {
            if head.is_some() || detached || branch.is_some() {
                return Err(Refusal::Invalid);
            }
        } else if head.is_none() || detached == branch.is_some() {
            return Err(Refusal::Invalid);
        }
        let commit = head
            .filter(|h| h.iter().any(|b| *b != b'0'))
            .map(|h| String::from_utf8(h.to_vec()).unwrap());
        rows.push(Row {
            path,
            branch,
            commit,
            main: rows.is_empty(),
            bare,
            locked,
            prunable,
            current: false,
            state: if supported && !bare {
                "unverified"
            } else {
                "unsupported"
            },
            existing: None,
            pin: None,
        });
    }
    Ok(rows)
}

impl Row {
    fn bind(
        &mut self,
        source: &Project,
        checkout: &Checkout,
        catalog: &[Project],
    ) -> Result<(), Refusal> {
        if self.state == "unsupported" {
            return Ok(());
        }
        let (review, identity) = project::review(self.path.clone())?;
        if review.root != self.path {
            return Err(Refusal::Stale);
        }
        let (admin, common) = layout(&self.path)?.ok_or(Refusal::Stale)?;
        if common != checkout.common || self.main != (common == admin) {
            return Err(Refusal::Stale);
        }
        self.current = self.path == source.root;
        if self.current
            && (source.identity != identity
                || checkout.worktree != admin
                || checkout.branch != self.branch
                || checkout.commit != self.commit)
        {
            return Err(Refusal::Stale);
        }
        self.state = "available";
        if let Some(saved) = catalog
            .iter()
            .find(|p| p.root == self.path || p.identity == identity)
        {
            if saved.root != self.path || saved.identity != identity {
                return Err(Refusal::Stale);
            }
            self.existing = Some(saved.id);
        } else if !self.prunable {
            let mut sha = Sha256::new();
            sha.update(b"gentrix.worktree.review.v2\0");
            sha.update(
                serde_json::to_vec(&(source, checkout, &admin, &review.review, &self)).unwrap(),
            );
            self.pin = Some(format!("{:x}", sha.finalize()));
        }
        Ok(())
    }
}

fn list(
    git: &Git<'_>,
    source: &Project,
    catalog: &[Project],
    expected: Option<&str>,
) -> Result<Vec<Row>, Refusal> {
    let checkout = git.observe()?.ok_or(Refusal::Missing)?;
    if expected.is_some_and(|pin| pin != checkout.pin(source)) {
        return Err(Refusal::Stale);
    }
    let (code, bytes) = git.bytes(
        &["worktree", "list", "--porcelain", "-z", "--expire=now"],
        256 * 1024,
    )?;
    if code != 0 {
        return Err(Refusal::Invalid);
    }
    let mut rows = parse(
        &bytes,
        if checkout.object_format == "sha256" {
            64
        } else {
            40
        },
    )?;
    for row in &mut rows {
        if let Err(reason) = row.bind(source, &checkout, catalog) {
            if row.path == source.root {
                return Err(Refusal::Stale);
            }
            row.state = match reason {
                Refusal::Missing => "missing",
                Refusal::Stale => "changed",
                Refusal::Unsupported | Refusal::Invalid => "unsupported",
                _ => "unavailable",
            };
        }
    }
    if !rows.iter().any(|row| row.current) || git.observe()?.as_ref() != Some(&checkout) {
        return Err(Refusal::Stale);
    }
    Ok(rows)
}

fn review(
    git: &Git<'_>,
    source: &Project,
    catalog: &[Project],
    rows: &[Row],
    pin: &str,
) -> Result<ProjectReview, Refusal> {
    let selected = rows
        .iter()
        .find(|row| row.pin.as_deref() == Some(pin))
        .ok_or(Refusal::Stale)?;
    let (review, identity) = project::review(selected.path.clone())?;
    let target = Git::open(&review.root, identity, git.deadline)?;
    let found = target.observe()?.ok_or(Refusal::Stale)?;
    if found.branch != selected.branch
        || found.commit != selected.commit
        || !list(git, source, catalog, None)?
            .iter()
            .any(|row| row.pin.as_deref() == Some(pin))
        || target.observe()?.as_ref() != Some(&found)
    {
        return Err(Refusal::Stale);
    }
    Ok(review)
}

#[derive(Serialize)]
#[serde(untagged)]
enum Report<'a> {
    List {
        project: ProjectId,
        root: &'a str,
        worktrees: Vec<Row>,
    },
    Review(ProjectReview),
}

pub(crate) enum Request<'a> {
    List(Option<&'a str>),
    Review(&'a str),
}

fn snapshot<'a>(
    source: &'a Project,
    catalog: &[Project],
    request: Request<'_>,
) -> Result<Report<'a>, Refusal> {
    let git = Git::open(
        &source.root,
        source.identity,
        Instant::now() + Duration::from_secs(5),
    )?;
    match request {
        Request::List(expected) => Ok(Report::List {
            project: source.id,
            root: &source.root,
            worktrees: list(&git, source, catalog, expected)?,
        }),
        Request::Review(pin) => {
            let rows = list(&git, source, catalog, None)?;
            Ok(Report::Review(review(&git, source, catalog, &rows, pin)?))
        }
    }
}

pub(crate) fn run(client: &mut Client, id: &str, request: Request<'_>) -> io::Result<()> {
    let id: ProjectId = id.parse().map_err(io::Error::other)?;
    let catalog = projects::catalog(client)?;
    let source = catalog
        .iter()
        .find(|p| p.id == id)
        .ok_or_else(|| io::Error::other("Missing"))?;
    let data = match snapshot(source, &catalog, request) {
        Ok(data) => data,
        Err(reason) => return print_outcome(Outcome::Refused(reason)),
    };
    if projects::catalog(client)? != catalog {
        return print_outcome(Outcome::Refused(Refusal::Stale));
    }
    print_private(&data)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn malformed_or_incomplete_records_cannot_silently_lose_a_registration() {
        let oid = "a".repeat(40);
        let record = format!("worktree /dir\0HEAD {oid}\0detached\0\0");
        for input in [
            record.trim_end_matches('\0').to_owned(),
            record.repeat(2),
            record.replace("detached", "unknown"),
            record.replace("detached", "detached\0branch refs/heads/testing"),
        ] {
            assert!(matches!(parse(input.as_bytes(), 40), Err(Refusal::Invalid)));
        }
        let many = (0..65)
            .map(|i| record.replace("/dir", &format!("/dir{i}")))
            .collect::<String>();
        assert!(matches!(
            parse(many.as_bytes(), 40),
            Err(Refusal::Exhausted)
        ));
        let mut bytes = record.into_bytes();
        bytes[11] = 0xff;
        let rows = parse(&bytes, 40).unwrap();
        assert_eq!(rows[0].state, "unsupported");
        assert!(rows[0].path.contains("\\xff"));
    }
}
