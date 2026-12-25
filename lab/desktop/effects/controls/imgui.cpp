#include "imgui.h"
#include "imgui_impl_glfw.h"
#include "imgui_impl_opengl3.h"
#include "misc/cpp/imgui_stdlib.h"
#include <GLFW/glfw3.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <string_view>

constexpr ImU32 mint = IM_COL32(65, 229, 140, 255);
constexpr ImU32 ink = IM_COL32(234, 248, 244, 255);

struct Motion {
    float position = 0, from = 0, target = 0;
    double start = 0;
    const bool reduce;

    bool update(bool filled, double now) {
        const float next = filled ? 1.f : 0.f;
        if (next != target) {
            target = next;
            from = position;
            start = now;
        }
        if (position == target) return false;
        const float t = reduce ? 1.f : std::min(1.f, float((now - start) / 0.45));
        position = t == 1 ? target : from + (target - from) * t * t * (3 - 2 * t);
        return t < 1;
    }
};

static void card(ImDrawList* draw, ImFont* regular, ImFont* bold) {
    for (float i = 12; i > 0; i -= 2)
        draw->AddRectFilled({48-i, 57-i}, {792+i, 381+i}, IM_COL32(0, 0, 0, 24), 22+i);
    draw->AddRectFilled({48, 48}, {792, 372}, IM_COL32(16, 31, 35, 255), 22);
    draw->AddRect({48, 48}, {792, 372}, IM_COL32(49, 83, 78, 255), 22);
    draw->AddText(bold, 30, {90, 78}, ink, "Gentrix");
    draw->AddText(regular, 22, {218, 84}, IM_COL32(153, 183, 180, 255), "/  Dear ImGui");
    draw->AddRectFilled({652, 78}, {750, 110}, IM_COL32(24, 61, 52, 255), 16);
    draw->AddCircleFilled({672, 94}, 4, mint);
    draw->AddText(bold, 16, {685, 86}, mint, "Ready");
    draw->AddLine({90, 131}, {750, 131}, IM_COL32(40, 64, 66, 255));
    draw->AddText(bold, 20, {90, 156}, ink, "Message");
}

int main(int argc, char** argv) {
    if (argc != 3 && argc != 5) {
        std::fprintf(stderr, "usage: %s regular.ttf bold.ttf [fallback.ttc face-index]\n", argv[0]);
        return 1;
    }
    glfwInitHint(GLFW_PLATFORM, GLFW_PLATFORM_X11);
    if (!glfwInit()) return 1;
    glfwWindowHint(GLFW_DECORATED, GLFW_FALSE);
    glfwWindowHint(GLFW_RESIZABLE, GLFW_FALSE);
    auto* window = glfwCreateWindow(840, 420, "Gentrix / Dear ImGui", nullptr, nullptr);
    if (!window) {
        glfwTerminate();
        return 1;
    }
    glfwMakeContextCurrent(window);
    glfwSwapInterval(0);
    IMGUI_CHECKVERSION();
    ImGui::CreateContext();
    auto& io = ImGui::GetIO();
    io.IniFilename = nullptr;
    auto* regular = io.Fonts->AddFontFromFileTTF(argv[1], 22);
    if (argc == 5) {
        ImFontConfig fallback;
        fallback.MergeMode = true;
        fallback.FontNo = std::atoi(argv[4]);
        io.Fonts->AddFontFromFileTTF(argv[3], 22, &fallback);
    }
    auto* bold = io.Fonts->AddFontFromFileTTF(argv[2], 20);
    auto& style = ImGui::GetStyle();
    style.WindowPadding = {0, 0};
    style.WindowBorderSize = 0;
    style.FramePadding = {18, 18};
    style.FrameRounding = 11;
    style.Colors[ImGuiCol_FrameBg] = ImColor(8, 20, 23);
    style.Colors[ImGuiCol_Text] = ImColor(ink);
    style.Colors[ImGuiCol_TextSelectedBg] = ImColor(35, 98, 82);
    ImGui_ImplGlfw_InitForOpenGL(window, true);
    ImGui_ImplOpenGL3_Init();

    std::string message;
    const char* reduce = std::getenv("GENTRIX_REDUCE");
    Motion motion{.reduce = reduce && std::string_view(reduce) == "1"};
    glfwPollEvents();
    while (!glfwWindowShouldClose(window)) {
        const double now = glfwGetTime();
        ImGui_ImplOpenGL3_NewFrame();
        ImGui_ImplGlfw_NewFrame();
        ImGui::NewFrame();
        ImGui::SetNextWindowPos({0, 0});
        ImGui::SetNextWindowSize({840, 420});
        ImGui::Begin("Gentrix", nullptr, ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove |
                     ImGuiWindowFlags_NoBackground | ImGuiWindowFlags_NoSavedSettings);
        auto* draw = ImGui::GetWindowDrawList();
        card(draw, regular, bold);
        ImGui::SetCursorPos({90, 190});
        ImGui::SetNextItemWidth(660);
        ImGui::PushFont(regular, 22);
        if (ImGui::InputText("##Message", &message)) {
            std::printf("EDIT:%s\n", message.c_str());
            std::fflush(stdout);
        }
        const bool active = ImGui::IsItemActive();
        ImGui::PopFont();
        draw->AddRect({90, 190}, {750, 248}, active ? mint : IM_COL32(73, 141, 121, 255), 11);
        const bool moving = motion.update(!message.empty(), now);
        const ImVec2 thumb{110 + 620 * motion.position, 312};
        draw->AddRectFilled({100, 309}, {740, 315}, IM_COL32(41, 57, 64, 255), 3);
        for (float radius = 20; radius > 10; radius -= 2)
            draw->AddCircleFilled(thumb, radius, IM_COL32(65, 229, 140, 18));
        draw->AddCircleFilled(thumb, 10, mint);
        ImGui::End();
        ImGui::Render();
        glViewport(0, 0, 840, 420);
        glClearColor(7.f/255, 13.f/255, 16.f/255, 1);
        glClear(GL_COLOR_BUFFER_BIT);
        ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());
        glfwSwapBuffers(window);
        // A focused InputText still needs frames for key repeat and its blinking caret.
        if (moving || active) {
            const double remaining = (moving ? 1.0/60 : 1.0/30) - (glfwGetTime() - now);
            if (remaining > 0) glfwWaitEventsTimeout(remaining);
            else glfwPollEvents();
        } else {
            glfwWaitEvents();
        }
    }
    ImGui_ImplOpenGL3_Shutdown();
    ImGui_ImplGlfw_Shutdown();
    ImGui::DestroyContext();
    glfwDestroyWindow(window);
    glfwTerminate();
}
