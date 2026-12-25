// Local same-ABI experiment. The driver orchestrates frame lag, not ownership:
// the broker may recycle only after an exact compositor release or pool drain.
#include "broker.hpp"

constexpr int slots = 2, cw = 688 + border * 2, ch = height + border * 2;

struct Pool {
    GLuint texture[slots]{};
    int held[slots]{};
    int epoch = 0, width = 0;

    void reset(int w) {
        glDeleteTextures(slots, texture);
        for (int i = 0; i < slots; ++i) texture[i] = held[i] = 0;
        ++epoch;
        width = w;
    }
    int index(int frame) const {
        for (int i = 0; i < slots; ++i)
            if (held[i] == frame) return i;
        return -1;
    }
    bool release(int generation, int slot, int frame) {
        if (generation != epoch || slot < 0 || slot >= slots || held[slot] != frame)
            return false;
        held[slot] = 0;
        return true;
    }
};

// 'f' is admission only. 'a' releases one slot; 'r' drains the old generation.
struct Receipt {
    int generation, slot, frame;
    char action;
};

static void receive_loop(int sock) {
    GL gl;
    Pool pool;
    GLuint canvas = gl.allocate(GL_DRAW_FRAMEBUFFER, cw, ch);
    glClearColor(0, 0, 0, 1);
    std::vector<unsigned char> bytes(cw * ch * 4);
    Receipt previous{}, current{};
    printf("{\"consumer\":\"%s\"}\n", glGetString(GL_RENDERER));
    fflush(stdout);
    for (;;) {
        Packet p{};
        Handles handles;
        transfer(sock, p, handles, false);
        char op = p.action;
        int i = p.slot;
        if (op == 'q') break;
        check(p.generation == pool.epoch, "consumer epoch");
        Receipt ack{pool.epoch, i, p.frame, op};
        if (op == 'r') {
            // Clear the largest canvas, including pixels outside the new pane.
            glClear(GL_COLOR_BUFFER_BIT);
            glFinish();
            pool.reset(p.pane.width);
            previous = current;
            current = {};
        } else if (op == 'v') {
            gl.attach(GL_READ_FRAMEBUFFER, canvas);
            glReadPixels(0, 0, cw, ch, GL_RGBA, GL_UNSIGNED_BYTE, bytes.data());
            check(fwrite(bytes.data(), 1, bytes.size(), stdout) == bytes.size(), "readback");
            fflush(stdout);
        } else if (op == 'o' || op == 'l') {
            // Re-send an actual release from an earlier epoch or slot use.
            ack = op == 'o' ? previous : current;
            check(ack.action == 'a', "late release available");
        } else {
            check(i >= 0 && i < slots, "consumer slot");
            if (op == 'f' || op == 'w') {
                check((op == 'w') == bool(pool.held[i]), "consumer lease state");
                check(handles.count == p.pane.count + 1, "acquire file count");
                gl.acquire(handles);
                if (!pool.texture[i]) {
                    check(p.pane.count > 0, "initial planes");
                    pool.texture[i] = gl.import(p.pane, handles.fd);
                } else check(!handles.count, "fence only on reuse");
                handles.clear();
                if (op == 'f') pool.held[i] = p.frame;
            } else if (op == 'a') {
                glFinish();
                check(pool.release(p.generation, i, p.frame), "consumer release");
                if (!current.action) current = ack;
            } else {
                check((op == 'd' || op == 'p') && pool.held[i] == p.frame, "draw leased slot");
                int scale = op == 'p' ? 4 : 1;
                gl.attach(GL_READ_FRAMEBUFFER, pool.texture[i]);
                glClear(GL_COLOR_BUFFER_BIT);
                glBlitFramebuffer(0, 0, pool.width, height, border, border,
                                  border + pool.width / scale, border + height / scale,
                                  GL_COLOR_BUFFER_BIT, GL_LINEAR);
                glFinish();
            }
        }
        check(glGetError() == GL_NO_ERROR, "consumer GL");
        check(send(sock, &ack, sizeof ack, 0) == sizeof ack, "receipt");
    }
    pool.reset(0);
    glDeleteTextures(1, &canvas);
}

static void capture(xcb_connection_t* x, uint32_t window, GL& gl, GLuint& texture,
                    Packet& p, Handles& out) {
    GLuint src = source(x, window, gl, p);
    bool create = !texture;
    int w = p.pane.width;
    if (create) texture = gl.allocate(GL_DRAW_FRAMEBUFFER, w, height);
    else gl.attach(GL_DRAW_FRAMEBUFFER, texture);
    glBlitFramebuffer(left, top, left + w, top + height, 0, 0, w, height,
                      GL_COLOR_BUFFER_BIT, GL_NEAREST);
    if (create) {
        gl.publish(texture, p.pane, out);
    } else {
        auto fence = eglCreateSync(gl.display, EGL_SYNC_NATIVE_FENCE_ANDROID, nullptr);
        check(fence, "reuse fence");
        glFlush();
        out.fd[0] = eglDupNativeFenceFDANDROID(gl.display, fence);
        check(out.fd[0] >= 0, "reuse sync_file");
        out.count = 1;
        eglDestroySync(gl.display, fence);
    }
    glDeleteTextures(1, &src);
    check(glGetError() == GL_NO_ERROR, "crop");
}

static void broker(int sock, uint32_t window, bool overwrite) {
    auto* x = xcb_connect(nullptr, nullptr);
    check(!xcb_connection_has_error(x), "X connection");
    auto* c = xcb_composite_query_version_reply(x, xcb_composite_query_version(x, 0, 4), nullptr);
    auto* d = xcb_dri3_query_version_reply(x, xcb_dri3_query_version(x, 1, 2), nullptr);
    check(c && c->minor_version >= 2 && d && d->minor_version >= 2, "Composite/DRI3");
    free(c);
    free(d);
    auto cookie = xcb_composite_redirect_window_checked(x, window, XCB_COMPOSITE_REDIRECT_AUTOMATIC);
    check(!xcb_request_check(x, cookie), "redirect");
    GL gl;
    check(epoxy_has_egl_extension(gl.display, "EGL_MESA_image_dma_buf_export"), "Mesa export");
    printf("{\"broker\":\"%s\",\"gl\":\"%s\",\"packet_B\":%zu,\"receipt_B\":%zu}\n",
           glGetString(GL_RENDERER), glGetString(GL_VERSION), sizeof(Packet), sizeof(Receipt));
    fflush(stdout);
    Pool pool;
    char op;
    int n;
    while (scanf(" %c %d", &op, &n) == 2) {
        Packet p{};
        p.start = Clock::now();
        p.action = op;
        p.generation = pool.epoch;
        p.frame = n;
        p.slot = -1;
        p.pane.width = pool.width;
        p.pane.height = height;
        Handles files;
        if (op == 'r') {
            check(n == 0 || (n >= 432 && n <= 688), "pane width");
            p.pane.width = n;
        } else if (op == 'f') {
            check(pool.width && n > 0 && pool.index(n) < 0, "frame number");
            p.slot = pool.index(0);
            if (p.slot < 0 && !overwrite) {
                puts("{\"op\":\"skip\"}");
                fflush(stdout);
                continue;
            }
            if (p.slot < 0) {
                // Deliberate violation, but ordered: wait for a new acquire
                // before drawing again. No concurrent unsynchronised access.
                p.slot = pool.held[0] < pool.held[1] ? 0 : 1;
                p.action = 'w';
            } else pool.held[p.slot] = n;
            capture(x, window, gl, pool.texture[p.slot], p, files);
        } else if (op == 'a' || op == 'p' || op == 'd') {
            p.slot = pool.index(n);
            check(n && p.slot >= 0, "broker lease");
        }
        p.submitted = Clock::now();
        transfer(sock, p, files, true);
        files.clear();
        if (op == 'q') break;
        Receipt ack{};
        check(recv(sock, &ack, sizeof ack, 0) == sizeof ack, "consumer reply");
        auto done = Clock::now();
        if (ack.action == 'a') {
            bool released = pool.release(ack.generation, ack.slot, ack.frame);
            check(released == (op == 'a'), "wrong slot release");
            if (!released) {
                check(ack.slot == 0 && pool.held[0] &&
                      (op == 'o' ? ack.generation < pool.epoch && ack.frame == pool.held[0]
                                 : ack.generation == pool.epoch && ack.frame != pool.held[0]),
                      "replay preconditions");
            }
        } else {
            check(ack.action == p.action && ack.generation == pool.epoch &&
                  ack.slot == p.slot && ack.frame == n, "operation receipt");
        }
        if (op == 'r') pool.reset(n);
        if (op == 'v') continue;
        printf("{\"op\":\"%c\",\"held\":[%d,%d],\"ack\":[%d,%d,%d]",
               p.action, pool.held[0], pool.held[1], ack.generation, ack.slot, ack.frame);
        if (op == 'f') {
            using us = std::chrono::microseconds;
            printf(",\"submit_us\":%ld,\"admit_us\":%ld,\"slot\":%d,\"planes\":%d",
                   long(std::chrono::duration_cast<us>(p.submitted - p.start).count()),
                   long(std::chrono::duration_cast<us>(done - p.start).count()), p.slot, p.pane.count);
            if (p.pane.count) {
                printf(",\"source\":[\"%.4s\",%d,\"%llx\"],\"pane\":[\"%.4s\",%d,\"%llx\",%d]",
                       (char*)&p.source.fourcc, p.source.count, (unsigned long long)p.source.modifier,
                       (char*)&p.pane.fourcc, p.pane.count, (unsigned long long)p.pane.modifier,
                       p.pane.stride[0]);
            }
        }
        puts("}");
        fflush(stdout);
    }
    pool.reset(0);
    xcb_disconnect(x);
}

int main(int argc, char** argv) {
    auto* display = getenv("DISPLAY");
    auto* lab = getenv("GENTRIX_PRIVATE_DISPLAY");
    check(argc == 3 && display && lab && !strcmp(display, lab), "use private runner");
    int pair[2];
    check(!socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, pair), "socketpair");
    pid_t child = fork();
    check(child >= 0, "fork compositor");
    if (!child) {
        close(pair[0]);
        close(STDIN_FILENO);
        receive_loop(pair[1]);
        return 0;
    }
    close(pair[1]);
    broker(pair[0], strtoul(argv[1], nullptr, 10), !strcmp(argv[2], "overwrite"));
    close(pair[0]);
    int status;
    check(waitpid(child, &status, 0) == child && status == 0, "consumer exit");
}
