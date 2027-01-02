//! Private, single-caller Qt boundary. Only the mailbox is shared with workers.
mod end;
mod history;
mod layout;
mod mailbox;
mod session;
mod sizing;

use gentrix_client::Grid;
use gentrix_protocol::{
    CellSpan, INPUT_MAX, ImageUpdate, Maintenance, Paint, PaneId, Revision, Target,
};
use mailbox::{Delivery, Mailbox};
use std::{io, panic, ptr, slice, sync::Arc};

/// NUL-terminated version of the desktop library linked into this process.
#[unsafe(no_mangle)]
pub extern "C" fn gx_desktop_version() -> *const std::ffi::c_char {
    concat!(env!("CARGO_PKG_VERSION"), "\0").as_ptr().cast()
}

const GX_ABI: u32 = 19;
const GX_VIEW: u32 = 1;
const GX_WRITER: u32 = 2;
const GX_FINISHED: u32 = 3;
const GX_ERROR: u32 = 4;
const GX_RELEASED: u32 = 5;
const GX_IDLE: u32 = 6;
const GX_SELECTED: u32 = 7;
const GX_TEMP_VIEW: u32 = 8;
const GX_TEMP_WRITER: u32 = 9;
const GX_COLD_VIEW: u32 = 10;
const GX_COLD_IDLE: u32 = 11;
const GX_SLEEPING: u32 = 12;
const GX_BOUND_VIEW: u32 = 13;
const GX_BOUND_WRITER: u32 = 14;
const GX_BOUND_IDLE: u32 = 15;

#[repr(C)]
pub struct GxRow {
    text: *const u8,
    len: usize,
    runs: *const Paint,
    count: usize,
    spans: *const CellSpan,
    span_count: usize,
    changed: u64,
    wrapped: bool,
}

#[repr(C)]
pub struct GxImage {
    pixels: *const u8,
    width: u32,
    height: u32,
    channels: u32,
    x: i32,
    y: i32,
    w: u32,
    h: u32,
    sx: u32,
    sy: u32,
    sw: u32,
    sh: u32,
    layer: u8,
}

#[repr(C)]
pub struct GxFrame {
    rows: *const GxRow,
    count: usize,
    reason: *const u8,
    reason_len: usize,
    title: *const u8,
    title_len: usize,
    frame: u64,
    state: u32,
    cursor_utf16: i32,
    cursor_y: i32,
    cursor_column: u16,
    cols: u16,
    cursor_shape: u8,
    bracketed_paste: bool,
    alternate: bool,
    mouse_epoch: u64,
    mouse_tracking: u8,
    mouse_pixels: bool,
    maintenance: u8,
    canonical_echo: bool,
    images: *const GxImage,
    image_count: usize,
    image_revision: u64,
    cell_width: u16,
    cell_height: u16,
    images_omitted: bool,
}

pub struct GxView {
    mailbox: Arc<Mailbox>,
    bound: Option<Target>,
    cold: bool,
    screen: Option<Arc<Grid>>,
    rows: Vec<GxRow>,
    images: Vec<GxImage>,
    image_revision: u64,
    reason: String,
    mode: u32,
    observer: bool,
    uncertain: bool,
}

impl GxView {
    fn new() -> io::Result<Self> {
        Ok(Self::with_mailbox(Mailbox::new()?))
    }

    fn with_mailbox(mailbox: Mailbox) -> Self {
        Self {
            mailbox: Arc::new(mailbox),
            bound: None,
            cold: false,
            screen: None,
            rows: Vec::new(),
            images: Vec::new(),
            image_revision: 0,
            reason: String::new(),
            mode: GX_VIEW,
            observer: false,
            uncertain: false,
        }
    }

    fn project_images(&mut self, screen: &Grid) {
        // Both cuts are live here. Reuse keeps the Arc (and all borrowed
        // pixels) alive. Never ask Qt to compare an expired pointer: it may
        // have skipped any number of deliveries while holding Review.
        let previous = self.screen.as_ref().and_then(|s| s.images.as_ref());
        if previous.map(Arc::as_ptr) == screen.images.as_ref().map(Arc::as_ptr) {
            return;
        }
        self.image_revision += 1;
        self.images.clear();
        let Some(ImageUpdate::Draw(scene)) = screen.images.as_deref() else {
            return;
        };
        self.images.extend(scene.placements.iter().map(|p| {
            let s = &scene.sources[usize::from(p.source)];
            GxImage {
                pixels: s.pixels.as_ptr(),
                width: s.width,
                height: s.height,
                channels: u32::from(s.channels),
                x: p.x,
                y: p.y,
                w: p.w,
                h: p.h,
                sx: p.sx,
                sy: p.sy,
                sw: p.sw,
                sh: p.sh,
                layer: p.layer,
            }
        }));
    }

    fn take(&mut self) -> Option<GxFrame> {
        let (mode, update) = self.mailbox.take()?;
        self.mode = mode;
        if let Some(screen) = update.screen {
            self.rows.clear();
            self.rows.extend(screen.rows.iter().map(|row| GxRow {
                text: row.text.as_ptr(),
                len: row.text.len(),
                runs: row.runs.as_ptr(),
                count: row.runs.len(),
                spans: row.spans.as_ref().map_or(ptr::null(), |s| s.as_ptr()),
                span_count: row.spans.as_ref().map_or(0, Vec::len),
                changed: row.changed.0,
                wrapped: row.wrapped,
            }));
            self.project_images(&screen);
            self.screen = Some(screen);
        }
        if let Some(reason) = update.reason {
            self.reason = reason;
        }
        let screen = self.screen.as_ref();
        let (cursor_utf16, cursor_y, cursor_column) =
            screen.and_then(|s| s.cursor).map_or((-1, -1, 0), |c| {
                (c.utf16 as i32, i32::from(c.row), c.column)
            });
        let mouse = screen.and_then(|s| s.mouse);
        let (cell_width, cell_height, images_omitted) =
            match screen.and_then(|s| s.images.as_deref()) {
                Some(ImageUpdate::Draw(scene)) => (scene.cell.width, scene.cell.height, false),
                None => (0, 0, false),
                _ => (0, 0, true),
            };
        let title = screen.and_then(|s| s.title.as_deref()).unwrap_or_default();
        Some(GxFrame {
            rows: self.rows.as_ptr(),
            count: self.rows.len(),
            reason: self.reason.as_ptr(),
            reason_len: self.reason.len(),
            title: title.as_ptr(),
            title_len: title.len(),
            frame: screen.map_or(0, |s| s.frame.0),
            state: mode,
            cursor_utf16,
            cursor_y,
            cursor_column,
            cols: screen.map_or(0, |s| s.size.cols),
            cursor_shape: screen.map_or(0, |s| s.modes.cursor_shape),
            bracketed_paste: screen.is_some_and(|s| s.modes.bracketed_paste),
            alternate: screen.is_some_and(|s| s.modes.alternate),
            mouse_epoch: mouse.map_or(0, |m| m.epoch.0),
            mouse_tracking: mouse.map_or(0, |m| m.tracking),
            mouse_pixels: mouse.is_some_and(|m| m.pixels),
            maintenance: update.maintenance,
            canonical_echo: screen.is_some_and(|s| s.canonical_echo),
            images: self.images.as_ptr(),
            image_count: self.images.len(),
            image_revision: self.image_revision,
            cell_width,
            cell_height,
            images_omitted,
        })
    }
}

impl Drop for GxView {
    fn drop(&mut self) {
        self.mailbox.close();
    }
}

/// # Safety
/// `address` must span `len` readable bytes for this call. The caller owns the
/// returned handle and must use it on one thread until closing it once.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_open(
    abi: u32,
    frame_size: usize,
    address: *const u8,
    len: usize,
    access: u32,
) -> *mut GxView {
    panic::catch_unwind(|| {
        if abi != GX_ABI || frame_size != size_of::<GxFrame>() || address.is_null() || len > 1024 {
            return ptr::null_mut();
        }
        // SAFETY: the caller supplies the bounded address for this call.
        let bytes = unsafe { slice::from_raw_parts(address, len) };
        if matches!(access, GX_COLD_VIEW | GX_COLD_IDLE) {
            let Ok(target) = serde_json::from_slice(bytes) else {
                return ptr::null_mut();
            };
            let mut view = GxView::with_mailbox(Mailbox::dormant());
            view.bound = Some(target);
            view.cold = true;
            view.observer = access == GX_COLD_VIEW;
            view.mode = GX_SLEEPING;
            return Box::into_raw(Box::new(view));
        }
        let source = match access {
            GX_SELECTED => session::Selection::decode(bytes).map(session::Source::Selected),
            GX_BOUND_VIEW | GX_BOUND_WRITER | GX_BOUND_IDLE => {
                let mode = match access {
                    GX_BOUND_VIEW => GX_VIEW,
                    GX_BOUND_WRITER => GX_WRITER,
                    _ => GX_IDLE,
                };
                serde_json::from_slice(bytes)
                    .ok()
                    .map(|target| session::Source::Bound(target, mode))
            }
            GX_TEMP_VIEW | GX_TEMP_WRITER => {
                serde_json::from_slice(bytes)
                    .ok()
                    .map(|(operation, target)| session::Source::Temporary {
                        operation,
                        target,
                        access: if access == GX_TEMP_VIEW {
                            GX_VIEW
                        } else {
                            GX_WRITER
                        },
                    })
            }
            GX_VIEW | GX_WRITER | GX_IDLE if len == 32 => str::from_utf8(bytes)
                .ok()
                .and_then(|s| s.parse::<PaneId>().ok())
                .map(|pane| session::Source::Open(pane, access)),
            _ => None,
        };
        let Some(source) = source else {
            return ptr::null_mut();
        };
        let Ok(mut view) = GxView::new() else {
            return ptr::null_mut();
        };
        // A workspace already has an exact occupant before its worker
        // connects. A failed first read must not fall back to resolving a pane.
        if let session::Source::Bound(target, _) = source {
            view.bound = Some(target);
        }
        view.observer = matches!(access, GX_VIEW | GX_SELECTED | GX_TEMP_VIEW | GX_BOUND_VIEW);
        if session::start(Arc::clone(&view.mailbox), source).is_err() {
            return ptr::null_mut();
        }
        Box::into_raw(Box::new(view))
    })
    .unwrap_or(ptr::null_mut())
}

/// # Safety
/// Disable the notifier first and re-enable it on refusal. Only a cold
/// observer with no input in progress may give up its reader. A successful
/// suspension leaves the borrowed cut intact and invalidates the fd.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_suspend(view: *mut GxView) -> bool {
    panic::catch_unwind(|| {
        // SAFETY: the caller holds this handle exclusively for the call.
        let Some(v) = (unsafe { view.as_mut() }) else {
            return false;
        };
        if !v.cold || !matches!(v.mode, GX_VIEW | GX_IDLE) || v.uncertain || !v.mailbox.suspend() {
            return false;
        }
        v.mode = GX_SLEEPING;
        true
    })
    .unwrap_or(false)
}

/// # Safety
/// Disable the notifier first. On success replace it with the returned
/// borrowed fd. Prior frame slices remain valid until the next take or close.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_reconnect(view: *mut GxView) -> i32 {
    panic::catch_unwind(|| {
        // SAFETY: the caller holds this handle exclusively for the call.
        let v = unsafe { view.as_mut() }?;
        if !matches!(v.mode, GX_ERROR | GX_SLEEPING) {
            return None;
        }
        let screen = v.screen.as_deref();
        v.uncertain |= v.mailbox.uncertain();
        let source = session::Source::Reconnect {
            target: screen.map(|s| s.target).or(v.bound)?,
            frame: screen.map_or(Revision(0), |s| s.frame),
            geometry: screen.map_or(Revision(0), |s| s.geometry),
            parsed: screen.map_or(Revision(0), |s| s.parsed),
            observer: v.observer,
            uncertain: v.uncertain,
            start_node: v.mode == GX_ERROR,
        };
        // Never revive the old queue or let a late grant or detach receipt
        // reach the new reader. A fresh worker can only start as an observer.
        let mailbox = Arc::new(Mailbox::new().ok()?);
        session::start(Arc::clone(&mailbox), source).ok()?;
        v.mailbox.close();
        v.mailbox = mailbox;
        v.mode = GX_VIEW;
        Some(v.mailbox.fd())
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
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
/// `view` must be null or live and borrowed on its owning thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_projection_interval(view: *const GxView, milliseconds: u32) {
    let _ = panic::catch_unwind(|| {
        // SAFETY: the handle is borrowed on the caller thread for this call.
        if let Some(v) = unsafe { view.as_ref() } {
            v.mailbox.set_projection_interval(milliseconds);
        }
    });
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

/// Copy the last received cut's identity, frame progress and local writer evidence on demand.
/// This cannot acquire a writer, resize, or enumerate unrelated terminals.
///
/// # Safety
/// `view` is null or live on this thread. `out` is null or writable for
/// 1024 bytes and disjoint from the view. Returns a JSON length or zero.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_control_scope(view: *const GxView, out: *mut u8) -> usize {
    panic::catch_unwind(|| {
        // SAFETY: a synchronous borrow of the opaque view on its owner thread.
        let v = unsafe { view.as_ref() }?;
        let screen = v.screen.as_ref()?;
        if out.is_null() {
            return None;
        }
        let (writer, idle) = v.mailbox.input_scope();
        // SAFETY: the caller provides a separate writable result buffer.
        let mut bytes = unsafe { slice::from_raw_parts_mut(out, 1024) };
        let data = serde_json::json!({
            "target":screen.target, "writer":writer, "idle":idle && v.mode == GX_WRITER,
            "frame":screen.frame, "fullFrame":screen.full_frame,
        });
        serde_json::to_writer(&mut bytes, &data).ok()?;
        Some(1024 - bytes.len())
    })
    .ok()
    .flatten()
    .unwrap_or(0)
}

/// Compare with the identity behind the last delivered frame, not a pane
/// lookup or an update still waiting in the mailbox. No network access.
///
/// # Safety
/// `view` must be null or live on the caller thread. `data` must be null or
/// span `len` readable bytes for this call only.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_matches_target(
    view: *const GxView,
    data: *const u8,
    len: usize,
) -> bool {
    // SAFETY: the caller retains the view and the bounded JSON for this call.
    let Some(screen) = (unsafe { view.as_ref() }).and_then(|v| v.screen.as_ref()) else {
        return false;
    };
    if data.is_null() || len > 1024 {
        return false;
    }
    // SAFETY: the caller supplies the bytes of one serialized target.
    let bytes = unsafe { slice::from_raw_parts(data, len) };
    serde_json::from_slice(bytes).ok() == Some(screen.target)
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
            .enqueue(unsafe { slice::from_raw_parts(data, len) }, Delivery::Bytes)
    })
    .unwrap_or(false)
}

/// # Safety
/// Same borrowing rules as `gx_send`. The bytes describe a single keyboard gesture.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_key(view: *mut GxView, data: *const u8, len: usize) -> bool {
    panic::catch_unwind(|| {
        // SAFETY: caller retains the live handle for this synchronous call.
        let Some(view) = (unsafe { view.as_ref() }) else {
            return false;
        };
        if view.mode != GX_WRITER || data.is_null() || !(4..=68).contains(&len) {
            return false;
        }
        // SAFETY: bounded caller-owned key slice, copied before returning.
        let bytes = unsafe { slice::from_raw_parts(data, len) };
        gentrix_protocol::KeyEvent::parse(bytes).is_ok()
            && view.mailbox.enqueue(bytes, Delivery::Key)
    })
    .unwrap_or(false)
}

/// # Safety
/// Same borrowing rules as `gx_send`. One fixed-size pointer gesture.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_mouse(view: *mut GxView, data: *const u8, len: usize) -> bool {
    use gentrix_protocol::MouseEvent;
    panic::catch_unwind(|| {
        // SAFETY: caller retains the live handle for this synchronous call.
        let Some(view) = (unsafe { view.as_ref() }) else {
            return false;
        };
        if view.mode != GX_WRITER || data.is_null() || len != MouseEvent::LEN {
            return false;
        }
        // SAFETY: caller provides exactly one readable record.
        let bytes = unsafe { slice::from_raw_parts(data, len) };
        let Ok(event) = MouseEvent::parse(bytes) else {
            return false;
        };
        view.screen.as_ref().is_some_and(|s| {
            s.mouse.is_some_and(|m| m.epoch == event.epoch)
                && event.col < s.size.cols
                && event.row < s.size.rows
        }) && view.mailbox.enqueue(bytes, Delivery::Mouse)
    })
    .unwrap_or(false)
}

/// # Safety
/// Same borrowing rules as `gx_send`. The bytes are unframed clipboard text.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_paste(
    view: *mut GxView,
    data: *const u8,
    len: usize,
    bracketed: bool,
) -> bool {
    panic::catch_unwind(|| {
        // SAFETY: caller retains the live handle for this synchronous call.
        let Some(view) = (unsafe { view.as_ref() }) else {
            return false;
        };
        if view.mode != GX_WRITER
            || data.is_null()
            || !(1..=gentrix_protocol::PASTE_MAX).contains(&len)
            || !view
                .screen
                .as_ref()
                .is_some_and(|s| s.modes.bracketed_paste == bracketed)
        {
            return false;
        }
        // SAFETY: bounded caller-owned clipboard slice, copied before returning.
        let bytes = unsafe { slice::from_raw_parts(data, len) };
        gentrix_protocol::validate_paste(bytes, bracketed).is_ok()
            && view.mailbox.enqueue(bytes, Delivery::Paste(bracketed))
    })
    .unwrap_or(false)
}

/// # Safety
/// `view` must be null or live on the caller thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_supports_maintenance(view: *const GxView) -> bool {
    // SAFETY: the view owns the reader's capability snapshot for this connection.
    unsafe { view.as_ref() }.is_some_and(|v| v.mailbox.maintenance_supported.get() == Some(&true))
}

/// # Safety
/// `view` must be null or live on the caller thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_supports_prompt_clear(view: *const GxView) -> bool {
    // SAFETY: the view owns the reader's capability snapshot for this connection.
    unsafe { view.as_ref() }.is_some_and(|v| v.mailbox.prompt_clear_supported.get() == Some(&true))
}

/// Only a reviewed effect on an idle writer. The keeper checks this cut
/// again on the writer's original connection, not the observing connection.
///
/// # Safety
/// `view` must be null or live on the caller thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_maintain(view: *mut GxView, frame: u64, action: u8) -> bool {
    panic::catch_unwind(|| {
        // SAFETY: caller retains the live handle through this synchronous borrow.
        let Some(v) = (unsafe { view.as_ref() }) else {
            return false;
        };
        let operation = match action {
            1 => Maintenance::Clear,
            2 => Maintenance::Purge,
            3 => Maintenance::Reset,
            4 => Maintenance::ClearAbovePrompt,
            _ => return false,
        };
        let supported = if operation == Maintenance::ClearAbovePrompt {
            &v.mailbox.prompt_clear_supported
        } else {
            &v.mailbox.maintenance_supported
        };
        supported.get() == Some(&true)
            && v.mode == GX_WRITER
            && v.screen.as_ref().is_some_and(|s| {
                s.frame == Revision(frame)
                    && (!s.modes.alternate || operation == Maintenance::Reset)
            })
            && v.mailbox
                .enqueue(&[], Delivery::Maintain(Revision(frame), operation))
    })
    .unwrap_or(false)
}

/// Fence input now; the worker confirms the FIFO and detaches asynchronously.
///
/// # Safety
/// `view` must be null or live on the caller thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_drain(view: *mut GxView) -> bool {
    panic::catch_unwind(|| {
        // SAFETY: the live handle and any borrowed frame remain on this thread.
        unsafe { view.as_ref() }
            .is_some_and(|v| v.mode == GX_WRITER && v.mailbox.request(GX_WRITER))
    })
    .unwrap_or(false)
}

/// Ask for one grant on the original target. Explicit observers and views
/// with uncertain delivery never qualify.
///
/// # Safety
/// `view` must be null or live on the caller thread.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn gx_resume(view: *mut GxView) -> bool {
    panic::catch_unwind(|| {
        // SAFETY: the live handle and any borrowed frame remain on this thread.
        let Some(v) = (unsafe { view.as_ref() }) else {
            return false;
        };
        match v.mode {
            GX_RELEASED => v.mailbox.request(GX_RELEASED),
            GX_IDLE => v.screen.as_ref().is_some_and(|screen| {
                if !v.mailbox.request(GX_IDLE) {
                    return false;
                }
                session::claim(&v.mailbox, screen.target);
                true
            }),
            _ => false,
        }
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
