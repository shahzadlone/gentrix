#pragma once

#include <QAbstractItemModel>
#include <QJsonArray>
#include <QJsonObject>
#include <QSet>
#include <algorithm>
#include <utility>

// Index zero is the invisible root. All other indices address the complete,
// validated library, including children that precede their parents on disk.
// Filtering rebuilds sibling positions, never entry identities or Qt widgets.
class MapEntries final : public QAbstractItemModel {
    struct Node {
        QJsonObject entry;
        QString name, id, kind, state;
        int rank = 0, parent = 0, row = -1;
        QList<int> children;
        bool match = false;
    };
    QList<Node> nodes{Node{}};
    QList<int> order;
    QHash<QString, int> ids;
    int matches = 0;

    const Node &node(const QModelIndex &index) const { return nodes[index.isValid() ? index.internalId() : 0]; }
    QModelIndex position(int id) const
    {
        return id && nodes[id].row >= 0 ? createIndex(nodes[id].row, 0, quintptr(id)) : QModelIndex{};
    }

public:
    using QAbstractItemModel::QAbstractItemModel;
    int rowCount(const QModelIndex &parent = {}) const override
    {
        return parent.column() > 0 ? 0 : node(parent).children.size();
    }
    int columnCount(const QModelIndex & = {}) const override { return 6; }
    QModelIndex index(int row, int column, const QModelIndex &parent = {}) const override
    {
        if (!hasIndex(row, column, parent)) return {};
        return createIndex(row, column, quintptr(node(parent).children[row]));
    }
    QModelIndex parent(const QModelIndex &index) const override { return position(node(index).parent); }
    QVariant headerData(int column, Qt::Orientation orientation, int role) const override
    {
        static const QStringList labels{"Name", "Kind", "State", "Entry ID", "Order", "Bay ID"};
        if (orientation == Qt::Horizontal && role == Qt::DisplayRole) return labels.value(column);
        return {};
    }
    QVariant data(const QModelIndex &index, int role) const override
    {
        if (!index.isValid()) return {};
        const auto &n = node(index);
        if (role == Qt::UserRole) return n.entry;
        if (role == Qt::AccessibleDescriptionRole && index.column() == 0) {
            const auto &parent = nodes[n.parent];
            auto detail = QString("Entry %1 of %2").arg(n.row + 1).arg(parent.children.size());
            if (n.parent) detail += " in " + parent.name + " · Parent ID " + parent.id;
            return detail + " · " + n.state + " · ID " + n.id;
        }
        if (role != Qt::DisplayRole && role != Qt::AccessibleTextRole) return {};
        switch (index.column()) {
        case 0: return n.name;
        case 1: return n.kind;
        case 2: return n.state;
        case 3: return n.id;
        case 4: return n.entry["order"].toVariant();
        case 5: return n.entry["bay_id"].toString();
        default: return {};
        }
    }

    void load(const QJsonObject &data, const QString &query)
    {
        beginResetModel();
        nodes.clear();
        ids.clear();
        order.clear();
        const auto entries = data["entries"].toArray();
        nodes.reserve(entries.size() + 1);
        nodes.append(Node{});
        ids.reserve(entries.size());
        order.reserve(entries.size());
        const bool preview = data.contains("added");
        const auto bindings = data["bindings"].toObject();
        QSet<QString> additions;
        for (const auto &value : data["added"].toArray()) additions.insert(value.toString());
        for (const auto &value : entries) {
            const int index = nodes.size();
            auto &n = nodes.emplaceBack();
            n.entry = value.toObject();
            n.id = n.entry["id"].toString();
            n.kind = n.entry["kind"].toString();
            n.name = n.entry["name"].toString();
            n.rank = n.entry.value("order").toInt();
            if (!n.rank) n.rank = 65536;
            const auto bookmark = bindings[n.id].toString();
            n.state = preview ? (additions.contains(n.id) ? "Add" : "Unchanged") : n.kind == "group" ? "Group"
                : bookmark == "terminal" ? "Terminal bookmark" : bookmark == "gents" ? "Gents bookmark"
                : bookmark == "request" ? "Gents request bookmark"
                : n.kind == "local" ? "Unresolved · no bookmark" : "Unresolved · reference only";
            ids.insert(n.id, index);
            order.append(index);
        }
        for (auto &n : nodes) n.parent = ids.value(n.entry.value("parent").toString());
        std::stable_sort(order.begin(), order.end(), [this](int a, int b) {
            const auto &x = nodes[a], &y = nodes[b];
            return x.rank == y.rank ? x.name < y.name : x.rank < y.rank;
        });
        project(query);
        endResetModel();
    }

    void filter(const QString &query)
    {
        beginResetModel();
        project(query);
        endResetModel();
    }

    QModelIndex find(const QString &id) const { return position(ids.value(id)); }
    int count() const { return order.size(); }
    int matchCount() const { return matches; }
    bool matchesQuery(const QModelIndex &index) const { return node(index).match; }
    QString key(const QModelIndex &index) const { return node(index).id; }

private:
    void project(const QString &query)
    {
        matches = 0;
        for (auto &n : nodes) {
            n.children.clear();
            n.row = -1;
        }
        // Mark each ancestor at most once. A context group is visible but
        // not itself a match unless its own metadata passes the filter.
        const auto contains = [&](const QString &value) { return value.contains(query, Qt::CaseInsensitive); };
        for (int i : std::as_const(order)) {
            auto &n = nodes[i];
            n.match = query.isEmpty() || contains(n.name) || contains(n.id) || contains(n.kind) || contains(n.state) ||
                      contains(n.entry.value("bay_id").toString());
            if (!n.match) continue;
            ++matches;
            for (int at = i; at && nodes[at].row < 0; at = nodes[at].parent) nodes[at].row = 0;
        }
        for (int i : std::as_const(order)) {
            auto &n = nodes[i];
            if (n.row < 0) continue;
            auto &siblings = nodes[n.parent].children;
            n.row = siblings.size();
            siblings.append(i);
        }
    }
};
