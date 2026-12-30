//! Private socketpairs between copies of the same keeper executable. No
//! listening address, client negotiation, token, or guest-accessible handle.
use super::*;
use std::os::fd::{AsFd, OwnedFd};

pub struct OwnerPipe(Channel);

impl AsFd for OwnerPipe {
    fn as_fd(&self) -> BorrowedFd<'_> {
        self.0.stream.as_fd()
    }
}

impl OwnerPipe {
    fn new(stream: UnixStream) -> io::Result<Self> {
        let mut channel = Channel::new(stream)?;
        channel.methods = METHODS.iter().map(|name| (*name).to_owned()).collect();
        Ok(Self(channel))
    }

    pub fn pair() -> io::Result<(Self, Stdio)> {
        let (local, remote) = UnixStream::pair()?;
        Ok((Self::new(local)?, Stdio::from(OwnedFd::from(remote))))
    }

    pub fn inherited(fd: impl AsFd) -> io::Result<Self> {
        let stream = UnixStream::from(fd.as_fd().try_clone_to_owned()?);
        let pid = credentials(&stream)?.pid;
        // SAFETY: getppid has no arguments or failure case. The scope
        // launcher must have exec'd in place, not installed another broker.
        if pid <= 1 || pid != unsafe { libc::getppid() } {
            return Err(io::ErrorKind::PermissionDenied.into());
        }
        verify(&stream, Some(Service::Keeper))?;
        Self::new(stream)
    }

    pub fn send(&mut self, message: &impl Serialize) -> io::Result<()> {
        self.0.send(message)
    }

    pub fn receive<T: DeserializeOwned>(&mut self) -> io::Result<T> {
        self.0.receive()
    }

    pub fn next_record<T: DeserializeOwned>(&mut self) -> io::Result<T> {
        wait_readable(&self.0.stream, None, None)?;
        self.receive()
    }

    pub fn call(
        &mut self,
        id: Revision,
        order: &impl Serialize,
        bytes: &[u8],
    ) -> io::Result<Outcome> {
        if bytes.len() > INPUT_MAX {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        self.send(order)?;
        self.0.stream.write_all(bytes)?;
        self.0.reply(id)
    }

    pub fn input(&mut self, len: u32) -> io::Result<Vec<u8>> {
        if len as usize > INPUT_MAX {
            return Err(io::ErrorKind::InvalidData.into());
        }
        let mut bytes = vec![0; len as usize];
        self.0.stream.read_exact(&mut bytes)?;
        Ok(bytes)
    }

    pub fn respond(&mut self, id: Revision, outcome: Outcome) -> io::Result<()> {
        self.0.respond(id, outcome)
    }

    /// The verifier's private socket is close-on-exec. An explicit exec
    /// failure sends a record instead. Never reinterpret a timeout as EOF.
    pub fn exec_closed(&mut self) -> io::Result<bool> {
        Ok(self.0.stream.read(&mut [0])? == 0)
    }
}
