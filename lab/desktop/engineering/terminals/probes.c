#include "grid.c"
#include "responses.c"

void grid_resize(GhosttyTerminal t, uint16_t cols, uint16_t rows) {
    CHECK(ghostty_terminal_resize(t, cols, rows, 8, 16));
}

// The live editor probe and the static probe use exactly the same geometry.
size_t click(GhosttyTerminal t, uint16_t cols, uint16_t rows, uint8_t *out) {
    GhosttyMouseEncoder encoder;
    GhosttyMouseEvent e;
    CHECK(ghostty_mouse_encoder_new(NULL, &encoder));
    CHECK(ghostty_mouse_event_new(NULL, &e));
    GhosttyMouseEncoderSize size = {
        .size = sizeof(size), .screen_width = cols * 8, .screen_height = rows * 16,
        .cell_width = 8, .cell_height = 16,
    };
    CHECK(ghostty_mouse_encoder_set_from_terminal(encoder, t));
    CHECK(ghostty_mouse_encoder_set(encoder, GHOSTTY_MOUSE_ENCODER_OPT_SIZE, &size));
    CHECK(ghostty_mouse_event_set_button(e, GHOSTTY_MOUSE_BUTTON_LEFT));
    CHECK(ghostty_mouse_event_set_position(e, (GhosttyMousePosition){68, 88}));
    size_t len = 0;
    GhosttyMouseAction actions[] = { GHOSTTY_MOUSE_ACTION_PRESS, GHOSTTY_MOUSE_ACTION_RELEASE };
    for (size_t i = 0; i < 2; i++) {
        size_t written;
        CHECK(ghostty_mouse_event_set_action(e, actions[i]));
        CHECK(ghostty_mouse_encoder_encode(encoder, e, out + len, 256 - len, &written));
        len += written;
    }
    ghostty_mouse_event_free(e);
    ghostty_mouse_encoder_free(encoder);
    return len;
}

size_t image_pixels(GhosttyTerminal t) {
    GhosttyKittyGraphics graphics;
    CHECK(ghostty_terminal_get(t, GHOSTTY_TERMINAL_DATA_KITTY_GRAPHICS, &graphics));
    GhosttyKittyGraphicsImage img = ghostty_kitty_graphics_image(graphics, 31);
    if (!img) return 0;
    GhosttyString pixels;
    CHECK(ghostty_kitty_graphics_image_get(img, GHOSTTY_KITTY_GRAPHICS_IMAGE_DATA_PIXELS, &pixels));
    GhosttyKittyGraphicsPlacementIterator it;
    CHECK(ghostty_kitty_graphics_placement_iterator_new(NULL, &it));
    CHECK(ghostty_kitty_graphics_get(graphics, GHOSTTY_KITTY_GRAPHICS_DATA_PLACEMENT_ITERATOR, &it));
    bool placed = ghostty_kitty_graphics_placement_next(it);
    ghostty_kitty_graphics_placement_iterator_free(it);
    return placed ? pixels.len : 0;
}
