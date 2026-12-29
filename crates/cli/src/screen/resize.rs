use gentrix_protocol::Size;
use std::{
    fs::File,
    io::{self, Read},
    os::fd::FromRawFd,
};

// Install before starting the reader so it inherits the blocked signal. A
// quiet guest need not produce another frame for the local view to reflow.
pub(super) struct Resize {
    pub fd: File,
    prior: libc::sigset_t,
}

impl Resize {
    pub fn watch() -> io::Result<Self> {
        // SAFETY: both masks live through these synchronous calls; signalfd
        // copies the mask and returns an owned descriptor on success.
        unsafe {
            let mut mask = std::mem::zeroed();
            let mut prior = std::mem::zeroed();
            libc::sigemptyset(&mut mask);
            libc::sigaddset(&mut mask, libc::SIGWINCH);
            let raw = libc::signalfd(-1, &mask, libc::SFD_NONBLOCK | libc::SFD_CLOEXEC);
            if raw < 0 {
                return Err(io::Error::last_os_error());
            }
            let fd = File::from_raw_fd(raw);
            let err = libc::pthread_sigmask(libc::SIG_BLOCK, &mask, &mut prior);
            if err != 0 {
                return Err(io::Error::from_raw_os_error(err));
            }
            Ok(Self { fd, prior })
        }
    }

    pub fn changed(&mut self) -> io::Result<()> {
        self.fd
            .read_exact(&mut [0; size_of::<libc::signalfd_siginfo>()])
    }
}

impl Drop for Resize {
    fn drop(&mut self) {
        // SAFETY: restore the saved mask on the same attachment thread.
        unsafe {
            libc::pthread_sigmask(libc::SIG_SETMASK, &self.prior, std::ptr::null_mut());
        }
    }
}

pub(super) fn dimensions() -> io::Result<Size> {
    // SAFETY: ioctl writes one winsize into the local struct, not the guest.
    unsafe {
        let mut size: libc::winsize = std::mem::zeroed();
        if libc::ioctl(libc::STDOUT_FILENO, libc::TIOCGWINSZ, &mut size) < 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(Size {
            cols: size.ws_col,
            rows: size.ws_row,
        })
    }
}
