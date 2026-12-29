#pragma once

#include "colors.h"
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QListWidget>
#include <QPointer>
#include <QPushButton>

// An inline chooser rather than a popup: passive layout reconciliation must
// continue while the user is reading. Keep row positions pinned until closed.
class TabList final : public QListWidget {
public:
    TabList(QWidget *strip, QHBoxLayout *tabs, QPushButton *highlight, QWidget *origin)
        : QListWidget(strip->window()), strip(strip), origin(origin)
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
            auto *button = static_cast<QPushButton *>(tabs->itemAt(i)->widget());
            auto *item = new QListWidgetItem(button->icon(), button->text().replace("&&", "&"), this);
            const auto id = button->accessibleName();
            item->setData(Qt::UserRole, id);
            item->setToolTip(id.toHtmlEscaped());
            if (button->isChecked())
                item->setText("Current · " + item->text());
            item->setData(Qt::AccessibleTextRole, item->text() + " · " + id);
            targets.append(button);
            connect(button, &QObject::destroyed, this, [item] {
                item->setText("Unavailable · " + item->text());
                item->setData(Qt::AccessibleTextRole, item->text());
                item->setFlags(Qt::NoItemFlags);
            });
            if (button == highlight)
                setCurrentItem(item);
        }
        connect(this, &QListWidget::itemClicked, this, &TabList::choose);
        place();
        show();
        raise();
        setFocus();
        scrollToItem(currentItem(), PositionAtCenter);
    }

    void place()
    {
        auto *desk = parentWidget();
        const auto origin = strip->mapTo(desk, QPoint(0, strip->height()));
        const int width = qMin(400, desk->width() - 16);
        const int height = qMin(sizeHintForRow(0) * qMin(10, count()) + 4, desk->height() - origin.y() - 8);
        setGeometry(qMin(origin.x(), desk->width() - width - 8), origin.y(), width, height);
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
    QPointer<QWidget> origin;
    QList<QPointer<QPushButton>> targets;
};
