// Separate SDL software control for hosted seats that cannot create a GL
// context.
#include "imgui.h"
#include "imgui_impl_sdl3.h"
#include "imgui_impl_sdlrenderer3.h"
#include <SDL3/SDL.h>
#include <condition_variable>
#include <cstdio>
#include <mutex>
#include <thread>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

int main() {
#ifdef _WIN32
  if (_setmode(_fileno(stdin), _O_BINARY) == -1)
    return 1;
#endif
  constexpr int w = 896, h = 600;
  if (!SDL_Init(SDL_INIT_VIDEO))
    return 2;
  auto *window =
      SDL_CreateWindow("Gentrix · Dear ImGui", w, h, SDL_WINDOW_BORDERLESS);
  if (!window)
    return 3;
  SDL_SetWindowPosition(window, 0, 0);
  auto *renderer = SDL_CreateRenderer(window, "software");
  if (!renderer)
    return 4;
  auto *image = SDL_CreateTexture(renderer, SDL_PIXELFORMAT_RGBA32,
                                  SDL_TEXTUREACCESS_STREAMING, w, h);
  if (!image)
    return 5;
  SDL_SetTextureScaleMode(image, SDL_SCALEMODE_NEAREST);
  ImGui::CreateContext();
  ImGui::GetIO().IniFilename = nullptr;
  if (!ImGui_ImplSDL3_InitForSDLRenderer(window, renderer) ||
      !ImGui_ImplSDLRenderer3_Init(renderer))
    return 6;
  SDL_RaiseWindow(window);
  const auto ready = SDL_RegisterEvents(1);
  // The probe sends the next frame only after observing the preceding marker.
  std::vector<unsigned char> buffer(w * h * 4);
  std::mutex mutex;
  std::condition_variable consumed;
  bool pending = false;
  std::thread reader([&] {
    SDL_Event event{};
    event.type = ready;
    do {
      std::unique_lock lock(mutex);
      event.user.code =
          std::fread(buffer.data(), 1, buffer.size(), stdin) == buffer.size();
      pending = event.user.code;
      SDL_PushEvent(&event);
      consumed.wait(lock, [&] { return !pending; });
    } while (event.user.code);
  });
  SDL_Event event;
  bool received = false;
  while (SDL_WaitEvent(&event)) {
    if (event.type == ready) {
      if (!event.user.code)
        break;
      std::lock_guard lock(mutex);
      SDL_UpdateTexture(image, nullptr, buffer.data(), w * 4);
      pending = false;
      consumed.notify_one();
      received = true;
    } else {
      ImGui_ImplSDL3_ProcessEvent(&event);
      if (event.type == SDL_EVENT_KEY_DOWN && event.key.key == SDLK_F8) {
        std::puts("f8");
        std::fflush(stdout);
      }
      if (event.type != SDL_EVENT_WINDOW_EXPOSED || !received)
        continue;
    }
    ImGui_ImplSDLRenderer3_NewFrame();
    ImGui_ImplSDL3_NewFrame();
    ImGui::NewFrame();
    ImGui::GetBackgroundDrawList()->AddImage(
        reinterpret_cast<ImTextureID>(image), {0, 0}, {w, h});
    ImGui::Render();
    ImGui_ImplSDLRenderer3_RenderDrawData(ImGui::GetDrawData(), renderer);
    SDL_RenderPresent(renderer);
  }
  reader.join();
  ImGui_ImplSDLRenderer3_Shutdown();
  ImGui_ImplSDL3_Shutdown();
  ImGui::DestroyContext();
  SDL_DestroyTexture(image);
  SDL_DestroyRenderer(renderer);
  SDL_DestroyWindow(window);
  SDL_Quit();
}
