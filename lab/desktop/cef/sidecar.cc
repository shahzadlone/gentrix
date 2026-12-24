// Linux trial: one request context and one software OSR surface per pane.
#include <algorithm>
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
#include "include/capi/cef_devtools_message_observer_capi.h"
#include "include/capi/cef_registration_capi.h"
#include "texture.h"
#include "accessibility.h"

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
    using Accessibility = Handler<cef_accessibility_handler_t>;
    using Life = Handler<cef_life_span_handler_t>;
    using Observer = Handler<cef_dev_tools_message_observer_t>;
    using Download = Handler<cef_download_handler_t>;
    using Request = Handler<cef_request_handler_t>;
    Observer observer{this};
    Download downloads{this};
    Request request{this};
    cef_registration_t* registration = nullptr;
    std::string download_path;
    bool stream = false;
    bool bands = false;
    int sent_width = 0;
    uint64_t frames = 0, bytes = 0, uncompressed = 0;
    bool logged = false;
    bool lost = false;
    Client client{this};
    Render render{this};
    Accessibility accessibility{this};
    ax::Document document;
    Life life{this};
    std::binary_semaphore created{0}, closed{0};
    cef_browser_host_t* host = nullptr; // UI thread only
    int width = 550;
    float density = 1;
    std::string name, frame, temp;

    explicit Page(const char* id) : name(id) {
        client.api.get_render_handler = [](cef_client_t* c) {
            return Client::get(c)->render.retain();
        };
        client.api.get_life_span_handler = [](cef_client_t* c) {
            return Client::get(c)->life.retain();
        };
        render.api.get_accessibility_handler = [](cef_render_handler_t* r) {
            return ax::enabled ? Render::get(r)->accessibility.retain() : nullptr;
        };
        accessibility.api.on_accessibility_tree_change = [](cef_accessibility_handler_t* a, cef_value_t* tree) {
            Accessibility::get(a)->document.update(tree);
            tree->base.release(&tree->base);
        };
        accessibility.api.on_accessibility_location_change = [](cef_accessibility_handler_t*, cef_value_t* changes) {
            changes->base.release(&changes->base);
        };
        render.api.get_view_rect = [](cef_render_handler_t* r, cef_browser_t* b, cef_rect_t* rect) {
            *rect = {0, 0, Render::get(r)->width, 480};
            b->base.release(&b->base);
        };
        if (auto mode = getenv("TRIAL_ADAPTIVE")) {
            if (!strcmp(mode, "fixed")) density = 2;
            render.api.get_screen_info = [](cef_render_handler_t* r, cef_browser_t* b,
                                             cef_screen_info_t* info) {
                info->device_scale_factor = Render::get(r)->density;
                fprintf(stderr, "SCREEN %s %.2f\n", Render::get(r)->name.c_str(), info->device_scale_factor);
                info->rect = info->available_rect = {info->device_scale_factor == 1 ? 0 : 1344, 0, 1344, 900};
                info->depth = 24;
                info->depth_per_component = 8;
                b->base.release(&b->base);
                return 1;
            };
        }
        render.api.on_paint = [](cef_render_handler_t* r, cef_browser_t* b,
                                 cef_paint_element_type_t type, size_t count, const cef_rect_t* dirty,
                                 const void* pixels, int w, int h) {
            if (type == PET_VIEW) Render::get(r)->publish(pixels, w, h, false, count, dirty);
            b->base.release(&b->base);
        };
        render.api.on_accelerated_paint = [](cef_render_handler_t* r, cef_browser_t* b,
                cef_paint_element_type_t type, size_t, const cef_rect_t*, const cef_accelerated_paint_info_t* info) {
            if (type == PET_VIEW) {
                static thread_local TextureReader reader;
                auto rect = info->extra.visible_rect;
                Render::get(r)->publish(reader.read(*info), rect.width, rect.height, true);
            }
            b->base.release(&b->base);
        };
        observer.api.on_dev_tools_method_result = [](cef_dev_tools_message_observer_t*, cef_browser_t* b,
                int id, int success, const void* result, size_t size) {
            if (id == 1 && success && result)
                fprintf(stderr, "INSPECT %.*s\n", int(size), static_cast<const char*>(result));
            b->base.release(&b->base);
        };
        client.api.get_request_handler = [](cef_client_t* c) { return Client::get(c)->request.retain(); };
        request.api.on_render_process_terminated = [](cef_request_handler_t* self, cef_browser_t* b,
                cef_termination_status_t status, int, const cef_string_t*) {
            Page* page = Request::get(self);
            page->lost = true;
            page->document.close();
            fprintf(stderr, "RENDERER_EXIT %s %d\n", page->name.c_str(), int(status));
            if (page->stream) {
                // Width and height zero invalidate the last frame; no automatic reload.
                uint32_t meta[] = {htole32(page->name == "review"), 0, 0};
                if (fwrite(meta, sizeof meta, 1, stdout) != 1 || fflush(stdout)) std::exit(1);
            } else {
                unlink(page->frame.c_str());
                int fd = open(page->frame.c_str(), O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600);
                if (fd >= 0) close(fd);
            }
            b->base.release(&b->base);
        };
        client.api.get_download_handler = [](cef_client_t* c) { return Client::get(c)->downloads.retain(); };
        downloads.api.can_download = [](cef_download_handler_t* self, cef_browser_t* b, const cef_string_t*, const cef_string_t*) -> int {
            b->base.release(&b->base);
            return Download::get(self)->name == "work";
        };
        downloads.api.on_before_download = [](cef_download_handler_t* self, cef_browser_t* b,
                cef_download_item_t* item, const cef_string_t*, cef_before_download_callback_t* cb) -> int {
            cef_string_t path{};
            set_string(path, Download::get(self)->download_path);
            cb->cont(cb, &path, 0);
            cef_string_clear(&path);
            cb->base.release(&cb->base);
            item->base.release(&item->base);
            b->base.release(&b->base);
            return 1;
        };
        life.api.on_after_created = [](cef_life_span_handler_t* l, cef_browser_t* b) {
            auto* p = Life::get(l);
            p->host = b->get_host(b);
            if (ax::enabled) {
                p->document.open();
                p->host->set_accessibility_state(p->host, STATE_ENABLED);
            }
            b->base.release(&b->base);
            p->created.release();
        };
        life.api.on_before_close = [](cef_life_span_handler_t* l, cef_browser_t* b) {
            auto* p = Life::get(l);
            p->document.close();
            if (p->registration) p->registration->base.release(&p->registration->base);
            p->host->base.release(&p->host->base);
            p->host = nullptr;
            b->base.release(&b->base);
            p->closed.release();
        };
    }

    void publish(const void* pixels, int w, int h, bool accelerated = false,
                 size_t count = 0, const cef_rect_t* dirty = nullptr) {
        if (lost) return;
        if (!logged) {
            fprintf(stderr, "PAINT %s %s\n", name.c_str(), accelerated ? "dma-buf" : "bgra");
            logged = true;
        }
        if (stream) {
            // A contiguous full-width band keeps one pipe write even for many small rects.
            // New dimensions always start with a keyframe. The top bit selects the
            // retained-surface protocol; the original full-frame stream is unchanged.
            int top = 0, bottom = h;
            if (bands && w == sent_width && count && !accelerated) {
                top = h;
                bottom = 0;
                for (size_t i = 0; i < count; ++i) {
                    top = std::min(top, dirty[i].y);
                    bottom = std::max(bottom, dirty[i].y + dirty[i].height);
                }
                if (top < 0 || bottom > h || top >= bottom) { top = 0; bottom = h; }
            }
            const uint32_t tag = uint32_t(name == "review") | (bands ? 0x80000000u : 0);
            const auto rows = uint32_t(top) << 16 | uint32_t(bottom - top);
            uint32_t meta[] = {htole32(tag), htole32(w), htole32(rows)};
            const auto size = size_t(w) * (bottom - top) * 4;
            sent_width = w;
            ++frames;
            bytes += size;
            uncompressed += size_t(w) * h * 4;
            if (fwrite(meta, sizeof meta, 1, stdout) != 1 ||
                fwrite(static_cast<const char*>(pixels) + size_t(top)*w*4, size, 1, stdout) != 1 || fflush(stdout)) {
                std::exit(1);
            }
            return;
        }
        uint32_t header[] = {htole32(w), htole32(h)};
        size_t payload = size_t(w) * h * 4;
        iovec parts[] = {{header, sizeof header}, {const_cast<void*>(pixels), payload}};
        int fd = open(temp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd < 0) { perror(temp.c_str()); return; }
        ssize_t written = writev(fd, parts, 2);
        if (close(fd) || written != ssize_t(sizeof header + payload)) {
            fprintf(stderr, "Failed to write complete frame: %s\n", temp.c_str());
            unlink(temp.c_str());
        } else if (rename(temp.c_str(), frame.c_str())) {
            perror(frame.c_str());
        }
    }

    bool create(const std::string& dir, const std::string& origin) {
        stream = getenv("TRIAL_STREAM") != nullptr;
        // The original band header carries row damage, not backing height.
        // Use full frames for the dynamic density control.
        bands = getenv("TRIAL_BANDS") && !getenv("TRIAL_ADAPTIVE");
        download_path = dir + "/release.txt";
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
        window.shared_texture_enabled = getenv("TRIAL_TEXTURE") != nullptr;
        cef_browser_settings_t settings{};
        settings.size = sizeof settings;
        if (getenv("TRIAL_RATE60")) settings.windowless_frame_rate = 60;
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
    int left = 650, key = 0;
    int percent = 0;
    const bool density = line.starts_with("density ") && getenv("TRIAL_ADAPTIVE")
        && sscanf(line.c_str(), "density %d", &percent) == 1 && percent >= 100 && percent <= 200;
    bool split = line == "split" || sscanf(line.c_str(), "split %d", &left) == 1;
    bool typing = !click && sscanf(line.c_str(), "key %6s %d", target, &key) == 2;
    bool arrow = !click && !typing && sscanf(line.c_str(), "arrow %6s %d", target, &key) == 2
                 && key >= 37 && key <= 40;
    for (auto& p : pages) {
        auto* host = p.host;
        if (!host) continue;
        if (line == "quit") {
            host->close_browser(host, 1);
        } else if (p.lost) {
            continue;
        } else if (density) {
            p.density = percent / 100.f;
            fprintf(stderr, "DENSITY %s %d\n", p.name.c_str(), percent);
            host->notify_screen_info_changed(host);
            host->was_resized(host);
        } else if (split && left >= 300 && left <= 800) {
            p.width = p.name == "work" ? left : 1100 - left;
            host->was_resized(host);
        } else if (line == "park" || line == "recover") {
            const bool parked = line == "park";
            host->was_hidden(host, parked);
            // CEF can stop sending OSR AX deltas across a hide. Request a
            // fresh tree on restore; don't expose a cached, frozen document.
            if (ax::enabled) {
                p.document.show(!parked);
                host->set_accessibility_state(host, parked ? STATE_DISABLED : STATE_ENABLED);
            }
        } else if (line == "act" && p.name == "work") {
            auto* browser = host->get_browser(host);
            auto* frame = browser->get_main_frame(browser);
            cef_string_t script{};
            set_string(script, "window.trialAction()");
            frame->execute_java_script(frame, &script, nullptr, 1);
            cef_string_clear(&script);
            frame->base.release(&frame->base);
            browser->base.release(&browser->base);
        } else if (line == "blur" || (click && p.name != target)) {
            host->set_focus(host, 0);
            p.document.focus(false);
        } else if ((typing || arrow) && p.name == target && key > 0 && key <= 65535) {
            cef_key_event_t event{};
            event.size = sizeof event;
            event.windows_key_code = key == 127 ? 46 : key;
            const bool special = arrow || key < 32 || key == 127;
            if (special) {
                event.type = KEYEVENT_RAWKEYDOWN;
                host->send_key_event(host, &event);
            }
            if (!special || key == 13 || key == 8) {
                event.type = KEYEVENT_CHAR;
                event.character = event.unmodified_character = key;
                host->send_key_event(host, &event);
            }
            if (special) {
                event.type = KEYEVENT_KEYUP;
                host->send_key_event(host, &event);
            }
        } else if ((line == "inspect" || line == "lose-renderer") && p.name == "work") {
            if (!p.registration) p.registration = host->add_dev_tools_message_observer(host, p.observer.retain());
            const char* message = line == "inspect"
                ? R"json({"id":1,"method":"Runtime.evaluate","params":{"expression":"document.title + ':' + location.pathname"}})json"
                : R"json({"id":2,"method":"Page.crash"})json";
            host->send_dev_tools_message(host, message, strlen(message));
        } else if (click && p.name == target) {
            host->set_focus(host, 1);
            p.document.focus(true);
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
    const char* bridge = getenv("TRIAL_AX");
    ax::enabled = bridge && !strcmp(bridge, "1");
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
        for (auto& page : pages) {
            if (page.stream)
                fprintf(stderr, "PAINT_STATS %s %lu %lu %lu\n", page.name.c_str(),
                        page.frames, page.bytes, page.uncompressed);
        }
    }
    cef_shutdown();
    return result;
}
