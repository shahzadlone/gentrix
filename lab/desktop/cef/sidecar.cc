// Linux trial: one request context and one software OSR surface per pane.
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <endian.h>
#include <fcntl.h>
#include <iostream>
#include <semaphore>
#include <string>
#include <sys/uio.h>
#include <unistd.h>

#include "include/cef_api_hash.h"
#include "include/capi/cef_app_capi.h"
#include "include/capi/cef_client_capi.h"
#include "include/capi/cef_task_capi.h"

namespace {
struct Page;
using Base = cef_base_ref_counted_t;

// Each C API call transfers one reference, including callback arguments.
// The page handlers retain their initial reference until after cef_shutdown.
template<class Api, class Data = Page*>
struct Handler {
    Api api{};
    std::atomic<int> refs{1};
    Data data;

    static Handler* from(Base* b) { return reinterpret_cast<Handler*>(b); }
    static Data& get(Api* a) { return reinterpret_cast<Handler*>(a)->data; }
    explicit Handler(Data value) : data(std::move(value)) {
        api.base.size = sizeof(Api);
        api.base.add_ref = [](Base* b) { ++from(b)->refs; };
        api.base.release = [](Base* b) -> int {
            auto* h = from(b);
            if (--h->refs) return 0;
            delete h;
            return 1;
        };
        api.base.has_one_ref = [](Base* b) -> int { return from(b)->refs == 1; };
        api.base.has_at_least_one_ref = [](Base* b) -> int { return from(b)->refs > 0; };
    }
    Api* retain() {
        ++refs;
        return &api;
    }
};

void set_string(cef_string_t& dst, const std::string& text) {
    cef_string_from_utf8(text.data(), text.size(), &dst);
}

struct Page {
    using Client = Handler<cef_client_t>;
    using Render = Handler<cef_render_handler_t>;
    using Life = Handler<cef_life_span_handler_t>;
    Client client{this};
    Render render{this};
    Life life{this};
    std::binary_semaphore created{0}, closed{0};
    cef_browser_host_t* host = nullptr; // UI thread only
    int width = 550;
    std::string name, frame, temp;

    explicit Page(const char* id) : name(id) {
        client.api.get_render_handler = [](cef_client_t* c) {
            return Client::get(c)->render.retain();
        };
        client.api.get_life_span_handler = [](cef_client_t* c) {
            return Client::get(c)->life.retain();
        };
        render.api.get_view_rect = [](cef_render_handler_t* r, cef_browser_t* b, cef_rect_t* rect) {
            *rect = {0, 0, Render::get(r)->width, 480};
            b->base.release(&b->base);
        };
        render.api.on_paint = [](cef_render_handler_t* r, cef_browser_t* b,
                                 cef_paint_element_type_t type, size_t, const cef_rect_t*,
                                 const void* pixels, int w, int h) {
            if (type == PET_VIEW) Render::get(r)->publish(pixels, w, h);
            b->base.release(&b->base);
        };
        life.api.on_after_created = [](cef_life_span_handler_t* l, cef_browser_t* b) {
            auto* p = Life::get(l);
            p->host = b->get_host(b);
            b->base.release(&b->base);
            p->created.release();
        };
        life.api.on_before_close = [](cef_life_span_handler_t* l, cef_browser_t* b) {
            auto* p = Life::get(l);
            p->host->base.release(&p->host->base);
            p->host = nullptr;
            b->base.release(&b->base);
            p->closed.release();
        };
    }

    void publish(const void* pixels, int w, int h) const {
        uint32_t header[] = {htole32(w), htole32(h)};
        size_t bytes = size_t(w) * h * 4;
        iovec parts[] = {{header, sizeof header}, {const_cast<void*>(pixels), bytes}};
        int fd = open(temp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd < 0) { perror(temp.c_str()); return; }
        ssize_t count = writev(fd, parts, 2);
        if (close(fd) || count != ssize_t(sizeof header + bytes)) {
            fprintf(stderr, "Failed to write complete frame: %s\n", temp.c_str());
            unlink(temp.c_str());
        } else if (rename(temp.c_str(), frame.c_str())) {
            perror(frame.c_str());
        }
    }

    bool create(const std::string& dir, const std::string& origin) {
        frame = dir + "/" + name + ".bgra";
        temp = frame + ".tmp";
        cef_request_context_settings_t profile{};
        profile.size = sizeof profile;
        set_string(profile.cache_path, dir + "/cef/" + name);
        auto* context = cef_request_context_create_context(&profile, nullptr);
        cef_string_clear(&profile.cache_path);
        if (!context) return false;
        cef_window_info_t window{};
        window.size = sizeof window;
        window.windowless_rendering_enabled = 1;
        cef_browser_settings_t settings{};
        settings.size = sizeof settings;
        cef_string_t url{};
        set_string(url, origin + "/" + name);
        bool ok = cef_browser_host_create_browser(&window, client.retain(), &url,
                                                   &settings, nullptr, context);
        cef_string_clear(&url);
        return ok;
    }
};

Page pages[] = {Page("work"), Page("review")};
using Command = Handler<cef_task_t, std::string>;

void dispatch(cef_task_t* task) {
    const auto& line = Command::get(task);
    char target[7];
    cef_mouse_event_t mouse{};
    bool click = sscanf(line.c_str(), "click %6s %d %d", target, &mouse.x, &mouse.y) == 3;
    for (auto& p : pages) {
        auto* host = p.host;
        if (!host) continue;
        if (line == "quit") {
            host->close_browser(host, 1);
        } else if (line == "split") {
            p.width = p.name == "work" ? 650 : 450;
            host->was_resized(host);
        } else if (line == "park" || line == "recover") {
            host->was_hidden(host, line == "park");
        } else if (line == "act" && p.name == "work") {
            auto* browser = host->get_browser(host);
            auto* frame = browser->get_main_frame(browser);
            cef_string_t script{};
            set_string(script, "window.trialAction()");
            frame->execute_java_script(frame, &script, nullptr, 1);
            cef_string_clear(&script);
            frame->base.release(&frame->base);
            browser->base.release(&browser->base);
        } else if (click && p.name == target) {
            host->set_focus(host, 1);
            host->send_mouse_move_event(host, &mouse, 0);
            mouse.modifiers = EVENTFLAG_LEFT_MOUSE_BUTTON;
            host->send_mouse_click_event(host, &mouse, MBT_LEFT, 0, 1);
            mouse.modifiers = 0;
            host->send_mouse_click_event(host, &mouse, MBT_LEFT, 1, 1);
        }
    }
}

void post(std::string line) {
    auto* task = new Command(std::move(line));
    task->api.execute = dispatch;
    cef_post_task(TID_UI, &task->api);
}
} // namespace

int main(int argc, char** argv) {
    auto* hash = cef_api_hash(CEF_API_VERSION, 0);
    if (!hash || strcmp(hash, CEF_API_HASH_PLATFORM)) {
        fputs("CEF headers and library do not match\n", stderr);
        return 1;
    }
    cef_main_args_t args{argc, argv};
    int status = cef_execute_process(&args, nullptr, nullptr);
    // Chromium reseeds the stack canary in zygote children. Terminate the
    // child here rather than unwinding a main frame created before the fork.
    if (status >= 0) std::exit(status);
    const char* dir = getenv("TRIAL_DIR");
    const char* origin = getenv("TRIAL_URL");
    if (!dir || dir[0] != '/' || !origin) {
        fputs("Expected absolute TRIAL_DIR and TRIAL_URL\n", stderr);
        return 1;
    }
    // Chromium initialization can replace the process environment.
    const std::string profile_dir(dir), fixture_url(origin);
    cef_settings_t settings{};
    settings.size = sizeof settings;
    settings.multi_threaded_message_loop = 1;
    settings.windowless_rendering_enabled = 1;
    set_string(settings.root_cache_path, profile_dir + "/cef");
    int initialized = cef_initialize(&args, &settings, nullptr, nullptr);
    cef_string_clear(&settings.root_cache_path);
    if (!initialized) return cef_get_exit_code();

    // Keep stdin ordered across async creation. CEF runs its own UI thread.
    int opened = 0;
    int result = 0;
    std::string line;
    while (std::getline(std::cin, line) && line != "quit") {
        if (line == "open" && !opened) {
            for (auto& p : pages) {
                if (!p.create(profile_dir, fixture_url)) break;
                ++opened;
            }
            for (int i = 0; i < opened; ++i) pages[i].created.acquire();
            if (opened != 2) {
                fputs("Failed to create both CEF browsers\n", stderr);
                result = 1;
                break;
            }
        } else if (opened) {
            post(std::move(line));
        }
    }
    if (opened) {
        post("quit");
        for (int i = 0; i < opened; ++i) pages[i].closed.acquire();
    }
    cef_shutdown();
    return result;
}
