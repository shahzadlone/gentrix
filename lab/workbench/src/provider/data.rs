use super::{Item, PAGE, Page, Request, Result, display, matches, mime, stamp};
use csv::{Reader, ReaderBuilder, StringRecord};
use serde_json::Value;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Take};

const MAX_RECORD: u64 = 64 << 10;
const MAX_ROWS: usize = 1_000_000;
const MAX_COLUMNS: usize = 32;
const MAX_DOCUMENT: u64 = 2 << 20;
const HEX_WIDTH: usize = 16;

// One compact index for the active projection, not one decoded table per pane.
// Every byte position is a logical record boundary reported by the CSV parser.
pub(super) struct Index {
    host: String,
    path: String,
    stamp: [u64; 7],
    pub(super) source: String,
    query: String,
    header: Vec<String>,
    positions: Vec<u32>,
}

impl Index {
    pub(super) fn matches_file(&self, req: &Request, item: &Item) -> bool {
        self.host == req.host && self.path == item.target && self.stamp == stamp(&item.meta)
    }

    fn build(req: &Request, item: &Item, delimiter: u8) -> Result<Self> {
        let mut reader = records(&item.file, 0, delimiter)?;
        let mut row = StringRecord::new();
        if !next_record(&mut reader, &mut row)? {
            return Err("table has no header record".into());
        }
        if row.len() > MAX_COLUMNS {
            return Err("table exceeds 32 columns".into());
        }
        let header = row.iter().map(|field| display(field, 256)).collect();
        let mut positions = Vec::new();
        let query = req.query.to_lowercase();
        let mut count = 0;
        while next_record(&mut reader, &mut row)? {
            count += 1;
            if count > MAX_ROWS {
                return Err("table exceeds 1,000,000 records".into());
            }
            if query.is_empty() || row.iter().any(|s| matches(s, &query)) {
                // The provider's file limit is smaller than u32::MAX.
                positions.push(row.position().unwrap().byte() as u32);
            }
        }
        Ok(Self {
            host: req.host.clone(), path: req.path.clone(), stamp: stamp(&item.meta),
            source: item.source.clone(), query: req.query.clone(), header, positions,
        })
    }

    fn page(&self, req: &Request, file: &File, delimiter: u8) -> Result<Page> {
        let mut page = Page::new(&[], if delimiter == b',' { "CSV" } else { "TSV" });
        page.columns.clone_from(&self.header);
        page.total = self.positions.len();
        let Some(&start) = self.positions.get(req.offset) else { return Ok(page) };
        let mut base = start as u64;
        let mut reader = records(file, base, delimiter)?;
        let mut row = StringRecord::new();
        for &pos in self.positions.iter().skip(req.offset).take(PAGE) {
            // Consecutive rows share the reader buffer. Sparse matches jump
            // directly to their own offsets without re-scanning skipped rows.
            if base + reader.position().byte() != pos as u64 {
                base = pos as u64;
                reader = records(file, base, delimiter)?;
            }
            if !next_record(&mut reader, &mut row)? || row.len() != self.header.len() {
                return Err(super::STALE.into());
            }
            page.rows.push(row.iter().map(|field| display(field, 256)).collect());
        }
        Ok(page)
    }
}

fn records(mut file: &File, at: u64, delimiter: u8) -> Result<Reader<Take<&File>>> {
    file.seek(SeekFrom::Start(at))?;
    Ok(ReaderBuilder::new().has_headers(false).delimiter(delimiter)
        .from_reader(file.take(MAX_RECORD + 1)))
}

fn next_record(reader: &mut Reader<Take<&File>>, row: &mut StringRecord) -> Result<bool> {
    // A size check only *after* read_record would allow a single quoted field
    // to allocate the entire file. Limit additional input before every decode.
    let start = reader.position().byte();
    reader.get_mut().set_limit(MAX_RECORD + 1);
    let present = reader.read_record(row)?;
    if reader.position().byte() - start > MAX_RECORD {
        return Err("table record exceeds 64 KiB".into());
    }
    Ok(present)
}

// Collect just the visible window while counting matches in a bounded document.
struct Window<'a> {
    offset: usize,
    query: String,
    page: &'a mut Page,
}

impl Window<'_> {
    fn include(&mut self, cells: &[&str]) -> bool {
        if !cells.iter().any(|s| matches(s, &self.query)) {
            return false;
        }
        self.page.total += 1;
        self.page.total > self.offset && self.page.rows.len() < PAGE
    }

    fn visit(&mut self, pointer: &mut String, node: &Value) {
        let len = pointer.len();
        let number_text;
        let (kind, value) = match node {
            Value::Array(items) if !items.is_empty() => {
                for (index, child) in items.iter().enumerate() {
                    pointer.push('/');
                    pointer.push_str(&index.to_string());
                    self.visit(pointer, child);
                    pointer.truncate(len);
                }
                return;
            }
            Value::Object(items) if !items.is_empty() => {
                for (key, child) in items {
                    pointer.push('/');
                    for c in key.chars() {
                        match c {
                            '~' => pointer.push_str("~0"),
                            '/' => pointer.push_str("~1"),
                            _ => pointer.push(c),
                        }
                    }
                    self.visit(pointer, child);
                    pointer.truncate(len);
                }
                return;
            }
            Value::Array(_) => ("array", "[]"),
            Value::Object(_) => ("object", "{}"),
            Value::String(s) => ("string", s.as_str()),
            Value::Bool(true) => ("boolean", "true"),
            Value::Bool(false) => ("boolean", "false"),
            Value::Number(number) => {
                number_text = number.to_string();
                ("number", number_text.as_str())
            }
            Value::Null => ("null", "null"),
        };
        if self.include(&[pointer, kind, value]) {
            self.page.rows.push(vec![display(pointer, 1024), kind.into(), display(value, 1024)]);
        }
    }
}

fn hex_page(req: &Request, item: &mut Item) -> Result<Page> {
    let mut page = Page::new(&["Offset", "Hex", "ASCII"], "Binary · hex");
    let filter = !req.query.is_empty();
    if filter && item.meta.len() > MAX_DOCUMENT {
        return Err("hex filtering is limited to 2 MiB".into());
    }
    let start = if filter { 0 } else { req.offset * HEX_WIDTH };
    let available = (item.meta.len() as usize).saturating_sub(start);
    let mut bytes = vec![0; if filter { available } else { available.min(HEX_WIDTH * PAGE) }];
    item.file.seek(SeekFrom::Start(start as u64))?;
    item.file.read_exact(&mut bytes)?;
    if !filter {
        page.total = start / HEX_WIDTH;
    }
    let mut window = Window { offset: req.offset, query: req.query.to_lowercase(), page: &mut page };
    for (i, chunk) in bytes.chunks(HEX_WIDTH).enumerate() {
        let offset = format!("{:08x}", start + i * HEX_WIDTH);
        let hex = hex::encode(chunk);
        let ascii: String = chunk.iter().map(|&b| if b.is_ascii_graphic() || b == b' ' { b as char } else { '.' }).collect();
        if window.include(&[&offset, &hex, &ascii]) {
            window.page.rows.push(vec![offset, hex, ascii]);
        }
    }
    if !filter {
        page.total = (item.meta.len() as usize).div_ceil(HEX_WIDTH);
    }
    Ok(page)
}

pub(super) fn read(req: &Request, item: &mut Item, index: &mut Option<Index>) -> Result<Page> {
    let kind = mime(&item.target);
    if matches!(kind, "text/csv" | "text/tab-separated-values") {
        let delimiter = if kind == "text/csv" { b',' } else { b'\t' };
        if index.as_ref().is_none_or(|i| i.source != item.source || i.query != req.query) {
            *index = Some(Index::build(req, item, delimiter)?);
        }
        return index.as_ref().unwrap().page(req, &item.file, delimiter);
    }
    if kind == "application/octet-stream" {
        return hex_page(req, item);
    }
    if item.meta.len() > MAX_DOCUMENT {
        return Err("text and JSON documents are limited to 2 MiB".into());
    }
    let mut bytes = vec![0; item.meta.len() as usize];
    item.file.read_exact(&mut bytes)?;
    let mut page = if kind == "application/json" {
        Page::new(&["JSON Pointer", "Type", "Value"], "JSON")
    } else {
        Page::new(&["Line", "Text"], "Text")
    };
    let mut window = Window { offset: req.offset, query: req.query.to_lowercase(), page: &mut page };
    if kind == "application/json" {
        window.visit(&mut String::new(), &serde_json::from_slice(&bytes)?);
    } else if let Ok(text) = std::str::from_utf8(&bytes) {
        for (i, line) in text.lines().enumerate() {
            if window.include(&[line]) {
                window.page.rows.push(vec![(i + 1).to_string(), display(line, 1024)]);
            }
        }
    } else {
        return hex_page(req, item);
    }
    Ok(page)
}
