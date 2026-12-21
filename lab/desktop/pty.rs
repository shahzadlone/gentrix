//! A narrow Linux PTY fixture: canonical echo and fixed ASCII output, not a VT parser.
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::FromRawFd;
use std::os::raw::c_int;
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::ptr;

#[link(name = "util")]
unsafe extern "C" {
    fn openpty(
        master: *mut c_int,
        slave: *mut c_int,
        name: *mut u8,
        termios: *const u8,
        size: *const u8,
    ) -> c_int;
    fn setsid() -> c_int;
    fn ioctl(fd: c_int, request: usize, arg: c_int) -> c_int;
    fn fcntl(fd: c_int, cmd: c_int, arg: c_int) -> c_int;
}

fn main() -> io::Result<()> {
    let (mut master, mut slave) = (-1, -1);
    // Linux F_SETFD / FD_CLOEXEC: only the reader in this process owns the master.
    unsafe {
        if openpty(
            &mut master,
            &mut slave,
            ptr::null_mut(),
            ptr::null(),
            ptr::null(),
        ) < 0
            || fcntl(master, 2, 1) < 0
            || fcntl(slave, 2, 1) < 0
        {
            return Err(io::Error::last_os_error());
        }
    }
    let mut terminal = unsafe { File::from_raw_fd(master) };
    let child_fd = unsafe { File::from_raw_fd(slave) };
    let mut shell = Command::new("/bin/sh");
    shell
        .args(["-i"])
        .env_clear()
        .env("PATH", "/usr/bin:/bin")
        .env("PS1", "$ ")
        .env("TERM", "dumb")
        .stdin(child_fd.try_clone()?)
        .stdout(child_fd.try_clone()?)
        .stderr(Stdio::from(child_fd));
    unsafe {
        shell.pre_exec(|| {
            if setsid() < 0 || ioctl(0, 0x540e, 0) < 0 {
                // TIOCSCTTY
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = shell.spawn()?;
    drop(shell);
    let mut text = String::new();
    let mut bytes = [0u8; 1024];
    // Wait for interactive mode, otherwise the kernel and shell can both echo the first line.
    while !text.ends_with("$ ") {
        terminal.read_exact(&mut bytes[..1])?;
        text.push(char::from(bytes[0]));
    }
    for line in io::stdin().lines() {
        let command = line?;
        let (input, end) = match command.as_str() {
            "start" => (
                "printf 'Gentrix  /  Linux PTY    pid %s\\n' $$\nuname -srm\n",
                "$ ",
            ),
            "draft" => ("printf 'still here  /  %s", "%s"),
            "key" => (".", "."),
            "finish" => ("\\n' $$\n", "$ "),
            "quit" => break,
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        };
        terminal.write_all(input.as_bytes())?;
        let offset = text.len();
        while !text[offset..].ends_with(end) || (command == "start" && !text.contains("\nLinux ")) {
            let n = terminal.read(&mut bytes)?;
            if n == 0 {
                return Err(io::ErrorKind::UnexpectedEof.into());
            }
            for &b in &bytes[..n] {
                if b != b'\r' {
                    text.push(char::from(b));
                }
            }
        }
        println!("grid {}", text.replace('\n', "|"));
    }
    // An unfinished command must never be submitted by cleanup.
    drop(terminal);
    child.wait()?;
    Ok(())
}
