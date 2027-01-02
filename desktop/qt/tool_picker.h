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
ToolChoice programTool(const QString &project, std::function<void()> choose);
ToolGroup agentTool(std::function<void()> choose);
void chooseTool(QWidget *window, const QString &title, const QString &destination, QList<ToolGroup> groups,
                const QJsonObject &keys, QDialog *stage = nullptr);
