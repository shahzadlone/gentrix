#include <ghostty/vt.h>

// The wire uses ASCII and Kitty functional key numbers, never toolkit or
// libghostty enum values. Only the keeper knows the current keyboard mode.
static GhosttyKey physical(uint16_t code) {
    if (code >= 'a' && code <= 'z') return GHOSTTY_KEY_A + (code - 'a');
    if (code >= '0' && code <= '9') return GHOSTTY_KEY_DIGIT_0 + (code - '0');
    if (code >= 57364 && code <= 57388) return GHOSTTY_KEY_F1 + (code - 57364);
    if (code >= 57399 && code <= 57408) return GHOSTTY_KEY_NUMPAD_0 + (code - 57399);
    switch (code) {
    case 9: return GHOSTTY_KEY_TAB;
    case 13: return GHOSTTY_KEY_ENTER;
    case 27: return GHOSTTY_KEY_ESCAPE;
    case 127: return GHOSTTY_KEY_BACKSPACE;
    case ' ': return GHOSTTY_KEY_SPACE;
    case '`': return GHOSTTY_KEY_BACKQUOTE;
    case '\\': return GHOSTTY_KEY_BACKSLASH;
    case '[': return GHOSTTY_KEY_BRACKET_LEFT;
    case ']': return GHOSTTY_KEY_BRACKET_RIGHT;
    case ',': return GHOSTTY_KEY_COMMA;
    case '=': return GHOSTTY_KEY_EQUAL;
    case '-': return GHOSTTY_KEY_MINUS;
    case '.': return GHOSTTY_KEY_PERIOD;
    case '\'': return GHOSTTY_KEY_QUOTE;
    case ';': return GHOSTTY_KEY_SEMICOLON;
    case '/': return GHOSTTY_KEY_SLASH;
    case 57348: return GHOSTTY_KEY_INSERT;
    case 57349: return GHOSTTY_KEY_DELETE;
    case 57350: return GHOSTTY_KEY_ARROW_LEFT;
    case 57351: return GHOSTTY_KEY_ARROW_RIGHT;
    case 57352: return GHOSTTY_KEY_ARROW_UP;
    case 57353: return GHOSTTY_KEY_ARROW_DOWN;
    case 57354: return GHOSTTY_KEY_PAGE_UP;
    case 57355: return GHOSTTY_KEY_PAGE_DOWN;
    case 57356: return GHOSTTY_KEY_HOME;
    case 57357: return GHOSTTY_KEY_END;
    case 57409: return GHOSTTY_KEY_NUMPAD_DECIMAL;
    case 57410: return GHOSTTY_KEY_NUMPAD_DIVIDE;
    case 57411: return GHOSTTY_KEY_NUMPAD_MULTIPLY;
    case 57412: return GHOSTTY_KEY_NUMPAD_SUBTRACT;
    case 57413: return GHOSTTY_KEY_NUMPAD_ADD;
    case 57414: return GHOSTTY_KEY_NUMPAD_ENTER;
    case 57415: return GHOSTTY_KEY_NUMPAD_EQUAL;
    case 57416: return GHOSTTY_KEY_NUMPAD_SEPARATOR;
    default: return GHOSTTY_KEY_UNIDENTIFIED;
    }
}

#define TRY(call) do { GhosttyResult r = (call); if (r != GHOSTTY_SUCCESS) return r; } while (0)

int gentrix_vt_key(GhosttyTerminal vt, GhosttyKeyEncoder *encoder, GhosttyKeyEvent *event,
                   uint16_t code, uint8_t action, uint8_t mods, const uint8_t *text, size_t len,
                   uint8_t *out, size_t capacity, size_t *written, bool *release) {
    GhosttyKey key = physical(code);
    if (key == GHOSTTY_KEY_UNIDENTIFIED || action < 1 || action > 3 || mods > 7)
        return GHOSTTY_INVALID_VALUE;
    if (!*encoder) TRY(ghostty_key_encoder_new(NULL, encoder));
    if (!*event) TRY(ghostty_key_event_new(NULL, event));
    TRY(ghostty_key_encoder_set_from_terminal(*encoder, vt));
    GhosttyKittyKeyFlags flags;
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_KITTY_KEYBOARD_FLAGS, &flags));
    *release = (flags & GHOSTTY_KITTY_KEY_REPORT_EVENTS) != 0;
    TRY(ghostty_key_event_set_key(*event, key));
    TRY(ghostty_key_event_set_action(*event, action == 1 ? GHOSTTY_KEY_ACTION_PRESS :
        action == 2 ? GHOSTTY_KEY_ACTION_REPEAT : GHOSTTY_KEY_ACTION_RELEASE));
    GhosttyMods modifiers = (mods & 1 ? GHOSTTY_MODS_SHIFT : 0) |
                            (mods & 2 ? GHOSTTY_MODS_ALT : 0) |
                            (mods & 4 ? GHOSTTY_MODS_CTRL : 0);
    TRY(ghostty_key_event_set_mods(*event, modifiers));
    TRY(ghostty_key_event_set_consumed_mods(*event, len ? modifiers & GHOSTTY_MODS_SHIFT : 0));
    TRY(ghostty_key_event_set_unshifted_codepoint(*event, code >= 32 && code < 127 ? code : 0));
    TRY(ghostty_key_event_set_utf8(*event, (GhosttyString){.ptr = text, .len = len}));
    GhosttyResult result = ghostty_key_encoder_encode(*encoder, *event, out, capacity, written);
    // Release the temporary caller-owned borrow on both success and error.
    TRY(ghostty_key_event_set_utf8(*event, (GhosttyString){0}));
    return result;
}
