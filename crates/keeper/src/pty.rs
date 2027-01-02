mod reviewed;

use gentrix_protocol::{CellPixels, Size, TaskId};
use std::fs::{File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, FromRawFd, IntoRawFd, RawFd};
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Child, Command, ExitStatus};

/// The master and the session leader have independent lifetimes. In particular,
/// reaping the leader must not close the master on a descendant's final output.
pub(crate) struct Pty {
    master: Option<File>,
    child: Child,
}

impl Pty {
    pub(crate) fn spawn(
        program: &str,
        args: &[String],
        cwd: &Path,
        task: TaskId,
        grid: Size,
        cell: Option<CellPixels>,
        version: Option<&str>,
    ) -> io::Result<Self> {
        let (master, slave) = Self::pair(grid, cell)?;
        let mut command = Self::program(
            program,
            if version.is_some() { &[] } else { args },
            cwd,
            task,
        );
        if let Some(expected) = version {
            reviewed::bind(&mut command, program, args, expected)?;
        }
        let child = command
            .stdin(slave.try_clone()?)
            .stdout(slave.try_clone()?)
            .stderr(slave)
            .spawn()?;
        Ok(Self::from_child(master, child))
    }

    pub(crate) fn pair(grid: Size, cell: Option<CellPixels>) -> io::Result<(File, File)> {
        let size = winsize(grid, cell)?;
        // OpenOptions sets O_CLOEXEC at open time. Only the master is nonblocking.
        let master = OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags(libc::O_NOCTTY | libc::O_NONBLOCK)
            .open("/dev/ptmx")?;
        let slave = open_slave(&master)?;
        set_size(&slave, &size)?;
        Ok((master, slave))
    }

    pub(crate) fn program(program: &str, args: &[String], cwd: &Path, task: TaskId) -> Command {
        let mut command = Command::new(program);
        command
            .args(args)
            .current_dir(cwd)
            .env("GENTRIX_TASK", format!("task:{task}"))
            .env("TERM", "xterm-256color")
            .env("COLORTERM", "truecolor")
            .env_remove("LINES")
            .env_remove("COLUMNS");
        // SAFETY: the hook uses only fork-safe operations after stdio setup.
        // Command's close-on-exec error channel reports hook and exec failures
        // synchronously, without reserving an exit code from the program.
        unsafe { command.pre_exec(start_session) };
        command
    }

    pub(crate) fn from_child(master: File, child: Child) -> Self {
        Self {
            master: Some(master),
            child,
        }
    }

    pub(crate) fn pid(&self) -> u32 {
        self.child.id()
    }

    pub(crate) fn canonical_echo(&self) -> bool {
        let Some(master) = &self.master else {
            return false;
        };
        let mut attrs = std::mem::MaybeUninit::uninit();
        // SAFETY: TCGETS on the Linux master reads the slave's termios.
        // Inspect the initialized structure only on success.
        unsafe {
            if libc::tcgetattr(master.as_raw_fd(), attrs.as_mut_ptr()) != 0 {
                return false;
            }
            let required = libc::ECHO | libc::ICANON;
            attrs.assume_init().c_lflag & required == required
        }
    }

    pub(crate) fn foreground(&self) -> io::Result<i32> {
        let fd = self.master()?.as_raw_fd();
        // SAFETY: Linux accepts the master for TIOCGPGRP. Zero means there
        // is no foreground group; never expose it as a group to signal.
        match checked(unsafe { libc::tcgetpgrp(fd) })? {
            0 => Err(io::Error::from_raw_os_error(libc::ESRCH)),
            group => Ok(group),
        }
    }

    pub(crate) fn resize(&self, grid: Size, cell: Option<CellPixels>) -> io::Result<()> {
        set_size(self.master()?, &winsize(grid, cell)?)
    }

    pub(crate) fn try_wait(&mut self) -> io::Result<Option<ExitStatus>> {
        // Child caches the reaped status, including signal termination.
        self.child.try_wait()
    }

    pub(crate) fn hangup(&mut self) -> io::Result<()> {
        if let Some(master) = self.master.take() {
            // SAFETY: consume the sole owner before close. On Linux even EINTR
            // releases the descriptor number; retrying could close a new file.
            checked(unsafe { libc::close(master.into_raw_fd()) })?;
        }
        Ok(())
    }

    fn master(&self) -> io::Result<&File> {
        self.master.as_ref().ok_or(io::ErrorKind::BrokenPipe.into())
    }
}

impl AsRawFd for Pty {
    fn as_raw_fd(&self) -> RawFd {
        // poll ignores negative descriptors after an explicit hangup.
        self.master.as_ref().map_or(-1, AsRawFd::as_raw_fd)
    }
}

impl Read for Pty {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let Some(master) = &mut self.master else {
            return Ok(0);
        };
        match master.read(buf) {
            // Linux reports EIO once the last slave closes and its queue drains.
            Err(e) if e.raw_os_error() == Some(libc::EIO) => Ok(0),
            result => result,
        }
    }
}

impl Write for Pty {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        self.master()?.write(buf)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.master()?.flush()
    }
}

impl Drop for Pty {
    fn drop(&mut self) {
        let _ = self.hangup();
        // Owner teardown, not viewer detach. Only the keeper waits on this
        // child. Its PID cannot be reused while it is still unreaped.
        if let Ok(None) = self.child.try_wait() {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}

fn checked(value: i32) -> io::Result<i32> {
    if value == -1 {
        Err(io::Error::last_os_error())
    } else {
        Ok(value)
    }
}

fn open_slave(master: &File) -> io::Result<File> {
    let fd = master.as_raw_fd();
    let flags = libc::O_RDWR | libc::O_NOCTTY | libc::O_CLOEXEC;
    // SAFETY: fd is a live ptmx master. TIOCGPTPEER opens exactly its slave
    // without a pathname lookup and returns a new, independently owned fd.
    unsafe {
        checked(libc::grantpt(fd))?;
        checked(libc::unlockpt(fd))?;
        let peer = checked(libc::ioctl(fd, libc::TIOCGPTPEER, flags))?;
        let slave = File::from_raw_fd(peer);
        // Keep canonical input, echo, signals and output processing. Make
        // canonical erase consume a UTF-8 character rather than its last byte.
        let mut attrs: libc::termios = std::mem::zeroed();
        checked(libc::tcgetattr(peer, &mut attrs))?;
        attrs.c_iflag |= libc::IUTF8;
        checked(libc::tcsetattr(peer, libc::TCSANOW, &attrs))?;
        Ok(slave)
    }
}

fn winsize(grid: Size, cell: Option<CellPixels>) -> io::Result<libc::winsize> {
    let (ws_xpixel, ws_ypixel) = grid
        .validate()
        .and_then(|s| s.pixels(cell))
        .map_err(|_| io::ErrorKind::InvalidInput)?;
    Ok(libc::winsize {
        ws_col: grid.cols,
        ws_row: grid.rows,
        ws_xpixel,
        ws_ypixel,
    })
}

fn set_size(tty: &File, size: &libc::winsize) -> io::Result<()> {
    // SAFETY: TIOCSWINSZ reads a winsize from this pointer during the call.
    checked(unsafe { libc::ioctl(tty.as_raw_fd(), libc::TIOCSWINSZ, size) })?;
    Ok(())
}

fn start_session() -> io::Result<()> {
    // SAFETY: runs in the forked child only. No allocation, locks, or inherited
    // callbacks. stdin is the slave, and all pointers refer to local storage.
    unsafe {
        // Mark, don't close: std still needs its private exec-status channel.
        // This also isolates descriptors inherited by the keeper at startup.
        if libc::syscall(
            libc::SYS_close_range,
            3u32,
            u32::MAX,
            libc::CLOSE_RANGE_CLOEXEC,
        ) == -1
        {
            return Err(io::Error::last_os_error());
        }
        checked(libc::setsid())?;
        // Linux sets the new session leader's process group in the foreground.
        checked(libc::ioctl(libc::STDIN_FILENO, libc::TIOCSCTTY, 0))?;

        // Ignored signals and the keeper's blocked mask would survive exec.
        let mut action: libc::sigaction = std::mem::zeroed();
        action.sa_sigaction = libc::SIG_DFL;
        checked(libc::sigemptyset(&mut action.sa_mask))?;
        for sig in [
            libc::SIGHUP,
            libc::SIGINT,
            libc::SIGQUIT,
            libc::SIGTERM,
            libc::SIGPIPE,
            libc::SIGCHLD,
            libc::SIGTSTP,
            libc::SIGTTIN,
            libc::SIGTTOU,
            libc::SIGWINCH,
        ] {
            checked(libc::sigaction(sig, &action, std::ptr::null_mut()))?;
        }
        checked(libc::sigprocmask(
            libc::SIG_SETMASK,
            &action.sa_mask,
            std::ptr::null_mut(),
        ))?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::fd::OwnedFd;

    fn shell(script: &str) -> Pty {
        Pty::spawn(
            "/bin/sh",
            &["-c".into(), script.into()],
            Path::new("/"),
            TaskId::new(1).unwrap(),
            Size { cols: 91, rows: 27 },
            None,
            None,
        )
        .unwrap()
    }

    fn readable(fd: RawFd) {
        let mut event = libc::pollfd {
            fd,
            events: libc::POLLIN,
            revents: 0,
        };
        // SAFETY: one initialized descriptor, kept open by the caller.
        let ready = checked(unsafe { libc::poll(&mut event, 1, 3000) }).unwrap();
        assert_eq!(ready, 1, "timed out waiting on fd {fd}");
        assert_ne!(event.revents & (libc::POLLIN | libc::POLLHUP), 0);
    }

    fn pidfd(pty: &Pty) -> OwnedFd {
        // SAFETY: open a new pidfd for our not-yet-reaped child.
        unsafe {
            let fd = libc::syscall(libc::SYS_pidfd_open, pty.pid(), 0u32);
            OwnedFd::from_raw_fd(checked(fd as i32).unwrap())
        }
    }

    fn exit(pty: &mut Pty) -> ExitStatus {
        // Keep the exit barrier independent of master readiness and EOF.
        let pidfd = pidfd(pty);
        readable(pidfd.as_raw_fd());
        pty.try_wait().unwrap().unwrap()
    }

    fn expect(pty: &mut Pty, mut bytes: &[u8]) {
        let mut buf = [0; 128];
        while !bytes.is_empty() {
            readable(pty.as_raw_fd());
            let limit = bytes.len().min(buf.len());
            let n = pty.read(&mut buf[..limit]).unwrap();
            assert_ne!(n, 0, "unexpected EOF");
            assert_eq!(&buf[..n], &bytes[..n]);
            bytes = &bytes[n..];
        }
    }

    fn expect_eof(pty: &mut Pty) {
        readable(pty.as_raw_fd());
        assert_eq!(pty.read(&mut [0]).unwrap(), 0);
    }

    #[test]
    fn reviewed_interpreter_and_script_survive_name_loss_after_binding() {
        use std::fs;
        use std::os::unix::fs::{DirBuilderExt, PermissionsExt, symlink};

        let dir = Path::new("/tmp").join(format!("gx-{:032x}", gentrix_local::nonce().unwrap()));
        fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        let shell = dir.join("shell");
        let program = dir.join("script");
        symlink("/bin/sh", &shell).unwrap();
        fs::write(
            &program,
            format!("#!{} -e\nprintf '%s' \"$1\"\n", shell.display()),
        )
        .unwrap();
        fs::set_permissions(&program, fs::Permissions::from_mode(0o700)).unwrap();
        let path = program.to_str().unwrap();
        let version = gentrix_local::project::executable::pin(path)
            .unwrap()
            .version;
        let mut command = Command::new(path);
        reviewed::bind(&mut command, path, &["original file".into()], &version).unwrap();
        // The owner has checked both names. No path lookup may follow.
        fs::remove_file(shell).unwrap();
        fs::remove_file(program).unwrap();
        fs::remove_dir(dir).unwrap();
        let output = command.output().unwrap();
        assert!(output.status.success());
        assert_eq!(output.stdout, b"original file");
    }

    #[test]
    fn failed_exec_is_not_an_immediate_exit() {
        let failure = Pty::spawn(
            "/dev/null/not-a-program",
            &[],
            Path::new("/"),
            TaskId::new(1).unwrap(),
            Size::DEFAULT,
            None,
            None,
        );
        assert_eq!(failure.err().unwrap().raw_os_error(), Some(libc::ENOTDIR));
        let mut pty = shell("exit 127");
        let status = exit(&mut pty);
        assert_eq!(status.code(), Some(127));
        assert_eq!(pty.try_wait().unwrap(), Some(status));
        expect_eof(&mut pty);
    }

    #[test]
    fn foreground_tty_receives_resize_and_no_echo_input() {
        let mut pty = shell(
            r#"set -e
               test -t 0 && test -t 1 && test -t 2 || exit 1
               stty -echo
               stty size > /dev/tty
               IFS= read -r answer < /dev/tty
               test "$answer" = 'quiet input'
               stty size >&2"#,
        );
        expect(&mut pty, b"27 91\r\n");
        assert_eq!(pty.foreground().unwrap(), pty.pid() as i32);
        assert!(pty.try_wait().unwrap().is_none());
        // SAFETY: get status flags without modifying the live master.
        let flags = checked(unsafe { libc::fcntl(pty.as_raw_fd(), libc::F_GETFL) }).unwrap();
        assert_ne!(flags & libc::O_NONBLOCK, 0);
        let idle = pty.read(&mut [0]).unwrap_err();
        assert_eq!(idle.kind(), io::ErrorKind::WouldBlock);
        pty.resize(
            Size {
                cols: 123,
                rows: 42,
            },
            None,
        )
        .unwrap();
        assert_eq!(
            pty.resize(Size { cols: 0, rows: 42 }, None)
                .unwrap_err()
                .kind(),
            io::ErrorKind::InvalidInput
        );
        pty.write_all(b"quiet input\n").unwrap();
        assert!(exit(&mut pty).success());
        expect(&mut pty, b"42 123\r\n");
        expect_eof(&mut pty);
    }

    #[test]
    fn descendant_can_write_after_leader_reaped() {
        // Preserve a slave input fd for the asynchronous list: sh otherwise
        // redirects its stdin to /dev/null. The writer cannot finish early.
        let mut pty = shell(
            r#"stty -echo || exit 1
               trap '' HUP
               exec 3<&0
               (IFS= read -r line <&3 && printf 'tail:%s\n' "$line") &
               exit 17"#,
        );
        assert_eq!(exit(&mut pty).code(), Some(17));
        pty.write_all(b"release\n").unwrap();
        expect(&mut pty, b"tail:release\r\n");
        expect_eof(&mut pty);
        assert_eq!(pty.try_wait().unwrap().unwrap().code(), Some(17));
    }

    #[test]
    fn eof_is_not_exit_and_owner_teardown_reaps_the_child() {
        let mut pty = shell("exec </dev/null >/dev/null 2>&1; kill -STOP $$");
        let child = pidfd(&pty);
        expect_eof(&mut pty);
        assert!(pty.try_wait().unwrap().is_none());
        drop(pty);

        // SAFETY: the pidfd addresses this exact child, even after PID reuse.
        // WNOWAIT inspects without accidentally reaping on a broken teardown.
        let result = unsafe {
            let mut info: libc::siginfo_t = std::mem::zeroed();
            libc::waitid(
                libc::P_PIDFD,
                child.as_raw_fd() as libc::id_t,
                &mut info,
                libc::WEXITED | libc::WNOHANG | libc::WNOWAIT,
            )
        };
        assert_eq!(
            checked(result).unwrap_err().raw_os_error(),
            Some(libc::ECHILD)
        );
    }

    #[test]
    fn hangup_closes_master_but_preserves_wait_receipt() {
        let mut pty = shell("trap 'exit 23' HUP; printf ready; while :; do read -r line; done");
        expect(&mut pty, b"ready");
        pty.hangup().unwrap();
        pty.hangup().unwrap();
        assert_eq!(pty.as_raw_fd(), -1);
        assert_eq!(
            pty.write(b"x").unwrap_err().kind(),
            io::ErrorKind::BrokenPipe
        );
        assert_eq!(exit(&mut pty).code(), Some(23));
    }
}
