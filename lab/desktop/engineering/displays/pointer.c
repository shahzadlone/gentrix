// Headless Sway starts with no seat capabilities. Hold one pointer for the
// experiment. Encode coordinates relative to the full logical desktop.
#include "pointer.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wayland-client.h>

static struct zwlr_virtual_pointer_manager_v1 *manager;
static void global(void *data, struct wl_registry *reg, uint32_t name,
                   const char *interface, uint32_t version) {
    if (!strcmp(interface, zwlr_virtual_pointer_manager_v1_interface.name))
        manager = wl_registry_bind(reg, name, &zwlr_virtual_pointer_manager_v1_interface, 1);
}
static void removed(void *data, struct wl_registry *reg, uint32_t name) {}
int main(void) {
    if (!getenv("WLR_BACKENDS") || strcmp(getenv("WLR_BACKENDS"), "headless")) return 1;
    struct wl_display *display = wl_display_connect(NULL);
    if (!display) return 1;
    struct wl_registry *reg = wl_display_get_registry(display);
    const struct wl_registry_listener listener = {global, removed};
    wl_registry_add_listener(reg, &listener, NULL);
    if (wl_display_roundtrip(display) < 0 || !manager) return 1;
    struct zwlr_virtual_pointer_v1 *device = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(manager, NULL);
    if (!device || wl_display_roundtrip(display) < 0) return 1;
    puts("ready");
    fflush(stdout);
    unsigned x, width, t;
    while (scanf("%u %u %u", &x, &width, &t) == 3) {
        zwlr_virtual_pointer_v1_motion_absolute(device, t, x, 246, width, 900);
        zwlr_virtual_pointer_v1_frame(device);
        if (wl_display_roundtrip(display) < 0) return 1;
        zwlr_virtual_pointer_v1_button(device, t + 1, 272, WL_POINTER_BUTTON_STATE_PRESSED);
        zwlr_virtual_pointer_v1_frame(device);
        zwlr_virtual_pointer_v1_button(device, t + 2, 272, WL_POINTER_BUTTON_STATE_RELEASED);
        zwlr_virtual_pointer_v1_frame(device);
        if (wl_display_roundtrip(display) < 0) return 1;
    }
    zwlr_virtual_pointer_v1_destroy(device);
    wl_display_disconnect(display);
}
