// Observe the same terminal as the continuity trial. No corrective VT input.
#include "../../continuity/terminal/probe.c"

extern size_t vt_text(GhosttyTerminal, uint16_t, uint32_t, uint32_t *, size_t);

size_t read_cell(Probe *p, uint16_t x, uint32_t y, uint32_t *out, size_t len) {
    return vt_text(p->terminal, x, y, out, len);
}

bool wrap_mode(Probe *p) {
    GhosttyTerminalModeConfig mode = {.mode = GHOSTTY_MODE_WRAPAROUND};
    assert(!ghostty_terminal_get(p->terminal, GHOSTTY_TERMINAL_DATA_MODE, &mode));
    return mode.value;
}

GhosttyTrackedGridRef track(Probe *p, bool oldest) {
    GhosttyPoint point = {.tag = GHOSTTY_POINT_TAG_SCREEN};
    if (!oldest) {
        uint16_t x, y;
        size_t history;
        assert(!vt_state(p->terminal, &x, &y, &history));
        point.tag = GHOSTTY_POINT_TAG_ACTIVE;
        point.value.coordinate = (GhosttyPointCoordinate){x, y};
    }
    GhosttyTrackedGridRef ref;
    assert(!ghostty_terminal_grid_ref_track(p->terminal, point, &ref));
    return ref;
}

// 0: no longer representable; 1: in history; 2: in the active grid.
int location(GhosttyTrackedGridRef ref) {
    GhosttyResult result = ghostty_tracked_grid_ref_point(ref, GHOSTTY_POINT_TAG_ACTIVE, NULL);
    if (result == GHOSTTY_SUCCESS) return 2;
    assert(result == GHOSTTY_NO_VALUE);
    result = ghostty_tracked_grid_ref_point(ref, GHOSTTY_POINT_TAG_HISTORY, NULL);
    if (result == GHOSTTY_SUCCESS) return 1;
    assert(result == GHOSTTY_NO_VALUE);
    return 0;
}
