use super::{Client, Maintenance, Refusal, Right, Target, invalid};
use std::{
    io::{self, BufRead, IsTerminal, Read, Write},
    time::{Duration, Instant},
};

pub fn review(mut client: Client, target: Target, name: &str) -> io::Result<()> {
    let (operation, effect) = match name {
        "clear" => (
            Maintenance::Clear,
            "Clear the primary view, including any prompt. Contents scroll into bounded history; older rows may be lost.",
        ),
        "clear-above" => (
            Maintenance::ClearAbovePrompt,
            "Erase visible rows above a shell-marked prompt in place, without saving them to history. Requires a current OSC 133 boundary.",
        ),
        "purge" => (
            Maintenance::Purge,
            "Permanently discard retained history. Leave the visible grid and modes alone.",
        ),
        "reset" => (
            Maintenance::Reset,
            "Discard both screens and all retained history. Reset emulator modes and any partial escape sequence. The running program may need to redraw.",
        ),
        _ => return Err(invalid()),
    };
    let capability = if operation == Maintenance::ClearAbovePrompt {
        "terminal.clear_prompt"
    } else {
        "terminal.maintain"
    };
    if !client.supports(capability) || !client.supports("terminal.input") {
        return Err(io::Error::other(
            "Terminal maintenance is unavailable on this host; nothing changed",
        ));
    }
    if !io::stdin().is_terminal() || !io::stderr().is_terminal() {
        return Err(io::Error::other(
            "Terminal changes require interactive review; cancelled",
        ));
    }
    let grid = client.viewport(target, None)?.ok_or_else(invalid)?;
    if grid.finished || (grid.modes.alternate && operation != Maintenance::Reset) {
        return Err(io::Error::other(
            "Requires a live primary screen; cancelled",
        ));
    }
    // Attach without claiming control. The eventual grant compares against
    // this generation, so another writer cannot come and go during review.
    let mut view = client.attach(target)?;
    let pane = target.pane;
    let screen = if grid.modes.alternate {
        "alternate"
    } else {
        "primary"
    };
    eprintln!(
        "Pane {pane} · {screen} screen · {}×{} · frame {}",
        grid.size.cols, grid.size.rows, grid.frame.0
    );
    eprintln!(
        "{effect}\nShared by all live views. No input, signal, shell restart or change to the program's draft. Copies and held views are not erased."
    );
    eprint!("Type {name} {pane} within 60 seconds [Cancel]: ");
    io::stderr().flush()?;
    let start = Instant::now();
    let mut answer = String::new();
    io::stdin().lock().take(64).read_line(&mut answer)?;
    if answer != format!("{name} {pane}\n") || start.elapsed() >= Duration::from_secs(60) {
        return Err(io::Error::other("cancelled"));
    }
    view.grant(Right::Write)?;
    let status = match view.maintain(grid.frame, operation) {
        Ok(Ok(status)) => status,
        Err(_) | Ok(Err(Refusal::Unknown)) => {
            return Err(io::Error::other("Terminal change unconfirmed; not retried"));
        }
        Ok(Err(Refusal::Unsupported)) if operation == Maintenance::ClearAbovePrompt => {
            return Err(io::Error::other(
                "No safe OSC 133 prompt boundary; nothing cleared",
            ));
        }
        Ok(Err(reason)) => {
            return Err(io::Error::other(format!(
                "Terminal change refused: {reason:?}"
            )));
        }
    };
    println!(
        "{}",
        serde_json::json!({"operation":name,"target":target,"frame":status.frame})
    );
    view.detach()
}
