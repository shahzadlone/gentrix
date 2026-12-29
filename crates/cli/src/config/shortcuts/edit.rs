use super::{ACTIONS, Active, Selection, canonical, error, resolve, store};
use crate::config::model::bindings::check_removals;
use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::ops::Range;
use toml::de::DeTable;

pub(super) struct Entry {
    pub line: usize,
    pub chord: String,
    pub action: String,
    start: usize,
    value: Range<usize>,
}

enum Form {
    Absent,
    Table(usize),
    Dotted(usize),
    Inline(usize),
}

pub(super) struct Document {
    pub entries: Vec<Entry>,
    form: Form,
}

fn line_start(source: &str, at: usize) -> usize {
    source[..at].rfind('\n').map_or(0, |i| i + 1)
}

// Use the validated parser's byte ranges. In particular, a [bindings]
// lookalike inside a comment or a multiline string is not a section.
pub(super) fn document(source: &str) -> io::Result<Document> {
    let doc = DeTable::parse(source).map_err(|_| error("invalid TOML profile"))?;
    let Some((key, node)) = doc
        .get_ref()
        .iter()
        .find(|(k, _)| k.get_ref() == "bindings")
    else {
        return Ok(Document {
            entries: vec![],
            form: Form::Absent,
        });
    };
    let section = key.span();
    let tail = source[section.end..].trim_start();
    let form = if tail.starts_with(']') {
        let end = source[section.end..]
            .find('\n')
            .map_or(source.len(), |n| section.end + n + 1);
        Form::Table(end)
    } else if tail.starts_with('.') {
        Form::Dotted(line_start(source, section.start))
    } else if let Some(tail) = tail.strip_prefix('=')
        && let Some(rest) = tail.trim_start().strip_prefix('{')
    {
        Form::Inline(source.len() - rest.len())
    } else {
        return Err(error(
            "cannot locate bindings section; no shortcuts changed",
        ));
    };
    let mut entries = Vec::new();
    let fields = node
        .get_ref()
        .as_table()
        .ok_or_else(|| error("bindings must be a table"))?;
    for (key, value) in fields.iter() {
        let mut start = key.span().start;
        if matches!(form, Form::Dotted(_)) {
            start = line_start(source, start);
        }
        entries.push(Entry {
            line: 0,
            chord: canonical(key.get_ref()).map_err(error)?,
            action: value
                .get_ref()
                .as_str()
                .ok_or_else(|| error("invalid binding action"))?
                .to_owned(),
            start,
            value: value.span(),
        });
    }
    entries.sort_by_key(|e| e.start);
    let (mut offset, mut line) = (0, 1);
    for entry in &mut entries {
        line += source[offset..entry.start]
            .bytes()
            .filter(|&b| b == b'\n')
            .count();
        offset = entry.start;
        entry.line = line;
    }
    Ok(Document { entries, form })
}

fn comma(source: &str, start: usize) -> Option<usize> {
    let mut rest = source[start..].trim_start();
    while rest.starts_with('#') {
        rest = rest.split_once('\n')?.1.trim_start();
    }
    rest.starts_with(',').then_some(source.len() - rest.len())
}

fn rewrite(
    source: &str,
    doc: &Document,
    mut desired: BTreeMap<String, String>,
) -> io::Result<String> {
    let newline = if source.contains("\r\n") {
        "\r\n"
    } else {
        "\n"
    };
    let inline = matches!(doc.form, Form::Inline(_));
    let mut changes = Vec::new();
    let mut retained = 0;
    for entry in &doc.entries {
        if let Some(action) = desired.remove(&entry.chord) {
            retained += 1;
            if action != entry.action {
                changes.push((entry.value.clone(), format!("\"{action}\"")));
            }
        } else {
            changes.push((entry.start..entry.value.end, String::new()));
            if inline && let Some(i) = comma(source, entry.value.end) {
                changes.push((i..i + 1, String::new()));
            }
        }
    }
    if !desired.is_empty() {
        let mut additions = String::new();
        let at = match doc.form {
            Form::Absent => {
                if !source.ends_with('\n') {
                    additions.push_str(newline);
                }
                additions.push_str("[bindings]");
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
        for (key, action) in desired {
            if matches!(doc.form, Form::Dotted(_)) {
                additions.push_str("bindings.");
            }
            if inline && !additions.is_empty() {
                additions.push_str(", ");
            }
            // Canonical chords contain only printable ASCII. JSON escapes for
            // quotes and backslashes are also valid TOML basic string escapes.
            additions.push_str(&serde_json::to_string(&key)?);
            additions.push_str(" = \"");
            additions.push_str(&action);
            additions.push('"');
            if !inline {
                additions.push_str(newline);
            }
        }
        if inline && retained != 0 {
            additions.push_str(", ");
        }
        changes.insert(0, (at..at, additions));
    }
    let mut output = String::with_capacity(source.len());
    let mut start = 0;
    for (range, text) in changes {
        if start > range.start {
            return Err(error("overlapping binding edits"));
        }
        output.push_str(&source[start..range.start]);
        output.push_str(&text);
        start = range.end;
    }
    output.push_str(&source[start..]);
    Ok(output)
}

pub(super) fn stage(source: &str, mode: &str, rows: Vec<Selection>) -> io::Result<Active> {
    if source.len() > store::LIMIT as usize {
        return Err(error("profile exceeds 256 KiB"));
    }
    if rows.len() > 512 {
        return Err(error("at most 512 shortcut rows"));
    }
    match mode {
        "merge" | "replace" if !rows.is_empty() => (),
        "reset" if rows.is_empty() => (),
        _ => {
            return Err(error(
                "select shortcuts to merge or replace, or use reset without rows",
            ));
        }
    }
    let mut prior = resolve(source)?;
    let doc = document(source)?;
    let mut desired = BTreeMap::new();
    if mode == "merge" {
        let new_leader = rows.iter().any(|r| r.action == "leader");
        for entry in &doc.entries {
            if !new_leader || entry.action != "leader" {
                desired.insert(entry.chord.clone(), entry.action.clone());
            }
        }
    }
    let mut selected = BTreeSet::new();
    let mut removals = Vec::new();
    for (i, row) in rows.into_iter().enumerate() {
        let number = i + 1;
        let chord =
            canonical(&row.chord).map_err(|why| error(format!("selection {number}: {why}")))?;
        if !selected.insert(chord.clone()) {
            return Err(error(format!(
                "selection {number}: duplicate shortcut {chord}"
            )));
        }
        if row.action == "remove" {
            desired.remove(&chord);
            removals.push(chord);
        } else if ACTIONS.contains(&row.action.as_str()) {
            desired.insert(chord, row.action);
        } else {
            return Err(error(format!(
                "selection {number}: choose a supported action"
            )));
        }
    }
    if !removals.is_empty() {
        let leader = desired
            .iter()
            .find(|(_, action)| action.as_str() == "leader")
            .map_or("ctrl+space", |(key, _)| key.as_str());
        check_removals(leader, desired.keys().chain(&removals).map(String::as_str))
            .map_err(error)?;
    }
    let updated = rewrite(source, &doc, desired)?;
    if updated.len() > store::LIMIT as usize {
        return Err(error("edited profile exceeds 256 KiB"));
    }
    let value = resolve(&updated)?;
    prior.intent["bindings"] = value.intent["bindings"].clone();
    if prior.intent != value.intent {
        return Err(error("edit would change unrelated settings"));
    }
    Ok(Active {
        source: updated,
        value,
        warning: None,
    })
}
