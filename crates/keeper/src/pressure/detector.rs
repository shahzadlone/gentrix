//! One timeline per kernel scope. Reader count never advances a clock.
use PressureSignal::*;
use gentrix_protocol::*;

pub(super) const MAX_GAP_MS: u64 = 3_500;
const RAISE_MS: u64 = 6_000;
const CLEAR_MS: u64 = 12_000;

#[derive(Clone, Copy)]
enum Reading {
    Unknown,
    Disabled,
    Points(u16),
}

fn fraction(part: u64, whole: u64) -> Reading {
    if whole == 0 || part > whole {
        return Reading::Unknown;
    }
    Reading::Points((u128::from(part) * 10_000 / u128::from(whole)) as u16)
}

fn free(left: Option<Revision>, total: Option<Revision>, swap: bool) -> Reading {
    match (left, total) {
        (_, Some(Revision(0))) if swap => Reading::Disabled,
        (Some(left), Some(total)) => fraction(left.0, total.0),
        _ => Reading::Unknown,
    }
}

fn room(used: Option<Revision>, limit: Option<MemoryLimit>, swap: bool) -> Reading {
    match (used, limit) {
        (_, Some(MemoryLimit::Max)) => Reading::Disabled,
        (_, Some(MemoryLimit::Bytes(Revision(0)))) if swap => Reading::Disabled,
        (Some(_), Some(MemoryLimit::Bytes(Revision(0)))) => Reading::Points(0),
        (Some(used), Some(MemoryLimit::Bytes(limit))) => {
            fraction(limit.0.saturating_sub(used.0), limit.0)
        }
        _ => Reading::Unknown,
    }
}

// Use new stalled time, not the decaying tail of a single burst in avg10.
fn stalled(previous: Option<Stall>, current: Option<Stall>, elapsed: Option<u64>) -> Reading {
    if let (Some(previous), Some(current), Some(ms)) = (previous, current, elapsed)
        && let Some(delta) = current.total_us.0.checked_sub(previous.total_us.0)
    {
        let interval = ms * 1000;
        // PSI and the boot clock are read separately. At saturation a small
        // skew is possible; a regression or implausible jump is not a stall.
        if delta <= interval + 20_000 {
            return fraction(delta.min(interval), interval);
        }
    }
    Reading::Unknown
}

#[derive(Clone, Copy)]
enum Condition {
    Unknown,
    Clear,
    Between,
    Low,
    Severe,
}

// Initial local policy, in basis points. Headroom falls as risk rises;
// stalled time moves the other way. These are not oomd settings.
fn condition(signal: PressureSignal, reading: Reading) -> Condition {
    let value = match reading {
        Reading::Disabled => return Condition::Clear,
        Reading::Unknown => return Condition::Unknown,
        Reading::Points(v) => v,
    };
    let (headroom, low, severe, clear) = match signal {
        Available | Max => (value, 1200, 500, 1800),
        SwapFree | SwapMax => (value, 1500, 500, 2500),
        High => (value, 500, 0, 1500),
        SomeStall => (10_000 - value, 9000, 7500, 9500),
        FullStall => (10_000 - value, 9700, 9000, 9900),
    };
    if headroom <= severe {
        Condition::Severe
    } else if headroom <= low {
        Condition::Low
    } else if headroom >= clear {
        Condition::Clear
    } else {
        Condition::Between
    }
}

#[derive(Default)]
struct Track {
    low: Option<u64>,
    severe: Option<u64>,
    clear: Option<u64>,
    active: Option<Revision>,
    critical: bool,
}

fn dwell(start: &mut Option<u64>, present: bool, now: u64, required: u64) -> bool {
    if present {
        now - *start.get_or_insert(now) >= required
    } else {
        *start = None;
        false
    }
}

impl Track {
    fn step(
        &mut self,
        signal: PressureSignal,
        reading: Reading,
        now: u64,
        continuous: bool,
    ) -> Option<PressureReason> {
        if !continuous {
            self.low = None;
            self.severe = None;
            self.clear = None;
        }
        let state = condition(signal, reading);
        let severe = matches!(state, Condition::Severe);
        let low = severe || matches!(state, Condition::Low);
        if dwell(&mut self.low, low, now, RAISE_MS) && self.active.is_none() {
            self.active = self.low.map(Revision);
        }
        self.critical |= dwell(&mut self.severe, severe, now, RAISE_MS);
        let since_ms = self.active?;
        if dwell(
            &mut self.clear,
            matches!(state, Condition::Clear),
            now,
            CLEAR_MS,
        ) {
            *self = Self::default();
            return None;
        }
        let phase = match state {
            Condition::Unknown => PressurePhase::Unknown,
            Condition::Clear => PressurePhase::Recovering,
            _ if self.critical => PressurePhase::Critical,
            _ => PressurePhase::Warning,
        };
        Some(PressureReason {
            signal,
            phase,
            since_ms,
            basis_points: match reading {
                Reading::Points(value) => Some(value),
                _ => None,
            },
        })
    }
}

#[derive(Default)]
pub(super) struct Detector {
    last: Option<(u64, MemoryStalls)>,
    tracks: [Track; 5],
    opened: Option<Revision>,
    critical: bool,
}

impl Detector {
    // Keep a proven warning across lost placement. Recovery and all other
    // pending dwells must start afresh if this same kernel group returns.
    pub fn missing(&mut self, now: u64) -> Option<PressureZone> {
        self.opened?;
        let zone = self.step(
            now,
            MemoryStalls {
                some: None,
                full: None,
            },
            &[
                (High, Reading::Unknown),
                (Max, Reading::Unknown),
                (SwapMax, Reading::Unknown),
            ],
        );
        self.last = None;
        Some(zone)
    }

    pub fn host(&mut self, now: u64, host: HostMemory) -> PressureZone {
        self.step(
            now,
            host.stalls,
            &[
                (
                    Available,
                    free(host.available_bytes, host.total_bytes, false),
                ),
                (
                    SwapFree,
                    free(host.swap_free_bytes, host.swap_total_bytes, true),
                ),
            ],
        )
    }

    pub fn group(&mut self, now: u64, group: MemoryGroup) -> PressureZone {
        self.step(
            now,
            group.stalls,
            &[
                (High, room(group.current_bytes, group.high, false)),
                (Max, room(group.current_bytes, group.max, false)),
                (
                    SwapMax,
                    room(group.swap_current_bytes, group.swap_max, true),
                ),
            ],
        )
    }

    fn step(
        &mut self,
        now: u64,
        psi: MemoryStalls,
        capacity: &[(PressureSignal, Reading)],
    ) -> PressureZone {
        let previous = self.last.replace((now, psi));
        let elapsed = previous
            .and_then(|(last, _)| now.checked_sub(last))
            .filter(|ms| (1..=MAX_GAP_MS).contains(ms));
        let stalls = [
            (
                SomeStall,
                stalled(previous.and_then(|(_, p)| p.some), psi.some, elapsed),
            ),
            (
                FullStall,
                stalled(previous.and_then(|(_, p)| p.full), psi.full, elapsed),
            ),
        ];
        let mut zone = PressureZone {
            unknown: Vec::new(),
            disabled: Vec::new(),
            episode: None,
        };
        let mut reasons = Vec::new();
        for (track, (signal, reading)) in self
            .tracks
            .iter_mut()
            .zip(capacity.iter().copied().chain(stalls))
        {
            match reading {
                Reading::Unknown => zone.unknown.push(signal),
                Reading::Disabled => zone.disabled.push(signal),
                Reading::Points(_) => (),
            }
            if let Some(reason) = track.step(signal, reading, now, elapsed.is_some()) {
                self.critical |= reason.phase == PressurePhase::Critical;
                reasons.push(reason);
            }
        }
        if reasons.is_empty() {
            self.opened = None;
            self.critical = false;
        } else {
            zone.episode = Some(PressureEpisode {
                opened_ms: *self.opened.get_or_insert(Revision(now)),
                critical: self.critical,
                reasons,
            });
        }
        zone
    }
}
