//! An explicitly shared observation, not a profile, binding, or trusted claim.
use super::*;
use serde::Deserialize;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub(super) struct Setup {
    schema: u8,
    fingerprint: String,
    observed_unix_ms: u64,
    host_shell_default: bool,
    layout_launch: bool,
    workspaces: Vec<Workspace>,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Workspace {
    id: String,
    state: String,
}

impl Setup {
    pub(super) fn observe(intent: &Value, rows: &[Value]) -> io::Result<Self> {
        let workspace = &intent["workspace"];
        Ok(Self {
            schema: 1,
            fingerprint: digest(intent)?,
            observed_unix_ms: SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_err(io::Error::other)?
                .as_millis()
                .try_into()
                .map_err(io::Error::other)?,
            host_shell_default: workspace["environment"] == "Host"
                && workspace["startup"] == "Plain shell",
            layout_launch: false,
            workspaces: rows
                .iter()
                .map(|row| Workspace {
                    id: row["route"]["id"].as_str().unwrap().into(),
                    state: row["state"].as_str().unwrap().into(),
                })
                .collect(),
        })
    }

    fn parse(raw: &str) -> io::Result<Self> {
        let invalid = || error("Invalid or unsupported device report");
        if raw.len() as u64 > store::LIMIT {
            return Err(invalid());
        }
        let report: Self = serde_json::from_str(raw).map_err(|_| invalid())?;
        let mut seen = BTreeSet::new();
        if report.schema != 1
            || report.fingerprint.len() != 64
            || !report
                .fingerprint
                .bytes()
                .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
            || !(1..=253_402_300_799_999).contains(&report.observed_unix_ms)
            || report.workspaces.len() > model::routes::MAX_ROUTES
            || report.workspaces.iter().any(|w| {
                !model::routes::id(&w.id)
                    || !seen.insert(&w.id)
                    || !matches!(
                        w.state.as_str(),
                        "unbound"
                            | "unsupported place"
                            | "missing project"
                            | "review required"
                            | "available"
                            | "missing"
                            | "changed"
                            | "unavailable"
                    )
            })
        {
            return Err(invalid());
        }
        Ok(report)
    }
}

pub(super) fn compare(args: &[String]) -> io::Result<()> {
    let [left, right] = match args {
        [a, b] if a != "-" || b != "-" => [store::proposal(a)?, store::proposal(b)?],
        [] => {
            let mut input = Vec::new();
            let limit = store::LIMIT * 12 + 128;
            io::stdin().lock().take(limit + 1).read_to_end(&mut input)?;
            if input.len() as u64 > limit {
                return Err(error("Device reports exceed input limit"));
            }
            serde_json::from_slice(&input).map_err(|_| error("Expected two device reports"))?
        }
        _ => return Err(invalid()),
    };
    let left = Setup::parse(&left)?;
    let right = Setup::parse(&right)?;
    println!(
        "{}",
        serde_json::json!({"sameIntent":left.fingerprint==right.fingerprint,"left":left,"right":right})
    );
    Ok(())
}
