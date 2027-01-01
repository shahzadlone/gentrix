#pragma once

#include "list_activation.h"
#include "project_mark.h"
#include "visible_choice.h"
#include "visible_message.h"
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonObject>
#include <QLineEdit>
#include <QVBoxLayout>

namespace ProjectGroups {

using Save = std::function<void(const QJsonObject &)>;

inline bool valid(const QString &path)
{
    const auto parts = path.split('/');
    if (parts.size() > 6) return false;
    for (const auto &name : parts) {
        if (name.isEmpty() || name.trimmed() != name || name == "." || name == ".." || name.toUtf8().size() > 32) return false;
    }
    return true;
}

// The complete subtree is reviewed, not only the currently checked leaves.
// A name is a private grouping label, never a directory or a launch target.
inline void review(QDialog *parent, QDialog *picker, QTreeWidget *catalog, const QString &from, Save save)
{
    auto *dialog = new QDialog(picker);
    dialog->setObjectName("projectMoveGroup");
    dialog->setWindowTitle("Move or ungroup projects");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->resize(870, 450);
    auto *box = new QVBoxLayout(dialog);
    auto *hint = new QLabel("Entire group: " + from + " · Includes hidden and unchecked members. Only group labels change. No folder, terminal or filter changes.");
    hint->setTextFormat(Qt::PlainText);
    hint->setWordWrap(true);
    box->addWidget(hint);
    auto *destination = new QLineEdit(from);
    destination->setObjectName("projectGroupDestination");
    destination->setAccessibleName("New group path");
    destination->setPlaceholderText("New group path, or leave empty to ungroup all listed projects");
    box->addWidget(destination);
    auto *rows = new QTreeWidget;
    rows->setObjectName("projectGroupChanges");
    rows->setAccessibleName("All affected projects");
    rows->setRootIsDecorated(false);
    rows->setHeaderLabels({"Before", "After", "Saved root", "Project ID"});
    rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    rows->header()->setStretchLastSection(false);
    QSet<QString> occupied;
    for (int i = 0; i < catalog->topLevelItemCount(); ++i) {
        const auto *item = catalog->topLevelItem(i);
        const auto group = item->text(9);
        if (group == from || group.startsWith(from + '/')) {
            auto *row = new QTreeWidgetItem(rows, {group, {}, visibleMessage(item->text(1)), item->text(3)});
            row->setData(0, Qt::UserRole, item->text(1));
            ProjectMark::copy(item, row, 2);
        } else if (!group.isEmpty()) occupied.insert(group);
    }
    box->addWidget(rows, 1);
    auto *bar = new QHBoxLayout;
    auto *status = new QLabel;
    status->setObjectName("projectGroupStatus");
    status->setWordWrap(true);
    bar->addWidget(status, 1);
    auto *cancel = new QPushButton("Cancel");
    auto *apply = new QPushButton("Move group");
    apply->setObjectName("projectGroupSave");
    for (auto *button : {cancel, apply}) {
        button->setAutoDefault(false);
        bar->addWidget(button);
    }
    box->addLayout(bar);
    auto *gesture = new ButtonActivation(dialog);
    gesture->setParent(dialog);
    const auto changed = [=] {
        gesture->cancel();
        const auto to = destination->text();
        const bool ungroup = to.isEmpty();
        bool legal = true, merge = false;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            const auto group = ungroup ? QString() : to + row->text(0).mid(from.size());
            legal &= ungroup || valid(group);
            row->setText(1, ungroup ? "(ungrouped)" : group);
            row->setData(1, Qt::UserRole, group);
        }
        for (const auto &group : occupied) merge |= group == to || group.startsWith(to + '/');
        const bool cycle = to.startsWith(from + '/');
        status->setText(cycle ? "Choose a destination outside this group." :
            !legal ? "Use up to six nonempty names of 32 UTF-8 bytes each, separated by /." :
            ungroup ? "Remove this group and its subgroups. All projects remain saved." :
            merge ? "Destination already exists. The groups will be combined." :
            "Enter a new path to move or rename. Clear it to ungroup every listed project.");
        apply->setText(ungroup ? "Ungroup projects" : merge ? "Merge groups" : "Move group");
        apply->setEnabled(legal && !cycle && to != from && rows->topLevelItemCount());
    };
    QObject::connect(destination, &QLineEdit::textChanged, dialog, changed);
    QObject::connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
    gesture->bind(apply, [=] {
        QJsonArray changes;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            const auto *item = rows->topLevelItem(i);
            changes.append(QJsonObject{{"project", item->text(3)}, {"root", item->data(0, Qt::UserRole).toString()},
                                       {"group", item->data(1, Qt::UserRole).toString()}});
        }
        if (acceptLayer(dialog, picker) && acceptLayer(picker, parent)) save({{"changes", changes}});
    });
    changed();
    dialog->open();
    destination->setFocus();
    destination->selectAll();
}

// Each node is keyed by its complete path. The original project ID exists
// only on a leaf, including when a group has the same name as a project.
class Tree {
public:
    explicit Tree(QTreeWidget *rows) : rows(rows) {}

    QTreeWidgetItem *add(const QString &name, const QString &root, const QString &id, const QString &group, bool checked)
    {
        auto *parent = rows->invisibleRootItem();
        QString path;
        for (const auto &part : group.split('/', Qt::SkipEmptyParts)) {
            if (!path.isEmpty()) path += '/';
            path += part;
            auto *&node = groups[path];
            if (!node) {
                rows->setRootIsDecorated(true);
                node = new QTreeWidgetItem(parent, {part});
                node->setFlags(node->flags() | Qt::ItemIsAutoTristate);
                node->setData(0, Qt::UserRole + 1, path);
                node->setData(0, Qt::AccessibleDescriptionRole, "Group · " + path);
                node->setCheckState(0, Qt::Unchecked);
            }
            parent = node;
        }
        auto *item = new QTreeWidgetItem(parent, {visibleMessage(name), visibleMessage(root), id == "unbound" ? QString() : id});
        item->setData(0, Qt::UserRole, id);
        item->setData(0, Qt::AccessibleDescriptionRole, item->text(1) + " · " + item->text(2));
        item->setCheckState(0, checked ? Qt::Checked : Qt::Unchecked);
        if (checked && !rows->currentItem()) rows->setCurrentItem(item);
        leaves.append(item);
        return item;
    }

    QTreeWidget *rows;
    QHash<QString, QTreeWidgetItem *> groups;
    QList<QTreeWidgetItem *> leaves;
};

} // namespace ProjectGroups
