use super::{Owner, write_gesture};
use gentrix_protocol::{MouseEvent, MouseRoute, Outcome, Refusal, Revision};
use gentrix_terminal::{Mouse, MouseMode};

#[derive(Default)]
pub(super) struct Pointer {
    mode: MouseMode,
    epoch: Revision,
    pub(super) held: Option<Mouse>,
}

impl Owner {
    // Observe parser cuts even while DEC 2026 defers presentation. A change
    // away and back between two paints must not revive an earlier drag.
    pub(super) fn sync_mouse(&mut self, resized: bool) {
        let mode = self.terminal.mouse_mode().unwrap_or_default();
        if resized || self.pointer.mode != mode {
            self.pointer.mode = mode;
            self.pointer.epoch.0 += 1;
            self.pointer.held = None;
        }
    }

    pub(super) fn mouse_route(&self) -> Option<MouseRoute> {
        let mode = self.pointer.mode;
        let pixels = mode.format == 4;
        (mode.tracking != 0 && (!pixels || self.cell_pixels.is_some())).then_some(MouseRoute {
            epoch: self.pointer.epoch,
            tracking: mode.tracking,
            pixels,
        })
    }

    pub(super) fn write_mouse(&mut self, event: MouseEvent) -> Result<Outcome, Refusal> {
        let ignored = Outcome::Written { bytes: 0 };
        if self.mouse_route().is_none_or(|m| m.epoch != event.epoch)
            || event.col >= self.size.cols
            || event.row >= self.size.rows
        {
            return Ok(ignored);
        }
        let held = self.pointer.held.map_or(0, |p| p.button);
        let wheel = event.button >= 4;
        if (event.action == 1 && !wheel && held != 0) || (event.action != 1 && event.button != held)
        {
            return Ok(ignored);
        }
        let mut mouse = Mouse {
            action: event.action,
            button: event.button,
            mods: event.mods,
            col: event.col,
            row: event.row,
            x: event.x,
            y: event.y,
        };
        // Once a release has been attempted it cannot be retried on detach.
        if mouse.action == 2 {
            // X10 coordinates above 223 are not encodable. Close a drag
            // at its last reported cell rather than stranding the button.
            if let Some(last) = self.pointer.held.take()
                && self.pointer.mode.format == 0
                && (event.col > 222 || event.row > 222)
            {
                mouse = Mouse {
                    action: 2,
                    mods: event.mods,
                    ..last
                };
            }
        }
        let n = self.emit_mouse(mouse)?;
        if n != 0
            && !wheel
            && mouse.button != 0
            && mouse.action != 2
            && self.pointer.mode.tracking != 1
        {
            self.pointer.held = Some(mouse);
        }
        Ok(Outcome::Written { bytes: n as u32 })
    }

    fn emit_mouse(&mut self, event: Mouse) -> Result<usize, Refusal> {
        let mut out = [0; 128];
        let n = self
            .terminal
            .mouse(event, &mut out)
            .map_err(|_| Refusal::Exhausted)?;
        write_gesture(&mut self.pty, &out[..n])?;
        Ok(n)
    }

    // Close a confirmed press before discarding its coordinate space or
    // writer. Never send a release into a different VT mode or a paste.
    pub(super) fn release_mouse(&mut self) -> Result<(), Refusal> {
        if let Some(last) = self.pointer.held.take() {
            if !self.replies.is_empty() || self.paste.blocked() {
                return Err(Refusal::Busy);
            }
            self.emit_mouse(Mouse {
                action: 2,
                mods: 0,
                ..last
            })?;
        }
        Ok(())
    }
}
