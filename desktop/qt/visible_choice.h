#pragma once

#include "announce.h"
#include "list_activation.h"

#include <QLabel>
#include <QScrollBar>

// List focus only. Text fields keep digits, and confirmation still needs a
// fresh gesture. In particular, a held digit cannot follow a new filter.
template<class Lookup>
bool previewDigit(QEvent *event, QTreeWidget *rows, ButtonActivation &activation, QLabel *hint, Lookup at)
{
    if (event->type() != QEvent::ShortcutOverride && event->type() != QEvent::KeyPress) return false;
    const auto &key = *static_cast<QKeyEvent *>(event);
    if ((key.modifiers() & ~Qt::KeypadModifier) || layoutCommit(key) ||
        key.key() < Qt::Key_1 || key.key() > Qt::Key_9) return false;
    event->accept();
    if (event->type() == QEvent::ShortcutOverride || key.isAutoRepeat()) return true;
    activation.cancel();
    const int slot = key.key() - Qt::Key_1;
    auto *target = at(slot);
    rows->setCurrentItem(target, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
    if (target) rows->scrollToItem(target);
    else {
        hint->setText(QString("No choice at %1 · Select a row").arg(slot + 1));
        announce(hint, hint->text());
    }
    return true;
}

// Keep the scope, verification result and any outstanding receipt visible
// when revealing a choice. This hint belongs to one reading position only.
template<class Rows> QLabel *choiceHint(Rows *rows)
{
    auto *hint = new QLabel;
    hint->setObjectName("selectionHint");
    hint->setTextFormat(Qt::PlainText);
    QObject::connect(rows, &Rows::itemSelectionChanged, hint, &QLabel::clear);
    QObject::connect(rows, &Rows::currentItemChanged, hint, &QLabel::clear);
    QObject::connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, hint, &QLabel::clear);
    return hint;
}

// The reading position can differ from the selection. A held gesture may
// not follow the selection out of view and back, even if its ID never changes.
class VisibleChoice final : public QObject {
public:
    VisibleChoice(QAbstractItemView *rows, ButtonActivation &activation) : rows(rows), activation(activation)
    {
        rows->viewport()->installEventFilter(this);
        // A button press can also begin while the choice is offscreen.
        // Bringing it into view during that press is not a confirmation.
        connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, &activation, &ButtonActivation::cancel);
    }

    void cancel() { activation.cancel(); }

    template<class F> void bind(QPushButton *button, QLabel *guide, F run)
    {
        activation.bind(button, [this, guide, run = std::move(run)] {
            if (review(guide)) run();
        });
    }

    bool review(QLabel *guide)
    {
        const auto current = rows->currentIndex();
        if (!current.isValid() || !rows->selectionModel()->isSelected(current)) return false;
        if (!reveal()) return !rows->visualRect(current).isEmpty();
        guide->setText("Selection shown · Check the preview and repeat the action.");
        announce(guide, guide->text());
        return false;
    }

    bool reveal()
    {
        if (!offscreen()) return false;
        activation.cancel();
        rows->scrollTo(rows->currentIndex(), QAbstractItemView::PositionAtCenter);
        return true;
    }

private:
    bool offscreen() const
    {
        const auto current = rows->currentIndex();
        if (!current.isValid() || !rows->selectionModel()->isSelected(current)) return false;
        const auto rect = rows->visualRect(current);
        // A wide table can scroll horizontally. Its row center on the x
        // axis may never fit, even with the first column fully visible.
        return !rect.isEmpty() && !rows->viewport()->rect().contains(0, rect.center().y());
    }

    bool eventFilter(QObject *, QEvent *event) override
    {
        if (event->type() == QEvent::Resize && offscreen()) activation.cancel();
        return false;
    }

    QAbstractItemView *const rows;
    ButtonActivation &activation;
};
