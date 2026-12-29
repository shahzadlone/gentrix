#include <ghostty/vt.h>
#include <string.h>

_Static_assert(GHOSTTY_VT_VERSION_MAJOR == 1 && GHOSTTY_VT_VERSION_MINOR == 1 &&
               GHOSTTY_VT_VERSION_PATCH == 0, "expected libghostty-vt 1.1.0 headers");
_Static_assert(sizeof(GhosttyResult) == sizeof(int) && sizeof(bool) == 1,
               "unexpected libghostty-vt ABI");

#define TRY(call) do { GhosttyResult r = (call); if (r != GHOSTTY_SUCCESS) return r; } while (0)

// A headless keeper knows the grid but not a client's font or pixel geometry.
static bool size_report(GhosttyTerminal vt, void *context, GhosttySizeReportSize *out) {
    (void)context;
    return !ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_COLS, &out->columns) &&
           !ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_ROWS, &out->rows);
}

static GhosttyResult configure(GhosttyTerminal vt, GhosttyTerminalWritePtyFn reply) {
    // Ghostty prunes whole pages. Neither target is an exact row cutoff.
    const size_t history_bytes = 8 * 1024 * 1024, history_rows = 10000;
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_SCROLLBACK_MAX_BYTES, &history_bytes));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_SCROLLBACK_MAX_LINES, &history_rows));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_SIZE, (const void *)size_report));
    return ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_WRITE_PTY, (const void *)reply);
}

int gentrix_vt_new(uint16_t cols, uint16_t rows, GhosttyTerminalWritePtyFn reply,
                   GhosttyTerminal *out, GhosttyTrackedGridRef *origin) {
    if (strcmp(ghostty_version(), GHOSTTY_VT_VERSION)) return GHOSTTY_UNSUPPORTED;
    GhosttyTerminal vt;
    TRY(ghostty_terminal_new(NULL, &vt, cols, rows));
    GhosttyResult result = configure(vt, reply);
    if (result == GHOSTTY_SUCCESS) {
        // Start before the first write: a single fragment can evict pages.
        GhosttyPoint first = { .tag = GHOSTTY_POINT_TAG_SCREEN };
        result = ghostty_terminal_grid_ref_track(vt, first, origin);
    }
    if (result == GHOSTTY_SUCCESS) *out = vt;
    else ghostty_terminal_free(vt);
    return result;
}

// Userdata is a synchronous borrow. Do not retain a pointer into a Rust owner
// between calls: it may move, and resize can also generate replies.
int gentrix_vt_feed(GhosttyTerminal vt, void *context, const uint8_t *bytes, size_t len) {
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, context));
    ghostty_terminal_vt_write(vt, bytes, len);
    return ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, NULL);
}

int gentrix_vt_resize(GhosttyTerminal vt, void *context, uint16_t cols, uint16_t rows) {
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, context));
    GhosttyResult result = ghostty_terminal_resize(vt, cols, rows, 0, 0);
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, NULL));
    return result;
}

int gentrix_vt_size(GhosttyTerminal vt, uint16_t *cols, uint16_t *rows) {
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_COLS, cols));
    return ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_ROWS, rows);
}

int gentrix_vt_history_len(GhosttyTerminal vt, size_t *rows) {
    return ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_SCROLLBACK_ROWS, rows);
}

int gentrix_vt_synchronized(GhosttyTerminal vt, bool *held) {
    GhosttyTerminalModeConfig mode = { .mode = GHOSTTY_MODE_SYNCHRONIZED_OUTPUT };
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_MODE, &mode));
    *held = mode.value;
    return GHOSTTY_SUCCESS;
}

int gentrix_vt_cursor(GhosttyTerminal vt, uint16_t *x, uint16_t *y, bool *visible, bool *pending_wrap) {
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_X, x));
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_Y, y));
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_VISIBLE, visible));
    return ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_PENDING_WRAP, pending_wrap);
}

// A grid ref borrows a mutable page; resolve all fields before returning.
int gentrix_vt_cell(GhosttyTerminal vt, uint16_t x, uint32_t y, bool history, bool *wrapped,
                    uint8_t *width, uint32_t *scalars, size_t capacity, size_t *count) {
    GhosttyPoint point = {
        .tag = history ? GHOSTTY_POINT_TAG_HISTORY : GHOSTTY_POINT_TAG_ACTIVE,
        .value.coordinate = {x, y},
    };
    GhosttyGridRef ref = {0};
    TRY(ghostty_terminal_grid_ref(vt, point, &ref));
    if (x == 0) {
        GhosttyRow row;
        TRY(ghostty_grid_ref_row(&ref, &row));
        TRY(ghostty_row_get(row, GHOSTTY_ROW_DATA_WRAP, wrapped));
    }
    GhosttyCell cell;
    GhosttyCellWide wide;
    TRY(ghostty_grid_ref_cell(&ref, &cell));
    TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_WIDE, &wide));
    if (wide == GHOSTTY_CELL_WIDE_SPACER_TAIL || wide == GHOSTTY_CELL_WIDE_SPACER_HEAD) {
        *width = 0;
        *count = 0;
        return GHOSTTY_SUCCESS;
    }
    *width = wide == GHOSTTY_CELL_WIDE_WIDE ? 2 : 1;
    return ghostty_grid_ref_graphemes(&ref, scalars, capacity, count);
}
