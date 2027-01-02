#pragma once

#include "keys.h"
#include "lifecycle.h"
#include "scene.h"
#include <QApplication>
#include <QContextMenuEvent>
#include <QMouseEvent>
#include <QSignalBlocker>
#include <functional>
#include <QPainter>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QListWidget>
#include <QScrollBar>
#include <utility>

// The selection is the displayed workspace. The focused row is only a
// candidate, including while a passive membership refresh is in flight.
class RailList final : public QListWidget {
public:
    explicit RailList(DeskScene *scene) : scene(scene)
    {
        if (scene) {
            entry.setObjectName("spaceEntry");
            connect(scene, &DeskScene::motionChanged, this, &RailList::settle);
        }
        connect(&entry, &QVariantAnimation::valueChanged, this, [this] {
            if (active) viewport()->update(visualItemRect(active));
        });
        setAccessibleDescription("Arrows explore spaces. Enter opens one. Escape returns to the active space.");
        connect(this, &QListWidget::currentItemChanged, this, [this] { pending = QPersistentModelIndex(); });
        connect(verticalScrollBar(), &QScrollBar::valueChanged, this, [this] { pending = QPersistentModelIndex(); });
    }

    static constexpr int DisplayName = Qt::UserRole + 4;
    static QString previewTab(const QListWidgetItem *item) { return item->data(Tab).toString(); }

    // A space ID survives changes to its previewed tab and the number of
    // open or parked tabs. Neither can inherit a pending visit.
    void preview(QListWidgetItem *item, const QString &caption, const QString &tab, const QString &revision)
    {
        if (item->text() == caption && item->data(Tab).toString() == tab && item->data(Revision).toString() == revision) return;
        if (pending.isValid() && indexFromItem(item) == pending) changed = true;
        item->setText(caption);
        item->setData(Tab, tab);
        item->setData(Revision, revision);
    }

    bool pointing() const { return pointer && pending.isValid(); }
    void revoke() { pending = QPersistentModelIndex(); leaving = false; }
    std::function<void()> changedDuringVisit;
    std::function<void()> leave;
    std::function<void(QListWidgetItem *, QPoint)> actions;
    std::function<void(QListWidgetItem *)> copy;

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
        if (event->type() == QEvent::FocusOut || event->type() == QEvent::Hide || event->type() == QEvent::WindowDeactivate ||
            event->type() == QEvent::WindowBlocked || event->type() == QEvent::EnabledChange) {
            revoke();
            composing = false;
            restore();
        } else if (event->type() == QEvent::InputMethod) {
            revoke();
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        }
        return QListWidget::event(event);
    }

    bool viewportEvent(QEvent *event) override
    {
        if (event->type() == QEvent::UngrabMouse || event->type() == QEvent::TouchCancel || event->type() == QEvent::Hide ||
            (event->type() == QEvent::Resize && pending.isValid() &&
             !viewport()->rect().contains(0, visualRect(pending).center().y())))
            pending = QPersistentModelIndex();
        return QListWidget::viewportEvent(event);
    }

    void contextMenuEvent(QContextMenuEvent *event) override
    {
        if (!actions) return QListWidget::contextMenuEvent(event);
        revoke();
        if (composing) return;
        const bool keyboard = event->reason() == QContextMenuEvent::Keyboard;
        if (keyboard && revealFocusedRow(this)) return;
        auto *row = keyboard ? currentItem() : itemAt(event->pos());
        if (!row || row->isHidden()) return;
        setCurrentItem(row, QItemSelectionModel::NoUpdate);
        actions(row, keyboard ? viewport()->mapToGlobal(visualItemRect(row).center()) : event->globalPos());
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        pending = QPersistentModelIndex();
        QListWidget::mousePressEvent(event);
        if (event->buttons() == Qt::LeftButton && !event->modifiers() && !composing) {
            pointer = true;
            changed = false;
            pending = indexAt(event->pos());
        }
    }

    void mouseDoubleClickEvent(QMouseEvent *event) override
    {
        // A single release already opened the space. Do not activate a
        // different row which landed under the second press after reflow.
        pending = QPersistentModelIndex();
        event->accept();
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        // Some styles also emit activated() on a single mouse click. Only
        // the checked release may open the row, independent of that setting.
        {
            const QSignalBlocker block(this);
            QListWidget::mouseReleaseEvent(event);
        }
        if (!pointing()) return;
        const auto target = std::exchange(pending, QPersistentModelIndex());
        if (event->button() != Qt::LeftButton || event->buttons() || event->modifiers() ||
            !viewport()->rect().contains(event->pos()) || indexAt(event->pos()) != target ||
            !window()->isActiveWindow() || QApplication::activeModalWidget() || QApplication::activePopupWidget()) return;
        if (changed) return changedDuringVisit();
        emit itemActivated(itemFromIndex(target));
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        const bool plain = !composing && !(event->modifiers() & ~Qt::KeypadModifier) && !layoutCommit(*event);
        if (!event->isAutoRepeat()) revoke();
        if (copy && event->matches(QKeySequence::Copy)) {
            auto *row = currentItem();
            if (row && !row->isHidden() && hasFocus() && window()->isActiveWindow() && !event->isAutoRepeat() &&
                !composing && !layoutCommit(*event) && !QApplication::activeModalWidget() && !QApplication::activePopupWidget() &&
                !revealFocusedRow(this)) copy(row);
            return;
        }
        switch (event->key()) {
        case Qt::Key_Space:
            if (!actions) return QListWidget::keyPressEvent(event);
            [[fallthrough]];
        case Qt::Key_Return:
        case Qt::Key_Enter:
        case Qt::Key_Escape:
            if (plain && !event->isAutoRepeat()) {
                pointer = changed = false;
                if (event->key() != Qt::Key_Escape && revealFocusedRow(this)) return;
                leaving = event->key() == Qt::Key_Escape && bool(leave);
                if (!leaving) pending = indexFromItem(event->key() == Qt::Key_Escape ? active : currentItem());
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
        const bool menu = event->key() == Qt::Key_Space && bool(actions);
        if (!menu && event->key() != Qt::Key_Return && event->key() != Qt::Key_Enter && event->key() != Qt::Key_Escape)
            return QListWidget::keyReleaseEvent(event);
        if (event->isAutoRepeat() || pointer) return;
        const auto target = std::exchange(pending, QPersistentModelIndex());
        const bool returning = std::exchange(leaving, false);
        if (stroke != strokeId(*event) || !hasFocus() || composing ||
            (event->modifiers() & ~Qt::KeypadModifier) || layoutCommit(*event)) return;
        if (returning && event->key() == Qt::Key_Escape) return leave();
        if (!target.isValid() || isRowHidden(target.row())) return;
        if (changed) return changedDuringVisit();
        if (event->key() == Qt::Key_Escape) restore();
        if (target != currentIndex()) return;
        if (menu) return actions(currentItem(), viewport()->mapToGlobal(visualRect(target).center()));
        emit itemActivated(currentItem());
    }

    static constexpr int Tab = Qt::UserRole + 2, Revision = Qt::UserRole + 3;
    DeskScene *scene;
    QVariantAnimation entry{this};
    QListWidgetItem *active = nullptr;
    QPersistentModelIndex pending;
    quint64 stroke = 0;
    bool composing = false;
    bool pointer = false, changed = false, leaving = false;
};
