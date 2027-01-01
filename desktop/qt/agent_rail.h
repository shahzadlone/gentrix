#pragma once

#include <QJsonObject>
#include <QWidget>
#include <functional>

class QSlider;
class QToolButton;
class QVBoxLayout;
class RailList;

// A session bookmark here is just a private navigation destination. It
// neither associates a shell with a session nor asserts a running agent.
class AgentRail final : public QWidget {
    Q_OBJECT
public:
    AgentRail(QWidget *parent, RailList *spaces);
    bool contains(const QJsonObject &scope) const;
    bool toggle(const QJsonObject &scope, const QString &description);
    std::function<void(const QJsonObject &)> inspect;
    std::function<void()> leave;

private:
    void arrange();
    int index(const QJsonObject &scope) const;
    RailList *spaces, *pins;
    QToolButton *spaceHeading, *agentHeading;
    QSlider *balance;
    QVBoxLayout *box;
};
