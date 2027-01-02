#pragma once

#include <QFont>
#include <functional>

class QJsonObject;
class QPalette;
class QPlainTextEdit;
class QWidget;

struct TerminalType {
    static constexpr int DefaultPadding = 4;
    QFont font;
    QString warning;
    int padding = DefaultPadding;
    QString ligatures = QStringLiteral("font");
};

TerminalType terminalType(const QJsonObject &appearance);
QSize textCapacity(const QPlainTextEdit &view, const QFont &font);
void previewType(QWidget *parent, const QJsonObject &appearance, const QPalette &palette,
                 std::function<void(const QString &, int, int, const QString &)> choose);
