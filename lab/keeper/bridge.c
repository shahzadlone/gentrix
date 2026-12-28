#define _GNU_SOURCE
#include <ghostty/vt.h>
#include <string.h>
#include <sys/socket.h>

bool subscribe(GhosttyTerminal vt, void *context, GhosttyTerminalWritePtyFn reply) {
    return !ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, context) &&
           !ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_WRITE_PTY, (const void *)reply);
}

// Private Rust bridge. Resolve indexed colors against this terminal's current
// palette, including OSC overrides; do not expose pointers into Ghostty pages.
struct PaneColors {
    uint32_t fg, bg;
    GhosttyColorRgb palette[256];
    bool cursor, reverse;
};

struct PaneCell {
    uint32_t fg, bg;
    uint16_t flags;
    uint8_t width;
    bool wrapped;
};

static uint32_t rgb(GhosttyColorRgb color) {
    return (color.r << 16) | (color.g << 8) | color.b;
}

void pane_colors(GhosttyTerminal term, struct PaneColors *colors) {
    GhosttyColorRgb value;
    colors->fg = ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_COLOR_FOREGROUND, &value)
        ? 0xe9f2ee : rgb(value);
    colors->bg = ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_COLOR_BACKGROUND, &value)
        ? 0x101513 : rgb(value);
    ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_COLOR_PALETTE, colors->palette);
    ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_CURSOR_VISIBLE, &colors->cursor);
    GhosttyTerminalModeConfig reverse = { .mode = GHOSTTY_MODE_REVERSE_COLORS };
    ghostty_terminal_get(term, GHOSTTY_TERMINAL_DATA_MODE, &reverse);
    colors->reverse = reverse.value;
}

static uint32_t resolve(GhosttyStyleColor color, const struct PaneColors *colors, uint32_t fallback) {
    if (color.tag == GHOSTTY_STYLE_COLOR_PALETTE) return rgb(colors->palette[color.value.palette]);
    if (color.tag == GHOSTTY_STYLE_COLOR_RGB) return rgb(color.value.rgb);
    return fallback;
}

// Return a scalar count, or the required capacity for a longer cluster.
// A wide cell's second column must not become an extra space in a capture.
size_t pane_text(GhosttyTerminal term, uint16_t x, uint16_t y, uint32_t *out, size_t capacity,
                 const struct PaneColors *colors, struct PaneCell *attrs) {
    GhosttyPoint point = { .tag = GHOSTTY_POINT_TAG_ACTIVE, .value.coordinate = {x, y} };
    GhosttyGridRef ref = {0};
    size_t count = 0;
    if (ghostty_terminal_grid_ref(term, point, &ref)) return 0;
    GhosttyResult result = ghostty_grid_ref_graphemes(&ref, out, capacity, &count);
    if (result == GHOSTTY_OUT_OF_SPACE) return count;
    if (result != GHOSTTY_SUCCESS) return 0;
    if (!count || attrs) {
        GhosttyCell cell;
        GhosttyCellWide width;
        if (ghostty_grid_ref_cell(&ref, &cell) ||
            ghostty_cell_get(cell, GHOSTTY_CELL_DATA_WIDE, &width)) return 0;
        if (width == GHOSTTY_CELL_WIDE_SPACER_TAIL) return SIZE_MAX;
        if (!attrs) return count;
        attrs->width = width == GHOSTTY_CELL_WIDE_WIDE ? 2 :
            width == GHOSTTY_CELL_WIDE_SPACER_HEAD ? 0 : 1;
        if (x == 0) {
            GhosttyRow row;
            if (!ghostty_grid_ref_row(&ref, &row))
                ghostty_row_get(row, GHOSTTY_ROW_DATA_WRAP, &attrs->wrapped);
        }
        GhosttyStyle style = {0};
        ghostty_grid_ref_style(&ref, &style);
        // A colored erase can be stored directly in an empty cell, not its style.
        if (!count) {
            GhosttyCellContentTag tag;
            ghostty_cell_get(cell, GHOSTTY_CELL_DATA_CONTENT_TAG, &tag);
            if (tag == GHOSTTY_CELL_CONTENT_BG_COLOR_PALETTE) {
                style.bg_color.tag = GHOSTTY_STYLE_COLOR_PALETTE;
                ghostty_cell_get(cell, GHOSTTY_CELL_DATA_COLOR_PALETTE, &style.bg_color.value.palette);
            } else if (tag == GHOSTTY_CELL_CONTENT_BG_COLOR_RGB) {
                style.bg_color.tag = GHOSTTY_STYLE_COLOR_RGB;
                ghostty_cell_get(cell, GHOSTTY_CELL_DATA_COLOR_RGB, &style.bg_color.value.rgb);
            }
        }
        attrs->fg = resolve(style.fg_color, colors, colors->fg);
        attrs->bg = resolve(style.bg_color, colors, colors->bg);
        attrs->flags = style.flags;
    }
    return count;
}

// The connected node is the only writer here. One role byte, one admitted stream.
int admit(int node, int client, unsigned char *role) {
    union { struct cmsghdr align; char bytes[CMSG_SPACE(sizeof(int))]; } ancillary = {0};
    struct iovec iov = {role, 1};
    struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1, .msg_control = &ancillary,
                         .msg_controllen = sizeof ancillary};
    struct cmsghdr *hdr = CMSG_FIRSTHDR(&msg);
    if (client >= 0) {
        hdr->cmsg_level = SOL_SOCKET;
        hdr->cmsg_type = SCM_RIGHTS;
        hdr->cmsg_len = CMSG_LEN(sizeof(int));
        memcpy(CMSG_DATA(hdr), &client, sizeof client);
        return sendmsg(node, &msg, MSG_NOSIGNAL) == 1 ? 0 : -1;
    }
    if (recvmsg(node, &msg, MSG_CMSG_CLOEXEC) != 1) return -1;
    hdr = CMSG_FIRSTHDR(&msg);
    if (!hdr || hdr->cmsg_level != SOL_SOCKET || hdr->cmsg_type != SCM_RIGHTS ||
        hdr->cmsg_len != CMSG_LEN(sizeof(int))) return -1;
    memcpy(&client, CMSG_DATA(hdr), sizeof client);
    return client;
}
