#pragma once

#include "keys.h"
#include "lifecycle.h"
#include "scene.h"
#include <QPainter>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QListWidget>
#include <utility>

// The selection is the displayed workspace. The focused row is only a
// candidate, including while a passive membership refresh is in flight.
class SpaceList final : public QListWidget {
public:
    explicit SpaceList(DeskScene *scene) : scene(scene)
    {
        entry.setObjectName("spaceEntry");
        connect(scene, &DeskScene::motionChanged, this, &SpaceList::settle);
        connect(&entry, &QVariantAnimation::valueChanged, this, [this] {
            if (active) viewport()->update(visualItemRect(active));
        });
        setAccessibleDescription("Arrows explore spaces. Enter opens one. Escape returns to the active space.");
        connect(this, &QListWidget::currentItemChanged, this, [this] { pending = QPersistentModelIndex(); });
    }

    void reflect(QListWidgetItem *item)
    {
        if (active == item && hasFocus()) return;
        const bool entering = active && active != item;
        if (entering) settle();
        active = item;
        restore();
        if (entering && isVisible() && !window()->isMinimized() && scene->effectiveMotion() != "Still")
            playSpaceEntry(entry, scene->effectiveMotion() == "Subtle");
    }

    void settle()
    {
        if (entry.state() != QAbstractAnimation::Stopped) {
            entry.stop();
            viewport()->update(visualItemRect(active));
        }
    }

private:
    void paintEvent(QPaintEvent *event) override
    {
        QListWidget::paintEvent(event);
        if (entry.state() == QAbstractAnimation::Stopped) return;
        QPainter p(viewport());
        paintSpaceEntry(p, visualItemRect(active), palette().link().color(), entry.currentValue().toDouble(),
                        scene->effectiveMotion() == "Subtle", isRightToLeft());
    }
    void restore()
    {
        if (active && (currentItem() != active || !active->isSelected()))
            setCurrentItem(active, QItemSelectionModel::ClearAndSelect);
    }

    QItemSelectionModel::SelectionFlags selectionCommand(const QModelIndex &, const QEvent *) const override
    {
        return QItemSelectionModel::NoUpdate;
    }

    bool event(QEvent *event) override
    {
        // Opening the launcher can resize the list during the very same
        // switch. Paint against the row's current rect, not a captured one.
        if (event->type() == QEvent::Hide || event->type() == QEvent::WindowDeactivate ||
            event->type() == QEvent::ScreenChangeInternal)
            settle();
        if (event->type() == QEvent::FocusOut || event->type() == QEvent::Hide || event->type() == QEvent::WindowDeactivate) {
            pending = QPersistentModelIndex();
            composing = false;
            restore();
        } else if (event->type() == QEvent::InputMethod) {
            pending = QPersistentModelIndex();
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        }
        return QListWidget::event(event);
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        pending = QPersistentModelIndex();
        QListWidget::mousePressEvent(event);
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        const bool plain = !composing && !(event->modifiers() & ~Qt::KeypadModifier) && !layoutCommit(*event);
        if (!event->isAutoRepeat()) pending = QPersistentModelIndex();
        switch (event->key()) {
        case Qt::Key_Return:
        case Qt::Key_Enter:
        case Qt::Key_Escape:
            if (plain && !event->isAutoRepeat()) {
                pending = indexFromItem(event->key() == Qt::Key_Escape ? active : currentItem());
                stroke = strokeId(*event);
            }
            return;
        }
        // Some platform styles skip cursor movement entirely with NoUpdate.
        if (plain) {
            CursorAction action;
            switch (event->key()) {
            case Qt::Key_Up: action = MoveUp; break;
            case Qt::Key_Down: action = MoveDown; break;
            case Qt::Key_PageUp: action = MovePageUp; break;
            case Qt::Key_PageDown: action = MovePageDown; break;
            case Qt::Key_Home: action = MoveHome; break;
            case Qt::Key_End: action = MoveEnd; break;
            default: return QListWidget::keyPressEvent(event);
            }
            const auto next = moveCursor(action, event->modifiers());
            if (next.isValid()) selectionModel()->setCurrentIndex(next, QItemSelectionModel::NoUpdate);
            return;
        }
        QListWidget::keyPressEvent(event);
    }

    void keyReleaseEvent(QKeyEvent *event) override
    {
        if (event->key() != Qt::Key_Return && event->key() != Qt::Key_Enter && event->key() != Qt::Key_Escape)
            return QListWidget::keyReleaseEvent(event);
        if (event->isAutoRepeat()) return;
        const auto target = std::exchange(pending, QPersistentModelIndex());
        if (!target.isValid() || stroke != strokeId(*event) || !hasFocus() || composing ||
            (event->modifiers() & ~Qt::KeypadModifier) || layoutCommit(*event)) return;
        if (event->key() == Qt::Key_Escape) restore();
        if (target == currentIndex()) emit itemActivated(currentItem());
    }

    DeskScene *scene;
    QVariantAnimation entry{this};
    QListWidgetItem *active = nullptr;
    QPersistentModelIndex pending;
    quint64 stroke = 0;
    bool composing = false;
};
