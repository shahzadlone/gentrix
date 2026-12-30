#pragma once

#include "output_anchor.h"

#include <QPointer>
#include <QWidget>
#include <functional>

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

enum class Access { Observe, Request, Write, TemporaryObserve, TemporaryWrite, ColdObserve, ColdRequest };
QWidget *makePane(QWidget *parent, const QString &id, Access access, InputFence &fence,
                  std::function<bool()> dismiss = {}, QWidget *grip = nullptr, const QByteArray &selection = {},
                  QAction *minimize = nullptr, QAction *remove = nullptr);
void watchMinimizedPane(QWidget *pane, QAction *restore);
OutputAnchor heldOutputPosition(QWidget *pane, const QJsonObject &target);
void restoreHeldOutput(QWidget *pane, const QJsonObject &target, const OutputAnchor &anchor);

// Only for widgets returned by makePane. Completion means the keeper
// acknowledged every queued gesture and the writer's detach, not guest exit.
bool canDrainPane(QWidget *pane);
void drainPane(QWidget *pane, std::function<void(bool)> done);
void resumePane(QWidget *pane);
// Only a failed stream with a pinned target can be reconnected.
void reconnectPane(QWidget *pane);
void interruptPane(QWidget *pane, const Ticket &ticket, const QJsonObject &program);
void commitPaneDivider(QWidget *pane);
