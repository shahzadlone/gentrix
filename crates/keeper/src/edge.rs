//! One readiness edge per observed revision. Register and notify under the
//! publisher's lock, but only poll after releasing it. The last disconnected
//! observer releases the fd even if the source stays quiet indefinitely.
use gentrix_local::Channel;
use gentrix_protocol::Refusal;
use std::{
    fs::File,
    io::{self, Write},
    os::fd::FromRawFd,
    sync::{Arc, Weak},
    time::{Duration, Instant},
};

/// A single absolute deadline survives unrelated publications. Register
/// under the source lock, then drop it before waiting on either descriptor.
pub(super) enum Wait<'a> {
    Poll,
    Until(&'a Channel, Instant),
    Change(&'a Channel),
}

impl<'a> Wait<'a> {
    pub fn bounded(channel: &'a Channel, millis: u32) -> Result<Self, Refusal> {
        match millis {
            0 => Ok(Self::Poll),
            1..=5000 => Ok(Self::Until(
                channel,
                Instant::now() + Duration::from_millis(millis.into()),
            )),
            _ => Err(Refusal::Invalid),
        }
    }

    pub fn pending(&self) -> bool {
        match self {
            Self::Poll => false,
            Self::Until(_, deadline) => Instant::now() < *deadline,
            Self::Change(_) => true,
        }
    }

    pub fn sleep(&self, wake: &File) -> Result<(), Refusal> {
        let result = match self {
            Self::Poll => unreachable!(),
            Self::Until(channel, deadline) => channel.wait_for_reader(wake, *deadline),
            Self::Change(channel) => channel.wait_for_change(wake),
        };
        match result {
            Ok(()) => Ok(()),
            Err(e) if e.kind() == io::ErrorKind::TimedOut => Ok(()),
            Err(_) => Err(Refusal::Offline),
        }
    }
}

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
