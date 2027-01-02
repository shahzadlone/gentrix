//! Staging is not insertion. Only a complete, validated gesture reaches the
//! PTY. While a delimiter is outstanding, input and replies cannot interleave.
use crate::pty::Pty;
use gentrix_core::Control;
use gentrix_protocol::*;
use gentrix_terminal::Terminal;
use std::{
    io::{self, Write},
    sync::mpsc::Sender,
    time::{Duration, Instant},
};

const BEGIN: &[u8] = b"\x1b[200~";
const END: &[u8] = b"\x1b[201~";

#[derive(Default)]
pub(super) struct Paste {
    staged: Vec<u8>,
    pending: Option<Insertion>,
    interrupted: Option<InterruptedPaste>,
}

struct Insertion {
    body: Vec<u8>,
    offset: usize,
    generation: Revision,
    bracketed: bool,
    submit: bool,
    until: Instant,
    reply: Option<Sender<Outcome>>,
}

impl Paste {
    pub fn busy(&self) -> bool {
        self.pending.is_some()
    }
    pub fn blocked(&self) -> bool {
        self.busy() || self.interrupted.is_some()
    }
    pub fn pending(&self) -> bool {
        self.busy() || !self.staged.is_empty()
    }
    pub fn status(&self) -> PasteState {
        PasteState {
            pending: self.pending(),
            interrupted: self.interrupted,
        }
    }
    pub fn acknowledge(&mut self, generation: Revision) -> Result<Outcome, Refusal> {
        if self.interrupted.is_none_or(|i| i.generation != generation) {
            return Err(Refusal::Stale);
        }
        if self.busy() {
            return Err(Refusal::Busy);
        }
        self.interrupted = None;
        Ok(Outcome::Accepted {})
    }
    pub fn deadline(&self) -> Option<Instant> {
        self.pending
            .as_ref()
            .filter(|p| p.reply.is_some())
            .map(|p| p.until)
    }
    pub fn discard(&mut self) {
        self.staged = Vec::new();
    }

    pub fn accept(
        &mut self,
        control: &mut Control,
        vt: &Terminal,
        input: Input,
        mut chunk: Vec<u8>,
        reply: Sender<Outcome>,
    ) {
        let result = (|| {
            let bracketed = !matches!(input.kind, InputKind::PlainPaste | InputKind::PlainSubmit);
            if vt
                .input_modes()
                .map_err(|_| Refusal::Offline)?
                .bracketed_paste
                != bracketed
            {
                return Err(Refusal::Stale);
            }
            if self.staged.len() + chunk.len() > PASTE_MAX {
                return Err(Refusal::Exhausted);
            }
            control.begin(&input)?;
            control.written();
            if input.kind == InputKind::PasteStart {
                self.staged = chunk;
                return Ok(None);
            }
            if input.kind == InputKind::PasteMore {
                self.staged.append(&mut chunk);
                return Ok(None);
            }
            if matches!(input.kind, InputKind::PasteEnd | InputKind::PasteSubmitEnd) {
                self.staged.append(&mut chunk);
                chunk = std::mem::take(&mut self.staged);
            }
            validate_paste(&chunk, bracketed)?;
            if bracketed {
                chunk.reserve(BEGIN.len() + END.len());
                chunk.splice(..0, BEGIN.iter().copied());
                chunk.extend_from_slice(END);
            }
            Ok(Some((chunk, bracketed)))
        })();
        match result {
            Ok(Some((body, bracketed))) => {
                self.pending = Some(Insertion {
                    body,
                    offset: 0,
                    generation: input.generation,
                    bracketed,
                    submit: matches!(
                        input.kind,
                        InputKind::PlainSubmit | InputKind::PasteSubmit | InputKind::PasteSubmitEnd
                    ),
                    until: Instant::now() + Duration::from_secs(2),
                    reply: Some(reply),
                })
            }
            Ok(None) => {
                let _ = reply.send(Outcome::Staged {
                    bytes: input.length,
                });
            }
            Err(reason) => {
                let _ = reply.send(Outcome::Refused(reason));
            }
        }
    }

    pub fn flush(&mut self, pty: &mut Pty, vt: &mut Terminal, eof: bool) {
        let Some(p) = &mut self.pending else {
            return;
        };
        let stale = eof
            || !vt
                .input_modes()
                .is_ok_and(|m| m.bracketed_paste == p.bracketed);
        if p.reply.is_some() && (stale || Instant::now() >= p.until) {
            self.interrupted = Some(p.receipt(false));
            p.stop();
        }
        if stale {
            // Never send even a closing escape sequence into a new mode.
            self.pending = None;
            return;
        }
        if p.offset < p.body.len() {
            match pty.write(&p.body[p.offset..]) {
                Ok(n) => p.offset += n,
                Err(e)
                    if matches!(
                        e.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted
                    ) =>
                {
                    return;
                }
                Err(_) => {
                    self.unknown();
                    return;
                }
            }
        }
        if p.offset != p.body.len() {
            return;
        }
        // A stopped insertion may still owe a closing delimiter, never Enter.
        // Keep the same write barrier through the encoded key and its release.
        if p.submit && p.reply.is_some() {
            match enter(pty, vt) {
                Ok(()) => (),
                Err(e)
                    if matches!(
                        e.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted
                    ) =>
                {
                    return;
                }
                Err(_) => {
                    self.unknown();
                    return;
                }
            }
        }
        if let Some(reply) = p.reply.take() {
            let _ = reply.send(Outcome::Written {
                bytes: p.payload_written(),
            });
        }
        self.pending = None;
    }

    fn unknown(&mut self) {
        let mut p = self.pending.take().unwrap();
        if let Some(reply) = p.reply.take() {
            self.interrupted = Some(p.receipt(true));
            let _ = reply.send(Outcome::Refused(Refusal::Unknown));
        }
    }
}

// Encode only when the complete payload and framing have been written. An
// ambiguous short key write must never resume at a suffix or repeat the press.
fn enter(pty: &mut Pty, vt: &mut Terminal) -> io::Result<()> {
    let mut out = [0; 512];
    let (press, release) = vt.key(13, 1, 0, "", &mut out)?;
    let mut len = press.len();
    if len == 0 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    if release {
        len += vt.key(13, 3, 0, "", &mut out[len..])?.0.len();
    }
    if pty.write(&out[..len])? != len {
        return Err(io::ErrorKind::WriteZero.into());
    }
    Ok(())
}

impl Insertion {
    fn receipt(&self, uncertain: bool) -> InterruptedPaste {
        InterruptedPaste {
            generation: self.generation,
            written: self.payload_written(),
            total: (self.body.len()
                - if self.bracketed {
                    BEGIN.len() + END.len()
                } else {
                    0
                }) as u32,
            uncertain,
        }
    }
    fn payload_written(&self) -> u32 {
        if !self.bracketed {
            return self.offset as u32;
        }
        (self
            .offset
            .min(self.body.len() - END.len())
            .saturating_sub(BEGIN.len())) as u32
    }
    fn stop(&mut self) {
        let Some(reply) = self.reply.take() else {
            return;
        };
        let _ = reply.send(Outcome::PasteStopped {
            bytes: self.payload_written(),
        });
        // Never resume the payload. Finish only the framing if the PTY has
        // seen part of the opening marker. A new writer must wait for that.
        if !self.bracketed || self.offset == 0 {
            self.body.truncate(self.offset);
        } else if self.offset < self.body.len() - END.len() {
            self.body.truncate(self.offset.max(BEGIN.len()));
            self.body.extend_from_slice(END);
        }
    }
}
