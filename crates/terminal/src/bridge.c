#include <ghostty/vt.h>
#include <string.h>

_Static_assert(GHOSTTY_VT_VERSION_MAJOR == 1 && GHOSTTY_VT_VERSION_MINOR == 1 &&
               GHOSTTY_VT_VERSION_PATCH == 0, "expected libghostty-vt 1.1.0 headers");
_Static_assert(sizeof(GhosttyResult) == sizeof(int) && sizeof(bool) == 1,
               "unexpected libghostty-vt ABI");

#define TRY(call) do { GhosttyResult r = (call); if (r != GHOSTTY_SUCCESS) return r; } while (0)

static bool size_report(GhosttyTerminal vt, void *context, GhosttySizeReportSize *out) {
    (void)context;
    uint32_t width, height;
    if (ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_COLS, &out->columns) ||
        ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_ROWS, &out->rows) ||
        ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_WIDTH_PX, &width) ||
        ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_HEIGHT_PX, &height) ||
        !out->columns || !out->rows) return false;
    out->cell_width = width / out->columns;
    out->cell_height = height / out->rows;
    return true;
}

// Graphics need non-zero cell units even in a headless terminal. Those
// internal units are not a physical size to report back to the program.
static bool unknown_pixels(GhosttyTerminal vt, void *context, GhosttySizeReportSize *out) {
    if (!size_report(vt, context, out)) return false;
    out->cell_width = out->cell_height = 0;
    return true;
}

// Transfer only owned grid anchors. Never retain or copy the OSC command
// string or exit description; neither is necessarily displayed text.
extern void gentrix_vt_marker(void *context, uint8_t phase, GhosttyTrackedGridRef pin);

extern void gentrix_vt_bell(GhosttyTerminal vt, void *context);
extern void gentrix_vt_prompt(void *context);
extern void gentrix_vt_report(void *context, uint8_t state, uint8_t kind, int8_t progress,
                              GhosttyString id, GhosttyString app, GhosttyString title, GhosttyString message);

static void program_status(GhosttyTerminal vt, void *context, const GhosttyTerminalProgramStatus *r) {
    (void)vt;
    gentrix_vt_report(context, r->state, r->kind, r->progress, r->id, r->app, r->title, r->message);
}

static void reset_prompt(GhosttyTerminal vt, void *context) {
    (void)vt;
    gentrix_vt_marker(context, 0, NULL);
}

static void semantic_prompt(GhosttyTerminal vt, void *context,
                            const GhosttyTerminalSemanticPrompt *event) {
    // Even a prompt away from column zero ends transient reports. Tracking
    // its grid boundary for command capture has stricter requirements.
    if (event->kind == GHOSTTY_SEMANTIC_PROMPT_PROMPT_START) gentrix_vt_prompt(context);
    uint16_t x, y;
    GhosttyTerminalScreen screen;
    if (!ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_ACTIVE_SCREEN, &screen) &&
        screen == GHOSTTY_TERMINAL_SCREEN_PRIMARY &&
        !ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_X, &x) &&
        !ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_Y, &y)) {
        if ((event->kind == GHOSTTY_SEMANTIC_PROMPT_PROMPT_START &&
             event->prompt_kind == GHOSTTY_SEMANTIC_PROMPT_PROMPT_PRIMARY && x == 0) ||
            event->kind == GHOSTTY_SEMANTIC_PROMPT_INPUT_START ||
            event->kind == GHOSTTY_SEMANTIC_PROMPT_OUTPUT_START ||
            event->kind == GHOSTTY_SEMANTIC_PROMPT_COMMAND_END) {
            GhosttyTrackedGridRef pin = NULL;
            GhosttyPoint point = {.tag = GHOSTTY_POINT_TAG_ACTIVE, .value.coordinate = {x, y}};
            bool wrap;
            // A pending wrap names the last cell, not the next insertion
            // point. Refuse ambiguous endpoints rather than dropping a glyph.
            if (!ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_PENDING_WRAP, &wrap) && !wrap &&
                !ghostty_terminal_grid_ref_track(vt, point, &pin)) {
                gentrix_vt_marker(context, event->kind, pin);
                return;
            }
        }
    }
    reset_prompt(vt, context);
}

static GhosttyResult configure(GhosttyTerminal vt, GhosttyTerminalWritePtyFn reply) {
    // Ghostty prunes whole pages. Neither target is an exact row cutoff.
    const size_t history_bytes = 8 * 1024 * 1024, history_rows = 10000;
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_SCROLLBACK_MAX_BYTES, &history_bytes));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_SCROLLBACK_MAX_LINES, &history_rows));
    const uint64_t image_limit = 4 * 1024 * 1024;
    const size_t apc_limit = 128 * 1024;
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_KITTY_IMAGE_STORAGE_LIMIT, &image_limit));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_APC_MAX_BYTES_KITTY, &apc_limit));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_KITTY_IMAGE_MEDIUM_FILE, NULL));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_KITTY_IMAGE_MEDIUM_TEMP_FILE, NULL));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_KITTY_IMAGE_MEDIUM_SHARED_MEM, NULL));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_BELL, (const void *)gentrix_vt_bell));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_SEMANTIC_PROMPT, (const void *)semantic_prompt));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_PROGRAM_STATUS, (const void *)program_status));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_RESET, (const void *)reset_prompt));
    return ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_WRITE_PTY, (const void *)reply);
}

int gentrix_vt_init(GhosttySysDecodePngFn decode) {
    if (strcmp(ghostty_version(), GHOSTTY_VT_VERSION)) return GHOSTTY_UNSUPPORTED;
    return ghostty_sys_set(GHOSTTY_SYS_OPT_DECODE_PNG, (const void *)decode);
}

int gentrix_vt_new(uint16_t cols, uint16_t rows, GhosttyTerminalWritePtyFn reply,
                   GhosttyTerminal *out, GhosttyTrackedGridRef *origin) {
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

int gentrix_vt_resize(GhosttyTerminal vt, void *context, uint16_t cols, uint16_t rows,
                      uint16_t width, uint16_t height, bool measured) {
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_SIZE, (const void *)(measured ? size_report : unknown_pixels)));
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, context));
    GhosttyResult result = ghostty_terminal_resize(vt, cols, rows, width, height);
    TRY(ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, NULL));
    return result;
}

int gentrix_vt_size(GhosttyTerminal vt, uint16_t *cols, uint16_t *rows) {
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_COLS, cols));
    return ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_ROWS, rows);
}

int gentrix_vt_pin_point(GhosttyTrackedGridRef pin, uint32_t *row, uint16_t *col) {
    GhosttyPointCoordinate point;
    TRY(ghostty_tracked_grid_ref_point(pin, GHOSTTY_POINT_TAG_SCREEN, &point));
    *row = point.y;
    *col = point.x;
    return GHOSTTY_SUCCESS;
}

int gentrix_vt_history_len(GhosttyTerminal vt, size_t *rows) {
    return ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_SCROLLBACK_ROWS, rows);
}

static GhosttyResult get_mode(GhosttyTerminal vt, GhosttyMode key, bool *value) {
    GhosttyTerminalModeConfig mode = { .mode = key };
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_MODE, &mode));
    *value = mode.value;
    return GHOSTTY_SUCCESS;
}

// Validate the whole prompt boundary on the current screen. A row mark
// alone can survive OSC 133 C, even after a command has started.
int gentrix_vt_prompt_boundary(GhosttyTerminal vt, uint16_t start, uint16_t cursor,
                               uint16_t input_y, uint16_t input_x) {
    bool origin, mouse, prompt;
    TRY(get_mode(vt, GHOSTTY_MODE_ORIGIN, &origin));
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_MOUSE_TRACKING, &mouse));
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_AT_PROMPT, &prompt));
    if (!prompt || mouse || origin || !start || start > cursor) return GHOSTTY_UNSUPPORTED;
    uint16_t cols;
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_COLS, &cols));
    bool has_text = false;
    for (uint16_t y = start; y <= cursor; ++y) {
        GhosttyPoint point = {.tag = GHOSTTY_POINT_TAG_ACTIVE, .value.coordinate = {0, y}};
        GhosttyGridRef ref = {0};
        GhosttyRow row;
        GhosttyRowSemanticPrompt kind;
        TRY(ghostty_terminal_grid_ref(vt, point, &ref));
        TRY(ghostty_grid_ref_row(&ref, &row));
        TRY(ghostty_row_get(row, GHOSTTY_ROW_DATA_SEMANTIC_PROMPT, &kind));
        if (y == start) {
            bool continuation;
            TRY(ghostty_row_get(row, GHOSTTY_ROW_DATA_WRAP_CONTINUATION, &continuation));
            if (continuation || kind != GHOSTTY_ROW_SEMANTIC_PROMPT) return GHOSTTY_UNSUPPORTED;
        } else if (kind != GHOSTTY_ROW_SEMANTIC_PROMPT_CONTINUATION) {
            return GHOSTTY_UNSUPPORTED;
        }
        // Erasing or overwriting a prompt need not remove its row marker.
        // Ignore empty columns, but every surviving glyph in A..B must
        // still belong to that prompt, not to the program or the draft.
        if (y > input_y) continue;
        const uint16_t end = y == input_y ? input_x : cols;
        for (uint16_t x = 0; x < end; ++x) {
            point.value.coordinate.x = x;
            GhosttyCell cell;
            uint32_t cp;
            TRY(ghostty_terminal_grid_ref(vt, point, &ref));
            TRY(ghostty_grid_ref_cell(&ref, &cell));
            TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_CODEPOINT, &cp));
            if (!cp) continue;
            GhosttyCellSemanticContent role;
            TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_SEMANTIC_CONTENT, &role));
            if (role != GHOSTTY_CELL_SEMANTIC_PROMPT) return GHOSTTY_UNSUPPORTED;
            has_text = true;
        }
    }
    return has_text ? GHOSTTY_SUCCESS : GHOSTTY_UNSUPPORTED;
}

int gentrix_vt_title(GhosttyTerminal vt, const uint8_t **bytes, size_t *len) {
    GhosttyString title;
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_TITLE, &title));
    *bytes = title.ptr;
    *len = title.len;
    return GHOSTTY_SUCCESS;
}

int gentrix_vt_ground(GhosttyTerminal vt, bool *ground) {
    return ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_VT_GROUND, ground);
}

int gentrix_vt_synchronized(GhosttyTerminal vt, bool *held) {
    return get_mode(vt, GHOSTTY_MODE_SYNCHRONIZED_OUTPUT, held);
}

int gentrix_vt_input_modes(GhosttyTerminal vt, bool *application_cursor, bool *bracketed_paste,
                           bool *alternate, GhosttyKittyKeyFlags *flags) {
    TRY(get_mode(vt, GHOSTTY_MODE_CURSOR_KEYS, application_cursor));
    TRY(get_mode(vt, GHOSTTY_MODE_BRACKETED_PASTE, bracketed_paste));
    GhosttyTerminalScreen screen;
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_ACTIVE_SCREEN, &screen));
    *alternate = screen == GHOSTTY_TERMINAL_SCREEN_ALTERNATE;
    if (flags) TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_KITTY_KEYBOARD_FLAGS, flags));
    return GHOSTTY_SUCCESS;
}

int gentrix_vt_modes(GhosttyTerminal vt, GhosttyRenderState state, bool *application_cursor,
                     bool *bracketed_paste, bool *alternate, uint8_t *cursor_shape) {
    TRY(gentrix_vt_input_modes(vt, application_cursor, bracketed_paste, alternate, NULL));
    // The terminal's cursor SGR is the pen style, not the DECSCUSR shape.
    GhosttyCursorStyle shape;
    TRY(ghostty_render_state_get(state, GHOSTTY_RENDER_STATE_DATA_CURSOR_VISUAL_STYLE, &shape));
    *cursor_shape = shape == GHOSTTY_CURSOR_STYLE_BAR ? 1 :
                    shape == GHOSTTY_CURSOR_STYLE_UNDERLINE ? 2 : 0;
    return GHOSTTY_SUCCESS;
}

int gentrix_vt_cursor(GhosttyTerminal vt, uint16_t *x, uint16_t *y, bool *visible, bool *pending_wrap) {
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_X, x));
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_Y, y));
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_VISIBLE, visible));
    return ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_CURSOR_PENDING_WRAP, pending_wrap);
}

static uint16_t style_flags(GhosttyStyle style) {
    return (style.flags & GHOSTTY_STYLE_FLAG_BOLD ? 1 : 0) |
           (style.flags & GHOSTTY_STYLE_FLAG_ITALIC ? 2 : 0) |
           (GHOSTTY_STYLE_UNDERLINE(style) ? 4 : 0) |
           (style.flags & GHOSTTY_STYLE_FLAG_STRIKETHROUGH ? 8 : 0) |
           (style.flags & GHOSTTY_STYLE_FLAG_FAINT ? 16 : 0) |
           (style.flags & GHOSTTY_STYLE_FLAG_INVERSE ? 32 : 0) |
           (style.flags & GHOSTTY_STYLE_FLAG_INVISIBLE ? 64 : 0);
}

static uint32_t pack_rgb(GhosttyColorRgb rgb) {
    return (uint32_t)rgb.r << 16 | (uint32_t)rgb.g << 8 | rgb.b;
}

// Shared by cells of one immutable read. Only indexed colors need a palette.
typedef struct {
    uint32_t fg, bg;
    uint16_t flags;
    bool ready;
    GhosttyColorRgb palette[256];
} GridPaint;

_Static_assert(sizeof(GhosttyColorRgb) == 3 && _Alignof(GhosttyColorRgb) == 1,
               "unexpected palette entry layout");

static GhosttyResult grid_color(GhosttyTerminal vt, GridPaint *paint,
                                GhosttyStyleColor color, uint32_t *out) {
    switch (color.tag) {
        case GHOSTTY_STYLE_COLOR_NONE:
            *out = UINT32_MAX;
            break;
        case GHOSTTY_STYLE_COLOR_RGB:
            *out = pack_rgb(color.value.rgb);
            break;
        case GHOSTTY_STYLE_COLOR_PALETTE:
            if (!paint->ready) {
                TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_COLOR_PALETTE, &paint->palette));
                paint->ready = true;
            }
            *out = pack_rgb(paint->palette[color.value.palette]);
            break;
        default:
            return GHOSTTY_INVALID_VALUE;
    }
    return GHOSTTY_SUCCESS;
}

static GhosttyResult grid_paint(GhosttyTerminal vt, const GhosttyGridRef *ref,
                                GhosttyCell cell, bool empty, GridPaint *paint) {
    GhosttyStyle style = {0};
    bool styled;
    TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_HAS_STYLING, &styled));
    if (styled) TRY(ghostty_grid_ref_style(ref, &style));
    // Match the render API's precedence: an erased cell can carry its
    // background directly, independently of its style ID.
    if (empty) {
        GhosttyCellContentTag tag;
        TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_CONTENT_TAG, &tag));
        if (tag == GHOSTTY_CELL_CONTENT_BG_COLOR_PALETTE) {
            style.bg_color.tag = GHOSTTY_STYLE_COLOR_PALETTE;
            TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_COLOR_PALETTE, &style.bg_color.value.palette));
        } else if (tag == GHOSTTY_CELL_CONTENT_BG_COLOR_RGB) {
            style.bg_color.tag = GHOSTTY_STYLE_COLOR_RGB;
            TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_COLOR_RGB, &style.bg_color.value.rgb));
        }
    }
    paint->flags = style_flags(style);
    TRY(grid_color(vt, paint, style.fg_color, &paint->fg));
    return grid_color(vt, paint, style.bg_color, &paint->bg);
}

// Resolve against the retained screen, including scrollback. Wide tails
// belong to the preceding glyph; a wrap spacer is not a displayed glyph.
int gentrix_vt_link(GhosttyTerminal vt, uint16_t x, uint32_t y, uint8_t *uri, size_t capacity, size_t *len) {
    GhosttyPoint point = {.tag = GHOSTTY_POINT_TAG_SCREEN, .value.coordinate = {x, y}};
    GhosttyGridRef ref = {0};
    GhosttyCell cell;
    GhosttyCellWide wide;
    TRY(ghostty_terminal_grid_ref(vt, point, &ref));
    TRY(ghostty_grid_ref_cell(&ref, &cell));
    TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_WIDE, &wide));
    if (wide == GHOSTTY_CELL_WIDE_SPACER_HEAD) return GHOSTTY_NO_VALUE;
    if (wide == GHOSTTY_CELL_WIDE_SPACER_TAIL) {
        if (!x) return GHOSTTY_NO_VALUE;
        point.value.coordinate.x--;
        TRY(ghostty_terminal_grid_ref(vt, point, &ref));
    }
    return ghostty_grid_ref_hyperlink_uri(&ref, uri, capacity, len);
}

// Includes a continuation whose first part is already in scrollback.
int gentrix_vt_continuation(GhosttyTerminal vt, uint16_t y, bool *continuation) {
    GhosttyPoint point = {.tag = GHOSTTY_POINT_TAG_ACTIVE, .value.coordinate = {0, y}};
    GhosttyGridRef ref = {0};
    GhosttyRow row;
    TRY(ghostty_terminal_grid_ref(vt, point, &ref));
    TRY(ghostty_grid_ref_row(&ref, &row));
    return ghostty_row_get(row, GHOSTTY_ROW_DATA_WRAP_CONTINUATION, continuation);
}

// A grid ref borrows a mutable page; resolve all fields before returning.
int gentrix_vt_cell(GhosttyTerminal vt, uint16_t x, uint32_t y, uint8_t source, bool *wrapped,
                    uint8_t *width, uint32_t *scalars, size_t capacity, size_t *count,
                    GridPaint *paint) {
    GhosttyPoint point = {
        .tag = source >= 2 ? GHOSTTY_POINT_TAG_SCREEN :
               source == 1 ? GHOSTTY_POINT_TAG_HISTORY : GHOSTTY_POINT_TAG_ACTIVE,
        .value.coordinate = {x, y},
    };
    GhosttyGridRef ref = {0};
    TRY(ghostty_terminal_grid_ref(vt, point, &ref));
    if (wrapped) {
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
    TRY(ghostty_grid_ref_graphemes(&ref, scalars, capacity, count));
    if (source >= 2 && *count) {
        GhosttyCellSemanticContent kind;
        TRY(ghostty_cell_get(cell, GHOSTTY_CELL_DATA_SEMANTIC_CONTENT, &kind));
        if (kind != (source == 2 ? GHOSTTY_CELL_SEMANTIC_INPUT : GHOSTTY_CELL_SEMANTIC_OUTPUT))
            return GHOSTTY_NO_VALUE;
    }
    return paint ? grid_paint(vt, &ref, cell, !*count, paint) : GHOSTTY_SUCCESS;
}

// Keep sequential viewport reads linear. Rebind both iterators after an
// update, on backward seeks or after an unsuccessful row lookup.
int gentrix_vt_render_row(GhosttyRenderState state, GhosttyRenderStateRowIterator *rows,
                          GhosttyRenderStateRowCells *cells, uint16_t *next,
                          uint16_t y, bool *wrapped) {
    if (!*rows) TRY(ghostty_render_state_row_iterator_new(NULL, rows));
    if (!*cells) TRY(ghostty_render_state_row_cells_new(NULL, cells));
    uint16_t start = *next;
    *next = 0;
    if (!start || y < start) {
        TRY(ghostty_render_state_get(state, GHOSTTY_RENDER_STATE_DATA_ROW_ITERATOR, rows));
        start = 0;
    }
    for (uint16_t i = start; i <= y; ++i) {
        if (!ghostty_render_state_row_iterator_next(*rows)) return GHOSTTY_INVALID_VALUE;
    }
    GhosttyRow row;
    TRY(ghostty_render_state_row_get(*rows, GHOSTTY_RENDER_STATE_ROW_DATA_RAW, &row));
    TRY(ghostty_row_get(row, GHOSTTY_ROW_DATA_WRAP, wrapped));
    TRY(ghostty_render_state_row_get(*rows, GHOSTTY_RENDER_STATE_ROW_DATA_CELLS, cells));
    *next = y + 1;
    return GHOSTTY_SUCCESS;
}

static GhosttyResult render_color(GhosttyRenderStateRowCells cells,
                                  GhosttyRenderStateRowCellsData key, uint32_t *color) {
    GhosttyColorRgb rgb;
    GhosttyResult result = ghostty_render_state_row_cells_get(cells, key, &rgb);
    if (result == GHOSTTY_NO_VALUE) return GHOSTTY_SUCCESS;
    if (result != GHOSTTY_SUCCESS) return result;
    *color = pack_rgb(rgb);
    return GHOSTTY_SUCCESS;
}

int gentrix_vt_render_cell(GhosttyRenderStateRowCells cells, uint16_t x, uint8_t *width,
                           uint32_t *scalars, size_t capacity, size_t *count,
                           uint32_t *fg, uint32_t *bg, uint16_t *flags) {
    TRY(ghostty_render_state_row_cells_select(cells, x));
    GhosttyCell raw;
    GhosttyCellWide wide;
    TRY(ghostty_render_state_row_cells_get(cells, GHOSTTY_RENDER_STATE_ROW_CELLS_DATA_RAW, &raw));
    TRY(ghostty_cell_get(raw, GHOSTTY_CELL_DATA_WIDE, &wide));
    if (wide == GHOSTTY_CELL_WIDE_SPACER_TAIL || wide == GHOSTTY_CELL_WIDE_SPACER_HEAD) {
        *width = 0;
        *count = 0;
        return GHOSTTY_SUCCESS;
    }
    *width = wide == GHOSTTY_CELL_WIDE_WIDE ? 2 : 1;
    GhosttyCodepointBuffer buf = { .ptr = scalars, .cap = capacity };
    GhosttyResult result = ghostty_render_state_row_cells_get(
        cells, GHOSTTY_RENDER_STATE_ROW_CELLS_DATA_GRAPHEMES_BUF, &buf);
    *count = buf.len;
    if (result != GHOSTTY_SUCCESS) return result;

    bool styled;
    TRY(ghostty_cell_get(raw, GHOSTTY_CELL_DATA_HAS_STYLING, &styled));
    // Erased cells can store a background directly in the cell content,
    // without any SGR style. The render API resolves both against OSC 4.
    if (styled || !buf.len)
        TRY(render_color(cells, GHOSTTY_RENDER_STATE_ROW_CELLS_DATA_BG_COLOR, bg));
    if (!styled) return GHOSTTY_SUCCESS;
    TRY(render_color(cells, GHOSTTY_RENDER_STATE_ROW_CELLS_DATA_FG_COLOR, fg));
    GhosttyStyle style;
    TRY(ghostty_render_state_row_cells_get(cells, GHOSTTY_RENDER_STATE_ROW_CELLS_DATA_STYLE, &style));
    *flags = style_flags(style);
    return GHOSTTY_SUCCESS;
}
