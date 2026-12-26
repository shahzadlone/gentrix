// Offscreen Pango/Cairo probe; submit one cluster followed by an ASCII alignment bar.
#include <pango/pangocairo.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { WIDTH = 256, HEIGHT = 144, ORIGIN = 32, BASELINE = 96 };

static void render(PangoLayout *layout, cairo_surface_t *target) {
    cairo_t *cr = cairo_create(target);
    cairo_move_to(cr, ORIGIN, BASELINE - pango_layout_get_baseline(layout) / (double)PANGO_SCALE);
    cairo_set_source_rgba(cr, 1, 1, 1, 1);
    pango_cairo_show_layout(cr, layout);
    if (cairo_status(cr) != CAIRO_STATUS_SUCCESS) abort();
    cairo_destroy(cr);
    cairo_surface_flush(target);
}

static unsigned alpha(cairo_surface_t *surface, int x, int y) {
    const unsigned char *row = cairo_image_surface_get_data(surface) + y * cairo_image_surface_get_stride(surface);
    return ((const uint32_t *)row)[x] >> 24;
}

static void measure(PangoLayout *layout, const char *text, int size) {
    PangoFontDescription *font = pango_font_description_from_string("Noto Sans Mono");
    pango_font_description_set_absolute_size(font, size * PANGO_SCALE);
    pango_layout_set_font_description(layout, font);
    pango_font_description_free(font);
    pango_layout_set_text(layout, "0", -1);
    int cell;
    pango_layout_get_pixel_size(layout, &cell, NULL);
    char *with_bar = g_strconcat(text, "|", NULL);
    pango_layout_set_text(layout, with_bar, -1);
    PangoRectangle pos;
    pango_layout_index_to_pos(layout, strlen(text), &pos);
    g_free(with_bar);
    pango_layout_set_text(layout, text, -1);
    PangoAttrList *no_fallback = pango_attr_list_new();
    pango_attr_list_insert(no_fallback, pango_attr_fallback_new(FALSE));
    pango_layout_set_attributes(layout, no_fallback);
    int without = pango_layout_get_unknown_glyphs_count(layout);
    pango_attr_list_unref(no_fallback);
    pango_layout_set_attributes(layout, NULL);
    int missing = pango_layout_get_unknown_glyphs_count(layout);
    printf("%d\t%d\t%d\t%d\t%d\t", size, cell, PANGO_PIXELS(pos.x), without, missing);
    PangoLayoutLine *line = pango_layout_get_line_readonly(layout, 0);
    for (GSList *p = line->runs; p; p = p->next) {
        PangoGlyphItem *run = p->data;
        PangoFontDescription *desc = pango_font_describe(run->item->analysis.font);
        printf("%s%s", p == line->runs ? "" : " + ", pango_font_description_get_family(desc));
        pango_font_description_free(desc);
    }
    cairo_surface_t *cluster = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, WIDTH, HEIGHT);
    render(layout, cluster);
    cairo_surface_t *marker = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, WIDTH, HEIGHT);
    pango_layout_set_text(layout, "|", -1);
    render(layout, marker);
    int ink = 0, left = WIDTH, right = 0, clipped[3] = {0}, overlap[3] = {0};
    for (int y = 0; y < HEIGHT; y++) for (int x = 0; x < WIDTH; x++) {
        if (alpha(cluster, x, y) < 8) continue;
        if (!y || !x || x == WIDTH - 1 || y == HEIGHT - 1) abort();
        ink++;
        if (x < left) left = x;
        if (x > right) right = x;
        for (int j = 0; j < 3; j++) {
            int rail = cell << j;
            if (x < ORIGIN || x >= ORIGIN + rail) clipped[j]++;
            if (x >= rail && alpha(marker, x - rail, y) >= 8) overlap[j]++;
        }
    }
    printf("\t%d", ink);
    if (!ink) abort();
    // Separately composite the raster at an explicit cell anchor. Only reduce
    // oversized ink, keep aspect ratio and baseline, and leave 1px for filtering.
    for (int j = 0; j < 3; j++) {
        const int rail = cell << j;
        int fit_ink = ink, fit_clip = clipped[j], fit_overlap = overlap[j];
        double scale = 1;
        if (clipped[j]) {
            cairo_surface_t *fit = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, WIDTH, HEIGHT);
            cairo_t *dst = cairo_create(fit);
            scale = MIN(1.0, (rail - 2.0) / (right - left + 1));
            cairo_translate(dst, ORIGIN + rail * 0.5, BASELINE);
            cairo_scale(dst, scale, scale);
            cairo_set_source_surface(dst, cluster, -(left + right + 1) * 0.5, -BASELINE);
            cairo_paint(dst);
            if (cairo_status(dst) != CAIRO_STATUS_SUCCESS) abort();
            cairo_destroy(dst);
            cairo_surface_flush(fit);
            fit_ink = fit_clip = fit_overlap = 0;
            for (int y = 0; y < HEIGHT; y++) for (int x = 0; x < WIDTH; x++) {
                if (alpha(fit, x, y) < 8) continue;
                fit_ink++;
                if (x < ORIGIN || x >= ORIGIN + rail) fit_clip++;
                if (x >= rail && alpha(marker, x - rail, y) >= 8) fit_overlap++;
            }
            cairo_surface_destroy(fit);
        }
        printf("\t%d\t%d\t%d\t%d\t%d\t%.4f", clipped[j], overlap[j], fit_ink, fit_clip, fit_overlap, scale);
    }
    putchar('\n');
    cairo_surface_destroy(cluster);
    cairo_surface_destroy(marker);
}

int main(int argc, char **argv) {
    cairo_surface_t *base = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, WIDTH, HEIGHT);
    cairo_t *cr = cairo_create(base);
    PangoLayout *layout = pango_cairo_create_layout(cr);
    pango_layout_set_auto_dir(layout, FALSE);
    const int sizes[] = {12, 18, 24, 36};
    for (size_t i = 0; i < G_N_ELEMENTS(sizes); i++)
        for (int j = 1; j < argc; j++) measure(layout, argv[j], sizes[i]);
    g_object_unref(layout);
    cairo_destroy(cr);
    cairo_surface_destroy(base);
    return 0;
}
