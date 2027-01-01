#pragma once

#include "colors.h"
#include "tab_button.h"
#include "visible_choice.h"
#include <QDialog>
#include <QLabel>
#include <QListWidget>
#include <QVBoxLayout>
#include <algorithm>
#include <functional>

// Capture rows in this window's order. The modal freezes the local snapshot;
// the ensuing host review must still match its IDs and revisions exactly.
class TabSelection final : public QDialog {
public:
    using Review = std::function<void(const QStringList &)>;
    TabSelection(QWidget *parent, const QList<TabButton *> &tabs, TabButton *anchor,
                 bool canMove, Review reviewMove, Review reviewPark) : QDialog(parent)
    {
        setObjectName("selectTabsDialog");
        setWindowTitle("Select tabs");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(620, 470);
        deskStyle(this, "QListWidget { background: palette(base); border: 1px solid palette(mid); }"
                        "QListWidget:focus { border-color: palette(link); } QListWidget::item { padding: 6px; }"
                        "QListWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }");
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("Use Shift for a range, Ctrl to add or remove individual tabs, or Ctrl+A for all. "
                                "Review every pane before moving or parking. Pinned tabs can move but cannot park.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *list = new QListWidget;
        list->setObjectName("tabSelection");
        list->setAccessibleName("Tabs in this space");
        list->setSelectionMode(QAbstractItemView::ExtendedSelection);
        list->setIconSize({36, 24});
        list->setUniformItemSizes(true);
        list->setTextElideMode(Qt::ElideMiddle);
        box->addWidget(list, 1);
        auto *hint = choiceHint(list);
        box->addWidget(hint);
        for (auto *tab : tabs) {
            const auto text = (tab->isChecked() ? QString("Current · ") : QString()) +
                tab->fullTitle() + " · " + tab->positionLabel();
            auto *item = new QListWidgetItem(tab->icon(), text, list);
            item->setData(Qt::UserRole, tab->id);
            item->setData(Qt::UserRole + 1, tab->pinned);
            item->setData(Qt::AccessibleTextRole, text + " · " + tab->id);
            item->setToolTip(tab->toolTip());
            if (tab == anchor)
                list->setCurrentItem(item);
        }
        auto *actions = new QHBoxLayout;
        auto *count = new QLabel;
        actions->addWidget(count, 1);
        auto *cancel = new QPushButton("Cancel");
        cancel->setDefault(true);
        actions->addWidget(cancel);
        auto *park = new QPushButton("Review park…");
        park->setObjectName("reviewSelectedPark");
        park->setAutoDefault(false);
        actions->addWidget(park);
        auto *move = new QPushButton("Review move…");
        move->setObjectName("reviewSelectedMove");
        move->setAutoDefault(false);
        actions->addWidget(move);
        box->addLayout(actions);
        auto update = [=] {
            const auto rows = list->selectedItems();
            const bool pinned = std::any_of(rows.cbegin(), rows.cend(), [](auto *item) {
                return item->data(Qt::UserRole + 1).toBool();
            });
            count->setText(QString("%1 of %2 selected").arg(rows.size()).arg(list->count()) +
                           (pinned ? " · Includes pins" : ""));
            park->setEnabled(!rows.isEmpty() && !pinned);
            move->setEnabled(!rows.isEmpty() && canMove);
        };
        connect(list, &QListWidget::itemSelectionChanged, &activation, &ButtonActivation::cancel);
        connect(list, &QListWidget::currentItemChanged, &activation, &ButtonActivation::cancel);
        connect(list->verticalScrollBar(), &QScrollBar::valueChanged, &activation, &ButtonActivation::cancel);
        connect(list, &QListWidget::itemSelectionChanged, this, update);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        if (!canMove)
            move->setToolTip("Create another space to move tabs.");
        const auto submit = [this, list, hint](const Review &review) {
            // Extended selection is independent of the current row. Never
            // replace a hidden group with the row under the focus outline.
            QStringList ids;
            const QListWidgetItem *first = nullptr;
            bool visible = false;
            for (int i = 0; i < list->count(); ++i) {
                const auto *item = list->item(i);
                if (!item->isSelected()) continue;
                if (!first) first = item;
                if (!visible) visible = list->viewport()->rect().contains(0, list->visualItemRect(item).center().y());
                ids.append(item->data(Qt::UserRole).toString());
            }
            if (!visible) {
                list->scrollToItem(first, QAbstractItemView::PositionAtCenter);
                hint->setText("First selected tab shown. Check the selection and choose Review again.");
                announce(hint, hint->text());
                return;
            }
            if (acceptLayer(this)) review(ids);
        };
        activation.bind(move, [submit, review = std::move(reviewMove)] { submit(review); });
        activation.bind(park, [submit, review = std::move(reviewPark)] { submit(review); });
        update();
        list->setFocus();
        open();
    }

private:
    ButtonActivation activation{this};
};
