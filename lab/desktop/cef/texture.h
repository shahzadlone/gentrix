// The Linux DMA-BUF belongs to CEF only until this callback returns. Import afresh,
// copy to our own FBO and read back for the Rune Pixels control. Not zero-copy.
#pragma once
#define GL_GLEXT_PROTOTYPES
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GL/gl.h>
#include <GL/glext.h>
#include <libdrm/drm_fourcc.h>
#include <vector>

class TextureReader {
    EGLDisplay display = EGL_NO_DISPLAY;
    EGLContext context = EGL_NO_CONTEXT;
    GLuint fbo[2]{}, copy = 0;
    int width = 0, height = 0;
    std::vector<unsigned char> pixels;
    using BindImage = void (*)(GLenum, EGLImage);
    BindImage bind_image = nullptr;

    static void require(bool ok, const char* what) {
        if (!ok) {
            fprintf(stderr, "Texture trial failed: %s (EGL %x)\n", what, eglGetError());
            std::exit(2);
        }
    }
    void init() {
        display = eglGetPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA, nullptr, nullptr);
        require(eglInitialize(display, nullptr, nullptr), "initialize");
        require(eglBindAPI(EGL_OPENGL_API), "bind GL");
        context = eglCreateContext(display, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, nullptr);
        require(context != EGL_NO_CONTEXT, "context");
        require(eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context), "make current");
        fprintf(stderr, "Texture reader: %s\n", glGetString(GL_RENDERER));
        bind_image = reinterpret_cast<BindImage>(eglGetProcAddress("glEGLImageTargetTexture2DOES"));
        require(bind_image, "image target");
        glGenFramebuffers(2, fbo);
        glGenTextures(1, &copy);
    }
public:
    const void* read(const cef_accelerated_paint_info_t& info) {
        if (!context) init();
        auto size = info.extra.coded_size;
        auto rect = info.extra.visible_rect;
        const int w = rect.width, h = rect.height;
        require(w > 0 && h > 0 && w <= 1100 && h <= 480, "visible extent");
        require(info.plane_count >= 1 && info.plane_count <= 4, "plane count");
        require(info.format == CEF_COLOR_TYPE_BGRA_8888 || info.format == CEF_COLOR_TYPE_RGBA_8888, "pixel format");
        const int format = info.format == CEF_COLOR_TYPE_BGRA_8888 ? DRM_FORMAT_ARGB8888 : DRM_FORMAT_ABGR8888;
        std::vector<EGLAttrib> attrs{EGL_WIDTH, size.width, EGL_HEIGHT, size.height, EGL_LINUX_DRM_FOURCC_EXT, format};
        for (int i = 0; i < info.plane_count; ++i) {
            const auto& plane = info.planes[i];
            int fd_key = i == 3 ? EGL_DMA_BUF_PLANE3_FD_EXT : EGL_DMA_BUF_PLANE0_FD_EXT + 3*i;
            attrs.insert(attrs.end(), {fd_key, plane.fd, fd_key+1, EGLAttrib(plane.offset), fd_key+2, plane.stride});
            if (info.modifier != DRM_FORMAT_MOD_INVALID) {
                int lo = EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT + 2*i;
                attrs.insert(attrs.end(), {lo, uint32_t(info.modifier), lo+1, uint32_t(info.modifier >> 32)});
            }
        }
        attrs.push_back(EGL_NONE);
        EGLImage image = eglCreateImage(display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, nullptr, attrs.data());
        require(image != EGL_NO_IMAGE, "DMA-BUF import");
        GLuint guest;
        glGenTextures(1, &guest);
        glBindTexture(GL_TEXTURE_2D, guest);
        bind_image(GL_TEXTURE_2D, image);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, fbo[0]);
        glFramebufferTexture2D(GL_READ_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, guest, 0);
        require(glCheckFramebufferStatus(GL_READ_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE, "guest texture");
        if (width != w || height != h) {
            width = w; height = h;
            pixels.resize(size_t(w)*h*4);
            glBindTexture(GL_TEXTURE_2D, copy);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
        }
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, fbo[1]);
        glFramebufferTexture2D(GL_DRAW_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, copy, 0);
        require(glCheckFramebufferStatus(GL_DRAW_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE, "copy texture");
        glBlitFramebuffer(rect.x, rect.y, rect.x+w, rect.y+h, 0, 0, w, h, GL_COLOR_BUFFER_BIT, GL_NEAREST);
        glFramebufferTexture2D(GL_READ_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, 0, 0);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, fbo[1]);
        glReadPixels(0, 0, w, h, GL_BGRA, GL_UNSIGNED_BYTE, pixels.data());
        glDeleteTextures(1, &guest);
        eglDestroyImage(display, image);
        require(glGetError() == GL_NO_ERROR, "blit/readback");
        return pixels.data();
    }
    ~TextureReader() {
        if (!context) return;
        glDeleteTextures(1, &copy);
        glDeleteFramebuffers(2, fbo);
        eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        eglDestroyContext(display, context);
        eglTerminate(display);
    }
};
