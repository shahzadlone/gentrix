//! Wait on the original leader, never on the pane's current foreground group.
use super::*;
use std::process::ExitCode;

pub(super) fn timeout(seconds: &str) -> io::Result<Duration> {
    Ok(Duration::from_secs(
        seconds.parse::<u32>().map_err(|_| invalid())?.into(),
    ))
}

fn line(value: &impl serde::Serialize) -> io::Result<()> {
    let mut out = io::stdout().lock();
    serde_json::to_writer(&mut out, value)?;
    out.write_all(b"\n")?;
    out.flush()
}

/// A reservation is not evidence of a launch. Never use Inspect here: it
/// can reconcile the journal, even for a zero-second observation.
pub(super) fn published(client: &mut Client, operation: OperationId) -> io::Result<Target> {
    let refused = |reason| io::Error::other(gentrix_client::Refused(reason));
    match client.request(Action::Receipt { operation })? {
        Outcome::Opened(target) if target.instance == client.instance() => Ok(target),
        Outcome::Opened(_) => Err(refused(Refusal::Stale)),
        Outcome::Unpublished {} => Err(refused(Refusal::Unknown)),
        Outcome::Refused(reason) => Err(refused(reason)),
        outcome @ Outcome::RecordedRefusal(reason) => {
            line(&outcome)?;
            Err(io::Error::other(format!("Recorded refusal: {reason:?}")))
        }
        _ => Err(refused(Refusal::Invalid)),
    }
}

pub(super) fn wait(
    client: &mut Client,
    target: Target,
    timeout: Duration,
    exit_only: bool,
    observe: bool,
) -> io::Result<Option<i32>> {
    let start = Instant::now();
    loop {
        let remaining = timeout.saturating_sub(start.elapsed());
        let millis = remaining.as_millis().min(5000) as u32;
        let action = if exit_only {
            Action::WaitExit { target, millis }
        } else {
            Action::Wait { target, millis }
        };
        let Outcome::Status(status) = bounded_wait(client, action)? else {
            return Err(invalid());
        };
        if status.target != target {
            return Err(invalid());
        }
        let observed = status.exit.is_some() && (exit_only || status.eof);
        if !observed && start.elapsed() < timeout {
            continue;
        }
        if observe {
            let until = if exit_only { "exit" } else { "drain" };
            line(
                &serde_json::json!({"until":until,"observed":observed,"target":target,
                "exit":status.exit,"eof":status.eof}),
            )?;
        } else if observed {
            line(&status)?;
        } else {
            return Err(io::ErrorKind::TimedOut.into());
        }
        // A drain deadline can carry a known exit without satisfying the wait.
        return Ok(status.exit.filter(|_| observed));
    }
}

pub(super) fn opened(
    client: &mut Client,
    operation: OperationId,
    target: Target,
    timeout: Option<Duration>,
) -> io::Result<ExitCode> {
    if target.instance != client.instance() {
        return Err(invalid());
    }
    let Some(timeout) = timeout else {
        writeln!(io::stdout().lock(), "{}", target.pane)?;
        return Ok(ExitCode::SUCCESS);
    };
    // Publish the address even if the leader has already exited. Neither a
    // disconnected consumer nor an interrupted wait may repeat the launch.
    line(&serde_json::json!({"opened":target,"operation":operation}))?;
    let exit = wait(client, target, timeout, true, true).map_err(|error| {
        io::Error::other(format!("Opened pane {}; exit observation failed: {error}. Check the original pane, do not relaunch", target.pane))
    })?;
    code(exit)
}

pub(super) fn code(exit: Option<i32>) -> io::Result<ExitCode> {
    Ok(ExitCode::from(match exit {
        Some(code @ 0..=255) => code as u8,
        Some(signal @ -64..=-1) => (128 - signal) as u8,
        None => 124,
        _ => return Err(invalid()),
    }))
}
