#pragma once

#include <QFont>
#include <functional>

class QJsonObject;
class QPalette;
class QPlainTextEdit;
class QWidget;

struct TerminalType {
    QFont font;
    QString warning;
};

TerminalType terminalType(const QJsonObject &appearance);
QSize textCapacity(const QPlainTextEdit &view, const QFont &font);
void previewType(QWidget *parent, const QJsonObject &appearance, const QPalette &palette,
                 std::function<void(const QString &, int)> choose);
