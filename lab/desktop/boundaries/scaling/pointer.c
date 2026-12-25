// One persistent pointer on the private headless seat. Coordinates span both outputs.
#include <linux/input-event-codes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "pointer.h"

static struct zwlr_virtual_pointer_manager_v1 *manager;

static void bind_pointer(void *data, struct wl_registry *registry, uint32_t id,
                         const char *interface, uint32_t version) {
    if (!strcmp(interface, zwlr_virtual_pointer_manager_v1_interface.name)) {
        manager = wl_registry_bind(registry, id, &zwlr_virtual_pointer_manager_v1_interface, 1);
    }
}

static void removed(void *data, struct wl_registry *registry, uint32_t id) {}

static uint32_t now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

int main(void) {
    if (!getenv("WAYLAND_DISPLAY") || strcmp(getenv("WAYLAND_DISPLAY"), "wayland-1") ||
        getenv("WAYLAND_SOCKET") || !getenv("SCALING_SEAT") || !getenv("XDG_RUNTIME_DIR") ||
        strcmp(getenv("SCALING_SEAT"), getenv("XDG_RUNTIME_DIR"))) return 1;
    struct wl_display *display = wl_display_connect(NULL);
    if (!display) return 1;
    struct wl_registry *registry = wl_display_get_registry(display);
    const struct wl_registry_listener listener = {bind_pointer, removed};
    wl_registry_add_listener(registry, &listener, NULL);
    if (wl_display_roundtrip(display) < 0 || !manager) return 1;
    struct zwlr_virtual_pointer_v1 *pointer =
        zwlr_virtual_pointer_manager_v1_create_virtual_pointer(manager, NULL);
    int x, y;
    while (wl_display_roundtrip(display) >= 0) {
        puts("ready");
        fflush(stdout);
        if (scanf("%d %d", &x, &y) != 2) break;
        zwlr_virtual_pointer_v1_motion_absolute(pointer, now(), x, y, 2688, 900);
        zwlr_virtual_pointer_v1_frame(pointer);
        if (wl_display_roundtrip(display) < 0) return 1;
        for (int pressed = 1; pressed >= 0; --pressed) {
            nanosleep(&(struct timespec){.tv_nsec = 30000000}, NULL);
            zwlr_virtual_pointer_v1_button(pointer, now(), BTN_LEFT, pressed);
            zwlr_virtual_pointer_v1_frame(pointer);
            if (wl_display_roundtrip(display) < 0) return 1;
        }
    }
    wl_display_disconnect(display);
}
