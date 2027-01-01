#pragma once

#include "list_activation.h"
#include "palette.h"
#include "rearrange.h"

#include <QWidget>

class QVBoxLayout;
class QSplitter;
class QLabel;
class QScrollArea;

// One private surface per workspace. Its links are native session identities,
// not pane attachments, writer grants or instructions to resume a process.
class FocusDesk final : public QWidget {
    Q_OBJECT
public:
    explicit FocusDesk(QWidget *parent);
    int keep(const QList<GatherSession> &sessions);
    bool contains(const QJsonObject &scope) const { return included.contains(scope); }
    void available(const QJsonObject &instance, bool pins, bool projects);
    void setHome(Ticket ticket);
    const Ticket &home() const { return origin; }
    void enter();
    struct Reading {
        struct Place {
            QString seat;
            int path, anchor, position, top;
        };
        QList<Place> places;
        QPointer<QWidget> control;
        QString corner;
        QPoint offset;
    };
    Reading reading() const;
    void leaveView();
    void restore(const Reading &reading);
    std::function<void(bool pins)> gather;
    std::function<void()> browse;
    std::function<void(const QJsonObject &)> tasks, inspect;
    std::function<void(const QJsonObject &)> preview;
    QList<GatherSession> links() const;
    GripDrop pinTarget(const QJsonObject &scope, QPoint global) const;
    void placePin(const QJsonObject &scope, const GripDrop &target);

signals:
    void countChanged(int count);
    void layoutChanged();
    void leave();
    void projectsRequested();

private:
    struct View;
    View *createView(const GatherSession &session);
    void updateCount();
    void revised();
    void replace(QWidget *seat, QWidget *next);
    void lift(View *source);
    void insert(View *source, View *anchor, const QString &side);
    void moveView(View *source, View *target, const QString &side);
    void arrange(View *source);
    void rotate(QSplitter *pair);
    void reviewShare(QSplitter *pair, View *source);
    QSplitter *divider(Qt::Orientation axis);
    void refresh();
    void confirmClear();
    void remove(View *view);
    void keyPressEvent(QKeyEvent *event) override;
    Reading retained;
    QScrollArea *scroll;
    QVBoxLayout *tree;
    QLabel *summary, *notice;
    QPushButton *fromHome, *pins, *projects, *sessions, *compare, *check, *clear;
    Ticket origin;
    QJsonObject owner;
    QList<View *> views;
    QHash<QJsonValue, View *> included;
    quint64 serial = 0, generation = 0;
    QString revision;
    QHash<QString, QWidget *> seats;
    GripHost grips;
    QObject *reader = nullptr;
    ButtonActivation activation;
};
