// Test adapter only. The controller owns a Unix socket in its private profile.
// Never start a remote debugging listener or expose this channel to page JS.
#pragma once
#include <sys/socket.h>
#include <sys/un.h>
#include <thread>

namespace {
bool workspace = false;
FILE* events = nullptr;

std::thread observe(const std::string& profile, void (*post)(std::string)) {
    sockaddr_un address{};
    address.sun_family = AF_UNIX;
    auto path = profile + "/fixture.sock";
    if (path.size() >= sizeof address.sun_path) std::abort();
    strcpy(address.sun_path, path.c_str());
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0 || connect(fd, reinterpret_cast<sockaddr*>(&address), sizeof address)) {
        perror("fixture connect");
        std::exit(1);
    }
    events = fdopen(fd, "w");
    setlinebuf(events);
    return std::thread([post, fd] {
        FILE* input = fdopen(fcntl(fd, F_DUPFD_CLOEXEC, 0), "r");
        char* line = nullptr;
        size_t size = 0;
        while (getline(&line, &size, input) > 0) post(std::string(line, strlen(line)-1));
        free(line);
        fclose(input);
    });
}

template<class Page>
bool fixture_command(Page& p, const std::string& line) {
    auto* host = p.host;
    if (workspace) {
        char command[5];
        cef_mouse_event_t mouse{};
        if (sscanf(line.c_str(), "%4s work %d %d", command, &mouse.x, &mouse.y) == 3) {
            static bool held = false;
            if (!strcmp(command, "move")) {
                if (held) mouse.modifiers = EVENTFLAG_LEFT_MOUSE_BUTTON;
                host->send_mouse_move_event(host, &mouse, 0);
            } else {
                held = !strcmp(command, "down");
                if (held) {
                    host->set_focus(host, 1);
                    mouse.modifiers = EVENTFLAG_LEFT_MOUSE_BUTTON;
                }
                host->send_mouse_click_event(host, &mouse, MBT_LEFT, !held, 1);
            }
            return true;
        }
    }
    if (line.size() < 3 || line[1] != ' ' || line[0] != (p.name == "work" ? '0' : '1')) return false;
    auto cmd = line.substr(2);
    if (cmd == "reload") {
        p.lost = false;
        auto* browser = host->get_browser(host);
        browser->reload(browser);
        browser->base.release(&browser->base);
    } else if (cmd == "show") {
        cef_window_info_t window{};
        window.size = sizeof window;
        window.bounds = {0, 0, 1100, 680};
        cef_browser_settings_t settings{};
        settings.size = sizeof settings;
        host->show_dev_tools(host, &window, nullptr, &settings, nullptr);
    } else if (cmd == "hide") {
        host->close_dev_tools(host);
    } else {
        if (!p.registration) p.registration = host->add_dev_tools_message_observer(host, p.observer.retain());
        host->send_dev_tools_message(host, cmd.data(), cmd.size());
    }
    return true;
}
} // namespace
