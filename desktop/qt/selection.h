#pragma once

#include <QTextCursor>

class QPlainTextEdit;
class Rectangle;

namespace Selection {
enum class Unit { Word, Line };
QTextCursor expand(QTextCursor hit, Unit unit);
QString text(const QTextCursor &selection);
void preview(QPlainTextEdit *screen, quint64 frame, bool alternate, const Rectangle &rectangle);
} // namespace Selection
