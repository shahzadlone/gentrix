#include "imgui.h"
#include "imgui_impl_glfw.h"
#include "imgui_impl_opengl3.h"
#ifdef __APPLE__
#define GLFW_INCLUDE_GLCOREARB
#endif
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
#include <GLFW/glfw3.h>
#include <cstdio>
#include <mutex>
#include <thread>
#include <vector>

int main() {
  constexpr int w = 1344, h = 900;
  std::setvbuf(stdout, nullptr, _IONBF, 0);
#ifdef _WIN32
  if (_setmode(_fileno(stdin), _O_BINARY) == -1)
    return 1;
#endif
  glfwSetErrorCallback([](int code, const char *message) {
    std::fprintf(stderr, "GLFW error %d: %s\n", code, message);
  });
  if (!glfwInit())
    return 1;
#ifdef __APPLE__
  glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR, 3);
  glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR, 2);
  glfwWindowHint(GLFW_OPENGL_PROFILE, GLFW_OPENGL_CORE_PROFILE);
  glfwWindowHint(GLFW_OPENGL_FORWARD_COMPAT, GLFW_TRUE);
#endif
  glfwWindowHint(GLFW_DECORATED, GLFW_FALSE);
  glfwWindowHint(GLFW_RESIZABLE, GLFW_FALSE);
  auto *window =
      glfwCreateWindow(w, h, "Gentrix · Dear ImGui", nullptr, nullptr);
  if (!window)
    return 1;
  glfwSetWindowPos(window, 0, 0);
  glfwMakeContextCurrent(window);
  glfwSwapInterval(1);
  glfwSetKeyCallback(window, [](GLFWwindow *, int key, int, int state, int) {
    if (state == GLFW_RELEASE)
      return;
    switch (key) {
    case GLFW_KEY_F8:
      std::puts("f8");
      break;
    case GLFW_KEY_F9:
      std::puts("f9");
      break;
    case GLFW_KEY_LEFT:
      std::puts("left");
      break;
    case GLFW_KEY_RIGHT:
      std::puts("right");
      break;
    case GLFW_KEY_TAB:
      std::puts("tab");
      break;
    case GLFW_KEY_ENTER:
      std::puts("enter");
      break;
    case GLFW_KEY_BACKSPACE:
      std::puts("backspace");
      break;
    }
  });
  glfwSetCharCallback(window, [](GLFWwindow *, unsigned c) {
    if (c == 32)
      std::puts("space");
    else if (c > 32 && c < 127)
      std::printf("text %c\n", c);
  });
  glfwSetMouseButtonCallback(
      window, [](GLFWwindow *win, int button, int state, int) {
        if (button == GLFW_MOUSE_BUTTON_LEFT && state == GLFW_PRESS) {
          double x, y;
          glfwGetCursorPos(win, &x, &y);
          std::printf("click %d %d\n", int(x), int(y));
        }
      });
  ImGui::CreateContext();
  ImGui::GetIO().IniFilename = nullptr;
  ImGui_ImplGlfw_InitForOpenGL(window, true);
  ImGui_ImplOpenGL3_Init();
  GLuint texture;
  glGenTextures(1, &texture);
  glBindTexture(GL_TEXTURE_2D, texture);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
  glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE,
               nullptr);
  std::mutex guard;
  std::vector<unsigned char> frame(w * h * 4), next(frame.size());
  bool pending = false, closed = false;
  std::thread reader([&] {
    std::vector<unsigned char> buf(w * h * 4);
    while (std::fread(buf.data(), 1, buf.size(), stdin) == buf.size()) {
      {
        std::lock_guard lock(guard);
        next.swap(buf);
        pending = true;
      }
      glfwPostEmptyEvent();
    }
    {
      std::lock_guard lock(guard);
      closed = true;
    }
    glfwPostEmptyEvent();
  });
  int drawnW = 0, drawnH = 0;
  for (;;) {
    glfwPollEvents();
    bool upload;
    {
      std::lock_guard lock(guard);
      if (!pending && closed)
        break;
      upload = pending;
      if (upload) {
        frame.swap(next);
        pending = false;
      }
    }
    int width, height;
    glfwGetFramebufferSize(window, &width, &height);
    if (!upload && (!drawnW || (width == drawnW && height == drawnH))) {
      glfwWaitEvents();
      continue;
    }
    drawnW = width;
    drawnH = height;
    if (upload) {
      glBindTexture(GL_TEXTURE_2D, texture);
      glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE,
                      frame.data());
    }
    ImGui_ImplOpenGL3_NewFrame();
    ImGui_ImplGlfw_NewFrame();
    ImGui::NewFrame();
    ImGui::GetBackgroundDrawList()->AddImage(static_cast<ImTextureID>(texture),
                                             {0, 0}, {w, h});
    ImGui::Render();
    ImGui_ImplOpenGL3_RenderDrawData(ImGui::GetDrawData());
    glfwSwapBuffers(window);
  }
  reader.join();
  glDeleteTextures(1, &texture);
  ImGui_ImplOpenGL3_Shutdown();
  ImGui_ImplGlfw_Shutdown();
  ImGui::DestroyContext();
  glfwDestroyWindow(window);
  glfwTerminate();
}
