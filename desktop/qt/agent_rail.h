#pragma once

#include "question_delivery.h"
#include "tree_place.h"
#include <QPersistentModelIndex>
#include <QPointer>
#include <QWidget>
#include <functional>

class QMenu;
class QSlider;
class QToolButton;
class QVBoxLayout;
class RailList;
class FocusDesk;

// A session bookmark here is just a private navigation destination. It
// neither associates a shell with a session nor asserts a running agent.
class AgentRail final : public QWidget {
    Q_OBJECT
public:
    AgentRail(QWidget *parent, RailList *spaces);
    static QString sessionKey(const QJsonObject &scope);
    bool contains(const QJsonObject &scope) const;
    bool toggle(const QJsonObject &scope, const QString &description);
    void observe(const QHash<QString, SessionQuestions> &matches, bool known, bool following);
    QString view() const;
    void setView(const QString &name);
    struct Reading {
        TreePlace top;
        quint64 series = 0, current = 0, delivery = 0;
        bool expanded = false, inbox = false, limited = false;
    };
    Reading reading() const;
    void restore(const Reading &reading);
    QSet<QString> questions(const QJsonObject &scope) const;
    enum class Open { Inspect, Tasks, Questions, Gather, Focus };
    bool hasPins() const;
    QPersistentModelIndex destination(const QString &command) const;
    void reveal(const QPersistentModelIndex &pin);
    quint64 orderRevision() const { return revision; }
    void attachFocus(FocusDesk *focus);
    void gather(const QJsonObject &instance, const LinkedPreview &preview, bool visibleOnly) const;
    std::function<void(const QJsonObject &, Open)> open;
    std::function<void()> leave;

signals:
    void membership(bool present);
    void orderChanged();
    void updated();

private:
    class PinOffer;
    PinOffer *magnet = nullptr;
    void cancelMenu();
    void showMenu(const QJsonObject &scope, const QPoint &point);
    QPointer<QMenu> offer;
    void arrange();
    void filter();
    int index(const QJsonObject &scope) const;
    RailList *spaces, *pins;
    QToolButton *spaceHeading, *agentHeading, *needs;
    QToolButton *nested, *inbox;
    QHash<QString, SessionQuestions> counts;
    quint64 nextPin = 0, series = 1, delivery = 0;
    QList<QPersistentModelIndex> visiblePins;
    quint64 revision = 0;
    bool known = false, following = false;
    int waiting = 0;
    QSlider *balance;
    QVBoxLayout *box;
};
