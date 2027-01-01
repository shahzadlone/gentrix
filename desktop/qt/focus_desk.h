#pragma once

#include "list_activation.h"
#include "palette.h"

#include <QWidget>

class QGridLayout;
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
    void enter();
    std::function<void(bool pins)> gather;
    std::function<void(const QJsonObject &)> tasks;
    QList<GatherSession> links() const;

signals:
    void countChanged(int count);
    void leave();
    void projectsRequested();

private:
    struct View;
    void updateCount();
    void arrange();
    void refresh();
    void confirmClear();
    void remove(View *view);
    bool eventFilter(QObject *target, QEvent *event) override;
    void keyPressEvent(QKeyEvent *event) override;
    QScrollArea *scroll;
    QGridLayout *grid;
    QLabel *summary, *notice;
    QPushButton *pins, *projects, *compare, *check, *clear;
    QJsonObject owner;
    QList<View *> views;
    QHash<QJsonValue, View *> included;
    int columns = 0;
    QObject *reader = nullptr;
    ButtonActivation activation;
};
