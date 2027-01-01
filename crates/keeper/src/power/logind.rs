//! One noninteractive sleep inhibitor. Only its write end leaves this call.
use crate::sd_bus::{self, Bus, Handle, TIMEOUT_US, Text, check};
use gentrix_protocol::Refusal;
use std::{
    ffi::{CStr, c_char, c_int},
    fs::File,
    io,
    os::{fd::FromRawFd, unix::fs::FileTypeExt},
    ptr::null_mut,
    time::Instant,
};

// sd_bus_error, initialized to SD_BUS_ERROR_NULL. Never expose the bus's
// free-form error message to a client.
#[repr(C)]
#[derive(Default)]
struct Error {
    name: Text,
    message: Text,
    need_free: c_int,
}

sd_bus::api! {
    Logind {
        is_ready(Handle) -> c_int;
        set_allow_interactive_authorization(Handle, c_int) -> c_int;
        call_method(Handle, Text, Text, Text, Text, *mut Error, *mut Handle, Text, ...) -> c_int;
        error_free(*mut Error) -> ();
    }
}

pub(super) fn acquire(active: bool) -> Result<File, Refusal> {
    let library = sd_bus::library().ok_or(Refusal::Unsupported)?;
    let logind = Logind::load(&library).ok_or(Refusal::Unsupported)?;
    let start = Instant::now();
    let bus = Bus::connect(&library).map_err(refusal)?;
    logind.ready(&bus, start).map_err(refusal)?;
    let why = if active {
        c"Keep awake while the selected task is running"
    } else {
        c"Keep awake continuously"
    };
    let mut error = Error::default();
    let mut reply = null_mut();
    // SAFETY: the private connection is live, and the four variadic string
    // pointers match ssss. Copy out the result before freeing either output.
    unsafe {
        let rc = (logind.call_method)(
            bus.raw,
            c"org.freedesktop.login1".as_ptr(),
            c"/org/freedesktop/login1".as_ptr(),
            c"org.freedesktop.login1.Manager".as_ptr(),
            c"Inhibit".as_ptr(),
            &mut error,
            &mut reply,
            c"ssss".as_ptr(),
            c"sleep".as_ptr(),
            c"Gentrix".as_ptr(),
            why.as_ptr(),
            c"block".as_ptr(),
        );
        let result = if rc < 0 {
            Err(error.refusal(-rc))
        } else if reply.is_null() {
            Err(Refusal::Unsupported)
        } else {
            inhibitor(&bus, reply)
        };
        if !reply.is_null() {
            (bus.api.message_unref)(reply);
        }
        (logind.error_free)(&mut error);
        result
    }
}

impl Logind<'_> {
    fn ready(&self, bus: &Bus<'_>, start: Instant) -> Result<(), c_int> {
        // A synchronous method timeout starts *after* bus authentication
        // and Hello. Drive those here against the same monotonic deadline.
        let remaining = || {
            let left = TIMEOUT_US.saturating_sub(start.elapsed().as_micros() as u64);
            (left > 0).then_some(left).ok_or(libc::ETIMEDOUT)
        };
        // SAFETY: this thread exclusively owns the connection. A null
        // process output leaves message cleanup to sd-bus.
        unsafe {
            check((self.set_allow_interactive_authorization)(bus.raw, 0))?;
            loop {
                let ready = (self.is_ready)(bus.raw);
                check(ready)?;
                if ready > 0 {
                    return check((bus.api.set_method_call_timeout)(bus.raw, remaining()?));
                }
                let rc = (bus.api.process)(bus.raw, null_mut());
                check(rc)?;
                let left = remaining()?;
                if rc == 0 {
                    check((bus.api.wait)(bus.raw, left))?;
                }
            }
        }
    }
}

fn inhibitor(bus: &Bus<'_>, reply: Handle) -> Result<File, Refusal> {
    let mut fd: c_int = -1;
    // SAFETY: the reply owns the descriptor. An exact h signature selects
    // a single int output. Duplicate atomically before releasing the reply.
    let file = unsafe {
        if (bus.api.message_has_signature)(reply, c"h".as_ptr()) <= 0
            || (bus.api.message_read_basic)(reply, b'h' as c_char, (&raw mut fd).cast()) <= 0
            || fd < 0
        {
            return Err(Refusal::Unsupported);
        }
        let flags = libc::fcntl(fd, libc::F_GETFL);
        if flags < 0 || flags & libc::O_ACCMODE != libc::O_WRONLY {
            return Err(Refusal::Unsupported);
        }
        let owned = libc::fcntl(fd, libc::F_DUPFD_CLOEXEC, 3);
        if owned < 0 {
            return Err(io::Error::last_os_error()
                .raw_os_error()
                .map_or(Refusal::Offline, refusal));
        }
        File::from_raw_fd(owned)
    };
    if !file.metadata().is_ok_and(|m| m.file_type().is_fifo()) {
        return Err(Refusal::Unsupported);
    }
    Ok(file)
}

impl Error {
    fn refusal(&self, errno: c_int) -> Refusal {
        if self.name.is_null() {
            return refusal(errno);
        }
        // SAFETY: sd_bus_error_free has not yet released this C string.
        // In particular sd-bus maps even the generic Failed to EACCES.
        match unsafe { CStr::from_ptr(self.name) }.to_bytes() {
            b"org.freedesktop.DBus.Error.Failed"
            | b"org.freedesktop.DBus.Error.Disconnected"
            | b"org.freedesktop.DBus.Error.NoReply"
            | b"org.freedesktop.DBus.Error.Timeout"
            | b"org.freedesktop.DBus.Error.TimedOut" => Refusal::Offline,
            b"org.freedesktop.DBus.Error.ServiceUnknown"
            | b"org.freedesktop.DBus.Error.NameHasNoOwner"
            | b"org.freedesktop.DBus.Error.UnknownObject"
            | b"org.freedesktop.DBus.Error.UnknownInterface"
            | b"org.freedesktop.DBus.Error.UnknownMethod"
            | b"org.freedesktop.DBus.Error.NotSupported" => Refusal::Unsupported,
            b"org.freedesktop.DBus.Error.AccessDenied"
            | b"org.freedesktop.DBus.Error.AuthFailed"
            | b"org.freedesktop.DBus.Error.InteractiveAuthorizationRequired"
            | b"org.freedesktop.PolicyKit1.Error.NotAuthorized" => Refusal::Denied,
            b"org.freedesktop.login1.OperationInProgress"
            | b"org.freedesktop.DBus.Error.LimitsExceeded" => Refusal::Busy,
            _ => refusal(errno),
        }
    }
}

fn refusal(errno: c_int) -> Refusal {
    match errno {
        libc::EPERM | libc::EACCES => Refusal::Denied,
        libc::EBUSY | libc::EAGAIN | libc::ENOBUFS | libc::EMFILE | libc::ENFILE => Refusal::Busy,
        // Missing socket, service, object, method, or Unix fd support.
        libc::ENOENT
        | libc::ECONNREFUSED
        | libc::EHOSTUNREACH
        | libc::EHOSTDOWN
        | libc::ENXIO
        | libc::ENOSYS
        | libc::EOPNOTSUPP
        | libc::EBADR
        | libc::EBADMSG
        | libc::EINVAL => Refusal::Unsupported,
        _ => Refusal::Offline,
    }
}
