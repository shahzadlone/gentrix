//! One readiness edge per observed revision. Register and notify under the
//! publisher's lock, but only poll after releasing it. The last disconnected
//! observer releases the fd even if the source stays quiet indefinitely.
use gentrix_protocol::Refusal;
use std::{
    fs::File,
    io::Write,
    os::fd::FromRawFd,
    sync::{Arc, Weak},
};

#[derive(Default)]
pub(super) struct Edge(Weak<File>);

impl Edge {
    pub fn listen(&mut self) -> Result<Arc<File>, Refusal> {
        if let Some(wake) = self.0.upgrade() {
            return Ok(wake);
        }
        // SAFETY: eventfd takes scalar arguments and returns an owned fd on success.
        let fd = unsafe { libc::eventfd(0, libc::EFD_NONBLOCK | libc::EFD_CLOEXEC) };
        if fd < 0 {
            return Err(Refusal::Exhausted);
        }
        // SAFETY: ownership of the new descriptor passes to File exactly once.
        let wake = Arc::new(unsafe { File::from_raw_fd(fd) });
        self.0 = Arc::downgrade(&wake);
        Ok(wake)
    }

    pub fn notify(&mut self) {
        if let Some(wake) = std::mem::take(&mut self.0).upgrade() {
            // Never read the counter. Every observer sees this signal, even
            // if publication wins the race with entering poll. One write per fd.
            (&*wake)
                .write_all(&1_u64.to_ne_bytes())
                .expect("an unused eventfd can accept one notification");
        }
    }
}
