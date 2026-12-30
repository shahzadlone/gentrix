#pragma once

#include "keys.h"

#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QPushButton>
#include <QTreeWidget>

// The query and results share a preview, not a keystroke. Cancel on every
// new projection or choice, even after a round trip to the same result.
class ListActivation final {
public:
    ListActivation(QTreeWidget *rows, QPushButton *action) : rows(rows), action(action) {}

    bool composing() const { return preedit; }
    void cancel() { owner = nullptr; }

    bool filter(QObject *object, QEvent *event)
    {
        if (event->type() == QEvent::InputMethod) {
            cancel();
            preedit = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        }
        if (event->type() == QEvent::FocusOut || event->type() == QEvent::Hide) {
            cancel();
            preedit = false;
        }
        if (event->type() != QEvent::KeyPress && event->type() != QEvent::KeyRelease &&
            event->type() != QEvent::ShortcutOverride) return false;
        const auto &key = *static_cast<QKeyEvent *>(event);
        if (key.key() != Qt::Key_Return && key.key() != Qt::Key_Enter) return false;
        const bool plain = !preedit && !(key.modifiers() & ~Qt::KeypadModifier) && !layoutCommit(key);
        if (event->type() == QEvent::KeyRelease) {
            if (key.isAutoRepeat()) return false;
            const auto *row = rows->currentItem();
            const bool commit = plain && owner == object && stroke == strokeId(key) && action->isEnabled() &&
                                row && row->isSelected() && !row->isHidden();
            cancel();
            if (commit) action->click();
            return commit;
        }
        if (!plain) return false;
        event->accept();
        if (event->type() == QEvent::KeyPress && !key.isAutoRepeat()) {
            owner = action->isEnabled() ? object : nullptr;
            stroke = strokeId(key);
        }
        return true;
    }

private:
    QTreeWidget *rows;
    QPushButton *action;
    QObject *owner = nullptr;
    quint64 stroke = 0;
    bool preedit = false;
};
