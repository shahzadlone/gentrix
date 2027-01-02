#pragma once

#include "output_anchor.h"

#include <QPointer>
#include <QWidget>
#include <functional>
#include <optional>

class KeyTable;
class QAction;
struct Ticket;

// A platform commit can arrive at the new focus object after reset. Once an
// unfinished composition is cancelled, require a fresh start in this window.
struct InputFence {
    bool cancelledPreedit = false;
    bool composing = false;
    QPointer<KeyTable> keys;
};

enum class Access { Observe, Write, TemporaryObserve, TemporaryWrite, ColdObserve, ColdRequest,
                    BoundObserve, BoundRequest, BoundWrite };
QWidget *makePane(QWidget *parent, const QString &id, Access access, InputFence &fence,
                  std::function<bool()> dismiss = {}, QWidget *grip = nullptr, const QByteArray &selection = {},
                  QAction *minimize = nullptr, QAction *remove = nullptr);
void watchMinimizedPane(QWidget *pane, QAction *restore);
void watchPaneFailure(QWidget *pane, std::function<void(bool)> changed);
// Empty until an observer has presented a frame of this exact occupant.
QString observerDisplay(QWidget *pane, const QJsonObject &target);
QSize observerCapacity(QWidget *pane, const QJsonObject &target);
// Null if we have no local frame for this exact occupant. Never wakes a cold reader.
QJsonValue localPaneControls(QWidget *pane, const QJsonObject &target);

// Only the held coordinates participate in explicit durable Recovery focus.
// A live visit can remember an override or the choice to follow the profile.
struct PaneVisit {
    OutputAnchor held;
    std::optional<int> textPixels;
    qreal advance = 0;
};
PaneVisit paneVisit(QWidget *pane, const QJsonObject &target);
void restorePaneVisit(QWidget *pane, const QJsonObject &target, const PaneVisit &visit);

// Only for widgets returned by makePane. Completion means the keeper
// acknowledged every queued gesture and the writer's detach, not guest exit.
bool canDrainPane(QWidget *pane);
void drainPane(QWidget *pane, std::function<void(bool)> done);
void resumePane(QWidget *pane);
// Only a failed stream with a pinned target can be reconnected.
void reconnectPane(QWidget *pane);
void interruptPane(QWidget *pane, const Ticket &ticket, const QJsonObject &program);
bool canLeavePaneOnHover(QWidget *pane);
// Internal comparison only. Empty when this view cannot automatically resize.
QString paneDividerGrant(QWidget *pane);
void commitPaneDivider(QWidget *pane);
