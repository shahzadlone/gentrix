// A deliberately small, fixed 56 × 20 true-color cell plane, not a terminal emulator.
#include "../../terminal/grid.c"
#include <pango/pangocairo.h>

static void color(cairo_t *cr, GhosttyStyleColor field, GhosttyColorRgb fallback) {
    // The fixture uses explicit RGB or defaults, never indexed colors.
    if (field.tag == GHOSTTY_STYLE_COLOR_RGB) fallback = field.value.rgb;
    else if (field.tag != GHOSTTY_STYLE_COLOR_NONE) abort();
    cairo_set_source_rgb(cr, fallback.r / 255., fallback.g / 255., fallback.b / 255.);
}

static cairo_status_t output(void *unused, const unsigned char *bytes, unsigned len) {
    (void)unused;
    return fwrite(bytes, 1, len, stdout) == len ? CAIRO_STATUS_SUCCESS : CAIRO_STATUS_WRITE_ERROR;
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    int stride = atoi(argv[1]);
    uint8_t data[8192];
    if (stride < 1 || stride > (int)sizeof(data)) return 2;
    GhosttyTerminal term = vt_open(56, 20, 1000);
    size_t n;
    while ((n = fread(data, 1, stride, stdin))) ghostty_terminal_vt_write(term, data, n);
    if (ferror(stdin)) return 1;
    cairo_surface_t *image = cairo_image_surface_create(CAIRO_FORMAT_RGB24, 560, 448);
    cairo_t *cr = cairo_create(image);
    const GhosttyColorRgb paper = {11, 11, 11}, ink = {235, 240, 237};
    color(cr, (GhosttyStyleColor){0}, paper);
    cairo_paint(cr);
    PangoLayout *layout = pango_cairo_create_layout(cr);
    PangoFontDescription *font = pango_font_description_from_string("Noto Sans Mono 11");
    for (int y = 0; y < 20; ++y) {
        // Paint the whole row of backgrounds before any wide glyph can overhang.
        for (int pass = 0; pass < 2; ++pass) for (int x = 0; x < 56; ++x) {
            GhosttyPoint pt = {.tag=GHOSTTY_POINT_TAG_ACTIVE, .value.coordinate={x, y}};
            GhosttyGridRef ref = {0};
            GhosttyStyle style;
            CHECK(ghostty_terminal_grid_ref(term, pt, &ref));
            CHECK(ghostty_grid_ref_style(&ref, &style));
            int left = x * 10, top = y * 22 + 4;
            if (!pass) {
                color(cr, style.bg_color, paper);
                cairo_rectangle(cr, left, top, 10, 22);
                cairo_fill(cr);
                continue;
            }
            uint32_t points[64];
            CHECK(ghostty_grid_ref_graphemes(&ref, points, 64, &n));
            if (!n || (n == 1 && points[0] == ' ')) continue;
            char glyph[64 * 6];
            int length = 0;
            for (size_t i = 0; i < n; ++i) length += g_unichar_to_utf8(points[i], glyph+length);
            color(cr, style.fg_color, ink);
            pango_font_description_set_weight(font, style.flags & GHOSTTY_STYLE_FLAG_BOLD ? PANGO_WEIGHT_BOLD : PANGO_WEIGHT_NORMAL);
            pango_layout_set_font_description(layout, font);
            pango_layout_set_text(layout, glyph, length);
            cairo_move_to(cr, left, top+1);
            pango_cairo_show_layout(cr, layout);
            if (GHOSTTY_STYLE_UNDERLINE(style)) {
                cairo_rectangle(cr, left, top+20, 10, 1);
                cairo_fill(cr);
            }
        }
    }
    int status = cairo_surface_write_to_png_stream(image, output, NULL);
    pango_font_description_free(font);
    g_object_unref(layout);
    cairo_destroy(cr);
    cairo_surface_destroy(image);
    ghostty_terminal_free(term);
    return status != CAIRO_STATUS_SUCCESS;
}
