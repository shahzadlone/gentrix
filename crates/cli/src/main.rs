mod screen;
mod tabs;
use gentrix_client::Client;
use gentrix_protocol::*;
use std::{
    env,
    io::{self, Read},
    time::{Duration, Instant},
};

const USAGE: &str = "Gentrix · local runtime\n\
  gentrix start                    (start or verify local services)\n\
  gentrix desk                     (initialize a clean local desk and show tabs)\n\
  gentrix open [--operation ID] [-- /absolute/program args...]\n\
  gentrix tabs | parked | saved\n\
  gentrix split PANE left|right|above|below REV [--operation ID] [-- /absolute/program args...]\n\
  gentrix park TAB REV [--operation ID] [SECONDS|Nm|Nh|unlimited]\n\
  gentrix recover TAB REV [--operation ID] HOLD_OPERATION\n\
  gentrix end TAB REV HOLD_OPERATION  (interactive review; Cancel by default)\n\
  gentrix list | inspect OPERATION | cancel OPERATION\n\
  gentrix attach PANE [--read-only]  (Ctrl+] detaches)\n\
  gentrix send PANE                 (exact stdin, no added newline)\n\
  gentrix history PANE [FRAME START COUNT]\n\
  gentrix capture PANE | resize PANE COLS ROWS | wait PANE SECONDS\n\
Open starts missing services. Closing this client never ends a job.";
fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, USAGE)
}
fn main() -> std::process::ExitCode {
    match run() {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("gentrix: {e}");
            std::process::ExitCode::FAILURE
        }
    }
}
fn operation(args: &[String]) -> io::Result<(OperationId, &[String])> {
    match args {
        [flag, id, rest @ ..] if flag == "--operation" => {
            Ok((id.parse().map_err(io::Error::other)?, rest))
        }
        _ => Ok((Client::operation_id()?, args)),
    }
}
fn run() -> io::Result<()> {
    let args: Vec<String> = env::args().skip(1).collect();
    let Some((command, rest)) = args.split_first() else {
        println!("{USAGE}");
        return Ok(());
    };
    if matches!(command.as_str(), "--help" | "help" | "-h") {
        println!("{USAGE}");
        return Ok(());
    }
    let mut client =
        if command == "open" || (matches!(command.as_str(), "start" | "desk") && rest.is_empty()) {
            Client::start()
        } else {
            Client::connect()
        }
        .map_err(|e| io::Error::other(format!("cannot connect to gentrix-node: {e}")))?;
    match (command.as_str(), rest) {
        ("start", []) => println!("{}", serde_json::to_string(&client.instance())?),
        ("desk", []) => tabs::desk(&mut client)?,
        ("tabs" | "parked", []) => tabs::list(&mut client, command == "parked")?,
        ("saved", []) => tabs::saved(&mut client)?,
        ("park" | "recover" | "end", args) => tabs::change(&mut client, command, args)?,
        ("open" | "split", args) => {
            let (placement, args) = match (command.as_str(), args) {
                ("open", args) => (None, args),
                ("split", [pane, side, revision, args @ ..]) => (
                    Some(tabs::placement(&mut client, pane, side, revision)?),
                    args,
                ),
                _ => return Err(invalid()),
            };
            let (operation, args) = operation(args)?;
            let (program, args) = match args {
                [] => (
                    env::var("SHELL").unwrap_or_else(|_| "/bin/sh".into()),
                    vec![],
                ),
                [sep, bin, args @ ..] if sep == "--" => (bin.clone(), args.to_vec()),
                _ => return Err(invalid()),
            };
            eprintln!("operation {operation}");
            let cwd = env::current_dir()?;
            let size = Size { cols: 80, rows: 24 };
            let t = if let Some(placement) = placement {
                let launch = Launch {
                    operation,
                    program,
                    args,
                    cwd: cwd.to_str().ok_or_else(invalid)?.into(),
                    size,
                    instance: client.instance(),
                };
                let Outcome::Opened(t) =
                    tabs::checked(&mut client, Action::Split { launch, placement })?
                else {
                    return Err(invalid());
                };
                t
            } else {
                client.open(operation, program, args, &cwd, size)?
            };
            println!("{}", t.pane);
        }
        ("list", []) => println!("{}", serde_json::to_string(&client.list()?)?),
        ("inspect" | "cancel", [op]) => {
            let operation = op.parse().map_err(io::Error::other)?;
            let action = if command == "inspect" {
                Action::Inspect { operation }
            } else {
                Action::Cancel { operation }
            };
            let outcome = client.request(action)?;
            println!("{}", serde_json::to_string(&outcome)?);
            if let Outcome::Refused(reason) = outcome {
                return Err(io::Error::other(format!("{reason:?}")));
            }
        }
        (_, [pane, options @ ..]) => {
            let target = client
                .resolve(pane.parse().map_err(io::Error::other)?)?
                .target;
            match (command.as_str(), options) {
                ("history", args) => {
                    let (frame, start, count) = match args {
                        [] => (None, 0, 64),
                        [frame, start, count] => (
                            Some(Revision(frame.parse().map_err(|_| invalid())?)),
                            start.parse().map_err(|_| invalid())?,
                            count.parse().map_err(|_| invalid())?,
                        ),
                        _ => return Err(invalid()),
                    };
                    let page = tabs::checked(
                        &mut client,
                        Action::History {
                            target,
                            frame,
                            start,
                            count,
                        },
                    )?;
                    println!("{}", serde_json::to_string(&page)?);
                }
                ("capture", []) => {
                    let snapshot = client.snapshot(target, None)?.ok_or_else(invalid)?;
                    println!("{}", snapshot.text);
                }
                ("wait", [secs]) => {
                    let timeout =
                        Duration::from_secs(secs.parse::<u32>().map_err(|_| invalid())?.into());
                    let start = Instant::now();
                    loop {
                        let remaining = timeout.saturating_sub(start.elapsed());
                        let s = client.wait(target, remaining.as_millis().min(5000) as u32)?;
                        if s.exit.is_some() && s.eof {
                            println!("{}", serde_json::to_string(&s)?);
                            break;
                        }
                        if start.elapsed() >= timeout {
                            return Err(io::ErrorKind::TimedOut.into());
                        }
                    }
                }
                ("send", []) => {
                    let mut buf = Vec::new();
                    io::stdin()
                        .take(INPUT_MAX as u64 + 1)
                        .read_to_end(&mut buf)?;
                    if buf.is_empty() || buf.len() > INPUT_MAX {
                        return Err(io::Error::other("send expects 1 to 16384 bytes"));
                    }
                    let mut view = client.attach(target)?;
                    view.grant(Right::Write)?;
                    let n = view.send(&buf)?;
                    println!("{n}");
                    view.detach()?;
                    if n != buf.len() {
                        return Err(io::Error::other(format!(
                            "only {n} bytes written; suffix not retried"
                        )));
                    }
                }
                ("resize", [cols, rows]) => {
                    let size = Size {
                        cols: cols.parse().map_err(|_| invalid())?,
                        rows: rows.parse().map_err(|_| invalid())?,
                    }
                    .validate()
                    .map_err(|_| invalid())?;
                    let mut view = client.attach(target)?;
                    view.grant(Right::Size)?;
                    println!("{}", serde_json::to_string(&view.resize(size)?)?);
                    view.detach()?;
                }
                ("attach", []) => screen::attach(client, target, false)?,
                ("attach", [flag]) if flag == "--read-only" => {
                    screen::attach(client, target, true)?
                }
                _ => return Err(invalid()),
            }
        }
        _ => return Err(invalid()),
    }
    Ok(())
}
