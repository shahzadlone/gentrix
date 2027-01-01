mod images;
#[cfg(test)]
mod tests;

use gentrix_protocol::*;
use gentrix_terminal::{StyleRun, Terminal};
use std::{
    fs::File,
    os::fd::{AsRawFd, RawFd},
    sync::{
        Arc, LazyLock, Mutex,
        atomic::{AtomicU32, AtomicU64, Ordering::Relaxed},
    },
    time::{Duration, Instant},
};

// An idle encoded cut is disposable. The parser, its history, and packets
// already lent to a subscriber are not part of this cache.
const COLD: Duration = Duration::from_secs(5);

// One pool per keeper process, including held and temporary terminals. The
// budget covers evictable row and raster bytes only. An observer may still own
// a previous packet and each renderer may be building its next cut.
static CACHE: LazyLock<Budget> = LazyLock::new(|| Budget::new(8 * VIEW_MAX as u32));

pub(super) fn set_pressure(active: bool) {
    CACHE.set_pressure(active);
}

struct Budget {
    limit: u32,
    used: AtomicU32,
    bypasses: AtomicU64,
    // Register only on a cold fill. Hot updates need no lock or new fd.
    admission: Mutex<Option<crate::edge::Edge>>,
}

impl Budget {
    fn new(limit: u32) -> Self {
        Self {
            limit,
            used: AtomicU32::new(0),
            bypasses: AtomicU64::new(0),
            admission: Mutex::new(Some(crate::edge::Edge::default())),
        }
    }

    fn set_pressure(&self, active: bool) {
        let mut gate = self.admission.lock().unwrap();
        if active {
            if let Some(mut wake) = gate.take() {
                wake.notify();
            }
        } else {
            gate.get_or_insert_default();
        }
    }

    fn listen(&self) -> Option<Arc<File>> {
        let mut gate = self.admission.lock().unwrap();
        // Running out of fds must not turn a cache miss into a failed paint.
        let wake = gate.as_mut().and_then(|edge| edge.listen().ok());
        if wake.is_none() {
            self.bypasses.fetch_add(1, Relaxed);
        }
        wake
    }

    // Each job is the only writer of its own charge. The shared counter
    // conveys no row ownership: readers receive immutable Arc packets.
    fn replace(&self, old: u32, new: u32) -> bool {
        if new < old {
            self.used.fetch_sub(old - new, Relaxed);
        } else if new > old
            && self
                .used
                .try_update(Relaxed, Relaxed, |used| {
                    used.checked_add(new - old)
                        .filter(|&next| next <= self.limit)
                })
                .is_err()
        {
            self.bypasses.fetch_add(1, Relaxed);
            return false;
        }
        true
    }
}

pub(super) fn usage() -> CacheUsage {
    CacheUsage {
        encoded_bytes: CACHE.used.load(Relaxed),
        budget_bytes: CACHE.limit,
        cold_after_ms: COLD.as_millis() as u32,
        bypasses: Revision(CACHE.bypasses.load(Relaxed)),
    }
}

pub(super) fn paint(r: StyleRun) -> Paint {
    Paint {
        start: r.start,
        len: r.len,
        fg: r.fg.unwrap_or(DEFAULT_COLOR),
        bg: r.bg.unwrap_or(DEFAULT_COLOR),
        flags: r.flags,
    }
}

struct Row {
    changed: Revision,
    packet: Arc<Vec<u8>>,
}

/// One encoded cut per job, shared by all readers. A slow viewer can skip
/// arbitrarily many paints: every row changed since its base is included.
struct Cut {
    frame: Revision,
    geometry: Revision,
    floor: Revision,
    cursor: Option<Caret>,
    modes: DisplayModes,
    rows: Vec<Row>,
    images: images::Layer,
    encoded_bytes: u32,
    expires: Instant,
}

pub(super) struct Projection {
    budget: &'static Budget,
    pub parsed: Revision,
    pub geometry: Revision,
    cut: Option<(Cut, Arc<File>)>,
    evictions: Revision,
}

impl Default for Projection {
    fn default() -> Self {
        Self::new(&CACHE)
    }
}

impl Drop for Projection {
    fn drop(&mut self) {
        self.evict();
    }
}

impl Projection {
    fn new(budget: &'static Budget) -> Self {
        Self {
            budget,
            parsed: Revision(0),
            geometry: Revision(0),
            cut: None,
            evictions: Revision(0),
        }
    }

    fn evict(&mut self) {
        if let Some((cut, _)) = self.cut.take() {
            self.budget.replace(cut.encoded_bytes, 0);
            self.evictions.0 += 1;
        }
    }

    // The owner serializes this with every render and cold expiry. Dropping
    // this reference never invalidates packets in flight to existing readers.
    pub fn release(&mut self, pin: CachePin) -> Result<Outcome, Refusal> {
        let (cut, _) = self.cut.as_ref().ok_or(Refusal::Stale)?;
        if cut.frame != pin.cached_frame || self.evictions != pin.evictions {
            return Err(Refusal::Stale);
        }
        let encoded_bytes = cut.encoded_bytes;
        self.evict();
        Ok(Outcome::CacheReleased(CacheReleased { pin, encoded_bytes }))
    }

    pub fn deadline(&self) -> Option<Instant> {
        self.cut.as_ref().map(|(cut, _)| cut.expires)
    }

    pub fn pressure_fd(&self) -> RawFd {
        self.cut.as_ref().map_or(-1, |(_, wake)| wake.as_raw_fd())
    }

    pub fn expire(&mut self, now: Instant, pressured: bool) {
        if pressured || self.deadline().is_some_and(|end| end <= now) {
            self.evict();
        }
    }

    pub fn retention(
        &self,
        vt: &Terminal,
        target: Target,
        frame: Revision,
        reply_gap: bool,
    ) -> Result<Outcome, Refusal> {
        Ok(Outcome::Retention(Retention {
            target,
            frame,
            parsed: self.parsed,
            geometry: self.geometry,
            reply_gap,
            alternate: vt.modes().map_err(|_| Refusal::Offline)?.alternate,
            history_rows: vt.history_len().map_err(|_| Refusal::Offline)? as u32,
            history_gap: vt.history_lost(),
            cached_frame: self.cut.as_ref().map(|(cut, _)| cut.frame),
            encoded_bytes: self.cut.as_ref().map_or(0, |(cut, _)| cut.encoded_bytes),
            cold_after_ms: COLD.as_millis() as u32,
            evictions: self.evictions,
        }))
    }

    pub fn render(
        &mut self,
        vt: &Terminal,
        status: Status,
        after: Option<Revision>,
        mouse: Option<MouseRoute>,
        canonical_echo: bool,
        pixels: bool,
    ) -> Result<Outcome, Refusal> {
        if after.is_some_and(|base| base > status.frame) {
            return Err(Refusal::Gap);
        }
        let mut transient = None;
        let mut transient_images = None;
        let old = self.cut.as_ref().map(|(cut, _)| cut);
        if old.is_none_or(|c| c.frame != status.frame) {
            let modes = vt.modes().map_err(|_| Refusal::Offline)?;
            let caret = vt.cursor().map_err(|_| Refusal::Offline)?;
            let previous =
                old.filter(|c| c.geometry == self.geometry && c.modes.alternate == modes.alternate);
            let mut cursor = None;
            let mut rows = Vec::with_capacity(status.size.rows.into());
            let mut total = 0;
            for y in 0..status.size.rows {
                let row = vt.styled_row(y).map_err(|e| {
                    if e.kind() == std::io::ErrorKind::FileTooLarge {
                        Refusal::Exhausted
                    } else {
                        Refusal::Offline
                    }
                })?;
                if let Some(utf16) = row.cursor_utf16 {
                    cursor = Some(Caret {
                        column: caret.x,
                        row: y,
                        utf16,
                    });
                }
                let packet = encode_row(
                    y,
                    row.wrapped,
                    &row.text,
                    row.runs.into_iter().map(paint),
                    row.spans
                        .into_iter()
                        .map(|(x, width, units)| CellSpan(x, width, units)),
                )?;
                total += packet.len();
                if total > VIEW_MAX {
                    return Err(Refusal::Exhausted);
                }
                rows.push(match previous.map(|c| &c.rows[y as usize]) {
                    Some(prior) if *prior.packet == packet => Row {
                        changed: prior.changed,
                        packet: prior.packet.clone(),
                    },
                    _ => Row {
                        changed: status.frame,
                        packet: Arc::new(packet),
                    },
                });
            }
            let images = images::read(vt, status.frame, previous.map(|c| &c.images), pixels);
            let cut = Cut {
                frame: status.frame,
                geometry: self.geometry,
                floor: previous.map_or(status.frame, |c| c.floor),
                encoded_bytes: total as u32 + images.bytes(),
                images,
                expires: Instant::now() + COLD,
                cursor,
                rows,
                modes: DisplayModes {
                    application_cursor: modes.application_cursor,
                    bracketed_paste: modes.bracketed_paste,
                    alternate: modes.alternate,
                    cursor_shape: modes.cursor_shape,
                },
            };
            if let Some((prior, _)) = &mut self.cut {
                if self.budget.replace(prior.encoded_bytes, cut.encoded_bytes) {
                    *prior = cut;
                } else {
                    // Deliver against the original base before rebasing.
                    self.evict();
                    transient = Some(cut);
                }
            } else if let Some(wake) = self.budget.listen()
                && self.budget.replace(0, cut.encoded_bytes)
            {
                // A warning racing this fill leaves the fd readable. It
                // cannot slip between checking admission and going idle.
                self.cut = Some((cut, wake));
            } else {
                transient = Some(cut);
            }
        } else if let Some((cut, _)) = &mut self.cut {
            cut.expires = Instant::now() + COLD;
            if pixels && matches!(cut.images, images::Layer::Deferred) {
                // The owner still has exactly this frame. Upgrade just the
                // layer, never re-encode rows or reset their delta floor.
                let layer = images::read(vt, status.frame, None, true);
                let total = cut.encoded_bytes + layer.bytes();
                if self.budget.replace(cut.encoded_bytes, total) {
                    // Replacing the text-only reservation at the same frame
                    // must invalidate a release reviewed before the upgrade.
                    if total != cut.encoded_bytes {
                        self.evictions.0 += 1;
                    }
                    cut.encoded_bytes = total;
                    cut.images = layer;
                } else {
                    // The admitted text cut and its release pin remain valid.
                    transient_images = Some(layer);
                }
            }
        }
        let cut = transient
            .as_ref()
            .unwrap_or_else(|| &self.cut.as_ref().unwrap().0);
        let base = after.filter(|&frame| frame >= cut.floor);
        let packets: Vec<_> = cut
            .rows
            .iter()
            .filter(|row| base.is_none_or(|b| row.changed > b))
            .map(|r| r.packet.clone())
            .collect();
        Ok(Outcome::Viewport(Box::new(Viewport {
            target: status.target,
            base,
            frame: cut.frame,
            parsed: self.parsed,
            geometry: cut.geometry,
            size: status.size,
            modes: cut.modes,
            title: vt.title().filter(|s| valid_title(s)).map(str::to_owned),
            mouse,
            canonical_echo,
            images: transient_images
                .as_ref()
                .unwrap_or(&cut.images)
                .send(base, pixels),
            cursor: cut.cursor,
            finished: status.eof && status.exit.is_some(),
            mapped: true,
            lengths: packets.iter().map(|p| p.len() as u32).collect(),
            packets,
        })))
    }
}
