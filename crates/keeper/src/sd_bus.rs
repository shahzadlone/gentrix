//! Private connections to the local system bus. Never use the launching
//! shell's session bus or a DBUS_SYSTEM_BUS_ADDRESS override.
use libloading::Library;
use std::{
    ffi::{c_char, c_int, c_void},
    ptr::null_mut,
};

pub(crate) type Handle = *mut c_void;
pub(crate) type Text = *const c_char;

pub(crate) fn library() -> Option<Library> {
    // SAFETY: load the versioned system ABI. Each set of symbols borrows
    // this library, so no call (including cleanup) can outlive it.
    unsafe { Library::new("libsystemd.so.0").ok() }
}

// Each client loads only its own additions to the common sd-bus.h ABI.
macro_rules! api {
    ($vis:vis $name:ident { $($method:ident ($($arg:tt)*) -> $ret:ty;)+ }) => {
        $vis struct $name<'a> {
            $($vis $method: libloading::Symbol<'a, unsafe extern "C" fn($($arg)*) -> $ret>,)+
        }
        impl<'a> $name<'a> {
            fn load(library: &'a libloading::Library) -> Option<Self> {
                // SAFETY: declarations at each invocation match sd-bus.h.
                unsafe {
                    Some(Self {
                        $($method: library.get(concat!("sd_bus_", stringify!($method), "\0").as_bytes()).ok()?,)+
                    })
                }
            }
        }
    };
}
pub(crate) use api;

api! {
    pub(crate) Common {
        new(*mut Handle) -> c_int;
        close_unref(Handle) -> Handle;
        set_address(Handle, Text) -> c_int;
        set_bus_client(Handle, c_int) -> c_int;
        set_method_call_timeout(Handle, u64) -> c_int;
        start(Handle) -> c_int;
        process(Handle, *mut Handle) -> c_int;
        wait(Handle, u64) -> c_int;
        message_unref(Handle) -> Handle;
        message_has_signature(Handle, Text) -> c_int;
        message_read_basic(Handle, c_char, *mut c_void) -> c_int;
    }
}

pub(crate) struct Bus<'a> {
    pub(crate) api: Common<'a>,
    pub(crate) raw: Handle,
}

impl Drop for Bus<'_> {
    fn drop(&mut self) {
        // SAFETY: this is the unique reference returned by sd_bus_new.
        unsafe {
            (self.api.close_unref)(self.raw);
        }
    }
}

pub(crate) fn check(rc: c_int) -> Result<(), c_int> {
    if rc < 0 { Err(-rc) } else { Ok(()) }
}

pub(crate) const TIMEOUT_US: u64 = 2_000_000;

impl<'a> Bus<'a> {
    pub(crate) fn connect(library: &'a Library) -> Result<Self, c_int> {
        let api = Common::load(library).ok_or(libc::ENOSYS)?;
        let mut raw = null_mut();
        // SAFETY: new initializes raw on success. The bus owns it from
        // then on, including on any configuration or startup failure.
        unsafe {
            check((api.new)(&mut raw))?;
            let bus = Self { api, raw };
            let address = c"unix:path=/run/dbus/system_bus_socket";
            check((bus.api.set_address)(raw, address.as_ptr()))?;
            check((bus.api.set_bus_client)(raw, 1))?;
            check((bus.api.set_method_call_timeout)(raw, TIMEOUT_US))?;
            check((bus.api.start)(raw))?;
            Ok(bus)
        }
    }
}
