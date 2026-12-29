#pragma once

#include "colors.h"
#include "tab_button.h"
#include <QDialog>
#include <QLabel>
#include <QListWidget>
#include <QVBoxLayout>
#include <functional>

// Capture rows in this window's order. The modal freezes the local snapshot;
// the ensuing host review must still match its IDs and revisions exactly.
class TabSelection final : public QDialog {
public:
    TabSelection(QWidget *parent, const QList<TabButton *> &tabs, TabButton *anchor,
                 std::function<void(const QStringList &)> review) : QDialog(parent)
    {
        setObjectName("selectTabsDialog");
        setWindowTitle("Select tabs to move");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(620, 470);
        deskStyle(this, "QListWidget { background: palette(base); border: 1px solid palette(mid); }"
                        "QListWidget:focus { border-color: palette(link); } QListWidget::item { padding: 6px; }"
                        "QListWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }");
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("Use Shift for a range, Ctrl to add or remove individual tabs, or Ctrl+A for all. "
                                "The next step reviews the destination and every pane.");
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
        for (auto *tab : tabs) {
            const auto text = (tab->isChecked() ? QString("Current · ") : QString()) +
                tab->text().replace("&&", "&") + " · " + tab->positionLabel();
            auto *item = new QListWidgetItem(tab->icon(), text, list);
            item->setData(Qt::UserRole, tab->accessibleName());
            item->setData(Qt::AccessibleTextRole, text + " · " + tab->accessibleName());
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
        auto *move = new QPushButton("Review move…");
        move->setObjectName("reviewSelectedMove");
        move->setAutoDefault(false);
        actions->addWidget(move);
        box->addLayout(actions);
        auto update = [=] {
            const auto n = list->selectionModel()->selectedRows().size();
            count->setText(QString("%1 of %2 selected").arg(n).arg(list->count()));
            move->setEnabled(n > 0);
        };
        connect(list, &QListWidget::itemSelectionChanged, this, update);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(move, &QPushButton::clicked, this, [this, list, review = std::move(review)] {
            QStringList ids;
            for (int i = 0; i < list->count(); ++i) {
                const auto *item = list->item(i);
                if (item->isSelected())
                    ids.append(item->data(Qt::UserRole).toString());
            }
            accept();
            review(ids);
        });
        update();
        list->setFocus();
        open();
    }
};
