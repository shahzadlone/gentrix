#include "rectangle.h"
#include "paint.h"

#include <QJsonArray>
#include <QPlainTextEdit>

namespace {
struct Data final : QTextBlockUserData {
    explicit Data(const CellMap &value) : map(value) {}
    CellMap map;
};

// Intersect the rectangle with the represented text. Never invent padding
// after a short row or take only half a wide/combined cluster.
QTextCursor slice(QTextBlock row, const CellMap &map, QRect area)
{
    const auto [begin, end] = map.range(row.length() - 1, area.left(), area.right());
    QTextCursor cursor(row);
    cursor.setPosition(row.position() + begin);
    cursor.setPosition(row.position() + end, QTextCursor::KeepAnchor);
    return cursor;
}
} // namespace

void CellMap::install(QTextBlock row, const GxRow &source)
{
    CellMap map;
    map.mapped = source.spans != nullptr;
    if (source.span_count)
        map.spans = QList<GxSpan>(source.spans, source.spans + source.span_count);
    map.store(row);
}

CellMap CellMap::fromJson(const QJsonValue &spans, bool painted)
{
    CellMap map;
    map.mapped = spans.isArray();
    map.painted = painted;
    const auto values = spans.toArray();
    map.spans.reserve(values.size());
    for (const auto &value : values) {
        const auto span = value.toArray();
        map.spans.append(GxSpan{uint16_t(span.at(0).toInt()), uint8_t(span.at(1).toInt()), uint32_t(span.at(2).toInt())});
    }
    return map;
}

CellMap CellMap::get(const QTextBlock &row)
{
    const auto *data = static_cast<const Data *>(row.userData());
    return data ? data->map : CellMap();
}

void CellMap::store(QTextBlock row) const
{
    if (!mapped || !painted || !spans.isEmpty())
        row.setUserData(new Data(*this));
    else if (row.userData())
        row.setUserData(nullptr);
}

int CellMap::column(int offset) const
{
    int delta = 0;
    for (const auto &span : spans) {
        const int first = span.column + delta;
        if (offset < first)
            break;
        if (offset < first + int(span.units))
            return span.column;
        delta += int(span.units) - span.width;
    }
    return offset - delta;
}

int CellMap::offset(int column, bool trailing) const
{
    int delta = 0;
    for (const auto &span : spans) {
        if (column <= span.column)
            break;
        if (column < span.column + span.width)
            return span.column + delta + (trailing ? int(span.units) : 0);
        delta += int(span.units) - span.width;
    }
    return column + delta;
}

std::pair<int, int> CellMap::range(int length, int left, int right) const
{
    return {qMin(length, offset(left)), qMin(length, offset(right + 1, true))};
}

bool Rectangle::start(const QTextCursor &hit, int cols)
{
    const auto map = CellMap::get(hit.block());
    if (!map.mapped || !cols)
        return false;
    columns = cols;
    anchor = QPoint(qMin(columns - 1, map.column(hit.positionInBlock())), hit.blockNumber());
    return show(anchor);
}

bool Rectangle::restore(QPoint origin, QPoint end, int cols)
{
    const QRect grid(0, 0, cols, screen->document()->blockCount());
    if (!grid.contains(origin) || !grid.contains(end))
        return false;
    // show() checks every cell map before installing any highlights.
    const auto previous = anchor;
    anchor = origin;
    if (!show(end)) {
        anchor = previous;
        return false;
    }
    columns = cols;
    return true;
}

bool Rectangle::extend(const QTextCursor &hit)
{
    auto map = CellMap::get(hit.block());
    return map.mapped && show(QPoint(qMin(columns - 1, map.column(hit.positionInBlock())), hit.blockNumber()));
}

bool Rectangle::move(int dx, int dy)
{
    return show({qBound(0, tip.x() + dx, columns - 1), qBound(0, tip.y() + dy, screen->document()->blockCount() - 1)});
}

bool Rectangle::show(QPoint end)
{
    const auto previous = tip;
    tip = end;
    const auto area = bounds();
    QList<QTextEdit::ExtraSelection> highlights;
    highlights.reserve(area.height());
    QTextCharFormat format;
    format.setBackground(screen->palette().highlight());
    format.setForeground(screen->palette().highlightedText());
    auto row = screen->document()->findBlockByNumber(area.top());
    QTextCursor caret;
    for (int y = area.top(); y <= area.bottom(); ++y, row = row.next()) {
        const auto map = CellMap::get(row);
        if (!map.mapped) {
            tip = previous;
            return false;
        }
        auto part = slice(row, map, area);
        if (part.hasSelection())
            highlights.append({part, format});
        if (y == tip.y()) {
            caret = part;
            caret.setPosition(tip.x() < anchor.x() ? part.selectionStart() : part.selectionEnd());
        }
    }
    screen->setExtraSelections(highlights);
    screen->setTextCursor(caret);
    return true;
}

void Rectangle::clear()
{
    if (active()) {
        columns = 0;
        screen->setExtraSelections({});
    }
}

QString Rectangle::text(Paint *paint) const
{
    QString result;
    const auto area = bounds();
    auto row = screen->document()->findBlockByNumber(area.top());
    for (int y = area.top(); y <= area.bottom(); ++y, row = row.next()) {
        if (y != area.top())
            result += '\n';
        const auto map = CellMap::get(row);
        const auto part = slice(row, map, area);
        if (paint)
            paint->append(row, map.painted, part.selectionStart() - row.position(),
                          part.selectionEnd() - row.position(), result.size());
        result += part.selectedText();
    }
    return result;
}
