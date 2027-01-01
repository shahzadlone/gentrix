//! One passive system-bus connection for managed jobs.
use super::*;
use crate::sd_bus::{self, Bus, Handle, Text};
use std::{
    ffi::{CStr, c_char, c_int},
    ptr::{null, null_mut},
};

struct Registry {
    running: bool,
    entries: Vec<Weak<Scope>>,
}
static SCOPES: Mutex<Registry> = Mutex::new(Registry {
    running: false,
    entries: Vec::new(),
});

pub(super) struct Scope {
    pub(super) watch: OomWatch,
    report: Mutex<Option<OomdReport>>,
}

impl Scope {
    pub(super) fn register(watch: OomWatch) -> Arc<Self> {
        let scope = Arc::new(Self {
            watch,
            report: Mutex::new(None),
        });
        let mut list = SCOPES.lock().unwrap();
        list.entries.retain(|entry| entry.strong_count() != 0);
        list.entries.push(Arc::downgrade(&scope));
        if !list.running {
            list.running = thread::Builder::new()
                .name("oomd-reports".into())
                .spawn(listen)
                .is_ok();
        }
        scope
    }

    pub(super) fn finish(&self, kills: Option<Revision>) -> Option<ScopeOom> {
        let report = *self.report.lock().unwrap();
        self.watch.finish(crate::desk::clock().ok()?, kills, report)
    }
}

fn listen() {
    if let Some(library) = sd_bus::library()
        && let Some(observer) = Observer::load(&library)
    {
        loop {
            if let Ok(bus) = Bus::connect(&library) {
                observer.read(&bus);
            }
            // A bus restart is not an incident. No replay or backfill from
            // journal text, guest-writable markers or the session bus.
            thread::sleep(Duration::from_secs(5));
            let mut list = SCOPES.lock().unwrap();
            if !list.entries.iter().any(|e| e.strong_count() != 0) {
                list.running = false;
                return;
            }
        }
    }
    SCOPES.lock().unwrap().running = false;
}

fn record(path: &str, reason: OomdReason) {
    let Ok(received_ms) = crate::desk::clock() else {
        return;
    };
    // Do not hold the registration lock during a filesystem check. Only
    // an exact still-pinned cgroup, never its parent or a new incarnation,
    // may receive the report. Nothing about other system clients is kept.
    let scope = SCOPES
        .lock()
        .unwrap()
        .entries
        .iter()
        .filter_map(Weak::upgrade)
        .find(|scope| scope.watch.named(path));
    if let Some(scope) = scope
        && scope.watch.still_pinned()
    {
        // A report is not an exit. A later targeting of a surviving group
        // must not be hidden by the earlier, possibly stale notice.
        *scope.report.lock().unwrap() = Some(OomdReport {
            received_ms,
            reason,
        });
    }
}

type Handler = unsafe extern "C" fn(Handle, Handle, Handle) -> c_int;
sd_bus::api! {
    Observer {
        match_signal(Handle, *mut Handle, Text, Text, Text, Text, Option<Handler>, Handle) -> c_int;
        message_is_signal(Handle, Text, Text) -> c_int;
        message_get_destination(Handle) -> Text;
        message_get_path(Handle) -> Text;
    }
}

const PATH: &CStr = c"/org/freedesktop/oom1";
const INTERFACE: &CStr = c"org.freedesktop.oom1.Manager";
const MEMBER: &CStr = c"Killed";

impl Observer<'_> {
    fn read(&self, bus: &Bus<'_>) {
        // SAFETY: all input strings are static. The connection owns the
        // floating match slot. No callback or userdata is installed.
        unsafe {
            if (self.match_signal)(
                bus.raw,
                null_mut(),
                c"org.freedesktop.oom1".as_ptr(),
                PATH.as_ptr(),
                INTERFACE.as_ptr(),
                MEMBER.as_ptr(),
                None,
                null_mut(),
            ) < 0
            {
                return;
            }
        }
        loop {
            let mut message = null_mut();
            // SAFETY: process returns either no message or an owned reference;
            // parse borrowed fields before releasing that reference once.
            unsafe {
                let rc = (bus.api.process)(bus.raw, &mut message);
                if rc < 0 || (rc == 0 && (bus.api.wait)(bus.raw, u64::MAX) < 0) {
                    return;
                }
                if !message.is_null() {
                    self.signal(bus, message);
                    (bus.api.message_unref)(message);
                }
            }
        }
    }

    fn signal(&self, bus: &Bus<'_>, message: Handle) {
        // This connection has exactly ONE broadcast match. The broker
        // enforces ownership of org.freedesktop.oom1 at send time. Directed
        // messages bypass match rules, so never accept a destination.
        // SAFETY: message is live, and the exact signature fixes the type
        // of both output pointers. Borrowed strings never escape this call.
        unsafe {
            if !(self.message_get_destination)(message).is_null()
                || (self.message_is_signal)(message, INTERFACE.as_ptr(), MEMBER.as_ptr()) <= 0
                || (bus.api.message_has_signature)(message, c"ss".as_ptr()) <= 0
            {
                return;
            }
            let path = (self.message_get_path)(message);
            if path.is_null() || CStr::from_ptr(path) != PATH {
                return;
            }
            let mut group: Text = null();
            let mut reason: Text = null();
            let read = &bus.api.message_read_basic;
            if read(message, b's' as c_char, (&raw mut group).cast()) <= 0
                || read(message, b's' as c_char, (&raw mut reason).cast()) <= 0
            {
                return;
            }
            let reason = match CStr::from_ptr(reason).to_bytes() {
                b"memory-pressure" => OomdReason::MemoryPressure,
                b"memory-used" => OomdReason::MemoryUsed,
                _ => return,
            };
            if let Ok(path) = CStr::from_ptr(group).to_str() {
                record(path, reason);
            }
        }
    }
}
