#include <errno.h>
#include <ghostty/vt.h>
#include <stdint.h>
#include <stdlib.h>
#include <unistd.h>

// Answer device and cursor-position queries from interactive TUIs on their own PTY.
static void reply(GhosttyTerminal term, void *context, const uint8_t *bytes, size_t n) {
    (void)term;
    while (n) {
        ssize_t count = write((int)(intptr_t)context, bytes, n);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) abort();
        bytes += count;
        n -= count;
    }
}

void vt_responses(GhosttyTerminal term, int fd) {
    if (ghostty_terminal_set(term, GHOSTTY_TERMINAL_OPT_USERDATA, (void *)(intptr_t)fd) ||
        ghostty_terminal_set(term, GHOSTTY_TERMINAL_OPT_WRITE_PTY, (const void *)reply)) abort();
}
