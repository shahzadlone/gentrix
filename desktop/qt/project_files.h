#pragma once

#include "fetch.h"
#include "project_preview.h"
#include "visible_message.h"

#include <QHeaderView>
#include <QJsonArray>
#include <QTreeWidget>

class ProjectFiles final : public QWidget {
public:
    ProjectFiles(const QString &project, const QStringList &instance, bool hidden, std::function<bool(const QString &)> verify,
                 const QJsonObject &destination)
        : id(project), guard(instance), hidden(hidden), verifyRoot(std::move(verify)), expected(destination["version"].toString())
    {
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        state->setObjectName("filesState");
        state->setTextFormat(Qt::PlainText);
        state->setWordWrap(true);
        state->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
        box->addWidget(state);
        tree->setObjectName("filesTree");
        tree->setAccessibleName("Project files. Right expands a folder. Enter opens the selected folder or private text preview.");
        tree->setHeaderLabels({"Name", "Kind"});
        tree->setUniformRowHeights(true);
        tree->setAnimated(false);
        tree->setExpandsOnDoubleClick(false);
        tree->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        tree->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        tree->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Ignored);
        tree->setMinimumHeight(6 * tree->fontMetrics().lineSpacing());
        box->addWidget(tree, 3);
        detail->setObjectName("filesLocation");
        detail->setAccessibleName("Exact saved project and selected path");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Ignored);
        detail->setMinimumHeight(4 * tree->fontMetrics().lineSpacing() + 12);
        box->addWidget(detail, 1);
        open->setObjectName("filesOpen");
        open->setAutoDefault(false);
        open->setEnabled(false);
        box->addWidget(open);
        connect(tree, &QTreeWidget::itemExpanded, this, [this](QTreeWidgetItem *item) {
            if (!item->childCount()) load(item);
            selection();
        });
        connect(tree, &QTreeWidget::itemCollapsed, this, [this] { selection(); });
        connect(tree, &QTreeWidget::itemSelectionChanged, this, [this] { selection(); });
        connect(tree, &QTreeWidget::itemActivated, this, [this](QTreeWidgetItem *row) {
            if (row == tree->currentItem()) activate();
        });
        connect(open, &QPushButton::clicked, this, &ProjectFiles::activate);
        if (!destination.isEmpty()) {
            remaining = QByteArray::fromBase64(destination["path"].toString().toLatin1()).split('/');
            tree->setEnabled(false);
            if (remaining.size() > 64) {
                stopReveal("Path exceeds 64 levels. Browse manually after refresh.");
                return;
            }
            state->setText("Locating the selected path…");
        }
        load(nullptr);
    }

private:
    static QString path(const QTreeWidgetItem *item)
    {
        QStringList parts;
        for (; item; item = item->parent()) parts.prepend(item->text(0));
        return parts.join('/');
    }

    void selection()
    {
        auto *item = tree->currentItem();
        if (!item || !item->isSelected()) {
            open->setEnabled(false);
            detail->setPlainText(root);
            return;
        }
        const auto row = item->data(0, Qt::UserRole).toJsonObject();
        const bool more = row.contains("offset"), folder = row["kind"] == "folder";
        open->setEnabled(!invalid && (more || row["key"].isObject()));
        open->setText(more ? "Load more" : folder ? (item->isExpanded() ? "Collapse folder" : "Expand folder") : "Read private text…");
        QString text = "Local · " + root + "\n" + path(more ? item->parent() : item);
        if (row["size"].isString()) text += "\n" + row["size"].toString() + " bytes";
        if (!more && !row.isEmpty() && !row["key"].isObject())
            text += "\nUnavailable. Links, special files and other mounts are not opened.";
        detail->setPlainText(text);
    }

    void activate()
    {
        auto *item = tree->currentItem();
        if (!item || !item->isSelected() || !open->isEnabled()) return;
        const auto row = item->data(0, Qt::UserRole).toJsonObject();
        if (row.contains("offset")) {
            load(item->parent(), item);
        } else if (row["kind"] == "folder") {
            item->setExpanded(!item->isExpanded());
        } else if (row["kind"] == "file" && row["key"].isObject()) {
            new ProjectPreview(this, guard, id, {}, root + "\nFile: " + path(item), row["key"].toObject(), ProjectPreview::File);
        }
    }

    void stopReveal(const QString &message)
    {
        invalid = true;
        tree->setCurrentItem(nullptr);
        tree->setEnabled(false);
        open->setEnabled(false);
        state->setText(message);
    }

    void load(QTreeWidgetItem *folder, QTreeWidgetItem *more = nullptr)
    {
        if (invalid) return;
        auto *parent = folder ? folder : tree->invisibleRootItem();
        const auto key = folder ? folder->data(0, Qt::UserRole).toJsonObject()["key"].toObject() : QJsonObject{};
        const auto cursor = more ? more->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
        const auto wanted = remaining.isEmpty() ? QByteArray{} : remaining.takeFirst().toBase64();
        auto *pending = more ? more : new QTreeWidgetItem(parent);
        pending->setText(0, "Reading folder…");
        pending->setData(0, Qt::UserRole, QVariant());
        selection();
        if (inFlight >= 4 || count + (inFlight + 1) * 128 > 2048) {
            pending->setText(0, "View limit reached · Refresh to start again");
            if (!wanted.isEmpty()) stopReveal("View limit reached before this path. Refresh to browse manually.");
            return;
        }
        ++inFlight;
        QJsonObject query = cursor;
        const bool earlier = query.take("earlier").toBool();
        if (!wanted.isEmpty()) query["around"] = QString::fromLatin1(wanted);
        if (folder) query["folder"] = key;
        query["hidden"] = hidden;
        // Real entries are never removed during this view's lifetime. Only
        // the request's own paging row is replaced. Refresh destroys the view.
        fetch(this, QStringList{"files", id} + guard, [this, parent, pending, key, cursor, wanted, earlier, more = bool(more)](const QJsonObject &data) {
            --inFlight;
            const auto entries = data["entries"].toArray();
            const int total = data["total"].toInt(-1);
            const int offset = data["offset"].toInt(-1);
            if (data["project"] != id || data["root"].toString().isEmpty() || (!root.isEmpty() && visibleMessage(data["root"].toString()) != root) ||
                data["folder"].toObject() != key || !data["entries"].isArray() || data["hidden"].toBool() != hidden ||
                offset < 0 || offset % 128 || (wanted.isEmpty() && offset != cursor["offset"].toInt()) ||
                total < offset || entries.size() != qMin(128, total - offset) ||
                data["revision"].toString().isEmpty() || (more && data["revision"] != cursor["revision"]) ||
                !verifyRoot(data["root"].toString())) {
                const auto why = data["refused"].toString();
                const QString message = why == "missing" && !wanted.isEmpty() ? "Path not found here. No substitute selected. Refresh Files."
                    : why == "exhausted" ? "Folder exceeds 8,192 entries. No partial page."
                    : why == "stale" || why == "missing" ? "Folder changed or unavailable. Refresh Files."
                    : "Could not read this directory. Check permissions and refresh.";
                pending->setText(0, message);
                pending->setToolTip(0, message);
                if (key.isEmpty() || more || !wanted.isEmpty() || why == "stale" || why == "missing") stopReveal(message);
                return;
            }
            if (invalid) return;
            if (key.isEmpty()) {
                root = visibleMessage(data["root"].toString());
                state->setText("Local · " + root + (hidden ? "\nHidden names included · .git excluded" : "\nHidden names and .git excluded"));
            }
            const bool advance = more && tree->currentItem() == pending;
            delete pending;
            count += entries.size();
            int position = earlier ? 0 : parent->childCount();
            if (offset > 0 && (earlier || !wanted.isEmpty())) {
                auto *previous = new QTreeWidgetItem(QStringList{QString("Load earlier · %1 above").arg(offset)});
                previous->setData(0, Qt::UserRole, QJsonObject{{"offset", offset - 128}, {"revision", data["revision"]}, {"earlier", true}});
                parent->insertChild(position++, previous);
            }
            QTreeWidgetItem *first = nullptr, *match = nullptr;
            for (const auto &value : entries) {
                const auto row = value.toObject();
                const auto name = row["name"].toObject();
                auto *item = new QTreeWidgetItem(QStringList{visibleMessage(name["display"].toString()), row["kind"].toString()});
                parent->insertChild(position++, item);
                if (!wanted.isEmpty() && name["bytes"].toString().toLatin1() == wanted) match = item;
                if (!first) first = item;
                item->setData(0, Qt::UserRole, row);
                if (row["kind"] == "folder" && row["key"].isObject())
                    item->setChildIndicatorPolicy(QTreeWidgetItem::ShowIndicator);
            }
            if (!earlier && offset + entries.size() < total) {
                auto *next = new QTreeWidgetItem(parent, {QString("Load more · %1 of %2").arg(offset + entries.size()).arg(total)});
                next->setData(0, Qt::UserRole, QJsonObject{{"offset", offset + int(entries.size())}, {"revision", data["revision"]}});
            }
            if (entries.isEmpty()) {
                auto *empty = new QTreeWidgetItem(parent, {data["hiddenCount"].toInt() && !hidden ? "Only hidden entries" : "No visible entries"});
                empty->setFlags(Qt::NoItemFlags);
            }
            if (!wanted.isEmpty()) {
                if (!match) return stopReveal("Exact path missing. Refresh Files.");
                const auto row = match->data(0, Qt::UserRole).toJsonObject();
                if (!remaining.isEmpty()) {
                    if (row["kind"] != "folder" || !row["key"].isObject())
                        return stopReveal("Cannot follow this path through a link or unavailable folder. Refresh Files.");
                    match->setExpanded(true);
                    return;
                }
                if (row["kind"] != "file" || !row["key"].isObject() ||
                    (!expected.isEmpty() && row["key"].toObject()["version"] != expected))
                    return stopReveal("File changed or unavailable. No replacement selected. Refresh Files.");
                state->setText("Local · " + root + (expected.isEmpty() ? "\nCurrent path · may differ from the staged version" : "\nLocated the selected working revision"));
                tree->setEnabled(true);
                tree->setCurrentItem(match);
                tree->scrollToItem(match, QAbstractItemView::PositionAtCenter);
            } else if (first && (advance || key.isEmpty())) {
                tree->setCurrentItem(first);
            }
            selection();
        }, QJsonDocument(query).toJson(QJsonDocument::Compact));
    }

    const QString id;
    const QStringList guard;
    const bool hidden;
    const std::function<bool(const QString &)> verifyRoot;
    const QString expected;
    QList<QByteArray> remaining;
    bool invalid = false;
    int count = 0, inFlight = 0;
    QString root;
    QLabel *state = new QLabel("Reading saved root…");
    QTreeWidget *tree = new QTreeWidget;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QPushButton *open = new QPushButton("Read private text…");
};
