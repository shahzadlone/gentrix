#pragma once
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { GX_ABI = 19, GX_VIEW = 1, GX_WRITER = 2, GX_FINISHED = 3, GX_ERROR = 4, GX_RELEASED = 5, GX_IDLE = 6,
       GX_SELECTED = 7, GX_TEMP_VIEW = 8, GX_TEMP_WRITER = 9, GX_COLD_VIEW = 10, GX_COLD_IDLE = 11,
       GX_BOUND_VIEW = 13, GX_BOUND_WRITER = 14, GX_BOUND_IDLE = 15 };
enum { GX_CLEAR = 1, GX_PURGE = 2, GX_RESET = 3, GX_CLEAR_ABOVE = 4 };
const char *gx_desktop_version(void); // borrowed for the process lifetime
typedef struct GxView GxView;
// Borrowed UTF-8 data is valid until the next take or close on this handle.
// frame changes only on display updates; reason may change independently.
typedef struct {
    uint32_t start, len, fg, bg;
    uint16_t flags;
} GxPaint;
typedef struct {
    uint16_t column;
    uint8_t width;
    uint32_t units;
} GxSpan;
typedef struct {
    const uint8_t *text;
    size_t len;
    const GxPaint *runs;
    size_t count;
    const GxSpan *spans; // null only on a legacy unmapped row
    size_t span_count;
    uint64_t changed;
    bool wrapped;
} GxRow;
// Borrowed contiguous RGB or unpremultiplied RGBA. Sorted by layer and z.
// x/y/w/h are in terminal pixels. sx/sy/sw/sh are the source crop.
typedef struct {
    const uint8_t *pixels;
    uint32_t width, height, channels;
    int32_t x, y;
    uint32_t w, h, sx, sy, sw, sh;
    uint8_t layer;
} GxImage;
typedef struct {
    const GxRow *rows;
    size_t count;
    const uint8_t *reason;
    size_t reason_len;
    const uint8_t *title;
    size_t title_len;
    uint64_t frame;
    uint32_t state;
    int32_t cursor_utf16, cursor_y; // cluster start in physical row, row number; zero-based, -1 means hidden
    uint16_t cursor_column; // physical cell, including the trailing half of a wide cluster
    uint16_t cols; // actual PTY columns, independent of the widget width
    uint8_t cursor_shape;
    bool bracketed_paste, alternate;
    uint64_t mouse_epoch;
    uint8_t mouse_tracking; // 0 off, 1 X10, 2 normal, 3 drag, 4 all motion
    bool mouse_pixels;
    uint8_t maintenance; // one-shot: 1 applied, 2 stale, 3 busy, 4 unsupported, 5 refused
    bool canonical_echo;
    const GxImage *images;
    size_t image_count;
    uint64_t image_revision; // per handle, stable on reuse even across skipped presentations
    uint16_t cell_width, cell_height;
    bool images_omitted;
} GxFrame;

// Owned one-shot socket: one byte invalidates the displayed layout. EOF means
// subscription lost. Close after reading or to cancel without blocking the UI.
int gx_watch_layout(const uint8_t *keeper, size_t len, uint64_t revision, size_t unavailable);

// Pass the displayed parked Tab JSON. Returns an owned nonblocking socket or -1.
// Read one JSON line (operation, members); to confirm within 60s write exactly
// the operation ID plus LF and shutdown(SHUT_WR). Close to cancel instead.
// Read a final line (operation, changed). Either stage can return {refused}.
// Lines are at most 1 MiB. EOF without a receipt after confirmation is unknown.
int gx_review_end(const uint8_t *tab, size_t len);
// [Tab, PaneId] selects one job. Removal never asks for a signal.
int gx_review_pane(const uint8_t *data, size_t len, bool remove);
// EmergencyTarget. A single-use review ID, not a durable operation ID.
int gx_review_emergency(const uint8_t *data, size_t len);

// Called on one client thread. Only GX_WRITER and GX_TEMP_WRITER request
// initial input. GX_IDLE waits for an explicit request. Address is a pane
// ID, except for JSON tuples (at most 1024 bytes): GX_SELECTED observes
// [task, target, space, tab, tabRevision]; GX_TEMP_* pins [operation, target].
// GX_BOUND_* and GX_COLD_* pin a full Target object before the first frame.
// Only GX_COLD_* starts without a reader or fd and may later suspend.
GxView *gx_open(uint32_t abi, size_t frame_size, const uint8_t *address, size_t len, uint32_t access);
int gx_notify_fd(const GxView *view); // borrowed fd, wake via QSocketNotifier
// Zero reveals a view immediately. Never throttles input, grants, geometry or the keeper.
void gx_projection_interval(const GxView *view, uint32_t milliseconds);
// Exact target JSON of the last delivered screen, not a lookup by pane ID.
bool gx_matches_target(const GxView *view, const uint8_t *data, size_t len);
// On-demand local target, received and full frames, writer and input readiness. No IPC.
size_t gx_control_scope(const GxView *view, uint8_t out[1024]);
// Disable the notifier first. On success the fd is invalid but the last
// borrowed screen stays valid. On refusal re-enable the same notifier.
bool gx_suspend(GxView *view);
// Wake a suspended reader or retry GX_ERROR with a pinned target. Disable
// the old notifier first. Returns a borrowed fd or -1. No input request.
int gx_reconnect(GxView *view);
// Explicit independent size request. Owned socket or -1. Wait for a granted
// line, then send two big-endian uint16_t (cols, rows) or zeros to detach.
// One outstanding request. JSON receipts (granted/applied/released/refused)
// end in LF, at most 1024 bytes. EOF without a receipt is not confirmation.
int gx_size_control(const GxView *view);
// Owned read-only socket for the held frame. Read to EOF: JSON HistoryRow[]
// plus '+' (complete) or '~' (lost earlier rows), at most 8 MiB. "changed"
// means the frame expired. Other incomplete results cannot extend the screen.
enum { GX_HISTORY = 0, GX_COMMAND = 1, GX_OUTPUT = 2 };
int gx_history(const GxView *view, uint64_t frame, uint8_t scope);
bool gx_supports_marked(const GxView *view);
// On-demand only. Owned socket returns a single-element JSON string array
// plus '+' or a refusal (changed/missing/unsupported). Never an open request.
bool gx_supports_link(const GxView *view);
int gx_link(const GxView *view, uint64_t frame, int32_t row, uint16_t column);
bool gx_take(GxView *view, GxFrame *out); // nonblocking, consumes the latest state
bool gx_send(GxView *view, const uint8_t *data, size_t len); // accepted for delivery, not a receipt
// action (1 press, 2 repeat, 3 release), Shift/Alt/Ctrl mask, big-endian
// unshifted ASCII or Kitty functional number, then at most 64 UTF-8 bytes.
bool gx_key(GxView *view, const uint8_t *data, size_t len);
// Epoch:u64be, action/button/modifiers, col/row:u16be, x/y in 1/256ths.
bool gx_mouse(GxView *view, const uint8_t *data, size_t len);
bool gx_paste(GxView *view, const uint8_t *data, size_t len, bool bracketed);
bool gx_supports_maintenance(const GxView *view);
bool gx_supports_prompt_clear(const GxView *view);
// Accepted only with an idle writer. Wait for maintenance or loss of writer;
// observing a newer screen alone does not prove that the change applied.
bool gx_maintain(GxView *view, uint64_t frame, uint8_t action);
// Accepted drain fences input immediately. Only GX_RELEASED confirms all writes
// and detach. Screen updates may still report GX_WRITER while draining.
bool gx_drain(GxView *view);
// From GX_RELEASED or GX_IDLE. While pending, the mode persists with no reason.
// GX_WRITER confirms a fresh grant; the prior mode with a reason allows retry.
bool gx_resume(GxView *view);
void gx_close(GxView *view); // disable notifier first; closes the view, never the job
#ifdef __cplusplus
}
#endif
