//! Splice a validated flat string table without reformatting the draft.
use super::{error, model::bindings::canonical, store};
use std::borrow::Borrow;
use std::collections::BTreeMap;
use std::io;
use std::ops::Range;
use toml::de::DeTable;

#[derive(Clone, Copy)]
pub(super) enum Section {
    Bindings,
    ListKeys,
}

impl Section {
    fn name(self) -> &'static str {
        match self {
            Self::Bindings => "bindings",
            Self::ListKeys => "list_keys",
        }
    }
}

pub(super) struct Entry<'a> {
    pub start: usize,
    pub key: String,
    pub value: &'a str,
    span: Range<usize>,
}

enum Form {
    Absent,
    Table(usize),
    Dotted(usize),
    Inline(usize),
}

pub(super) struct Document<'a> {
    pub entries: Vec<Entry<'a>>,
    section: Section,
    form: Form,
}

fn dotted_start(source: &str, at: usize) -> usize {
    let line = source[..at].rsplit('\n').next().unwrap();
    at - line.trim_start_matches(['\u{feff}', ' ', '\t']).len()
}

// Use the validated parser's byte ranges. A section lookalike inside a
// comment or a multiline string is not an edit location.
pub(super) fn document<'a>(
    source: &str,
    root: &'a DeTable<'_>,
    section: Section,
) -> io::Result<Document<'a>> {
    let name = section.name();
    let Some((key, node)) = root.iter().find(|(k, _)| k.get_ref() == name) else {
        return Ok(Document {
            entries: vec![],
            section,
            form: Form::Absent,
        });
    };
    let header = key.span();
    let tail = source[header.end..].trim_start();
    let form = if tail.starts_with(']') {
        let end = source[header.end..]
            .find('\n')
            .map_or(source.len(), |n| header.end + n + 1);
        Form::Table(end)
    } else if tail.starts_with('.') {
        // Insert before any indentation, but never before a leading UTF-8 BOM.
        let line = source[..header.start].rsplit('\n').next().unwrap();
        Form::Dotted(header.start - line.trim_start_matches('\u{feff}').len())
    } else if let Some(tail) = tail.strip_prefix('=')
        && let Some(rest) = tail.trim_start().strip_prefix('{')
    {
        Form::Inline(source.len() - rest.len())
    } else {
        return Err(error(format!("cannot locate {name} section")));
    };
    let fields = node.get_ref().as_table().unwrap();
    let mut entries = Vec::with_capacity(fields.len());
    for (key, value) in fields.iter() {
        let mut start = key.span().start;
        if matches!(form, Form::Dotted(_)) {
            start = dotted_start(source, start);
        }
        entries.push(Entry {
            key: match section {
                Section::Bindings => canonical(key.get_ref()).map_err(error)?,
                Section::ListKeys => key.get_ref().to_string(),
            },
            value: value.get_ref().as_str().unwrap(),
            start,
            span: value.span(),
        });
    }
    entries.sort_by_key(|e| e.start);
    Ok(Document {
        entries,
        section,
        form,
    })
}

fn comma(source: &str, start: usize) -> Option<usize> {
    let mut rest = source[start..].trim_start();
    while rest.starts_with('#') {
        rest = rest.split_once('\n')?.1.trim_start();
    }
    rest.starts_with(',').then_some(source.len() - rest.len())
}

// Remove one optional setting, not its header, comments or neighboring
// fields. The caller re-resolves the result against the expected intent.
pub(super) fn without_field(
    source: &str,
    table: &toml::Spanned<toml::de::DeValue<'_>>,
    name: &str,
) -> io::Result<String> {
    let fields = table.get_ref().as_table().unwrap();
    let (key, value) = fields.iter().find(|(k, _)| k.get_ref() == name).unwrap();
    let mut start = key.span().start;
    let end = value.span().end;
    let mut changes = Vec::new();
    match source.as_bytes()[table.span().start] {
        b'{' => {
            if let Some(i) = comma(source, end) {
                changes.push((i..i + 1, String::new()));
            } else if let Some(i) = fields
                .iter()
                .map(|(_, v)| v.span().end)
                .filter(|&pos| pos < start)
                .max()
                .and_then(|pos| comma(source, pos))
            {
                changes.push((i..i + 1, String::new()));
            }
        }
        b'[' => {}
        _ => start = dotted_start(source, start),
    }
    changes.push((start..end, String::new()));
    changes.sort_by_key(|c| c.0.start);
    splice(source, changes)
}

pub(super) fn rewrite<K: Ord + Borrow<str>, V: AsRef<str>>(
    source: &str,
    doc: &Document<'_>,
    mut desired: BTreeMap<K, V>,
) -> io::Result<String> {
    let newline = if source.contains("\r\n") {
        "\r\n"
    } else {
        "\n"
    };
    let inline = matches!(doc.form, Form::Inline(_));
    let mut changes = Vec::new();
    let mut retained = false;
    let last = if inline {
        doc.entries
            .iter()
            .rposition(|e| desired.contains_key(e.key.as_str()))
    } else {
        None
    };
    for (index, entry) in doc.entries.iter().enumerate() {
        let keep = desired.remove(entry.key.as_str());
        if let Some(value) = &keep {
            retained = true;
            let value = value.as_ref();
            if value != entry.value {
                changes.push((entry.span.clone(), format!("\"{value}\"")));
            }
        } else {
            changes.push((entry.start..entry.span.end, String::new()));
        }
        if inline
            && (keep.is_none() || last == Some(index) && index + 1 < doc.entries.len())
            && let Some(i) = comma(source, entry.span.end)
        {
            changes.push((i..i + 1, String::new()));
        }
    }
    if !desired.is_empty() {
        let mut additions = String::new();
        let at = match doc.form {
            Form::Absent => {
                if !source.ends_with('\n') {
                    additions.push_str(newline);
                }
                additions.push('[');
                additions.push_str(doc.section.name());
                additions.push(']');
                additions.push_str(newline);
                source.len()
            }
            Form::Table(at) => {
                if !source[..at].ends_with('\n') {
                    additions.push_str(newline);
                }
                at
            }
            Form::Dotted(at) | Form::Inline(at) => at,
        };
        for (key, value) in desired {
            if matches!(doc.form, Form::Dotted(_)) {
                additions.push_str(doc.section.name());
                additions.push('.');
            }
            if inline && !additions.is_empty() {
                additions.push_str(", ");
            }
            // Canonical chords contain only printable ASCII. JSON escapes for
            // quotes and backslashes are also valid TOML basic string escapes.
            let key: &str = key.borrow();
            match doc.section {
                Section::Bindings => additions.push_str(&serde_json::to_string(key)?),
                Section::ListKeys => additions.push_str(key),
            }
            additions.push_str(" = \"");
            additions.push_str(value.as_ref());
            additions.push('"');
            if !inline {
                additions.push_str(newline);
            }
        }
        if inline && retained {
            additions.push_str(", ");
        }
        changes.insert(0, (at..at, additions));
    }
    splice(source, changes)
}

pub(super) fn splice(source: &str, changes: Vec<(Range<usize>, String)>) -> io::Result<String> {
    let mut size = source.len();
    let mut start = 0;
    for (range, text) in &changes {
        if start > range.start {
            return Err(error("overlapping profile edits"));
        }
        size = size - range.len() + text.len();
        start = range.end;
    }
    if size > store::LIMIT as usize {
        return Err(error("edited profile exceeds 256 KiB"));
    }
    let mut output = String::with_capacity(size);
    start = 0;
    for (range, text) in changes {
        output.push_str(&source[start..range.start]);
        output.push_str(&text);
        start = range.end;
    }
    output.push_str(&source[start..]);
    Ok(output)
}
