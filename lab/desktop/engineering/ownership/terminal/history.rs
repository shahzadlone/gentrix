// Included in a temporary keeper build. Only the pinned controller can reach
// these study commands; no public grid or PTY bytes are changed.
const CLIP: u8 = 1;
const MOVED: u8 = 2;
const LOST: u8 = 4;
const TOO_LARGE: u8 = 8;
const LIMIT: usize = 512 * 1024;
const PAGE: usize = 16 * 1024;

unsafe extern "C" {
    fn study_wrap(term: Vt) -> bool;
    fn study_budget(term: Vt, lines: usize, bytes: usize);
    fn study_pin(term: Vt, first: bool) -> Vt;
    fn location(pin: Vt) -> i32;
    fn ghostty_tracked_grid_ref_free(pin: Vt);
    fn study_copy(term: Vt, range: *const u32, out: *mut u8, cap: usize) -> usize;
}

#[derive(Default)]
struct CopySlot {
    ticket: u64,
    data: Vec<u8>,
}

#[derive(Default)]
struct History {
    first: Vt,
    edit: Vt,
    alerts: u8,
    next: u64,
    saved: CopySlot,
    // Independent measurement scratch. Not part of the protected slot.
    diagnostic: CopySlot,
}

impl History {
    fn unpin(&mut self) {
        for pin in [&mut self.first, &mut self.edit] {
            if !pin.is_null() {
                unsafe { ghostty_tracked_grid_ref_free(*pin) };
                *pin = ptr::null_mut();
            }
        }
    }

    fn check(&mut self) {
        if !self.first.is_null() && unsafe { location(self.first) } == 0 {
            self.alerts |= LOST;
        }
        if !self.edit.is_null() && unsafe { location(self.edit) } != 2 {
            self.alerts |= MOVED;
        }
    }

    fn command(&mut self, term: Vt, offset: u64, args: &[&str]) -> String {
        let mut ends = [0u32; 4];
        let mut range = ptr::null();
        let (slot, cap) = match args {
            ["arm", policy] => {
                let bytes = match *policy {
                    "original" => None,
                    "reserve" => Some(8 << 20),
                    "tight" => Some(1 << 20),
                    _ => return "invalid\n".into(),
                };
                self.unpin();
                if let Some(bytes) = bytes {
                    unsafe { study_budget(term, 24_000, bytes) };
                }
                self.first = unsafe { study_pin(term, true) };
                return "armed\n".into();
            }
            ["warnings"] => return format!("warnings {}\n", self.alerts),
            ["read", ticket, from] => {
                let (Ok(ticket), Ok(from)) = (ticket.parse::<u64>(), from.parse::<usize>()) else {
                    return "invalid\n".into();
                };
                let Some(slot) = [&self.saved, &self.diagnostic].into_iter()
                    .find(|s| ticket != 0 && s.ticket == ticket) else {
                        return "expired\n".into();
                    };
                let Some(tail) = slot.data.get(from..) else { return "invalid\n".into() };
                return format!("page {ticket} {from} {}\n", hex::encode(&tail[..PAGE.min(tail.len())]));
            }
            ["freeze"] => {
                let (mut x, mut y, mut history) = (0, 0, 0);
                if unsafe { vt_state(term, &mut x, &mut y, &mut history) } {
                    return "alternate\n".into();
                }
                if !self.edit.is_null() {
                    unsafe { ghostty_tracked_grid_ref_free(self.edit) };
                }
                self.edit = unsafe { study_pin(term, false) };
                (&mut self.saved, LIMIT)
            }
            ["inspect"] => (&mut self.diagnostic, 2 << 20),
            ["range", coords @ ..] if coords.len() == 4 => {
                for (end, value) in ends.iter_mut().zip(coords) {
                    let Ok(v) = value.parse() else { return "invalid\n".into() };
                    *end = v;
                }
                range = ends.as_ptr();
                (&mut self.diagnostic, LIMIT)
            }
            _ => return "invalid\n".into(),
        };
        let started = std::time::Instant::now();
        // Keep one immutable generation per slot. Never publish a partial copy
        // or allow a stale reader to finish using another generation's bytes.
        slot.ticket = 0;
        slot.data.clear();
        slot.data.reserve_exact(cap);
        let n = unsafe { study_copy(term, range, slot.data.as_mut_ptr(), cap) };
        if n == usize::MAX {
            return "invalid\n".into();
        }
        if n > cap {
            self.alerts |= TOO_LARGE;
            return format!("overflow {n} {cap} {}\n", started.elapsed().as_nanos());
        }
        unsafe { slot.data.set_len(n) };
        self.next += 1;
        slot.ticket = self.next;
        format!("copy {} {n} {offset} {}\n", slot.ticket, started.elapsed().as_nanos())
    }
}
