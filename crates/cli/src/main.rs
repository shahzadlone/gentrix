mod screen;
use gentrix_client::Client;
use gentrix_protocol::*;
use std::{
    env,
    io::{self, Read},
    time::{Duration, Instant},
};

const USAGE: &str = "Gentrix · local runtime\n\
  gentrix open [--operation ID] [-- /absolute/program args...]\n\
  gentrix list | inspect OPERATION | cancel OPERATION\n\
  gentrix attach PANE [--read-only]  (Ctrl+] detaches)\n\
  gentrix send PANE                 (exact stdin, no added newline)\n\
  gentrix capture PANE | resize PANE COLS ROWS | wait PANE SECONDS\n\
Run gentrix-keeper and gentrix-node first. Closing this client never ends a job.";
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
    let mut client = Client::connect()
        .map_err(|e| io::Error::other(format!("cannot connect to gentrix-node: {e}")))?;
    match (command.as_str(), rest) {
        ("open", args) => {
            let (operation, args) = match args {
                [flag, id, rest @ ..] if flag == "--operation" => {
                    (id.parse().map_err(io::Error::other)?, rest)
                }
                _ => (Client::operation_id()?, args),
            };
            let (program, args) = match args {
                [] => (
                    env::var("SHELL").unwrap_or_else(|_| "/bin/sh".into()),
                    vec![],
                ),
                [sep, bin, args @ ..] if sep == "--" => (bin.clone(), args.to_vec()),
                _ => return Err(invalid()),
            };
            eprintln!("operation {operation}");
            let t = client.open(
                operation,
                program,
                args,
                &env::current_dir()?,
                Size { cols: 80, rows: 24 },
            )?;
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
