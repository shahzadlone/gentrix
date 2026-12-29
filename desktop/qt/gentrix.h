#pragma once
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { GX_ABI = 2, GX_VIEW = 1, GX_WRITER = 2, GX_FINISHED = 3, GX_ERROR = 4, GX_RELEASED = 5 };
typedef struct GxView GxView;
// Borrowed UTF-8 data is valid until the next take or close on this handle.
// frame changes only on display updates; reason may change independently.
typedef struct {
    uint32_t start, len, fg, bg;
    uint16_t flags;
} GxPaint;
typedef struct {
    const uint8_t *text;
    size_t len;
    const GxPaint *runs;
    size_t count;
    uint64_t changed;
    bool wrapped;
} GxRow;
typedef struct {
    const GxRow *rows;
    size_t count;
    const uint8_t *reason;
    size_t reason_len;
    uint64_t frame;
    uint32_t state;
    int32_t cursor_x, cursor_y; // UTF-16 offset in physical row, row number; zero-based, -1 means hidden
    uint8_t cursor_shape;
    bool application_cursor, bracketed_paste, alternate;
} GxFrame;

// Called on one client thread. One handle per pane; no callbacks to the UI.
// open is asynchronous. Caller must keep this handle until close. Read mode
// never acquires the input or size grant. An unavailable writer stays read-only.
GxView *gx_open(uint32_t abi, size_t frame_size, const uint8_t *pane, size_t len, bool writer);
int gx_notify_fd(const GxView *view); // borrowed fd, wake via QSocketNotifier
bool gx_take(GxView *view, GxFrame *out); // nonblocking, consumes the latest state
bool gx_send(GxView *view, const uint8_t *data, size_t len); // accepted for delivery, not a receipt
bool gx_paste(GxView *view, const uint8_t *data, size_t len, bool bracketed);
// Accepted drain fences input immediately. Only GX_RELEASED confirms all writes
// and detach. Screen updates may still report GX_WRITER while draining.
bool gx_drain(GxView *view);
// Only from GX_RELEASED. While pending, screens stay released with no reason.
// GX_WRITER confirms a fresh grant; GX_RELEASED with a reason allows retry.
bool gx_resume(GxView *view);
void gx_close(GxView *view); // disable notifier first; closes the view, never the job
#ifdef __cplusplus
}
#endif
