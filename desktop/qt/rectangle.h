#pragma once

#include "gentrix.h"
#include <QPoint>
#include <QRect>
#include <QTextBlock>
#include <QTextCursor>
#include <utility>

class QJsonValue;
class QPlainTextEdit;
struct Paint;

// A null block attachment is the common one-unit, one-column case. Unmapped
// legacy rows are distinct: we must not guess their widths from the font.
class CellMap {
public:
    static void install(QTextBlock row, const GxRow &source);
    static CellMap fromJson(const QJsonValue &spans, bool painted);
    static CellMap get(const QTextBlock &row);
    void store(QTextBlock row) const;
    int column(int offset) const;
    int offset(int column, bool trailing = false) const;
    std::pair<int, int> range(int length, int left, int right) const;
    bool mapped = true;
    bool painted = true;

private:
    QList<GxSpan> spans;
};

class Rectangle {
public:
    explicit Rectangle(QPlainTextEdit *screen) : screen(screen) {}
    bool start(const QTextCursor &hit, int columns);
    bool restore(QPoint origin, QPoint end, int cols);
    QPoint origin() const { return anchor; }
    QPoint end() const { return tip; }
    bool extend(const QTextCursor &hit);
    bool move(int dx, int dy);
    void clear();
    bool active() const { return columns > 0; }
    QString text(Paint *paint = nullptr) const;
    QRect bounds() const
    {
        return QRect({qMin(anchor.x(), tip.x()), qMin(anchor.y(), tip.y())},
                     QPoint(qMax(anchor.x(), tip.x()), qMax(anchor.y(), tip.y())));
    }

private:
    bool show(QPoint end);
    QPlainTextEdit *screen;
    QPoint anchor, tip;
    int columns = 0;
};
