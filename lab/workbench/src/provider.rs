//! Separate, synchronous pane provider. Paths and pins identify resources, not commands.
#[path = "provider/data.rs"]
mod data;
#[cfg(test)]
#[path = "provider/tests.rs"]
mod tests;

use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::ffi::CString;
use std::fs::{self, File, Metadata, OpenOptions};
use std::io::{self, BufRead, Read, Seek, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

const PAGE: usize = 24;
const MAX_FILE: u64 = 64 << 20;
const MAX_ENTRIES: usize = 16_384;
const MAX_REQUEST: u64 = 32 << 10;
const STALE: &str = "selection changed; refresh before continuing";
type Result<T, E = Box<dyn std::error::Error>> = std::result::Result<T, E>;

#[derive(Default, Deserialize)]
#[serde(default)]
struct Request {
    op: String,
    tool: String,
    host: String,
    path: String,
    query: String,
    view: String,
    offset: usize,
    selected: i64,
    pin: Option<String>,
    source: Option<String>,
}

struct Page {
    columns: Vec<String>,
    rows: Vec<Vec<String>>,
    total: usize,
    detail: String,
}

impl Page {
    fn new(columns: &[&str], detail: &str) -> Self {
        Self {
            columns: columns.iter().map(|s| (*s).into()).collect(),
            rows: Vec::new(),
            total: 0,
            detail: detail.into(),
        }
    }

    fn selected(&self, req: &Request) -> i64 {
        if self.rows.is_empty() {
            -1
        } else {
            req.selected.clamp(0, self.rows.len() as i64 - 1)
        }
    }
}

// Escape before display, not before filesystem lookup. Bound expanded UTF-8 too.
fn display(s: &str, limit: usize) -> String {
    use std::fmt::Write;
    let mut out = String::with_capacity(s.len().min(limit));
    for c in s.chars() {
        let before = out.len();
        match c {
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\\' => out.push_str("\\\\"),
            c if c.is_ascii_control() => write!(out, "\\x{:02x}", c as u32).unwrap(),
            '\u{80}'..='\u{9f}' | '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{2028}'..='\u{202e}'
            | '\u{2066}'..='\u{2069}' => out.extend(c.escape_unicode()),
            _ => out.push(c),
        }
        if out.len() > limit {
            out.truncate(before);
            out.push('…');
            break;
        }
    }
    out
}

fn matches(s: &str, folded: &str) -> bool {
    folded.is_empty() || s.contains(folded) || s.to_lowercase().contains(folded)
}

fn mime(path: &str) -> &'static str {
    let ext = Path::new(path).extension().and_then(|s| s.to_str()).unwrap_or("");
    match ext.to_ascii_lowercase().as_str() {
        "csv" => "text/csv",
        "tsv" => "text/tab-separated-values",
        "json" => "application/json",
        "txt" | "log" | "md" | "rs" | "toml" | "yaml" | "yml" | "sh" | "xml" | "html" => "text/plain",
        _ => "application/octet-stream",
    }
}

fn fd_path(file: &File) -> PathBuf {
    PathBuf::from(format!("/proc/self/fd/{}", file.as_raw_fd()))
}

fn directory(path: &Path) -> io::Result<File> {
    OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW).open(path)
}

// Resolve exactly one component against an already held directory descriptor.
// No canonicalize-then-open race and no following links in intermediate folders.
fn folder(root: &File, host: &str, path: &str) -> Result<File> {
    if !matches!(host, "home" | "peer") || path.len() > 4095 {
        return Err("invalid host or path".into());
    }
    let mut dir = directory(&fd_path(root).join(host))?;
    if !path.is_empty() {
        for component in path.split('/') {
            if matches!(component, "" | "." | "..") {
                return Err("expected a relative path within the host".into());
            }
            dir = directory(&fd_path(&dir).join(component))?;
        }
    }
    Ok(dir)
}

fn split(path: &str) -> Result<(&str, &str)> {
    let (parent, name) = path.rsplit_once('/').unwrap_or(("", path));
    if path.starts_with('/') || path.len() > 4095 || matches!(name, "" | "." | "..") {
        return Err("invalid resource path".into());
    }
    Ok((parent, name))
}

fn stamp(m: &Metadata) -> [u64; 7] {
    [m.dev(), m.ino(), m.len(), m.mtime() as u64, m.mtime_nsec() as u64,
        m.ctime() as u64, m.ctime_nsec() as u64]
}

fn source_hash(host: &str, target: &str, meta: &Metadata) -> Result<Sha256> {
    let mut hash = Sha256::new();
    hash.update(serde_json::to_vec(&(host, target, stamp(meta)))?);
    Ok(hash)
}

struct Item {
    target: String,
    file: File,
    meta: Metadata,
    source: String,
}

impl Item {
    fn open(root: &File, req: &Request, target: String, index: Option<&data::Index>) -> Result<Self> {
        let (parent, name) = split(&target)?;
        let dir = folder(root, &req.host, parent)?;
        let path = fd_path(&dir).join(name);
        let meta = fs::symlink_metadata(&path)?;
        let file = if meta.is_dir() && req.tool == "files" {
            directory(&path)?
        } else if meta.is_file() && meta.len() <= MAX_FILE {
            OpenOptions::new().read(true)
                .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_NOCTTY).open(path)?
        } else {
            return Err("expected a regular file of at most 64 MiB".into());
        };
        let mut item = Self { target, file, meta, source: String::new() };
        // Reuse a table revision only while paging. Checks, copies and the first
        // source-bound open always recompute the digest from the live descriptor.
        if req.op == "render" && req.source.is_none()
            && let Some(saved) = index
            && saved.matches_file(req, &item)
        {
            item.source.clone_from(&saved.source);
        } else {
            item.source = item.digest(req, &mut io::sink())?;
        }
        if req.tool == "data" && let Some(source) = &req.source {
            let expected = source.rsplit(':').next().unwrap();
            if item.source != expected {
                return Err(STALE.into());
            }
        }
        Ok(item)
    }

    fn digest(&mut self, req: &Request, out: &mut impl Write) -> Result<String> {
        let mut hash = source_hash(&req.host, &self.target, &self.meta)?;
        if self.meta.is_file() {
            self.file.rewind()?;
            let mut buffer = [0; 64 << 10];
            let mut left = self.meta.len();
            while left != 0 {
                let n = left.min(buffer.len() as u64) as usize;
                self.file.read_exact(&mut buffer[..n])?;
                hash.update(&buffer[..n]);
                out.write_all(&buffer[..n])?;
                left -= n as u64;
            }
            self.file.rewind()?;
        }
        Ok(hex::encode(hash.finalize()))
    }

    fn current(&self, root: &File, host: &str) -> Result<()> {
        let (parent, name) = split(&self.target)?;
        let dir = folder(root, host, parent)?;
        let now = fs::symlink_metadata(fd_path(&dir).join(name))?;
        if stamp(&self.file.metadata()?) != stamp(&self.meta) || stamp(&now) != stamp(&self.meta) {
            return Err(STALE.into());
        }
        Ok(())
    }

    fn copy(&mut self, root: &File, req: &Request) -> Result<Value> {
        if !self.meta.is_file() {
            return Err("only regular files can be copied".into());
        }
        let opposite = if req.host == "home" { "peer" } else { "home" };
        let dest = folder(root, opposite, "")?;
        // Unnamed staging in the destination filesystem. A failed write, stale
        // source, name collision or provider exit leaves no partial file behind.
        let mut staged = OpenOptions::new().write(true).mode(0o600)
            .custom_flags(libc::O_TMPFILE).open(fd_path(&dest))?;
        if self.digest(req, &mut staged)? != self.source {
            return Err(STALE.into());
        }
        staged.sync_all()?;
        self.current(root, &req.host)?;
        let (_, name) = split(&self.target)?;
        let temp = CString::new(fd_path(&staged).as_os_str().as_encoded_bytes())?;
        let basename = CString::new(name)?;
        // SAFETY: both C strings and descriptors remain live for the call. Only
        // the private /proc source is followed. linkat never replaces a name.
        if unsafe { libc::linkat(libc::AT_FDCWD, temp.as_ptr(), dest.as_raw_fd(),
            basename.as_ptr(), libc::AT_SYMLINK_FOLLOW) } != 0 {
            return Err(io::Error::last_os_error().into());
        }
        Ok(json!({"name":name,"bytes":self.meta.len()}))
    }
}

fn files(root: &File, req: &Request) -> Result<(Page, Option<Item>, String)> {
    let dir = folder(root, &req.host, &req.path)?;
    let dir_meta = dir.metadata()?;
    let dir_id = hex::encode(source_hash(&req.host, &req.path, &dir_meta)?.finalize());
    let mut listing = Sha256::new();
    listing.update(serde_json::to_vec(&(&dir_id, &req.query, req.offset))?);
    let query = req.query.to_lowercase();
    let mut entries = Vec::new();
    for (i, entry) in fs::read_dir(fd_path(&dir))?.enumerate() {
        if i >= MAX_ENTRIES {
            return Err("directory exceeds 16,384 entries".into());
        }
        let name = entry?.file_name();
        if matches(&name.to_string_lossy(), &query) {
            entries.push(name);
        }
    }
    entries.sort_unstable();
    let mut page = Page::new(&["Name", "Kind", "Bytes"], "Files");
    page.total = entries.len();
    let mut target = None;
    let visible = entries.len().saturating_sub(req.offset).min(PAGE);
    let selected = req.selected.max(0) as usize;
    for (i, name) in entries.iter().skip(req.offset).take(PAGE).enumerate() {
        let meta = fs::symlink_metadata(fd_path(&dir).join(name))?;
        listing.update(serde_json::to_vec(&(name.as_encoded_bytes(), stamp(&meta)))?);
        let kind = if name.to_str().is_none() {
            "Non-UTF-8 · blocked"
        } else if meta.is_dir() {
            "Folder"
        } else if meta.is_symlink() {
            "Link · blocked"
        } else if !meta.is_file() {
            "Special · blocked"
        } else if meta.len() > MAX_FILE {
            "Over 64 MiB"
        } else {
            "File"
        };
        let label = name.to_string_lossy();
        page.rows.push(vec![display(&label, 1024), kind.into(),
            if meta.is_file() { meta.len().to_string() } else { String::new() }]);
        if matches!(kind, "Folder" | "File") && i == selected.min(visible - 1) {
            let path = if req.path.is_empty() { label.into_owned() } else { format!("{}/{label}", req.path) };
            target = Some((path, stamp(&meta)));
        }
    }
    let listing = hex::encode(listing.finalize());
    // Files carries both revisions. A row move must still address the same
    // listing. Opening a folder instead matches the previously selected item.
    if let Some(source) = &req.source {
        let (previous, child) = source.split_once(':').ok_or(STALE)?;
        if previous != listing && child != dir_id {
            return Err(STALE.into());
        }
    }
    let mut item = None;
    if let Some((path, listed)) = target {
        let selected = Item::open(root, req, path, None)?;
        if listed != stamp(&selected.meta) {
            return Err(STALE.into());
        }
        item = Some(selected);
    }
    if stamp(&dir.metadata()?) != stamp(&dir_meta) {
        return Err(STALE.into());
    }
    let source = format!("{listing}:{}", item.as_ref().map_or("", |s| s.source.as_str()));
    Ok((page, item, source))
}

struct Provider {
    root: File,
    index: Option<data::Index>,
}

impl Provider {
    fn handle(&mut self, req: Request) -> Result<Value> {
        match req.op.as_str() {
            "discover" => return Ok(json!({"tools":[
                {"id":"files", "label":"Files", "launch":true, "accepts":[]},
                {"id":"data", "label":"Data", "launch":false, "accepts":[
                    "text/csv", "text/tab-separated-values", "application/json", "text/plain", "application/octet-stream"]}
            ]})),
            "render" | "check" | "copy" => (),
            _ => return Err("unknown provider operation".into()),
        }
        if req.query.len() > 512 || req.offset > MAX_FILE as usize || !matches!(req.view.as_str(), "" | "grid" | "table") {
            return Err("invalid query, offset or view".into());
        }
        let browser = req.tool == "files";
        let (page, mut item, source) = match req.tool.as_str() {
            "files" => files(&self.root, &req)?,
            "data" => {
                let mut selected = Item::open(&self.root, &req, req.path.clone(), self.index.as_ref())?;
                let page = data::read(&req, &mut selected, &mut self.index)?;
                let source = selected.source.clone();
                (page, Some(selected), source)
            }
            _ => return Err("unknown tool".into()),
        };
        let selected = page.selected(&req);
        let mut pin = String::new();
        let mut actions = vec!["filter"];
        if let Some(selected_item) = &item {
            selected_item.current(&self.root, &req.host)?;
            if let Some(row) = page.rows.get(selected as usize) {
                let identity = (&req.tool, &req.host, &req.path, &req.query, req.offset, selected,
                    &selected_item.target, &selected_item.source, &page.columns, row);
                pin = hex::encode(Sha256::digest(serde_json::to_vec(&identity)?));
            }
            if browser {
                actions.push("open");
                if selected_item.meta.is_file() {
                    actions.push("copy");
                }
            }
        }
        if req.op != "render" {
            if pin.is_empty() || req.selected != selected || req.pin.as_deref() != Some(pin.as_str()) {
                return Err(STALE.into());
            }
            if req.op == "copy" {
                if !browser {
                    return Err("copy requires a Files selection".into());
                }
                return item.as_mut().ok_or(STALE)?.copy(&self.root, &req);
            }
        }
        let more = req.offset + page.rows.len() < page.total;
        if more { actions.push("next"); }
        if req.offset != 0 { actions.push("prev"); }
        if browser && !req.path.is_empty() { actions.push("up"); }
        let title = if browser {
            if req.path.is_empty() { "Files".into() } else { format!("Files · {}", display(&req.path, 512)) }
        } else {
            format!("Data · {}", display(split(&req.path)?.1, 1024))
        };
        let current = item.as_ref();
        let target = current.map_or("", |s| s.target.as_str());
        let directory = current.is_some_and(|s| s.meta.is_dir());
        let detail = format!("{} · {}–{} of {}", page.detail,
            if page.rows.is_empty() { 0 } else { req.offset + 1 },
            if page.rows.is_empty() { 0 } else { req.offset + page.rows.len() }, page.total);
        Ok(json!({"type":"table", "tool":req.tool, "host":req.host, "title":title,
            "path":req.path, "query":req.query, "view":if req.view.is_empty() { "table" } else { &req.view },
            "columns":page.columns, "rows":page.rows, "selected":selected, "offset":req.offset,
            "more":more, "pageSize":PAGE, "total":page.total, "actions":actions, "detail":detail,
            "target":target, "directory":directory, "pin":pin, "source":source,
            "mime":if directory || target.is_empty() { "" } else { mime(target) },
            "bytes":current.filter(|s|s.meta.is_file()).map(|s|s.meta.len())
        }))
    }
}

fn serve(root: &Path) -> Result<()> {
    let mut provider = Provider { root: directory(root)?, index: None };
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut frame = Vec::new();
    loop {
        frame.clear();
        if input.by_ref().take(MAX_REQUEST + 1).read_until(b'\n', &mut frame)? == 0 {
            return Ok(());
        }
        let reply = if frame.len() as u64 > MAX_REQUEST {
            if !frame.ends_with(b"\n") { input.skip_until(b'\n')?; }
            json!({"error":"oversize provider request"})
        } else {
            serde_json::from_slice(&frame).map_err(Into::into)
                .and_then(|req| provider.handle(req))
                .unwrap_or_else(|e| json!({"error":display(&e.to_string(), 512)}))
        };
        writeln!(output, "{reply}")?;
        output.flush()?;
    }
}

pub fn run(root: &Path) -> Result<(), String> {
    serve(root).map_err(|e| e.to_string())
}
