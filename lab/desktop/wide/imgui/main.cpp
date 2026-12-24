#include "imgui.h"
#include "imgui_impl_glfw.h"
#include "imgui_impl_opengl3.h"
#include <GLFW/glfw3.h>
#include <array>
#include <cstdio>
#include <iostream>
#include <string>
#include <thread>
#include <mutex>
#include <utility>
#include <vector>

static void key(GLFWwindow *, int code, int, int action, int) {
    if (action == GLFW_RELEASE) return;
    const char *command;
    switch (code) {
        case GLFW_KEY_UP: command = "up"; break;
        case GLFW_KEY_DOWN: command = "down"; break;
        case GLFW_KEY_HOME: command = "home"; break;
        case GLFW_KEY_END: command = "end"; break;
        case GLFW_KEY_PAGE_DOWN: command = "pagedown"; break;
        case GLFW_KEY_PAGE_UP: command = "pageup"; break;
        case GLFW_KEY_ENTER: case GLFW_KEY_KP_ENTER: command = "enter"; break;
        case GLFW_KEY_V: command = "v"; break;
        case GLFW_KEY_A: command = "a"; break;
        case GLFW_KEY_S: command = "s"; break;
        case GLFW_KEY_C: command = "c"; break;
        default: return;
    }
    std::puts(command);
    std::fflush(stdout);
}

struct Page {
    std::array<std::string, 17> fields;
    std::vector<unsigned char> rgba;

    void parse(const std::string &line) {
        size_t start = 0;
        for (auto &value : fields) {
            size_t end = line.find('\t', start);
            value.assign(line, start, end - start);
            if (end == std::string::npos) {
                start = line.size();
                break;
            }
            start = end + 1;
        }
        if (fields[16].empty()) fields[16] = "↑↓  Select      PgUp / PgDn  Browse      V  Change view      Enter  Pin selection";
        if (line.size() - start == 320*400*8) {
            rgba.resize(320*400*4);
            auto hex = [](char v) { return v <= '9' ? v - '0' : (v | 32) - 'a' + 10; };
            for (size_t i = 0; i < rgba.size(); ++i)
                rgba[i] = hex(line[start+2*i]) * 16 + hex(line[start+2*i+1]);
        }
    }

    void draw(GLuint texture) const {
        auto *list = ImGui::GetBackgroundDrawList();
        constexpr auto paper = IM_COL32(12,20,17,255);
        auto stripe = [&](int field, float y, float height, ImU32 bg, ImU32 ink) {
            list->AddRectFilled({0,y}, {960,y+height}, bg);
            list->AddText({22,y+height/2-8}, ink, fields[field].c_str());
        };
        stripe(1,0,64,paper,IM_COL32(85,237,157,255));
        stripe(2,64,42,IM_COL32(23,35,30,255),IM_COL32(171,200,187,255));
        int current = std::stoi(fields[0]);
        for (int i = 0; i < 12; ++i)
            stripe(4+i,106+36*i,36,current == i ? IM_COL32(65,229,140,255) : paper,
                current == i ? IM_COL32(8,23,14,255) : IM_COL32(219,232,225,255));
        stripe(3,538,54,IM_COL32(26,32,27,255),IM_COL32(255,214,138,255));
        stripe(16,592,52,paper,IM_COL32(158,198,178,255));
        if (!rgba.empty()) list->AddImage(static_cast<ImTextureID>(texture),{618,122},{938,522});
    }
};

int main(int argc, char **argv) {
    if (argc != 2 || !glfwInit()) return 1;
    glfwWindowHint(GLFW_DECORATED, GLFW_FALSE);
    glfwWindowHint(GLFW_RESIZABLE, GLFW_FALSE);
    GLFWwindow *window = glfwCreateWindow(960,644,"Gentrix · Dear ImGui",nullptr,nullptr);
    if (!window) return 1;
    glfwMakeContextCurrent(window);
    glfwSwapInterval(1);
    glfwSetKeyCallback(window,key);
    ImGui::CreateContext();
    auto &io = ImGui::GetIO();
    io.IniFilename = nullptr;
    if (!io.Fonts->AddFontFromFileTTF(argv[1],16)) return 1;
    ImGui_ImplGlfw_InitForOpenGL(window,true);
    ImGui_ImplOpenGL3_Init();
    GLuint texture;
    glGenTextures(1,&texture);
    glBindTexture(GL_TEXTURE_2D,texture);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
    std::mutex lock;
    Page next, page;
    bool updated = false, closed = false;
    std::thread reader([&] {
        for (std::string line; std::getline(std::cin,line);) {
            Page incoming;
            incoming.parse(line);
            {
                std::lock_guard guard(lock);
                next = std::move(incoming);
                updated = true;
            }
            glfwPostEmptyEvent();
        }
        { std::lock_guard guard(lock); closed = true; }
        glfwPostEmptyEvent();
    });
    for (;;) {
        glfwWaitEvents();
        {
            std::lock_guard guard(lock);
            if (closed) break;
            if (!updated) continue;
            page = std::move(next);
            updated = false;
        }
        if (!page.rgba.empty()) {
            glBindTexture(GL_TEXTURE_2D,texture);
            glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA,320,400,0,GL_RGBA,GL_UNSIGNED_BYTE,page.rgba.data());
        }
        ImGui_ImplOpenGL3_NewFrame();
        ImGui_ImplGlfw_NewFrame();
        ImGui::NewFrame();
        page.draw(texture);
        ImGui::Render();
        ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());
        glfwSwapBuffers(window);
    }
    reader.join();
    glDeleteTextures(1,&texture);
    ImGui_ImplOpenGL3_Shutdown();
    ImGui_ImplGlfw_Shutdown();
    ImGui::DestroyContext();
    glfwDestroyWindow(window);
    glfwTerminate();
}
