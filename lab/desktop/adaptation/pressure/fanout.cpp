// One crop, two recipients. Reservation precedes delivery: a packet queued on
// a stopped peer's socket counts against that peer, even before its import ACK.
#include "leases.hpp"
#include <sys/prctl.h>

constexpr int fast = 0, slow = 1, both = 3;

struct Fanout {
    Pool pool;
    int owners[slots]{};
    Receipt previous[2]{};
    Peer peer[2];
    GLuint canvas[2]{};
    Packet queued{};
    bool paused = false;
    int serial = 0;

    bool release(int reader, const Receipt& a) {
        int i = a.slot;
        int bit = 1 << reader;
        if (a.action != 'a' || a.generation != pool.epoch || i < 0 || i >= slots ||
            pool.held[i] != a.frame || !(owners[i] & bit)) return false;
        owners[i] &= ~bit;
        if (!owners[i]) check(pool.release(a.generation, i, a.frame), "final owner");
        return true;
    }

    void pause(bool stop) {
        pid_t child = peer[slow].pid;
        int status;
        check(paused != stop && child > 0 && !kill(child, stop ? SIGSTOP : SIGCONT), "signal reader");
        check(waitpid(child, &status, stop ? WUNTRACED : WCONTINUED) == child, "wait reader");
        check(stop ? WIFSTOPPED(status) && WSTOPSIG(status) == SIGSTOP : WIFCONTINUED(status),
              "reader state");
        paused = stop;
        if (!paused && queued.action) {
            peer[slow].ack(queued);
            queued = {};
        }
    }

    void run(uint32_t window, int cap) {
        auto* x = xcb_connect(nullptr, nullptr);
        check(!xcb_connection_has_error(x), "private X");
        auto* c = xcb_composite_query_version_reply(x, xcb_composite_query_version(x, 0, 4), nullptr);
        auto* d = xcb_dri3_query_version_reply(x, xcb_dri3_query_version(x, 1, 2), nullptr);
        check(c && c->minor_version >= 2 && d && d->minor_version >= 2, "Composite/DRI3");
        free(c);
        free(d);
        auto redirect = xcb_composite_redirect_window_checked(x, window, XCB_COMPOSITE_REDIRECT_AUTOMATIC);
        check(!xcb_request_check(x, redirect), "redirect");
        GL gl;
        check(epoxy_has_egl_extension(gl.display, "EGL_MESA_image_dma_buf_export"), "Mesa export");
        pool.reset(width);
        for (int r : {fast, slow}) {
            canvas[r] = gl.allocate(GL_DRAW_FRAMEBUFFER, cw, ch);
            peer[r].start();
        }
        printf("{\"renderer\":\"%s\",\"gl\":\"%s\"}\n", glGetString(GL_RENDERER), glGetString(GL_VERSION));
        fflush(stdout);
        std::vector<unsigned char> bytes(cw * ch * 4);
        char op;
        int r, n;
        while (scanf(" %c %d %d", &op, &r, &n) == 3) {
            check(r == fast || r == slow, "reader id");
            Handles files;
            Packet p{};
            p.action = op;
            p.generation = pool.epoch;
            p.slot = -1;
            const char* result = nullptr;
            if (op == 'q') {
                check(!paused && !owners[0] && !owners[1], "drained");
                for (auto& child : peer) {
                    transfer(child.socket, p, files, true);
                    child.stop(false);
                }
                pool.reset(0);
                glDeleteTextures(2, canvas);
                xcb_disconnect(x);
                return;
            } else if (op == 's' || op == 'c') {
                pause(op == 's');
                result = paused ? "stopped" : "continued";
            } else if (op == 'v') {
                gl.attach(GL_READ_FRAMEBUFFER, canvas[r]);
                glReadPixels(0, 0, cw, ch, GL_RGBA, GL_UNSIGNED_BYTE, bytes.data());
                check(glGetError() == GL_NO_ERROR && fwrite(bytes.data(), 1, bytes.size(), stdout) == bytes.size(), "readback");
                fflush(stdout);
                continue;
            } else if (op == 'f') {
                p.slot = pool.index(0);
                if (p.slot < 0) result = "full";
                else {
                    int outstanding = 0;
                    for (int m : owners) outstanding += !!(m & (1 << slow));
                    int mask = outstanding < cap ? both : 1 << fast;
                    int i = p.slot;
                    p.frame = pool.held[i] = ++serial;
                    owners[i] = mask;
                    p.pane.width = width;
                    p.pane.height = height;
                    capture(x, window, gl, pool.texture[i], p, files);
                    // Send the very same planes and acquire fence to both sockets.
                    for (int k : {fast, slow})
                        if (mask & (1 << k)) transfer(peer[k].socket, p, files, true);
                    peer[fast].ack(p);
                    if (mask == both) {
                        if (paused) {
                            check(!queued.action, "one pending packet");
                            queued = p;
                        } else peer[slow].ack(p);
                    }
                    result = mask == both ? "shared" : "fast";
                }
            } else if (op == 'r') {
                const auto& a = previous[r];
                check(a.action == 'a', "saved release");
                p.slot = a.slot;
                p.frame = a.frame;
                result = release(r, a) ? "released" : "rejected";
            } else {
                int i = pool.index(n);
                check(n > 0 && i >= 0 && (owners[i] & (1 << r)) && !(paused && r == slow), "lease identity");
                p.slot = i;
                p.frame = n;
                transfer(peer[r].socket, p, files, true);
                if (op == 'd') {
                    compose(gl, peer[r], p, canvas[r], true);
                    result = "drawn";
                } else {
                    check(op == 'a', "release action");
                    previous[r] = peer[r].ack(p);
                    result = release(r, previous[r]) ? "released" : "rejected";
                }
            }
            check(glGetError() == GL_NO_ERROR, "broker GL");
            printf("{\"result\":\"%s\",\"serial\":%d,\"slot\":%d,\"planes\":%d,\"pending\":%d,"
                   "\"owners\":[%d,%d],\"held\":[%d,%d]}\n", result, p.frame, p.slot, p.pane.count,
                   queued.frame, owners[0], owners[1], pool.held[0], pool.held[1]);
            fflush(stdout);
        }
        for (auto& child : peer) child.stop(true);
    }
};

int main(int argc, char** argv) {
    auto* display = getenv("DISPLAY");
    auto* lab = getenv("GENTRIX_PRIVATE_DISPLAY");
    check(display && lab && !strcmp(display, lab), "private runner");
    if (argc == 2 && !strcmp(argv[1], "reader")) {
        // A stopped reader must not outlive the broker, including timeout exits.
        check(!prctl(PR_SET_PDEATHSIG, SIGKILL), "reader lifetime");
        reader(STDIN_FILENO);
    } else {
        check(argc == 3 && (!strcmp(argv[2], "1") || !strcmp(argv[2], "2")), "broker arguments");
        Fanout().run(strtoul(argv[1], nullptr, 10), atoi(argv[2]));
    }
}
