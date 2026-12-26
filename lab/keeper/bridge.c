#define _GNU_SOURCE
#include <ghostty/vt.h>
#include <string.h>
#include <sys/socket.h>

bool subscribe(GhosttyTerminal vt, void *context, GhosttyTerminalWritePtyFn reply) {
    return !ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, context) &&
           !ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_WRITE_PTY, (const void *)reply);
}

// Return a scalar count, or the required capacity for a longer cluster.
// A wide cell's second column must not become an extra space in a capture.
size_t pane_text(GhosttyTerminal term, uint16_t x, uint16_t y, uint32_t *out, size_t capacity) {
    GhosttyPoint point = { .tag = GHOSTTY_POINT_TAG_ACTIVE, .value.coordinate = {x, y} };
    GhosttyGridRef ref = {0};
    size_t count = 0;
    if (ghostty_terminal_grid_ref(term, point, &ref)) return 0;
    GhosttyResult result = ghostty_grid_ref_graphemes(&ref, out, capacity, &count);
    if (result == GHOSTTY_OUT_OF_SPACE) return count;
    if (result != GHOSTTY_SUCCESS) return 0;
    if (!count) {
        GhosttyCell cell;
        GhosttyCellWide width;
        if (!ghostty_grid_ref_cell(&ref, &cell) &&
            !ghostty_cell_get(cell, GHOSTTY_CELL_DATA_WIDE, &width) &&
            width == GHOSTTY_CELL_WIDE_SPACER_TAIL) return SIZE_MAX;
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
