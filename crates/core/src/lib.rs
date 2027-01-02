//! Deterministic owner transitions. No process handles, transport or clock.
#![forbid(unsafe_code)]
use gentrix_protocol::{
    Grant, Grants, INPUT_MAX, Input, InputKind, Instance, Refusal, Resource, Revision, Right,
    Target, ViewId,
};
use std::collections::BTreeSet;

pub mod layout;

const EMPTY: Grant = Grant {
    owner: None,
    generation: Revision(0),
};
const MAX_VIEWS: usize = 64;

/// A job has exactly one writer and a separately elected geometry owner.
/// Connection teardown must detach its views even when a client disappears.
pub struct Control {
    target: Target,
    resource: Resource,
    views: BTreeSet<ViewId>,
    grants: Grants,
    sequence: Revision,
    paste: bool,
    writing: bool,
}
impl Control {
    pub fn new(target: Target, resource: Resource) -> Self {
        Self {
            target,
            resource,
            views: BTreeSet::new(),
            grants: Grants {
                writer: EMPTY,
                size: EMPTY,
            },
            sequence: Revision(0),
            paste: false,
            writing: false,
        }
    }
    pub fn grants(&self) -> Grants {
        self.grants
    }
    pub fn attach(&mut self, target: Target, view: ViewId) -> Result<Grants, Refusal> {
        if self.target != target {
            return Err(Refusal::Stale);
        }
        if self.views.len() >= MAX_VIEWS {
            return Err(Refusal::Busy);
        }
        if !self.views.insert(view) {
            return Err(Refusal::Conflict);
        }
        Ok(self.grants)
    }
    fn current(&self, right: Right) -> Grant {
        match right {
            Right::Write => self.grants.writer,
            Right::Size => self.grants.size,
        }
    }
    pub fn check(&self, view: ViewId, right: Right, expected: Revision) -> Result<(), Refusal> {
        if self.resource != Resource::Terminal {
            return Err(Refusal::Unsupported);
        }
        let grant = self.current(right);
        if expected != grant.generation {
            return Err(Refusal::Stale);
        }
        if grant.owner != Some(view) {
            return Err(Refusal::Denied);
        }
        Ok(())
    }
    pub fn change(
        &mut self,
        view: ViewId,
        right: Right,
        expected: Revision,
        acquire: bool,
    ) -> Result<Grant, Refusal> {
        if self.resource != Resource::Terminal {
            return Err(Refusal::Unsupported);
        }
        if !self.views.contains(&view) {
            return Err(Refusal::Denied);
        }
        let current = self.current(right);
        if current.generation != expected {
            return Err(Refusal::Stale);
        }
        if acquire {
            if current.owner == Some(view) {
                return Ok(current);
            }
            if current.owner.is_some() {
                return Err(Refusal::Busy);
            }
        } else {
            self.check(view, right, expected)?;
        }
        if right == Right::Write && (self.paste || self.writing) {
            return Err(Refusal::Busy);
        }
        let grant = Grant {
            generation: expected.next()?,
            owner: acquire.then_some(view),
        };
        match right {
            Right::Write => {
                self.grants.writer = grant;
                self.sequence = Revision(0);
            }
            Right::Size => self.grants.size = grant,
        }
        Ok(grant)
    }
    /// Caller must discard the unwritten suffix before detaching. A disconnected
    /// paste is aborted, never continued in the next writer's generation.
    pub fn detach(&mut self, view: ViewId) {
        self.views.remove(&view);
        if self.grants.writer.owner == Some(view) {
            self.grants.writer.owner = None;
            self.paste = false;
            self.writing = false;
        }
        if self.grants.size.owner == Some(view) {
            self.grants.size.owner = None;
        }
    }
    pub fn begin(&mut self, input: &Input) -> Result<(), Refusal> {
        if self.target != input.target {
            return Err(Refusal::Stale);
        }
        self.check(input.view, Right::Write, input.generation)?;
        if self.writing {
            return Err(Refusal::Busy);
        }
        if input.sequence != self.sequence.next()? {
            return Err(Refusal::Gap);
        }
        if input.length == 0 || input.length as usize > INPUT_MAX {
            return Err(Refusal::Invalid);
        }
        self.paste = match (self.paste, input.kind) {
            (
                false,
                InputKind::Bytes
                | InputKind::Key
                | InputKind::Mouse
                | InputKind::Paste
                | InputKind::PlainPaste
                | InputKind::PlainSubmit
                | InputKind::PasteSubmit,
            )
            | (true, InputKind::PasteEnd | InputKind::PasteSubmitEnd) => false,
            (false, InputKind::PasteStart) | (true, InputKind::PasteMore) => true,
            _ => return Err(Refusal::Conflict),
        };
        self.sequence = input.sequence;
        self.writing = true;
        Ok(())
    }
    pub fn written(&mut self) {
        self.writing = false;
    }
}

#[derive(Debug, Clone, Copy, Eq, PartialEq)]
pub enum Phase {
    Reserved,
    Dispatched,
    Unknown,
    Opened(Target),
    Failed,
    Cancelled,
}

/// At-most-one allocation per logical effect. A lost reply is inspected, not
/// reissued. Keep the digest, not argv or the caller's transport call number.
#[derive(Debug)]
pub struct Reservation {
    instance: Instance,
    digest: [u8; 32],
    phase: Phase,
}
impl Reservation {
    pub fn new(instance: Instance, digest: [u8; 32]) -> Self {
        Self {
            instance,
            digest,
            phase: Phase::Reserved,
        }
    }
    pub fn fingerprint(&self) -> [u8; 32] {
        self.digest
    }
    pub fn inspect(&self) -> Phase {
        self.phase
    }
    pub fn retry(&self, instance: Instance, digest: [u8; 32]) -> Result<Phase, Refusal> {
        if self.instance != instance {
            return Err(Refusal::Stale);
        }
        if self.digest != digest {
            return Err(Refusal::Conflict);
        }
        Ok(self.phase)
    }
    pub fn cancel(&mut self) -> Result<(), Refusal> {
        match self.phase {
            Phase::Reserved | Phase::Cancelled => {
                self.phase = Phase::Cancelled;
                Ok(())
            }
            _ => Err(Refusal::Conflict),
        }
    }
    pub fn dispatch(&mut self) -> Result<(), Refusal> {
        match self.phase {
            Phase::Reserved => {
                self.phase = Phase::Dispatched;
                Ok(())
            }
            Phase::Cancelled => Err(Refusal::Cancelled),
            _ => Err(Refusal::Conflict),
        }
    }
    pub fn lose_receipt(&mut self) -> Result<(), Refusal> {
        if self.phase != Phase::Dispatched {
            return Err(Refusal::Conflict);
        }
        self.phase = Phase::Unknown;
        Ok(())
    }
    pub fn finish(&mut self, target: Option<Target>) -> Result<(), Refusal> {
        if self.phase != Phase::Dispatched {
            return Err(Refusal::Conflict);
        }
        if target.is_some_and(|target| target.instance != self.instance) {
            return Err(Refusal::Stale);
        }
        self.phase = target.map_or(Phase::Failed, Phase::Opened);
        Ok(())
    }
}
