//! Launch an already reviewed file, not a fresh path lookup. In particular,
//! execvp can silently feed an unrecognized executable to /bin/sh on ENOEXEC.
use gentrix_local::project::executable;
use std::{
    env,
    ffi::{CString, OsStr, OsString},
    io,
    os::{
        fd::AsRawFd,
        unix::{ffi::OsStringExt, process::CommandExt},
    },
    process::Command,
};

// Build the two null-terminated vectors entirely before fork.
struct Vector {
    _storage: Vec<CString>,
    pointers: Vec<*const libc::c_char>,
}

// SAFETY: every non-null pointer refers to an immutable owned CString buffer.
// Moving Vector never moves those buffers. Only execveat reads the pointers.
unsafe impl Send for Vector {}
unsafe impl Sync for Vector {}

impl Vector {
    fn new(storage: Vec<CString>) -> Self {
        let pointers = storage
            .iter()
            .map(|s| s.as_ptr())
            .chain([std::ptr::null()])
            .collect();
        Self {
            _storage: storage,
            pointers,
        }
    }

    fn as_ptr(&self) -> *const *const libc::c_char {
        self.pointers.as_ptr()
    }
}

fn variable(mut name: OsString, value: &OsStr) -> CString {
    name.push("=");
    name.push(value);
    CString::new(name.into_vec()).expect("environment entries cannot contain NUL")
}

pub(super) fn bind(
    command: &mut Command,
    program: &str,
    args: &[String],
    expected: &str,
) -> io::Result<()> {
    let pinned = executable::pin(program).map_err(|_| io::ErrorKind::NotFound)?;
    if pinned.version != expected {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let argv = Vector::new(
        std::iter::once(program)
            .chain(args.iter().map(String::as_str))
            .map(CString::new)
            .collect::<Result<_, _>>()?,
    );
    // Use the same overrides and removals as ordinary PTYs without relying
    // on the ordering of Command's environment setup relative to pre_exec.
    let mut vars = env::vars_os()
        .filter(|(key, _)| !command.get_envs().any(|(overridden, _)| overridden == key))
        .map(|(key, value)| variable(key, &value))
        .collect::<Vec<_>>();
    vars.extend(
        command
            .get_envs()
            .filter_map(|(key, value)| value.map(|v| variable(key.into(), v))),
    );
    let envp = Vector::new(vars);
    command.env_clear();
    let script = pinned.format == "script";
    // SAFETY: runs after start_session and its close_range. No allocation,
    // PATH search, locks or unwinding. The closure owns the FD and vectors.
    unsafe {
        command.pre_exec(move || {
            let fd = pinned.file.as_raw_fd();
            // The kernel passes /dev/fd/N to a shebang interpreter. Keep
            // only that O_PATH handle available; ELF needs no inherited FD.
            if script && libc::fcntl(fd, libc::F_SETFD, 0) == -1 {
                return Err(io::Error::last_os_error());
            }
            libc::execveat(
                fd,
                c"".as_ptr(),
                argv.as_ptr().cast(),
                envp.as_ptr().cast(),
                libc::AT_EMPTY_PATH,
            );
            Err(io::Error::last_os_error())
        });
    }
    Ok(())
}
