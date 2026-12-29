#pragma once

#include "gentrix.h"
#include <QJsonArray>
#include <QPalette>
#include <QTextBlock>
#include <QTextLayout>
#include <utility>

// Only the terminal's own UTF-16 layout ranges, never selections or cursors.
// An empty list is valid default styling; missing coverage is not.
struct Paint {
    using Ranges = QList<QTextLayout::FormatRange>;
    Ranges ranges;
    bool available = true;

    static QTextCharFormat format(const GxPaint &run, const QPalette &palette)
    {
        auto fg = run.fg == UINT32_MAX ? palette.text().color() : QColor::fromRgb(run.fg);
        auto bg = run.bg == UINT32_MAX ? palette.base().color() : QColor::fromRgb(run.bg);
        if (run.flags & 32)
            std::swap(fg, bg);
        if (run.flags & 16)
            fg.setAlpha(140);
        QTextCharFormat result;
        result.setForeground((run.flags & 64) ? bg : fg);
        result.setBackground(bg);
        if (run.flags & 1)
            result.setFontWeight(QFont::Bold);
        if (run.flags & 2)
            result.setFontItalic(true);
        if (run.flags & 4)
            result.setFontUnderline(true);
        if (run.flags & 8)
            result.setFontStrikeOut(true);
        return result;
    }

    void append(const QJsonValue &paint, const QPalette &palette, int base)
    {
        if (!include(paint.isArray()))
            return;
        const auto values = paint.toArray();
        for (const auto &value : values) {
            const auto run = value.toArray();
            const GxPaint style{uint32_t(run.at(0).toInt()), uint32_t(run.at(1).toInt()),
                                uint32_t(run.at(2).toInteger()), uint32_t(run.at(3).toInteger()),
                                uint16_t(run.at(4).toInt())};
            ranges.append({base + int(style.start), int(style.len), format(style, palette)});
        }
    }

    // Clip a series of ordered slices in one pass. A run crossing a soft
    // wrap or trim boundary can contribute to more than one output line.
    static void clip(Ranges &out, const Ranges &source, qsizetype &next, int first, int limit, int base)
    {
        for (; next < source.size(); ++next) {
            const auto &run = source.at(next);
            if (run.start >= limit)
                break;
            const int end = run.start + run.length;
            const int left = qMax(first, run.start), right = qMin(limit, end);
            if (left < right)
                out.append({base + left - first, right - left, run.format});
            if (end > limit)
                break;
        }
    }

    void append(const QTextBlock &block, bool painted, int first, int limit, int base)
    {
        if (include(painted)) {
            qsizetype next = 0;
            clip(ranges, block.layout()->formats(), next, first, limit, base);
        }
    }

    void append(const Paint &other, int base)
    {
        if (include(other.available))
            for (const auto &run : other.ranges)
                ranges.append({base + run.start, run.length, run.format});
    }

private:
    bool include(bool painted)
    {
        if (available && !painted) {
            available = false;
            ranges.clear();
        }
        return available;
    }
};
