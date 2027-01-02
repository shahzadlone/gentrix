#pragma once

#include "announce.h"
#include "colors.h"
#include "tab_button.h"
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QListWidget>
#include <QMouseEvent>
#include <QPointer>
#include <QPushButton>
#include <QScrollBar>

// An inline chooser rather than a popup: passive layout reconciliation must
// continue while the user is reading. Keep row positions pinned until closed.
class TabList final : public QListWidget {
public:
    TabList(QWidget *strip, QBoxLayout *tabs, QPushButton *highlight, QWidget *origin,
            const QString &edge = {}, bool reverse = false)
        : QListWidget(strip->window()), strip(strip), tabs(tabs), origin(origin)
    {
        setObjectName("moreTabsList");
        setAccessibleName(edge.isEmpty() ? "More tabs" : edge + " at opening · Nearest first");
        if (!edge.isEmpty()) {
            heading = new QLabel(accessibleName(), this);
            heading->setMargin(6);
            setViewportMargins(0, heading->sizeHint().height(), 0, 0);
        }
        const auto preview = static_cast<TabButton *>(highlight)->previewPanes ? QString(" J previews panes without switching.") : QString();
        help = ". Ctrl+C copies the tab ID." + preview + " Release Enter or Space to open the highlighted tab. Escape returns.";
        updateCounts();
        deskStyle(this, "QListWidget { border: 1px solid palette(link); background: palette(window); }"
                      "QListWidget::item { padding: 6px; } QListWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }"
                      "QListWidget::item:disabled { color: palette(shadow); }");
        setIconSize(QSize(36, 24));
        setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        setTextElideMode(Qt::ElideMiddle);
        setUniformItemSizes(true);
        setSelectionMode(SingleSelection);
        // Overflow is contiguous in strip order. Capture just this side;
        // later resizes change the counts, never the rows under the pointer.
        const int first = edge.isEmpty() ? 0 : tabs->indexOf(highlight);
        for (int i = first; i >= 0 && i < tabs->count(); i += reverse ? -1 : 1) {
            auto *button = static_cast<TabButton *>(tabs->itemAt(i)->widget());
            auto *item = new QListWidgetItem(button->icon(), button->fullTitle(), this);
            item->setData(Qt::UserRole, button->id);
            item->setData(Qt::UserRole + 1, item->text());
            targets.append(button);
            connect(button, &QObject::destroyed, this, [this, item] {
                const bool highlighted = item == currentItem() && item->isSelected() && hasFocus();
                const auto id = item->data(Qt::UserRole).toString();
                item->setText("Unavailable · " + item->data(Qt::UserRole + 1).toString());
                item->setToolTip(id);
                item->setData(Qt::AccessibleTextRole, item->text() + " · " + id);
                item->setFlags(Qt::NoItemFlags);
                if (highlighted) {
                    cancel();
                    announce(this, "Highlighted tab unavailable. Choose another tab or press Escape.");
                }
            });
            if (button == highlight)
                setCurrentItem(item);
        }
        refreshBindings();
        // Allow room for direct and leader bindings. Measure once so live
        // revisions cannot move a chooser while someone is pointing at it.
        preferredWidth = qBound(400, sizeHintForColumn(0) + 2 * frameWidth() + verticalScrollBar()->sizeHint().width(), 760);
        connect(this, &QListWidget::currentItemChanged, this, &TabList::cancel);
        connect(this, &QListWidget::itemSelectionChanged, this, &TabList::cancel);
        connect(verticalScrollBar(), &QScrollBar::valueChanged, this, &TabList::cancel);
        connect(this, &QListWidget::itemClicked, this, &TabList::choose);
        place();
        show();
        raise();
        setFocus();
        scrollToItem(currentItem(), PositionAtCenter);
    }

    bool pointing() const { return !pointer.isNull(); }

    void updateCounts()
    {
        setAccessibleDescription(strip->accessibleDescription() + help);
    }

    void revised(TabButton *button)
    {
        const int index = targets.indexOf(button);
        if (index < 0) return; // Arrived after the list opened.
        activation.revoke(button);
        if (pointer == button) pointer.clear();
        auto *entry = item(index);
        entry->setIcon(button->icon());
        entry->setData(Qt::UserRole + 1, QStringLiteral("Updated · ") + button->fullTitle());
        describe(entry, button);
        if (entry == currentItem() && entry->isSelected() && hasFocus())
            announce(this, "Highlighted tab layout updated. Review before opening.");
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
        const int width = qMin(preferredWidth, desk->width() - 16);
        const int header = viewportMargins().top();
        const int height = qMin(header + sizeHintForRow(0) * qMin(10, count()) + 4, desk->height() - 16);
        if (heading) heading->setGeometry(frameWidth(), frameWidth(), width - 2 * frameWidth(), header);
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
        TabButton *choice = nullptr;
        if (event->type() == QEvent::KeyPress || event->type() == QEvent::KeyRelease) {
            auto *item = currentItem();
            if (item && item->isSelected() && !item->isHidden()) choice = target(item);
        }
        if (activation.filter(this, choice, event, choice ? choice->previewPanes : nullptr)) {
            if (activation.armed() && revealFocusedRow(this)) cancel();
            return true;
        }
        if (event->type() == QEvent::KeyPress) {
            const auto &key = *static_cast<QKeyEvent *>(event);
            if (key.matches(QKeySequence::Copy)) {
                cancel();
                if (activation.available(this, choice) && !key.isAutoRepeat() && !layoutCommit(key) && !revealFocusedRow(this))
                    choice->copyId();
                return true;
            }
        }
        return QListWidget::event(event);
    }

    bool viewportEvent(QEvent *event) override
    {
        if (event->type() == QEvent::UngrabMouse || event->type() == QEvent::TouchCancel || event->type() == QEvent::Hide ||
            (event->type() == QEvent::Resize && currentItem() &&
             !viewport()->rect().contains(0, visualItemRect(currentItem()).center().y())))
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
        auto text = entry->data(Qt::UserRole + 1).toString() + " · " + button->positionLabel();
        if (button->isChecked()) text.prepend("Current · ");
        entry->setText(text);
        entry->setData(Qt::AccessibleTextRole, text + " · " + button->id);
        entry->setToolTip(button->toolTip());
    }

    void cancel()
    {
        activation.cancel();
        pointer.clear();
    }

    TabButton *target(QListWidgetItem *item) const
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
    int preferredWidth;
    QString help;
    QLabel *heading = nullptr;
    QWidget *strip;
    QBoxLayout *tabs;
    QPointer<QWidget> origin;
    QPointer<QPushButton> pointer;
    QList<QPointer<TabButton>> targets;
};
