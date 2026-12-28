// Extend the frontier fixture; do not change the keeper or feed it corrective VT.
#include "../../frontier/terminal/ghost.c"

bool pending(Probe *p) {
    bool value;
    assert(!ghostty_terminal_get(p->terminal, GHOSTTY_TERMINAL_DATA_CURSOR_PENDING_WRAP, &value));
    return value;
}

void check_size(Probe *p, uint16_t cols, uint16_t rows) {
    uint16_t x, y;
    assert(!ghostty_terminal_get(p->terminal, GHOSTTY_TERMINAL_DATA_COLS, &x));
    assert(!ghostty_terminal_get(p->terminal, GHOSTTY_TERMINAL_DATA_ROWS, &y));
    assert(x == cols && y == rows);
}

uint32_t codepoint(Probe *p, uint16_t x, uint16_t y) {
    GhosttyGridRef ref = {0};
    GhosttyPoint point = { .tag = GHOSTTY_POINT_TAG_ACTIVE, .value.coordinate = {x, y} };
    uint32_t text[8];
    size_t count;
    assert(!ghostty_terminal_grid_ref(p->terminal, point, &ref));
    assert(!ghostty_grid_ref_graphemes(&ref, text, 8, &count));
    return count ? text[0] : 0;
}

size_t physical(Probe *p, uint8_t *buf, size_t len) {
    size_t written;
    bool unwrap = false;
    assert(!ghostty_formatter_set(p->formatter, GHOSTTY_FORMATTER_OPT_UNWRAP, &unwrap));
    assert(!ghostty_formatter_format_buf(p->formatter, buf, len, &written));
    unwrap = true;
    assert(!ghostty_formatter_set(p->formatter, GHOSTTY_FORMATTER_OPT_UNWRAP, &unwrap));
    return written;
}
