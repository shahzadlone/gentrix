use crate::{client, lifecycle, node, owner};
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::{env, fs, io};

const HELP: &str = r#"Gentrix · Linux engineering build (local Unix sockets, Bash and libghostty-vt)
Usage: gentrix-keeper-lab [-d PRIVATE_DIR] COMMAND

  start [COUNT [PROJECT]]          launch a detached keeper + node; prints ready EPOCH COUNT
  list [EPOCH]                     pane numbers, names, state, dimensions, grants and child status
  name PANE NAME [EPOCH]           unique ASCII label starting with a letter (1–32 chars)
  attach [PANE [EPOCH]]            take input; on a TTY also take size and follow window changes
  observe [PANE [EPOCH]]           watch without input or size authority
  peek|capture [PANE [EPOCH]]      visible plain-text rows (UTF-8, LF), no escape sequences
  send PANE [EPOCH]                take input; send stdin exactly as read; no implicit Enter
  resize PANE COLS ROWS [EPOCH]    take size only (10–240 by 2–80)
  park PANE [EPOCH]                revoke both grants; keep running; observers remain
  restore [PANE [EPOCH]]           unpark and attach; use resume PANE [EPOCH] for scripts
  recover EPOCH                    restart only the admission node against the SAME live keeper
  terminate PANE EPOCH             force-kill a live shell session, retaining its final screen
  stop EPOCH                       end this owner and live shell sessions (HUP, then KILL)

Foreground for supervision: keeper [COUNT [PROJECT]] + node [EPOCH], or single [COUNT [PROJECT]].
Ctrl-] detaches. Ctrl-C goes to the foreground job. A new writer takes over, never shares.
PANE is a name or zero-based number (default 0). COUNT 1–100, default 1. Without -d use
an owner-only current directory (0700). Relative PROJECT resolves from the invoking directory.
Shell profiles and inherited environment are disabled; HOME and default PROJECT are DIR/home.
A client can omit EPOCH to target the current owner; automation should pin the printed EPOCH.
If the owner itself dies, job status is unknown. Inspect effects before starting a new epoch;
no automatic recreation or input replay. Interactive display is text only, not a color renderer.

  k=/path/to/gentrix-keeper-lab; d=$(mktemp -d)
  epoch=$("$k" -d "$d" start 2 "$PWD" | cut -d' ' -f2)
  "$k" -d "$d" name 1 build "$epoch"
  printf 'pwd\r' | "$k" -d "$d" send build "$epoch"
  "$k" -d "$d" attach build "$epoch"    # Ctrl-] to return
  "$k" -d "$d" stop "$epoch""#;

pub fn valid_name(name: &str) -> bool {
    name.len() <= 32 && name.starts_with(|c: char| c.is_ascii_alphabetic())
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
}

pub fn run() -> io::Result<()> {
    let args: Vec<_> = env::args().skip(1).collect();
    let words: Vec<_> = args.iter().map(String::as_str).collect();
    let (root, args) = match words.as_slice() {
        ["-d", dir, rest @ ..] => (*dir, rest),
        rest => (".", rest),
    };
    if matches!(args, [] | ["--help" | "-h" | "help"]) {
        println!("{HELP}");
        return Ok(());
    }
    if args.iter().any(|word| word.is_empty() || word.chars().any(char::is_control)) {
        return Err(io::Error::other("empty or control character in argument"));
    }
    let cwd = match args {
        ["start" | "single" | "keeper", _, dir] => Some(fs::canonicalize(dir)?),
        _ => None,
    };
    unsafe { libc::umask(0o077) };
    env::set_current_dir(root)?;
    let dir = fs::metadata(".")?;
    if dir.mode() & 0o077 != 0 || dir.uid() != unsafe { libc::geteuid() } {
        return Err(io::Error::other("use a private runtime directory (0700); see --help"));
    }
    match args {
        [mode @ ("start" | "single" | "keeper"), rest @ ..] if rest.len() <= 2 => {
            let count = rest.first().copied().unwrap_or("1");
            let n = count.parse().ok().filter(|n| (1..=100).contains(n))
                .ok_or_else(|| io::Error::other("COUNT must be 1–100"))?;
            if *mode == "start" {
                match cwd.as_deref().map(Path::to_str) {
                    Some(Some(dir)) => lifecycle::start(&["keeper", count, dir]),
                    Some(None) => Err(io::Error::other("project path must be UTF-8")),
                    None => lifecycle::start(&["keeper", count]),
                }
            } else {
                owner(n, *mode == "keeper", cwd.as_deref())
            }
        }
        ["node"] => node(None),
        ["node", epoch] => node(Some(epoch)),
        ["recover", epoch] => lifecycle::recover(epoch),
        ["list"] => client::list("new"),
        ["list", epoch] => client::list(epoch),
        ["stop", epoch] => client::stop(epoch),
        ["terminate", pane, epoch] => client::command("terminate", pane, &[], epoch),
        [mode @ ("attach" | "restore" | "observe" | "peek" | "capture"), rest @ ..] if rest.len() <= 2 =>
            client::run(mode, rest.first().copied().unwrap_or("0"), rest.get(1).copied().unwrap_or("new")),
        [mode @ ("send" | "park" | "resume"), pane, rest @ ..] if rest.len() <= 1 =>
            client::command(mode, pane, &[], rest.first().copied().unwrap_or("new")),
        ["name", pane, label, rest @ ..] if rest.len() <= 1 && valid_name(label) =>
            client::command("name", pane, &[label], rest.first().copied().unwrap_or("new")),
        ["resize", pane, cols, rows, rest @ ..] if rest.len() <= 1 =>
            client::command("resize", pane, &[cols, rows], rest.first().copied().unwrap_or("new")),
        _ => Err(io::Error::other("invalid command or arguments; see --help")),
    }
}
