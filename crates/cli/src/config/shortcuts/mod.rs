//! Importers produce suggestions only. Staging accepts an explicit selection
//! and revalidates the complete edited profile; only config apply can save it.
mod edit;
mod literal;
mod structured;

use super::edit::{Section, document};
use super::model::bindings::{ACTIONS, canonical};
use super::model::parse;
use super::{Active, Source, error, invalid, keyboard, report, resolve, store};
use serde::{Deserialize, Serialize};
use std::io::{self, Read};
use std::path::Path;

#[derive(Serialize)]
struct Row {
    location: String,
    chord: String,
    action: String,
    note: String,
    held: bool,
    selected: bool,
}

struct Rows(Vec<Row>);

fn direct(raw: &str) -> Option<String> {
    canonical(raw).ok().filter(|s| !s.starts_with("leader "))
}

impl Rows {
    fn skip(&mut self, location: impl Into<String>, note: &str) -> io::Result<()> {
        self.add(location, "", "", note, false)
    }

    fn add(
        &mut self,
        location: impl Into<String>,
        chord: &str,
        action: &str,
        note: &str,
        held: bool,
    ) -> io::Result<()> {
        if self.0.len() >= 512 {
            return Err(error("at most 512 shortcut rows; import a smaller excerpt"));
        }
        let mut note = note.to_owned();
        let key = canonical(chord).unwrap_or_else(|reason| {
            if !chord.is_empty() {
                if !note.is_empty() {
                    note.push_str(" · ");
                }
                note.push_str(reason);
            }
            String::new()
        });
        let action = if action == "remove" || ACTIONS.contains(&action) {
            action
        } else {
            ""
        };
        if action.is_empty() && note.is_empty() {
            note.push_str("Unsupported rule · choose a replacement or skip");
        }
        // Never opt into different lifecycle or navigation scopes by default.
        let review = match action {
            "leader.alternate" => Some(
                "Additional prefix · all leaders share the same commands. Check before including.",
            ),
            "tab.close" => Some(keyboard::PARK_REVIEW),
            "tab.recent" => Some(keyboard::RECENT_TAB),
            "pane.close" => Some(keyboard::REMOVE_REVIEW),
            "pane.last" => Some(keyboard::LAST_PANE),
            "resize.mode" => Some(keyboard::RESIZE_MODE),
            _ if action.starts_with("swap.") => Some(keyboard::SWAP_REVIEW),
            "task.next" | "task.previous" => Some(keyboard::TASK_CYCLE),
            _ if keyboard::task_position(action) => Some(keyboard::TASK_POSITION),
            _ if action.starts_with("agent.") => Some(keyboard::AGENT_FOCUS),
            _ => None,
        };
        let held = held || review.is_some();
        if let Some(reason) = review {
            if !note.is_empty() {
                note.push_str(" · ");
            }
            note.push_str(reason);
        }
        self.0.push(Row {
            location: location.into(),
            selected: !held && !key.is_empty() && !action.is_empty(),
            chord: key,
            action: action.into(),
            note,
            held,
        });
        Ok(())
    }
}

fn read(format: &str, source: &str) -> io::Result<()> {
    let mut rows = Rows(Vec::new());
    match format {
        "tmux" => literal::tmux(source, &mut rows)?,
        "rex" => literal::rex(source, &mut rows)?,
        "t3" => structured::t3(source, &mut rows)?,
        "orca" => structured::orca(source, &mut rows)?,
        "herdr" => structured::herdr(source, &mut rows)?,
        "gentrix" => {
            let (_, root) = parse(source)?;
            let (mut offset, mut line) = (0, 1);
            for entry in document(source, root.get_ref(), Section::Bindings)?.entries {
                line += source[offset..entry.start]
                    .bytes()
                    .filter(|&b| b == b'\n')
                    .count();
                offset = entry.start;
                rows.add(format!("Line {line}"), &entry.key, entry.value, "", false)?;
            }
        }
        _ => return Err(invalid()),
    }
    if format == "tmux" {
        let prefix = rows
            .0
            .iter()
            .find(|r| r.action == "leader" && r.selected)
            .map(|r| r.chord.clone())
            .unwrap_or_else(|| "ctrl+b".into());
        for row in &mut rows.0 {
            if row.action == "leader.send" && row.chord.strip_prefix("leader ") == Some(&prefix) {
                row.chord = "leader leader".into();
            }
        }
    }
    let actions: Vec<_> = ACTIONS.iter().copied().chain(["remove"]).collect();
    println!("{}", serde_json::json!({"rows":rows.0, "actions":actions}));
    Ok(())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    chord: String,
    action: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Draft {
    source: String,
    rows: Vec<Selection>,
}

pub(super) fn run(path: &Path, args: &[String]) -> io::Result<()> {
    match args {
        [op, format, input] if op == "read" => read(format, &store::proposal(input)?),
        [op, mode, input] if op == "stage" && input == "-" => {
            // JSON escapes can expand a 256 KiB draft up to sixfold.
            const MAX: u64 = 2 << 20;
            let mut input = Vec::new();
            io::stdin().lock().take(MAX + 1).read_to_end(&mut input)?;
            if input.len() > MAX as usize {
                return Err(error("shortcut request exceeds 2 MiB"));
            }
            let draft: Draft = serde_json::from_slice(&input)
                .map_err(|_| error("expected a JSON draft with source and selected rows"))?;
            let updated = edit::stage(&draft.source, mode, draft.rows)?;
            println!(
                "{}",
                serde_json::json!({"source":updated.source,"keyboard":keyboard::desktop(&updated.value)})
            );
            Ok(())
        }
        [op, mode, rest @ ..] if op == "plan" => {
            let rows = match rest {
                [] if mode == "reset" => Vec::new(),
                [input] if mode == "merge" || mode == "replace" => {
                    serde_json::from_str(&store::proposal(input)?)
                        .map_err(|_| error("expected an array of selected {chord,action} rows"))?
                }
                _ => return Err(invalid()),
            };
            let file = Source::load(path)?;
            let prior = Active::read(&file)?;
            prior.valid()?;
            let updated = edit::stage(&prior.source, mode, rows)?;
            report(&file, &updated, Some((&prior.value, false)))
        }
        _ => Err(invalid()),
    }
}
