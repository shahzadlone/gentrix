//! A connection owns at most one view. A new connection never inherits its grants.
#![forbid(unsafe_code)]
mod grid;
pub use gentrix_local::Interrupt;
use gentrix_local::{Peer, Service, nonce};
use gentrix_protocol::*;
pub use grid::Grid;
use std::io;

/// A single complete OSC 133 range from one presentation. Positions in
/// this text are not screen coordinates: the prompt may share its row.
pub struct MarkedCut {
    pub frame: Revision,
    pub rows: Vec<HistoryRow>,
}

impl MarkedCut {
    pub fn into_text(self) -> String {
        let mut rows = self.rows.into_iter();
        let Some(first) = rows.next() else {
            return String::new();
        };
        let mut text = first.text;
        let mut wrapped = first.wrapped;
        for row in rows {
            if !wrapped {
                text.push('\n');
            }
            text.push_str(&row.text);
            wrapped = row.wrapped;
        }
        text
    }
}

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
    /// Reconnect only to an existing keeper; never create a new one.
    pub fn reconnect(instance: Instance) -> io::Result<Self> {
        Ok(Self {
            peer: gentrix_local::reconnect(instance)?,
        })
    }
    pub fn connect() -> io::Result<Self> {
        Ok(Self {
            peer: Peer::connect(Service::Node)?,
        })
    }
    pub fn text_view() -> io::Result<Self> {
        let peer = Peer::text_view()?;
        if !peer.supports("viewport.v1") || !peer.supports("viewport.cells") {
            return Err(io::Error::other(
                "host cannot supply a mapped text viewport",
            ));
        }
        Ok(Self { peer })
    }
    pub fn interrupt_handle(&self) -> io::Result<Interrupt> {
        self.peer.interrupt_handle()
    }
    pub fn supports(&self, name: &str) -> bool {
        self.peer.supports(name)
    }
    pub fn instance(&self) -> Instance {
        self.peer.instance
    }
    /// The consumer fd is only a cancellation source. An older host may
    /// return an empty page when its bounded read reaches its deadline.
    pub fn wait_events(
        &mut self,
        after: EventCursor,
        consumer: &impl std::os::fd::AsFd,
    ) -> io::Result<Outcome> {
        self.peer.wait_events(after, consumer.as_fd())
    }
    /// Abort the read if the consumer disconnects. Drop this client on error.
    pub fn wait_bounded(
        &mut self,
        action: Action,
        consumer: &impl std::os::fd::AsFd,
    ) -> io::Result<Outcome> {
        self.peer.wait_bounded(action, consumer.as_fd())
    }
    pub fn wait_pressure(
        &mut self,
        after: Option<Revision>,
        consumer: &impl std::os::fd::AsFd,
    ) -> io::Result<Outcome> {
        self.peer.wait_pressure(after, consumer.as_fd())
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
    pub fn open(&mut self, launch: Launch, placement: Option<Placement>) -> io::Result<Target> {
        let action = match placement {
            Some(placement) => Action::Split { launch, placement },
            None => Action::Open(launch),
        };
        let Outcome::Opened(target) = self.checked(action)? else {
            return Err(unexpected());
        };
        Ok(target)
    }
    pub fn inventory(&mut self) -> io::Result<(Vec<Status>, Vec<Target>)> {
        match self.checked(Action::List {})? {
            Outcome::Inventory(live) => Ok((live, Vec::new())),
            Outcome::PartialInventory { live, unavailable } => Ok((live, unavailable)),
            _ => Err(unexpected()),
        }
    }
    pub fn temporaries(&mut self) -> io::Result<Vec<Temporary>> {
        let Outcome::Temporaries(sessions) = self.checked(Action::Temporaries {})? else {
            return Err(unexpected());
        };
        if sessions.len() > MAX_TEMPORARIES
            || sessions
                .iter()
                .any(|s| s.target.instance != self.instance() || validate_purpose(&s.name).is_err())
        {
            return Err(unexpected());
        }
        Ok(sessions)
    }
    pub fn resolve(&mut self, selector: Selector) -> io::Result<Location> {
        let Outcome::Located(location) = self.checked(Action::Resolve(selector))? else {
            return Err(unexpected());
        };
        if location.target.instance != self.instance() {
            return Err(unexpected());
        }
        Ok(*location)
    }
    /// The approval is meaningful only on this connection. Never fall back
    /// here from a refused or uncertain durable operation.
    pub fn review_emergency(
        &mut self,
        scope: EmergencyTarget,
    ) -> Result<(ReviewId, Member), Refusal> {
        if !self.supports("run.emergency") {
            return Err(Refusal::Unsupported);
        }
        if scope.target.instance != self.instance() {
            return Err(Refusal::Stale);
        }
        match self
            .request(Action::ReviewEmergency(scope))
            .map_err(|_| Refusal::Unknown)?
        {
            Outcome::Refused(reason) => Err(reason),
            Outcome::Review {
                review,
                mut members,
            } if members.len() == 1 => {
                let member = members.pop().unwrap();
                let s = &member.status;
                if s.target != scope.target
                    || s.exit.is_some()
                    || s.eof
                    || member.executable.is_none()
                    || s.grants.writer.owner.is_some()
                    || s.grants.size.owner.is_some()
                {
                    return Err(Refusal::Unknown);
                }
                Ok((review, member))
            }
            _ => Err(Refusal::Unknown),
        }
    }

    pub fn emergency_stop(
        &mut self,
        scope: EmergencyTarget,
        review: ReviewId,
    ) -> Result<EmergencyReceipt, Refusal> {
        match self
            .request(Action::EmergencyStop { review })
            .map_err(|_| Refusal::Unknown)?
        {
            Outcome::Refused(reason) => Err(reason),
            Outcome::Emergency(receipt)
                if receipt.review == review && receipt.scope == scope && !receipt.durable =>
            {
                Ok(receipt)
            }
            _ => Err(Refusal::Unknown),
        }
    }

    pub fn wait(&mut self, target: Target, millis: u32) -> io::Result<Status> {
        let Outcome::Status(status) = self.checked(Action::Wait { target, millis })? else {
            return Err(unexpected());
        };
        Ok(status)
    }
    pub fn link(&mut self, cell: LinkCell) -> io::Result<Result<String, Refusal>> {
        match self.request(Action::Link(cell))? {
            Outcome::Link { cell: seen, uri } if seen == cell && inspectable_uri(&uri) => {
                Ok(Ok(uri))
            }
            Outcome::Refused(reason) => Ok(Err(reason)),
            _ => Err(unexpected()),
        }
    }
    pub fn marked(
        &mut self,
        target: Target,
        frame: Option<Revision>,
        scope: MarkedScope,
        styled: bool,
    ) -> io::Result<Result<MarkedCut, Refusal>> {
        match self.request(Action::Marked {
            target,
            frame,
            scope,
            styled,
        })? {
            Outcome::Refused(reason) => Ok(Err(reason)),
            Outcome::Marked {
                target: seen,
                frame: cut,
                scope: kind,
                rows,
            } if seen == target
                && frame.is_none_or(|f| f == cut)
                && kind == scope
                && (1..=512).contains(&rows.len())
                && !rows.last().unwrap().wrapped
                && rows.iter().all(|row| {
                    !row.text.contains(['\0', '\n', '\r'])
                        && row.spans.is_none()
                        && row.paint.as_ref().is_none_or(|runs| {
                            styled && gentrix_protocol::validate_paints(&row.text, runs).is_ok()
                        })
                })
                && rows.iter().map(|row| row.text.len()).sum::<usize>() <= 64 * 1024 =>
            {
                Ok(Ok(MarkedCut { frame: cut, rows }))
            }
            _ => Err(unexpected()),
        }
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
    /// Observe a free grant without acquiring it. A later View::grant checks
    /// this same generation, even if another owner has already detached.
    pub fn attach_idle(
        self,
        target: Target,
        right: Right,
        expected: Option<Revision>,
    ) -> io::Result<View> {
        let view = self.attach(target)?;
        let grant = match right {
            Right::Write => view.grants.writer,
            Right::Size => view.grants.size,
        };
        if expected.is_some_and(|generation| generation != grant.generation) {
            return Err(io::Error::other(Refused(Refusal::Stale)));
        }
        // Disconnect clears the owner without necessarily advancing its
        // generation. Never queue behind a writer seen at attach time.
        if grant.owner.is_some() {
            return Err(io::Error::other(Refused(Refusal::Busy)));
        }
        Ok(view)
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
            releases: Vec::new(),
        })
    }
}
/// Preserve a service refusal separately from transport and decoding errors.
#[derive(Debug)]
pub struct Refused(pub Refusal);

impl std::fmt::Display for Refused {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Gentrix: {:?}", self.0)
    }
}
impl std::error::Error for Refused {}

fn check(o: Outcome) -> io::Result<Outcome> {
    match o {
        Outcome::Refused(r) => Err(io::Error::other(Refused(r))),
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
    releases: Vec<u16>,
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
        if right == Right::Write {
            self.sequence = Revision(0);
            self.releases.clear();
        }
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
    /// A refusal is a known non-effect except for Unknown. A lost reply is
    /// never a reason to submit another operation, even at the same frame.
    pub fn maintain(
        &mut self,
        frame: Revision,
        operation: Maintenance,
    ) -> io::Result<Result<Status, Refusal>> {
        match self.client.request(Action::Maintain {
            target: self.target,
            view: self.id,
            generation: self.grants.writer.generation,
            frame,
            operation,
        })? {
            Outcome::Status(s)
                if s.target == self.target
                    && s.frame > frame
                    && s.grants.writer == self.grants.writer =>
            {
                if operation == Maintenance::Reset {
                    self.releases.clear();
                }
                Ok(Ok(s))
            }
            Outcome::Refused(r) => Ok(Err(r)),
            _ => Err(unexpected()),
        }
    }

    pub fn send(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.input(InputKind::Bytes, bytes)
    }
    pub fn paste(&mut self, bytes: &[u8], bracketed: bool) -> io::Result<usize> {
        self.insert(bytes, bracketed, false)
    }
    /// One keeper gesture; the byte count excludes the encoded Enter.
    pub fn paste_and_enter(&mut self, bytes: &[u8], bracketed: bool) -> io::Result<usize> {
        if !self.client.supports("terminal.submit") {
            return Err(io::Error::other(Refused(Refusal::Unsupported)));
        }
        self.insert(bytes, bracketed, true)
    }
    fn insert(&mut self, bytes: &[u8], bracketed: bool, submit: bool) -> io::Result<usize> {
        validate_paste(bytes, bracketed)
            .map_err(|_| io::Error::other("invalid paste length, UTF-8 or control character"))?;
        if bytes.len() <= INPUT_MAX {
            let kind = match (bracketed, submit) {
                (true, true) => InputKind::PasteSubmit,
                (false, true) => InputKind::PlainSubmit,
                (true, false) => InputKind::Paste,
                (false, false) => InputKind::PlainPaste,
            };
            return self.input(kind, bytes);
        }
        let chunks = bytes.chunks(INPUT_MAX);
        let last = chunks.len() - 1;
        for (index, chunk) in chunks.enumerate() {
            if index == last {
                let kind = if submit {
                    InputKind::PasteSubmitEnd
                } else {
                    InputKind::PasteEnd
                };
                return self.input(kind, chunk);
            }
            let kind = if index == 0 {
                InputKind::PasteStart
            } else {
                InputKind::PasteMore
            };
            self.input(kind, chunk)?;
        }
        unreachable!()
    }
    /// A release belongs only to a press encoded for this generation.
    /// Ordinary shells do not need a second round trip for every key.
    /// Return actual PTY bytes, not the length of the physical key record.
    pub fn key(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let event = KeyEvent::parse(bytes).map_err(|_| io::ErrorKind::InvalidInput)?;
        if event.action != 2 {
            if let Some(index) = self.releases.iter().position(|&code| code == event.code) {
                self.releases.swap_remove(index);
            } else if event.action == 3 {
                return Ok(0);
            }
        }
        let Outcome::Keyed { bytes, release } = self.submit(InputKind::Key, bytes)? else {
            return Err(unexpected());
        };
        if release && event.action == 1 {
            self.releases.push(event.code);
        }
        Ok(bytes as usize)
    }

    /// Stale or unpaired pointer events consume sequence credit but write no
    /// bytes. Never substitute raw input if tracking was disabled in flight.
    pub fn mouse(&mut self, bytes: &[u8]) -> io::Result<usize> {
        MouseEvent::parse(bytes).map_err(|_| io::ErrorKind::InvalidInput)?;
        self.input(InputKind::Mouse, bytes)
    }

    fn submit(&mut self, kind: InputKind, bytes: &[u8]) -> io::Result<Outcome> {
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
            kind,
            length: bytes.len() as u32,
        };
        let response = check(self.client.peer.call(Action::Input(input), bytes)?)?;
        self.sequence = sequence;
        Ok(response)
    }

    fn input(&mut self, kind: InputKind, bytes: &[u8]) -> io::Result<usize> {
        match (kind, self.submit(kind, bytes)?) {
            (InputKind::PasteStart | InputKind::PasteMore, Outcome::Staged { bytes: n })
                if n as usize == bytes.len() =>
            {
                Ok(0)
            }
            (InputKind::PasteStart | InputKind::PasteMore, _) => Err(unexpected()),
            (_, Outcome::Written { bytes: n }) => Ok(n as usize),
            (_, Outcome::PasteStopped { bytes: n }) => Err(io::Error::other(format!(
                "paste stopped after {n} payload bytes; not retried"
            ))),
            _ => Err(unexpected()),
        }
    }
    pub fn detach(mut self) -> io::Result<()> {
        let Outcome::Accepted {} = self.client.checked(Action::Detach { view: self.id })? else {
            return Err(unexpected());
        };
        Ok(())
    }
}
