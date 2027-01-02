mod png;
mod reports;

use super::{Cursor, MAX_CAPTURE_BYTES, Modes};
use std::{
    cell::{RefCell, RefMut},
    ffi::{c_int, c_void},
    io, mem,
    ptr::{self, NonNull},
    slice,
};

type Handle = *mut c_void;
type Reply = unsafe extern "C" fn(Handle, *mut c_void, *const u8, usize);

unsafe extern "C" {
    fn gentrix_vt_new(
        cols: u16,
        rows: u16,
        reply: Reply,
        out: *mut Handle,
        origin: *mut Handle,
    ) -> c_int;
    fn ghostty_terminal_free(vt: Handle);
    fn ghostty_key_encoder_free(encoder: Handle);
    fn ghostty_key_event_free(event: Handle);
    fn gentrix_vt_key(
        vt: Handle,
        encoder: *mut Handle,
        event: *mut Handle,
        code: u16,
        action: u8,
        mods: u8,
        text: *const u8,
        len: usize,
        out: *mut u8,
        capacity: usize,
        written: *mut usize,
        release: *mut bool,
    ) -> c_int;
    fn ghostty_mouse_encoder_free(encoder: Handle);
    fn ghostty_mouse_event_free(event: Handle);
    fn gentrix_vt_mouse_mode(
        vt: Handle,
        encoder: *mut Handle,
        event: *mut Handle,
        tracking: *mut u8,
        format: *mut u8,
        alternate: *mut bool,
    ) -> c_int;
    fn gentrix_vt_mouse(
        vt: Handle,
        encoder: *mut Handle,
        event: *mut Handle,
        action: u8,
        button: u8,
        mods: u8,
        col: u16,
        row: u16,
        x: u8,
        y: u8,
        width: u16,
        height: u16,
        out: *mut u8,
        capacity: usize,
        written: *mut usize,
    ) -> c_int;
    fn ghostty_tracked_grid_ref_free(origin: Handle);
    fn ghostty_tracked_grid_ref_has_value(origin: Handle) -> bool;
    fn gentrix_vt_pin_point(pin: Handle, row: *mut u32, col: *mut u16) -> c_int;
    fn gentrix_vt_feed(vt: Handle, ctx: *mut c_void, bytes: *const u8, len: usize) -> c_int;
    fn gentrix_vt_resize(
        vt: Handle,
        ctx: *mut c_void,
        cols: u16,
        rows: u16,
        width: u16,
        height: u16,
        measured: bool,
    ) -> c_int;
    fn gentrix_vt_size(vt: Handle, cols: *mut u16, rows: *mut u16) -> c_int;
    fn gentrix_vt_history_len(vt: Handle, rows: *mut usize) -> c_int;
    fn gentrix_vt_link(
        vt: Handle,
        x: u16,
        y: u32,
        buf: *mut u8,
        capacity: usize,
        len: *mut usize,
    ) -> c_int;
    fn gentrix_vt_ground(vt: Handle, ground: *mut bool) -> c_int;
    fn gentrix_vt_title(vt: Handle, bytes: *mut *const u8, len: *mut usize) -> c_int;
    fn gentrix_vt_prompt_boundary(
        vt: Handle,
        start: u16,
        cursor: u16,
        input_y: u16,
        input_x: u16,
    ) -> c_int;
    fn gentrix_vt_synchronized(vt: Handle, held: *mut bool) -> c_int;
    fn ghostty_render_state_new(allocator: *const c_void, state: *mut Handle) -> c_int;
    fn ghostty_render_state_update(state: Handle, vt: Handle) -> c_int;
    fn ghostty_render_state_free(state: Handle);
    fn ghostty_render_state_row_iterator_free(rows: Handle);
    fn ghostty_render_state_row_cells_free(cells: Handle);
    fn gentrix_vt_images(state: Handle, iter: *mut Handle) -> c_int;
    fn ghostty_render_state_image_iterator_next(iter: Handle) -> bool;
    fn ghostty_render_state_image_iterator_free(iter: Handle);
    fn gentrix_vt_image(vt: Handle, iter: Handle, out: *mut Raster) -> c_int;
    fn gentrix_vt_input_modes(
        vt: Handle,
        application_cursor: *mut bool,
        bracketed_paste: *mut bool,
        alternate: *mut bool,
        kitty_flags: *mut u8,
    ) -> c_int;
    fn gentrix_vt_modes(
        vt: Handle,
        state: Handle,
        application_cursor: *mut bool,
        bracketed_paste: *mut bool,
        alternate: *mut bool,
        cursor_shape: *mut u8,
    ) -> c_int;
    fn gentrix_vt_render_row(
        state: Handle,
        rows: *mut Handle,
        cells: *mut Handle,
        next: *mut u16,
        y: u16,
        wrapped: *mut bool,
    ) -> c_int;
    fn gentrix_vt_render_cell(
        cells: Handle,
        x: u16,
        width: *mut u8,
        scalars: *mut u32,
        capacity: usize,
        count: *mut usize,
        fg: *mut u32,
        bg: *mut u32,
        flags: *mut u16,
    ) -> c_int;
    fn gentrix_vt_cursor(
        vt: Handle,
        x: *mut u16,
        y: *mut u16,
        visible: *mut bool,
        pending_wrap: *mut bool,
    ) -> c_int;
    fn gentrix_vt_continuation(vt: Handle, y: u16, continuation: *mut bool) -> c_int;
    fn gentrix_vt_cell(
        vt: Handle,
        x: u16,
        y: u32,
        source: u8,
        wrapped: *mut bool,
        width: *mut u8,
        scalars: *mut u32,
        capacity: usize,
        count: *mut usize,
        paint: *mut GridPaint,
    ) -> c_int;
}

// GhosttyResult from ghostty/vt/types.h.
const OUT_OF_SPACE: c_int = -3;

fn check(result: c_int) -> io::Result<()> {
    match result {
        0 => Ok(()),
        -1 => Err(io::ErrorKind::OutOfMemory.into()),
        -2 => Err(io::ErrorKind::InvalidInput.into()),
        -4 => Err(io::ErrorKind::NotFound.into()),
        -8 => Err(io::Error::new(
            io::ErrorKind::Unsupported,
            "expected libghostty-vt 1.1.0 with grid introspection",
        )),
        code => Err(io::Error::other(format!("libghostty-vt error {code}"))),
    }
}

#[derive(Default)]
enum Prompt {
    #[default]
    Absent,
    Drawing(Pin),
    Editing {
        start: Pin,
        input: Pin,
    },
}

struct Pin(NonNull<c_void>);

type Point = (u32, u16);

impl Pin {
    fn point(&self) -> io::Result<Point> {
        let (mut y, mut x) = (0, 0);
        // SAFETY: the owned reference remains valid even after eviction.
        check(unsafe { gentrix_vt_pin_point(self.0.as_ptr(), &mut y, &mut x) })?;
        Ok((y, x))
    }
}

impl Drop for Pin {
    fn drop(&mut self) {
        // SAFETY: sole owner. A tracked reference can outlive its terminal.
        unsafe { ghostty_tracked_grid_ref_free(self.0.as_ptr()) };
    }
}

#[derive(Default)]
enum Command {
    #[default]
    None,
    Running(Pin, Pin),
    Finished(Pin, Pin, Pin),
}

#[derive(Default)]
struct Replies {
    virtual_resize: Option<(u16, u16)>,
    prompt: Prompt,
    command: Command,
    reports: reports::Reports,
    bells: u64,
    bytes: Vec<u8>,
    error: Option<io::ErrorKind>,
}

impl Replies {
    fn context(&mut self) -> *mut c_void {
        ptr::from_mut(self).cast()
    }

    fn status(&self) -> io::Result<()> {
        self.error.map_or(Ok(()), |kind| Err(kind.into()))
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn gentrix_vt_bell(_: Handle, context: *mut c_void) {
    // SAFETY: only invoked synchronously under the exclusive outbox borrow.
    // An OSC terminated with BEL is not a bell. Let the parser decide.
    let state = unsafe { &mut *context.cast::<Replies>() };
    state.bells = state.bells.saturating_add(1);
}

#[unsafe(no_mangle)]
unsafe extern "C" fn gentrix_vt_marker(context: *mut c_void, phase: u8, pin: Handle) {
    // SAFETY: same synchronous context as write_pty. Each non-null pin is
    // transferred exactly once. No borrowed grid references escape.
    let state = unsafe { &mut *context.cast::<Replies>() };
    let point = NonNull::new(pin).map(Pin);
    let prompt = mem::take(&mut state.prompt);
    match (phase, point, prompt) {
        (1, Some(start), _) => {
            state.prompt = Prompt::Drawing(start);
            if matches!(state.command, Command::Running(..)) {
                state.command = Command::None;
            }
        }
        (2, Some(input), Prompt::Drawing(start)) => {
            state.prompt = Prompt::Editing { start, input };
        }
        (3, Some(output), Prompt::Editing { input, .. }) => {
            state.command = Command::Running(input, output);
        }
        (4, Some(end), _) => {
            if let Command::Running(begin, output) = mem::take(&mut state.command) {
                state.command = Command::Finished(begin, output, end);
            }
        }
        _ => state.command = Command::None,
    }
}

unsafe extern "C" fn reply(_: Handle, context: *mut c_void, data: *const u8, len: usize) {
    // SAFETY: the bridge borrows the outbox exclusively and synchronously for
    // feed/resize. No callback calls back into the VT or retains its slice.
    let replies = unsafe { &mut *context.cast::<Replies>() };
    if len == 0 || replies.error.is_some() {
        return;
    }
    // Ghostty 1.1 emits exactly one mode-2048 report from resize when
    // enabled. Unlike VT queries it bypasses the size callback, so never
    // expose the virtual image units as measured PTY pixels here either.
    let mut report = [0u8; 32];
    let bytes = if let Some((cols, rows)) = replies.virtual_resize {
        use io::Write;
        let mut dst = &mut report[..];
        if write!(dst, "\x1b[48;{rows};{cols};0;0t").is_err() {
            replies.error = Some(io::ErrorKind::InvalidData);
            return;
        }
        let used = 32 - dst.len();
        &report[..used]
    } else {
        // SAFETY: Ghostty supplies len initialized bytes during this call.
        unsafe { slice::from_raw_parts(data, len) }
    };
    let len = bytes.len();
    if len > 64 * 1024 - replies.bytes.len() {
        replies.error = Some(io::ErrorKind::StorageFull);
    } else if replies.bytes.try_reserve(len).is_err() {
        replies.error = Some(io::ErrorKind::OutOfMemory);
    } else {
        replies.bytes.extend_from_slice(bytes);
    }
}

#[derive(Default)]
pub(super) struct Cluster {
    inline: [u32; 8],
    spill: Vec<u32>,
}

impl Cluster {
    #[inline]
    fn read(
        &mut self,
        mut read: impl FnMut(&mut [u32], &mut usize) -> c_int,
    ) -> io::Result<&[u32]> {
        let mut count = 0;
        let result = read(&mut self.inline, &mut count);
        if result != OUT_OF_SPACE {
            check(result)?;
            return Ok(&self.inline[..count]);
        }
        if count > MAX_CAPTURE_BYTES {
            return Err(io::ErrorKind::FileTooLarge.into());
        }
        self.spill.resize(count, 0);
        check(read(&mut self.spill, &mut count))?;
        Ok(&self.spill[..count])
    }
}

// One lazily allocated render state per VT. Ghostty updates consume native
// dirty flags, so styled reads and cursor shapes must use the same snapshot.
#[derive(Default)]
pub(super) struct Render {
    state: Handle,
    rows: Handle,
    cells: Handle,
    images: Handle,
    next: u16,
    current: bool,
}

#[repr(C)]
struct Raster {
    pixels: *const u8,
    len: usize,
    generation: u64,
    width: u32,
    height: u32,
    channels: u32,
    col: i32,
    row: i32,
    z: i32,
    dx: u32,
    dy: u32,
    w: u32,
    h: u32,
    sx: u32,
    sy: u32,
    sw: u32,
    sh: u32,
    layer: u32,
}

pub(super) struct Paint {
    pub fg: Option<u32>,
    pub bg: Option<u32>,
    pub flags: u16,
}

impl Paint {
    fn new(fg: u32, bg: u32, flags: u16) -> Self {
        Self {
            fg: (fg != u32::MAX).then_some(fg),
            bg: (bg != u32::MAX).then_some(bg),
            flags,
        }
    }
}

// Mirrors GridPaint in bridge.c. Only C accesses the palette, filling it
// before the first indexed lookup. Never reuse across terminal mutations.
#[repr(C)]
pub(super) struct GridPaint {
    fg: u32,
    bg: u32,
    flags: u16,
    ready: bool,
    palette: mem::MaybeUninit<[[u8; 3]; 256]>,
}

impl GridPaint {
    pub(super) fn new() -> Self {
        Self {
            fg: u32::MAX,
            bg: u32::MAX,
            flags: 0,
            ready: false,
            palette: mem::MaybeUninit::uninit(),
        }
    }

    pub(super) fn paint(&self) -> Paint {
        Paint::new(self.fg, self.bg, self.flags)
    }
}

impl Render {
    fn row(&mut self, y: u16) -> io::Result<bool> {
        let mut wrapped = false;
        // SAFETY: the bridge initializes the iterators on demand. They are
        // exclusively borrowed and always rebound after an update.
        check(unsafe {
            gentrix_vt_render_row(
                self.state,
                &mut self.rows,
                &mut self.cells,
                &mut self.next,
                y,
                &mut wrapped,
            )
        })?;
        Ok(wrapped)
    }

    pub(super) fn cell<'a>(
        &mut self,
        x: u16,
        scratch: &'a mut Cluster,
    ) -> io::Result<(u8, &'a [u32], Paint)> {
        // Unset colors must be distinct from both explicit black and white.
        let (mut fg, mut bg, mut flags, mut width) = (u32::MAX, u32::MAX, 0, 0);
        let scalars = scratch.read(|buf, count| {
            // SAFETY: row() bound the cells to this render state. The bridge
            // keeps no pointers to the scratch buffer or style outputs.
            unsafe {
                gentrix_vt_render_cell(
                    self.cells,
                    x,
                    &mut width,
                    buf.as_mut_ptr(),
                    buf.len(),
                    count,
                    &mut fg,
                    &mut bg,
                    &mut flags,
                )
            }
        })?;
        Ok((width, scalars, Paint::new(fg, bg, flags)))
    }
}

impl Drop for Render {
    fn drop(&mut self) {
        // SAFETY: sole owner. All destructors accept NULL; the render
        // state is an independent copy, not a borrow of the terminal.
        unsafe {
            ghostty_render_state_image_iterator_free(self.images);
            ghostty_render_state_row_cells_free(self.cells);
            ghostty_render_state_row_iterator_free(self.rows);
            ghostty_render_state_free(self.state);
        }
    }
}

#[derive(Clone, Copy)]
pub(super) enum Line {
    Active(u16),
    History(u32),
    Marked { row: u32, start: u16, output: bool },
}

// Cache the effective mode until the next parser or geometry change. Input
// can arrive much more frequently than application output during a drag.
#[derive(Default)]
struct MouseEncoder {
    encoder: Handle,
    event: Handle,
    mode: Option<super::MouseMode>,
}

// NonNull keeps both native handles thread-local. Only Drop releases them.
pub(super) struct Terminal {
    handle: NonNull<c_void>,
    origin: NonNull<c_void>,
    encoder: Handle,
    event: Handle,
    mouse: RefCell<MouseEncoder>,
    replies: Replies,
    render: RefCell<Render>,
}

impl Terminal {
    pub(super) fn new(cols: u16, rows: u16) -> io::Result<Self> {
        png::init()?;
        let mut handle = ptr::null_mut();
        let mut origin = ptr::null_mut();
        // SAFETY: the bridge transfers both handles on success and frees the
        // terminal if callback setup or tracking fails.
        check(unsafe { gentrix_vt_new(cols, rows, reply, &mut handle, &mut origin) })?;
        Ok(Self {
            handle: NonNull::new(handle).ok_or(io::ErrorKind::InvalidData)?,
            origin: NonNull::new(origin).ok_or(io::ErrorKind::InvalidData)?,
            encoder: ptr::null_mut(),
            event: ptr::null_mut(),
            mouse: RefCell::default(),
            replies: Replies::default(),
            render: RefCell::default(),
        })
    }

    pub(super) fn feed(&mut self, bytes: &[u8]) -> io::Result<()> {
        self.render.get_mut().current = false;
        self.mouse.get_mut().mode = None;
        // SAFETY: the byte slice and exclusive outbox borrow outlive this call.
        check(unsafe {
            gentrix_vt_feed(
                self.handle.as_ptr(),
                self.replies.context(),
                bytes.as_ptr(),
                bytes.len(),
            )
        })?;
        self.replies.status()
    }

    pub(super) fn resize(
        &mut self,
        cols: u16,
        rows: u16,
        (width, height): (u16, u16),
    ) -> io::Result<()> {
        self.render.get_mut().current = false;
        self.mouse.get_mut().mode = None;
        self.replies.prompt = Prompt::Absent;
        self.replies.command = Command::None;
        let measured = width != 0 && height != 0;
        let (width, height) = super::image_units((width, height));
        self.replies.virtual_resize = (!measured).then_some((cols, rows));
        // SAFETY: same synchronous outbox borrow as feed.
        let result = unsafe {
            gentrix_vt_resize(
                self.handle.as_ptr(),
                self.replies.context(),
                cols,
                rows,
                width,
                height,
                measured,
            )
        };
        self.replies.virtual_resize = None;
        check(result)?;
        self.replies.status()
    }

    pub(super) fn key(
        &mut self,
        code: u16,
        action: u8,
        mods: u8,
        text: &str,
        out: &mut [u8],
    ) -> io::Result<(usize, bool)> {
        let mut written = 0;
        let mut release = false;
        // SAFETY: the encoder and event belong to this terminal. The bridge
        // clears its borrowed text before returning; out is exclusively held.
        check(unsafe {
            gentrix_vt_key(
                self.handle.as_ptr(),
                &mut self.encoder,
                &mut self.event,
                code,
                action,
                mods,
                text.as_ptr(),
                text.len(),
                out.as_mut_ptr(),
                out.len(),
                &mut written,
                &mut release,
            )
        })?;
        Ok((written, release))
    }

    pub(super) fn mouse_mode(&self) -> io::Result<super::MouseMode> {
        let MouseEncoder {
            encoder,
            event,
            mode,
        } = &mut *self.mouse.borrow_mut();
        if let Some(current) = *mode {
            return Ok(current);
        }
        let mut current = super::MouseMode::default();
        // SAFETY: the local probes exclusively borrow both reusable handles
        // and write distinct output fields. They never feed the terminal.
        check(unsafe {
            gentrix_vt_mouse_mode(
                self.handle.as_ptr(),
                encoder,
                event,
                &mut current.tracking,
                &mut current.format,
                &mut current.alternate,
            )
        })?;
        *mode = Some(current);
        Ok(current)
    }

    pub(super) fn mouse(
        &mut self,
        event: super::Mouse,
        (width, height): (u16, u16),
        out: &mut [u8],
    ) -> io::Result<usize> {
        let mouse = self.mouse.get_mut();
        let mut written = 0;
        // SAFETY: both handles belong to this terminal. The bridge copies
        // the event fields and writes only into the borrowed output slice.
        check(unsafe {
            gentrix_vt_mouse(
                self.handle.as_ptr(),
                &mut mouse.encoder,
                &mut mouse.event,
                event.action,
                event.button,
                event.mods,
                event.col,
                event.row,
                event.x,
                event.y,
                width,
                height,
                out.as_mut_ptr(),
                out.len(),
                &mut written,
            )
        })?;
        Ok(written)
    }

    pub(super) fn bells(&self) -> u64 {
        self.replies.bells
    }

    pub(super) fn inherit_lifetime(&mut self, previous: &Self) {
        self.replies.bells = previous.bells();
        self.replies
            .reports
            .inherit_lifetime(&previous.replies.reports);
    }

    pub(super) fn end_reports(&mut self) {
        self.replies.reports.end();
    }

    pub(super) fn report_prompts(&self) -> u64 {
        self.replies.reports.prompts
    }

    pub(super) fn has_transient_reports(&self) -> bool {
        self.replies.reports.has_transients()
    }

    pub(super) fn release_foreground_reports(&mut self) {
        self.replies
            .reports
            .release(gentrix_protocol::ReportChange::Foreground);
    }

    pub(super) fn report_evidence(&self) -> gentrix_protocol::RootEvidence {
        self.replies.reports.evidence()
    }

    pub(super) fn report_timeline(&self) -> (Vec<gentrix_protocol::ReportStep>, bool) {
        self.replies.reports.timeline()
    }

    pub(super) fn blocked_reports(&self) -> (usize, Option<u64>, bool) {
        self.replies.reports.blocked()
    }

    pub(super) fn reports(&self) -> (Vec<gentrix_protocol::ProgramReport>, bool) {
        self.replies.reports.snapshot()
    }

    pub(super) fn take_replies(&mut self) -> Vec<u8> {
        self.replies.error = None;
        mem::take(&mut self.replies.bytes)
    }

    pub(super) fn marked(&self, output: bool) -> io::Result<(Point, Point)> {
        let Command::Finished(begin, middle, end) = &self.replies.command else {
            return Err(io::ErrorKind::NotFound.into());
        };
        let (from, to) = if output {
            (middle, end)
        } else {
            (begin, middle)
        };
        Ok((from.point()?, to.point()?))
    }

    pub(super) fn forget_command(&mut self) {
        self.replies.command = Command::None;
    }

    pub(super) fn prompt_start(&self, cursor: Cursor) -> io::Result<u16> {
        let Prompt::Editing { start, input } = &self.replies.prompt else {
            return Err(io::ErrorKind::Unsupported.into());
        };
        // Resolve both anchors at this cut. A long draft can push either
        // endpoint up into scrollback between two parser callbacks.
        let history = self.history_len()? as u32;
        let active = |pin: &Pin| {
            let (row, x) = pin.point().ok()?;
            Some((u16::try_from(row.checked_sub(history)?).ok()?, x))
        };
        let (Some((start, 0)), Some((y, x))) = (active(start), active(input)) else {
            return Err(io::ErrorKind::Unsupported.into());
        };
        if (start, 0) >= (y, x) || (y, x) > (cursor.y, cursor.x) {
            return Err(io::ErrorKind::Unsupported.into());
        }
        // SAFETY: read-only row queries on the live parser.
        check(unsafe { gentrix_vt_prompt_boundary(self.handle.as_ptr(), start, cursor.y, y, x) })?;
        Ok(start)
    }

    pub(super) fn continuation(&self, y: u16) -> io::Result<bool> {
        let mut continuation = false;
        // SAFETY: Live handle, writable result and no grid borrow escapes.
        check(unsafe { gentrix_vt_continuation(self.handle.as_ptr(), y, &mut continuation) })?;
        Ok(continuation)
    }

    pub(super) fn size(&self) -> io::Result<(u16, u16)> {
        let (mut cols, mut rows) = (0, 0);
        // SAFETY: live handle with two distinct, writable u16s.
        check(unsafe { gentrix_vt_size(self.handle.as_ptr(), &mut cols, &mut rows) })?;
        Ok((cols, rows))
    }

    pub(super) fn link(&self, x: u16, y: u32, buf: &mut [u8]) -> io::Result<usize> {
        let mut len = 0;
        // SAFETY: buf is writable through capacity, and the bridge releases
        // its grid borrow before returning. No page pointer crosses the FFI.
        let result = unsafe {
            gentrix_vt_link(
                self.handle.as_ptr(),
                x,
                y,
                buf.as_mut_ptr(),
                buf.len(),
                &mut len,
            )
        };
        if result == -3 {
            return Err(io::ErrorKind::FileTooLarge.into());
        }
        check(result)?;
        if len == 0 {
            return Err(io::ErrorKind::NotFound.into());
        }
        Ok(len)
    }

    pub(super) fn history_len(&self) -> io::Result<usize> {
        let mut rows = 0;
        // SAFETY: live terminal and writable size_t.
        check(unsafe { gentrix_vt_history_len(self.handle.as_ptr(), &mut rows) })?;
        Ok(rows)
    }

    pub(super) fn history_lost(&self) -> bool {
        // SAFETY: the tracked handle stays valid even if its cell is gone.
        unsafe { !ghostty_tracked_grid_ref_has_value(self.origin.as_ptr()) }
    }

    pub(super) fn title(&self) -> Option<&str> {
        let (mut bytes, mut len) = (ptr::null(), 0);
        // SAFETY: Ghostty lends its title until the next terminal mutation.
        // No reference can outlive this immutable borrow.
        check(unsafe { gentrix_vt_title(self.handle.as_ptr(), &mut bytes, &mut len) }).ok()?;
        if len == 0 || len > 256 {
            return None;
        }
        // SAFETY: the nonempty borrowed string spans exactly len bytes.
        std::str::from_utf8(unsafe { slice::from_raw_parts(bytes, len) }).ok()
    }

    pub(super) fn ground(&self) -> io::Result<bool> {
        let mut ground = false;
        // SAFETY: live terminal and an exclusively borrowed bool.
        check(unsafe { gentrix_vt_ground(self.handle.as_ptr(), &mut ground) })?;
        Ok(ground)
    }

    pub(super) fn synchronized(&self) -> io::Result<bool> {
        let mut held = false;
        // SAFETY: live terminal and writable bool.
        check(unsafe { gentrix_vt_synchronized(self.handle.as_ptr(), &mut held) })?;
        Ok(held)
    }

    fn render(&self) -> io::Result<RefMut<'_, Render>> {
        let mut render = self.render.borrow_mut();
        if !render.current {
            // SAFETY: one live terminal and an exclusive borrow of its render
            // cache. Row iterators are reset before the next cell read.
            unsafe {
                if render.state.is_null() {
                    check(ghostty_render_state_new(ptr::null(), &mut render.state))?;
                }
                check(ghostty_render_state_update(
                    render.state,
                    self.handle.as_ptr(),
                ))?;
            }
            render.next = 0;
            render.current = true;
        }
        Ok(render)
    }

    // Never expose a cell iterator between an update and its next binding.
    pub(super) fn render_row(&self, y: u16) -> io::Result<(RefMut<'_, Render>, bool)> {
        let mut render = self.render()?;
        let wrapped = render.row(y)?;
        Ok((render, wrapped))
    }

    pub(super) fn images(
        &self,
        cell: (u16, u16),
        limit: usize,
    ) -> io::Result<Vec<super::Image<'_>>> {
        let mut render = self.render()?;
        let mut entries = Vec::new();
        // SAFETY: the iterator is bound to the current, exclusively borrowed
        // render state. No update or terminal mutation can happen in this loop.
        check(unsafe { gentrix_vt_images(render.state, &mut render.images) })?;
        // SAFETY: re-bound above, owned until the render state is dropped.
        while unsafe { ghostty_render_state_image_iterator_next(render.images) } {
            if entries.len() >= limit {
                return Err(io::ErrorKind::FileTooLarge.into());
            }
            let mut raw = mem::MaybeUninit::uninit();
            // SAFETY: the bridge initializes every field on success, checking
            // that the stored image generation matches this placement.
            let r = unsafe {
                check(gentrix_vt_image(
                    self.handle.as_ptr(),
                    render.images,
                    raw.as_mut_ptr(),
                ))?;
                raw.assume_init()
            };
            if r.pixels.is_null()
                || r.len == 0
                || r.len > 4 * 1024 * 1024
                || r.width
                    .checked_mul(r.height)
                    .and_then(|n| n.checked_mul(r.channels))
                    != Some(r.len as u32)
            {
                return Err(io::ErrorKind::InvalidData.into());
            }
            let origin = |index: i32, units: u16, offset: u32| {
                i32::try_from(i64::from(index) * i64::from(units) + i64::from(offset))
                    .map_err(|_| io::ErrorKind::InvalidData)
            };
            entries.push(super::Image {
                // SAFETY: the active screen owns this contiguous buffer until
                // mutation. The returned borrow prevents mutation or Drop.
                pixels: unsafe { slice::from_raw_parts(r.pixels, r.len) },
                generation: r.generation,
                width: r.width,
                height: r.height,
                channels: r.channels as u8,
                x: origin(r.col, cell.0, r.dx)?,
                y: origin(r.row, cell.1, r.dy)?,
                w: r.w,
                h: r.h,
                sx: r.sx,
                sy: r.sy,
                sw: r.sw,
                sh: r.sh,
                layer: r.layer as u8,
                z: r.z,
            });
        }
        entries.sort_by_key(|p| (p.layer, p.z));
        Ok(entries)
    }

    pub(super) fn input_modes(&self) -> io::Result<gentrix_protocol::InputModes> {
        let (mut application_cursor, mut bracketed_paste, mut alternate, mut kitty_flags) =
            (false, false, false, 0);
        // SAFETY: the terminal owns its parser; the four outputs are distinct
        // local bools and a uint8_t, valid until the call returns.
        check(unsafe {
            gentrix_vt_input_modes(
                self.handle.as_ptr(),
                &mut application_cursor,
                &mut bracketed_paste,
                &mut alternate,
                &mut kitty_flags,
            )
        })?;
        Ok(gentrix_protocol::InputModes {
            application_cursor,
            bracketed_paste,
            alternate,
            kitty_flags,
        })
    }

    pub(super) fn modes(&self) -> io::Result<Modes> {
        let render = self.render()?;
        let mut modes = Modes::default();
        // SAFETY: the render state and terminal reflect the same cut. All
        // outputs are distinct, writable fields with matching C types.
        check(unsafe {
            gentrix_vt_modes(
                self.handle.as_ptr(),
                render.state,
                &mut modes.application_cursor,
                &mut modes.bracketed_paste,
                &mut modes.alternate,
                &mut modes.cursor_shape,
            )
        })?;
        Ok(modes)
    }

    pub(super) fn cursor(&self) -> io::Result<Cursor> {
        let mut cursor = Cursor::default();
        // SAFETY: outputs borrow distinct fields of a local cursor.
        check(unsafe {
            gentrix_vt_cursor(
                self.handle.as_ptr(),
                &mut cursor.x,
                &mut cursor.y,
                &mut cursor.visible,
                &mut cursor.pending_wrap,
            )
        })?;
        Ok(cursor)
    }

    pub(super) fn cell<'a>(
        &self,
        x: u16,
        line: Line,
        wrapped: &mut bool,
        scratch: &'a mut Cluster,
        paint: Option<&mut GridPaint>,
    ) -> io::Result<(u8, &'a [u32])> {
        let (y, source, first) = match line {
            Line::Active(y) => (u32::from(y), 0, 0),
            Line::History(y) => (y, 1, 0),
            Line::Marked { row, start, output } => (row, 2 + u8::from(output), start),
        };
        let mut width = 0;
        let paint = paint.map_or(ptr::null_mut(), ptr::from_mut);
        let scalars = scratch.read(|buf, count| {
            // SAFETY: all outputs are separate writable values, capacity is in
            // scalars, and the native grid reference never escapes the call.
            unsafe {
                gentrix_vt_cell(
                    self.handle.as_ptr(),
                    x,
                    y,
                    source,
                    if x == first { wrapped } else { ptr::null_mut() },
                    &mut width,
                    buf.as_mut_ptr(),
                    buf.len(),
                    count,
                    paint,
                )
            }
        })?;
        Ok((width, scalars))
    }
}

impl Drop for Terminal {
    fn drop(&mut self) {
        // SAFETY: sole owner, no outstanding references or callbacks.
        unsafe {
            let mouse = self.mouse.get_mut();
            ghostty_mouse_event_free(mouse.event);
            ghostty_mouse_encoder_free(mouse.encoder);
            ghostty_key_event_free(self.event);
            ghostty_key_encoder_free(self.encoder);
            ghostty_tracked_grid_ref_free(self.origin.as_ptr());
            ghostty_terminal_free(self.handle.as_ptr());
        }
    }
}

// Stock 1.1.0 adds hard breaks and drops 60 spaces here. Exercise the public
// formatter separately from the physical rows used for projection.
#[test]
fn unwrapped_copy_keeps_the_entire_gap() -> io::Result<()> {
    unsafe extern "C" {
        fn ghostty_formatter_terminal_new(
            allocator: *const c_void,
            out: *mut Handle,
            vt: Handle,
        ) -> c_int;
        fn ghostty_formatter_set(fmt: Handle, option: c_int, value: *const c_void) -> c_int;
        fn ghostty_formatter_format_buf(
            fmt: Handle,
            buf: *mut u8,
            capacity: usize,
            written: *mut usize,
        ) -> c_int;
        fn ghostty_formatter_free(fmt: Handle);
    }
    const UNWRAP: c_int = 2; // GHOSTTY_FORMATTER_OPT_UNWRAP

    let mut vt = Terminal::new(120, 18)?;
    vt.feed(b"gap\x1b[85G")?;
    vt.resize(20, 18, (0, 0))?;
    vt.feed(b"!")?;
    let mut fmt = ptr::null_mut();
    let mut buf = [0; 128];
    let mut written = 0;
    // SAFETY: formatter borrows vt for this block. Output storage is valid
    // throughout, and the formatter is released on either format outcome.
    unsafe {
        check(ghostty_formatter_terminal_new(
            ptr::null(),
            &mut fmt,
            vt.handle.as_ptr(),
        ))?;
        let result = check(ghostty_formatter_set(
            fmt,
            UNWRAP,
            ptr::from_ref(&true).cast(),
        ))
        .and_then(|()| {
            check(ghostty_formatter_format_buf(
                fmt,
                buf.as_mut_ptr(),
                buf.len(),
                &mut written,
            ))
        });
        ghostty_formatter_free(fmt);
        result?;
    }
    assert_eq!(
        &buf[..written],
        format!("gap{}!", " ".repeat(81)).as_bytes()
    );
    Ok(())
}
