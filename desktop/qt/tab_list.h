#pragma once

#include "colors.h"
#include "tab_button.h"
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QListWidget>
#include <QPointer>
#include <QPushButton>

// An inline chooser rather than a popup: passive layout reconciliation must
// continue while the user is reading. Keep row positions pinned until closed.
class TabList final : public QListWidget {
public:
    TabList(QWidget *strip, QBoxLayout *tabs, QPushButton *highlight, QWidget *origin)
        : QListWidget(strip->window()), strip(strip), tabs(tabs), origin(origin)
    {
        setObjectName("moreTabsList");
        setAccessibleName("More tabs");
        setAccessibleDescription(strip->accessibleDescription() + ". Enter opens the highlighted tab. Escape returns.");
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
            auto *item = new QListWidgetItem(button->icon(), button->text().replace("&&", "&"), this);
            const auto id = button->accessibleName();
            item->setData(Qt::UserRole, id);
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
        connect(this, &QListWidget::itemClicked, this, &TabList::choose);
        place();
        show();
        raise();
        setFocus();
        scrollToItem(currentItem(), PositionAtCenter);
    }

    void refreshBindings()
    {
        // Rows stay pinned while open, but current bindings follow the live
        // strip. Removed targets never inherit a neighbor's shortcut.
        for (int i = 0; i < count(); ++i) {
            if (auto *button = targets.at(i).data()) {
                auto *entry = item(i);
                const auto text = entry->data(Qt::UserRole + 1).toString() + " · " + button->positionLabel();
                entry->setText(text);
                entry->setData(Qt::AccessibleTextRole, text + " · " + button->accessibleName());
                entry->setToolTip(button->toolTip());
            }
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
        case Qt::Key_Return: case Qt::Key_Enter: case Qt::Key_Space:
            if (!event->isAutoRepeat())
                choose(currentItem());
            break;
        default:
            QListWidget::keyPressEvent(event);
        }
    }

private:
    QPushButton *target(QListWidgetItem *item) const
    {
        return item ? targets.at(row(item)).data() : nullptr;
    }

    void choose(QListWidgetItem *item)
    {
        if (auto *button = target(item))
            button->click();
    }

    QWidget *strip;
    QBoxLayout *tabs;
    QPointer<QWidget> origin;
    QList<QPointer<TabButton>> targets;
};
