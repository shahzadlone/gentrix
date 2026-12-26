#include "imgui.h"
#include "imgui_internal.h"
#include "imgui_impl_glfw.h"
#include "imgui_impl_opengl3.h"
#include <GLFW/glfw3.h>
#include <cstdio>

constexpr ImU32 rgb(unsigned value) {
    return IM_COL32(value >> 16, (value >> 8) & 255, value & 255, 255);
}
constexpr auto paper = rgb(0x0d1110), panel = rgb(0x161c1a), edge = rgb(0x303b36),
               ink = rgb(0xf3f7f5), muted = rgb(0xa0b1a9), gray = rgb(0x52615b);

// ImGui's stb loader sizes by ascent minus descent, not the em square.
constexpr float notoLineHeight = 1.362f;

struct Desk {
    ImFont *body, *bold, *mono;
    bool iris = false, inbox = false, wide = false, parked = false, second = false;
    int index = 0;

    bool button(float x, float y, float w, float h, const char *title, ImU32 color) {
        ImGui::SetCursorPos({x, y});
        ImGui::PushStyleColor(ImGuiCol_Text, color);
        const bool hit = ImGui::Button(title, {w, h});
        ImGui::PopStyleColor();
        return hit;
    }

    bool draw() {
        ImGui::SetNextWindowPos({0, 0});
        ImGui::SetNextWindowSize({1000, 640});
        ImGui::Begin("Gentrix", nullptr, ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove |
                     ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoScrollWithMouse);
        auto *list = ImGui::GetWindowDrawList();
        auto box = [&](float x, float y, float w, float h, ImU32 color, float r = 0) {
            list->AddRectFilled({x, y}, {x+w, y+h}, color, r);
        };
        auto label = [&](float x, float cy, const char *s, ImFont *font, float size, ImU32 color) {
            const float height = size * notoLineHeight;
            list->AddText(font, height, {x, cy-height/2}, color, s);
        };
        const auto accent = iris ? rgb(0xbc92ff) : rgb(0x45e594);
        const auto selection = iris ? rgb(0x322741) : rgb(0x18372a);
        box(0, 0, 219, 640, panel);
        box(219, 0, 1, 640, edge);
        box(22, 28, 8, 16, accent, 2);
        box(34, 21, 8, 23, accent, 2);
        label(54, 34, "Gentrix", bold, 23, ink);
        label(22, 83, "SPACES", bold, 12, muted);
        label(22, 115, "Laptop", body, 14, muted);
        box(14, 134, 191, 36, accent, 6);
        label(42, 152, "Gentrix", bold, 15, paper);
        label(22, 201, "Studio", body, 14, muted);
        label(42, 236, "DefraDB", bold, 15, ink);
        box(18, 275, 183, 1, edge);
        label(22, 320, "AGENTS", bold, 12, muted);
        if (inbox) {
            box(14, 355, 191, 73, selection, 6);
            label(26, 377, "Codex needs you", bold, 15, accent);
            label(26, 405, "Gents  /  Laptop", body, 14, ink);
            label(26, 457, "OMP is ready", body, 14, muted);
        } else {
            label(22, 373, "Gents", bold, 16, ink);
            box(29, 393, 1, 62, gray);
            box(30, 414, 12, 1, gray);
            box(30, 454, 12, 1, gray);
            label(54, 414, "Codex", body, 15, ink);
            label(54, 454, "OMP", body, 15, ink);
            box(179, 410, 8, 8, accent, 4);
        }
        box(22, 589, 8, 8, accent, 4);
        label(41, 593, "Local session", body, 14, muted);

        box(246, 25, wide ? 25 : 18, 21, accent, 3);
        box(wide ? 275 : 268, 25, wide ? 11 : 18, 21, gray, 3);
        label(303, 36, "Design", bold, 16, accent);
        label(414, 36, "Review", body, 16, muted);
        box(220, 71, 780, 1, edge);
        box(246, 69, 119, 3, accent);
        if (parked) {
            box(248, 182, 724, 202, panel, 10);
            label(280, 223, "PARKED TABS", bold, 12, accent);
            label(280, 270, "Design", bold, 25, ink);
            label(280, 318, "Terminal and Gents are parked together.", body, 16, muted);
        } else {
            const float x = wide ? 750 : 610;
            box(x, 72, 1000-x, 473, panel);
            box(x, 72, 1, 473, edge);
            box(220, 131, 780, 1, edge);
            label(244, 102, "01", mono, 14, accent);
            label(278, 102, "Terminal", bold, 17, ink);
            label(244, 180, "$ cargo test", mono, 17, ink);
            label(244, 222, "running 32 tests", mono, 15, muted);
            label(244, 253, "32 passed", mono, 16, accent);
            label(244, 300, "$ _", mono, 17, ink);
            box(second ? 286 : 276, 291, 9, 20, accent);
            label(x+23, 102, "02", mono, 14, accent);
            label(x+57, 102, "Gents", bold, 17, ink);
            label(x+23, 178, "CODEX", bold, 12, accent);
            label(x+23, 213, "Review the change", bold, 18, ink);
            label(x+23, 242, "Two checks are ready.", body, 14, muted);
            for (int i = 0; i < 2; ++i) {
                const float y = 280 + 54*i;
                bool selected = i == second;
                box(x+19, y, 962-x, 44, selected ? selection : paper, 5);
                if (selected) box(x+19, y+7, 3, 30, accent);
                label(x+36, y+22, i ? "Test results" : "File changes", bold, 14,
                      selected ? accent : muted);
            }
        }
        box(220, 545, 780, 1, edge);
        label(392, 593, wide ? "68:32" : "50:50", mono, 14, muted);
        box(615 + 14*index, 582, 10, 20, accent);
        box(874, 576, 82, 32, second ? gray : accent);

        bool changed = false;
        ImGui::PushFont(bold, 14 * notoLineHeight);
        if (button(125, 302, 80, 36, inbox ? "Tree###inbox" : "Inbox###inbox", accent)) {
            inbox = !inbox;
            changed = true;
        }
        if (button(837, 16, 128, 40, iris ? "Iris###theme" : "Source###theme", accent)) {
            iris = !iris;
            changed = true;
        }
        if (button(246, 573, 128, 40, "Resize", ink)) {
            wide = !wide;
            changed = true;
        }
        if (button(456, 573, 128, 40, parked ? "Recover###park" : "Park tab###park", ink)) {
            parked = !parked;
            changed = true;
        }
        ImGui::PopFont();
        ImGui::End();
        return changed;
    }
};

int main() {
    glfwSetErrorCallback([](int code, const char *s) { std::fprintf(stderr, "%d: %s\n", code, s); });
    if (!glfwInit()) return 1;
    glfwWindowHint(GLFW_DECORATED, GLFW_FALSE);
    glfwWindowHint(GLFW_RESIZABLE, GLFW_FALSE);
    GLFWwindow *window = glfwCreateWindow(1000, 640, "Gentrix Lab", nullptr, nullptr);
    if (!window) return 1;
    glfwSetWindowPos(window, 0, 0);
    glfwMakeContextCurrent(window);
    glfwSwapInterval(1);
    auto *context = ImGui::CreateContext();
    auto &io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard;
    Desk desk{io.Fonts->AddFontFromFileTTF(BODY_FONT), io.Fonts->AddFontFromFileTTF(BOLD_FONT),
              io.Fonts->AddFontFromFileTTF(MONO_FONT)};
    if (!desk.body || !desk.bold || !desk.mono) return 1;
    auto &style = ImGui::GetStyle();
    style.WindowBorderSize = 0;
    style.WindowPadding = {0, 0};
    style.FrameRounding = 6;
    style.Colors[ImGuiCol_WindowBg] = ImGui::ColorConvertU32ToFloat4(paper);
    style.Colors[ImGuiCol_Button] = ImGui::ColorConvertU32ToFloat4(edge);
    style.Colors[ImGuiCol_ButtonHovered] = ImGui::ColorConvertU32ToFloat4(rgb(0x405049));
    style.Colors[ImGuiCol_ButtonActive] = ImGui::ColorConvertU32ToFloat4(gray);
    glfwSetWindowUserPointer(window, &desk);
    glfwSetKeyCallback(window, [](GLFWwindow *win, int key, int, int action, int mods) {
        if (action == GLFW_RELEASE || mods) return;
        auto &state = *static_cast<Desk *>(glfwGetWindowUserPointer(win));
        if (key == GLFW_KEY_J) state.second = !state.second;
        if (key == GLFW_KEY_K) state.index = (state.index + 1) % 16;
    });
    // X11 may omit motion when re-entering at the previous client coordinates.
    // Refresh the backend's saved position before its enter callback restores it.
    glfwSetCursorEnterCallback(window, [](GLFWwindow *win, int entered) {
        if (!entered) return;
        double x, y;
        glfwGetCursorPos(win, &x, &y);
        ImGui_ImplGlfw_CursorPosCallback(win, x, y);
    });
    ImGui_ImplGlfw_InitForOpenGL(window, true);
    ImGui_ImplOpenGL3_Init();
    glfwPollEvents();
    while (!glfwWindowShouldClose(window)) {
        ImGui_ImplOpenGL3_NewFrame();
        ImGui_ImplGlfw_NewFrame();
        ImGui::NewFrame();
        if (desk.draw()) {
            // A button action changed the tree after it was laid out. Rebuild
            // immediately instead of swapping an obsolete frame first.
            ImGui::EndFrame();
            continue;
        }
        ImGui::Render();
        ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());
        glfwSwapBuffers(window);
        // A click can arrive in one GLFW batch but span two ImGui frames.
        if (!context->InputEventsQueue.empty()) glfwPollEvents();
        else glfwWaitEvents();
    }
    ImGui_ImplOpenGL3_Shutdown();
    ImGui_ImplGlfw_Shutdown();
    ImGui::DestroyContext();
    glfwDestroyWindow(window);
    glfwTerminate();
}
