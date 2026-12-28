// The same vt_open and vt_state as the keeper. The formatter sees the full
// screen, unlike the public grid-v1 observer. No PTY is attached to this arm.
#include <ghostty/vt.h>
#include <assert.h>
#include <stdlib.h>

extern GhosttyTerminal vt_open(uint16_t, uint16_t, size_t);
extern bool vt_state(GhosttyTerminal, uint16_t *, uint16_t *, size_t *);

typedef struct {
    GhosttyTerminal terminal;
    GhosttyFormatter formatter;
} Probe;

const char *headers(void) { return GHOSTTY_VT_VERSION; }

Probe *create(void) {
    Probe *p = malloc(sizeof *p);
    assert(p);
    p->terminal = vt_open(120, 40, 10000);
    assert(!ghostty_formatter_terminal_new(NULL, &p->formatter, p->terminal));
    bool unwrap = true;
    assert(!ghostty_formatter_set(p->formatter, GHOSTTY_FORMATTER_OPT_UNWRAP, &unwrap));
    return p;
}

void feed(Probe *p, const uint8_t *bytes, size_t len) {
    ghostty_terminal_vt_write(p->terminal, bytes, len);
}

void resize(Probe *p, uint16_t cols, uint16_t rows) {
    assert(!ghostty_terminal_resize(p->terminal, cols, rows, 8, 16));
}

size_t dump(Probe *p, uint8_t *buf, size_t len, size_t *info) {
    uint16_t x, y;
    size_t written;
    info[0] = vt_state(p->terminal, &x, &y, &info[3]);
    info[1] = x;
    info[2] = y;
    assert(!ghostty_formatter_format_buf(p->formatter, buf, len, &written));
    return written;
}

void release(Probe *p) {
    ghostty_formatter_free(p->formatter);
    ghostty_terminal_free(p->terminal);
    free(p);
}
