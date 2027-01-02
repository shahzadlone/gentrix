#pragma once

#include <QJsonObject>
#include <QList>
#include <functional>

class QWidget;
class QDialog;

struct ToolChoice {
    QString name, detail, action;
    std::function<void()> choose;
};

struct ToolGroup {
    QString name, detail;
    QList<ToolChoice> choices;
    std::function<void()> open = {};
};

ToolGroup terminalTools(const QString &project, bool hasPane, std::function<void()> plain,
                        std::function<void()> folder);
void chooseTool(QWidget *window, const QString &title, const QString &destination, QList<ToolGroup> groups,
                const QJsonObject &keys, QDialog *stage = nullptr);
