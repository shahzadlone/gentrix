// The broker owns the visible canvas. A disposable peer holds imported crops
// and returns one-shot composed images over an inherited private socket.
#include "broker.hpp"
#include <signal.h>
#include <spawn.h>

constexpr int width = 560;

static void reader(int socket) {
    GL gl;
    Pool pool;
    auto renderer = glGetString(GL_RENDERER);
    auto len = strlen((const char*)renderer);
    check(send(socket, renderer, len, 0) == ssize_t(len), "renderer");
    glClearColor(0, 0, 0, 1);
    for (;;) {
        Packet p{};
        Handles files;
        transfer(socket, p, files, false);
        if (p.action == 'q') break;
        int i = p.slot;
        check(i >= 0 && i < slots && p.frame > 0, "lease");
        if (!pool.epoch) pool.epoch = p.generation;
        check(p.generation == pool.epoch, "reader epoch");
        Receipt receipt{p.generation, i, p.frame, p.action};
        if (p.action == 'f') {
            check(!pool.held[i] && files.count == p.pane.count + 1, "admission");
            gl.acquire(files);
            if (!pool.texture[i]) {
                check(p.pane.count > 0, "first import");
                pool.texture[i] = gl.import(p.pane, files.fd);
            } else check(!files.count, "fence only");
            pool.held[i] = p.frame;
        } else if (p.action == 'a') {
            glFinish();
            check(pool.release(p.generation, i, p.frame), "release");
        } else {
            check((p.action == 'd' || p.action == 'b') && pool.held[i] == p.frame,
                  "draw lease");
            auto output = gl.allocate(GL_DRAW_FRAMEBUFFER, cw, ch);
            gl.attach(GL_READ_FRAMEBUFFER, pool.texture[i]);
            glClear(GL_COLOR_BUFFER_BIT);
            glBlitFramebuffer(0, 0, width, height, border, border, border + width,
                              border + height, GL_COLOR_BUFFER_BIT, GL_NEAREST);
            if (p.action == 'd') {
                p.pane.width = cw;
                p.pane.height = ch;
                gl.publish(output, p.pane, files);
                transfer(socket, p, files, true);
            } else {
                // Submit a final use without a release or completion wait.
                glFlush();
            }
            glDeleteTextures(1, &output);
        }
        check(glGetError() == GL_NO_ERROR, "reader GL");
        if (p.action != 'd')
            check(send(socket, &receipt, sizeof receipt, 0) == sizeof receipt, "receipt");
    }
    pool.reset(0);
}

struct Peer {
    pid_t pid = -1;
    int socket = -1;

    void start() {
        int pair[2];
        check(!socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair), "socketpair");
        // Authenticate the hello before accepting images on this private pair.
        // Enabling credentials before spawn also covers a very fast child.
        int pass = 1;
        check(!setsockopt(pair[0], SOL_SOCKET, SO_PASSCRED, &pass, sizeof pass), "pass credentials");
        posix_spawn_file_actions_t actions;
        check(!posix_spawn_file_actions_init(&actions) &&
              !posix_spawn_file_actions_adddup2(&actions, pair[1], STDIN_FILENO) &&
              !posix_spawn_file_actions_addclosefrom_np(&actions, 3), "private channel");
        char path[] = "/proc/self/exe", role[] = "reader";
        char* args[] = {path, role, nullptr};
        check(!posix_spawn(&pid, path, &actions, nullptr, args, environ), "spawn reader");
        posix_spawn_file_actions_destroy(&actions);
        close(pair[1]);
        socket = pair[0];
        char renderer[512]{};
        iovec body{renderer, sizeof renderer - 1};
        alignas(cmsghdr) char control[CMSG_SPACE(sizeof(ucred))]{};
        msghdr msg{};
        msg.msg_iov = &body;
        msg.msg_iovlen = 1;
        msg.msg_control = control;
        msg.msg_controllen = sizeof control;
        check(recvmsg(socket, &msg, 0) > 0 && !(msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) &&
              !strcmp(renderer, (const char*)glGetString(GL_RENDERER)), "same renderer");
        auto* c = CMSG_FIRSTHDR(&msg);
        check(c && c->cmsg_level == SOL_SOCKET && c->cmsg_type == SCM_CREDENTIALS &&
              c->cmsg_len == CMSG_LEN(sizeof(ucred)), "reader credentials");
        ucred sender{};
        memcpy(&sender, CMSG_DATA(c), sizeof sender);
        check(sender.pid == pid && sender.uid == getuid() && sender.gid == getgid(), "reader identity");
        pass = 0;
        check(!setsockopt(socket, SOL_SOCKET, SO_PASSCRED, &pass, sizeof pass), "hello complete");
    }
    int stop(bool crash) {
        if (crash) check(pid > 0 && !kill(pid, SIGKILL), "kill reader");
        char c;
        int status;
        check(recv(socket, &c, 1, 0) == 0, "reader EOF");
        check(waitpid(pid, &status, 0) == pid, "reader reaped");
        close(socket);
        socket = -1;
        pid = -1;
        if (crash) check(WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL, "reader death");
        else check(status == 0, "clean exit");
        return WIFSIGNALED(status) ? WTERMSIG(status) : 0;
    }
    Receipt ack(const Packet& p) {
        Receipt a{};
        check(recv(socket, &a, sizeof a, 0) == sizeof a && a.generation == p.generation &&
              a.slot == p.slot && a.frame == p.frame && a.action == p.action, "reader receipt");
        return a;
    }
};

static void compose(GL& gl, Peer& peer, const Packet& request, GLuint canvas, bool commit) {
    Packet reply{};
    Handles files;
    transfer(peer.socket, reply, files, false);
    check(reply.action == 'd' && reply.generation == request.generation &&
          reply.slot == request.slot && reply.frame == request.frame &&
          reply.pane.width == cw && reply.pane.height == ch && reply.pane.count > 0 &&
          files.count == reply.pane.count + 1, "composition identity");
    if (!commit) return;
    gl.acquire(files);
    auto src = gl.import(reply.pane, files.fd);
    gl.attach(GL_DRAW_FRAMEBUFFER, canvas);
    glBlitFramebuffer(0, 0, cw, ch, 0, 0, cw, ch, GL_COLOR_BUFFER_BIT, GL_NEAREST);
    glDeleteTextures(1, &src);
}

static int allocated(const Pool& pool) {
    return !!pool.texture[0] + !!pool.texture[1];
}

static void broker(uint32_t window, bool permissive) {
    auto* x = xcb_connect(nullptr, nullptr);
    check(!xcb_connection_has_error(x), "private X");
    auto* c = xcb_composite_query_version_reply(x, xcb_composite_query_version(x, 0, 4), nullptr);
    auto* d = xcb_dri3_query_version_reply(x, xcb_dri3_query_version(x, 1, 2), nullptr);
    check(c && c->minor_version >= 2 && d && d->minor_version >= 2, "Composite/DRI3");
    free(c);
    free(d);
    auto cookie = xcb_composite_redirect_window_checked(x, window, XCB_COMPOSITE_REDIRECT_AUTOMATIC);
    check(!xcb_request_check(x, cookie), "redirect");
    GL gl;
    check(epoxy_has_egl_extension(gl.display, "EGL_MESA_image_dma_buf_export"), "Mesa export");
    auto canvas = gl.allocate(GL_DRAW_FRAMEBUFFER, cw, ch);
    std::vector<unsigned char> bytes(cw * ch * 4);
    Peer peer;
    Pool pool;
    pool.reset(width);
    peer.start();
    printf("{\"renderer\":\"%s\",\"gl\":\"%s\",\"reader_auth\":\"SCM_CREDENTIALS\"}\n",
           glGetString(GL_RENDERER), glGetString(GL_VERSION));
    fflush(stdout);
    int sample[slots]{}, latest = 0, shown = 0, serial = 0, quota = slots;
    Receipt saved{};
    char op;
    int n;
    while (scanf(" %c %d", &op, &n) == 2) {
        Packet p{};
        p.action = op;
        p.generation = pool.epoch;
        p.pane.width = width;
        p.pane.height = height;
        p.slot = -1;
        Handles files;
        int signal = 0, retired = 0;
        const char* result = nullptr;
        Receipt release{};
        if (op == 'v') {
            gl.attach(GL_READ_FRAMEBUFFER, canvas);
            glReadPixels(0, 0, cw, ch, GL_RGBA, GL_UNSIGNED_BYTE, bytes.data());
            check(glGetError() == GL_NO_ERROR && fwrite(bytes.data(), 1, bytes.size(), stdout) == bytes.size(),
                  "broker readback");
            fflush(stdout);
            continue;
        } else if (op == 'q') {
            transfer(peer.socket, p, files, true);
            peer.stop(false);
            break;
        } else if (op == 'n') {
            check(peer.socket == -1, "restart");
            peer.start();
            result = "authenticated";
        } else if (op == 'c') {
            check(n >= allocated(pool) && n <= slots, "slot quota");
            quota = n;
            result = "quota";
        } else if (op == 'r') {
            check(saved.action == 'a', "saved release");
            release = saved;
        } else if (op == 'f') {
            check(n >= latest && n > 0, "offer order");
            latest = n;
            int i = pool.index(0);
            if (i < 0) result = "full";
            else if (!pool.texture[i] && allocated(pool) >= quota) result = "refused";
            else {
                p.slot = i;
                p.frame = ++serial;
                capture(x, window, gl, pool.texture[i], p, files);
                pool.held[i] = serial;
                sample[i] = latest;
                transfer(peer.socket, p, files, true);
                peer.ack(p);
                result = "admitted";
            }
        } else {
            int i = pool.index(n);
            check(i >= 0 && n > 0, "held lease");
            p.frame = n;
            p.slot = i;
            if (op == 'l') p.action = 'a';
            if (op == 'k') p.action = 'b';
            transfer(peer.socket, p, files, true);
            if (op == 'd') {
                bool commit = permissive || sample[i] == latest;
                compose(gl, peer, p, canvas, commit);
                if (commit) shown = sample[i];
                result = commit ? "committed" : "stale";
            } else {
                auto a = peer.ack(p);
                if (op == 'a') saved = release = a;
                else if (op == 'l') {
                    // Drop a real glFinish release before the pool sees it.
                    release = a;
                    result = "lost";
                } else {
                    check(op == 'k', "kill command");
                    signal = peer.stop(true);
                    // Never write old storage after losing a reader. Forget
                    // every name and let the driver retire pending references.
                    retired = allocated(pool);
                    pool.reset(width);
                    serial = 0;
                    result = "reaped";
                }
            }
        }
        if (!result) {
            bool freed = pool.release(release.generation, release.slot, release.frame);
            result = freed ? "released" : "rejected";
        }
        check(glGetError() == GL_NO_ERROR, "broker GL");
        printf("{\"result\":\"%s\",\"epoch\":%d,\"held\":[%d,%d],\"allocated\":%d,\"quota\":%d,"
               "\"latest\":%d,\"shown\":%d", result, pool.epoch, pool.held[0], pool.held[1],
               allocated(pool), quota, latest, shown);
        if (p.slot >= 0) printf(",\"slot\":%d,\"serial\":%d", p.slot, p.frame);
        if (op == 'f' && p.slot >= 0) printf(",\"planes\":%d", p.pane.count);
        if (release.action) printf(",\"release\":[%d,%d,%d]", release.generation, release.slot, release.frame);
        if (signal) printf(",\"signal\":%d,\"retired\":%d", signal, retired);
        puts("}");
        fflush(stdout);
    }
    if (peer.socket >= 0) peer.stop(true);
    pool.reset(0);
    glDeleteTextures(1, &canvas);
    xcb_disconnect(x);
}

int main(int argc, char** argv) {
    auto* display = getenv("DISPLAY");
    auto* lab = getenv("GENTRIX_PRIVATE_DISPLAY");
    check(display && lab && !strcmp(display, lab), "private runner");
    if (argc == 2 && !strcmp(argv[1], "reader")) reader(STDIN_FILENO);
    else {
        check(argc == 3, "broker arguments");
        broker(strtoul(argv[1], nullptr, 10), !strcmp(argv[2], "late"));
    }
}
