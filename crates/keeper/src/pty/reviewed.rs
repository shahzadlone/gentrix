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
    // Enter the pinned ELF directly. Asking the kernel to execute a script
    // would look up each interpreter by name again *after* our last check.
    // Each shebang consumes argv[0], prepending [interpreter, arg?, script].
    let mut words = Vec::with_capacity(1 + 2 * pinned.interpreters.len() + args.len());
    let name = pinned
        .interpreters
        .last()
        .map_or(program, |i| i.program.as_str());
    words.push(CString::new(name)?);
    for step in pinned.interpreters.iter().rev() {
        if let Some(arg) = &step.argument {
            words.push(CString::new(arg.as_str())?);
        }
        words.push(CString::new(format!(
            "/dev/fd/{}",
            step.script.as_raw_fd()
        ))?);
    }
    for arg in args {
        words.push(CString::new(arg.as_str())?);
    }
    let argv = Vector::new(words);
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
    // SAFETY: runs after start_session and its close_range. No allocation,
    // PATH search, locks or unwinding. The closure owns the FD and vectors.
    unsafe {
        command.pre_exec(move || {
            // Only the script O_PATH handles need to survive exec.
            for step in &pinned.interpreters {
                if libc::fcntl(step.script.as_raw_fd(), libc::F_SETFD, 0) == -1 {
                    return Err(io::Error::last_os_error());
                }
            }
            libc::execveat(
                pinned.binary.as_raw_fd(),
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
