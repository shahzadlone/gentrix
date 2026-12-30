//! Device-local onboarding. No workspace, profile, program or session data.
use super::*;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Position {
    Quiet,
    Split,
    Pair,
    Changes,
    Question,
    Source,
    Search,
    Return,
    Shortcuts,
    Harness,
    Remote,
    Bay,
    Done,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "snake_case", deny_unknown_fields)]
enum Guide {
    V1 {
        revision: OperationId,
        position: Position,
    },
}

fn update(args: &[String]) -> io::Result<Value> {
    let record = private::Record::open("guide", 256)?;
    let prior: Option<Guide> = record.read()?;
    let current = match prior {
        Some(Guide::V1 { revision, position }) => json!({"revision":revision, "position":position}),
        None => json!({"revision":"none", "position":"new"}),
    };
    let [set, expected, step] = args else {
        return if args.is_empty() {
            Ok(current)
        } else {
            Err(invalid())
        };
    };
    if set != "set" {
        return Err(invalid());
    }
    if current["revision"] != expected.as_str() {
        return Err(io::Error::other(
            "Guide changed in another window; reopen to resume",
        ));
    }
    let position: Position =
        serde_json::from_value(Value::String(step.clone())).map_err(|_| invalid())?;
    let revision = Client::operation_id()?;
    record.publish(&Guide::V1 { revision, position })?;
    Ok(json!({"revision":revision, "position":step}))
}

pub(super) fn bootstrap() -> Value {
    update(&[]).unwrap_or_else(|_| json!({"position":"unavailable"}))
}

pub(super) fn run(args: &[String]) -> io::Result<()> {
    // Examples must not open even the guide record. A damaged profile or
    // competing walkthrough cannot change what the sample demonstrates.
    let result = match args {
        [verb, name] if verb == "example" => match name.as_str() {
            "remote" => config::routes::example()?,
            "bay" => map::example()?,
            _ => return Err(invalid()),
        },
        _ => update(args)?,
    };
    println!("{result}");
    Ok(())
}
