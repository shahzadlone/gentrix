// Appended after resumption/terminal/watch.c in the private keeper bridge.
bool study_wrap(GhosttyTerminal term) {
    Probe p = {.terminal = term};
    return wrap_mode(&p);
}

GhosttyTrackedGridRef study_pin(GhosttyTerminal term, bool first) {
    Probe p = {.terminal = term};
    return track(&p, first);
}

void study_budget(GhosttyTerminal term, size_t rows, size_t bytes) {
    assert(!ghostty_terminal_set(term, GHOSTTY_TERMINAL_OPT_SCROLLBACK_MAX_LINES, &rows));
    assert(!ghostty_terminal_set(term, GHOSTTY_TERMINAL_OPT_SCROLLBACK_MAX_BYTES, &bytes));
}

size_t study_copy(GhosttyTerminal term, const uint32_t *range, uint8_t *buf, size_t cap) {
    GhosttySelection selection = {0};
    if (range) {
        // Fresh inclusive screen endpoints. No untracked reference survives a write.
        for (size_t i = 0; i < 2; ++i) {
            if (range[2*i] > UINT16_MAX) return SIZE_MAX;
            GhosttyPoint pt = {.tag = GHOSTTY_POINT_TAG_SCREEN,
                .value.coordinate = {range[2*i], range[2*i+1]}};
            if (ghostty_terminal_grid_ref(term, pt, i ? &selection.end : &selection.start))
                return SIZE_MAX;
        }
    }
    GhosttyFormatter formatter;
    assert(!ghostty_formatter_terminal_new(NULL, &formatter, term));
    bool unwrap = true;
    assert(!ghostty_formatter_set(formatter, GHOSTTY_FORMATTER_OPT_UNWRAP, &unwrap));
    if (range) assert(!ghostty_formatter_set(formatter, GHOSTTY_FORMATTER_OPT_SELECTION, &selection));
    size_t size;
    GhosttyResult result = ghostty_formatter_format_buf(formatter, buf, cap, &size);
    assert(result == GHOSTTY_SUCCESS || (result == GHOSTTY_OUT_OF_SPACE && size > cap));
    ghostty_formatter_free(formatter);
    return size;
}
