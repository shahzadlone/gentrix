#pragma once

#include <QHeaderView>
#include <QJsonObject>
#include <QMap>
#include <QSet>
#include <QTreeWidget>

// The snapshot owns the same file items in both layouts. Folder nodes are
// purely presentational, keyed by the original path bytes including '/'.
class ChangeTree final {
    struct Folder final : QTreeWidgetItem {
        Folder(const QByteArray &key, const QString &name) : QTreeWidgetItem(UserType), key(key), name(name) {}
        const QByteArray key;
        const QString name;
        int total = 0, matches = 0;
    };
    static constexpr int Original = Qt::UserRole + 4;
    static Folder *folder(QTreeWidgetItem *item)
    {
        return item && item->type() == QTreeWidgetItem::UserType ? static_cast<Folder *>(item) : nullptr;
    }

public:
    explicit ChangeTree(QTreeWidget *rows) : rows(rows) {}

    static QString label(const QTreeWidgetItem *item, int column)
    {
        const auto full = item->data(column, Original);
        return full.isValid() ? full.toString() : item->text(column);
    }

    static QByteArray key(const QTreeWidgetItem *item)
    {
        return item && item->type() == QTreeWidgetItem::UserType ? static_cast<const Folder *>(item)->key : QByteArray{};
    }

    void begin(int column)
    {
        pathColumn = column;
        originalSection = rows->header()->visualIndex(column);
        for (int i = 0; i < rows->topLevelItemCount(); ++i) flat.append(rows->topLevelItem(i));
        order = flat;
    }

    void arrange(bool grouped)
    {
        rows->setCurrentItem(nullptr);
        rows->clearSelection();
        for (auto *item : flat) {
            auto *parent = item->parent();
            (parent ? parent : rows->invisibleRootItem())->removeChild(item);
            if (parent) {
                item->setText(pathColumn, label(item, pathColumn));
                item->setData(pathColumn, Original, QVariant());
            }
        }
        rows->clear();
        folders.clear();
        rows->setRootIsDecorated(grouped);
        rows->setTreePosition(grouped ? pathColumn : 0);
        auto *header = rows->header();
        header->moveSection(header->visualIndex(pathColumn), grouped ? 0 : originalSection);
        if (!grouped) {
            rows->addTopLevelItems(flat);
            order = flat;
            return;
        }
        // Compact chains with no branches or direct files. Even a very
        // deep Git path costs at most one parent plus one fork per file.
        QMap<QByteArray, QString> names;
        QList<QByteArray> parents;
        for (auto *item : flat) {
            const auto value = item->data(0, Qt::UserRole).toJsonObject().value("path");
            const auto raw = QByteArray::fromBase64((value.isString() ? value : value.toObject().value("bytes")).toString().toLatin1());
            const int slash = raw.lastIndexOf('/', raw.endsWith('/') ? -2 : -1);
            const auto parent = raw.left(slash + 1);
            parents.append(parent);
            if (!parent.isEmpty()) names.insert(parent, item->text(pathColumn).section('/', 0, parent.count('/') - 1));
        }
        QByteArray previous;
        QMap<QByteArray, QString> forks;
        for (auto it = names.cbegin(); it != names.cend(); ++it) {
            const auto &path = it.key();
            int common = 0;
            while (common < previous.size() && common < path.size() && previous[common] == path[common]) ++common;
            if (common && common < previous.size()) {
                const auto prefix = previous.left(previous.lastIndexOf('/', common - 1) + 1);
                if (!prefix.isEmpty()) forks.insert(prefix, it.value().section('/', 0, prefix.count('/') - 1));
            }
            previous = path;
        }
        names.insert(forks);
        collapsed.removeIf([&names](const QByteArray &path) { return !names.contains(path); });
        Folder *parent = nullptr;
        for (auto it = names.cbegin(); it != names.cend(); ++it) {
            while (parent && !it.key().startsWith(parent->key)) parent = folder(parent->parent());
            auto *group = new Folder(it.key(), it.value().section('/', parent ? parent->key.count('/') : 0));
            folders.insert(it.key(), group);
            if (parent) parent->addChild(group);
            else rows->addTopLevelItem(group);
            parent = group;
        }
        for (int i = 0; i < flat.size(); ++i) {
            auto *item = flat.at(i);
            auto *group = folders.value(parents.at(i));
            if (!group) {
                rows->addTopLevelItem(item);
                continue;
            }
            const auto full = item->text(pathColumn);
            item->setData(pathColumn, Original, full);
            item->setText(pathColumn, full.section('/', group->key.count('/')));
            group->addChild(item);
            for (; group; group = folder(group->parent())) ++group->total;
        }
        order.clear();
        for (QTreeWidgetItemIterator it(rows); *it; ++it) order.append(*it);
    }

    void updateFolders(bool searching)
    {
        if (folders.isEmpty()) return;
        for (auto *group : folders) group->matches = 0;
        for (auto *item : flat) {
            if (item->isHidden()) continue;
            for (auto *parent = folder(item->parent()); parent; parent = folder(parent->parent())) ++parent->matches;
        }
        updating = true;
        for (auto *group : folders) {
            group->setHidden(!group->matches);
            group->setText(pathColumn, group->name + QString("/ · %1/%2").arg(group->matches).arg(group->total));
            group->setExpanded(searching || !collapsed.contains(group->key));
        }
        updating = false;
    }

    void select(QTreeWidgetItem *item)
    {
        // scrollToItem always targets logical column zero, which can be
        // several screens to the right of the path in a narrow inspector.
        const int column = rows->header()->logicalIndex(0);
        rows->setCurrentItem(item, column);
        rows->scrollTo(rows->indexFromItem(item, column));
    }

    void disclosure(QTreeWidgetItem *item, bool open)
    {
        if (updating) return;
        if (open) collapsed.remove(key(item));
        else {
            collapsed.insert(key(item));
            for (auto *current = rows->currentItem(); current; current = current->parent()) {
                if (current->parent() == item) {
                    select(item);
                    break;
                }
            }
        }
    }

    static QTreeWidgetItem *visibleAncestor(QTreeWidgetItem *item)
    {
        auto *visible = item;
        for (auto *parent = item->parent(); parent; parent = parent->parent())
            if (!parent->isExpanded()) visible = parent;
        return visible;
    }

    QList<QTreeWidgetItem *> order;
    QSet<QByteArray> collapsed;
    int total() const { return flat.size(); }

private:
    QTreeWidget *rows;
    QList<QTreeWidgetItem *> flat;
    QHash<QByteArray, Folder *> folders;
    int pathColumn = 0, originalSection = 0;
    bool updating = false;
};
