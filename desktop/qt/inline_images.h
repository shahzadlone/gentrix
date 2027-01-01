#pragma once

#include "paint.h"

#include <QAbstractTextDocumentLayout>
#include <QImage>
#include <QPainter>

// Only the displayed cut. Neither the text document nor a selection ever
// contains a raster, even when Review outlives many calls to gx_take.
class InlineImages {
    struct Placement {
        QImage image;
        QRectF crop, cells;
        uint8_t layer = 0;
    };
    QList<Placement> placements;
    uint64_t revision = 0;

public:
    bool empty() const { return placements.isEmpty(); }
    qsizetype count() const { return placements.size(); }

    bool project(const GxFrame &frame)
    {
        if (revision == frame.image_revision)
            return false;
        revision = frame.image_revision;
        const auto count = qsizetype(frame.image_count);
        bool changed = placements.size() != count;
        placements.resize(count);
        for (qsizetype i = 0; i < count; ++i) {
            const auto &src = frame.images[i];
            auto &item = placements[i];
            // Pointers identify shared sources only *within* this take.
            // Keep one owned copy per distinct raster for the displayed cut.
            qsizetype first = 0;
            while (frame.images[first].pixels != src.pixels)
                ++first;
            if (first != i) {
                const auto &shared = placements.at(first).image;
                if (item.image.cacheKey() != shared.cacheKey()) {
                    item.image = shared;
                    changed = true;
                }
            } else {
                const QImage borrowed(src.pixels, src.width, src.height, src.width * src.channels,
                                      src.channels == 3 ? QImage::Format_RGB888 : QImage::Format_RGBA8888);
                if (item.image != borrowed) {
                    item.image = borrowed.copy();
                    changed = true;
                }
            }
            const qreal dx = frame.cell_width, dy = frame.cell_height;
            const QRectF crop(src.sx, src.sy, src.sw, src.sh);
            const QRectF cells(src.x / dx, src.y / dy, src.w / dx, src.h / dy);
            if (item.layer != src.layer || item.crop != crop || item.cells != cells) {
                item.layer = src.layer;
                item.crop = crop;
                item.cells = cells;
                changed = true;
            }
        }
        return changed;
    }

    // Each no-wrap line can have a different height (e.g. fallback fonts).
    // Clip in grid space first, retaining the original source transform even
    // for placements starting above or to the left of the screen.
    void paintRow(QPainter &painter, const QTextBlock &block, QPointF origin, int row,
                  qreal advance, int columns, const QRect &damage,
                  const QAbstractTextDocumentLayout::PaintContext &context) const
    {
        auto *layout = block.layout();
        const auto line = layout->lineAt(0);
        const QPointF start = origin + line.position();
        const qreal height = line.height();
        const QRectF visible = QRectF(0, row, columns, 1).intersected(
            QRectF((damage.x() - start.x()) / advance, row + (damage.y() - start.y()) / height,
                   damage.width() / advance, damage.height() / height));
        auto next = placements.cbegin();
        while (next != placements.cend() && next->layer < 2 && !next->cells.intersects(visible))
            ++next;
        auto draw = [&](int layer) {
            for (; next != placements.cend() && next->layer == layer; ++next) {
                const auto &cells = next->cells;
                const auto part = cells.intersected(visible);
                if (part.isEmpty())
                    continue;
                const auto &crop = next->crop;
                const qreal sx = crop.width() / cells.width(), sy = crop.height() / cells.height();
                painter.drawImage(QRectF(start.x() + part.x() * advance, start.y() + (part.y() - row) * height,
                                         part.width() * advance, part.height() * height), next->image,
                                  QRectF(crop.x() + (part.x() - cells.x()) * sx, crop.y() + (part.y() - cells.y()) * sy,
                                         part.width() * sx, part.height() * sy));
            }
        };

        Paint::Ranges selections;
        if (row >= 0 && next != placements.cend() && next->layer < 2) {
            draw(0);
            // Qt normally paints backgrounds and glyphs together. Separate
            // them for underlays without changing the layout or capture styles.
            const auto formats = layout->formats();
            if (!formats.isEmpty()) {
                QTextCharFormat clear;
                clear.setBackground(Qt::transparent);
                selections.append({0, block.length() - 1, clear});
                for (const auto &run : formats) {
                    const auto &style = run.format;
                    if (!(style.intProperty(Paint::Defaults) & 8)) {
                        const auto left = line.cursorToX(run.start), right = line.cursorToX(run.start + run.length);
                        painter.fillRect(QRectF(origin.x() + qMin(left, right), start.y(), qAbs(right - left), height),
                                         style.background());
                    }
                    // A concealed glyph uses the background as foreground.
                    // Removing that background must not expose the glyph.
                    if (style.foreground() == style.background()) {
                        auto hidden = clear;
                        hidden.setForeground(Qt::transparent);
                        selections.append({run.start, run.length, hidden});
                    }
                }
            }
            draw(1);
        }
        const int pos = block.position();
        const bool above = row >= 0 && next != placements.cend();
        QRegion highlights;
        for (const auto &selection : context.selections) {
            const auto &cursor = selection.cursor;
            const int from = cursor.selectionStart() - pos, to = cursor.selectionEnd() - pos;
            if (from >= block.length() || to <= 0 || to <= from)
                continue;
            selections.append({from, to - from, selection.format});
            if (above) {
                // Above-text graphics still sit below local selection UI.
                const auto left = line.cursorToX(qMax(0, from)), right = line.cursorToX(qMin(to, block.length() - 1));
                highlights += QRectF(origin.x() + qMin(left, right), start.y(), qAbs(right - left), height).toAlignedRect();
            }
        }
        layout->draw(&painter, origin, selections, damage);
        if (above) {
            if (!highlights.isEmpty()) {
                painter.save();
                painter.setClipRegion(QRegion(damage) - highlights);
            }
            draw(2);
            if (!highlights.isEmpty())
                painter.restore();
        }
    }
};
