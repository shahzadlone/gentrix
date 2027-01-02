#include "change_search.h"
#include "colors.h"
#include "fetch.h"
#include "filtered_tree.h"
#include "folder_creation.h"
#include "list_activation.h"
#include "visible_message.h"
#include "visible_choice.h"
#include "projects.h"
#include "project_originals.h"
#include "project_order.h"
#include "project_board.h"
#include "project_mark.h"
#include "start_folder.h"
#include "project_clone.h"
#include "quoted_literal.h"
#include "project_preview.h"
#include "project_diff.h"
#include "project_files.h"
#include <QCheckBox>
#include <QComboBox>
#include "project_staged.h"
#include "rail_width.h"

#include <QCoreApplication>
#include <QDialog>
#include <QDateTime>
#include <QDir>
#include <QFileDialog>
#include <QFormLayout>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include "local_field.h"
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QRegularExpression>
#include <QScrollArea>
#include <QShortcut>
#include <QSet>
#include <QStackedWidget>
#include <QSysInfo>
#include <QTimer>
#include <QTreeWidget>
#include <QUuid>
#include <QVBoxLayout>
#include <utility>

namespace {

QLabel *note(const QString &text)
{
    auto *label = new QLabel;
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    label->setText(text);
    return label;
}

QPushButton *button(const QString &name, const QString &text)
{
    auto *action = new QPushButton(text);
    action->setObjectName(name);
    action->setAutoDefault(false);
    return action;
}

bool validId(const QString &id)
{
    static const QRegularExpression pattern("\\A(?!0{32})[0-9a-f]{32}\\z");
    return pattern.match(id).hasMatch();
}

bool validRoot(const QString &root, const QString &name)
{
    return root.startsWith('/') && !root.contains(QChar::Null) && root == QDir::cleanPath(root)
        && name == (root == "/" ? root : root.section('/', -1));
}

// The CLI makes the source absolute but must not fold '..' across a symlink.
QStringList components(const QString &path)
{
    auto parts = path.split('/', Qt::SkipEmptyParts);
    parts.removeAll(".");
    return parts;
}

QString repairScope(const QJsonObject &impact, const QJsonObject &owner, const QString &project)
{
    const auto desk = impact["instance"].toObject();
    const auto cut = impact["interrupted"];
    const bool interrupted = cut.isObject();
    const auto rows = impact["tasks"].toArray();
    if (impact["project"] != project || !impact["tasks"].isArray() || !impact["unaddressed"].isBool() ||
        !validId(desk["keeper"].toString()) || !validId(desk["boot"].toString()) ||
        (interrupted ? desk == owner : (!cut.isNull() || desk != owner))) return {};
    QString text = "\n\n";
    if (interrupted) {
        const auto checkpoint = cut.toObject();
        const auto serial = checkpoint["serial"].toString();
        if (!serial.toULongLong() || !checkpoint["fallback"].isBool()) return {};
        text += "Interrupted layout · Checkpoint " + serial + (checkpoint["fallback"].toBool() ? " · Fallback" : "") +
                "\nHistorical placements, not running jobs. No work will be restarted.\n";
    } else text += "Current desk · Placements, not process status\n";
    if (impact["unaddressed"].toBool()) {
        if (!rows.isEmpty()) return {};
        return text + "Task membership unavailable in this layout. Check the original work separately.";
    }
    text += QString("Tasks bound to this project: %1").arg(rows.size());
    QSet<QString> tasks, runs;
    for (const auto &value : rows) {
        const auto row = value.toObject(), target = row["target"].toObject();
        const auto task = row["task"].toString(), run = target["run"].toString(), pane = target["pane"].toString();
        const auto space = row["space"].toString(), tab = row["tab"].toString(), revision = row["revision"].toString();
        const auto state = row["state"].toString();
        if (!validId(task) || tasks.contains(task) || !validId(run) || runs.contains(run) || !validId(pane) ||
            target["instance"] != desk || !validId(space) || !validId(tab) || !revision.toULongLong() ||
            (state != "open" && state != "parked" && state != "ended" && state != "removed")) return {};
        tasks.insert(task);
        runs.insert(run);
        text += "\n\n" + state + " · task:" + task + "\nspace:" + space + " · tab:" + tab + " · Revision " + revision +
                "\npane:" + pane + " · run:" + run;
    }
    return text;
}

struct Reply {
    bool success;
    QByteArray output;
    QString detail;
    QString refusal;
};

class RootList final : public FilteredTree {
public:
    using FilteredTree::FilteredTree;
    int shown = 0;
};

class RootRow final : public QTreeWidgetItem {
public:
    using QTreeWidgetItem::QTreeWidgetItem;
    int number = 0;

    // Focus lands on the first cell, which can be just a workspace row
    // number or "Linked". Use displayed values, never the raw review object.
    QVariant data(int column, int role) const override
    {
        if (column || role != Qt::AccessibleDescriptionRole) return QTreeWidgetItem::data(column, role);
        if (!number || !treeWidget() || isHidden()) return {};
        const auto *list = static_cast<RootList *>(treeWidget());
        auto result = QString("Result %1 of %2").arg(number).arg(list->shown);
        for (int i = 1; i < list->columnCount(); ++i) {
            const auto value = text(i);
            if (!value.isEmpty()) result += " · " + list->headerItem()->text(i) + ": " + value;
        }
        return result;
    }
};

// Each source offers a directory, never permission to register or launch it.
// A changed selection or covering dialog also invalidates an in-flight review.
class RootPicker : public QDialog {
public:
    explicit RootPicker(QWidget *parent) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        rows->setRootIsDecorated(false);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->installEventFilter(this);
        review->setEnabled(false);
        query->setObjectName("rootFilter");
        query->setClearButtonEnabled(true);
        query->setEnabled(false);
        count->setObjectName("rootCount");
        installListKeys(query, rows, {}, ListEntry::FirstIfEmpty);
        auto *find = new QShortcut(QKeySequence::Find, this, [this] {
            if (!query->isEnabled()) return;
            query->setFocus(Qt::ShortcutFocusReason);
            query->selectAll();
        });
        find->setAutoRepeat(false);
        connect(query, &QLineEdit::textChanged, this, &RootPicker::refilter);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &RootPicker::changed);
        connect(rows, &QTreeWidget::currentItemChanged, this, &RootPicker::changed);
    }

    QHBoxLayout *addRows(QVBoxLayout *box, const QString &prompt, int stretch = 1)
    {
        query->setAccessibleName(prompt);
        query->setPlaceholderText(prompt + " · Ctrl+F");
        auto *bar = new QHBoxLayout;
        bar->addWidget(query, 1);
        bar->addWidget(count);
        box->addLayout(bar);
        box->addWidget(rows, stretch);
        box->addWidget(hint);
        return bar;
    }

    void refilter()
    {
        changed();
        hint->clear();
        filter();
    }

    void loaded()
    {
        rows->setCurrentItem(nullptr);
        query->setEnabled(rows->topLevelItemCount() > 0);
        filter();
    }

    virtual bool included(const QTreeWidgetItem *) const { return true; }

    bool matchesText(const QTreeWidgetItem *item, const QString &term) const
    {
        if (term.isEmpty()) return true;
        // Search only the displayed columns, not review pins, ignored
        // workspace data, private lock reasons or verification results.
        for (int col = 0; col < rows->columnCount(); ++col)
            if (item->text(col).contains(term, Qt::CaseInsensitive)) return true;
        return false;
    }

    void filter()
    {
        const auto term = query->text();
        int shown = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *item = static_cast<RootRow *>(rows->topLevelItem(i));
            const bool match = included(item) && matchesText(item, term);
            if (!match && rows->currentItem() == item) rows->setCurrentItem(nullptr);
            item->number = match ? ++shown : 0;
            item->setHidden(!match);
        }
        rows->shown = shown;
        rows->publishOrder();
        count->setText(QString("%1 of %2").arg(shown).arg(rows->topLevelItemCount()));
        query->setAccessibleDescription(count->text() + (shown ? " · Down to review" : " · No matches"));
    }

    QJsonObject selected() const
    {
        const auto *item = rows->currentItem();
        return item && item->isSelected() && !item->isHidden() ? item->data(0, Qt::UserRole).toJsonObject() : QJsonObject();
    }

    void changed() { activation.cancel(); ++choice; }
    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::WindowBlocked) changed();
        return QDialog::event(event);
    }
    bool eventFilter(QObject *object, QEvent *event) override
    {
        return (object == rows && activation.filter(object, event)) || QDialog::eventFilter(object, event);
    }

    RootList *rows = new RootList(this);
    LocalField *query = new LocalField;
    QLabel *count = new QLabel, *hint = choiceHint(rows);
    QPushButton *review = button("", "Review as project…");
    ListActivation activation{this, rows, review};
    VisibleChoice visible{rows, activation};
    quint64 choice = 0;
};

class FolderHistory final : public RootPicker {
public:
    enum Source { Copies, Folders };
    FolderHistory(QDialog *parent, Source source, const QStringList &guard, std::function<void(const QJsonObject &)> offer)
        : RootPicker(parent), named(source == Folders)
    {
        setObjectName(named ? "folderHistory" : "cloneHistory");
        setWindowTitle(named ? "Previous project folders · Local" : "Previous local copies");
        resize(800, 470);
        auto *box = new QVBoxLayout(this);
        box->addWidget(note(named ? "Last 64 project folder attempts on this device. Paths aren’t stored. Select an operation and enter the original "
                            "absolute path. Checking never creates a folder or saves a project." :
                            "Last 64 copy attempts on this device. Paths and branch names aren’t stored. "
                            "Select an attempt and enter its original destination to check the folder, branch and commit. "
                            "No files will be copied or changed."));
        rows->setObjectName(named ? "folderReceipts" : "cloneReceipts");
        rows->setAccessibleName(named ? "Local project folder receipts, newest first" : "Local clone receipts, newest first");
        rows->setHeaderLabels({"Started · local time", "Receipt", "Can check", "Operation"});
        addRows(box, "Filter receipts by time, state or operation");
        auto *input = new QHBoxLayout;
        path->setObjectName("copyLocation");
        path->setAccessibleName(named ? "Original absolute path of this folder" : "Original absolute destination of this copy");
        path->setPlaceholderText("Original absolute destination");
        auto *browse = button("copyBrowse", "Browse…");
        review->setObjectName("copyCheck");
        review->setText("Check folder");
        input->addWidget(path, 1);
        input->addWidget(browse);
        input->addWidget(review);
        box->addLayout(input);
        state->setObjectName("copyStatus");
        state->setText("Reading private receipts…");
        box->addWidget(state);
        detail->setObjectName("copyDetails");
        detail->setAccessibleName(named ? "Checked directory and creation operation" : "Checked folder and Git identity");
        detail->setTabChangesFocus(true);
        detail->setReadOnly(true);
        detail->setMaximumHeight(120);
        box->addWidget(detail);
        auto *actions = new QHBoxLayout;
        auto *cancel = button("copyClose", "Close");
        actions->addStretch();
        actions->addWidget(cancel);
        actions->addWidget(adopt);
        adopt->setEnabled(false);
        box->addLayout(actions);
        path->installEventFilter(this);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &FolderHistory::reset);
        connect(rows, &QTreeWidget::currentItemChanged, this, &FolderHistory::reset);
        connect(path, &QLineEdit::textChanged, this, &FolderHistory::reset);
        activation.bind(browse, [this] {
            auto *pick = new QFileDialog(this, named ? "Find the original folder" : "Find the original copy", QDir::homePath());
            pick->setAttribute(Qt::WA_DeleteOnClose);
            pick->setFileMode(QFileDialog::Directory);
            pick->setOption(QFileDialog::ReadOnly);
            pick->setOption(QFileDialog::DontResolveSymlinks);
            connect(pick, &QFileDialog::fileSelected, path, &QLineEdit::setText);
            pick->open();
        });
        visible.bind(adopt, hint, [this, parent, offer = std::move(offer)] {
            const auto data = checked;
            const auto serial = choice;
            if (!data.isEmpty() && acceptLayer(this, parent) && choice == serial) offer(data);
        });
        visible.bind(review, hint, [this, guard] {
            reset();
            const auto op = selected()["operation"].toString();
            const auto root = path->text();
            if (!review->isEnabled()) return;
            review->setEnabled(false);
            state->setText(named ? "Checking the original directory…" : "Checking the original folder and Git identity…");
            // A witness can survive a lost publication. Check it offline;
            // it cannot authorize the handoff to Save project.
            const bool evidenceOnly = named && selected()["state"] != "published";
            const auto args = evidenceOnly ? QStringList{"project-folder", "verify", op, root} :
                named ? QStringList{"project-folder", "adoption", op, root} + guard :
                        QStringList{"project-clone", "verify", op, root} + guard;
            lookup = new QObject(this);
            fetch(lookup, args,
                [this, op, root, evidenceOnly, serial = choice](const QJsonObject &result) {
                    std::exchange(lookup, nullptr)->deleteLater();
                    if (!isVisible()) return;
                    review->setEnabled(true);
                    if (serial != choice || QApplication::activeModalWidget() != this) {
                        state->setText("Check interrupted. Verify this folder again.");
                        return;
                    }
                    if (evidenceOnly) {
                        if (result["operation"] != op || result["root"] != root || result["receipt"] != "unknown") {
                            state->setText("No verified match. Check the path and refresh receipts. Do not repeat creation.");
                            return;
                        }
                        detail->setPlainText("Folder: " + quotedLiteral(root) + "\nOperation: " + op);
                        state->setText("Directory matches. Publication was not confirmed. Do not repeat creation. Inspect the folder separately.");
                        return;
                    }
                    const auto data = result["projectReview"].toObject();
                    if (result["operation"] != op || data["root"] != root || data["source"] != root || !validRoot(root, data["name"].toString()) ||
                        (!named && (result["root"] != root || result["branch"].toString().isEmpty() || result["commit"].toString().isEmpty()))) {
                        state->setText(named ? "No verified match. Check the original path, receipt and local desk. Nothing created." :
                                             "No verified match. Check the path, checkout, receipt and original desk. Nothing was copied.");
                        return;
                    }
                    detail->setPlainText(named ? "Folder: " + quotedLiteral(root) + "\nOperation: " + op :
                        "Folder: " + visibleMessage(root) + "\nBranch: " + visibleMessage(result["branch"].toString()) +
                        "\nCommit: " + result["commit"].toString());
                    if (!data["existing"].isNull()) {
                        state->setText("Already saved · " + data["existing"].toString());
                        return;
                    }
                    checked = data;
                    adopt->setEnabled(true);
                    state->setText(named ? "Original folder verified. Contents not checked. Saving the project is a separate step." :
                        result["receipt"] == "published" ? "Published copy verified. Local edits were not checked." :
                        "Folder and commit match. Publication was not confirmed. Local edits were not checked. Do not repeat the copy.");
                });
        });
        open();
        fetch(this, {named ? "project-folder" : "project-clone", "receipts"}, [this](const QJsonObject &data) {
            if (!data["receipts"].isArray()) {
                state->setText("History unavailable. Check private device storage.");
                return;
            }
            for (const auto &value : data["receipts"].toArray()) {
                const auto row = value.toObject();
                const auto ms = row["startedUnixMs"].toString().toLongLong();
                auto *item = new RootRow(rows, {ms ? QDateTime::fromMSecsSinceEpoch(ms).toString(Qt::ISODateWithMs) : "Not recorded",
                    row["state"].toString(), row["checkable"].toBool() ? "Yes" : "No", row["operation"].toString()});
                item->setData(0, Qt::UserRole, row);
            }
            loaded();
            state->setText(rows->topLevelItemCount() ? "Select an operation to check." :
                           named ? "No project folder receipts on this device." : "No copy receipts on this device.");
        });
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == path) return activation.filter(object, event, review) || QDialog::eventFilter(object, event);
        return RootPicker::eventFilter(object, event);
    }

    void reset()
    {
        changed();
        delete std::exchange(lookup, nullptr);
        const auto row = selected();
        checked = {};
        detail->clear();
        adopt->setEnabled(false);
        review->setEnabled(row["checkable"].toBool() && path->text().startsWith('/') && !path->text().contains(QChar::Null));
        if (row.isEmpty()) state->setText("Select an operation to check.");
        else if (row["state"] == "failed") state->setText(named ? "Creation failed. No folder to verify from this receipt." :
                                                            "Copy failed. Private staging data may remain. No finished checkout to verify.");
        else if (!row["checkable"].toBool()) state->setText("No directory proof recorded. Check the destination manually before retrying.");
        else state->setText("Check the original destination. A similarly named directory is not a match.");
    }

    const bool named;
    QLineEdit *path = new QLineEdit;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QLabel *state = note({});
    QPushButton *adopt = button("copyAdopt", "Review as project…");
    QObject *lookup = nullptr;
    QJsonObject checked;
};

class WorkspacePicker final : public RootPicker {
public:
    WorkspacePicker(QDialog *parent, const QStringList &guard, QString &lastFile,
                    std::function<void(const QJsonObject &, const QString &)> offer)
        : RootPicker(parent), guard(guard)
    {
        setObjectName("workspaceImport");
        setWindowTitle("Add project · Import workspace folders");
        resize(820, 490);
        auto *box = new QVBoxLayout(this);
        box->addWidget(note("Preview local folders in a .code-workspace file. Tasks, extensions and settings are ignored. "
                            "Review one folder at a time. Saving is separate."));
        auto *bar = new QHBoxLayout;
        file->setObjectName("workspaceFile");
        file->setAccessibleName("Workspace file");
        file->setPlaceholderText("Absolute path to a .code-workspace file");
        file->setText(lastFile);
        auto *browse = button("workspaceBrowse", "Browse…");
        bar->addWidget(file, 1);
        bar->addWidget(browse);
        bar->addWidget(load);
        box->addLayout(bar);
        box->addWidget(summary);
        rows->setObjectName("workspaceRows");
        rows->setAccessibleName("Workspace folders in source order");
        rows->setHeaderLabels({"Row", "Workspace name", "State", "Original path", "Resolved folder"});
        states->setObjectName("workspaceStates");
        states->setAccessibleName("Workspace row state");
        states->setToolTip("Counts are source rows in the full preview, before text filtering. Saved rows can refer to the same project.");
        states->setSizeAdjustPolicy(QComboBox::AdjustToContents);
        addRows(box, "Filter workspace folders by name, state or path")->insertWidget(1, states);
        setTabOrder(query, states);
        setTabOrder(states, rows);
        connect(states, &QComboBox::currentIndexChanged, this, &RootPicker::refilter);
        box->addWidget(detail);
        replacement->setObjectName("workspaceLocate");
        replacement->setAccessibleName("Replacement for this missing folder");
        replacement->setPlaceholderText("Enter the absolute path of an existing local folder");
        box->addWidget(replacement);
        status->setObjectName("workspaceStatus");
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        actions->addWidget(original);
        actions->addStretch();
        auto *close = button("workspaceCancel", "Cancel");
        review->setObjectName("workspaceReview");
        actions->addWidget(close);
        actions->addWidget(review);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(browse, [this] {
            auto *pick = new QFileDialog(this, "Select workspace file", QDir::homePath(), "Code workspace (*.code-workspace)");
            pick->setAttribute(Qt::WA_DeleteOnClose);
            pick->setFileMode(QFileDialog::ExistingFile);
            pick->setOption(QFileDialog::ReadOnly);
            pick->setOption(QFileDialog::DontResolveSymlinks);
            connect(pick, &QFileDialog::fileSelected, file, &QLineEdit::setText);
            pick->open();
        });
        file->installEventFilter(this);
        replacement->installEventFilter(this);
        connect(file, &QLineEdit::textChanged, this, &WorkspacePicker::reset);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &WorkspacePicker::describe);
        connect(rows, &QTreeWidget::currentItemChanged, this, &WorkspacePicker::describe);
        connect(replacement, &QLineEdit::textChanged, this, [this] {
            changed();
            review->setEnabled(!pending && selected()["state"] == "missing" && replacement->text().startsWith('/') &&
                               !replacement->text().contains(QChar::Null));
        });
        activation.bind(load, [this, &lastFile] {
            reset();
            lastFile = file->text();
            load->setEnabled(false);
            status->setText("Checking the file and local folder identities…");
            pending = new QObject(this);
            fetch(pending, QStringList{"project-import", file->text()} + this->guard, [this](const QJsonObject &data) {
                pending->deleteLater();
                pending = nullptr;
                if (!isVisible()) return;
                load->setEnabled(true);
                if (components(data["source"].toString()) != components(file->text()) || !data["folders"].isArray()) {
                    status->setText(data["refused"] == "exhausted" ? "Choose a file up to 256 KiB with at most 128 folders." :
                        data["refused"] == "unsupported" ? "Remote workspaces are not local folder lists." :
                        "No verified preview. Check the file, path, unique JSON keys and original desk.");
                    return;
                }
                QStringList ignored;
                for (const auto &v : data["ignored"].toArray()) ignored << visibleMessage(v.toString());
                if (data["other"].toInt()) ignored << QString("%1 other").arg(data["other"].toInt());
                summary->setText("Relative to: " + visibleMessage(data["base"].toString()) +
                    (ignored.isEmpty() ? QString() : "\nIgnored fields: " + ignored.join(", ")));
                QHash<QString, int> totals;
                for (const auto &v : data["folders"].toArray()) {
                    const auto row = v.toObject();
                    auto state = row["state"].toString();
                    ++totals[state];
                    if (state == "unsupported") state += " · " + skippedReason(row);
                    if (row["external"].toBool()) state += " · external";
                    auto *item = new RootRow(rows, {QString::number(row["row"].toInt()), visibleMessage(row["alias"].toString()),
                        state, visibleMessage(row["path"].toString()), visibleMessage(row["root"].toString())});
                    item->setData(0, Qt::UserRole, row);
                }
                for (const QString state : {"new", "missing", "conflict", "unavailable", "duplicate", "unsupported", "saved"}) {
                    const int n = totals.value(state);
                    if (!n) continue;
                    auto label = state;
                    label[0] = label.at(0).toUpper();
                    states->addItem(label + " · " + QString::number(n), state);
                }
                states->setEnabled(states->count() > 1);
                loaded();
                status->setText(rows->topLevelItemCount() ? "Select a folder. A workspace name is not the saved project name." : "No folders listed.");
                if (rows->topLevelItemCount() && QApplication::activeModalWidget() == this && (file->hasFocus() || load->hasFocus()))
                    rows->setFocus();
            });
        });
        visible.bind(original, hint, [this] {
            // One entry per source row, including unsupported ones. Follow
            // the preview's physical identity match, not a name or a path.
            auto *first = rows->topLevelItem(selected()["duplicate"].toInt() - 1);
            if (!first) return;
            const bool reveal = first->isHidden();
            if (!included(first)) states->setCurrentIndex(0);
            if (!matchesText(first, query->text())) query->clear();
            rows->setCurrentItem(first, 0);
            rows->scrollToItem(first, QAbstractItemView::PositionAtCenter);
            if (reveal && QAccessible::isActive()) {
                // The deferred layout after clearing the filter retires the
                // cell Qt announces on currentChanged. Report its final slot
                // only if the user is still there. Never queue a focus move.
                rows->setFocus();
                QTimer::singleShot(0, this, [this, visit = choice] {
                    if (visit == choice) announceListSelection(rows);
                });
            } else focusListSelection(rows);
        });
        visible.bind(review, hint, [this, parent, offer = std::move(offer)] {
            const auto row = selected();
            const auto pin = row["pin"].toString();
            if (pin.isEmpty() || pending) return;
            QStringList args{"project-import", file->text(), "--review", QString::number(row["row"].toInt()), pin};
            const bool locate = row["state"] == "missing";
            if (locate) args << "--locate" << replacement->text();
            review->setEnabled(false);
            status->setText("Rechecking the workspace and selected folder…");
            pending = new QObject(this);
            fetch(pending, args + this->guard, [this, parent, row, locate, offer, visit = choice](const QJsonObject &data) {
                pending->deleteLater();
                pending = nullptr;
                if (!isVisible()) return;
                if (visit != choice || QApplication::activeModalWidget() != this) {
                    describe();
                    status->setText("Review interrupted. Select the intended folder again.");
                    return;
                }
                const auto source = data["source"].toString();
                if (!source.startsWith('/') || !data["existing"].isNull() || (locate ? components(source) != components(replacement->text()) :
                    data["root"] != row["root"])) {
                    status->setText(data["refused"] == "conflict" ? "Already saved or in conflict. Check Projects." :
                        "File or folder not verified. Preview the file again or check the replacement path.");
                    return;
                }
                const auto provenance = "Workspace: " + visibleMessage(file->text()) + "\nOriginal path: " + visibleMessage(row["path"].toString());
                if (acceptLayer(this, parent) && visit == choice) offer(data, provenance);
            });
        });
        reset();
        open();
        file->setFocus();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == file || object == replacement)
            return activation.filter(object, event, object == file ? load : review) || QDialog::eventFilter(object, event);
        if (object == rows && original->isVisible())
            return activation.filter(object, event, original) || QDialog::eventFilter(object, event);
        return RootPicker::eventFilter(object, event);
    }

    bool included(const QTreeWidgetItem *item) const override
    {
        return states->currentIndex() <= 0 || item->data(0, Qt::UserRole).toJsonObject()["state"] == states->currentData().toString();
    }

    void reset()
    {
        changed();
        delete std::exchange(pending, nullptr);
        rows->clear();
        states->clear();
        states->addItem("All states");
        states->setEnabled(false);
        query->resetQuery();
        query->setEnabled(false);
        count->clear();
        hint->clear();
        summary->clear();
        detail->clear();
        replacement->clear();
        replacement->hide();
        original->hide();
        review->setEnabled(false);
        load->setEnabled(file->text().startsWith('/') && !file->text().contains(QChar::Null));
        status->setText("Choose Preview file to check this workspace. Nothing saved.");
    }

    static QString skippedReason(const QJsonObject &row)
    {
        const auto reason = row["reason"].toString();
        if (reason == "uri") return "URI entry";
        if (reason == "non_local") return "Not a local Linux path";
        if (reason == "expansion") return "Variable or home expansion";
        if (reason == "not_folder") return "Not a folder entry";
        if (reason == "no_path") return "No path field";
        if (reason == "invalid_path") return "Invalid path";
        return "Folder identity unsupported";
    }

    void describe()
    {
        const auto row = selected();
        const auto state = row["state"].toString();
        replacement->clear();
        replacement->setVisible(state == "missing");
        original->setVisible(state == "duplicate");
        original->setEnabled(!pending);
        review->setEnabled(!pending && state == "new" && !row["pin"].toString().isEmpty());
        const auto root = row["root"].toString();
        QString text;
        if (!root.isEmpty()) text = "Project: " + visibleMessage(root == "/" ? root : root.section('/', -1)) + " · " + visibleMessage(root);
        if (const int ignored = row["ignored"].toInt()) {
            if (!text.isEmpty()) text += " · ";
            text += QString("%1 folder %2 ignored").arg(ignored).arg(ignored == 1 ? "field" : "fields");
        }
        detail->setText(text);
        if (row.isEmpty()) status->setText("Select a folder to review.");
        else if (state == "new") status->setText("Review this folder before saving. No setup will run.");
        else if (state == "missing") status->setText("Missing folder. Enter a replacement to review it separately. The file will not change.");
        else if (state == "duplicate") {
            const int first = row["duplicate"].toInt();
            original->setText(QString("Show row %1").arg(first));
            status->setText(QString("Same directory as row %1. Enter selects that row, clearing the filter if needed.").arg(first));
        }
        else if (state == "saved") status->setText("Already saved · " + row["existing"].toString());
        else if (state == "conflict") status->setText("Saved identity or path in conflict. Check Projects.");
        else if (state == "unsupported") status->setText(skippedReason(row) + ". Entry skipped. Only local folder paths can be reviewed.");
        else status->setText("Local directory unavailable. Check access and preview the file again.");
    }

    const QStringList guard;
    QLineEdit *file = new QLineEdit, *replacement = new QLineEdit;
    QComboBox *states = new QComboBox;
    QLabel *summary = note({}), *detail = note({}), *status = note({});
    QPushButton *load = button("workspacePreview", "Preview file");
    QPushButton *original = button("workspaceOriginal", "");
    QObject *pending = nullptr;
};

// A private label is never used to reconstruct a path or select a project.
class ProjectEditor final : public QDialog {
public:
    ProjectEditor(QWidget *parent, const QString &id, const QString &root, const QJsonObject &before,
                  std::function<void(QJsonObject)> save) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("projectEditor");
        setWindowTitle("Organize project");
        resize(560, 360);
        auto *box = new QVBoxLayout(this);
        box->addWidget(note("This device only · Project " + id));
        auto *location = new QPlainTextEdit(visibleMessage(root));
        location->setReadOnly(true);
        location->setTabChangesFocus(true);
        location->setAccessibleName("Saved root");
        location->setMaximumHeight(70);
        box->addWidget(location);
        auto *form = new QFormLayout;
        box->addLayout(form);
        pinned->setObjectName("projectPinned");
        pinned->setChecked(before["pinned"].toBool());
        form->addRow(pinned);
        alias->setObjectName("projectAlias");
        alias->setText(before["alias"].toString());
        form->addRow("&Alias", alias);
        mark->load(before["mark"].toObject());
        form->addRow("&Icon", mark);
        group->setObjectName("projectGroupPath");
        group->setText(before["group"].toString());
        group->setPlaceholderText("Group / subgroup · e.g. Work/Review");
        form->addRow("Gro&up", group);
        goal->setObjectName("projectGoal");
        goal->setText(before["goal"].toString());
        form->addRow("&Goal", goal);
        tags->setObjectName("projectTags");
        QStringList labels;
        for (const auto &tag : before["tags"].toArray()) labels << tag.toString();
        tags->setText(labels.join(", "));
        tags->setPlaceholderText("Comma-separated, up to 8 tags");
        form->addRow("&Tags", tags);
        hint->setObjectName("projectEditStatus");
        box->addWidget(hint, 1);
        auto *row = new QHBoxLayout;
        box->addLayout(row);
        auto *reset = button("projectClear", "Clear fields");
        auto *cancel = button("projectCancelEdit", "Cancel");
        row->addWidget(reset);
        row->addStretch();
        row->addWidget(cancel);
        row->addWidget(apply);
        connect(cancel, &QPushButton::clicked, this, &ProjectEditor::reject);
        connect(reset, &QPushButton::clicked, this, [this] {
            pinned->setChecked(false);
            alias->clear();
            group->clear();
            mark->load({});
            goal->clear();
            tags->clear();
            alias->setFocus();
        });
        const auto changed = [this] {
            activation.cancel();
            if (reviewAgain) return;
            hint->setText("Search Projects by these fields. Clearing all fields and the pin removes the saved details. No changes to the folder or running work.");
            apply->setEnabled(true);
        };
        for (auto *field : {alias, group, goal, tags}) connect(field, &QLineEdit::textChanged, this, changed);
        connect(pinned, &QCheckBox::toggled, this, changed);
        for (auto *box : {mark->shape, mark->color}) connect(box, &QComboBox::currentIndexChanged, this, changed);
        changed();
        activation.bind(apply, [this, save = std::move(save)] {
            if (pending || reviewAgain) return;
            if (!group->text().isEmpty() && !ProjectGroups::valid(group->text())) {
                hint->setText("Use up to six group names separated by /. Each name must be nonempty, at most 32 UTF-8 bytes, with no leading or trailing spaces.");
                group->setFocus();
                return;
            }
            QJsonArray labels;
            if (!tags->text().trimmed().isEmpty()) {
                for (const auto &tag : tags->text().split(',')) labels.append(tag.trimmed());
            }
            pending = true;
            hint->setText("Saving on this device…");
            setEnabled(false);
            QJsonObject details{{"alias", alias->text().trimmed()}, {"goal", goal->text().trimmed()},
                                {"group", group->text()}, {"pinned", pinned->isChecked()}, {"tags", labels}};
            const auto symbol = mark->value();
            if (!symbol.isEmpty()) details.insert("mark", symbol);
            save(details);
        });
        open();
        alias->setFocus();
    }

    void refused(const QString &reason)
    {
        pending = false;
        reviewAgain = reason != "invalid" && reason != "busy";
        setEnabled(true);
        apply->setEnabled(!reviewAgain);
        const auto message = reason == "invalid" ? "Check single-line text and distinct, nonempty tags. UTF-8 limits: alias 80 bytes, goal 256, up to 8 tags of 32 each." :
            reason == "busy" ? "Private records are busy. Try again." :
            reason == "stale" ? "Project or saved details changed. Nothing overwritten. Copy any edits you need, then cancel and refresh Projects." :
            "Save not confirmed. Copy any edits you need, then cancel and refresh Projects before editing again.";
        hint->setText(message);
        announce(hint, message);
        alias->setFocus();
    }

private:
    void reject() override { if (!pending) QDialog::reject(); }
    QLineEdit *alias = new LocalField, *group = new LocalField, *goal = new LocalField, *tags = new LocalField;
    QCheckBox *pinned = new QCheckBox("Pin to top of Projects");
    ProjectMark::Picker *mark = new ProjectMark::Picker;
    QLabel *hint = note({});
    QPushButton *apply = button("projectApply", "Save details");
    ButtonActivation activation{this};
    bool pending = false, reviewAgain = false;
};

QString directoryIdentity(const QJsonObject &project)
{
    const auto identity = project["identity"].toObject();
    for (const auto *key : {"device", "inode", "createdSecs"}) {
        const auto value = identity[key].toString();
        if (QString::number(value.toULongLong()) != value) return {};
    }
    const int nanos = identity["createdNanos"].toInt(-1);
    if (nanos < 0 || nanos >= 1000000000) return {};
    return "Device: " + identity["device"].toString() + " · Inode: " + identity["inode"].toString() +
           " · Created (Unix): " + identity["createdSecs"].toString() + "." + QString::number(nanos).rightJustified(9, '0');
}

// One plain checkout snapshot can authorize one attempt. After dispatch the
// only request available here is inspection of the original operation.
class ProjectInit final : public QDialog {
public:
    ProjectInit(QDialog *parent, const QJsonObject &project, const QStringList &guard,
                std::function<bool()> current, std::function<void()> retire)
        : QDialog(parent), project(project), guard(guard), current(std::move(current)), retire(std::move(retire)),
          origin("Project: " + project["id"].toString() + "\nRoot: " + quotedLiteral(project["root"]) + "\n" + directoryIdentity(project))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("projectInitDialog");
        setWindowTitle("Initialize Git · Local project");
        resize(740, 450);
        auto *box = new QVBoxLayout(this);
        box->addWidget(note("Create an empty local repository in this saved folder. No files are staged or committed. "
                            "No remote, setup, hooks, shell or task changes."));
        auto *row = new QHBoxLayout;
        auto *label = new QLabel("Initial &branch");
        label->setBuddy(branch);
        branch->setObjectName("projectInitBranch");
        branch->installEventFilter(this);
        row->addWidget(label);
        row->addWidget(branch, 1);
        row->addWidget(review);
        box->addLayout(row);
        details->setObjectName("projectInitDetails");
        details->setAccessibleName("Saved directory, initial branch, Git destination and private staging folder");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        box->addWidget(details, 1);
        status->setObjectName("projectInitStatus");
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        auto *close = button("projectInitClose", "Close");
        bar->addWidget(check);
        check->hide();
        bar->addStretch();
        bar->addWidget(close);
        bar->addWidget(create);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(branch, &QLineEdit::textChanged, this, &ProjectInit::invalidate);
        activation.bind(review, [this] { preview(); });
        activation.bind(create, [this] { submit(true); });
        activation.bind(check, [this] { submit(false); });
        invalidate();
        branch->selectAll();
        branch->setFocus();
        open();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object != branch || branch->isReadOnly()) return false;
        const bool composing = activation.composing();
        const bool handled = activation.filter(object, event);
        if (composing != activation.composing()) invalidate();
        return handled;
    }

    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::WindowBlocked) invalidate();
        return QDialog::event(event);
    }

    void invalidate()
    {
        if (branch->isReadOnly()) return;
        activation.cancel();
        delete std::exchange(probe, nullptr);
        input.clear();
        token.clear();
        create->setEnabled(false);
        details->setPlainText(origin);
        const auto name = branch->text();
        const bool valid = !name.isEmpty() && name != "HEAD" && name != "@" && !name.startsWith("refs/") &&
                           !name.startsWith('-') && !name.contains(QChar::Null) && name.toUtf8().size() <= 255;
        review->setEnabled(valid && !activation.composing());
        status->setText(valid ? "Review checks the branch and folder without creating anything." :
                                "Enter a short Git branch name (up to 255 UTF-8 bytes), not HEAD, @, refs/… or an option.");
    }

    void preview()
    {
        invalidate();
        if (!current()) return reject();
        review->setEnabled(false);
        status->setText("Checking the saved directory, enclosing folders and branch name…");
        probe = new QObject(this);
        fetch(probe, QStringList{"project-init", "review", project["id"].toString(), branch->text()} + guard,
              [this](const QJsonObject &reply) {
            std::exchange(probe, nullptr)->deleteLater();
            if (!current()) return reject();
            if (QApplication::activeModalWidget() != this) return invalidate();
            const auto request = reply["request"].toObject();
            const auto id = request["operation"].toString();
            const auto stage = request["stage"].toString();
            const QJsonObject instance{{"boot", guard[1]}, {"keeper", guard[2]}};
            static const QRegularExpression digest("\\Asha256:[0-9a-f]{64}\\z"), previous("\\A[0-9a-f]{32}\\z");
            if (request["instance"] != instance || request["project"] != project || request["branch"] != branch->text() ||
                !validId(id) || !previous.match(request["previous"].toString()).hasMatch() ||
                stage != QDir(project["root"].toString()).filePath(".gentrix-init-" + id) ||
                !digest.match(reply["review"].toString()).hasMatch()) {
                const auto reason = reply["refused"].toString();
                if (reason == "invalid") {
                    status->setText("Not a valid short Git branch name. Edit the name and review again.");
                } else {
                    freeze();
                    status->setText(reason == "conflict" ? "A Git marker or overlapping saved project conflicts. Nothing created." :
                                    reason == "denied" ? "Cannot initialize here. Check folder ownership, permissions and location." :
                                    "Cannot verify this exact project and desk. Nothing created. Refresh Projects.");
                }
            } else {
                token = reply["review"].toString();
                operation = id;
                name = branch->text();
                input = QJsonDocument(request).toJson(QJsonDocument::Compact);
                details->setPlainText(origin + "\n\nInitial branch: " + quotedLiteral(name) +
                    "\nDestination: " + quotedLiteral(QDir(project["root"].toString()).filePath(".git")) +
                    "\n\nPrivate staging folder (may remain after failure):\n" + quotedLiteral(stage) +
                    "\nOperation: " + operation);
                status->setText("Check the branch and both paths. Create repository will not replace an existing .git.");
                create->setEnabled(true);
            }
            announce(status, status->text());
        });
    }

    void freeze()
    {
        activation.cancel();
        branch->setReadOnly(true);
        review->hide();
        create->setEnabled(false);
        create->hide();
        retire();
    }

    void submit(bool apply)
    {
        if (!current()) return reject();
        if (apply) freeze();
        check->setEnabled(false);
        check->show();
        status->setText(apply ? "Creating repository… Closing does not cancel creation. Check later with gentrix project-init receipts." :
                                "Checking this operation without creating anything…");
        fetch(qApp, QStringList{"project-init", apply ? "apply" : "inspect", token} + guard,
              [self = QPointer<ProjectInit>(this), apply](const QJsonObject &reply) {
            if (self && self->isVisible() && self->current()) self->outcome(reply, apply);
        }, input);
    }

    void outcome(const QJsonObject &reply, bool apply)
    {
        const auto result = reply["operation"] == operation && reply["root"] == project["root"] && reply["branch"] == name
                            ? reply["state"].toString() : QString();
        const auto reason = reply["refused"].toString();
        if (result == "published")
            status->setText("Repository created · No commit yet. Close and reopen Inspect folder to see Git tools.");
        else if (result == "changed")
            status->setText("The project, repository or branch changed. Reopen Inspect folder to check the current checkout.");
        else if (result == "failed")
            status->setText("Creation failed. Check the destination and private staging folder before doing anything else.");
        else if (apply && (reason == "stale" || reason == "conflict" || reason == "denied"))
            status->setText("Creation refused. Check the saved root, permissions and Git markers. Refresh Projects.");
        else if (apply)
            return submit(false);
        else
            status->setText("Creation not confirmed. Check the outcome again or use gentrix project-init receipts. Do not repeat creation.");
        check->setEnabled(true);
        if (QApplication::activeModalWidget() == this) announce(status, status->text());
    }

    const QJsonObject project;
    const QStringList guard;
    const std::function<bool()> current;
    const std::function<void()> retire;
    const QString origin;
    QLineEdit *branch = new QLineEdit("main");
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *status = note({});
    QPushButton *review = button("projectInitReview", "Review initialization");
    QPushButton *create = button("projectInitCreate", "Create repository");
    QPushButton *check = button("projectInitInspect", "Check outcome");
    FormActivation activation{this, review};
    QObject *probe = nullptr;
    QString token, operation, name;
    QByteArray input;
};

class ProjectsDialog final : public QDialog {
public:
    ProjectsDialog(QWidget *parent, const QString &space, const QString &spaceName,
                   const QJsonObject &layout, ProjectVisit visit, ProjectAccess access, ReviewLog record, StartTab openShell)
        : QDialog(parent), space(space), writable(access != ProjectAccess::Observe), host(access == ProjectAccess::Host),
          record(std::move(record)),
          guard{"--instance", layout["instance"].toObject()["boot"].toString(), layout["instance"].toObject()["keeper"].toString()}
    {
        const auto instance = layout["instance"].toObject();
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("projectsDialog");
        resize(960, 680);
        deskStyle(this, R"(
            QTreeWidget, QLineEdit, QPlainTextEdit { background: palette(base); border: 1px solid palette(mid);
                padding: 5px; selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QTreeWidget:focus, QLineEdit:focus, QPlainTextEdit:focus { border-color: palette(bright-text); }
            QHeaderView::section { background: palette(button); padding: 6px; border: none; }
            QPushButton#projectSave:enabled, QPushButton#projectOpen:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *machine = note("Machine: Local · " + QSysInfo::machineHostName());
        machine->setObjectName("projectsMachine");
        auto *heading = new QHBoxLayout;
        heading->addWidget(machine, 1);
        heading->addWidget(personalState);
        heading->addWidget(undoOrganization);
        heading->addWidget(board);
        board->setToolTip("Review delivery columns for saved projects · Not agent state");
        heading->addWidget(reorder);
        heading->addWidget(triage);
        undoOrganization->hide();
        triage->setToolTip("Hide, archive or restore several projects on this device. No terminal or folder changes.");
        heading->addWidget(organize);
        personalState->setObjectName("projectPersonalStatus");
        box->addLayout(heading);
        box->addWidget(pages, 1);
        auto *catalog = new QWidget;
        pages->addWidget(catalog);
        auto *items = new QVBoxLayout(catalog);
        items->setContentsMargins(0, 0, 0, 0);
        list->setObjectName("projectList");
        list->setAccessibleName("Local projects");
        list->setRootIsDecorated(false);
        list->setUniformRowHeights(true);
        list->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        list->header()->setStretchLastSection(false);
        list->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        visit.jump = [this, jump = std::move(visit.jump)](ProjectReading point) {
            if (acceptLayer(this)) jump(std::move(point));
        };
        auto *background = host && !visit.origin.tab.isEmpty() ? new BackgroundTab(activation) : nullptr;
        const auto adoption = std::move(visit.adoption);
        originals = new ProjectOriginals(this, list, guide, std::move(visit), instance, [this] {
            if (pages->currentWidget() != form && catalogAvailable) selectionChanged();
        });
        if (writable) originals->saveGroups = [this](const QJsonObject &batch) { saveOrganization(batch, false); };
        if (writable) originals->savedCheckouts = [this] { refreshCatalog(); };
        items->addWidget(originals, 1);
        items->addWidget(guide);
        confirmation->setObjectName("projectConfirmation");
        items->addWidget(confirmation);
        const QString scope = host ? "Open shell starts a new Host shell at the selected root in the current space: " :
            writable ? "Host shells unavailable. Check the profile and Terminal default in Settings → Workspace. Current space: " :
                       "Read-only · Current space: ";
        auto *destination = note(scope + spaceName + " · Space ID: " + space);
        destination->setObjectName("projectsSpace");
        auto *shells = new QHBoxLayout;
        shells->addWidget(destination, 1);
        shells->addWidget(capped);
        items->addLayout(shells);
        if (background) items->addWidget(background);

        pages->addWidget(form);
        auto *fields = new QVBoxLayout(form);
        fields->setContentsMargins(0, 0, 0, 0);
        fields->addWidget(note("Existing directory · relative paths start at " + QDir::homePath()));
        auto *input = new QHBoxLayout;
        path->setObjectName("projectPath");
        path->setAccessibleName("Directory path");
        input->addWidget(path, 1);
        auto *browse = button("projectBrowse", "Browse…");
        input->addWidget(browse);
        input->addWidget(review);
        fields->addLayout(input);
        auto *sources = new QHBoxLayout;
        sources->addWidget(newFolder);
        sources->addWidget(previousFolders);
        sources->addWidget(discover);
        sources->addWidget(importFile);
        sources->addWidget(cloneLocal);
        sources->addWidget(previousCopies);
        sources->addStretch();
        discover->setToolTip("Check direct child folders for a .git directory or file. No Git commands or setup.");
        fields->addLayout(sources);
        preview->setObjectName("projectPreview");
        preview->setAccessibleName("Project review");
        preview->setReadOnly(true);
        fields->addWidget(preview, 1);
        fields->addWidget(note("Saving records this root in your private catalog on this machine. "
                               "It does not modify the directory, run setup or launch a shell."));
        status->setObjectName("projectsStatus");
        box->addWidget(status);
        auto *row = new QHBoxLayout;
        row->addWidget(add);
        row->addWidget(refresh);
        row->addWidget(repair);
        row->addWidget(checkout);
        row->addStretch();
        cancel->setAutoDefault(false);
        row->addWidget(cancel);
        row->addWidget(launch);
        row->addWidget(save);
        box->addLayout(row);

        connect(cancel, &QPushButton::clicked, this, &ProjectsDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &ProjectsDialog::refreshCatalog);
        refresh->setToolTip("Refresh projects and original panes · F5");
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), catalog, refresh, &QPushButton::click);
        reload->setContext(Qt::WidgetWithChildrenShortcut);
        reload->setAutoRepeat(false);
        catalogChoice.bind(checkout, guide, [this] { inspectCheckout(); });
        catalogChoice.bind(organize, guide, [this] { editProject(); });
        activation.bind(triage, [this] { reviewVisibility(); });
        activation.bind(board, [this] {
            if (!catalogAvailable || active || personal.isEmpty()) return;
            auto *dialog = new ProjectBoard(this, list, personal.value("columns").toArray(), selectedId(), this->writable,
                [this](ProjectBoard *review, const QJsonObject &batch) { saveOrganization(batch, false, review); });
            dialog->open();
        });
        activation.bind(reorder, [this] {
            if (!catalogAvailable || active || personal.isEmpty()) return;
            ProjectOrder::review(this, list, catalogOrder, personal, selectedId(),
                [this](const QJsonObject &order) { saveOrganization(order, false); });
        });
        activation.bind(undoOrganization, [this] {
            if (!inverse.isEmpty()) saveOrganization(inverse, true);
        });
        connect(list, &QTreeWidget::itemSelectionChanged, this, &ProjectsDialog::selectionChanged);
        catalogChoice.bind(repair, guide, [this] {
            repairId = selectedId();
            if (!validId(repairId)) return;
            oldRoot = list->currentItem()->text(1);
            setAdding(true);
            path->clear();
            invalidateReview();
            path->setFocus();
        });
        activation.bind(add, [this] {
            setAdding(true);
            path->clear();
            invalidateReview();
            path->setFocus();
        });
        connect(browse, &QPushButton::clicked, this, [this] {
            auto *picker = new QFileDialog(this, "Choose an existing directory", QDir::homePath());
            picker->setAttribute(Qt::WA_DeleteOnClose);
            picker->setFileMode(QFileDialog::Directory);
            picker->setOption(QFileDialog::ShowDirsOnly);
            picker->setOption(QFileDialog::ReadOnly);
            picker->setOption(QFileDialog::DontResolveSymlinks);
            connect(picker, &QFileDialog::fileSelected, path, &QLineEdit::setText);
            picker->open();
        });
        connect(path, &QLineEdit::textChanged, this, &ProjectsDialog::invalidateReview);
        activation.bind(review, [this] { reviewPath(); });
        activation.bind(newFolder, [this, instance] {
            invalidateReview();
            auto *layer = new FolderCreation(this, instance, FolderCreation::Project, [this](const QString &folder, const QString &operation) {
                invalidateReview();
                status->setText("Checking the created directory and current catalog…");
                run({"project-folder", "adoption", operation, folder}, [this, folder, operation](const Reply &reply) {
                    if (QApplication::activeModalWidget() != this || pages->currentWidget() != form) return;
                    const auto data = QJsonDocument::fromJson(reply.output).object(), offer = data["projectReview"].toObject();
                    if (!reply.success || data["operation"] != operation || offer["source"] != folder || offer["root"] != folder) {
                        status->setText("Cannot verify the created folder. Nothing saved. Check the original directory and receipt.\nOperation: " + operation);
                        return;
                    }
                    reviewOffer(offer);
                    if (save->isEnabled()) preview->appendPlainText("Folder creation: " + operation + "\nNo repository or shell created. Save project records this directory only.");
                });
            });
            connect(path, &QLineEdit::textChanged, layer, [layer] { if (layer->isVisible()) layer->reject(); });
            connect(layer, &QDialog::rejected, this, [this] {
                if (QApplication::activeModalWidget() == this) newFolder->setFocus();
            });
        });
        activation.bind(discover, [this] { findCheckouts(); });
        activation.bind(cloneLocal, [this] { cloneProject(); });
        for (auto *history : {previousFolders, previousCopies}) {
            activation.bind(history, [this, history] {
                invalidateReview();
                auto *picker = new FolderHistory(this, history == previousFolders ? FolderHistory::Folders : FolderHistory::Copies,
                                                 guard, [this](const QJsonObject &data) { reviewOffer(data); });
                connect(path, &QLineEdit::textChanged, picker, [picker] { if (picker->isVisible()) picker->reject(); });
            });
        }
        activation.bind(importFile, [this] {
            invalidateReview();
            auto *picker = new WorkspacePicker(this, guard, lastWorkspace, [this](const QJsonObject &data, const QString &origin) {
                const auto source = data["source"].toString();
                path->setText(source);
                presentReview(source, data, {});
                if (save->isEnabled()) {
                    preview->appendPlainText(origin);
                    preview->setFocus();
                }
            });
            connect(path, &QLineEdit::textChanged, picker, [picker] { if (picker->isVisible()) picker->reject(); });
        });
        activation.bind(save, [this] { adopt(); });
        connect(list, &QTreeWidget::currentItemChanged, this, &ProjectsDialog::selectionChanged);
        const auto delivery = [background] { return background ? background->delivery() : TabDelivery::Enter; };
        catalogChoice.bind(capped, guide, [this, layout, openShell, delivery] {
            const auto project = selectedId();
            if (!validId(project)) return;
            const auto root = list->currentItem()->text(1);
            newProjectTab(this, layout, this->space, project, root, delivery(), [this, project, root, openShell](QStringList proposal, TabDelivery choice) {
                if (capped->isEnabled() && selectedId() == project && list->currentItem()->text(1) == root && acceptLayer(this))
                    openShell(std::move(proposal), choice);
            });
        });
        catalogChoice.bind(launch, guide, [this, delivery, openShell = std::move(openShell)] {
            const auto project = selectedId();
            if (!validId(project)) return;
            const auto root = list->currentItem()->text(1);
            const auto choice = delivery();
            if (acceptLayer(this)) openShell({"--project", project, root}, choice);
        });
        const bool dropped = writable && !adoption.isEmpty();
        const auto existing = dropped ? adoption["existing"].toString() : QString();
        setAdding(dropped && existing.isEmpty());
        cancel->setFocus();
        open();
        if (pages->currentWidget() == form) {
            reviewOffer(adoption);
        } else {
            load(existing);
            if (!dropped) originals->restoreQuery();
        }
    }

private:
    void keyPressEvent(QKeyEvent *event) override
    {
        if (event->key() == Qt::Key_Slash && event->modifiers() == Qt::NoModifier && pages->currentWidget() != form) {
            originals->focusSearch();
            return;
        }
        QDialog::keyPressEvent(event);
    }

    void reviewOffer(const QJsonObject &offer)
    {
        const auto source = offer["source"].toString();
        path->setText(source);
        presentReview(source, offer, {});
        preview->setFocus();
    }

    void cloneProject()
    {
        invalidateReview();
        // The application window owns a pending copy, not the transient
        // Projects layer. Completion never reopens the layer or takes focus.
        auto *desk = parentWidget()->window();
        auto *job = static_cast<ProjectClone *>(desk->findChild<QDialog *>("localClone", Qt::FindDirectChildrenOnly));
        if (!job) job = new ProjectClone(desk);
        QJsonArray roots;
        for (int i = 0; i < list->topLevelItemCount(); ++i) {
            const auto *row = list->topLevelItem(i);
            if (row->text(2) == "available") roots.append(QJsonObject{{"id", row->text(3)}, {"root", row->text(1)}});
        }
        const QPointer<ProjectsDialog> layer(this);
        job->present(guard, roots, [layer] {
            if (layer && layer->pages->currentWidget() == layer->form) acceptLayer(layer);
        }, [layer](const QJsonObject &offer) {
            if (!layer || QApplication::activeModalWidget() != layer || layer->pages->currentWidget() != layer->form) return;
            layer->reviewOffer(offer);
        });
    }

    void inspectCheckout()
    {
        const auto id = selectedId();
        if (!validId(id))
            return;
        const auto root = list->currentItem()->text(1);
        auto *dialog = new QDialog(this);
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setWindowTitle("Projects · Inspect folder");
        dialog->setObjectName("projectCheckoutDialog");
        dialog->resize(740, 420);
        auto *box = new QVBoxLayout(dialog);
        auto *state = note("Checking the selected project root and Git metadata…");
        state->setObjectName("checkoutState");
        box->addWidget(state);
        auto *body = new QPlainTextEdit;
        body->setReadOnly(true);
        body->setTabChangesFocus(true);
        body->setObjectName("checkoutEvidence");
        body->setAccessibleName("Local project, Git base and worktree directories");
        const auto origin = "Project: " + id + "\nRoot: " + visibleMessage(root);
        body->setPlainText(origin);
        box->addWidget(body, 1);
        box->addWidget(note("Read-only snapshot. No file changes or index contents checked. Close and reopen to refresh."));
        auto *bar = new QHBoxLayout;
        auto *tools = new QWidget;
        auto *commands = new QHBoxLayout(tools);
        commands->setContentsMargins(0, 0, 0, 0);
        bar->addWidget(tools);
        auto *staged = button("checkoutStaged", "Staged changes…");
        auto *working = button("checkoutWorking", "Working files…");
        auto *worktrees = button("projectWorktrees", "Worktrees…");
        auto *initialize = button("projectInit", "Initialize Git…");
        for (auto *action : {staged, working, worktrees, initialize}) {
            action->setEnabled(false);
            action->hide();
            commands->addWidget(action);
        }
        bar->addStretch();
        auto *close = button("checkoutClose", "Close");
        bar->addWidget(close);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
        const auto current = [this, dialog, tools, id, root] {
            return dialog->isVisible() && tools->isEnabled() && catalogAvailable && checkout->isEnabled() &&
                   selectedId() == id && list->currentItem()->text(1) == root && list->currentItem()->text(2) == "available";
        };
        const auto expire = [tools, state] {
            tools->setEnabled(false);
            tools->hide();
            state->setText("Selection changed. Close and reopen Inspect folder for the selected project.");
        };
        connect(list, &QTreeWidget::itemSelectionChanged, dialog, expire);
        connect(list, &QTreeWidget::currentItemChanged, dialog, expire);
        connect(list, &QTreeWidget::itemChanged, dialog, [current, expire] { if (!current()) expire(); });
        dialog->open();
        fetch(dialog, QStringList{"checkout", id} + guard, [this, dialog, staged, working, worktrees, initialize, current,
                                                          id, root, origin, state, body](const QJsonObject &data) {
            if (!current()) return;
            const auto project = data["project"].toObject();
            if (project["id"] != id || project["root"] != root) {
                const auto why = data["refused"].toString();
                if (why == "stale" || why == "missing")
                    state->setText("The project, worktree registration or local desk changed. Refresh Projects and check the original root.");
                else if (why == "denied")
                    state->setText("Cannot inspect this Git directory. Check its ownership, permissions and links.");
                else
                    state->setText("Checkout unavailable. Check the Git installation and metadata at this exact root. No other directory was used.");
                return;
            }
            auto *actions = new ButtonActivation(dialog);
            actions->setParent(dialog);
            if (data["checkout"].isNull() && data["pin"].isNull()) {
                const auto identity = directoryIdentity(project);
                if (identity.isEmpty()) {
                    state->setText("Cannot verify the saved directory identity. Refresh Projects.");
                    return;
                }
                state->setText("Folder only · No .git at this root. Parent directories were not searched.");
                body->setPlainText(origin + "\n" + identity);
                if (!writable) return;
                initialize->setEnabled(true);
                initialize->show();
                actions->bind(initialize, [this, dialog, initialize, state, project, current] {
                    if (!current()) return;
                    auto *layer = new ProjectInit(dialog, project, guard, current, [initialize, state] {
                        initialize->setEnabled(false);
                        initialize->hide();
                        state->setText("Snapshot out of date. Close and reopen Inspect folder to check this root again.");
                    });
                    connect(list, &QTreeWidget::itemSelectionChanged, layer, &QDialog::reject);
                    connect(list, &QTreeWidget::currentItemChanged, layer, &QDialog::reject);
                });
                return;
            }
            const auto snapshot = data["checkout"].toObject();
            const auto admin = snapshot["worktree"].toObject()["path"].toString();
            const auto common = snapshot["common"].toObject()["path"].toString();
            const auto branch = snapshot["branch"].toString(), commit = snapshot["commit"].toString();
            if (admin.isEmpty() || common.isEmpty() || (branch.isEmpty() && commit.isEmpty())) {
                state->setText("Checkout unavailable. Git identity or base could not be verified.");
                return;
            }
            const auto pin = data["pin"].toString();
            static const QRegularExpression hash("\\A[0-9a-f]{64}\\z");
            if (!hash.match(pin).hasMatch()) {
                state->setText("Checkout unavailable. Reopen Inspect folder to check this root again.");
                return;
            }
            for (auto *action : {staged, working, worktrees}) {
                action->setEnabled(true);
                action->show();
            }
            for (auto *action : {working, staged}) {
                actions->bind(action, [this, dialog, id, root, pin, base = snapshot["commit"], unstaged = action == working, current] {
                    if (current()) openChanges(dialog, guard, id, root, pin, base, unstaged);
                });
            }
            actions->bind(worktrees, [this, dialog, id, root, pin, current] {
                if (current()) listWorktrees(dialog, id, root, pin);
            });
            const bool linked = admin != common;
            state->setText(linked ? "Linked worktree · Shares repository data and most refs with other checkouts."
                                  : "Main worktree · Other worktrees may share this repository.");
            body->setPlainText(origin + "\n\n" + (branch.isEmpty() ? QString("Detached HEAD") : "Branch: " + visibleMessage(branch)) +
                "\nBase: " + (commit.isEmpty() ? QString("Unborn branch · no commit yet") : commit) +
                "\nObject format: " + snapshot["objectFormat"].toString() +
                "\n\nWorktree metadata: " + visibleMessage(admin) + (linked ? "\nCommon repository: " + visibleMessage(common) : QString()));
        });
    }

    static void openChanges(QWidget *parent, const QStringList &guard, const QString &id, const QString &root,
                            const QString &pin, const QJsonValue &base, bool working)
    {
        auto *dialog = new QDialog(parent);
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setObjectName(working ? "projectWorking" : "projectStaged");
        dialog->setWindowTitle(working ? "Projects · Working files" : "Projects · Staged changes and conflicts");
        dialog->resize(working ? QSize(840, 510) : QSize(940, 600));
        auto *box = new QVBoxLayout(dialog);
        box->setContentsMargins(0, 0, 0, 0);
        box->addWidget(listing(dialog, guard, id, root, pin, base, working, new ChangeSearch(nullptr)));
        dialog->open();
    }

public:
    static QWidget *listing(QWidget *parent, const QStringList &guard, const QString &id, const QString &root,
                            const QString &pin, const QJsonValue &base, bool working, ChangeSearch *search)
    {
        if (!working) return new ProjectStaged(parent, guard, id, root, pin, base, search);
        const bool embedded = search->embedded();
        auto *dialog = new QWidget(parent);
        auto *box = new QVBoxLayout(dialog);
        const auto source = "Root: " + visibleMessage(root) + "\nBase: " + base.toString("Unborn branch");
        auto *origin = note(embedded ? "Root: " + visibleMessage(root) : source);
        if (embedded) {
            box->setContentsMargins(0, 0, 0, 0);
            box->setSpacing(3);
            origin->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
        }
        origin->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        box->addWidget(origin);
        auto *state = note("Reading local Git status without external helpers…");
        state->setObjectName("workingState");
        box->addWidget(state);
        auto *rows = search->rows;
        rows->setObjectName("workingRows");
        rows->setAccessibleName("Working files reported by Git. Select a path for details.");
        rows->setHeaderLabels({"Working change", "Git XY", "Working mode", "Path"});
        if (embedded) {
            rows->setColumnHidden(2, true);
            rows->header()->moveSection(3, 0);
        }
        rows->setRootIsDecorated(false);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(search);
        box->addWidget(rows, 2);
        auto *detail = new QPlainTextEdit;
        detail->setObjectName("workingDetails");
        detail->setAccessibleName("Selected working path and Git status");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        if (!embedded) box->addWidget(detail, 1);
        auto *read = button("workingRead", "Read private text…");
        read->setEnabled(false);
        auto *compare = button("workingCompare", "Compare to index…");
        compare->setEnabled(false);
        if (embedded) {
            read->setAccessibleName(read->text());
            compare->setAccessibleName(compare->text());
            read->setText("Read…");
            compare->setText("Compare…");
        }
        connect(rows, &QTreeWidget::itemSelectionChanged, detail, [rows, detail, read, compare, embedded] {
            auto *row = rows->currentItem();
            const bool selected = row && row->isSelected() && row->type() != QTreeWidgetItem::UserType;
            const bool available = selected && row->data(0, Qt::UserRole).toJsonObject()["version"].isString();
            read->setEnabled(available);
            compare->setEnabled(selected && row->data(0, Qt::UserRole + 1).isValid());
            detail->setPlainText(selected ? "Path: " + ChangeTree::label(row, 3) + "\nWorking change: " + row->text(0) +
                " · Git XY: " + row->text(1) + " · Working mode: " + row->text(2) +
                (available ? "" : "\nNo preview: requires one regular file, without links or mount crossings.") +
                (embedded ? "\n\n" + rows->accessibleDescription() : QString()) : QString());
        });
        connect(read, &QPushButton::clicked, dialog, [guard, dialog, rows, id, root, pin] {
            auto *item = rows->currentItem();
            if (!item || !item->isSelected()) return;
            const auto key = item->data(0, Qt::UserRole).toJsonObject();
            if (!key["version"].isString()) return;
            new ProjectPreview(dialog, guard, id, pin, visibleMessage(root) + "\nWorking file: " + ChangeTree::label(item, 3), key, ProjectPreview::Working);
        });
        connect(compare, &QPushButton::clicked, dialog, [guard, dialog, rows, id, root, pin, search] {
            const auto *item = rows->currentItem();
            if (!item || !item->isSelected()) return;
            const auto pair = item->data(0, Qt::UserRole + 1).toJsonObject();
            if (pair.isEmpty()) return;
            const auto key = item->data(0, Qt::UserRole).toJsonObject();
            const QJsonObject choice{{"path", key["path"]}, {"version", pair["version"]}};
            new ProjectDiff(dialog, guard, id, pin, visibleMessage(root) + "\nPath: " + ChangeTree::label(item, 3), choice, pair, search->folds());
        });
        box->addWidget(note(embedded ? "Working files only · No ignored files or edits inside submodules."
            : "Git observation, not a clean-checkout guarantee. XY is index then working state, ?? is untracked. "
              "Staged-only paths, ignored files and edits inside submodules are not listed. Close and reopen to refresh."));
        auto *bar = new QHBoxLayout;
        bar->addWidget(read);
        bar->addWidget(compare);
        if (!embedded) {
            auto *close = button("workingClose", "Close");
            bar->addStretch();
            bar->addWidget(close);
            connect(close, &QPushButton::clicked, parent, &QWidget::close);
        }
        box->addLayout(bar);
        if (embedded) box->addWidget(detail, 1);
        fetch(dialog, QStringList{"working", id, pin} + guard, [id, pin, base, rows, search, state, origin, embedded, source](const QJsonObject &data) {
            if (data["project"] != id || data["pin"] != pin || data["base"] != base || !data["working"].isArray()) {
                const auto why = data["refused"].toString();
                state->setText(why == "busy" ? "Index locked. Wait for the writer to finish, then reopen."
                    : why == "stale" ? "Checkout or index changed. Inspect this checkout again."
                    : why == "exhausted" ? "The status or index exceeds the read limit. No partial list shown."
                    : why == "denied" ? "Git could not read status without warnings or external helpers. Check filters and file permissions."
                    : "Working status unavailable. Verify this checkout and local Git support.");
                return;
            }
            const auto evidence = source + "\nIndex: " + data["index"].toString("Not created yet");
            if (embedded) rows->setAccessibleDescription(evidence);
            else origin->setText(evidence);
            int untracked = 0, conflicts = 0;
            const auto entries = data["working"].toArray();
            for (const auto &entry : entries) {
                const auto row = entry.toObject();
                auto change = row["status"].toString().replace('_', ' ');
                untracked += change == "untracked";
                conflicts += change == "unmerged";
                if (row["submodule"].toBool()) change += " · submodule";
                const auto mode = row["workingMode"].toString("Not reported");
                const auto path = row["path"].toObject();
                auto *item = new QTreeWidgetItem(rows, {change, row["xy"].toString(), mode == "000000" ? QString("Absent") : mode,
                                                        visibleMessage(path["display"].toString())});
                item->setData(0, Qt::UserRole, QJsonObject{{"path", path["bytes"]}, {"version", row["version"]}});
                ChangeSearch::classify(item, row);
                if (embedded && row["fileVersion"].isString())
                    item->setData(0, Qt::UserRole + 2, QJsonObject{{"path", path["bytes"]}, {"version", row["fileVersion"]}});
                const auto token = row["version"].isString() ? row["version"] : row["deletion"];
                if (token.isString() && row["status"] != "unmerged") {
                    const auto label = row["workingMode"].isString() && mode != "000000" ? "Working file · " + mode : QString("Working file");
                    item->setData(0, Qt::UserRole + 1, QJsonObject{{"left", "Index"}, {"right", label}, {"version", token},
                                  {"before", row["indexObject"]}, {"after", row["version"]}});
                }
            }
            state->setText(entries.isEmpty() ? "No unstaged, unmerged or untracked paths reported."
                : QString("Unstaged: %1 · Unmerged: %2 · Untracked: %3").arg(entries.size() - conflicts - untracked).arg(conflicts).arg(untracked));
            search->ready(state, pin, data["index"].toString());
            if (!embedded && !entries.isEmpty()) rows->setFocus();
        });
        return dialog;
    }

private:
    QString absoluteInput() const
    {
        const auto input = path->text();
        return input.startsWith('/') ? input : QDir::homePath() + '/' + input;
    }

    void findCheckouts()
    {
        invalidateReview();
        const auto source = absoluteInput();
        auto *picker = new RootPicker(this);
        picker->setWindowTitle("Add project · Find checkouts");
        picker->setObjectName("discoverProjects");
        picker->resize(790, 460);
        auto *box = new QVBoxLayout(picker);
        auto *location = note("Checking direct children of " + visibleMessage(source));
        box->addWidget(location);
        box->addWidget(note("A .git marker is a hint, not a verified repository. No Git commands, setup or file contents."));
        auto *rows = picker->rows;
        rows->setObjectName("discoverRows");
        rows->setAccessibleName("Possible checkouts in the chosen directory");
        rows->setHeaderLabels({"Folder", ".git marker", "Catalog", "Saved project ID"});
        picker->addRows(box, "Filter checkouts by folder, marker, catalog state or ID");
        auto *counts = note({});
        box->addWidget(counts);
        auto *state = note("Looking for checkout markers…");
        state->setObjectName("discoverState");
        box->addWidget(state);
        auto *bar = new QHBoxLayout;
        auto *close = button("discoverClose", "Cancel");
        auto *choose = picker->review;
        choose->setObjectName("discoverReview");
        bar->addStretch();
        bar->addWidget(close);
        bar->addWidget(choose);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, picker, &QDialog::reject);
        connect(path, &QLineEdit::textChanged, picker, [picker] { if (picker->isVisible()) picker->reject(); });
        connect(rows, &QTreeWidget::itemSelectionChanged, picker, [rows, choose, state, picker] {
            const auto row = picker->selected();
            choose->setEnabled(rows->isEnabled() && !row["pin"].toString().isEmpty());
            if (row.isEmpty()) state->setText("Select a folder to review.");
            else if (row["state"] == "saved") state->setText("Already saved. Select this project in Projects.");
            else if (row["state"] == "conflict") state->setText("The path or directory belongs to a different saved root. Check Projects.");
            else state->setText("Review checks the same folder and marker again. Saving is separate.");
        });
        picker->visible.bind(choose, picker->hint, [this, picker, choose, rows, state, source] {
            const auto row = picker->selected();
            const auto pin = row["pin"].toString(), name = row["name"].toString();
            if (pin.isEmpty() || !writable || source != absoluteInput()) return;
            choose->setEnabled(false);
            rows->setEnabled(false);
            picker->query->setEnabled(false);
            state->setText("Rechecking the selected folder and marker…");
            fetch(picker, QStringList{"project-discover", source, "--review", name, pin} + guard,
                  [this, picker, state, child = row["path"].toString(), requested = picker->choice](const QJsonObject &data) {
                if (!picker->isVisible()) return;
                if (requested != picker->choice || QApplication::activeModalWidget() != picker) {
                    state->setText("Review interrupted. Cancel and find checkouts again.");
                    return;
                }
                if (data["source"] != child || data["root"] != child || !data["existing"].isNull()) {
                    state->setText("Folder or marker no longer verified. Cancel and find checkouts again.");
                    return;
                }
                if (!acceptLayer(picker, this) || requested != picker->choice) return;
                path->setText(child);
                presentReview(child, data, {});
                if (save->isEnabled()) preview->setFocus();
            });
        });
        picker->open();
        fetch(picker, QStringList{"project-discover", source} + guard,
              [picker, location, rows, state, counts, source](const QJsonObject &data) {
            if (!picker->isVisible()) return;
            const auto root = data["root"].toString();
            if (components(data["source"].toString()) != components(source) || !root.startsWith('/') || !data["candidates"].isArray()) {
                state->setText(data["refused"] == "exhausted" ? "Over 8,192 entries or 64 candidates. No partial list shown. Choose a narrower folder."
                    : "Cannot check this folder. Check the path and the original desk.");
                return;
            }
            location->setText("Direct children of " + visibleMessage(root));
            for (const auto &entry : data["candidates"].toArray()) {
                auto row = entry.toObject();
                const auto name = row["name"].toString();
                const auto child = QDir(root).filePath(name);
                if (!validRoot(child, name)) {
                    rows->clear();
                    state->setText("Invalid child directory. No partial list shown.");
                    return;
                }
                row["path"] = child;
                auto *item = new RootRow(rows, {visibleMessage(name), row["marker"].toString(), row["state"].toString(), row["existing"].toString()});
                item->setData(0, Qt::UserRole, row);
                item->setToolTip(0, visibleMessage(child));
            }
            counts->setText(QString("%1 entries · %2 candidates · %3 skipped (hidden, linked or unsupported)")
                            .arg(data["scanned"].toInt()).arg(rows->topLevelItemCount()).arg(data["skipped"].toInt()));
            picker->loaded();
            state->setText(rows->topLevelItemCount() ? "Select a folder to review." : "No eligible checkout markers in these direct children.");
            if (QApplication::activeModalWidget() == picker && rows->topLevelItemCount()) rows->setFocus();
        });
    }

    void listWorktrees(QDialog *inspection, const QString &id, const QString &root, const QString &pin)
    {
        auto *dialog = new RootPicker(inspection);
        dialog->setWindowTitle("Projects · Existing worktrees");
        dialog->setObjectName("worktreesDialog");
        dialog->resize(900, 530);
        auto *box = new QVBoxLayout(dialog);
        box->addWidget(note("Registered worktrees for " + visibleMessage(root)));
        auto *rows = dialog->rows;
        rows->setObjectName("worktreeRows");
        rows->setAccessibleName("Git worktrees registered with this repository");
        rows->setHeaderLabels({"Location", "Directory", "Registration", "Branch", "Root"});
        dialog->addRows(box, "Filter worktrees by branch, registration or root", 2);
        auto *detail = new QPlainTextEdit;
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setAccessibleName("Selected worktree root, recorded base and project membership");
        detail->setObjectName("worktreeDetails");
        box->addWidget(detail, 1);
        box->addWidget(note("Git locks protect registrations from removal, not edits. No worktree will be created, unlocked or pruned. File changes are not checked."));
        auto *state = note("Reading Git registrations…");
        state->setObjectName("worktreeState");
        box->addWidget(state);
        auto *bar = new QHBoxLayout;
        auto *reviewRoot = dialog->review;
        reviewRoot->setObjectName("worktreeReview");
        auto *close = button("worktreeClose", "Close");
        bar->addStretch();
        bar->addWidget(close);
        bar->addWidget(reviewRoot);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
        connect(list, &QTreeWidget::itemSelectionChanged, dialog, &RootPicker::changed);
        connect(rows, &QTreeWidget::itemSelectionChanged, dialog, [this, dialog, rows, detail, state, reviewRoot] {
            const auto *item = rows->currentItem();
            const auto row = dialog->selected();
            const auto existing = row["existing"].toString();
            const bool ready = writable && rows->isEnabled() && !row["pin"].toString().isEmpty();
            reviewRoot->setEnabled(ready);
            detail->clear();
            if (row.isEmpty()) {
                state->setText("Select a registration for details.");
                return;
            }
            detail->setPlainText("Root: " + item->text(4) + "\nBranch: " + item->text(3) +
                "\nRecorded base: " + row["commit"].toString("None") +
                (existing.isEmpty() ? QString() : "\nProject: " + existing));
            if (!writable)
                state->setText("Read-only · Adding a project is disabled.");
            else if (!existing.isEmpty())
                state->setText("Already saved. Select that project in Projects to open a shell.");
            else if (!ready)
                state->setText("This registration cannot be adopted. Check the original root and Git registration.");
            else
                state->setText("Review this directory before saving it as a separate project.");
        });
        dialog->visible.bind(reviewRoot, dialog->hint, [this, dialog, inspection, id, rows, reviewRoot, state] {
            const auto row = dialog->selected();
            const auto pin = row["pin"].toString(), source = row["path"].toString();
            if (!writable || pin.isEmpty() || id != selectedId())
                return;
            reviewRoot->setEnabled(false);
            rows->setEnabled(false);
            dialog->query->setEnabled(false);
            state->setText("Checking this worktree and its recorded base again…");
            fetch(dialog, QStringList{"worktree-review", id, pin} + guard,
                  [this, dialog, inspection, id, source, state, requested = dialog->choice](const QJsonObject &data) {
                if (!dialog->isVisible()) return;
                if (requested != dialog->choice || id != selectedId() || QApplication::activeModalWidget() != dialog) {
                    state->setText("Review interrupted. Reopen Worktrees and select the intended directory again.");
                    return;
                }
                if (data["source"] != source || data["root"] != source || !data["existing"].isNull()) {
                    state->setText("Worktree no longer verified. Close and reopen Worktrees before reviewing again.");
                    return;
                }
                if (!acceptLayer(dialog, inspection) || requested != dialog->choice || id != selectedId() ||
                    !acceptLayer(inspection, this) || id != selectedId()) return;
                setAdding(true);
                path->setText(source);
                presentReview(source, data, {});
                if (save->isEnabled()) {
                    status->setText("Verified worktree. Save records the directory only, not a branch or commit. No shell will start.");
                    preview->setFocus();
                }
            });
        });
        dialog->open();
        fetch(dialog, QStringList{"worktrees", id, "--checkout", pin} + guard, [dialog, id, root, rows, state](const QJsonObject &data) {
            if (data["project"] != id || data["root"] != root || data["worktrees"].toArray().isEmpty()) {
                const auto reason = data["refused"].toString();
                state->setText(reason == "missing" ? "No checkout at the selected root. Check the original project."
                    : reason == "stale" ? "Checkout changed. Close this list and reopen Inspect folder before reviewing worktrees."
                    : reason == "exhausted" ? "Git registration list exceeds the read limit. No partial list shown."
                    : "Could not verify this checkout. Refresh Projects and inspect the original root.");
                return;
            }
            const auto records = data["worktrees"].toArray();
            for (const auto &entry : records) {
                const auto row = entry.toObject();
                const auto kind = row["bare"].toBool() ? QString("Bare") : row["main"].toBool() ? QString("Main") : QString("Linked");
                const auto registration = row["prunable"].toBool() ? "Prunable" : row["locked"].toBool() ? "Locked" : "Registered";
                auto *item = new RootRow(rows, {kind + (row["current"].toBool() ? " · Selected project" : ""),
                    row["state"].toString(), registration, visibleMessage(row["branch"].toString(row["bare"].toBool() ? "None" : "Detached")),
                    visibleMessage(row["path"].toString())});
                item->setData(0, Qt::UserRole, row);
            }
            dialog->loaded();
            state->setText("Select a registration for details.");
            rows->setFocus();
        });
    }

    void setAdding(bool adding)
    {
        activation.cancel();
        if (!adding) {
            repairId.clear();
            oldRoot.clear();
            relocation = {};
        }
        const bool moving = !repairId.isEmpty();
        setWindowTitle(moving ? "Repair project path" : adding ? "Add project" : "Projects");
        save->setText(moving ? "Update path" : "Save project");
        repair->hide();
        discover->setVisible(!moving);
        importFile->setVisible(!moving && writable);
        newFolder->setVisible(!moving && writable);
        previousFolders->setVisible(!moving && writable);
        cloneLocal->setVisible(!moving && writable);
        previousCopies->setVisible(!moving && writable);
        launch->setEnabled(false);
        capped->setEnabled(false);
        save->setEnabled(false);
        pages->setCurrentIndex(adding ? 1 : 0);
        add->setVisible(!adding);
        refresh->setVisible(!adding);
        organize->setVisible(!adding);
        triage->setVisible(!adding);
        reorder->setVisible(!adding);
        board->setVisible(!adding);
        undoOrganization->setVisible(!adding && !inverse.isEmpty());
        personalState->setVisible(!adding);
        launch->setVisible(!adding);
        checkout->setVisible(!adding);
        save->setVisible(adding);
        cancel->setText(adding ? "Cancel" : "Close");
    }

    void reject() override
    {
        if (pending || (pages->currentWidget() != form && originals->clearQuery()))
            return;
        if (pages->currentWidget() == form && pages->isEnabled()) {
            invalidateReview();
            setAdding(false);
            cancel->setFocus();
            load(selectedId());
            return;
        }
        QDialog::reject();
    }

    QString selectedId() const
    {
        const auto *item = list->currentItem();
        return item && item->isSelected() && !item->isHidden() ? item->text(3) : QString();
    }

    void selectionChanged()
    {
        activation.cancel();
        if (!catalogAvailable) return;
        const auto project = selectedId();
        const bool selected = !project.isEmpty();
        const bool available = selected && list->currentItem()->text(2) == "available";
        const bool moved = selected && !available && list->currentItem()->text(2) != "unavailable";
        repair->setVisible(writable && moved && pages->currentWidget() != form);
        repair->setEnabled(writable && moved);
        organize->setEnabled(writable && selected && !personal.isEmpty());
        launch->setEnabled(host && validId(space) && available);
        capped->setEnabled(launch->isEnabled());
        capped->setAccessibleDescription({});
        launch->setAccessibleDescription({});
        launch->setToolTip({});
        checkout->setEnabled(available);
        if (!writable)
            status->setText("Read-only · Adding projects and opening shells are disabled.");
        else if (!selected)
            status->setText(list->topLevelItemCount() ? (host ? "Select a project to open a shell." : "Select a project to inspect its root.")
                                                      : "No projects yet. Add an existing directory.");
        else if (moved)
            status->setText("Root is " + list->currentItem()->text(2) + ". If the original directory moved, choose Repair path. A copy cannot replace it.");
        else if (!available)
            status->setText("Root unavailable. Check access to the original directory and refresh.");
        else if (!host) {
            status->setText("Saved root available · Inspect the checkout without starting a shell.");
            launch->setAccessibleDescription("Host shells unavailable. Check Settings → Workspace.");
            capped->setAccessibleDescription(launch->accessibleDescription());
        } else {
            // The catalog and pane list scroll independently. The visible
            // pane preview need not be the destination of Open shell.
            const auto root = visibleMessage(list->currentItem()->text(1)).replace('\n', "\\n").replace('\t', "\\t");
            const auto label = "Open shell · Project " + project + " · ";
            const auto room = qMax(220, width() - 48 - status->fontMetrics().horizontalAdvance(label));
            status->setText(label + status->fontMetrics().elidedText(root, Qt::ElideMiddle, room));
            launch->setAccessibleDescription(label + root);
            capped->setAccessibleDescription("Review memory limits · Project " + project + " · " + root);
            launch->setToolTip("<qt>" + (label + root).toHtmlEscaped() + "</qt>");
        }
    }

    void reviewVisibility()
    {
        if (!catalogAvailable || active || personal.isEmpty()) return;
        auto *dialog = new QDialog(this);
        dialog->setObjectName("projectTriage");
        dialog->setWindowTitle("Projects · Change visibility");
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->resize(860, 440);
        auto *box = new QVBoxLayout(dialog);
        box->addWidget(note("This device’s Projects list only. Includes roots outside the filter. Hidden and archived projects stay searchable. "
                            "Shells keep running, questions stay open and no files or settings are deleted."));
        auto *rows = new QTreeWidget;
        rows->setObjectName("projectTriageRows");
        rows->setAccessibleName("Choose saved roots with Space");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Project", "Visibility", "Saved root", "Project ID"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        const auto selected = selectedId();
        for (int i = 0; i < list->topLevelItemCount(); ++i) {
            auto *item = list->topLevelItem(i);
            const auto id = item->text(3);
            auto *row = new QTreeWidgetItem(rows, {visibleMessage(item->text(0)), item->data(0, Qt::UserRole + 2).toString(),
                                                  visibleMessage(item->text(1)), id});
            row->setData(0, Qt::UserRole, item->text(1));
            ProjectMark::copy(item, row);
            row->setCheckState(0, id == selected ? Qt::Checked : Qt::Unchecked);
            if (id == selected) rows->setCurrentItem(row);
        }
        auto *bar = new QHBoxLayout;
        auto *choice = new QComboBox;
        choice->setObjectName("projectTriageAction");
        choice->setAccessibleName("New visibility");
        choice->addItem("Hide", "hidden");
        choice->addItem("Archive", "archived");
        choice->addItem("Restore", "shown");
        auto *count = note({});
        auto *cancelEdit = button("", "Cancel");
        auto *apply = button("projectTriageApply", "Apply");
        bar->addWidget(choice);
        bar->addWidget(count, 1);
        bar->addWidget(cancelEdit);
        bar->addWidget(apply);
        box->addLayout(bar);
        auto *gesture = new ButtonActivation(dialog);
        gesture->setParent(dialog);
        const auto update = [rows, choice, count, apply, gesture] {
            gesture->cancel();
            int selected = 0, changes = 0;
            for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                auto *item = rows->topLevelItem(i);
                if (item->checkState(0) != Qt::Checked) continue;
                ++selected;
                changes += choice->currentData().toString() != item->text(1);
            }
            count->setText(QString("%1 selected · %2 changes").arg(selected).arg(changes));
            apply->setEnabled(changes > 0);
        };
        connect(choice, &QComboBox::currentIndexChanged, dialog, update);
        connect(rows, &QTreeWidget::itemChanged, dialog, update);
        connect(cancelEdit, &QPushButton::clicked, dialog, &QDialog::reject);
        gesture->bind(apply, [this, dialog, rows, choice] {
            QJsonArray changes;
            for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                auto *item = rows->topLevelItem(i);
                if (item->checkState(0) != Qt::Checked) continue;
                changes.append(QJsonObject{{"project", item->text(3)}, {"root", item->data(0, Qt::UserRole).toString()},
                                           {"visibility", choice->currentData().toString()}});
            }
            if (acceptLayer(dialog, this)) saveOrganization({{"changes", changes}}, false);
        });
        update();
        dialog->open();
        rows->setFocus();
    }

    void saveOrganization(const QJsonObject &batch, bool undo, ProjectBoard *review = nullptr)
    {
        if (active || !catalogAvailable || !writable || personal.isEmpty()) return;
        const auto revision = personal["revision"].toString("none");
        if (undo && undoRevision != revision) return;
        pending = true;
        setEnabled(false);
        const bool delivery = batch.contains("columns");
        const bool order = batch.contains("roots") && !delivery;
        const bool grouping = !order && !delivery && batch["changes"].toArray().first().toObject().contains("group");
        const auto command = delivery ? "project-board" : order ? "project-order" : grouping ? "project-group" : "project-visibility";
        personalState->setText(delivery ? "Saving board…" : order ? "Saving order…" : grouping ? "Saving groups…" : "Saving visibility…");
        run({command, revision}, [this, undo, order, grouping, delivery, review = QPointer<ProjectBoard>(review)](const Reply &reply) {
            pending = false;
            setEnabled(true);
            const auto result = QJsonDocument::fromJson(reply.output).object();
            const auto receipt = result["undo"].toObject();
            if (!reply.success || !receipt[delivery ? "columns" : order ? "roots" : "changes"].isArray() || !validId(result["revision"].toString())) {
                const auto why = result["refused"].toString();
                personalState->setText(why == "stale" ? "Projects changed · Not saved · Refresh to review" :
                    why == "busy" ? "Private records busy · Try again" : "Save not confirmed · Refresh before making changes");
                if (why != "busy") {
                    undoOrganization->setEnabled(false);
                    reorder->setEnabled(false);
                    board->setEnabled(false);
                    triage->setEnabled(false);
                }
                if (review) review->failed(personalState->text(), why == "busy");
                else announce(personalState, personalState->text());
                return;
            }
            if (review) review->accept();
            inverse = undo ? QJsonObject{} : receipt;
            undoRevision = result["revision"].toString();
            undoOrganization->setText(delivery ? "Undo board" : order ? "Undo order" : QString(grouping ? "Undo group · %1" : "Undo visibility · %1").arg(receipt["changes"].toArray().size()));
            refreshCatalog();
        }, QJsonDocument(batch).toJson(QJsonDocument::Compact));
    }

    void editProject()
    {
        const auto id = selectedId();
        if (!validId(id) || !catalogAvailable || personal.isEmpty() || active) return;
        const auto root = list->currentItem()->text(1);
        const auto revision = personal["revision"].toString("none");
        editor = new ProjectEditor(this, id, root, personal["v1"].toObject()[id].toObject(),
            [this, id, root, revision](QJsonObject details) {
                const QJsonDocument body(QJsonObject{{"root", root}, {"details", details}});
                run({"project-organize", id, revision}, [this, id](const Reply &reply) {
                    if (!editor) return;
                    const auto result = QJsonDocument::fromJson(reply.output).object();
                    if (!reply.success || result["project"] != id || !result["changed"].isBool())
                        return editor->refused(result["refused"].toString());
                    if (acceptLayer(editor, this)) refreshCatalog();
                }, body.toJson(QJsonDocument::Compact));
            });
    }

    bool present(const QJsonDocument &data, const QString &selection)
    {
        const auto report = data.object();
        const auto instance = report["instance"].toObject();
        if (!report["projects"].isArray() || instance["boot"] != guard[1] || instance["keeper"] != guard[2]) return false;
        personal = report["organization"].toObject();
        if (!personal["v1"].isObject() || (!personal["revision"].isNull() && !validId(personal["revision"].toString()))) personal = {};
        personalState->setText(personal.isEmpty() ? "Personal details unavailable · Refresh to check again" : QString());
        const auto labels = personal.value("v1").toObject();
        const auto states = personal.value("visibility").toObject();
        QHash<QString, QString> delivery;
        const auto columns = personal.value("columns").toArray();
        for (const auto &value : columns) {
            const auto column = value.toObject();
            for (const auto &id : column["projects"].toArray()) delivery.insert(id.toString(), column["name"].toString());
        }
        board->setEnabled(!personal.isEmpty() && !report["projects"].toArray().isEmpty());
        if (!personal.isEmpty() && personal.value("revision").toString() != undoRevision) inverse = {};
        catalogOrder = report["catalogOrder"].toArray();
        undoOrganization->setVisible(!inverse.isEmpty());
        undoOrganization->setEnabled(writable && !personal.isEmpty());
        reorder->setEnabled(writable && !personal.isEmpty() && catalogOrder.size() > 1);
        triage->setEnabled(writable && !personal.isEmpty() && !report["projects"].toArray().isEmpty());
        QSet<QString> ids;
        QTreeWidgetItem *selected = nullptr;
        bool descriptions = false, grouped = false;
        for (const auto &value : report["projects"].toArray()) {
            const auto entry = value.toObject();
            const auto id = entry["id"].toString(), root = entry["root"].toString();
            const auto name = entry["name"].toString(), state = entry["state"].toString();
            if (!validId(id) || ids.contains(id) || !validRoot(root, name)
                || (state != "available" && state != "missing" && state != "changed" && state != "unavailable"))
                return false;
            ids.insert(id);
            const auto details = labels[id].toObject();
            const auto alias = details["alias"].toString();
            const auto visibility = states[id].toString("shown");
            const QString prefix = visibility == "hidden" ? "Hidden · " : visibility == "archived" ? "Archived · " : "";
            const auto title = prefix + (details["pinned"].toBool() ? QStringLiteral("Pinned · ") : QString()) +
                               (alias.isEmpty() ? name : alias + " · " + name);
            auto *item = new QTreeWidgetItem(list, {title, root, state, id});
            item->setData(0, Qt::UserRole, id);
            item->setData(0, Qt::UserRole + 1, alias);
            item->setData(0, Qt::UserRole + 2, visibility);
            ProjectMark::apply(item, details["mark"].toObject());
            QStringList description;
            for (const auto &tag : details["tags"].toArray()) description << tag.toString();
            if (!details["goal"].toString().isEmpty()) description << details["goal"].toString();
            item->setText(8, description.join(" · "));
            descriptions |= !description.isEmpty();
            item->setText(9, details["group"].toString());
            if (!columns.isEmpty()) item->setText(10, delivery.value(id, "Unassigned"));
            grouped |= !item->text(9).isEmpty();
            if (id == selection)
                selected = item;
        }
        list->setColumnHidden(8, !descriptions);
        list->setColumnHidden(9, !grouped);
        list->setColumnHidden(10, columns.isEmpty());
        if (selected)
            list->setCurrentItem(selected);
        return true;
    }

    void refreshCatalog()
    {
        if (!originals->freeze()) return load(selectedId());
        confirmation->hide();
        activation.cancel();
        catalogAvailable = false;
        for (auto *button : {refresh, add, launch, capped, checkout, repair, organize, triage, reorder, board, undoOrganization}) button->setEnabled(false);
        launch->setAccessibleDescription({});
        launch->setToolTip({});
        status->setText("Refreshing projects and original panes · Showing the previous list…");
        const auto unavailable = [this] {
            refresh->setEnabled(true);
            add->setEnabled(writable);
            status->setText("Refresh unavailable. Previous pane list only. Refresh before opening a project or visiting a pane.");
        };
        run({"projects", "--personal"}, [this, unavailable](const Reply &reply) {
            if (!reply.success) return unavailable();
            const auto catalog = QJsonDocument::fromJson(reply.output);
            if (!catalog.object()["projects"].isArray()) return unavailable();
            originals->read([this, catalog, unavailable](const QJsonObject &data) {
                if (data.isEmpty()) return unavailable();
                const auto place = TreePlace::capture(list);
                const QSignalBlocker block(list);
                list->clear();
                if (!present(catalog, {})) {
                    list->clear();
                    return unavailable();
                }
                catalogAvailable = true;
                originals->populate(data, true);
                place.restore(list);
                refresh->setEnabled(true);
                add->setEnabled(writable);
            });
        });
    }

    void load(const QString &selection, const QString &receipt = {})
    {
        catalogAvailable = false;
        originals->reset();
        list->clear();
        repair->hide();
        launch->setEnabled(false);
        capped->setEnabled(false);
        checkout->setEnabled(false);
        add->setEnabled(writable);
        refresh->setEnabled(false);
        // Selection hints change again when the originals arrive.
        confirmation->setText(receipt);
        confirmation->setVisible(!receipt.isEmpty());
        status->setText("Checking local project roots…");
        organize->setEnabled(false);
        triage->setEnabled(false);
        undoOrganization->setEnabled(false);
        reorder->setEnabled(false);
        board->setEnabled(false);
        personalState->clear();
        run({"projects", "--personal"}, [this, selection](const Reply &reply) {
            refresh->setEnabled(true);
            if (!reply.success || !present(QJsonDocument::fromJson(reply.output), selection)) {
                list->clear();
                status->setText("Project catalog unavailable. Refresh to try again.\n" + reply.detail);
                originals->load({});
                return;
            }
            catalogAvailable = true;
            list->setEnabled(true);
            originals->load(selection);
            selectionChanged();
        });
    }

    void invalidateReview()
    {
        activation.cancel();
        if (pending || pages->currentWidget() != form || !pages->isEnabled())
            return;
        // Even returning to the same spelling requires a fresh directory observation.
        if (active)
            std::exchange(active, nullptr)->kill();
        reviewedPath.clear();
        reviewedRoot.clear();
        digest.clear();
        relocation = {};
        preview->clear();
        save->setEnabled(false);
        review->setEnabled(!path->text().isEmpty() && !path->text().contains(QChar::Null));
        discover->setEnabled(writable && repairId.isEmpty() && review->isEnabled());
        if (repairId.isEmpty()) {
            status->setText("Review the directory before saving.");
        } else {
            preview->setPlainText("Project: " + repairId + "\nSaved path: " + visibleMessage(oldRoot));
            status->setText("Enter the original directory’s new path, not a link or a copy.");
        }
    }

    void reviewPath()
    {
        invalidateReview();
        review->setEnabled(false);
        status->setText("Checking the directory…");
        const auto source = absoluteInput();
        if (!repairId.isEmpty()) {
            run({"project-repair", "review", repairId, source}, [this, source](const Reply &reply) {
                review->setEnabled(true);
                const auto data = QJsonDocument::fromJson(reply.output).object();
                const auto request = data["request"].toObject(), project = request["project"].toObject();
                const auto owner = request["instance"].toObject();
                const auto root = request["root"].toString(), token = data["review"].toString();
                static const QRegularExpression hash("\\Asha256:[0-9a-f]{64}\\.sha256:[0-9a-f]{64}\\z");
                const auto scope = repairScope(data["impact"].toObject(), owner, repairId);
                if (!reply.success || scope.isEmpty() || project["id"] != repairId || project["root"] != oldRoot || root == oldRoot
                    || !root.startsWith('/') || components(root) != components(source) || root != QDir::cleanPath(root)
                    || owner["boot"] != guard[1] || owner["keeper"] != guard[2] || !validId(request["operation"].toString())
                    || !validId(request["previous"].toString()) || !hash.match(token).hasMatch()) {
                    status->setText("Cannot verify this move. Check the original directory and refresh Projects.\n" + reply.detail);
                    return;
                }
                relocation = request;
                digest = token;
                preview->setPlainText("Project: " + repairId + "\nSaved path: " + visibleMessage(oldRoot)
                    + "\nNew path: " + visibleMessage(root) + "\n\nSame directory verified by device, inode and creation time."
                      "\nThis updates the catalog for all local windows. Future project shells use the new path."
                      "\nRunning jobs and files stay where they are. Old drafts and route matches are not redirected." + scope);
                status->setText("Review both paths and project tasks. Placements are rechecked before submitting the update.");
                save->setEnabled(true);
            });
            return;
        }
        run({"project-review", source}, [this, source](const Reply &reply) {
            review->setEnabled(true);
            presentReview(source, reply.success ? QJsonDocument::fromJson(reply.output).object() : QJsonObject(), reply.detail);
        });
    }

    void presentReview(const QString &source, const QJsonObject &data, const QString &detail)
    {
        const auto from = data["source"].toString(), root = data["root"].toString();
        const auto name = data["name"].toString(), token = data["review"].toString();
        const auto existing = data["existing"];
        static const QRegularExpression hash("\\A[0-9a-f]{64}\\z");
        if (!from.startsWith('/') || components(from) != components(source)
            || !validRoot(root, name) || !hash.match(token).hasMatch()
            || (!existing.isNull() && !validId(existing.toString()))) {
            status->setText("Review unavailable. Check that the directory exists and is accessible.\n" + detail);
            return;
        }
        preview->setPlainText("Source: " + from + "\nCanonical root: " + root + "\nName: " + name);
        if (!existing.isNull()) {
            status->setText("Already added · Project ID: " + existing.toString());
            return;
        }
        reviewedPath = source;
        reviewedRoot = root;
        digest = token;
        save->setEnabled(true);
        status->setText("Ready to save this project.");
    }

    void savedProject(QString id, const QString &operation = {})
    {
        QString message = repairId.isEmpty() ? "Project saved" : "Path updated";
        if (!operation.isEmpty()) message += " · Journal confirmed " + operation;
        pages->setEnabled(true);
        setAdding(false);
        // The receipt is historical. Only a fresh catalog may enable Open.
        load(id, message + " · Project ID: " + id);
    }

    void checkProjectReceipt(const QString &operation)
    {
        // Adoption and relocation are catalog-only decisions. Read once;
        // never ask the keeper to repeat or reconcile the write.
        cancel->setText("Close");
        status->setText("Reply lost. Checking the journal once…\nOperation: " + operation);
        run({"receipt", operation}, [this, operation](const Reply &reply) {
            if (!isVisible()) return;
            const auto entry = QJsonDocument::fromJson(reply.output).object();
            const auto owner = entry["instance"].toObject();
            const auto result = entry["outcome"].toObject();
            if (reply.success && owner["boot"] == guard[1] && owner["keeper"] == guard[2] && entry["operation"] == operation &&
                entry["state"] == "published" && result.size() == 1) {
                if (!repairId.isEmpty() && result["project_relocated"] == relocation)
                    return savedProject(repairId, operation);
                const auto saved = result["adopted"].toObject();
                const auto id = saved["id"].toString();
                if (repairId.isEmpty() && validId(id) && saved["root"] == reviewedRoot)
                    return savedProject(id, operation);
            }
            status->setText("Result unknown. Do not repeat the request. Read the journal in Operations or check separately:\n"
                            "gentrix receipt " + operation + " " + guard.join(' '));
        });
    }

    void adopt()
    {
        pending = true;
        pages->setEnabled(false);
        for (auto *action : {add, refresh, cancel, launch, save})
            action->setEnabled(false);
        const bool moving = !repairId.isEmpty();
        const auto operation = moving ? relocation["operation"].toString() : QUuid::createUuid().toString(QUuid::Id128);
        status->setText(moving ? "Updating the project path…" : "Saving the project…");
        record(operation, moving ? "Repair project path" : "Save project");
        const auto args = moving ? QStringList{"project-repair", "apply", digest} :
                                   QStringList{"project-add", reviewedPath, digest, "--operation", operation};
        run(args, [this, operation, moving](const Reply &reply) {
            pending = false;
            cancel->setEnabled(true);
            cancel->setFocus();
            if (reply.success) {
                if (moving) {
                    if (QJsonDocument::fromJson(reply.output).object() == relocation) return savedProject(repairId);
                } else {
                    auto id = QString::fromLatin1(reply.output);
                    if (id.endsWith('\n')) id.chop(1);
                    if (validId(id)) return savedProject(id);
                }
            }
            if (reply.refusal.isEmpty()) return checkProjectReceipt(operation);
            pages->setEnabled(true);
            invalidateReview();
            if (moving) status->setText("Path update refused. Check both paths and task placements, then review again.\n" + reply.detail);
            else status->setText(reply.refusal == "Conflict" ? "Project already added or in conflict. Refresh Projects."
                : "Save refused. Check the directory and review again.\n" + reply.detail);
        }, moving ? QJsonDocument(relocation).toJson(QJsonDocument::Compact) : QByteArray{});
    }

    void run(const QStringList &args, std::function<void(const Reply &)> receive, const QByteArray &input = {})
    {
        // The application owns cancelled readers so closing the dialog never waits on a child.
        auto *proc = new QProcess(QCoreApplication::instance());
        active = proc;
        output.clear();
        errors.clear();
        incomplete = false;
        proc->setWorkingDirectory(QDir::homePath());
        if (input.isEmpty()) proc->setStandardInputFile(QProcess::nullDevice());
        connect(this, &QObject::destroyed, proc, &QProcess::kill);
        const auto collect = [this, proc] {
            if (active != proc)
                return;
            const auto out = proc->readAllStandardOutput(), err = proc->readAllStandardError();
            if (output.size() + out.size() > 512 * 1024 || errors.size() + err.size() > 4096) {
                incomplete = true;
                proc->kill();
                return;
            }
            output += out;
            errors += err;
        };
        connect(proc, &QProcess::readyReadStandardOutput, this, collect);
        connect(proc, &QProcess::readyReadStandardError, this, collect);
        const auto finish = [this, proc, collect, receive = std::move(receive)](int code, QProcess::ExitStatus result) {
            if (active != proc)
                return;
            collect();
            active = nullptr;
            const bool complete = result == QProcess::NormalExit && !incomplete;
            const auto detail = QString::fromUtf8(errors).trimmed();
            static const QRegularExpression refused("\\Agentrix: (Stale|Conflict|Missing|Invalid|Exhausted|Denied|StorageBlocked|LaunchFailed|Unsupported)\\z");
            const auto reason = complete && code && output.isEmpty()
                ? refused.match(detail.section('\n', -1)).captured(1) : QString();
            receive({complete && !code, output, detail.left(512), reason});
        };
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::finished, this, finish);
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, proc, finish](QProcess::ProcessError error) {
            if (active != proc)
                return;
            incomplete = true;
            if (error == QProcess::FailedToStart)
                finish(-1, QProcess::CrashExit);
        });
        QTimer::singleShot(10000, proc, &QProcess::kill);
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", args + guard);
        if (!input.isEmpty()) {
            proc->write(input);
            proc->closeWriteChannel();
        }
    }

    const QString space;
    const bool writable, host;
    const ReviewLog record;
    const QStringList guard;
    QStackedWidget *pages = new QStackedWidget;
    QWidget *form = new QWidget;
    FilteredTree *list = new FilteredTree;
    ProjectOriginals *originals;
    QLineEdit *path = new QLineEdit;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *status = note({});
    QLabel *confirmation = note({});
    QPushButton *refresh = button("projectsRefresh", "Refresh");
    QPushButton *organize = button("projectOrganize", "Organize…");
    QPushButton *triage = button("projectTriageOpen", "Visibility…");
    QPushButton *reorder = button("projectReorder", "Order…");
    QPushButton *board = button("projectBoardOpen", "Work board…");
    QPushButton *undoOrganization = button("projectUndoOrganization", "Undo");
    QJsonArray catalogOrder;
    QJsonObject inverse;
    QString undoRevision;
    QLabel *personalState = note({});
    QJsonObject personal;
    QPointer<ProjectEditor> editor;
    QPushButton *add = button("projectAdd", "Add project");
    QPushButton *repair = button("projectRepair", "Repair path…");
    QPushButton *discover = button("projectDiscover", "Find checkouts…");
    QPushButton *importFile = button("projectImport", "Import workspace…");
    QPushButton *newFolder = button("projectNewFolder", "New folder…");
    QPushButton *cloneLocal = button("projectClone", "Clone locally…");
    QPushButton *previousFolders = button("projectFolders", "Previous folders…");
    QPushButton *previousCopies = button("projectCopies", "Previous copies…");
    QString lastWorkspace;
    QPushButton *review = button("projectReview", "Review");
    QPushButton *save = button("projectSave", "Save project");
    QPushButton *checkout = button("projectCheckout", "Inspect folder…");
    QPushButton *launch = button("projectOpen", "Open shell");
    QPushButton *capped = button("projectCapped", "Capped shell…");
    ButtonActivation activation{this};
    VisibleChoice catalogChoice{list, activation};
    QLabel *guide = choiceHint(list);
    QPushButton *cancel = button("projectsClose", "Close");
    QString reviewedPath, reviewedRoot, digest;
    QString repairId, oldRoot;
    QJsonObject relocation;
    QProcess *active = nullptr;
    QByteArray output, errors;
    bool incomplete = false;
    bool pending = false, catalogAvailable = false;
};

} // namespace

ProjectInspector::ProjectInspector(QHBoxLayout *body, QWidget *parent, std::function<void()> close,
                                   std::function<void()> showFiles, bool writable)
    : QWidget(parent), drafts(writable ? new FileDrafts : nullptr), body(body)
{
    setObjectName("changesPanel");
    setAccessibleName("Files and changes for the active pane’s saved project");
    auto *across = new QHBoxLayout(this);
    across->setContentsMargins(0, 0, 0, 0);
    across->setSpacing(4);
    divider = new RailWidth(this, Qt::LeftEdge, changesDefault);
    across->addWidget(divider);
    auto *column = new QVBoxLayout;
    across->addLayout(column, 1);
    auto *header = new QHBoxLayout;
    section = new QComboBox;
    section->setObjectName("changesSection");
    section->setAccessibleName("Changes to inspect");
    section->addItems({"Working", "Staged"});
    header->addWidget(section, 1);
    hiddenNames = new QCheckBox("Hidden");
    hiddenNames->setObjectName("filesHidden");
    hiddenNames->setAccessibleName("Show hidden file and directory names");
    hiddenNames->hide();
    header->addWidget(hiddenNames, 1);
    auto *reload = button("changesRefresh", "Refresh");
    auto *dismiss = button("changesClose", "Close");
    dismiss->setFocusPolicy(Qt::TabFocus);
    header->addWidget(reload);
    header->addWidget(dismiss);
    column->addLayout(header);
    auto *scope = new QHBoxLayout;
    pinRoot = new QCheckBox("Pin");
    pinRoot->setAccessibleName("Pin the current project for Files and Changes");
    pinRoot->setToolTip("Keep this project when moving between panes. Uncheck to follow the active pane.");
    pinRoot->setObjectName("inspectorPin");
    pinRoot->setEnabled(false);
    scope->addWidget(pinRoot, 0, Qt::AlignTop);
    context = note({});
    context->setObjectName("inspectorContext");
    context->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
    context->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    scope->addWidget(context, 1);
    if (drafts) {
        scope->addWidget(drafts, 0, Qt::AlignTop);
        drafts->created = [this](const QJsonObject &key) {
            destination = key;
            destination["created"] = true;
            const auto raw = QByteArray::fromBase64(key["path"].toString().toLatin1());
            destination["hidden"] = raw.startsWith('.') || raw.contains("/.");
            refresh();
            destination = {};
            browser->setFocus();
        };
    }
    kept = new KeptFiles;
    scope->addWidget(kept, 0, Qt::AlignTop);
    column->addLayout(scope);
    connect(pinRoot, &QCheckBox::toggled, this, [this](bool checked) {
        if (checked) {
            pinned = active;
            pinnedRoot = verifiedRoot;
        } else {
            pinned = {};
            pinnedRoot.clear();
        }
        bind(files);
    });
    scroll = new QScrollArea;
    scroll->setWidgetResizable(true);
    scroll->setObjectName("changesScroll");
    scroll->setFrameShape(QFrame::NoFrame);
    column->addWidget(scroll, 1);
    reveal = button("revealFile", "Reveal in Files");
    reveal->hide();
    column->addWidget(reveal);
    connect(reveal, &QPushButton::clicked, this, [this, showFiles = std::move(showFiles)] {
        const auto key = reveal->property("selection").toJsonObject();
        if (key.isEmpty() || files) return;
        destination = key;
        showFiles();
        destination = {};
    });
    setFocusProxy(section);
    auto *escape = new QShortcut(QKeySequence(Qt::Key_Escape), this, [this, dismiss] {
        // A child may already be modal while the window system still
        // assigns keyboard focus to the inspector. Never dismiss both.
        if (QApplication::activeModalWidget()) return;
        auto *query = scroll->findChild<QLineEdit *>("changeFilter");
        if (query && query->isVisible() && !query->text().isEmpty()) {
            query->clear();
            query->setFocus();
        } else dismiss->click();
    });
    escape->setAutoRepeat(false);
    escape->setContext(Qt::WidgetWithChildrenShortcut);
    connect(dismiss, &QPushButton::clicked, this, std::move(close));
    connect(section, &QComboBox::currentIndexChanged, this, &ProjectInspector::refresh);
    connect(hiddenNames, &QCheckBox::toggled, this, &ProjectInspector::refresh);
    connect(reload, &QPushButton::clicked, this, &ProjectInspector::refresh);
}

QSize ProjectInspector::minimumSizeHint() const
{
    return {RailWidth::inspectorMinimum, QWidget::minimumSizeHint().height()};
}

void ProjectInspector::place(bool sheet, const QRect &slot)
{
    // Never reparent the tree or the terminal. In sheet mode the terminal
    // keeps its entire slot, including when a side tab strip is visible.
    if (!sheet) {
        if (body->indexOf(this) < 0) {
            setAutoFillBackground(false);
            layout()->setContentsMargins(0, 0, 0, 0);
            divider->show();
            body->addWidget(this);
        }
        return;
    }
    if (!divider->isHidden()) {
        if (divider->hasFocus()) setFocus();
        divider->hide();
        body->removeWidget(this);
        setAutoFillBackground(true);
        layout()->setContentsMargins(8, 0, 8, 0);
        raise();
    }
    fitSheet(slot);
}

// Page geometry notifications run inside the body's layout pass, including
// when a drag is cancelled by the breakpoint. Never change membership here.
void ProjectInspector::fitSheet(const QRect &slot)
{
    if (!divider->isHidden()) return;
    const int width = qMin(maximumWidth(), qMin(slot.width(), qMax(320, slot.width() - 56)));
    const int x = isRightToLeft() ? slot.left() : slot.right() + 1 - width;
    setGeometry(x, slot.top(), width, slot.height());
}

void ProjectInspector::rememberView()
{
    if (review) std::exchange(review, nullptr)->remember();
    if (browser) std::exchange(browser, nullptr)->remember();
}

void ProjectInspector::leavePanel()
{
    // Save the committed preference, never a sheet's clamped geometry or
    // an intermediate drag value. Release the cache entry before insertion.
    if (auto *previous = std::exchange(panelState, nullptr)) {
        (files ? previous->filesWidth : previous->changesWidth) = divider->releaseWidth();
        previous->section = section->currentIndex();
    }
}

void ProjectInspector::clear()
{
    leavePanel();
    rememberView();
    active = {};
    owner = {};
    id.clear();
    verifiedRoot.clear();
    delete scroll->takeWidget();
}

void ProjectInspector::follow(const QJsonObject &instance, const QString &project, const QString &space, bool browse)
{
    const Target next{instance, project, space};
    if (active == next && files == browse && scroll->widget()) return;
    active = next;
    bind(browse);
}

void ProjectInspector::describe()
{
    const bool held = pinRoot->isChecked();
    const auto &target = held ? pinned : active;
    QString description = (held ? "Pinned · " : "Following · ") + QSysInfo::machineHostName() + " / " + visibleMessage(target.space);
    if (held) {
        description += "\n" + visibleMessage(pinnedRoot);
        if (active.owner != pinned.owner) description += "\nOriginal desk unavailable";
        else if (active.project != pinned.project) description += "\nActive pane has a different project binding";
    }
    context->setText(description);
    context->setAccessibleDescription(target.project);
    pinRoot->setEnabled(held || !verifiedRoot.isEmpty());
}

bool ProjectInspector::verified(const QString &root)
{
    if (root.isEmpty() || (pinRoot->isChecked() && root != pinnedRoot)) return false;
    verifiedRoot = root;
    pinRoot->setEnabled(true);
    return true;
}

static QString projectScope(const QJsonObject &instance, const QString &project)
{
    return instance["boot"].toString() + ':' + instance["keeper"].toString() + ':' + project;
}

void ProjectInspector::bind(bool browse)
{
    const auto &target = pinRoot->isChecked() ? pinned : active;
    // The old pin may stay visible after a reconnect, but a new local
    // instance cannot service it, even if its project IDs happen to match.
    const auto instance = target.owner == active.owner ? target.owner : QJsonObject{};
    const auto &project = target.project;
    describe();
    if (owner == instance && id == project && files == browse && scroll->widget()) return;
    leavePanel();
    const auto scope = projectScope(instance, project);
    panelState = panels.object(scope);
    if (!panelState) panels.insert(scope, panelState = new PanelState);
    divider->setPanelWidth(browse ? panelState->filesWidth : panelState->changesWidth,
                           browse ? filesDefault : changesDefault);
    {
        // Installing the section must not dispatch a read against the old root.
        const QSignalBlocker block(section);
        section->setCurrentIndex(panelState->section);
    }
    if (files != browse) {
        files = browse;
        divider->setAccessibleName(files ? "Files panel width" : "Changes panel width");
        section->setVisible(!files);
        hiddenNames->setVisible(files);
        setFocusProxy(files ? static_cast<QWidget *>(hiddenNames) : section);
    }
    if (owner != instance || id != project) {
        destination = {};
        const auto *position = trees.object(scope);
        const QSignalBlocker block(hiddenNames);
        hiddenNames->setChecked(position && position->hidden);
    }
    owner = instance;
    id = project;
    refresh();
}

void ProjectInspector::refresh()
{
    rememberView();
    // Replacing the focused tree lets Qt advance to the next control in
    // creation order, potentially outside the inspector. Keep the same visit
    // on a stable header control; never pull focus back from the desk.
    auto *focus = window()->focusWidget();
    if (focus && (scroll->isAncestorOf(focus) || focus == reveal))
        setFocus();
    reveal->hide();
    reveal->setProperty("selection", QVariant());
    verifiedRoot.clear();
    describe();
    const QStringList guard{"--instance", owner.value("boot").toString(), owner.value("keeper").toString()};
    if (files && !id.isEmpty() && !owner.isEmpty()) {
        if (destination.value("hidden").toBool()) {
            const QSignalBlocker block(hiddenNames);
            hiddenNames->setChecked(true);
        }
        const auto scope = projectScope(owner, id);
        auto *position = trees.object(scope);
        if (!position) trees.insert(scope, position = new FilePosition);
        if (position->hidden != hiddenNames->isChecked()) {
            auto openers = std::move(position->openers);
            *position = {};
            position->openers = std::move(openers);
            position->hidden = hiddenNames->isChecked();
        }
        browser = new ProjectFiles(id, guard, *position, [this](const QString &root) { return verified(root); }, destination, kept, drafts);
        scroll->setWidget(browser);
        return;
    }
    // Each request belongs to one replaceable view. Changing project, desk
    // instance or section destroys its fetch receivers before showing rows.
    auto *page = new QWidget;
    auto *box = new QVBoxLayout(page);
    box->setContentsMargins(0, 0, 0, 0);
    auto *state = note("Checking the selected project’s checkout…");
    state->setObjectName("changesSource");
    state->setAlignment(Qt::AlignLeft | Qt::AlignTop);
    auto policy = state->sizePolicy();
    policy.setHorizontalPolicy(QSizePolicy::Ignored);
    state->setSizePolicy(policy);
    box->addWidget(state);
    scroll->setWidget(page);
    if (owner.isEmpty()) {
        state->setText("Project binding unavailable. Reconnect this desk before browsing its project.");
        return;
    }
    if (id.isEmpty()) {
        state->setText("No saved project on this pane. Open a project shell from Projects. The shell’s current directory is not used.");
        return;
    }
    fetch(page, QStringList{"checkout", id} + guard, [this, page, box, state, guard, project = id, working = section->currentIndex() == 0](const QJsonObject &data) {
        const auto record = data["project"].toObject();
        const auto root = record["root"].toString();
        if (record["id"] != project || !verified(root)) {
            state->setText("The saved project or checkout could not be verified. Check Projects and refresh. No other root was used.");
            return;
        }
        if (data["checkout"].isNull()) {
            state->setText("Folder only · " + visibleMessage(root) + "\nNo Git checkout at this root. Parents were not searched.");
            return;
        }
        const auto checkout = data["checkout"].toObject();
        const auto pin = data["pin"].toString();
        if (pin.isEmpty() || (checkout["branch"].toString().isEmpty() && checkout["commit"].toString().isEmpty())) {
            state->setText("Checkout identity unavailable. Refresh to try again.");
            return;
        }
        state->setText("Checkout · " + visibleMessage(checkout["branch"].toString("Detached HEAD")));
        const auto scope = projectScope(owner, project) + (working ? ":working" : ":staged");
        auto *position = positions.object(scope);
        if (!position) positions.insert(scope, position = new ChangePosition);
        review = new ChangeSearch(position);
        auto *listing = ProjectsDialog::listing(page, guard, project, root, pin, checkout["commit"], working, review);
        // The tree and text view already scroll. Their preferred desktop
        // heights must not force the panel's controls out of its viewport.
        for (auto *view : listing->findChildren<QAbstractScrollArea *>(Qt::FindDirectChildrenOnly)) {
            view->setMinimumHeight(4 * view->fontMetrics().lineSpacing() + 12);
            view->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Ignored);
        }
        box->addWidget(listing, 1);
        auto *tree = review->rows;
        connect(tree, &QTreeWidget::itemSelectionChanged, listing, [this, tree] {
            const auto *item = tree->currentItem();
            auto key = item && item->isSelected() ? item->data(0, Qt::UserRole + 2).toJsonObject() : QJsonObject{};
            const auto path = QByteArray::fromBase64(key.value("path").toString().toLatin1());
            const bool hidden = path.startsWith('.') || path.contains("/.");
            if (hidden) key.insert("hidden", true);
            reveal->setProperty("selection", key);
            reveal->setText(hidden ? "Show hidden and reveal in Files" : "Reveal in Files");
            reveal->setToolTip(key.contains("version") ? "Locate this exact file revision without reading its text."
                : "Find the current path. Its contents may differ from the staged version.");
            reveal->setEnabled(!key.isEmpty());
            reveal->show();
        });
    });
}

void openProjects(QWidget *parent, const QString &space, const QString &spaceName, const QJsonObject &layout,
                  ProjectVisit visit, ProjectAccess access, ReviewLog record, StartTab openShell)
{
    new ProjectsDialog(parent, space, spaceName, layout, std::move(visit), access, std::move(record), std::move(openShell));
}
