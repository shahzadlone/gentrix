#pragma once

#include "gentrix.h"
#include <QPoint>
#include <QTextCursor>

class QPlainTextEdit;
class Rectangle;

namespace Selection {
enum class Unit { Word, Line };
QTextCursor expand(QTextCursor hit, Unit unit);
QString text(const QTextCursor &selection);
struct Cut {
    GxView *view;
    quint64 frame;
    int rows;
    QPoint cursor;
    bool alternate;
    QString coverage;
};
void preview(QPlainTextEdit *screen, Cut cut, const Rectangle &rectangle);
} // namespace Selection
