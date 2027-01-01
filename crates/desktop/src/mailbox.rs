use super::{GX_ERROR, GX_FINISHED, GX_IDLE, GX_RELEASED, GX_VIEW, GX_WRITER};
use gentrix_client::{Grid, Interrupt};
use gentrix_protocol::{Maintenance, Revision, ViewId};
use std::{
    collections::VecDeque,
    fs::File,
    io::{self, Read, Write},
    os::fd::{AsRawFd, FromRawFd, RawFd},
    sync::{Arc, Condvar, Mutex, OnceLock},
    time::{Duration, Instant},
};

const PENDING_BYTES: usize = gentrix_protocol::PASTE_MAX;
const QUEUE_LIMIT: usize = 64;

// Mode and display advance independently. Moving only the changed fields out
// lets the UI retain a whole borrowed screen without copying its text.
#[derive(Default)]
pub(super) struct Update {
    pub screen: Option<Arc<Grid>>,
    pub reason: Option<String>,
    pub maintenance: u8,
}

#[derive(Debug, PartialEq, Eq)]
pub(super) enum Delivery {
    Bytes,
    Key,
    Mouse,
    Paste(bool),
    Maintain(Revision, Maintenance),
}

pub(super) struct Gesture {
    pub bytes: Box<[u8]>,
    pub delivery: Delivery,
}

struct State {
    wake: Option<File>,
    observer: Option<Interrupt>,
    projection_interval: Duration,
    pending: Option<Update>,
    mode: u32,
    writer: Option<ViewId>,
    switching: bool,   // draining the writer or requesting a new grant
    maintaining: bool, // excludes new input until the UI takes the receipt
    uncertain: bool,   // lost input credit or an unconfirmed writer release
    input: VecDeque<Gesture>,
    bytes: usize, // includes the in-flight write
}

impl State {
    fn active(&self) -> bool {
        self.wake.is_some() && !matches!(self.mode, GX_FINISHED | GX_ERROR)
    }

    fn notify(&mut self) -> &mut Update {
        if self.pending.is_none() {
            // Nonblocking; at most one outstanding count under this lock.
            self.wake
                .as_mut()
                .unwrap()
                .write_all(&1_u64.to_ne_bytes())
                .unwrap();
        }
        self.pending.get_or_insert_default()
    }
}

pub(super) struct Mailbox {
    state: Mutex<State>,
    ready: Condvar,
    revealed: Condvar,
    pub maintenance_supported: OnceLock<bool>,
    pub prompt_clear_supported: OnceLock<bool>,
    pub marked_supported: OnceLock<bool>,
    pub link_supported: OnceLock<bool>,
}

impl Mailbox {
    pub fn new() -> io::Result<Self> {
        // SAFETY: eventfd takes two scalars and returns a new owned descriptor.
        let fd = unsafe { libc::eventfd(0, libc::EFD_CLOEXEC | libc::EFD_NONBLOCK) };
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: the successful eventfd call transferred sole ownership to us.
        let wake = unsafe { File::from_raw_fd(fd) };
        Ok(Self::with_wake(Some(wake)))
    }

    pub fn dormant() -> Self {
        Self::with_wake(None)
    }

    fn with_wake(wake: Option<File>) -> Self {
        Self {
            state: Mutex::new(State {
                wake,
                observer: None,
                projection_interval: Duration::ZERO,
                pending: None,
                mode: GX_VIEW,
                writer: None,
                switching: false,
                maintaining: false,
                uncertain: false,
                input: VecDeque::new(),
                bytes: 0,
            }),
            ready: Condvar::new(),
            revealed: Condvar::new(),
            maintenance_supported: OnceLock::new(),
            prompt_clear_supported: OnceLock::new(),
            marked_supported: OnceLock::new(),
            link_supported: OnceLock::new(),
        }
    }

    pub fn fd(&self) -> RawFd {
        self.state
            .lock()
            .unwrap()
            .wake
            .as_ref()
            .map_or(-1, AsRawFd::as_raw_fd)
    }

    pub fn active(&self) -> bool {
        self.state.lock().unwrap().active()
    }

    pub fn observe(&self, interrupt: Interrupt) -> bool {
        let mut s = self.state.lock().unwrap();
        if !s.active() {
            return false;
        }
        s.observer = Some(interrupt);
        true
    }

    pub fn set_projection_interval(&self, milliseconds: u32) {
        let interval = Duration::from_millis(milliseconds.min(1000).into());
        let mut s = self.state.lock().unwrap();
        if interval < s.projection_interval {
            self.revealed.notify_one();
        }
        s.projection_interval = interval;
    }

    // Only the viewport worker waits here, and only after a changed cut.
    // Do not steal the input worker's wake or delay first attach/verification.
    pub fn next_projection(&self) -> bool {
        let mut s = self.state.lock().unwrap();
        if s.projection_interval.is_zero() || !s.active() {
            return s.active();
        }
        // Measure from the same cut across rate changes and spurious wakes.
        // A slower choice extends the deadline without waking the worker.
        let start = Instant::now();
        while s.active() {
            let remaining = s.projection_interval.saturating_sub(start.elapsed());
            if remaining.is_zero() {
                break;
            }
            (s, _) = self.revealed.wait_timeout(s, remaining).unwrap();
        }
        s.active()
    }

    // A fresh attachment has a fresh ID even when the same window resumes.
    pub fn acquired(&self, writer: ViewId) {
        self.state.lock().unwrap().writer = Some(writer);
    }

    pub fn input_scope(&self) -> (Option<ViewId>, bool) {
        let s = self.state.lock().unwrap();
        let writer = if s.active() && s.mode == GX_WRITER {
            s.writer
        } else {
            None
        };
        let idle =
            writer.is_some() && !s.switching && !s.maintaining && !s.uncertain && s.bytes == 0;
        (writer, idle)
    }

    pub fn uncertain(&self) -> bool {
        self.state.lock().unwrap().uncertain
    }

    // Both transitions of pending and the corresponding eventfd operations
    // occur under one lock. A racing publisher either contributes to this
    // take or arms a new wake; the consumer can never drain the next wake.
    pub fn publish(&self, screen: Option<Arc<Grid>>, status: Option<(u32, String)>) {
        let mut s = self.state.lock().unwrap();
        if !s.active() {
            return;
        }
        let mut reason = None;
        if let Some((mode, message)) = status {
            // A failed writer may report before or after the reader loses its
            // connection. Neither order may turn uncertain delivery into Idle.
            if s.mode == GX_WRITER && (mode == GX_VIEW || (mode == GX_ERROR && s.switching)) {
                s.uncertain = true;
            }
            s.mode = mode;
            if mode != GX_WRITER {
                s.writer = None;
            }
            s.switching = false;
            reason = Some(message);
        }
        if screen.as_ref().is_some_and(|screen| screen.finished) {
            s.mode = GX_FINISHED;
        }
        if s.mode != GX_WRITER && s.maintaining {
            // A maintenance gesture carries no input bytes. Loss of the
            // observing stream must still discard an undispatched request.
            s.input.clear();
            s.uncertain |= s.pending.as_ref().is_none_or(|u| u.maintenance == 0);
        }
        if s.mode != GX_WRITER && s.bytes != 0 {
            s.uncertain = true;
            if s.mode != GX_VIEW {
                let message = reason.get_or_insert_default();
                if !message.is_empty() {
                    message.push(' ');
                }
                message.push_str("Input delivery unconfirmed; not retried.");
            }
            s.input.clear();
            s.bytes = 0;
        }
        if !s.active() {
            s.observer = None;
            self.ready.notify_one();
            self.revealed.notify_one();
        }
        let update = s.notify();
        if screen.is_some() {
            update.screen = screen;
        }
        if reason.is_some() {
            update.reason = reason;
        }
    }

    pub fn take(&self) -> Option<(u32, Update)> {
        let mut s = self.state.lock().unwrap();
        let mut update = s.pending.take()?;
        s.wake.as_mut()?.read_exact(&mut [0; 8]).unwrap();
        if update.maintenance != 0 || s.mode != GX_WRITER {
            s.maintaining = false;
        }
        if matches!(s.mode, GX_RELEASED | GX_IDLE) && s.switching {
            // An intervening screen must not repeat the previous denial.
            update.reason = Some(String::new());
        }
        Some((s.mode, update))
    }

    pub fn request(&self, from: u32) -> bool {
        let mut s = self.state.lock().unwrap();
        // A status, unlike a screen-only update, must be seen before another
        // request. In particular a refused grant leaves the mode unchanged.
        if !s.active()
            || s.mode != from
            || s.switching
            || s.maintaining
            || s.pending.as_ref().is_some_and(|u| u.reason.is_some())
        {
            return false;
        }
        s.switching = true;
        self.ready.notify_one();
        true
    }

    pub fn wait_resume(&self) -> bool {
        let s = self.state.lock().unwrap();
        let s = self
            .ready
            .wait_while(s, |s| s.active() && s.mode == GX_RELEASED && !s.switching)
            .unwrap();
        s.active() && s.mode == GX_RELEASED
    }

    pub fn maintained(&self, receipt: u8) {
        let mut s = self.state.lock().unwrap();
        if s.active() && s.mode == GX_WRITER {
            s.notify().maintenance = receipt;
        }
    }

    pub fn enqueue(&self, bytes: &[u8], delivery: Delivery) -> bool {
        let mut s = self.state.lock().unwrap();
        if !s.active() || s.mode != GX_WRITER || s.switching || s.maintaining {
            return false;
        }
        if matches!(delivery, Delivery::Maintain(..)) {
            if s.bytes != 0 || s.pending.as_ref().is_some_and(|u| u.screen.is_some()) {
                return false;
            }
            s.maintaining = true;
        }
        // Supersede only consecutive motion on the same route with the
        // same buttons and modifiers. Never coalesce across another gesture.
        if delivery == Delivery::Mouse
            && bytes[8] == 3
            && let Some(last) = s.input.back_mut()
            && last.delivery == Delivery::Mouse
            && bytes[..11] == last.bytes[..11]
        {
            last.bytes.copy_from_slice(bytes);
            return true;
        }
        // One extra bounded slot for closing a drag when the normal FIFO
        // is full. Never reorder that release ahead of preceding input.
        let release = delivery == Delivery::Mouse && bytes[8] == 2;
        if s.input.len() >= QUEUE_LIMIT + usize::from(release)
            || s.bytes + bytes.len() > PENDING_BYTES + if release { bytes.len() } else { 0 }
        {
            return false;
        }
        s.bytes += bytes.len();
        s.input.push_back(Gesture {
            bytes: bytes.into(),
            delivery,
        });
        self.ready.notify_one();
        true
    }

    pub fn next_input(&self) -> Option<Gesture> {
        let s = self.state.lock().unwrap();
        let mut s = self
            .ready
            .wait_while(s, |s| s.active() && !s.switching && s.input.is_empty())
            .unwrap();
        s.input.pop_front()
    }

    pub fn written(&self, bytes: usize, receipt: io::Result<usize>) -> io::Result<()> {
        let n = receipt
            .map_err(|e| io::Error::other(format!("delivery not confirmed ({e}); not retried")))?;
        if n != bytes {
            return Err(io::Error::other(format!(
                "{n} of {bytes} bytes written; not retried"
            )));
        }
        let mut s = self.state.lock().unwrap();
        // A concurrent view failure has already discarded all input credit.
        if s.active() {
            s.bytes -= bytes;
        }
        Ok(())
    }

    pub fn writer_done(&self, result: io::Result<()>) {
        // A failed receipt or detach permanently disqualifies this view from
        // requesting another grant. The independent projection stays useful.
        let status = match result {
            Ok(()) => (GX_RELEASED, String::new()),
            Err(e) => (GX_VIEW, format!("Input stopped: {e}")),
        };
        self.publish(None, Some(status));
    }

    // Suspension is not a writer detach. Check the worker's current state
    // under the same lock as request(), not just Qt's last delivered mode.
    pub fn suspend(&self) -> bool {
        let mut s = self.state.lock().unwrap();
        if !s.active()
            || !matches!(s.mode, GX_VIEW | GX_IDLE)
            || s.switching
            || s.uncertain
            || s.writer.is_some()
        {
            return false;
        }
        self.stop(&mut s);
        true
    }

    pub fn close(&self) {
        self.stop(&mut self.state.lock().unwrap());
    }

    fn stop(&self, s: &mut State) {
        s.wake = None;
        if let Some(reader) = s.observer.take() {
            reader.cancel();
        }
        s.pending = None;
        s.input.clear();
        self.ready.notify_one();
        self.revealed.notify_one();
    }
}
