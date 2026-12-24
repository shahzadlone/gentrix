#define _GNU_SOURCE
#include <ghostty/vt.h>
#include <string.h>
#include <sys/socket.h>

bool subscribe(GhosttyTerminal vt, void *context, GhosttyTerminalWritePtyFn reply) {
    return !ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_USERDATA, context) &&
           !ghostty_terminal_set(vt, GHOSTTY_TERMINAL_OPT_WRITE_PTY, (const void *)reply);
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
