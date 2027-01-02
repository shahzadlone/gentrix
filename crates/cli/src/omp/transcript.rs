//! Index an exact OMP v3 JSONL snapshot. Neither a session link nor any
//! message payload is a reference to follow.
use gentrix_local::project::files::{display_control, hash};
use gentrix_protocol::Refusal;
use serde::{
    Deserialize, Deserializer, Serialize,
    de::{Error, SeqAccess, Visitor},
};
use serde_json::{Value, json, value::RawValue};
use sha2::{Digest, Sha256};
use std::{borrow::Cow, collections::HashMap, fmt};

const MAX_ENTRIES: usize = 100_000;
const MAX_HEADS: usize = 512;
const PAGE_ENTRIES: usize = 24;
// Reserve 64 KiB for two maximally escaped 4096-byte paths and the
// bounded metadata of the source, head, cursor and 24 items.
const PAGE_TEXT: usize = (1536 - 64) << 10;

#[derive(Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(super) struct Source {
    pub path: String,
    pub session: String,
    pub cwd: String,
    pub started: String,
    pub identity: String,
    pub version: String,
}

#[derive(Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(super) struct Head {
    pub leaf: String,
    pub at: String,
    pub entries: usize,
}

// Serde structs also accept positional arrays. Require actual objects at
// every boundary, especially before interpreting role or block type.
fn object<'a, T: Deserialize<'a>>(raw: &'a str) -> Result<T, Refusal> {
    if !raw.trim_start().starts_with('{') {
        return Err(Refusal::Invalid);
    }
    serde_json::from_str(raw).map_err(|_| Refusal::Invalid)
}

fn hex(b: u8) -> bool {
    b.is_ascii_hexdigit() && !b.is_ascii_uppercase()
}

fn uuid(id: &str) -> bool {
    id.len() == 36
        && id.bytes().enumerate().all(|(i, b)| match i {
            8 | 13 | 18 | 23 => b == b'-',
            _ => hex(b),
        })
}

fn timestamp(s: &str) -> bool {
    // The TOML offset datetime parser already checks RFC 3339 calendar
    // and clock ranges. Require the full, zoned form rather than local time.
    (20..=35).contains(&s.len())
        && s.as_bytes()[10] == b'T'
        && s.as_bytes()[16] == b':'
        && s.parse::<toml::value::Datetime>()
            .is_ok_and(|dt| dt.offset.is_some())
}

#[derive(Deserialize)]
struct Tag<'a> {
    r#type: &'a str,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Title<'a> {
    v: u32,
    title: &'a RawValue,
    source: Option<&'a str>,
    updated_at: &'a str,
    pad: &'a RawValue,
}

#[derive(Deserialize)]
struct Header<'a> {
    r#type: &'a str,
    version: Option<u32>,
    id: &'a str,
    timestamp: &'a str,
    cwd: &'a RawValue,
}

// A missing activeLeafId selects this record. An explicit null clears it.
fn present<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<T>, D::Error> {
    T::deserialize(d).map(Some)
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Record<'a> {
    r#type: &'a str,
    id: &'a str,
    #[serde(borrow, deserialize_with = "Option::deserialize")]
    parent_id: Option<&'a str>,
    timestamp: &'a str,
    #[serde(borrow, default, deserialize_with = "present")]
    active_leaf_id: Option<Option<&'a str>>,
    #[serde(borrow)]
    message: Option<&'a RawValue>,
}

#[derive(Deserialize)]
struct Message<'a> {
    role: &'a str,
    #[serde(borrow)]
    content: Option<&'a RawValue>,
    #[serde(default)]
    synthetic: bool,
}

impl<'a> Record<'a> {
    fn body(&self) -> Result<(&'static str, Option<&'a RawValue>), Refusal> {
        let kind = match self.r#type {
            "" | "session" | "title" => return Err(Refusal::Invalid),
            "reset_boundary" => "reset",
            "compaction" => "compaction",
            "branch_summary" => "branch_summary",
            "message" => {
                let message: Message = object(self.message.ok_or(Refusal::Invalid)?.get())?;
                match message.role {
                    "" => return Err(Refusal::Invalid),
                    "user" | "assistant" if !message.synthetic => {
                        let content = message.content.ok_or(Refusal::Invalid)?;
                        // Validate all visible envelopes even off-branch,
                        // without decoding or retaining their text.
                        Inline::default().parse(content)?;
                        let role = if message.role == "user" {
                            "user"
                        } else {
                            "assistant"
                        };
                        return Ok((role, Some(content)));
                    }
                    "toolResult" | "tool" => "tool",
                    _ => "other",
                }
            }
            _ => "other",
        };
        Ok((kind, None))
    }
}

struct Entry<'a> {
    id: &'a str,
    at: &'a str,
    line: &'a str,
    parent: Option<usize>,
    depth: usize,
    tip: bool,
    kind: &'static str,
    content: Option<&'a RawValue>,
}

impl Entry<'_> {
    fn head(&self) -> Head {
        Head {
            leaf: self.id.into(),
            at: self.at.into(),
            entries: self.depth,
        }
    }
}

pub(super) struct Transcript<'a> {
    pub source: Source,
    pub tail_bytes: usize,
    header: &'a str,
    entries: Vec<Entry<'a>>,
    ids: HashMap<&'a str, usize>,
    active: Option<&'a str>,
}

// Only a final object that runs out of input before LF qualifies. A complete
// object (even without LF), bad syntax and an invalid middle line must go
// through ordinary validation. A write may have stopped within a UTF-8 scalar.
fn fragment(bytes: &[u8]) -> usize {
    let Some(start) = bytes.iter().rposition(|&b| b == b'\n') else {
        return 0;
    };
    let tail = &bytes[start + 1..];
    if !tail.starts_with(b"{") || tail.iter().any(|&b| b < b' ' && b != b'\t') {
        return 0;
    }
    let text = match std::str::from_utf8(tail) {
        Ok(text) => text,
        Err(e) if e.error_len().is_none() => std::str::from_utf8(&tail[..e.valid_up_to()]).unwrap(),
        Err(_) => return 0,
    };
    if serde_json::from_str::<&RawValue>(text).is_err_and(|e| e.is_eof()) {
        tail.len()
    } else {
        0
    }
}

impl<'a> Transcript<'a> {
    pub fn parse(
        path: &str,
        bytes: &'a [u8],
        dev: u64,
        ino: u64,
        birth: (u64, u32),
        saved_branch: bool,
    ) -> Result<Self, Refusal> {
        // Version below always covers the entire file including omitted bytes.
        let tail_bytes = if saved_branch { fragment(bytes) } else { 0 };
        let text = std::str::from_utf8(&bytes[..bytes.len() - tail_bytes])
            .map_err(|_| Refusal::Invalid)?;
        let mut lines = text.split_terminator('\n');
        let mut header = lines.next().ok_or(Refusal::Invalid)?;
        if object::<Tag>(header)?.r#type == "title" {
            let slot: Title = object(header)?;
            if slot.v != 1 {
                return Err(Refusal::Unsupported);
            }
            if !slot.title.get().starts_with('"')
                || !slot.pad.get().starts_with('"')
                || !timestamp(slot.updated_at)
                || !matches!(slot.source, None | Some("auto" | "user"))
            {
                return Err(Refusal::Invalid);
            }
            header = lines.next().ok_or(Refusal::Invalid)?;
        }
        let h: Header = object(header)?;
        if h.r#type != "session" {
            return Err(Refusal::Invalid);
        }
        if h.version != Some(3) {
            return Err(Refusal::Unsupported);
        }
        if !uuid(h.id) || !timestamp(h.timestamp) || !h.cwd.get().starts_with('"') {
            return Err(Refusal::Invalid);
        }
        if path.len() > 4096 || h.cwd.get().len() > 6 * 4096 + 2 {
            return Err(Refusal::Exhausted);
        }
        let cwd: String = serde_json::from_str(h.cwd.get()).map_err(|_| Refusal::Invalid)?;
        if !cwd.starts_with('/') || cwd.chars().any(display_control) {
            return Err(Refusal::Invalid);
        }
        if cwd.len() > 4096 {
            return Err(Refusal::Exhausted);
        }
        let identity = hash(("omp.v1.identity", dev, ino, birth, h.id, &cwd, h.timestamp))?;
        let source = Source {
            path: path.into(),
            session: h.id.into(),
            cwd,
            started: h.timestamp.into(),
            version: format!("sha256:{:x}", Sha256::digest(bytes)),
            identity,
        };
        let mut entries: Vec<Entry> = Vec::new();
        let mut ids = HashMap::new();
        let mut active = None;
        for line in lines {
            if entries.len() == MAX_ENTRIES {
                return Err(Refusal::Exhausted);
            }
            let record: Record = object(line)?;
            // OMP generates short IDs, falling back to a full hex Snowflake
            // if repeated short candidates collide.
            if !matches!(record.id.len(), 8 | 16)
                || !record.id.bytes().all(hex)
                || !timestamp(record.timestamp)
            {
                return Err(Refusal::Invalid);
            }
            // Resolve only backwards: even a self-reference cannot bind.
            let parent = record
                .parent_id
                .map(|id| ids.get(id).copied().ok_or(Refusal::Invalid))
                .transpose()?;
            if ids.insert(record.id, entries.len()).is_some() {
                return Err(Refusal::Invalid);
            }
            active = record.active_leaf_id.unwrap_or(Some(record.id));
            if active.is_some_and(|id| !ids.contains_key(id)) {
                return Err(Refusal::Invalid);
            }
            let depth = parent.map_or(1, |i| {
                entries[i].tip = false;
                entries[i].depth + 1
            });
            let (kind, content) = record.body()?;
            entries.push(Entry {
                id: record.id,
                at: record.timestamp,
                line,
                parent,
                depth,
                tip: true,
                kind,
                content,
            });
        }
        let parsed = Self {
            source,
            tail_bytes,
            header,
            entries,
            ids,
            active,
        };
        if parsed.tips().count() > MAX_HEADS {
            return Err(Refusal::Exhausted);
        }
        Ok(parsed)
    }

    fn tips(&self) -> impl Iterator<Item = &Entry<'a>> {
        self.entries
            .iter()
            .filter(|e| e.tip || Some(e.id) == self.active)
    }

    pub fn scan(&self) -> Result<Value, Refusal> {
        let heads: Vec<_> = self.tips().map(Entry::head).collect();
        Ok(json!({"source": self.source, "active": self.active, "heads": heads}))
    }

    fn chain(&self, leaf: &str) -> Result<impl Iterator<Item = &Entry<'a>>, Refusal> {
        let index = *self.ids.get(leaf).ok_or(Refusal::Missing)?;
        Ok(std::iter::successors(Some(&self.entries[index]), |entry| {
            entry.parent.map(|i| &self.entries[i])
        }))
    }

    pub fn select(&self, leaf: &str) -> Result<(Head, String), Refusal> {
        let mut chain = self.chain(leaf)?.peekable();
        let head = chain.peek().ok_or(Refusal::Missing)?.head();
        // Exact header and leaf-to-root records, framed even if the final
        // line had no LF. The mutable title slot and siblings are not ancestry.
        let mut cut = Sha256::new_with_prefix(b"gentrix.v1.omp-cut\0");
        cut.update(self.header.as_bytes());
        for entry in chain {
            cut.update(b"\n");
            cut.update(entry.line.as_bytes());
        }
        Ok((head, format!("sha256:{:x}", cut.finalize())))
    }

    pub fn page(
        &self,
        (head, cut): (Head, String),
        before: Option<&str>,
    ) -> Result<Value, Refusal> {
        let mut chain = self.chain(&head.leaf)?.peekable();
        if let Some(id) = before {
            chain.find(|entry| entry.id == id).ok_or(Refusal::Stale)?;
        }
        let mut items = Vec::new();
        let mut remaining = PAGE_TEXT;
        let mut first = None;
        while items.len() < PAGE_ENTRIES {
            let Some(&entry) = chain.peek() else {
                break;
            };
            let mut body = Inline {
                limit: Some(remaining),
                ..Default::default()
            };
            if let Some(content) = entry.content {
                body.parse(content)?;
            } else {
                body.omitted = true;
            }
            if body.size > remaining {
                if items.is_empty() {
                    return Err(Refusal::Exhausted);
                }
                break;
            }
            remaining -= body.size;
            let mut item = json!({
                "id": entry.id, "at": entry.at, "kind": entry.kind, "omitted": body.omitted
            });
            item["text"] = Value::String(body.text);
            items.push(item);
            first = Some(entry.id);
            chain.next();
        }
        items.reverse();
        let earlier = chain.peek().and(first);
        let mut page = json!({"source": self.source, "head": head, "cut": cut, "earlier": earlier});
        page["items"] = Value::Array(items);
        Ok(page)
    }
}

#[derive(Deserialize)]
struct Block<'a> {
    r#type: &'a str,
    #[serde(borrow)]
    text: Option<&'a RawValue>,
}

// Stream the block array; a huge tool payload or many tiny non-text blocks
// must not become a JSON value tree. None means validate only.
#[derive(Default)]
struct Inline {
    limit: Option<usize>,
    size: usize,
    text: String,
    omitted: bool,
}

impl Inline {
    fn parse(&mut self, content: &RawValue) -> Result<(), Refusal> {
        if content.get().starts_with('[') {
            serde_json::Deserializer::from_str(content.get())
                .deserialize_seq(self)
                .map_err(|_| Refusal::Invalid)
        } else {
            self.add(content)
        }
    }

    fn add(&mut self, raw: &RawValue) -> Result<(), Refusal> {
        if !raw.get().starts_with('"') {
            return Err(Refusal::Invalid);
        }
        let Some(limit) = self.limit else {
            return Ok(());
        };
        // Separate inline text blocks even when an omitted block between
        // them has no visible label. Never fuse words into an invented quote.
        if !self.text.is_empty() {
            self.size += 2;
            if self.size <= limit {
                self.text.push('\n');
            }
        }
        // Even a \\uXXXX escape needs at least one byte on output.
        if self.size > limit || raw.get().len() - 2 > 6 * (limit - self.size) {
            self.size = limit + 1;
            return Ok(());
        }
        #[derive(Deserialize)]
        struct Text<'a>(#[serde(borrow)] Cow<'a, str>);
        let Text(text) = serde_json::from_str(raw.get()).map_err(|_| Refusal::Invalid)?;
        // Match serde_json plus print_private's extra terminal-safe escapes.
        self.size += text
            .chars()
            .map(|c| match c {
                '"' | '\\' | '\n' | '\r' | '\t' | '\x08' | '\x0c' => 2,
                _ if display_control(c) => 6,
                _ => c.len_utf8(),
            })
            .sum::<usize>();
        if self.size <= limit {
            if self.text.is_empty() {
                self.text = text.into_owned();
            } else {
                self.text.push_str(&text);
            }
        }
        Ok(())
    }
}

impl<'de> Visitor<'de> for &mut Inline {
    type Value = ();

    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("OMP content blocks")
    }

    fn visit_seq<A: SeqAccess<'de>>(self, mut blocks: A) -> Result<(), A::Error> {
        while let Some(raw) = blocks.next_element::<&RawValue>()? {
            let block: Block = object(raw.get()).map_err(|_| A::Error::custom("invalid block"))?;
            match block.r#type {
                "" => return Err(A::Error::custom("empty block type")),
                "text" => {
                    let text = block.text.ok_or_else(|| A::Error::missing_field("text"))?;
                    self.add(text)
                        .map_err(|_| A::Error::custom("invalid text"))?;
                }
                _ => self.omitted = true,
            }
        }
        Ok(())
    }
}
