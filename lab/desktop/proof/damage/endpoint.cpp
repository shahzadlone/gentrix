// One trusted, blocking input stream per trial. A complete transaction updates
// both retained planes or neither. No graphics code runs on the input thread.
#include <algorithm>
#include <arpa/inet.h>
#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <sys/socket.h>
#include <sys/uio.h>
#include <unistd.h>
#include <utility>
#include <zlib.h>
#ifdef DIRECT
#include <dlfcn.h>
#endif
#ifdef TEXTURES
#include <GL/gl.h>
#include <mutex>
#endif

namespace {
constexpr unsigned height = 448, width = 1120, bytes = width * height * 4;
#ifdef TEXTURES
std::mutex frame;
#endif
struct Box {
    unsigned x, y, w, h;
    const unsigned char *data;
};
struct Update {
    unsigned tick, base, count;
    Box boxes[3];
};
struct Cursor {
    const unsigned char *p, *end;
    const unsigned char *take(size_t n) {
        if (n > size_t(end - p))
            throw 1;
        p += n;
        return p - n;
    }
    unsigned byte() { return *take(1); }
    unsigned word() {
        auto q = take(2);
        return q[0] * 256 + q[1];
    }
};

// Read into dedicated staging; never touch committed storage on short input.
bool fill(void *dst, size_t size) {
    auto p = static_cast<unsigned char *>(dst);
    while (size) {
        auto n = recv(0, p, size, 0);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return false;
        size -= n;
        p += n;
    }
    return true;
}

struct Receiver {
    unsigned char staging[bytes + 4096], pixels[bytes];
    unsigned gen, split, ticks[2], blocked, wire, copied, delivered, text;
    const unsigned char *header;
    Update dirty[2];

    unsigned commit(Cursor cur) {
        auto epoch = cur.byte(), left = cur.word(), mask = cur.byte();
        if (left < 432 || left > 688 || !mask || mask > 3)
            return 2;
        if (epoch < gen || (epoch == gen && left != split))
            return 3;
        auto len = cur.word();
        auto line = cur.take(len);
        if (!len || len > 2048 || line[len - 1] != '\n')
            return 2;
        Update pending[2]{};
        for (unsigned i = 0; i < 2; ++i) {
            if (!(mask & (1u << i)))
                continue;
            auto w = i ? width - left : left;
            if (cur.byte() != i || cur.byte() != epoch || cur.word() != w || cur.word() != height)
                return 2;
            auto &u = pending[i];
            u.tick = cur.word();
            u.base = cur.word();
            u.count = cur.byte();
            if (!u.tick || u.count > 3 || bool(u.count) != bool(u.base) ||
                (u.base && u.tick != u.base + 1))
                return 2;
            for (unsigned j = 0; j < std::max(u.count, 1u); ++j) {
                unsigned x = 0, y = 0, r = w, b = height;
                if (u.count) {
                    x = cur.word();
                    y = cur.word();
                    r = cur.word();
                    b = cur.word();
                    if (x >= r || r > w || y >= b || b > height)
                        return 2;
                }
                u.boxes[j] = {x, y, r - x, b - y, cur.take((r - x) * (b - y) * 4)};
            }
        }
        if (cur.p != cur.end)
            return 2;
        if (epoch > gen) {
            if (mask != 3 || pending[0].base || pending[1].base)
                return 4;
            blocked = 0;
        } else {
            for (unsigned i = 0; i < 2; ++i) {
                const auto &u = pending[i];
                if (!u.tick)
                    continue;
                if (u.tick < ticks[i])
                    return 5;
                if (u.tick == ticks[i]) {
                    // Full-pair control can repeat a quiet side, but may not
                    // rewrite it, replay both sides or erase a repair request.
                    const auto &peer = pending[1 - i];
                    if (u.base || peer.base || peer.tick <= ticks[1 - i] || (blocked & (1u << i)))
                        return 5;
                    auto *prior = pixels + (i ? left * height * 4 : 0);
                    if (std::memcmp(prior, u.boxes[0].data, (i ? width - left : left) * height * 4))
                        return 5;
                }
                if (!u.base)
                    continue;
                if (blocked & (1u << i))
                    return 6;
                if (u.base != ticks[i]) {
                    blocked |= 1u << i;
                    return 7;
                }
            }
        }
#ifdef TEXTURES
        std::lock_guard guard(frame);
#endif
        gen = epoch;
        split = left;
        text = len;
        header = line;
        for (unsigned i = 0; i < 2; ++i) {
            auto &u = dirty[i] = pending[i];
            if (!u.tick)
                continue;
            ticks[i] = u.tick;
            blocked &= ~(1u << i);
            auto *start = pixels + (i ? left * height * 4 : 0);
            auto stride = 4 * (i ? width - left : left);
            if (!u.count) {
                std::memcpy(start, u.boxes[0].data, height * stride);
                copied += height * stride;
            }
            for (unsigned j = 0; j < u.count; ++j) {
                auto &b = u.boxes[j];
                for (unsigned row = 0; row < b.h; ++row) {
                    std::memcpy(start + (b.y + row) * stride + b.x * 4, b.data + row * b.w * 4,
                                b.w * 4);
                    copied += b.w * 4;
                }
            }
        }
        return 0;
    }

    void reply(unsigned code) {
        unsigned mid = split * height * 4;
        uint32_t ack[] = {code,
                          wire,
                          copied,
                          delivered,
                          gen,
                          split,
                          ticks[0],
                          ticks[1],
                          uint32_t(crc32(0, pixels, mid)),
                          uint32_t(crc32(0, pixels + mid, bytes - mid))};
        for (auto &v : ack)
            v = htonl(v);
        if (send(0, ack, sizeof ack, MSG_NOSIGNAL) != sizeof ack)
            _exit(71);
    }

    bool next() {
        uint32_t len;
        while (fill(&len, sizeof len)) {
            auto n = ntohl(len);
            if (n > sizeof staging || !fill(staging, n))
                return false;
            wire = n + sizeof len;
            copied = delivered = 0;
            unsigned code;
            try {
                code = commit({staging, staging + n});
            } catch (int) {
                code = 1;
            }
            if (!code)
                return true;
            reply(code);
        }
        return false;
    }
} rx;

#ifdef DIRECT
// Only the packaged process with the inherited lab stream loads this adapter.
// A single blocking stdin reader is required. GUI notifier clients use the proxy.
pid_t owner;
__attribute__((constructor)) void setup() {
    owner = getpid();
    unsetenv("LD_PRELOAD");
}
size_t remaining;
ssize_t supply(const iovec *iov, int count) {
    size_t written = 0;
    for (int i = 0; i < count; ++i) {
        auto cap = iov[i].iov_len;
        if (!cap)
            continue;
        if (!remaining) {
            if (!rx.next())
                return 0;
            remaining = bytes + rx.text;
        }
        auto *dst = static_cast<unsigned char *>(iov[i].iov_base);
        while (cap && remaining) {
            bool header = remaining > bytes;
            auto n = std::min(cap, header ? remaining - bytes : remaining);
            std::memcpy(dst, header ? rx.header + rx.delivered : rx.pixels + (bytes - remaining),
                        n);
            cap -= n;
            remaining -= n;
            written += n;
            rx.delivered += n;
            dst += n;
        }
        if (!remaining) {
            rx.reply(0);
            break;
        }
    }
    return written;
}
#endif
} // namespace

#ifdef DIRECT
extern "C" ssize_t read(int fd, void *dst, size_t size) {
    if (fd == 0 && getpid() == owner) {
        iovec out{dst, size};
        return supply(&out, 1);
    }
    static auto original = reinterpret_cast<decltype(&read)>(dlsym(RTLD_NEXT, "read"));
    return original(fd, dst, size);
}
extern "C" ssize_t readv(int fd, const iovec *out, int count) {
    if (fd == 0 && getpid() == owner)
        return supply(out, count);
    static auto original = reinterpret_cast<decltype(&readv)>(dlsym(RTLD_NEXT, "readv"));
    return original(fd, out, count);
}

#ifdef TEXTURES
// ImGui control only. This desk draws L then R once for each complete pair.
// The producer waits for both calls and the matching root before sending again.
namespace {
unsigned side;
using Image = decltype(&glTexImage2D);
using Sub = decltype(&glTexSubImage2D);
auto sub = reinterpret_cast<Sub>(dlsym(RTLD_NEXT, "glTexSubImage2D"));

void report(unsigned n, unsigned requests) {
    uint32_t stats[] = {htonl(side), htonl(n), htonl(requests), htonl(glGetError())};
    if (write(1, stats, sizeof stats) != sizeof stats)
        _exit(72);
    side ^= 1;
}
} // namespace
extern "C" void glTexImage2D(GLenum target, GLint level, GLint internal, GLsizei w, GLsizei h,
                             GLint border, GLenum format, GLenum type, const void *data) {
    static auto image = reinterpret_cast<Image>(dlsym(RTLD_NEXT, "glTexImage2D"));
    image(target, level, internal, w, h, border, format, type, data);
    if (target == GL_TEXTURE_2D && h == height && w >= 432 && w <= 688 && format == GL_RGBA &&
        type == GL_UNSIGNED_BYTE)
        report(w * h * 4, 1);
}
extern "C" void glTexSubImage2D(GLenum target, GLint level, GLint x, GLint y, GLsizei w, GLsizei h,
                                GLenum format, GLenum type, const void *data) {
    if (target != GL_TEXTURE_2D || h != height || w < 432 || w > 688 || format != GL_RGBA ||
        type != GL_UNSIGNED_BYTE)
        return sub(target, level, x, y, w, h, format, type, data);
    std::lock_guard guard(frame);
    const auto &u = rx.dirty[side];
    if (!u.tick)
        return report(0, 0);
    if (!u.count) {
        sub(target, level, x, y, w, h, format, type, data);
        return report(w * h * 4, 1);
    }
    GLint saved;
    glGetIntegerv(GL_UNPACK_ROW_LENGTH, &saved);
    glPixelStorei(GL_UNPACK_ROW_LENGTH, w);
    unsigned total = 0;
    for (unsigned j = 0; j < u.count; ++j) {
        auto b = u.boxes[j];
        auto start = static_cast<const unsigned char *>(data) + (b.y * w + b.x) * 4;
        sub(target, level, b.x, b.y, b.w, b.h, format, type, start);
        total += b.w * b.h * 4;
    }
    glPixelStorei(GL_UNPACK_ROW_LENGTH, saved);
    report(total, u.count);
}
#endif
#else
int main() {
    while (rx.next()) {
        for (auto [data, len] : {std::pair{rx.header, rx.text},
                                 std::pair{static_cast<const unsigned char *>(rx.pixels), bytes}}) {
            while (len) {
                auto n = write(1, data, len);
                if (n < 0 && errno == EINTR)
                    continue;
                if (n <= 0)
                    return 1;
                data += n;
                len -= n;
                rx.delivered += n;
            }
        }
        rx.reply(0);
    }
}
#endif
