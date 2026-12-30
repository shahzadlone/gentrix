//! One passive system-bus connection for managed jobs. Never use the
//! launching shell's session bus or a DBUS_SYSTEM_BUS_ADDRESS override.
use super::*;
use libloading::Library;
use std::{
    ffi::{CStr, c_char, c_int, c_void},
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
    if let Some(api) = Api::load() {
        loop {
            if let Some(bus) = Bus::subscribe(&api) {
                bus.read();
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

// Stable sd-bus.h ABI. libsystemd is optional; no bus handle, borrowed
// message pointer or callback crosses the observer thread boundary.
type Handle = *mut c_void;
type Text = *const c_char;
type Handler = unsafe extern "C" fn(Handle, Handle, Handle) -> c_int;
macro_rules! api {
    ($($name:ident ($($arg:ty),*) -> $ret:ty;)+) => {
        struct Api {
            _library: Library,
            $($name: unsafe extern "C" fn($($arg),*) -> $ret,)+
        }
        impl Api {
            fn load() -> Option<Self> {
                // SAFETY: signatures below match the versioned system ABI.
                // Retain the library for the lifetime of all function pointers.
                unsafe {
                    let library = Library::new("libsystemd.so.0").ok()?;
                    Some(Self {
                        $($name: *library.get(concat!("sd_bus_", stringify!($name)).as_bytes()).ok()?,)+
                        _library: library,
                    })
                }
            }
        }
    };
}
api! {
    new(*mut Handle) -> c_int;
    close_unref(Handle) -> Handle;
    set_address(Handle, Text) -> c_int;
    set_bus_client(Handle, c_int) -> c_int;
    set_method_call_timeout(Handle, u64) -> c_int;
    start(Handle) -> c_int;
    match_signal(Handle, *mut Handle, Text, Text, Text, Text, Option<Handler>, Handle) -> c_int;
    process(Handle, *mut Handle) -> c_int;
    wait(Handle, u64) -> c_int;
    message_unref(Handle) -> Handle;
    message_is_signal(Handle, Text, Text) -> c_int;
    message_get_destination(Handle) -> Text;
    message_get_path(Handle) -> Text;
    message_has_signature(Handle, Text) -> c_int;
    message_read_basic(Handle, c_char, *mut Text) -> c_int;
}

const PATH: &CStr = c"/org/freedesktop/oom1";
const INTERFACE: &CStr = c"org.freedesktop.oom1.Manager";
const MEMBER: &CStr = c"Killed";
struct Bus<'a> {
    api: &'a Api,
    raw: Handle,
}
impl Drop for Bus<'_> {
    fn drop(&mut self) {
        // SAFETY: this is the unique reference returned by sd_bus_new.
        unsafe {
            (self.api.close_unref)(self.raw);
        }
    }
}

impl<'a> Bus<'a> {
    fn subscribe(api: &'a Api) -> Option<Self> {
        let mut raw = null_mut();
        // SAFETY: all input strings are static. The connection owns the
        // floating match slot. No callback or userdata is installed.
        unsafe {
            if (api.new)(&mut raw) < 0 {
                return None;
            }
            let bus = Self { api, raw };
            if (api.set_address)(raw, c"unix:path=/run/dbus/system_bus_socket".as_ptr()) < 0
                || (api.set_bus_client)(raw, 1) < 0
                || (api.set_method_call_timeout)(raw, 2_000_000) < 0
                || (api.start)(raw) < 0
                || (api.match_signal)(
                    raw,
                    null_mut(),
                    c"org.freedesktop.oom1".as_ptr(),
                    PATH.as_ptr(),
                    INTERFACE.as_ptr(),
                    MEMBER.as_ptr(),
                    None,
                    null_mut(),
                ) < 0
            {
                return None;
            }
            Some(bus)
        }
    }

    fn read(&self) {
        let api = self.api;
        loop {
            let mut message = null_mut();
            // SAFETY: process returns either no message or an owned reference;
            // parse borrowed fields before releasing that reference once.
            unsafe {
                let rc = (api.process)(self.raw, &mut message);
                if rc < 0 || (rc == 0 && (api.wait)(self.raw, u64::MAX) < 0) {
                    return;
                }
                if !message.is_null() {
                    self.signal(message);
                    (api.message_unref)(message);
                }
            }
        }
    }

    fn signal(&self, message: Handle) {
        let api = self.api;
        // This connection has exactly ONE broadcast match. The broker
        // enforces ownership of org.freedesktop.oom1 at send time. Directed
        // messages bypass match rules, so never accept a destination.
        // SAFETY: message is live, and the exact signature fixes the type
        // of both output pointers. Borrowed strings never escape this call.
        unsafe {
            if !(api.message_get_destination)(message).is_null()
                || (api.message_is_signal)(message, INTERFACE.as_ptr(), MEMBER.as_ptr()) <= 0
                || (api.message_has_signature)(message, c"ss".as_ptr()) <= 0
            {
                return;
            }
            let path = (api.message_get_path)(message);
            if path.is_null() || CStr::from_ptr(path) != PATH {
                return;
            }
            let mut group = null();
            let mut reason = null();
            if (api.message_read_basic)(message, b's' as c_char, &mut group) <= 0
                || (api.message_read_basic)(message, b's' as c_char, &mut reason) <= 0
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
