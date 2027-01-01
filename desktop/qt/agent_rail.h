#pragma once

#include <QJsonObject>
#include <QSet>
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
    void observe(const QHash<QString, QSet<QString>> &matches, bool known, bool following);
    QSet<QString> questions(const QJsonObject &scope) const;
    std::function<void(const QJsonObject &)> inspect;
    std::function<void()> leave;

signals:
    void membership(bool present);
    void updated();

private:
    void arrange();
    void filter();
    int index(const QJsonObject &scope) const;
    RailList *spaces, *pins;
    QToolButton *spaceHeading, *agentHeading, *needs;
    QHash<QString, QSet<QString>> counts;
    bool known = false, following = false;
    int waiting = 0;
    QSlider *balance;
    QVBoxLayout *box;
};
