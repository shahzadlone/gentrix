// One persistent US keyboard and pointer, attached only to the lab compositor.
#define _GNU_SOURCE
#include <linux/input-event-codes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>
#include "keyboard.h"
#include "pointer.h"

static struct wl_seat *seat;
static struct zwp_virtual_keyboard_manager_v1 *keys;
static struct zwlr_virtual_pointer_manager_v1 *mouse;

static void available(void *data, struct wl_registry *registry, uint32_t name,
                      const char *interface, uint32_t version) {
    if (!strcmp(interface, "wl_seat"))
        seat = wl_registry_bind(registry, name, &wl_seat_interface, 1);
    if (!strcmp(interface, "zwp_virtual_keyboard_manager_v1"))
        keys = wl_registry_bind(registry, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
    if (!strcmp(interface, "zwlr_virtual_pointer_manager_v1"))
        mouse = wl_registry_bind(registry, name, &zwlr_virtual_pointer_manager_v1_interface, 1);
}

static void removed(void *data, struct wl_registry *registry, uint32_t name) {}

static uint32_t ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

int main(void) {
    const char *socket = getenv("LAB_WAYLAND");
    if (!socket || !getenv("WAYLAND_DISPLAY") || strcmp(socket, getenv("WAYLAND_DISPLAY"))) return 1;
    struct wl_display *d = wl_display_connect(socket);
    if (!d) return 1;
    const struct wl_registry_listener listener = {available, removed};
    wl_registry_add_listener(wl_display_get_registry(d), &listener, NULL);
    if (wl_display_roundtrip(d) < 0 || !seat || !keys || !mouse) return 1;
    struct zwp_virtual_keyboard_v1 *k = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(keys, seat);
    struct zwlr_virtual_pointer_v1 *p = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(mouse, seat);
    struct xkb_context *ctx = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    struct xkb_rule_names names = {.layout = "us"};
    struct xkb_keymap *map = xkb_keymap_new_from_names(ctx, &names, XKB_KEYMAP_COMPILE_NO_FLAGS);
    if (!map) return 1;
    char *str = xkb_keymap_get_as_string(map, XKB_KEYMAP_FORMAT_TEXT_V1);
    size_t size = strlen(str) + 1;
    int fd = memfd_create("keymap", MFD_CLOEXEC);
    if (fd < 0 || write(fd, str, size) != (ssize_t)size) return 1;
    zwp_virtual_keyboard_v1_keymap(k, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, size);
    close(fd);
    free(str);
    xkb_keymap_unref(map);
    xkb_context_unref(ctx);
    char op;
    unsigned a, b;
    unsigned width = 2688;
    while (wl_display_roundtrip(d) >= 0) {
        puts("ok");
        fflush(stdout);
        if (scanf(" %c %u %u", &op, &a, &b) != 3) break;
        switch (op) {
        case 'm':
            zwlr_virtual_pointer_v1_motion_absolute(p, ms(), a, b, width, 900);
            zwlr_virtual_pointer_v1_frame(p);
            break;
        case 'w':
            if (a != 1344 && a != 2688) return 1;
            width = a;
            break;
        case 'b':
            zwlr_virtual_pointer_v1_button(p, ms(), BTN_LEFT, a);
            zwlr_virtual_pointer_v1_frame(p);
            break;
        case 'k':
            zwp_virtual_keyboard_v1_key(k, ms(), a, b);
            break;
        default: return 1;
        }
    }
    wl_display_disconnect(d);
}
