#pragma once

#include "fetch.h"
#include "file_drafts.h"
#include "file_lookup.h"
#include "file_trail.h"
#include "file_tree.h"
#include "project_preview.h"
#include "projects.h"
#include "visible_choice.h"
#include "visible_message.h"

#include <QCheckBox>
#include <QHeaderView>
#include <QJsonArray>
#include <QKeyEvent>
#include <QScrollBar>
#include <QTreeWidget>
#include <utility>

class ProjectFiles final : public QWidget {
public:
    ProjectFiles(const QString &project, const QStringList &instance, FilePosition &position, std::function<bool(const QString &)> verify,
                 const QJsonObject &destination, KeptFiles *kept, FileDrafts *drafts)
        : kept(kept), drafts(drafts), id(project), guard(instance), saved(position), hidden(position.hidden), verifyRoot(std::move(verify)),
          justCreated(destination["created"].toBool()), expected(destination["version"].toString())
    {
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        state->setObjectName("filesState");
        state->setTextFormat(Qt::PlainText);
        state->setWordWrap(true);
        state->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
        box->addWidget(state);
        box->addWidget(trail);
        tree->setObjectName("filesTree");
        tree->setAccessibleName("Project files. Right expands a folder. Enter opens the selection. Ctrl+Enter chooses a private viewer.");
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
        auto *previewBar = new QHBoxLayout;
        previewBar->setSpacing(3);
        peek->setObjectName("previewSelection");
        peek->setToolTip("Read the file you select by click or keyboard in this tree · off after refresh");
        previewBar->addWidget(peek);
        previewBar->addStretch();
        if (drafts) {
            add = new QPushButton("New file…");
            add->setObjectName("filesNew");
            add->setAutoDefault(false);
            add->setEnabled(false);
            add->setToolTip("Create in the selected folder or beside the selected file. Choose Project root for the top level.");
            previewBar->addWidget(add);
            connect(add, &QPushButton::clicked, this, &ProjectFiles::newFile);
        }
        retain->setObjectName("keepSelection");
        retain->setAutoDefault(false);
        retain->setEnabled(false);
        retain->hide();
        previewBar->addWidget(retain);
        box->addLayout(previewBar);
        excerpt->setObjectName("selectionText");
        excerpt->setAccessibleName("Private file preview, read only");
        excerpt->setReadOnly(true);
        excerpt->setTabChangesFocus(true);
        excerpt->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Ignored);
        excerpt->setMinimumHeight(5 * tree->fontMetrics().lineSpacing() + 12);
        excerpt->hide();
        box->addWidget(excerpt, 2);
        connect(peek, &QCheckBox::toggled, this, [this](bool enabled) {
            clearPreview();
            if (enabled) preview(false);
        });
        connect(retain, &QPushButton::clicked, this, &ProjectFiles::keepPreview);
        open->setObjectName("filesOpen");
        open->setAutoDefault(false);
        open->setEnabled(false);
        find->setObjectName("findFile");
        find->setAutoDefault(false);
        find->setEnabled(false);
        find->setToolTip("Find a file by path across this project · / or Ctrl+F in the tree");
        auto *actions = new QHBoxLayout;
        actions->addWidget(find);
        actions->addWidget(open, 1);
        choose->setObjectName("filesOpenWith");
        choose->setAutoDefault(false);
        choose->setEnabled(false);
        choose->setToolTip("Choose a built-in viewer for this file or extension · Ctrl+Enter");
        actions->addWidget(choose);
        box->addLayout(actions);
        tree->installEventFilter(this);
        connect(find, &QPushButton::clicked, this, &ProjectFiles::lookup);
        connect(tree, &QTreeWidget::itemExpanded, this, [this](QTreeWidgetItem *item) {
            if (!item->childCount()) load(item);
            selection();
        });
        connect(tree, &QTreeWidget::itemCollapsed, this, [this](QTreeWidgetItem *folder) {
            for (auto *item = tree->currentItem(); item; item = item->parent()) {
                if (item->parent() == folder) {
                    tree->setCurrentItem(folder);
                    break;
                }
            }
            selection();
        });
        connect(tree, &QTreeWidget::itemSelectionChanged, this, [this] {
            actionsGuard.cancel();
            clearPreview();
            selection();
        });
        connect(tree, &QTreeWidget::currentItemChanged, this, [this](QTreeWidgetItem *current) {
            actionsGuard.cancel();
            if (invalid || !tree->isEnabled()) return;
            if (!current) saved.selected.clear();
            if (located) {
                located = false;
                describeRoot();
            }
        });
        tree->request = [this](FileTree::Gesture gesture) {
            if (gesture == FileTree::Open) activate();
            else if (gesture == FileTree::Keep || peek->isChecked()) preview(gesture == FileTree::Keep);
        };
        actionsGuard.bind(open, state, [this] { activate(); });
        actionsGuard.bind(choose, state, [this] { activate(true); });
        if (!destination.isEmpty()) {
            remaining = QByteArray::fromBase64(destination["path"].toString().toLatin1()).split('/');
            tree->setEnabled(false);
            if (remaining.size() > 64) {
                stopReveal("Path exceeds 64 levels. Browse manually after refresh.");
                return;
            }
            state->setText("Locating the selected path…");
        } else if (!saved.folders.isEmpty()) {
            restoring = true;
            tree->setEnabled(false);
            state->setText("Restoring project folders…");
            advanceRestore();
            return;
        }
        load(nullptr);
    }

    void remember()
    {
        if (root.isEmpty() || invalid || !tree->isEnabled()) return;
        auto *current = tree->currentItem();
        if (current && current->isSelected()) saved.selected = version(current);
        saved.top = version(tree->itemAt(1, 1));
        saved.horizontal = tree->horizontalScrollBar()->value();
        saved.folders.clear();
        saved.limited = false;
        int budget = 32;
        rememberFolder(tree->invisibleRootItem(), budget);
    }

private:
    KeptFiles *const kept;
    FileDrafts *const drafts;

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object != tree || (event->type() != QEvent::KeyPress && event->type() != QEvent::ShortcutOverride)) return false;
        const auto &key = *static_cast<QKeyEvent *>(event);
        const bool up = key.key() == Qt::Key_Up && key.modifiers() == Qt::AltModifier;
        const bool search = (key.key() == Qt::Key_Slash && key.modifiers() == Qt::NoModifier) || key.matches(QKeySequence::Find);
        const bool viewer = (key.key() == Qt::Key_Return || key.key() == Qt::Key_Enter) &&
                            (key.modifiers() & ~Qt::KeypadModifier) == Qt::ControlModifier;
        if (layoutCommit(key) || (!up && !search && !viewer)) return false;
        event->accept();
        if (event->type() == QEvent::KeyPress && !key.isAutoRepeat()) {
            if (up) trail->parentFolder();
            else if (viewer) choose->click();
            else find->click();
        }
        return true;
    }

    void newFile()
    {
        if (!add->isEnabled()) return;
        auto *folder = tree->currentItem();
        if (folder && !folder->isSelected()) return;
        if (folder && folder->data(0, Qt::UserRole).toJsonObject()["kind"] == "file") folder = folder->parent();
        const auto key = folder ? folder->data(0, Qt::UserRole).toJsonObject()["key"].toObject() : QJsonObject{};
        if (folder && key.isEmpty()) return;
        drafts->start(this, path(folder), key);
    }

    void lookup()
    {
        auto *dialog = new FileLookup(this, guard, id, rawRoot, hidden, FileLookup::Reveal);
        connect(dialog, &QDialog::accepted, this, [this, dialog] {
            // The tree stays intact through cancellation. Only replace it
            // once the user chooses an exact result and no page owns a row.
            if (dialog->chosen.isEmpty() || inFlight || invalid) return;
            remember();
            expected = dialog->chosen["version"].toString();
            remaining = QByteArray::fromBase64(dialog->chosen["path"].toString().toLatin1()).split('/');
            setFocus();
            tree->setEnabled(false);
            tree->setCurrentItem(nullptr);
            tree->clear();
            tree->invisibleRootItem()->setData(0, Qt::UserRole + 1, QVariant());
            count = 0;
            state->setText("Locating the selected path…");
            load(nullptr);
        });
        dialog->open();
    }

    static QString version(const QTreeWidgetItem *item)
    {
        return item ? item->data(0, Qt::UserRole).toJsonObject().value("key").toObject().value("version").toString() : QString{};
    }

    void rememberFolder(QTreeWidgetItem *folder, int &budget)
    {
        if (!budget) {
            saved.limited = true;
            return;
        }
        const int pages = qMax(1, folder->data(0, Qt::UserRole + 1).toInt());
        QString anchor;
        if (folder->childCount() > 1 && folder->child(0)->data(0, Qt::UserRole).toJsonObject().value("earlier").toBool())
            anchor = folder->child(1)->data(0, Qt::UserRole).toJsonObject().value("name").toObject().value("bytes").toString();
        saved.folders.append({version(folder), anchor, qMin(pages, budget)});
        if (pages > budget) saved.limited = true;
        budget -= qMin(pages, budget);
        for (int i = 0; i < folder->childCount(); ++i) {
            auto *child = folder->child(i);
            if (child->isExpanded()) rememberFolder(child, budget);
        }
    }

    // A folder version binds the project, exact relative path and physical
    // directory. Replay only those expansions, using fresh page revisions.
    void advanceRestore()
    {
        while (folderIndex < saved.folders.size()) {
            const auto &folder = saved.folders.at(folderIndex++);
            anchor = folder.anchor;
            pagesLeft = folder.pages - 1;
            if (folderIndex == 1) return load(nullptr);
            if (auto *item = restored.value(folder.version)) {
                item->setExpanded(true);
                return;
            }
            incomplete = true;
        }
        auto *current = restored.value(saved.selected);
        auto *top = restored.value(saved.top);
        restored.clear();
        restoring = false;
        tree->setEnabled(true);
        tree->setCurrentItem(current);
        if (top) tree->scrollToItem(top, QAbstractItemView::PositionAtTop);
        else if (current) tree->scrollToItem(current);
        tree->horizontalScrollBar()->setValue(saved.horizontal);
        if (!current && !saved.selected.isEmpty())
            state->setText("Previous selection changed or missing. Select an entry to continue.");
        else if (incomplete || saved.limited)
            state->setText("Some folders changed or exceeded the restore limit. Expand manually.");
        selection();
    }

    void describeRoot()
    {
        state->setText("Local · " + root + (hidden ? "\nHidden names included · .git excluded" : "\nHidden names and .git excluded"));
    }

    static QString path(const QTreeWidgetItem *item)
    {
        QStringList parts;
        for (; item; item = item->parent()) parts.prepend(item->text(0));
        return parts.join('/');
    }

    void selection()
    {
        find->setEnabled(!invalid && !inFlight && !root.isEmpty() && tree->isEnabled());
        auto *item = tree->currentItem();
        if (add) add->setEnabled(find->isEnabled() && (!item || (item->isSelected() && !version(item).isEmpty())));
        if (!item || !item->isSelected() || invalid || !tree->isEnabled()) {
            open->setEnabled(false);
            choose->setEnabled(false);
            trail->select({}, nullptr, {});
            detail->setPlainText(root);
            return;
        }
        const auto row = item->data(0, Qt::UserRole).toJsonObject();
        trail->select(rawRoot, item, row);
        const bool more = row.contains("offset"), folder = row["kind"] == "folder";
        open->setEnabled(more || row["key"].isObject());
        choose->setEnabled(row["kind"] == "file" && row["key"].isObject());
        open->setText(more ? (row["earlier"].toBool() ? "Load earlier" : "Load more") :
                      folder ? (item->isExpanded() ? "Collapse folder" : "Expand folder") :
                      choose->isEnabled() ? "Open · " + saved.openers.label(row["key"].toObject()) : QString("Open"));
        QString text = "Local · " + root + "\n" + path(more ? item->parent() : item);
        if (row["size"].isString()) text += "\n" + row["size"].toString() + " bytes";
        if (!more && !row.isEmpty() && !row["key"].isObject())
            text += "\nUnavailable. Links, special files and other mounts are not opened.";
        detail->setPlainText(text);
    }

    void clearPreview()
    {
        delete std::exchange(reader, nullptr);
        previewKey = {};
        snapshot = {};
        retain->setEnabled(false);
        retain->setVisible(peek->isChecked());
        excerpt->clear();
        excerpt->setPlaceholderText("Select a file for a private preview");
        excerpt->setVisible(peek->isChecked());
    }

    void keepPreview()
    {
        auto *item = tree->currentItem();
        if (!item || !item->isSelected() || !snapshot.text || !open->isEnabled() ||
            item->data(0, Qt::UserRole).toJsonObject()["key"].toObject() != previewKey) return;
        new ProjectPreview(this, guard, id, {}, root + "\nFile: " + path(item), previewKey, ProjectPreview::File,
                           {}, kept, &snapshot, ProjectPreview::Raw, 0, {rawRoot, hidden});
        if (!peek->isChecked()) clearPreview();
    }

    void preview(bool keep)
    {
        auto *item = tree->currentItem();
        if (!item || !item->isSelected() || !open->isEnabled()) return;
        const auto row = item->data(0, Qt::UserRole).toJsonObject();
        if (row["kind"] != "file" || !row["key"].isObject()) {
            if (keep) activate();
            return;
        }
        const auto key = row["key"].toObject();
        if (keep && key == previewKey && snapshot.text) return keepPreview();
        clearPreview();
        previewKey = key;
        excerpt->show();
        excerpt->setPlaceholderText("Checking the selected file version…");
        // Both the debounce and the reply belong to this selection alone.
        // Replacing it disconnects the callback and cancels any private read.
        reader = new QObject(this);
        QTimer::singleShot(keep ? 0 : 120, reader, [this, key, keep] {
            if (!isVisible() || !tree->isEnabled()) return;
            fetch(reader, QStringList{"files-read", id} + guard, [this, key, keep](const QJsonObject &data) {
                snapshot = ProjectPreview::decode(data, id, {}, key, ProjectPreview::File);
                excerpt->setPlaceholderText(snapshot.text ? "Empty file" : snapshot.status);
                if (!snapshot.text) return;
                excerpt->setPlainText(visibleMessage(*snapshot.text));
                retain->show();
                retain->setEnabled(true);
                if (keep && tree->hasFocus() && isVisible()) keepPreview();
            }, QJsonDocument(key).toJson(QJsonDocument::Compact));
        });
    }

    void activate(bool chooseViewer = false)
    {
        auto *item = tree->currentItem();
        if (!item || !item->isSelected() || !open->isEnabled()) return;
        const auto row = item->data(0, Qt::UserRole).toJsonObject();
        if (row.contains("offset")) {
            load(item->parent(), item);
        } else if (row["kind"] == "folder") {
            item->setExpanded(!item->isExpanded());
        } else if (row["kind"] == "file" && row["key"].isObject()) {
            clearPreview();
            const auto key = row["key"].toObject();
            const auto source = root + "\nFile: " + path(item);
            const auto origin = source + "\nVersion: " + key["version"].toString();
            saved.openers.open(tree, {source, origin, guard, id, key, kept, {rawRoot, hidden}}, row["size"].toString().toULongLong(),
                               chooseViewer, [this] { selection(); });
        }
    }

    void stopReveal(const QString &message)
    {
        invalid = true;
        find->setEnabled(false);
        tree->setCurrentItem(nullptr);
        tree->setEnabled(false);
        selection();
        state->setText(justCreated ? "File created. " + message : message);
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
            if (restoring) {
                incomplete = true;
                folderIndex = saved.folders.size();
                advanceRestore();
            }
            return;
        }
        ++inFlight;
        find->setEnabled(false);
        if (add) add->setEnabled(false);
        QJsonObject query = cursor;
        const bool earlier = query.take("earlier").toBool();
        if (!wanted.isEmpty()) query["around"] = QString::fromLatin1(wanted);
        else if (restoring && !more && !anchor.isEmpty()) query["around"] = anchor;
        const bool targeted = query.contains("around");
        if (folder) query["folder"] = key;
        query["hidden"] = hidden;
        // Real entries are never removed during this view's lifetime. Only
        // the request's own paging row is replaced. Refresh destroys the view.
        fetch(this, QStringList{"files", id} + guard, [this, parent, pending, key, cursor, wanted, earlier, targeted, more = bool(more)](const QJsonObject &data) {
            --inFlight;
            const auto entries = data["entries"].toArray();
            const int total = data["total"].toInt(-1);
            const int offset = data["offset"].toInt(-1);
            if (data["project"] != id || data["root"].toString().isEmpty() || (!rawRoot.isEmpty() && data["root"] != rawRoot) ||
                data["folder"].toObject() != key || !data["entries"].isArray() || data["hidden"].toBool() != hidden ||
                offset < 0 || offset % 128 || (!targeted && offset != cursor["offset"].toInt()) ||
                total < offset || entries.size() != qMin(128, total - offset) ||
                data["revision"].toString().isEmpty() || (more && data["revision"] != cursor["revision"]) ||
                !verifyRoot(data["root"].toString())) {
                const auto why = data["refused"].toString();
                if (restoring && targeted && why == "missing") {
                    // The previous page anchor vanished. Show the beginning
                    // without treating a neighbor as the old selection.
                    anchor.clear();
                    incomplete = true;
                    delete pending;
                    return load(key.isEmpty() ? nullptr : parent);
                }
                const QString message = why == "missing" && !wanted.isEmpty() ? "Path not found here. No substitute selected. Refresh Files."
                    : why == "exhausted" ? "Folder exceeds 8,192 entries. No partial page."
                    : why == "stale" || why == "missing" ? "Folder changed or unavailable. Refresh Files."
                    : "Could not read this directory. Check permissions and refresh.";
                pending->setText(0, message);
                pending->setToolTip(0, message);
                if (restoring && !key.isEmpty() && !more) {
                    incomplete = true;
                    advanceRestore();
                } else if (key.isEmpty() || more || !wanted.isEmpty() || why == "stale" || why == "missing") stopReveal(message);
                else selection();
                return;
            }
            if (invalid) return;
            if (key.isEmpty()) {
                rawRoot = data["root"].toString();
                saved.openers.bind(rawRoot);
                root = visibleMessage(rawRoot);
                if (drafts) drafts->bind(this, guard, id, rawRoot);
                describeRoot();
            }
            const bool advance = more && tree->currentItem() == pending;
            delete pending;
            count += entries.size();
            parent->setData(0, Qt::UserRole + 1, parent->data(0, Qt::UserRole + 1).toInt() + 1);
            int position = earlier ? 0 : parent->childCount();
            if (offset > 0 && (earlier || targeted)) {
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
                if (restoring && row["key"].isObject()) restored.insert(version(item), item);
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
            if (restoring) {
                if (pagesLeft > 0 && offset + entries.size() < total) {
                    --pagesLeft;
                    return load(key.isEmpty() ? nullptr : parent, parent->child(parent->childCount() - 1));
                }
                return advanceRestore();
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
                tree->setEnabled(true);
                tree->setCurrentItem(match);
                located = true;
                state->setText("Local · " + root + (justCreated ? "\nCreated · selected the new file revision" :
                    expected.isEmpty() ? "\nCurrent path · may differ from the staged version" : "\nLocated the selected working revision"));
                justCreated = false;
                tree->scrollToItem(match, QAbstractItemView::PositionAtCenter);
                // Qt centers the whole Name column, including the width of
                // unrelated long names. Keep this row's disclosure and prefix.
                int depth = 0;
                for (auto *item = match; item; item = item->parent()) ++depth;
                tree->horizontalScrollBar()->setValue(qMax(0, depth * tree->indentation() - tree->viewport()->width() / 3));
                if (window()->focusWidget() == this) tree->setFocus();
            } else if (first && (advance || key.isEmpty())) {
                tree->setCurrentItem(first);
            }
            selection();
        }, QJsonDocument(query).toJson(QJsonDocument::Compact));
    }

    const QString id;
    const QStringList guard;
    FilePosition &saved;
    QHash<QString, QTreeWidgetItem *> restored;
    QString anchor;
    int folderIndex = 0, pagesLeft = 0;
    bool restoring = false, incomplete = false;
    const bool hidden;
    const std::function<bool(const QString &)> verifyRoot;
    bool justCreated;
    QString expected;
    QList<QByteArray> remaining;
    bool invalid = false, located = false;
    int count = 0, inFlight = 0;
    QString rawRoot, root;
    QLabel *state = new QLabel("Reading saved root…");
    FileTree *tree = new FileTree;
    QCheckBox *peek = new QCheckBox("Preview selection");
    QPushButton *retain = new QPushButton("Keep");
    QPlainTextEdit *excerpt = new QPlainTextEdit;
    QObject *reader = nullptr;
    QJsonObject previewKey;
    ProjectPreview::Snapshot snapshot;
    FileTrail *trail = new FileTrail(tree);
    QPlainTextEdit *detail = new QPlainTextEdit;
    QPushButton *add = nullptr;
    QPushButton *find = new QPushButton("Find file…");
    QPushButton *open = new QPushButton("Open");
    QPushButton *choose = new QPushButton("Open with…");
    ButtonActivation activation{this};
    VisibleChoice actionsGuard{tree, activation};
};
