//! Explicit client-side executable discovery. A PATH hit is not evidence of
//! a particular application, adapter, signed-in account or running task.
mod presets;

use crate::{Refusal, bounded_request, executable_probe, print_private};
use gentrix_local::project::files::display_control;
use serde::{Deserialize, Serialize};
use std::{env, io, path::Path};

const KNOWN: &[(&str, &str)] = &[
    ("Gents", "gents"),
    ("OMP", "omp"),
    ("Pi", "pi"),
    ("Claude Code", "claude"),
    ("Codex", "codex"),
    ("Gemini CLI", "gemini"),
    ("OpenCode", "opencode"),
];
const MAX_ROOTS: usize = 64;
const MAX_PATH: usize = 4095;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Query {
    command: String,
}

#[derive(Serialize)]
struct Program<'a> {
    name: &'a str,
    command: &'a str,
    status: &'static str,
    path: Option<String>,
    alternatives: usize,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct Report<'a> {
    source: &'static str,
    path_available: bool,
    skipped: usize,
    programs: Vec<Program<'a>>,
}

fn check<'a>(name: &'a str, command: &'a str, roots: &[&Path]) -> Program<'a> {
    let mut row = Program {
        name,
        command,
        status: "missing",
        path: None,
        alternatives: 0,
    };
    if command.starts_with('/') {
        row.status = executable_probe(command).0;
        row.path = (row.status == "executable").then(|| command.to_owned());
        return row;
    }
    if roots.is_empty() {
        row.status = "unavailable";
        return row;
    }
    let mut candidate = String::new();
    for root in roots {
        candidate.clear();
        candidate.push_str(root.to_str().unwrap().trim_end_matches('/'));
        candidate.push('/');
        candidate.push_str(command);
        match executable_probe(&candidate).0 {
            "executable" if row.path.is_some() => row.alternatives += 1,
            "executable" => {
                row.path = Some(std::mem::take(&mut candidate));
                row.status = "executable";
            }
            "unavailable" if row.path.is_none() => row.status = "unavailable",
            "notExecutable" if row.status == "missing" => row.status = "notExecutable",
            _ => (),
        }
    }
    row
}

pub(super) fn source<T: serde::de::DeserializeOwned>() -> Result<T, Refusal> {
    bounded_request(32 << 10)
}

pub(super) fn valid_args(args: &[String]) -> bool {
    args.len() <= 256 && !args.iter().any(|s| s.chars().any(display_control))
}

pub(super) fn inspect(args: &[String]) -> io::Result<()> {
    if args.first().is_some_and(|s| s.starts_with("preset")) {
        return presets::run(args);
    }
    let invalid = || {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "use programs, or programs --stdin with one JSON command name or absolute path (1–4095 UTF-8 bytes, no controls)",
        )
    };
    let custom = match args {
        [] => None,
        [option] if option == "--stdin" => {
            let Query { command } = source().map_err(|_| invalid())?;
            if command.is_empty()
                || command.len() > MAX_PATH
                || command.chars().any(display_control)
                || matches!(command.as_str(), "." | "..")
                || (command.contains('/') && !command.starts_with('/'))
            {
                return Err(invalid());
            }
            Some(command)
        }
        _ => return Err(invalid()),
    };
    let path = env::var_os("PATH");
    let mut roots = Vec::new();
    let mut skipped = 0;
    if let Some(value) = &path
        && !custom.as_ref().is_some_and(|s| s.starts_with('/'))
    {
        // Split before decoding: one non-UTF-8 entry must not erase other roots.
        for raw in value.as_encoded_bytes().split(|&b| b == b':') {
            let Some(root) = std::str::from_utf8(raw).ok().filter(|s| {
                s.starts_with('/') && s.len() <= MAX_PATH && !s.chars().any(display_control)
            }) else {
                skipped += 1;
                continue;
            };
            let root = Path::new(root);
            if roots.contains(&root) {
                continue;
            }
            if roots.len() == MAX_ROOTS {
                skipped += 1;
            } else {
                roots.push(root);
            }
        }
    }
    let programs = match custom.as_deref() {
        Some(command) => vec![check(command, command, &roots)],
        None => KNOWN
            .iter()
            .map(|&(name, command)| check(name, command, &roots))
            .collect(),
    };
    print_private(&Report {
        source: "client",
        path_available: path.is_some(),
        skipped,
        programs,
    })
}
