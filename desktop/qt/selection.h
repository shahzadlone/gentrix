#pragma once

#include "gentrix.h"
#include <QPlainTextEdit>
#include <QPoint>
#include <QTextCursor>

class Rectangle;

namespace Selection {
// Qt's default selection MIME data includes rich text even for a
// QPlainTextEdit. Only the Capture dialog's Copy button may add HTML.
class PlainOutput : public QPlainTextEdit {
public:
    using QPlainTextEdit::QPlainTextEdit;

private:
    QMimeData *createMimeDataFromSelection() const override;
};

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
