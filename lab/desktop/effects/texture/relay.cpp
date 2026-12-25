// A capture broker and a compositor. Only the former has an X connection.
// Private socketpair, same ABI. One frame in flight; the driver waits for the
// compositor's glFinish acknowledgment before issuing another host update.
#include <epoxy/egl.h>
#include <epoxy/gl.h>
#include <drm_fourcc.h>
#include <xcb/composite.h>
#include <xcb/dri3.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

constexpr int left = 224, top = 60, height = 448, border = 8;
constexpr int planes = 4;
using Clock = std::chrono::steady_clock;

static void check(bool ok, const char* step) {
    if (!ok) {
        fprintf(stderr, "texture relay: %s failed\n", step);
        exit(2);
    }
}

struct Format {
    int width = 0, height = 0, fourcc = 0, count = 0;
    int stride[planes]{}, offset[planes]{};
    uint64_t modifier = DRM_FORMAT_MOD_INVALID;
};

// SCM_RIGHTS contains count plane handles and one acquire fence on GPU frames.
// No handles on a CPU frame: send the entire X image immediately after the header.
struct Packet {
    char action;
    int generation;
    Format pane, source;
    Clock::time_point start, submitted;
};

struct Handles {
    int fd[planes + 1]{};
    int count = 0;
    void clear() { while (count) close(fd[--count]); }
    ~Handles() { clear(); }
};

static void transfer(int sock, Packet& p, Handles& handles, bool send) {
    iovec body{&p, sizeof(p)};
    alignas(cmsghdr) char control[CMSG_SPACE(sizeof(handles.fd))]{};
    msghdr msg{};
    msg.msg_iov = &body;
    msg.msg_iovlen = 1;
    if (!send || handles.count) {
        msg.msg_control = control;
        msg.msg_controllen = sizeof(control);
    }
    if (send) {
        if (handles.count) {
            auto* c = CMSG_FIRSTHDR(&msg);
            size_t size = handles.count * sizeof(int);
            c->cmsg_level = SOL_SOCKET;
            c->cmsg_type = SCM_RIGHTS;
            c->cmsg_len = CMSG_LEN(size);
            msg.msg_controllen = CMSG_SPACE(size);
            memcpy(CMSG_DATA(c), handles.fd, size);
        }
        check(sendmsg(sock, &msg, 0) == sizeof(p), "send packet");
    } else {
        auto n = recvmsg(sock, &msg, MSG_WAITALL | MSG_CMSG_CLOEXEC);
        check(n == sizeof(p) && !(msg.msg_flags & MSG_CTRUNC), "receive packet");
        if (auto* c = CMSG_FIRSTHDR(&msg)) {
            check(c->cmsg_level == SOL_SOCKET && c->cmsg_type == SCM_RIGHTS, "ancillary data");
            size_t size = c->cmsg_len - CMSG_LEN(0);
            handles.count = size / sizeof(int);
            memcpy(handles.fd, CMSG_DATA(c), size);
        }
    }
}

struct GL {
    EGLDisplay display = eglGetPlatformDisplayEXT(EGL_PLATFORM_SURFACELESS_MESA, nullptr, nullptr);
    EGLContext context;
    GLuint fbo[2];
    GL() {
        check(eglInitialize(display, nullptr, nullptr) && eglBindAPI(EGL_OPENGL_API), "EGL init");
        context = eglCreateContext(display, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, nullptr);
        check(context && eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context), "surfaceless GL");
        for (auto ext : {"EGL_EXT_image_dma_buf_import_modifiers", "EGL_ANDROID_native_fence_sync"})
            check(epoxy_has_egl_extension(display, ext), ext);
        glGenFramebuffers(2, fbo);
    }
    ~GL() {
        glDeleteFramebuffers(2, fbo);
        eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        eglDestroyContext(display, context);
        eglTerminate(display);
    }
    GLuint attach(GLenum target, GLuint texture) {
        glBindFramebuffer(target, fbo[target == GL_DRAW_FRAMEBUFFER]);
        glFramebufferTexture2D(target, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
        check(glCheckFramebufferStatus(target) == GL_FRAMEBUFFER_COMPLETE, "framebuffer");
        return texture;
    }
    GLuint allocate(GLenum target, int w, int h, const void* pixels = nullptr) {
        GLuint texture;
        glGenTextures(1, &texture);
        glBindTexture(GL_TEXTURE_2D, texture);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_BGRA, GL_UNSIGNED_BYTE, pixels);
        return attach(target, texture);
    }
    GLuint import(const Format& f, const int* fd) {
        EGLAttrib attrs[8 + 10 * planes] = {EGL_WIDTH, f.width, EGL_HEIGHT, f.height,
                                           EGL_LINUX_DRM_FOURCC_EXT, f.fourcc};
        int n = 6;
        for (int i = 0; i < f.count; ++i) {
            int key = i == 3 ? EGL_DMA_BUF_PLANE3_FD_EXT : EGL_DMA_BUF_PLANE0_FD_EXT + i * 3;
            attrs[n++] = key; attrs[n++] = fd[i];
            attrs[n++] = key + 1; attrs[n++] = f.offset[i];
            attrs[n++] = key + 2; attrs[n++] = f.stride[i];
            if (f.modifier != DRM_FORMAT_MOD_INVALID) {
                int lo = EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT + i * 2;
                attrs[n++] = lo; attrs[n++] = uint32_t(f.modifier);
                attrs[n++] = lo + 1; attrs[n++] = uint32_t(f.modifier >> 32);
            }
        }
        attrs[n] = EGL_NONE;
        auto image = eglCreateImage(display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, nullptr, attrs);
        check(image, "import DMA-BUF");
        GLuint texture;
        glGenTextures(1, &texture);
        glBindTexture(GL_TEXTURE_2D, texture);
        glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, image);
        eglDestroyImage(display, image);
        return attach(GL_READ_FRAMEBUFFER, texture);
    }
    void publish(GLuint texture, Format& f, Handles& handles) {
        const EGLAttrib attrs[] = {EGL_GL_TEXTURE_LEVEL, 0, EGL_IMAGE_PRESERVED, EGL_TRUE, EGL_NONE};
        auto image = eglCreateImage(display, context, EGL_GL_TEXTURE_2D,
                                    (EGLClientBuffer)uintptr_t(texture), attrs);
        check(image, "snapshot image");
        EGLuint64KHR modifiers[planes];
        check(eglExportDMABUFImageQueryMESA(display, image, &f.fourcc, &f.count, modifiers)
              && f.count > 0 && f.count <= planes, "snapshot layout");
        f.modifier = modifiers[0];
        check(eglExportDMABUFImageMESA(display, image, handles.fd, f.stride, f.offset), "export pane");
        eglDestroyImage(display, image);
        for (int i = 1; i < f.count; ++i)
            if (handles.fd[i] < 0) handles.fd[i] = dup(handles.fd[0]);
        auto fence = eglCreateSync(display, EGL_SYNC_NATIVE_FENCE_ANDROID, nullptr);
        check(fence, "create release fence");
        glFlush();
        handles.fd[f.count] = eglDupNativeFenceFDANDROID(display, fence);
        check(handles.fd[f.count] >= 0, "export sync_file");
        handles.count = f.count + 1;
        eglDestroySync(display, fence);
    }
    void acquire(Handles& handles) {
        // EGL takes ownership of the sync_file; the image plane fds remain ours.
        EGLAttrib attrs[] = {EGL_SYNC_NATIVE_FENCE_FD_ANDROID, handles.fd[--handles.count], EGL_NONE};
        auto fence = eglCreateSync(display, EGL_SYNC_NATIVE_FENCE_ANDROID, attrs);
        check(fence && eglWaitSync(display, fence, 0), "GPU wait on producer fence");
        eglDestroySync(display, fence);
    }
};

static void snapshot(xcb_connection_t* x, uint32_t window, GL& gl, Packet& p, Handles& handles) {
    // Name afresh after each toolkit presentation. Xwayland/DRI3 -> broker
    // relies on implicit sync. Don't lend a live, mutable desktop to the peer.
    auto pixmap = xcb_generate_id(x);
    xcb_composite_name_window_pixmap(x, window, pixmap);
    auto* r = xcb_dri3_buffers_from_pixmap_reply(x, xcb_dri3_buffers_from_pixmap(x, pixmap), nullptr);
    check(r && r->width == 1344 && r->height == 900 && r->bpp == 32 &&
          (r->depth == 24 || r->depth == 32) && r->nfd > 0 && r->nfd <= planes, "DRI3 window planes");
    Format& s = p.source;
    s.width = r->width; s.height = r->height; s.count = r->nfd;
    s.fourcc = r->depth == 24 ? DRM_FORMAT_XRGB8888 : DRM_FORMAT_ARGB8888;
    s.modifier = r->modifier;
    auto fd = xcb_dri3_buffers_from_pixmap_reply_fds(x, r);
    for (int i = 0; i < r->nfd; ++i) {
        s.stride[i] = xcb_dri3_buffers_from_pixmap_strides(r)[i];
        s.offset[i] = xcb_dri3_buffers_from_pixmap_offsets(r)[i];
    }
    GLuint src = gl.import(s, fd);
    for (int i = 0; i < r->nfd; ++i) close(fd[i]);
    free(r);
    xcb_free_pixmap(x, pixmap);
    int w = p.pane.width;
    GLuint cropped = gl.allocate(GL_DRAW_FRAMEBUFFER, w, height);
    glBlitFramebuffer(left, top, left + w, top + height, 0, 0, w, height, GL_COLOR_BUFFER_BIT, GL_NEAREST);
    gl.publish(cropped, p.pane, handles);
    glDeleteTextures(1, &cropped);
    glDeleteTextures(1, &src);
    check(glGetError() == GL_NO_ERROR, "GPU crop");
}

static void produce(int sock, uint32_t window) {
    auto* x = xcb_connect(nullptr, nullptr);
    check(!xcb_connection_has_error(x), "private X connection");
    auto* c = xcb_composite_query_version_reply(x, xcb_composite_query_version(x, 0, 4), nullptr);
    auto* d = xcb_dri3_query_version_reply(x, xcb_dri3_query_version(x, 1, 2), nullptr);
    check(c && c->minor_version >= 2 && d && d->minor_version >= 2, "Composite/DRI3 1.2");
    free(c); free(d);
    auto cookie = xcb_composite_redirect_window_checked(x, window, XCB_COMPOSITE_REDIRECT_AUTOMATIC);
    check(!xcb_request_check(x, cookie), "redirect toolkit window");
    GL gl;
    check(epoxy_has_egl_extension(gl.display, "EGL_MESA_image_dma_buf_export"), "Mesa export");
    printf("{\"broker\":\"%s\",\"gl\":\"%s\"}\n", glGetString(GL_RENDERER), glGetString(GL_VERSION));
    fflush(stdout);
    Handles retained;
    Packet last{};
    int epoch = 1, width;
    char op;
    while (scanf(" %c %d", &op, &width) == 2) {
        Packet p{};
        p.action = op;
        p.generation = epoch;
        p.start = Clock::now();
        p.pane.width = width;
        p.pane.height = height;
        Handles none;
        xcb_get_image_reply_t* cpu = nullptr;
        if (op == 'g' || op == 'c') check(width >= 432 && width <= 688, "split width");
        if (op == 'g') {
            retained.clear();
            snapshot(x, window, gl, p, retained);
            last = p;
        } else if (op == 'c') {
            auto request = xcb_get_image(x, XCB_IMAGE_FORMAT_Z_PIXMAP, window, left, top, width, height, ~0u);
            cpu = xcb_get_image_reply(x, request, nullptr);
            check(cpu && xcb_get_image_data_length(cpu) == width * height * 4, "XGetImage");
        } else if (op == 'x') {
            ++epoch;
        } else if (op == 'l') {
            // Deliberately replay the old, still valid DMA-BUF and fence after revoke.
            check(retained.count && last.generation < epoch, "late frame setup");
            p.generation = last.generation;
            p.pane = last.pane;
            p.source = last.source;
            p.action = 'g';
        }
        p.submitted = Clock::now();
        transfer(sock, p, p.action == 'g' ? retained : none, true);
        if (cpu) {
            size_t bytes = width * height * 4;
            check(send(sock, xcb_get_image_data(cpu), bytes, 0) == ssize_t(bytes), "send CPU image");
            free(cpu);
        }
        if (op == 'l') retained.clear();
        if (op == 'q') break;
    }
    xcb_disconnect(x);
}

static double ms(Clock::time_point a, Clock::time_point b) {
    return std::chrono::duration<double, std::milli>(b - a).count();
}

static void consume(int sock) {
    GL gl;
    GLuint pane = 0, canvas = 0;
    int w = 0, epoch = 1;
    std::vector<unsigned char> bytes;
    for (;;) {
        Packet p{};
        Handles handles;
        transfer(sock, p, handles, false);
        char op = p.action;
        if (op == 'q') break;
        if (op == 'v') {
            // Only the separate validation commands read back a composed frame.
            int cw = w + 2 * border, ch = height + 2 * border;
            bytes.resize(cw * ch * 4);
            gl.attach(GL_READ_FRAMEBUFFER, canvas);
            glReadPixels(0, 0, cw, ch, GL_RGBA, GL_UNSIGNED_BYTE, bytes.data());
            check(glGetError() == GL_NO_ERROR, "validation readback");
            fwrite(bytes.data(), 1, bytes.size(), stdout);
            fflush(stdout);
            continue;
        }
        bool stale = p.generation != epoch;
        if (op == 'g') check(handles.count == p.pane.count + 1, "plane and fence count");
        if (stale) {
            handles.clear();
        } else if (op == 'x') {
            ++epoch;
            glDeleteTextures(1, &pane);
            pane = 0;
        } else if (op == 'g' || op == 'c') {
            glDeleteTextures(1, &pane);
            w = p.pane.width;
            if (op == 'g') {
                gl.acquire(handles);
                pane = gl.import(p.pane, handles.fd);
                handles.clear();
            } else {
                bytes.resize(w * height * 4);
                check(recv(sock, bytes.data(), bytes.size(), MSG_WAITALL) == ssize_t(bytes.size()), "receive CPU image");
                pane = gl.allocate(GL_READ_FRAMEBUFFER, w, height, bytes.data());
            }
            glDeleteTextures(1, &canvas);
            canvas = gl.allocate(GL_DRAW_FRAMEBUFFER, w + border * 2, height + border * 2);
        }
        if (!stale) {
            glClearColor(0, 0, 0, 1);
            glClear(GL_COLOR_BUFFER_BIT);
            if (pane) {
                gl.attach(GL_READ_FRAMEBUFFER, pane);
                int scale = op == 'p' ? 4 : 1;
                glBlitFramebuffer(0, 0, w, height, border, border, border + w / scale,
                                  border + height / scale, GL_COLOR_BUFFER_BIT, GL_LINEAR);
            }
            glFinish();
            check(glGetError() == GL_NO_ERROR, "compose");
        }
        auto done = Clock::now();
        printf("{\"renderer\":\"%s\",\"broker_ms\":%.4f,\"total_ms\":%.4f,\"epoch\":%d,\"rejected\":%s,"
               "\"source\":[\"%.4s\",%d,\"%llx\"],\"pane\":[\"%.4s\",%d,\"%llx\",%d]}\n",
               glGetString(GL_RENDERER), ms(p.start, p.submitted), ms(p.start, done), epoch,
               stale ? "true" : "false", (char*)&p.source.fourcc, p.source.count,
               (unsigned long long)p.source.modifier, (char*)&p.pane.fourcc, p.pane.count,
               (unsigned long long)p.pane.modifier, p.pane.stride[0]);
        fflush(stdout);
    }
    glDeleteTextures(1, &pane);
    glDeleteTextures(1, &canvas);
}

int main(int argc, char** argv) {
    auto* display = getenv("DISPLAY");
    auto* lab = getenv("GENTRIX_PRIVATE_DISPLAY");
    check(argc == 2 && display && lab && !strcmp(display, lab), "use private runner");
    int pair[2];
    check(!socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair), "socketpair");
    pid_t child = fork();
    check(child >= 0, "fork compositor");
    if (!child) {
        close(pair[0]);
        close(STDIN_FILENO);
        consume(pair[1]);
        return 0;
    }
    close(pair[1]);
    produce(pair[0], strtoul(argv[1], nullptr, 10));
    close(pair[0]);
    int status;
    check(waitpid(child, &status, 0) == child && status == 0, "compositor exit");
}
