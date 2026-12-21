#include <ghostty/vt.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#define CHECK(call) do { \
    GhosttyResult code = (call); \
    if (code != GHOSTTY_SUCCESS) { \
        fprintf(stderr, "%s: %d\n", #call, code); \
        abort(); \
    } \
} while (0)

GhosttyTerminal vt_open(uint16_t cols, uint16_t rows, size_t history) {
    GhosttyTerminal term;
    CHECK(ghostty_terminal_new(NULL, &term, cols, rows));
    size_t unlimited = SIZE_MAX;
    CHECK(ghostty_terminal_set(term, GHOSTTY_TERMINAL_OPT_SCROLLBACK_MAX_BYTES, &unlimited));
    CHECK(ghostty_terminal_set(term, GHOSTTY_TERMINAL_OPT_SCROLLBACK_MAX_LINES, &history));
    return term;
}

bool vt_state(GhosttyTerminal term, uint16_t *x, uint16_t *y, size_t *history) {
    GhosttyTerminalScreen screen;
    CHECK(ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_CURSOR_X, x));
    CHECK(ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_CURSOR_Y, y));
    CHECK(ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_ACTIVE_SCREEN, &screen));
    CHECK(ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_SCROLLBACK_ROWS, history));
    return screen == GHOSTTY_TERMINAL_SCREEN_ALTERNATE;
}

size_t vt_text(GhosttyTerminal term, uint16_t x, uint32_t y, uint32_t *out, size_t capacity) {
    GhosttyPoint point = { .tag = GHOSTTY_POINT_TAG_SCREEN, .value.coordinate = {x, y} };
    GhosttyGridRef ref = {0};
    CHECK(ghostty_terminal_grid_ref(term, point, &ref));
    size_t count;
    CHECK(ghostty_grid_ref_graphemes(&ref, out, capacity, &count));
    return count;
}

void vt_track(GhosttyTerminal term) {
    size_t limit = 4096;
    CHECK(ghostty_terminal_set(term, GHOSTTY_TERMINAL_OPT_CONTINUATION_MAX_BYTES, &limit));
}

struct Probe {
    size_t bytes, ready_bytes, ready_history, pages;
    uint64_t encode_ns, ready_ns, backfill_ns;
};

static uint64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (uint64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

// The buffer is immutable until FINISH. Feed live bytes immediately after READY.
GhosttyTerminal vt_join(GhosttyTerminal term, const uint8_t *suffix, size_t len, struct Probe *p) {
    GhosttySnapshotDecoder decoder;
    GhosttyTerminal joined;
    uint8_t *buf;
    uint64_t start = now();
    CHECK(ghostty_snapshot_encode_alloc(term, NULL, &buf, &p->bytes));
    uint64_t encoded = now();
    CHECK(ghostty_snapshot_decoder_new_buf(NULL, &decoder, buf, p->bytes));
    CHECK(ghostty_snapshot_decoder_ready(decoder, &joined));
    p->ready_ns = now() - encoded;
    p->encode_ns = encoded - start;
    CHECK(ghostty_snapshot_decoder_get(decoder, GHOSTTY_SNAPSHOT_DECODER_DATA_SOURCE_OFFSET, &p->ready_bytes));
    CHECK(ghostty_terminal_get(joined, GHOSTTY_TERMINAL_DATA_SCROLLBACK_ROWS, &p->ready_history));
    ghostty_terminal_vt_write(joined, suffix, len);
    start = now();
    for (;;) {
        GhosttyResult result = ghostty_snapshot_decoder_next(decoder);
        if (result == GHOSTTY_NO_VALUE) break;
        CHECK(result);
        p->pages++;
    }
    p->backfill_ns = now() - start;
    ghostty_snapshot_decoder_free(decoder);
    ghostty_free(NULL, buf, p->bytes);
    return joined;
}
