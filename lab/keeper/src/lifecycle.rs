use crate::{Pane, poll, readable};
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

// Single-threaded executables. Set the mask only after launching shells so
// applications keep ordinary terminal signal handling.
pub fn signals(resize: bool) -> io::Result<File> {
    unsafe {
        let mut set = std::mem::zeroed();
        libc::sigemptyset(&mut set);
        for sig in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP, libc::SIGQUIT] {
            libc::sigaddset(&mut set, sig);
        }
        if resize {
            libc::sigaddset(&mut set, libc::SIGWINCH);
        }
        if libc::sigprocmask(libc::SIG_BLOCK, &set, std::ptr::null_mut()) < 0 {
            return Err(io::Error::last_os_error());
        }
        let fd = libc::signalfd(-1, &set, libc::SFD_CLOEXEC);
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(File::from_raw_fd(fd))
    }
}

fn launch(args: &[&str]) -> io::Result<(Child, String)> {
    let mut cmd = Command::new(std::env::current_exe()?);
    cmd.args(args).stdin(Stdio::null()).stdout(Stdio::piped());
    // Forward startup errors through the readiness pipe. Keep no caller TTY
    // or parent pipe open in the background service after this exec.
    unsafe {
        cmd.pre_exec(|| {
            if libc::setsid() < 0 || libc::dup2(1, 2) < 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = cmd.spawn()?;
    let mut line = String::new();
    BufReader::new(child.stdout.take().unwrap()).read_line(&mut line)?;
    if !line.starts_with("ready ") {
        let status = child.wait()?;
        return Err(io::Error::other(format!("{} failed ({status}): {}", args[0], line.trim())));
    }
    Ok((child, line))
}

pub fn start(args: &[&str]) -> io::Result<()> {
    let (mut keeper, ready) = launch(args)?;
    let epoch = ready.split_whitespace().nth(1).unwrap();
    if let Err(error) = launch(&["node", epoch]) {
        unsafe { libc::kill(keeper.id() as _, libc::SIGTERM) };
        keeper.wait()?;
        return Err(error);
    }
    print!("{ready}");
    Ok(())
}

pub fn recover(epoch: &str) -> io::Result<()> {
    let (_, ready) = launch(&["node", epoch])?;
    print!("{ready}");
    Ok(())
}

fn signal(fd: i32, sig: i32) -> io::Result<()> {
    let result = unsafe { libc::syscall(libc::SYS_pidfd_send_signal, fd, sig, 0, 0) };
    if result < 0 && io::Error::last_os_error().raw_os_error() != Some(libc::ESRCH) {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

// Job control creates many process groups in one PTY session. A signal to
// the shell's group alone misses foreground jobs and stopped/background jobs.
// Pin each task before checking membership again; never signal a reused PID.
fn members(panes: &[Pane]) -> io::Result<Vec<File>> {
    let sessions: Vec<_> = panes.iter().filter_map(Pane::session).collect();
    let mut processes = Vec::new();
    if sessions.is_empty() {
        return Ok(processes);
    }
    for item in fs::read_dir("/proc")? {
        let Some(pid) = item?.file_name().to_str().and_then(|s| s.parse::<i32>().ok()) else {
            continue;
        };
        let sid = unsafe { libc::getsid(pid) };
        if !sessions.contains(&sid) {
            continue;
        }
        let fd = unsafe { libc::syscall(libc::SYS_pidfd_open, pid, 0) };
        if fd < 0 {
            let error = io::Error::last_os_error();
            if error.raw_os_error() == Some(libc::ESRCH) {
                continue;
            }
            return Err(error);
        }
        let file = unsafe { File::from_raw_fd(fd as _) };
        if unsafe { libc::getsid(pid) } == sid {
            processes.push(file);
        }
    }
    Ok(processes)
}

pub fn terminate(pane: &Pane) -> io::Result<()> {
    for process in members(std::slice::from_ref(pane))? {
        signal(process.as_raw_fd(), libc::SIGKILL)?;
    }
    Ok(())
}

pub fn shutdown(panes: &[Pane]) -> io::Result<()> {
    let processes = members(panes)?;
    let mut pending: Vec<_> = processes.iter().map(readable).collect();
    for item in &processes {
        signal(item.as_raw_fd(), libc::SIGHUP)?;
    }
    let deadline = Instant::now() + Duration::from_millis(250);
    while !pending.is_empty() {
        let remaining = deadline.saturating_duration_since(Instant::now()).as_millis();
        if remaining == 0 {
            break;
        }
        poll(&mut pending, remaining as i32)?;
        pending.retain(|item| item.revents == 0);
    }
    for item in pending {
        signal(item.fd, libc::SIGKILL)?;
    }
    Ok(())
}
