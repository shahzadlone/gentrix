#include <ghostty/vt.h>

// The parser owns the pixel buffers. No callbacks, decoding, file access or
// mutable terminal borrows while the caller consumes this iterator entry.
typedef struct {
    const uint8_t *pixels;
    size_t len;
    uint64_t generation;
    uint32_t width, height, channels;
    int32_t col, row, z;
    uint32_t dx, dy, w, h, sx, sy, sw, sh, layer;
} Raster;

#define TRY(call) do { GhosttyResult r = (call); if (r != GHOSTTY_SUCCESS) return r; } while (0)

int gentrix_vt_images(GhosttyRenderState state, GhosttyRenderStateImageIterator *iter) {
    if (!*iter) TRY(ghostty_render_state_image_iterator_new(NULL, iter));
    return ghostty_render_state_get(state, GHOSTTY_RENDER_STATE_DATA_IMAGE_ITERATOR, iter);
}

int gentrix_vt_image(GhosttyTerminal vt, GhosttyRenderStateImageIterator iter, Raster *out) {
    GhosttyImageProtocol protocol;
    GhosttyImageLayer layer;
    uint32_t id;
#define FIELD(key, ptr) TRY(ghostty_render_state_image_get(iter, GHOSTTY_RENDER_STATE_IMAGE_DATA_##key, ptr))
    FIELD(PROTOCOL, &protocol);
    if (protocol != GHOSTTY_IMAGE_PROTOCOL_KITTY) return GHOSTTY_UNSUPPORTED;
    FIELD(IMAGE_ID, &id);
    FIELD(IMAGE_GENERATION, &out->generation);
    FIELD(LAYER, &layer);
    out->layer = layer;
    FIELD(Z, &out->z);
    FIELD(VIEWPORT_COL, &out->col);
    FIELD(VIEWPORT_ROW, &out->row);
    FIELD(CELL_OFFSET_X, &out->dx);
    FIELD(CELL_OFFSET_Y, &out->dy);
    FIELD(PIXEL_WIDTH, &out->w);
    FIELD(PIXEL_HEIGHT, &out->h);
    FIELD(SOURCE_X, &out->sx);
    FIELD(SOURCE_Y, &out->sy);
    FIELD(SOURCE_WIDTH, &out->sw);
    FIELD(SOURCE_HEIGHT, &out->sh);
#undef FIELD
    GhosttyKittyGraphics storage;
    TRY(ghostty_terminal_get(vt, GHOSTTY_TERMINAL_DATA_KITTY_GRAPHICS, &storage));
    GhosttyKittyGraphicsImage image = ghostty_kitty_graphics_image(storage, id);
    if (!image) return GHOSTTY_NO_VALUE;
    uint64_t generation;
    GhosttyKittyImageFormat format;
    GhosttyString pixels;
#define IMAGE(key, ptr) TRY(ghostty_kitty_graphics_image_get(image, GHOSTTY_KITTY_GRAPHICS_IMAGE_DATA_##key, ptr))
    IMAGE(GENERATION, &generation);
    if (!generation || generation != out->generation) return GHOSTTY_NO_VALUE;
    IMAGE(WIDTH, &out->width);
    IMAGE(HEIGHT, &out->height);
    IMAGE(FORMAT, &format);
    IMAGE(PIXELS, &pixels);
#undef IMAGE
    if (format == GHOSTTY_KITTY_IMAGE_FORMAT_RGB) out->channels = 3;
    else if (format == GHOSTTY_KITTY_IMAGE_FORMAT_RGBA) out->channels = 4;
    else return GHOSTTY_UNSUPPORTED;
    out->pixels = pixels.ptr;
    out->len = pixels.len;
    return GHOSTTY_SUCCESS;
}
