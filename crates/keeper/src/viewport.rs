use gentrix_protocol::*;
use gentrix_terminal::{StyleRun, Terminal};
use std::{
    sync::Arc,
    time::{Duration, Instant},
};

// An idle encoded cut is disposable. The parser, its history, and packets
// already lent to a subscriber are not part of this cache.
const COLD: Duration = Duration::from_secs(5);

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
    encoded_bytes: u32,
    expires: Instant,
}

#[derive(Default)]
pub(super) struct Projection {
    pub parsed: Revision,
    pub geometry: Revision,
    cut: Option<Cut>,
    evictions: Revision,
}

impl Projection {
    pub fn deadline(&self) -> Option<Instant> {
        self.cut.as_ref().map(|c| c.expires)
    }

    pub fn expire(&mut self, now: Instant) {
        if self.deadline().is_some_and(|end| end <= now) {
            self.cut = None;
            self.evictions.0 += 1;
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
            cached_frame: self.cut.as_ref().map(|c| c.frame),
            encoded_bytes: self.cut.as_ref().map_or(0, |c| c.encoded_bytes),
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
    ) -> Result<Outcome, Refusal> {
        if after.is_some_and(|base| base > status.frame) {
            return Err(Refusal::Gap);
        }
        let old = self.cut.as_ref();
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
            self.cut = Some(Cut {
                frame: status.frame,
                geometry: self.geometry,
                floor: previous.map_or(status.frame, |c| c.floor),
                encoded_bytes: total as u32,
                expires: Instant::now() + COLD,
                cursor,
                rows,
                modes: DisplayModes {
                    application_cursor: modes.application_cursor,
                    bracketed_paste: modes.bracketed_paste,
                    alternate: modes.alternate,
                    cursor_shape: modes.cursor_shape,
                },
            });
        } else if let Some(cut) = &mut self.cut {
            cut.expires = Instant::now() + COLD;
        }
        let cut = self.cut.as_ref().unwrap();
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
            cursor: cut.cursor,
            finished: status.eof && status.exit.is_some(),
            mapped: true,
            lengths: packets.iter().map(|p| p.len() as u32).collect(),
            packets,
        })))
    }
}
