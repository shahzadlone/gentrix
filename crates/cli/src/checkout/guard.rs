//! Linux x86-64: git status can start filters even for a read. This guard
//! applies only to the child running the fixed status builtin, never the desk.
use super::*;

#[cfg(not(target_arch = "x86_64"))]
pub(super) fn confine(_: &mut Command, _: Instant) -> Result<(), Refusal> {
    Err(Refusal::Unsupported)
}

#[cfg(target_arch = "x86_64")]
pub(super) fn confine(command: &mut Command, deadline: Instant) -> Result<(), Refusal> {
    use std::os::unix::process::CommandExt;
    let remaining = deadline
        .checked_duration_since(Instant::now())
        .ok_or(Refusal::Offline)?;
    let seconds = remaining.as_secs_f64().ceil().max(1.) as u32;
    let parent = std::process::id();
    // Native Linux seccomp_data starts with the syscall number and audit
    // architecture. Reject other ABIs and x32 rather than comparing wrong IDs.
    let insn = |code: u32, jt, jf, k| libc::sock_filter {
        code: code as u16,
        jt,
        jf,
        k,
    };
    let load = |offset| insn(libc::BPF_LD | libc::BPF_W | libc::BPF_ABS, 0, 0, offset);
    let eq = |k, yes, no| insn(libc::BPF_JMP | libc::BPF_JEQ | libc::BPF_K, yes, no, k);
    let ret = |decision| insn(libc::BPF_RET | libc::BPF_K, 0, 0, decision);
    let deny = ret(libc::SECCOMP_RET_ERRNO | libc::EPERM as u32);
    let mut rules = vec![
        load(4),
        eq(0xc000003e, 1, 0),
        deny,
        load(0),
        insn(
            libc::BPF_JMP | libc::BPF_JGE | libc::BPF_K,
            0,
            1,
            0x40000000,
        ),
        deny,
    ];
    for call in [
        libc::SYS_fork,
        libc::SYS_vfork,
        libc::SYS_clone,
        libc::SYS_clone3,
        libc::SYS_socket,
        libc::SYS_socketpair,
        libc::SYS_connect,
        libc::SYS_io_uring_setup,
    ] {
        rules.extend([eq(call as u32, 0, 1), deny]);
    }
    rules.push(ret(libc::SECCOMP_RET_ALLOW));
    // SAFETY: the child touches only preallocated memory and uses Linux
    // syscalls until exec. The kernel copies the filter in PR_SET_SECCOMP.
    unsafe {
        command.pre_exec(move || {
            let program = libc::sock_fprog {
                len: rules.len() as u16,
                filter: rules.as_ptr().cast_mut(),
            };
            let mut mask = std::mem::zeroed::<libc::sigset_t>();
            libc::sigemptyset(&mut mask);
            libc::sigaddset(&mut mask, libc::SIGALRM);
            if libc::signal(libc::SIGALRM, libc::SIG_DFL) == libc::SIG_ERR
                || libc::sigprocmask(libc::SIG_UNBLOCK, &mask, std::ptr::null_mut()) < 0
                || libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL) < 0
                || libc::getppid() as u32 != parent
                || libc::syscall(
                    libc::SYS_close_range,
                    3u32,
                    u32::MAX,
                    libc::CLOSE_RANGE_CLOEXEC,
                ) < 0
                || libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) < 0
                || libc::prctl(libc::PR_SET_SECCOMP, libc::SECCOMP_MODE_FILTER, &program) < 0
            {
                return Err(io::ErrorKind::PermissionDenied.into());
            }
            libc::alarm(seconds);
            Ok(())
        });
    }
    Ok(())
}
