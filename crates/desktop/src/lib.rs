//! Private, single-caller Qt boundary. Only the mailbox is shared with workers.
mod mailbox;
mod session;

use gentrix_client::Snapshot;
use gentrix_protocol::{INPUT_MAX, PaneId};
use mailbox::Mailbox;
use std::{io, panic, ptr, slice, sync::Arc};

const GX_ABI: u32 = 1;
const GX_VIEW: u32 = 1;
const GX_WRITER: u32 = 2;
const GX_FINISHED: u32 = 3;
const GX_ERROR: u32 = 4;

#[repr(C)]
pub struct GxFrame {
    text: *const u8,
    len: usize,
    reason: *const u8,
    reason_len: usize,
    frame: u64,
    state: u32,
    cursor_x: i32,
    cursor_y: i32,
}

pub struct GxView {
    mailbox: Arc<Mailbox>,
    screen: Option<Snapshot>,
    reason: String,
    mode: u32,
}

impl GxView {
    fn new() -> io::Result<Self> {
        Ok(Self {
            mailbox: Arc::new(Mailbox::new()?),
            screen: None,
            reason: String::new(),
            mode: GX_VIEW,
        })
    }

    fn take(&mut self) -> Option<GxFrame> {
        let (mode, update) = self.mailbox.take()?;
        self.mode = mode;
        if let Some(screen) = update.screen {
            self.screen = Some(screen);
        }
        if let Some(reason) = update.reason {
            self.reason = reason;
        }
        let screen = self.screen.as_ref();
        let text = screen.map_or("", |s| s.text.as_str());
        let (cursor_x, cursor_y) = screen
            .and_then(|s| s.cursor_utf16.zip(s.cursor))
            .map_or((-1, -1), |(x, (_, y))| (x as i32, i32::from(y)));
        Some(GxFrame {
            text: text.as_ptr(),
            len: text.len(),
            reason: self.reason.as_ptr(),
            reason_len: self.reason.len(),
            frame: screen.map_or(0, |s| s.frame.0),
            state: mode,
            cursor_x,
            cursor_y,
        })
    }
}

impl Drop for GxView {
    fn drop(&mut self) {
        self.mailbox.close();
    }
}

/// # Safety
/// `pane` must span `len` readable bytes for this call. The caller owns the
/// returned handle and must use it on one thread until closing it once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_open(
    abi: u32,
    frame_size: usize,
    pane: *const u8,
    len: usize,
    writer: bool,
) -> *mut GxView {
    panic::catch_unwind(|| {
        if abi != GX_ABI || frame_size != size_of::<GxFrame>() || pane.is_null() || len != 32 {
            return ptr::null_mut();
        }
        // SAFETY: the caller supplied the checked fixed-length ID for this call.
        let bytes = unsafe { slice::from_raw_parts(pane, len) };
        let Some(pane) = str::from_utf8(bytes)
            .ok()
            .and_then(|s| s.parse::<PaneId>().ok())
        else {
            return ptr::null_mut();
        };
        let Ok(view) = GxView::new() else {
            return ptr::null_mut();
        };
        if session::start(Arc::clone(&view.mailbox), pane, writer).is_err() {
            return ptr::null_mut();
        }
        Box::into_raw(Box::new(view))
    })
    .unwrap_or(ptr::null_mut())
}

/// # Safety
/// `view` must be null or live. Watch the borrowed fd; never read or close it.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_notify_fd(view: *const GxView) -> i32 {
    panic::catch_unwind(|| {
        // SAFETY: the handle is borrowed on the caller thread for this call.
        unsafe { view.as_ref() }.map_or(-1, |v| v.mailbox.fd())
    })
    .unwrap_or(-1)
}

/// # Safety
/// `view` must be null or exclusively held and live. `out` must be null or
/// writable for one frame. Returned slices expire on the next take or close.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_take(view: *mut GxView, out: *mut GxFrame) -> bool {
    panic::catch_unwind(|| {
        if out.is_null() || !out.is_aligned() {
            return false;
        }
        // SAFETY: a live handle is exclusively borrowed by the caller.
        let Some(frame) = unsafe { view.as_mut() }.and_then(GxView::take) else {
            return false;
        };
        // SAFETY: the caller supplies space for a frame, possibly uninitialized.
        unsafe { out.write(frame) };
        true
    })
    .unwrap_or(false)
}

/// # Safety
/// `view` must be null or live. `data` must span `len` readable bytes for
/// this call only. Acceptance copies the bytes; it is not a write receipt.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_send(view: *mut GxView, data: *const u8, len: usize) -> bool {
    panic::catch_unwind(|| {
        // SAFETY: this does not mutate or invalidate previously borrowed text.
        let Some(view) = (unsafe { view.as_ref() }) else {
            return false;
        };
        if view.mode != GX_WRITER || data.is_null() || !(1..=INPUT_MAX).contains(&len) {
            return false;
        }
        // SAFETY: non-null caller-owned data, bounded before making the slice.
        view.mailbox
            .enqueue(unsafe { slice::from_raw_parts(data, len) })
    })
    .unwrap_or(false)
}

/// # Safety
/// Disable the notifier first. `view` must be null or a live handle returned
/// by gx_open. No subsequent use of the handle, fd or its slices is valid.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_close(view: *mut GxView) {
    if !view.is_null() {
        let _ = panic::catch_unwind(|| {
            // SAFETY: the caller transfers the original allocation back once.
            drop(unsafe { Box::from_raw(view) });
        });
    }
}

#[cfg(test)]
mod tests;
