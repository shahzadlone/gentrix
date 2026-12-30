#pragma once

#include "keys.h"

#include <QApplication>
#include <QDialog>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QPointer>
#include <QPushButton>
#include <QTreeWidget>
#include <utility>

// accept() emits finished synchronously. A handler may have already opened
// a newer dialog by the time it returns. Never close or launch over that peer.
inline bool acceptLayer(QDialog *dialog, QDialog *parent = nullptr)
{
    if (QApplication::activeModalWidget() != dialog) return false;
    QPointer<QDialog> current(dialog), next(parent);
    dialog->accept();
    return current && !current->isVisible() && (!parent || next) && QApplication::activeModalWidget() == next.data();
}

// Invalidate a held confirmation on any new preview, even a round trip to
// the same choice. Hiding or covering the review also ends the gesture.
class ButtonActivation : public QObject {
public:
    explicit ButtonActivation(QWidget *layer) { layer->installEventFilter(this); }
    virtual void cancel() { pressed = nullptr; }

    // Clicks include Space and accessibility activation. A button can stay
    // enabled across a change of destination, so check the entire gesture.
    template<class F> void bind(QPushButton *button, F run)
    {
        connect(button, &QPushButton::pressed, this, [this, button] {
            cancel();
            if (available(button)) pressed = button;
        });
        connect(button, &QPushButton::clicked, this, [this, button, run = std::move(run)] {
            if (std::exchange(pressed, nullptr) == button && available(button)) run();
        });
    }

protected:
    bool preedit = false;
    bool available(QPushButton *button) const
    {
        auto *modal = QApplication::activeModalWidget();
        return !preedit && button->isEnabled() && button->isVisible() &&
               button->window() == (modal ? modal : QApplication::activeWindow());
    }

private:
    bool eventFilter(QObject *, QEvent *event) override
    {
        if (event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate || event->type() == QEvent::Hide)
            cancel();
        return false;
    }

    QPushButton *pressed = nullptr;
};

// The query and results share a preview, not a keystroke.
class ListActivation final : public ButtonActivation {
public:
    template<class Rows> ListActivation(QWidget *layer, Rows *rows, QPushButton *action)
        : ButtonActivation(layer), selected([rows] {
            const auto *row = rows->currentItem();
            return row && row->isSelected() && !row->isHidden();
        }), action(action) {}

    bool composing() const { return preedit; }
    void cancel() override { owner = nullptr; ButtonActivation::cancel(); }

    bool filter(QObject *object, QEvent *event, QPushButton *submit = nullptr)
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
        auto *button = submit ? submit : action;
        if (event->type() == QEvent::KeyRelease) {
            if (key.isAutoRepeat()) return false;
            const bool commit = plain && owner == object && stroke == strokeId(key) && available(button) &&
                                (submit || selected());
            cancel();
            if (commit) button->click();
            return commit;
        }
        if (!plain) return false;
        event->accept();
        if (event->type() == QEvent::KeyPress && !key.isAutoRepeat()) {
            owner = available(button) ? object : nullptr;
            stroke = strokeId(key);
        }
        return true;
    }

private:
    const std::function<bool()> selected;
    QPushButton *action;
    QObject *owner = nullptr;
    quint64 stroke = 0;
};
