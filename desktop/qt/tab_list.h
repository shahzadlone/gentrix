#pragma once

#include "colors.h"
#include "tab_button.h"
#include <QHBoxLayout>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QListWidget>
#include <QMouseEvent>
#include <QPointer>
#include <QPushButton>
#include <utility>

// The focused strip button and the chooser use the same gesture. A position
// or label may change during a press; the original button must still own it.
class TabActivation {
public:
    void cancel() { pending.clear(); }
    void revoke(QPushButton *button) { if (pending == button) cancel(); }

    bool filter(QWidget *owner, QPushButton *choice, QEvent *event)
    {
        switch (event->type()) {
        case QEvent::FocusOut:
        case QEvent::WindowDeactivate:
        case QEvent::WindowBlocked:
            composing = false;
            cancel();
            return false;
        case QEvent::InputMethod:
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
            cancel();
            return false;
        case QEvent::MouseButtonPress:
        case QEvent::MouseButtonDblClick:
            cancel();
            return false;
        case QEvent::KeyPress:
        case QEvent::KeyRelease:
            break;
        default:
            return false;
        }
        const auto &key = *static_cast<QKeyEvent *>(event);
        const bool press = event->type() == QEvent::KeyPress;
        if (press && !key.isAutoRepeat()) cancel();
        if (key.key() != Qt::Key_Return && key.key() != Qt::Key_Enter && key.key() != Qt::Key_Space)
            return false;
        event->accept();
        if (key.isAutoRepeat()) return true;
        const bool valid = choice && choice->isEnabled() && owner->hasFocus() && owner->isVisible() &&
                           owner->window()->isActiveWindow() && !composing &&
                           !(key.modifiers() & ~Qt::KeypadModifier) && !layoutCommit(key);
        if (press) {
            if (valid) {
                pending = choice;
                stroke = strokeId(key);
            }
        } else if (std::exchange(pending, {}) == choice && valid && stroke == strokeId(key)) {
            choice->click();
        }
        return true;
    }

private:
    QPointer<QPushButton> pending;
    quint64 stroke = 0;
    bool composing = false;
};

// An inline chooser rather than a popup: passive layout reconciliation must
// continue while the user is reading. Keep row positions pinned until closed.
class TabList final : public QListWidget {
public:
    TabList(QWidget *strip, QBoxLayout *tabs, QPushButton *highlight, QWidget *origin)
        : QListWidget(strip->window()), strip(strip), tabs(tabs), origin(origin)
    {
        setObjectName("moreTabsList");
        setAccessibleName("More tabs");
        setAccessibleDescription(strip->accessibleDescription() + ". Release Enter or Space to open the highlighted tab. Escape returns.");
        deskStyle(this, "QListWidget { border: 1px solid palette(link); background: palette(window); }"
                      "QListWidget::item { padding: 6px; } QListWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }"
                      "QListWidget::item:disabled { color: palette(shadow); }");
        setIconSize(QSize(36, 24));
        setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        setTextElideMode(Qt::ElideMiddle);
        setUniformItemSizes(true);
        setSelectionMode(SingleSelection);
        for (int i = 0; i < tabs->count(); ++i) {
            auto *button = static_cast<TabButton *>(tabs->itemAt(i)->widget());
            auto *item = new QListWidgetItem(button->icon(), button->fullTitle(), this);
            item->setData(Qt::UserRole, button->id);
            if (button->isChecked())
                item->setText("Current · " + item->text());
            item->setData(Qt::UserRole + 1, item->text());
            targets.append(button);
            connect(button, &QObject::destroyed, this, [item] {
                item->setText("Unavailable · " + item->data(Qt::UserRole + 1).toString());
                item->setToolTip(item->data(Qt::UserRole).toString());
                item->setData(Qt::AccessibleTextRole, item->text());
                item->setFlags(Qt::NoItemFlags);
            });
            if (button == highlight)
                setCurrentItem(item);
        }
        refreshBindings();
        connect(this, &QListWidget::currentItemChanged, this, &TabList::cancel);
        connect(this, &QListWidget::itemSelectionChanged, this, &TabList::cancel);
        connect(this, &QListWidget::itemClicked, this, &TabList::choose);
        place();
        show();
        raise();
        setFocus();
        scrollToItem(currentItem(), PositionAtCenter);
    }

    bool pointing() const { return !pointer.isNull(); }

    void revised(TabButton *button)
    {
        const int index = targets.indexOf(button);
        if (index < 0) return; // Arrived after the list opened.
        activation.revoke(button);
        if (pointer == button) pointer.clear();
        auto *entry = item(index);
        entry->setIcon(button->icon());
        auto title = QStringLiteral("Updated · ") + button->fullTitle();
        if (button->isChecked()) title.prepend("Current · ");
        entry->setData(Qt::UserRole + 1, title);
        describe(entry, button);
    }

    void refreshBindings()
    {
        // Rows stay pinned while open, but current bindings follow the live
        // strip. Removed targets never inherit a neighbor's shortcut.
        for (int i = 0; i < count(); ++i) {
            if (auto *button = targets.at(i).data()) describe(item(i), button);
        }
    }

    void place()
    {
        auto *desk = parentWidget();
        const auto bounds = QRect(strip->mapTo(desk, QPoint()), strip->size());
        const int width = qMin(400, desk->width() - 16);
        const int height = qMin(sizeHintForRow(0) * qMin(10, count()) + 4, desk->height() - 16);
        const bool rail = tabs->direction() == QBoxLayout::TopToBottom;
        const int x = !rail ? bounds.left() : bounds.right() + width + 8 < desk->width()
            ? bounds.right() + 1 : bounds.left() - width;
        const int y = rail ? bounds.top() : bounds.bottom() + height + 8 < desk->height()
            ? bounds.bottom() + 1 : bounds.top() - height;
        setGeometry(qBound(8, x, desk->width() - width - 8), qBound(8, y, desk->height() - height - 8), width, height);
    }

protected:
    bool event(QEvent *event) override
    {
        QPushButton *choice = nullptr;
        if (event->type() == QEvent::KeyPress || event->type() == QEvent::KeyRelease) {
            auto *item = currentItem();
            if (item && item->isSelected() && !item->isHidden()) choice = target(item);
        }
        return activation.filter(this, choice, event) || QListWidget::event(event);
    }

    bool viewportEvent(QEvent *event) override
    {
        if (event->type() == QEvent::UngrabMouse || event->type() == QEvent::TouchCancel || event->type() == QEvent::Hide)
            cancel();
        return QListWidget::viewportEvent(event);
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        cancel();
        QListWidget::mousePressEvent(event);
        if (event->buttons() == Qt::LeftButton && event->modifiers() == Qt::NoModifier) {
            auto *entry = itemAt(event->pos());
            if (entry && entry == currentItem() && entry->isSelected()) pointer = target(entry);
        }
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (event->button() != Qt::LeftButton || event->buttons() || event->modifiers()) pointer.clear();
        QListWidget::mouseReleaseEvent(event);
        pointer.clear();
    }

    void focusOutEvent(QFocusEvent *event) override
    {
        QListWidget::focusOutEvent(event);
        hide();
        deleteLater();
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        switch (event->key()) {
        case Qt::Key_Escape:
            if (origin && origin->isVisible() && origin->isEnabled())
                origin->setFocus();
            else if (auto *button = target(currentItem()))
                button->setFocus();
            else
                strip->setFocus();
            break;
        default:
            QListWidget::keyPressEvent(event);
        }
    }

private:
    static void describe(QListWidgetItem *entry, TabButton *button)
    {
        const auto text = entry->data(Qt::UserRole + 1).toString() + " · " + button->positionLabel();
        entry->setText(text);
        entry->setData(Qt::AccessibleTextRole, text + " · " + button->id);
        entry->setToolTip(button->toolTip());
    }

    void cancel()
    {
        activation.cancel();
        pointer.clear();
    }

    QPushButton *target(QListWidgetItem *item) const
    {
        return item ? targets.at(row(item)).data() : nullptr;
    }

    void choose(QListWidgetItem *item)
    {
        if (pointer && pointer == target(item) && item == currentItem() && item->isSelected() &&
            !item->isHidden() && hasFocus() && isVisible() && window()->isActiveWindow())
            pointer->click();
    }

    TabActivation activation;
    QWidget *strip;
    QBoxLayout *tabs;
    QPointer<QWidget> origin;
    QPointer<QPushButton> pointer;
    QList<QPointer<TabButton>> targets;
};
