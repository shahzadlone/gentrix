//! Observational reads run on the PTY owner at a single presentation cut.
use super::Owner;
use crate::viewport::paint;
use gentrix_protocol::*;
use std::io;

fn refusal(e: io::Error) -> Refusal {
    match e.kind() {
        io::ErrorKind::NotFound => Refusal::Missing,
        io::ErrorKind::Unsupported => Refusal::Unsupported,
        io::ErrorKind::OutOfMemory | io::ErrorKind::FileTooLarge => Refusal::Exhausted,
        _ => Refusal::Offline,
    }
}

impl Owner {
    fn check_cut(&self, frame: Option<Revision>, styled: bool) -> Result<(), Refusal> {
        if styled && frame.is_none() {
            return Err(Refusal::Invalid);
        }
        if frame.is_some_and(|f| f != self.frame) {
            return Err(Refusal::Gap);
        }
        Ok(())
    }

    pub(super) fn link(&self, cell: LinkCell) -> Result<Outcome, Refusal> {
        self.check_cut(Some(cell.frame), false)?;
        let mut buf = [0; LINK_MAX];
        let uri = self
            .terminal
            .link(cell.row, cell.column, &mut buf)
            .map_err(|e| match e.kind() {
                io::ErrorKind::InvalidInput => Refusal::Invalid,
                io::ErrorKind::InvalidData => Refusal::Unsupported,
                _ => refusal(e),
            })?;
        if !inspectable_uri(uri) {
            return Err(Refusal::Unsupported);
        }
        Ok(Outcome::Link {
            cell,
            uri: uri.to_owned(),
        })
    }

    pub(super) fn marked(
        &self,
        frame: Option<Revision>,
        scope: MarkedScope,
        styled: bool,
    ) -> Result<Outcome, Refusal> {
        self.check_cut(frame, styled)?;
        let output = scope == MarkedScope::Output;
        let rows = if styled {
            let rows = self.terminal.styled_marked(output).map_err(refusal)?;
            // A marked range is atomic. Bound paint separately so even fully
            // escaped 64 KiB text and 512 row records fit in one 1 MiB reply.
            let include = rows.iter().map(|row| row.runs.len()).sum::<usize>() <= 12_000;
            rows.into_iter()
                .map(|row| HistoryRow {
                    text: row.text,
                    wrapped: row.wrapped,
                    spans: None,
                    paint: include.then(|| row.runs.into_iter().map(paint).collect()),
                })
                .collect()
        } else {
            self.terminal
                .marked(output)
                .map_err(refusal)?
                .into_iter()
                .map(|(text, wrapped)| HistoryRow {
                    text,
                    wrapped,
                    spans: None,
                    paint: None,
                })
                .collect()
        };
        Ok(Outcome::Marked {
            target: self.target,
            frame: self.frame,
            scope,
            rows,
        })
    }

    fn retained_row(&self, index: usize, styled: bool) -> Result<HistoryRow, Refusal> {
        if styled {
            let row = self.terminal.styled_history_row(index).map_err(refusal)?;
            return Ok(HistoryRow {
                text: row.text,
                wrapped: row.wrapped,
                spans: Some(
                    row.spans
                        .into_iter()
                        .map(|(x, width, units)| CellSpan(x, width, units))
                        .collect(),
                ),
                paint: Some(row.runs.into_iter().map(paint).collect()),
            });
        }
        let mut row = self.terminal.history_row(index).map_err(refusal)?;
        if !row.wrapped {
            row.text.truncate(row.text.trim_end_matches(' ').len());
        }
        let spans = row
            .cells
            .into_iter()
            .filter_map(|cell| {
                let s = row.text.get(cell.bytes)?;
                if cell.width == 1 && s.len() == 1 {
                    return None;
                }
                let units = s.encode_utf16().count() as u32;
                (cell.width != 1 || units != 1).then_some(CellSpan(cell.column, cell.width, units))
            })
            .collect();
        Ok(HistoryRow {
            text: row.text,
            wrapped: row.wrapped,
            spans: Some(spans),
            paint: None,
        })
    }

    pub(super) fn history(
        &self,
        frame: Option<Revision>,
        start: u32,
        count: u16,
        styled: bool,
    ) -> Result<Outcome, Refusal> {
        if !(1..=64).contains(&count) || (frame.is_none() && start != 0) {
            return Err(Refusal::Invalid);
        }
        self.check_cut(frame, styled)?;
        let retained = self.terminal.history_len().map_err(refusal)? as u32;
        if start > retained {
            return Err(Refusal::Gap);
        }
        let end = retained.min(start + u32::from(count));
        let mut rows = Vec::with_capacity((end - start) as usize);
        let mut bytes = 0;
        for i in start..end {
            let row = self.retained_row(i as usize, styled)?;
            bytes += row.text.len()
                + row.spans.as_ref().map_or(0, |v| v.len() * 18)
                + row.paint.as_ref().map_or(0, |v| v.len() * 48);
            if bytes > 120 * 1024 {
                if rows.is_empty() {
                    return Err(Refusal::Exhausted);
                }
                break;
            }
            rows.push(row);
        }
        Ok(Outcome::History {
            frame: self.frame,
            retained,
            gap: self.terminal.history_lost(),
            start,
            rows,
        })
    }
}
