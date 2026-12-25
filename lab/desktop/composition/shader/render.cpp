#include "broker.hpp"
#include "shaders.hpp"

static GLuint program(const char* vertex, const char* fragment) {
    GLuint result = glCreateProgram();
    GLint ok;
    char log[2048];
    for (auto kind : {GL_VERTEX_SHADER, GL_FRAGMENT_SHADER}) {
        GLuint stage = glCreateShader(kind);
        glShaderSource(stage, 1, kind == GL_VERTEX_SHADER ? &vertex : &fragment, nullptr);
        glCompileShader(stage);
        glGetShaderiv(stage, GL_COMPILE_STATUS, &ok);
        if (!ok) {
            glGetShaderInfoLog(stage, sizeof log, nullptr, log);
            fprintf(stderr, "%s\n", log);
            check(false, "shader compile");
        }
        glAttachShader(result, stage);
        glDeleteShader(stage);
    }
    glLinkProgram(result);
    glGetProgramiv(result, GL_LINK_STATUS, &ok);
    if (!ok) {
        glGetProgramInfoLog(result, sizeof log, nullptr, log);
        fprintf(stderr, "%s\n", log);
        check(false, "shader link");
    }
    return result;
}

struct Scene {
    GL gl;
    GLuint warp = program(fullscreen, suction), ribbon = program(fullscreen, trace);
    GLuint shards = program(scatter, ember);
    GLuint src = 0, canvas = 0, vao;
    int width = 0, cw = 0, ch = height + 136, points = 0;
    GLfloat path[24]{};
    std::vector<unsigned char> pixels;

    Scene() {
        glGenVertexArrays(1, &vao);
        glBindVertexArray(vao);
        glDisable(GL_DITHER);
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
        glClearColor(8/255.f, 12/255.f, 22/255.f, 1.f);
        GLint bits;
        glGetQueryiv(GL_TIME_ELAPSED, GL_QUERY_COUNTER_BITS, &bits);
        check(bits > 0, "GPU timer support");
    }
    ~Scene() {
        glDeleteTextures(1, &src);
        glDeleteTextures(1, &canvas);
        glDeleteVertexArrays(1, &vao);
        for (GLuint id : {warp, ribbon, shards}) glDeleteProgram(id);
    }
    void replace(const Format& pane, Handles& fds) {
        check(pane.width % 8 == 0 && pane.height == height, "tile grid");
        gl.acquire(fds);
        glDeleteTextures(1, &src);
        src = gl.import(pane, fds.fd);
        fds.clear();
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        if (width != pane.width) {
            width = pane.width;
            cw = width + 208;
            glDeleteTextures(1, &canvas);
            canvas = gl.allocate(GL_DRAW_FRAMEBUFFER, cw, ch);
            glBindTexture(GL_TEXTURE_2D, src);
            glViewport(0, 0, cw, ch);
        }
        points = 0;
    }
    void draw(char op, int step) {
        glClear(GL_COLOR_BUFFER_BIT);
        if (op == 'x' || op == 'f') return;
        check(src, "missing pane");
        if (op == 'g' || op == 'r' || op == 'p') {
            // Reduced motion: no custom shader, no intermediate draws.
            bool dock = op == 'p';
            int w = dock ? width/8 : width, h = dock ? height/8 : height;
            int x = dock ? width + 128 - w/2 : 32;
            int y = dock ? height + 76 - h/2 : 32;
            glBlitFramebuffer(0, 0, width, height, x, y, x+w, y+h, GL_COLOR_BUFFER_BIT, GL_LINEAR);
            return;
        }
        GLuint effect = op == 's' ? warp : op == 't' ? ribbon : shards;
        glUseProgram(effect);
        glUniform2f(0, width, height);
        if (effect == ribbon) {
            check(step >= 1 && step <= points, "path length");
            glUniform1i(1, step);
            glUniform2fv(2, step, path);
        } else {
            check(step >= 0 && step <= 1000, "animation progress");
            glUniform1f(1, step/1000.f);
        }
        if (effect == shards) {
            check(op == 'd' || op == 'e', "shard mode");
            glUniform1ui(2, op == 'd' ? 7331 : 1919);
            glEnable(GL_BLEND);
            glDrawArraysInstanced(GL_TRIANGLES, 0, 6, width*height/64);
            glDisable(GL_BLEND);
        } else {
            glDrawArrays(GL_TRIANGLES, 0, 3);
        }
        glUseProgram(0);
    }
    void benchmark(char effect) {
        // Queue the batch before collecting anything. No pixel reads in this loop.
        constexpr int n = 72;
        GLuint ids[n];
        glGenQueries(n, ids);
        for (int i = -8; i < n; ++i) {
            int step = (i + n) % n;
            int progress = effect == 't' ? 1 + step % 12 : 1000 * step/(n-1);
            if (i >= 0) glBeginQuery(GL_TIME_ELAPSED, ids[i]);
            draw(effect, progress);
            if (i >= 0) glEndQuery(GL_TIME_ELAPSED);
        }
        printf("{\"ns\":[");
        for (int i = 0; i < n; ++i) {
            GLuint64 ns;
            glGetQueryObjectui64v(ids[i], GL_QUERY_RESULT, &ns);
            printf("%s%llu", i ? "," : "", (unsigned long long)ns);
        }
        glDeleteQueries(n, ids);
        check(glGetError() == GL_NO_ERROR, "elapsed queries");
        puts("]}");
        fflush(stdout);
    }
    void readback() {
        pixels.resize(cw*ch*4);
        gl.attach(GL_READ_FRAMEBUFFER, canvas);
        glReadPixels(0, 0, cw, ch, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
        if (src) gl.attach(GL_READ_FRAMEBUFFER, src);
        check(glGetError() == GL_NO_ERROR, "readback");
        fwrite(pixels.data(), 1, pixels.size(), stdout);
        fflush(stdout);
    }
};

static void composite(int sock) {
    Scene scene;
    int epoch = 1;
    for (;;) {
        Packet p{};
        Handles handles;
        transfer(sock, p, handles, false);
        char op = p.action;
        if (op == 'q') break;
        int value = p.pane.width;
        bool stale = p.generation != epoch;
        if (!stale) {
            if (op == 'v') { scene.readback(); continue; }
            if (op == 'b') { scene.benchmark(value); continue; }
            if (op == 'h') {
                check(scene.points < 12, "path capacity");
                scene.path[2*scene.points] = value / 1000 + .5f;
                scene.path[2*scene.points+1] = value % 1000 + .5f;
                ++scene.points;
            } else {
                if (op == 'g') {
                    check(handles.count == p.pane.count + 1, "plane and fence count");
                    scene.replace(p.pane, handles);
                } else if (op == 'x') {
                    ++epoch;
                    glDeleteTextures(1, &scene.src);
                    scene.src = 0;
                }
                scene.draw(op, value);
                glFinish();
                check(glGetError() == GL_NO_ERROR, "composition");
            }
        }
        printf("{\"epoch\":%d,\"stale\":%s,\"renderer\":\"%s\",\"total_ms\":%.4f,"
               "\"pixmap\":[\"%.4s\",%d,\"%llx\"],\"planes\":%d}\n",
               epoch, stale ? "true" : "false", glGetString(GL_RENDERER), ms(p.start, Clock::now()),
               (char*)&p.source.fourcc, p.source.count, (unsigned long long)p.source.modifier, p.pane.count);
        fflush(stdout);
    }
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
        composite(pair[1]);
        return 0;
    }
    close(pair[1]);
    produce(pair[0], strtoul(argv[1], nullptr, 10));
    close(pair[0]);
    int status;
    check(waitpid(child, &status, 0) == child && status == 0, "compositor exit");
}
