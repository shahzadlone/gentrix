#include <ghostty/vt.h>

#define TRY(call) do { GhosttyResult r = (call); if (r != GHOSTTY_SUCCESS) return r; } while (0)

static GhosttyResult sync_mouse(GhosttyTerminal vt, GhosttyMouseEncoder *encoder,
                                GhosttyMouseEvent *event, const GhosttyMouseEncoderSize *size) {
    if (!*encoder) TRY(ghostty_mouse_encoder_new(NULL, encoder));
    if (!*event) TRY(ghostty_mouse_event_new(NULL, event));
    // Leave TRACK_LAST_CELL off: motion coalescing belongs to the UI.
    TRY(ghostty_mouse_encoder_set_from_terminal(*encoder, vt));
    return ghostty_mouse_encoder_set(*encoder, GHOSTTY_MOUSE_ENCODER_OPT_SIZE, size);
}

int gentrix_vt_mouse_mode(GhosttyTerminal vt, GhosttyMouseEncoder *encoder, GhosttyMouseEvent *event,
                          uint8_t *tracking, uint8_t *format, bool *alternate) {
    GhosttyTerminalScreen screen;
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_ACTIVE_SCREEN, &screen));
    *alternate = screen == GHOSTTY_TERMINAL_SCREEN_ALTERNATE;
    *tracking = GHOSTTY_MOUSE_TRACKING_NONE;
    *format = GHOSTTY_MOUSE_FORMAT_X10;
    bool enabled;
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_MOUSE_TRACKING, &enabled));
    if (!enabled) return GHOSTTY_SUCCESS;

    // 1.1.0 exposes independent DEC bits, but the encoder follows the last
    // set/reset in each group. Probe the synced encoder, never the PTY.
    // Cell (95, 0) distinguishes UTF-8 from X10 (U+0080 vs byte 0x80),
    // and SGR's one-based row 1 from SGR-Pixels' zero-based y=0.
    GhosttyMouseEncoderSize size = GHOSTTY_INIT_SIZED(GhosttyMouseEncoderSize);
    size.screen_width = 96;
    size.screen_height = size.cell_width = size.cell_height = 1;
    TRY(sync_mouse(vt, encoder, event, &size));
    TRY(ghostty_mouse_event_set_position(*event, (GhosttyMousePosition){95, 0}));
    TRY(ghostty_mouse_event_set_mods(*event, 0));
    TRY(ghostty_mouse_event_set_button(*event, GHOSTTY_MOUSE_BUTTON_LEFT));
    TRY(ghostty_mouse_event_set_action(*event, GHOSTTY_MOUSE_ACTION_PRESS));
    uint8_t buf[32];
    size_t n;
    TRY(ghostty_mouse_encoder_encode(*encoder, *event, buf, sizeof(buf), &n));
    if (!n) return GHOSTTY_SUCCESS;
    if (buf[2] == 'M') {
        *format = n == 6 ? GHOSTTY_MOUSE_FORMAT_X10 : GHOSTTY_MOUSE_FORMAT_UTF8;
    } else if (buf[2] == '<') {
        *format = buf[n - 2] == '0' ? GHOSTTY_MOUSE_FORMAT_SGR_PIXELS : GHOSTTY_MOUSE_FORMAT_SGR;
    } else {
        *format = GHOSTTY_MOUSE_FORMAT_URXVT;
    }

    TRY(ghostty_mouse_event_set_action(*event, GHOSTTY_MOUSE_ACTION_MOTION));
    TRY(ghostty_mouse_encoder_encode(*encoder, *event, buf, sizeof(buf), &n));
    if (n) {
        TRY(ghostty_mouse_event_clear_button(*event));
        TRY(ghostty_mouse_encoder_encode(*encoder, *event, buf, sizeof(buf), &n));
        *tracking = n ? GHOSTTY_MOUSE_TRACKING_ANY : GHOSTTY_MOUSE_TRACKING_BUTTON;
    } else {
        TRY(ghostty_mouse_event_set_action(*event, GHOSTTY_MOUSE_ACTION_RELEASE));
        TRY(ghostty_mouse_encoder_encode(*encoder, *event, buf, sizeof(buf), &n));
        *tracking = n ? GHOSTTY_MOUSE_TRACKING_NORMAL : GHOSTTY_MOUSE_TRACKING_X10;
    }
    return GHOSTTY_SUCCESS;
}

int gentrix_vt_mouse(GhosttyTerminal vt, GhosttyMouseEncoder *encoder, GhosttyMouseEvent *event,
                     uint8_t action, uint8_t button, uint8_t mods, uint16_t col, uint16_t row,
                     uint8_t x, uint8_t y, uint16_t width, uint16_t height,
                     uint8_t *out, size_t capacity, size_t *written) {
    static const GhosttyMouseButton buttons[] = {
        GHOSTTY_MOUSE_BUTTON_UNKNOWN, GHOSTTY_MOUSE_BUTTON_LEFT, GHOSTTY_MOUSE_BUTTON_RIGHT,
        GHOSTTY_MOUSE_BUTTON_MIDDLE, GHOSTTY_MOUSE_BUTTON_FOUR, GHOSTTY_MOUSE_BUTTON_FIVE,
        GHOSTTY_MOUSE_BUTTON_SIX, GHOSTTY_MOUSE_BUTTON_SEVEN,
    };
    if (action < 1 || action > 3 || mods > 7 || button > 7 ||
        (!button && action != 3) || (button > 3 && action != 1)) return GHOSTTY_INVALID_VALUE;

    uint16_t cols, rows;
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_COLS, &cols));
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_ROWS, &rows));
    // Ghostty otherwise clamps off-grid releases and drags to the nearest edge.
    if (col >= cols || row >= rows) {
        *written = 0;
        return GHOSTTY_SUCCESS;
    }
    GhosttyMouseEncoderSize size = GHOSTTY_INIT_SIZED(GhosttyMouseEncoderSize);
    size.cell_width = width ? width : 1;
    size.cell_height = height ? height : 1;
    size.screen_width = cols * size.cell_width;
    size.screen_height = rows * size.cell_height;
    TRY(sync_mouse(vt, encoder, event, &size));
    bool pressed = button && action != 2;
    TRY(ghostty_mouse_encoder_set(*encoder, GHOSTTY_MOUSE_ENCODER_OPT_ANY_BUTTON_PRESSED, &pressed));
    TRY(ghostty_mouse_event_set_action(*event, action == 1 ? GHOSTTY_MOUSE_ACTION_PRESS :
        action == 2 ? GHOSTTY_MOUSE_ACTION_RELEASE : GHOSTTY_MOUSE_ACTION_MOTION));
    if (button) TRY(ghostty_mouse_event_set_button(*event, buttons[button]));
    else TRY(ghostty_mouse_event_clear_button(*event));
    GhosttyMods modifiers = (mods & 1 ? GHOSTTY_MODS_SHIFT : 0) |
                            (mods & 2 ? GHOSTTY_MODS_ALT : 0) |
                            (mods & 4 ? GHOSTTY_MODS_CTRL : 0);
    TRY(ghostty_mouse_event_set_mods(*event, modifiers));
    // Round down before conversion: Ghostty rounds fractional pixels to nearest.
    GhosttyMousePosition pos = {
        .x = col * size.cell_width + x * size.cell_width / 256,
        .y = row * size.cell_height + y * size.cell_height / 256,
    };
    TRY(ghostty_mouse_event_set_position(*event, pos));
    return ghostty_mouse_encoder_encode(*encoder, *event, out, capacity, written);
}
