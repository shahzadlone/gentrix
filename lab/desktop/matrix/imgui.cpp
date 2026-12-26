#include "imgui.h"
#include "imgui_impl_glfw.h"
#include "imgui_impl_opengl3.h"
#include <GLFW/glfw3.h>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

constexpr int rail = 224, workspace = 1120, paneHeight = 448;
constexpr ImU32 mint = IM_COL32(65,229,140,255), ink = IM_COL32(219,232,225,255),
    muted = IM_COL32(152,181,167,255), edge = IM_COL32(40,64,53,255),
    paper = IM_COL32(12,21,18,255), header = IM_COL32(16,27,23,255);

static void key(GLFWwindow *, int code, int, int action, int) {
    if (action == GLFW_RELEASE) return;
    const char *command;
    char single[2] = {};
    if (code >= GLFW_KEY_A && code <= GLFW_KEY_Z) {
        single[0] = 'a' + code - GLFW_KEY_A;
        command = single;
    } else if (code >= GLFW_KEY_1 && code <= GLFW_KEY_4) {
        single[0] = '1' + code - GLFW_KEY_1;
        command = single;
    } else switch (code) {
        case GLFW_KEY_TAB: command = "tab"; break;
        case GLFW_KEY_LEFT: command = "left"; break;
        case GLFW_KEY_RIGHT: command = "right"; break;
        case GLFW_KEY_UP: command = "up"; break;
        case GLFW_KEY_DOWN: command = "down"; break;
        case GLFW_KEY_F8: command = "f8"; break;
        case GLFW_KEY_F9: command = "f9"; break;
        case GLFW_KEY_BACKSPACE: command = "backspace"; break;
        case GLFW_KEY_ENTER: case GLFW_KEY_KP_ENTER: command = "enter"; break;
        case GLFW_KEY_SPACE: command = "space"; break;
        default: return;
    }
    std::puts(command);
    std::fflush(stdout);
}

struct Frame {
    std::string line;
    std::array<size_t, 46> starts{};
    std::vector<unsigned char> images[2];
    int split = 0;

    const char *operator[](int i) const { return line.c_str() + starts[i]; }
    int width(int side) const { return side ? workspace - split : split; }

    bool read() {
        if (!std::getline(std::cin, line)) return false;
        for (size_t i = 1; i < starts.size(); ++i) {
            auto tab = line.find('\t', starts[i-1]);
            if (tab == std::string::npos) return false;
            line[tab] = '\0';
            starts[i] = tab + 1;
        }
        split = std::atoi((*this)[1]);
        const int flags = std::atoi((*this)[45]);
        for (int side = 0; side < 2; ++side) {
            auto &rgba = images[side];
            if (flags & (1 << side)) {
                rgba.resize(width(side) * paneHeight * 4);
                if (!std::cin.read(reinterpret_cast<char *>(rgba.data()), rgba.size())) return false;
            } else {
                rgba.clear();
            }
        }
        return true;
    }
};

struct Texture {
    GLuint id;
    int width = 0;

    void upload(int w, const unsigned char *pixels) {
        glBindTexture(GL_TEXTURE_2D, id);
        if (width != w) {
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, paneHeight, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
            width = w;
        } else {
            glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, w, paneHeight, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
        }
    }
};

struct Desk {
    ImFont *body, *bold, *mono;
    Texture textures[2];

    void draw(const Frame &f) {
        auto *list = ImGui::GetBackgroundDrawList();
        auto label = [&](ImFont *font, float size, float x, float y, ImU32 color, const char *text) {
            list->AddText(font, size, {x,y}, color, text);
        };
        list->AddRectFilled({0,0}, {rail,900}, paper);
        list->PushClipRect({0,0}, {rail-8,900});
        label(bold,22,20,20,mint,"Gentrix");
        label(bold,12,20,88,muted,"SPACES");
        label(body,15,20,120,ink,"Laptop");
        list->AddRectFilled({14,149}, {210,187}, mint, 6);
        label(bold,15,36,160,paper,"Ridgeline");
        label(bold,12,20,227,muted,"AGENTS");
        for (int i = 0; i < 4; ++i) label(body,14,20,262+40*i,ink,f[4+i]);
        label(body,14,20,862,muted,"F9   Rebind");
        list->PopClipRect();
        list->AddRectFilled({rail-1,0}, {rail,900}, edge);

        list->AddRectFilled({rail,0}, {1344,60}, header);
        list->PushClipRect({rail,0}, {784,60});
        label(bold,19,244,20,ink,f[2]);
        list->PopClipRect();
        list->PushClipRect({800,0}, {1288,60});
        label(body,15,800,22,muted,f[3]);
        list->PopClipRect();
        list->AddRectFilled({1304,16}, {1328,40}, f[0][0] == '1' ? mint : IM_COL32(118,183,255,255));

        for (int side = 0; side < 2; ++side) {
            const float x = rail + (side ? f.split : 0), end = x + f.width(side);
            if (!f.images[side].empty()) {
                auto &texture = textures[side];
                texture.upload(f.width(side), f.images[side].data());
                list->AddImage(static_cast<ImTextureID>(texture.id), {x,60}, {end,508});
                continue;
            }
            list->AddRectFilled({x,60}, {end,508}, side ? paper : IM_COL32(16,25,22,255));
            list->AddRectFilled({x,60}, {end,63}, mint);
            if (side) list->AddRectFilled({x,60}, {x+1,508}, edge);
            else if (!f.images[1].empty()) list->AddRectFilled({end-1,60}, {end,508}, edge);
            list->PushClipRect({x,63}, {end-8,508});
            int title = side ? 19 : 8;
            label(bold,17,x+16,82,mint,f[title]);
            for (int i = 0; i < 10; ++i)
                label(body,15,x+16,127+37*i,i == 0 || i == 5 ? mint : ink,f[title+1+i]);
            list->PopClipRect();
        }

        list->AddRectFilled({rail,508}, {1344,900}, IM_COL32(8,14,12,255));
        list->PushClipRect({rail,508}, {1336,900});
        label(bold,16,244,522,mint,f[30]);
        for (int i = 0; i < 14; ++i) label(mono,14,244,552+21*i,ink,f[31+i]);
        list->AddRectFilled({rail,857}, {1336,858}, edge);
        label(body,14,244,871,muted,"1/2  Session      3/4  Vim / Codex      Enter  View      ← →  Resize      F8  Park");
        list->PopClipRect();
    }
};

int main(int argc, char **argv) {
    if (argc != 4 || !glfwInit()) return 1;
    glfwWindowHint(GLFW_DECORATED, GLFW_FALSE);
    glfwWindowHint(GLFW_RESIZABLE, GLFW_FALSE);
    GLFWwindow *window = glfwCreateWindow(1344, 900, "Gentrix · Dear ImGui", nullptr, nullptr);
    if (!window) return 1;
    glfwSetWindowPos(window, 0, 0);
    glfwMakeContextCurrent(window);
    glfwSwapInterval(1);
    glfwSetKeyCallback(window, key);
    glfwSetMouseButtonCallback(window, [](GLFWwindow *source, int button, int action, int) {
        if (button != GLFW_MOUSE_BUTTON_LEFT || action != GLFW_PRESS) return;
        double x, y;
        glfwGetCursorPos(source, &x, &y);
        std::printf("click %d %d\n", int(x), int(y));
        std::fflush(stdout);
    });
    ImGui::CreateContext();
    auto &io = ImGui::GetIO();
    io.IniFilename = nullptr;
    Desk desk{io.Fonts->AddFontFromFileTTF(argv[1], 15), io.Fonts->AddFontFromFileTTF(argv[2], 17),
              io.Fonts->AddFontFromFileTTF(argv[3], 14), {}};
    if (!desk.body || !desk.bold || !desk.mono) return 1;
    ImGui_ImplGlfw_InitForOpenGL(window, true);
    ImGui_ImplOpenGL3_Init();
    for (auto &texture : desk.textures) glGenTextures(1, &texture.id);

    // Keep the byte reader off the GL thread and hand over only complete frames.
#ifdef _WIN32
    if (_setmode(_fileno(stdin), _O_BINARY) == -1) return 1;
#endif
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::mutex lock;
    Frame next, current;
    bool pending = false, closed = false;
    std::thread reader([&] {
        Frame incoming;
        while (incoming.read()) {
            {
                std::lock_guard guard(lock);
                std::swap(next, incoming);
                pending = true;
            }
            glfwPostEmptyEvent();
        }
        { std::lock_guard guard(lock); closed = true; }
        glfwPostEmptyEvent();
    });
    for (;;) {
        bool done;
        {
            std::lock_guard guard(lock);
            if (closed && !pending) break;
            done = pending;
            if (pending) {
                std::swap(current, next);
                pending = false;
            }
        }
        if (!done) {
            glfwWaitEvents();
            continue;
        }
        glfwPollEvents();
        ImGui_ImplOpenGL3_NewFrame();
        ImGui_ImplGlfw_NewFrame();
        ImGui::NewFrame();
        desk.draw(current);
        ImGui::Render();
        ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());
        glfwSwapBuffers(window);
    }
    reader.join();
    for (auto &texture : desk.textures) glDeleteTextures(1, &texture.id);
    ImGui_ImplOpenGL3_Shutdown();
    ImGui_ImplGlfw_Shutdown();
    ImGui::DestroyContext();
    glfwDestroyWindow(window);
    glfwTerminate();
}
