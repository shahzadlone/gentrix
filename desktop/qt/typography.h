#pragma once

#include <QFont>
#include <functional>

class QJsonObject;
class QPalette;
class QWidget;

struct TerminalType {
    QFont font;
    QString warning;
};

TerminalType terminalType(const QJsonObject &appearance);
void previewType(QWidget *parent, const QJsonObject &appearance, const QPalette &palette,
                 std::function<void(const QString &, int)> choose);
