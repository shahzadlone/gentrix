use super::*;
use serde::Deserialize;
use std::{fs, path::PathBuf};

#[derive(Deserialize)]
struct Profile {
    schema: u32,
    navigation: Option<Navigation>,
    workspace: Option<Workspace>,
}
#[derive(Deserialize)]
struct Workspace {
    startup: Option<String>,
    environment: Option<String>,
}
#[derive(Deserialize)]
struct Navigation {
    park_seconds: Option<DurationValue>,
}
#[derive(Deserialize)]
#[serde(untagged)]
enum DurationValue {
    Seconds(u32),
    Manual(String),
}

fn profile() -> io::Result<Option<Profile>> {
    let file = env::var_os("XDG_CONFIG_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .or_else(|| env::var_os("HOME").map(|h| PathBuf::from(h).join(".config")))
        .filter(|p| p.is_absolute())
        .ok_or_else(|| io::Error::other("set XDG_CONFIG_HOME"))?
        .join("gentrix/gentrix.toml");
    let raw = match fs::read_to_string(file) {
        Ok(s) => s,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(e) => return Err(e),
    };
    let profile: Profile =
        toml::from_str(&raw).map_err(|_| io::Error::other("invalid gentrix.toml"))?;
    if profile.schema != 1 {
        return Err(io::Error::other("unsupported profile schema"));
    }
    Ok(Some(profile))
}
fn configured() -> io::Result<Option<u32>> {
    match profile()?
        .and_then(|p| p.navigation)
        .and_then(|n| n.park_seconds)
    {
        Some(DurationValue::Seconds(n @ 1..=2_147_483_647)) => Ok(Some(n)),
        Some(DurationValue::Manual(s)) if s == "unlimited" => Ok(None),
        None => Ok(Some(600)),
        _ => Err(io::Error::other("invalid navigation.park_seconds")),
    }
}
fn duration(value: &str) -> io::Result<Option<u32>> {
    if value == "unlimited" {
        return Ok(None);
    }
    let (digits, scale) = match value.as_bytes().last() {
        Some(b's') => (&value[..value.len() - 1], 1),
        Some(b'm') => (&value[..value.len() - 1], 60),
        Some(b'h') => (&value[..value.len() - 1], 3600),
        _ => (value, 1),
    };
    let seconds = digits
        .parse::<u32>()
        .ok()
        .and_then(|n| n.checked_mul(scale))
        .filter(|n| (1..=2_147_483_647).contains(n));
    seconds
        .map(Some)
        .ok_or_else(|| io::Error::other("expected 1..2147483647 seconds or unlimited"))
}
fn tabs(client: &mut Client) -> io::Result<(Layout, Revision)> {
    match checked(client, Action::Tabs {})? {
        Outcome::Tabs { layout, now_ms } => Ok((layout, now_ms)),
        _ => Err(invalid()),
    }
}
pub fn checked(client: &mut Client, action: Action) -> io::Result<Outcome> {
    match client.request(action)? {
        Outcome::Refused(e) => Err(io::Error::other(format!("{e:?}"))),
        outcome => Ok(outcome),
    }
}
fn storage(client: &mut Client) -> io::Result<Option<StorageFault>> {
    let Outcome::Storage { fault } = checked(client, Action::Storage {})? else {
        return Err(invalid());
    };
    Ok(fault)
}
pub fn desk(client: &mut Client) -> io::Result<()> {
    let (layout, now) = tabs(client)?;
    let fault = storage(client)?;
    if !layout.tabs.is_empty() || fault.is_some() {
        return print_layout(layout, now, fault);
    }
    let Outcome::Saved(saved) = checked(client, Action::Saved {})? else {
        return Err(invalid());
    };
    if let Some(prior) = saved {
        println!(
            "{}",
            serde_json::json!({"layout":layout,"nowMs":now,"interrupted":prior})
        );
        return Ok(());
    }
    if let Some(w) = profile()?.and_then(|p| p.workspace)
        && (w.environment.as_deref().is_some_and(|s| s != "Host")
            || w.startup.as_deref().is_some_and(|s| s != "Plain shell"))
    {
        return Err(io::Error::other(
            "configured startup tool or environment not supported; nothing started",
        ));
    }
    let operation = Client::operation_id()?;
    let launch = Launch {
        operation,
        instance: client.instance(),
        program: env::var("SHELL").unwrap_or_else(|_| "/bin/sh".into()),
        cwd: env::var("HOME").map_err(|_| io::Error::other("set HOME"))?,
        args: Vec::new(),
        purpose: None,
        size: Size { cols: 80, rows: 24 },
    };
    eprintln!("startup operation {operation}");
    match checked(client, Action::Initialize(launch))? {
        Outcome::Opened(_) | Outcome::Unchanged {} => list(client, false),
        _ => Err(invalid()),
    }
}

pub fn list(client: &mut Client, parked: bool) -> io::Result<()> {
    let (mut layout, now) = tabs(client)?;
    if parked {
        layout.tabs.retain(|t| t.hold.is_some());
    }
    print_layout(layout, now, storage(client)?)
}
fn print_layout(layout: Layout, now: Revision, fault: Option<StorageFault>) -> io::Result<()> {
    let review: Vec<_> = layout
        .tabs
        .iter()
        .filter(|t| {
            t.hold
                .and_then(|h| h.deadline_ms)
                .is_some_and(|due| now >= due)
        })
        .map(|t| t.id)
        .collect();
    println!(
        "{}",
        serde_json::json!({"layout":layout,"nowMs":now,"needsReview":review,"storageFault":fault})
    );
    Ok(())
}
pub fn saved(client: &mut Client) -> io::Result<()> {
    let Outcome::Saved(record) = checked(client, Action::Saved {})? else {
        return Err(invalid());
    };
    let evidence = match &record {
        None => "absent",
        Some(r) if r.layout.instance != client.instance() => "interrupted",
        Some(_) => "same_keeper",
    };
    println!(
        "{}",
        serde_json::json!({"evidence":evidence,"readOnly":true,"checkpoint":record})
    );
    Ok(())
}
pub fn placement(
    client: &mut Client,
    pane: &str,
    side: &str,
    revision: &str,
) -> io::Result<Placement> {
    let location = client.resolve(selector(pane, false)?)?;
    let side = match side {
        "left" => Side::Left,
        "right" => Side::Right,
        "above" => Side::Above,
        "below" => Side::Below,
        _ => return Err(invalid()),
    };
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    Ok(Placement {
        tab: location.tab,
        expected,
        anchor: location.target,
        side,
    })
}
fn confirm(
    client: &mut Client,
    tab: TabId,
    expected: Revision,
    hold: OperationId,
) -> io::Result<Change> {
    use std::io::{BufRead, IsTerminal, Write};
    if !io::stdin().is_terminal() || !io::stderr().is_terminal() {
        return Err(io::Error::other(
            "End needs an interactive terminal; cancelled",
        ));
    }
    let Outcome::Review { review, members } = checked(
        client,
        Action::ReviewEnd {
            tab,
            expected,
            hold,
        },
    )
    .map_err(|e| {
        io::Error::other(format!(
            "review unavailable ({e}); recover and inspect the jobs first"
        ))
    })?
    else {
        return Err(invalid());
    };
    eprintln!(
        "End parked tab {tab} at revision {}? This cannot be undone.",
        expected.0
    );
    for m in members {
        let s = m.status;
        let pane = s.target.pane;
        match m.executable {
            Some(name) => eprintln!(
                "  {pane} · PID {} · {:?} · frame {} · active",
                s.pid, name, s.frame.0
            ),
            None => eprintln!("  {pane} · already exited ({:?}), output drained", s.exit),
        }
    }
    eprintln!(
        "SIGTERM will be requested only for the listed active leaders. It does not prove exit."
    );
    eprintln!(
        "Check each pane first. Unsaved work and unfinished input can be lost. No files will be removed by Gentrix."
    );
    eprint!("If you verified the work is saved, type end {tab} within 60 seconds [Cancel]: ");
    io::stderr().flush()?;
    let mut answer = String::new();
    io::stdin().lock().take(64).read_line(&mut answer)?;
    if answer != format!("end {tab}\n") {
        return Err(io::Error::other("cancelled"));
    }
    Ok(Change::End { hold, review })
}

pub fn change(client: &mut Client, cmd: &str, args: &[String]) -> io::Result<()> {
    let [id, revision, options @ ..] = args else {
        return Err(invalid());
    };
    let tab = id.parse().map_err(io::Error::other)?;
    let expected = Revision(revision.parse().map_err(|_| invalid())?);
    let (operation, options) = operation(options)?;
    let change = match (cmd, options) {
        ("park", []) => Change::Park {
            seconds: configured()?,
        },
        ("park", [value]) => Change::Park {
            seconds: duration(value)?,
        },
        ("end", [hold]) => confirm(
            client,
            tab,
            expected,
            hold.parse().map_err(io::Error::other)?,
        )?,
        ("recover", [hold]) => Change::Recover {
            hold: hold.parse().map_err(io::Error::other)?,
        },
        _ => return Err(invalid()),
    };
    let request = Edit {
        operation,
        instance: client.instance(),
        tab,
        expected,
        change,
    };
    eprintln!("operation {operation}");
    let outcome = checked(client, Action::Edit(request))?;
    println!("{}", serde_json::to_string(&outcome)?);
    Ok(())
}
