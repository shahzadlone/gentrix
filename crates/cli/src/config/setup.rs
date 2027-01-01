//! An explicitly shared observation, not a profile, binding, or trusted claim.
use super::*;
use serde::Deserialize;
use std::collections::BTreeMap;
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
                !model::routes::id(&w.id) || !seen.insert(&w.id) || remedy(&w.state).is_none()
            })
        {
            return Err(invalid());
        }
        Ok(report)
    }
}

// Only closed, reportable states have advice. Never accept arbitrary text
// from a report as an instruction or suggest copying a private association.
fn remedy(state: &str) -> Option<&'static str> {
    Some(match state {
        "available" => "",
        "unbound" => {
            "Review a local project match where the report was made. No match was reported."
        }
        "unsupported place" => {
            "Check support for the intended place. Do not substitute a local folder."
        }
        "missing project" => "Check the saved project catalog before reviewing a new match.",
        "review required" => {
            "Check the changed route, layout and project before reviewing the match again."
        }
        "missing" => "Check the original volume and folder. Do not create a replacement.",
        "changed" => {
            "Verify the original checkout identity in Projects before repairing its location."
        }
        "unavailable" => "Check storage access and refresh. The folder was not verified.",
        _ => return None,
    })
}

#[derive(Serialize)]
struct Check<'a> {
    field: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    route: Option<&'a str>,
    review: String,
}

fn advice(a: &str, b: &str) -> String {
    match (a, b) {
        ("", "") => String::new(),
        ("", _) => format!("B: {b}"),
        (_, "") => format!("A: {a}"),
        _ if a == b => format!("Both: {a}"),
        _ => format!("A: {a}\nB: {b}"),
    }
}

fn plan<'a>(left: &'a Setup, right: &'a Setup) -> (Vec<&'static str>, Vec<Check<'a>>) {
    // These are projections of portable intent, unlike layout support and
    // private directory state. Equality of a supplied digest cannot override
    // contradictions in the observations themselves.
    let same = left.fingerprint == right.fingerprint;
    let mut conflicts = Vec::new();
    if same {
        if left.host_shell_default != right.host_shell_default {
            conflicts.push("hostShellDefault");
        }
        if !left
            .workspaces
            .iter()
            .map(|w| &w.id)
            .eq(right.workspaces.iter().map(|w| &w.id))
        {
            conflicts.push("routeOrder");
        }
    }
    let mut checks = Vec::new();
    for (field, a, b, note) in [
        (
            "hostShellDefault",
            left.host_shell_default,
            right.host_shell_default,
            "Check the startup environment and tool. Host / Plain shell is not the reported default.",
        ),
        (
            "layoutLaunch",
            left.layout_launch,
            right.layout_launch,
            "Route layout launch is unsupported. A directory match does not enable it.",
        ),
    ] {
        let review = if conflicts.contains(&field) {
            "The defaults contradict the shared fingerprint. Check the source profiles and obtain fresh reports.".into()
        } else {
            advice(if a { "" } else { note }, if b { "" } else { note })
        };
        if !review.is_empty() {
            checks.push(Check {
                field,
                route: None,
                review,
            });
        }
    }
    let mut other: BTreeMap<_, _> = right
        .workspaces
        .iter()
        .map(|w| (w.id.as_str(), w.state.as_str()))
        .collect();
    let mut route = |id: &'a str, a: Option<&str>, b: Option<&str>| {
        let review = if !conflicts.is_empty() {
            "Reports conflict. Obtain fresh reports before comparing destinations.".into()
        } else if a.is_none() || b.is_none() {
            let absent = if a.is_none() { "A" } else { "B" };
            format!(
                "{absent}: Route not listed. Compare portable profiles first; this is not an unbound folder."
            )
        } else if !same {
            "Compare the route definitions first. Equal IDs in different profiles need not name the same destination.".into()
        } else {
            advice(a.and_then(remedy).unwrap(), b.and_then(remedy).unwrap())
        };
        if !review.is_empty() {
            checks.push(Check {
                field: "workspace",
                route: Some(id),
                review,
            });
        }
    };
    for entry in &left.workspaces {
        route(
            &entry.id,
            Some(entry.state.as_str()),
            other.remove(entry.id.as_str()),
        );
    }
    for entry in &right.workspaces {
        if other.contains_key(entry.id.as_str()) {
            route(&entry.id, None, Some(entry.state.as_str()));
        }
    }
    (conflicts, checks)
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
    let (conflicts, checks) = plan(&left, &right);
    #[derive(Serialize)]
    #[serde(rename_all = "camelCase")]
    struct Comparison<'a> {
        same_intent: bool,
        conflicts: Vec<&'static str>,
        checks: Vec<Check<'a>>,
        left: &'a Setup,
        right: &'a Setup,
    }
    println!(
        "{}",
        serde_json::to_string(&Comparison {
            same_intent: left.fingerprint == right.fingerprint && conflicts.is_empty(),
            conflicts,
            checks,
            left: &left,
            right: &right,
        })?
    );
    Ok(())
}
