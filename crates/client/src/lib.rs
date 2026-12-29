//! A connection owns at most one view. A new connection never inherits its grants.
#![forbid(unsafe_code)]
use gentrix_local::{Peer, Service, nonce};
use gentrix_protocol::*;
use std::{io, path::Path};

pub struct Client {
    peer: Peer,
}
fn unexpected() -> io::Error {
    io::Error::other("unexpected reply from local service")
}
impl Client {
    /// Start missing local services, never a replacement for an unverified peer.
    pub fn start() -> io::Result<Self> {
        Ok(Self {
            peer: gentrix_local::start()?,
        })
    }
    pub fn connect() -> io::Result<Self> {
        Ok(Self {
            peer: Peer::connect(Service::Node)?,
        })
    }
    pub fn instance(&self) -> Instance {
        self.peer.instance
    }
    pub fn request(&mut self, action: Action) -> io::Result<Outcome> {
        self.peer.call(action, &[])
    }
    fn checked(&mut self, action: Action) -> io::Result<Outcome> {
        check(self.request(action)?)
    }
    pub fn operation_id() -> io::Result<OperationId> {
        Ok(OperationId::new(nonce()?).unwrap())
    }
    pub fn open(
        &mut self,
        operation: OperationId,
        program: String,
        args: Vec<String>,
        cwd: &Path,
        size: Size,
    ) -> io::Result<Target> {
        let launch = Launch {
            operation,
            instance: self.instance(),
            program,
            args,
            cwd: cwd.to_str().ok_or(io::ErrorKind::InvalidInput)?.into(),
            size,
        };
        let Outcome::Opened(target) = self.checked(Action::Open(launch))? else {
            return Err(unexpected());
        };
        Ok(target)
    }
    pub fn list(&mut self) -> io::Result<Vec<Status>> {
        let Outcome::Inventory(list) = self.checked(Action::List {})? else {
            return Err(unexpected());
        };
        Ok(list)
    }
    pub fn resolve(&mut self, pane: PaneId) -> io::Result<Status> {
        self.list()?
            .into_iter()
            .find(|s| s.target.pane == pane)
            .ok_or_else(|| io::Error::new(io::ErrorKind::NotFound, "pane not found on this keeper"))
    }
    pub fn wait(&mut self, target: Target, millis: u32) -> io::Result<Status> {
        let Outcome::Status(status) = self.checked(Action::Wait { target, millis })? else {
            return Err(unexpected());
        };
        Ok(status)
    }
    /// after=None requests the first cut. Subsequent waits coalesce obsolete
    /// frames; on a quiet five-second interval no screen data is resent.
    pub fn snapshot(
        &mut self,
        target: Target,
        after: Option<Revision>,
    ) -> io::Result<Option<Snapshot>> {
        let action = match after {
            Some(after) => Action::Watch { target, after },
            None => Action::Capture { target },
        };
        match self.checked(action)? {
            Outcome::Snapshot {
                frame,
                text,
                cursor,
                cursor_utf16,
                finished,
            } => Ok(Some(Snapshot {
                frame,
                text,
                cursor,
                cursor_utf16,
                finished,
            })),
            Outcome::Unchanged {} => Ok(None),
            _ => Err(unexpected()),
        }
    }
    pub fn attach(mut self, target: Target) -> io::Result<View> {
        let Outcome::Attached { view, grants } = self.checked(Action::Attach { target })? else {
            return Err(unexpected());
        };
        Ok(View {
            client: self,
            target,
            id: view,
            grants,
            sequence: Revision(0),
        })
    }
}
fn check(o: Outcome) -> io::Result<Outcome> {
    match o {
        Outcome::Refused(r) => Err(io::Error::other(format!("Gentrix: {r:?}"))),
        other => Ok(other),
    }
}
pub struct Snapshot {
    pub frame: Revision,
    pub text: String,
    pub cursor: Option<(u16, u16)>,
    pub cursor_utf16: Option<u32>,
    pub finished: bool,
}
pub struct View {
    client: Client,
    target: Target,
    id: ViewId,
    grants: Grants,
    sequence: Revision,
}
impl View {
    pub fn id(&self) -> ViewId {
        self.id
    }
    pub fn grant(&mut self, right: Right) -> io::Result<()> {
        let current = match right {
            Right::Write => &mut self.grants.writer,
            Right::Size => &mut self.grants.size,
        };
        let Outcome::Granted(grant) = self.client.checked(Action::Grant {
            view: self.id,
            right,
            expected: current.generation,
        })?
        else {
            return Err(unexpected());
        };
        *current = grant;
        Ok(())
    }
    pub fn resize(&mut self, size: Size) -> io::Result<Status> {
        let Outcome::Status(status) = self.client.checked(Action::Resize {
            view: self.id,
            generation: self.grants.size.generation,
            size,
        })?
        else {
            return Err(unexpected());
        };
        Ok(status)
    }
    pub fn send(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if bytes.is_empty() || bytes.len() > INPUT_MAX {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let sequence = self
            .sequence
            .next()
            .map_err(|_| io::ErrorKind::InvalidInput)?;
        let input = Input {
            target: self.target,
            view: self.id,
            generation: self.grants.writer.generation,
            sequence,
            kind: InputKind::Bytes,
            length: bytes.len() as u32,
        };
        let Outcome::Written { bytes: n } =
            check(self.client.peer.call(Action::Input(input), bytes)?)?
        else {
            return Err(unexpected());
        };
        self.sequence = sequence;
        Ok(n as usize)
    }
    pub fn detach(mut self) -> io::Result<()> {
        let Outcome::Accepted {} = self.client.checked(Action::Detach { view: self.id })? else {
            return Err(unexpected());
        };
        Ok(())
    }
}
