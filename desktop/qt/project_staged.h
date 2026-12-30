#pragma once

#include "fetch.h"
#include "project_diff.h"
#include "visible_message.h"

#include <QComboBox>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>

class ProjectStaged final : public QDialog {
public:
    ProjectStaged(QWidget *parent, const QStringList &guard, const QString &id, const QString &root,
                  const QString &pin, const QJsonValue &base) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("projectStaged");
        setWindowTitle("Projects · Staged changes and conflicts");
        resize(940, 600);
        auto *box = new QVBoxLayout(this);
        auto *origin = new QLabel("Root: " + visibleMessage(root) + "\nBase: " + base.toString("Unborn branch · empty tree"));
        auto *status = new QLabel("Checking the checkout and reading its index…");
        status->setObjectName("stagedStatus");
        for (auto *label : {origin, status}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        auto *rows = new QTreeWidget;
        rows->setObjectName("stagedRows");
        rows->setAccessibleName("Staged changes and unresolved paths. Select a path to inspect modes, objects and conflict stages.");
        rows->setHeaderLabels({"Change", "Path", "Previous path"});
        rows->setRootIsDecorated(false);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        auto *details = new QPlainTextEdit;
        details->setObjectName("stagedDetails");
        details->setAccessibleName("Selected path and Git objects, read only");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        box->addWidget(details, 1);
        auto *side = new QComboBox;
        side->setObjectName("stagedSide");
        side->setAccessibleName("Index version to read privately");
        side->setEnabled(false);
        auto *read = new QPushButton("Read private text…");
        read->setObjectName("stagedRead");
        read->setAutoDefault(false);
        read->setEnabled(false);
        auto *pair = new QComboBox;
        pair->setObjectName("stagedPair");
        pair->setAccessibleName("Versions for private comparison, first to second");
        pair->setEnabled(false);
        auto *compare = new QPushButton("Compare privately…");
        compare->setObjectName("stagedCompare");
        compare->setAutoDefault(false);
        compare->setEnabled(false);
        connect(rows, &QTreeWidget::itemSelectionChanged, details, [rows, side, read, pair, compare, details] {
            pair->clear();
            pair->setEnabled(false);
            compare->setEnabled(false);
            side->clear();
            side->setEnabled(false);
            read->setEnabled(false);
            auto *item = rows->currentItem();
            if (item && !item->isSelected()) item = nullptr;
            if (!item) {
                details->clear();
                return;
            }
            const auto row = item->data(0, Qt::UserRole).toJsonObject();
            QString text = "Path: " + item->text(1);
            const auto add = [side](const QString &label, const QString &which, const QJsonValue &value) {
                const auto object = value.toObject();
                if (!object.isEmpty() && object["mode"] != "160000")
                    side->addItem(label, QJsonObject{{"side", which}, {"oid", object["oid"]}, {"mode", object["mode"]}});
            };
            const auto versions = [pair](const QString &comparison, const QString &left, const QString &right,
                                          const QJsonValue &before, const QJsonValue &after) {
                if ((before.isNull() && after.isNull()) || before.toObject()["mode"] == "160000" || after.toObject()["mode"] == "160000")
                    return;
                pair->addItem(left + " → " + right, QJsonObject{{"comparison", comparison}, {"before", before}, {"after", after},
                                                              {"left", left}, {"right", right}});
            };
            if (!item->text(2).isEmpty())
                text += "\nPrevious path: " + item->text(2);
            if (row["stages"].isArray()) {
                const auto stages = row["stages"].toArray();
                add("Stage 1 · base", "stage1", stages.at(0));
                add("Stage 2 · ours", "stage2", stages.at(1));
                add("Stage 3 · theirs", "stage3", stages.at(2));
                versions("ours_theirs", "Ours", "Theirs", stages.at(1), stages.at(2));
                versions("base_ours", "Base", "Ours", stages.at(0), stages.at(1));
                versions("base_theirs", "Base", "Theirs", stages.at(0), stages.at(2));
                text += "\n\nUnmerged · no resolved index entry\nStage 1 · base: " + object(stages.at(0)) +
                        "\nStage 2 · ours: " + object(stages.at(1)) + "\nStage 3 · theirs: " + object(stages.at(2));
            } else {
                text += "\n\nBase: " + object(row["base"]) + "\nStaged: " + object(row["staged"]);
                add("Staged", "staged", row["staged"]);
                add("Base", "base", row["base"]);
                versions("base_staged", "Base", "Staged", row["base"], row["staged"]);
            }
            pair->setEnabled(pair->count() > 0);
            compare->setEnabled(pair->isEnabled());
            side->setEnabled(side->count() > 0);
            read->setEnabled(side->isEnabled());
            if (!side->isEnabled())
                text += "\n\nNo readable blob on this path. Submodule commits are not opened.";
            details->setPlainText(text);
        });
        auto *notice = new QLabel("Index only. Unstaged edits, untracked files and changes inside submodules are not checked. "
                                  "Only exact renames are paired. Paths use escapes for controls and unsupported bytes.");
        notice->setWordWrap(true);
        box->addWidget(notice);
        auto *close = new QPushButton("Close");
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        auto *bar = new QHBoxLayout;
        bar->addWidget(side);
        bar->addWidget(read);
        bar->addSpacing(12);
        bar->addWidget(pair);
        bar->addWidget(compare);
        bar->addStretch();
        bar->addWidget(close);
        box->addLayout(bar);
        connect(compare, &QPushButton::clicked, this, [this, rows, pair, id, pin, guard, root] {
            const auto *item = rows->currentItem();
            if (!item || !item->isSelected() || pair->currentIndex() < 0)
                return;
            const auto row = item->data(0, Qt::UserRole).toJsonObject();
            const auto versions = pair->currentData().toJsonObject();
            const QJsonObject selection{{"index", index}, {"path", row["path"].toObject()["bytes"]},
                                        {"comparison", versions["comparison"]}};
            const auto names = item->text(2).isEmpty() ? item->text(1) : item->text(2) + " → " + item->text(1);
            new ProjectDiff(this, guard, id, pin, visibleMessage(root) + "\nPath: " + names, selection, versions);
        });
        connect(read, &QPushButton::clicked, this, [this, rows, side, id, pin, guard, root] {
            const auto *item = rows->currentItem();
            if (!item || !item->isSelected() || side->currentIndex() < 0)
                return;
            const auto row = item->data(0, Qt::UserRole).toJsonObject();
            const auto choice = side->currentData().toJsonObject();
            const auto path = choice["side"] == "base" && !item->text(2).isEmpty() ? item->text(2) : item->text(1);
            const QJsonObject selection{{"index", index}, {"path", row["path"].toObject()["bytes"]},
                                        {"side", choice["side"]}, {"oid", choice["oid"]}};
            preview(guard, id, pin, visibleMessage(root) + "\n" + side->currentText() + ": " + path,
                    selection, choice["mode"].toString());
        });
        open();
        fetch(this, QStringList{"staged", id, pin} + guard, [this, status, origin, rows, id, pin, base](const QJsonObject &data) {
            if (data["pin"] != pin || data["project"] != id || data["base"] != base || !data["changes"].isArray()) {
                const auto issue = data["refused"].toString();
                status->setText(issue == "busy" ? "Git index locked. Wait for the writer to finish, then reopen."
                    : issue == "stale" ? "The checkout or index changed. Inspect the checkout again."
                    : issue == "exhausted" ? "Index or change list exceeds the read limit. No partial results shown."
                    : "Cannot verify this index. Check the original repository and reopen the checkout.");
                return;
            }
            index = data["index"].toString();
            origin->setText(origin->text() + "\nIndex: " + data["index"].toString("Not created yet"));
            int conflicts = 0;
            const auto changes = data["changes"].toArray();
            for (const auto &value : changes) {
                const auto row = value.toObject();
                const auto path = [](const QJsonValue &name) { return visibleMessage(name.toObject()["display"].toString()); };
                const auto action = row["status"].toString().replace('_', ' ');
                auto *item = new QTreeWidgetItem(rows, {action, path(row["path"]), path(row["from"])});
                item->setData(0, Qt::UserRole, row);
                if (row["stages"].isArray())
                    ++conflicts;
            }
            status->setText(changes.isEmpty() ? "No staged changes or conflicts observed."
                : QString("Staged changes: %1 · Unmerged paths: %2").arg(changes.size() - conflicts).arg(conflicts));
            if (!changes.isEmpty()) {
                rows->setCurrentItem(rows->topLevelItem(0));
                rows->setFocus();
            }
        });
    }

private:
    QString index;

    void preview(const QStringList &guard, const QString &id, const QString &pin, const QString &source,
                 const QJsonObject &selection, const QString &mode)
    {
        auto *dialog = new QDialog(this);
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setObjectName("stagedPreview");
        dialog->setWindowTitle("Projects · Private Git object");
        dialog->resize(820, 535);
        auto *box = new QVBoxLayout(dialog);
        auto *origin = new QLabel(source + "\nObject: " + selection["oid"].toString());
        auto *state = new QLabel("Checking the selected object and index…");
        state->setObjectName("stagedPreviewState");
        for (auto *label : {origin, state}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        auto *body = new QPlainTextEdit;
        body->setAccessibleName("Private Git object, plain text only");
        body->setObjectName("stagedText");
        body->setReadOnly(true);
        body->setTabChangesFocus(true);
        box->addWidget(body, 1);
        auto *note = new QLabel("Read-only Git snapshot, not the working file. Controls and direction marks are shown as code points. Links are not followed.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *close = new QPushButton("Close");
        connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
        box->addWidget(close, 0, Qt::AlignRight);
        dialog->open();
        fetch(dialog, QStringList{"staged-read", id, pin} + guard, [id, pin, selection, mode, state, body](const QJsonObject &data) {
            if (data["project"] != id || data["pin"] != pin || data["selection"] != selection || data["mode"] != mode || !data["size"].isString()) {
                state->setText(data["refused"] == "stale" ? "The checkout or index changed. Reopen the comparison and select the intended version."
                    : "Cannot verify the selected object. Check the index and reopen the comparison.");
                return;
            }
            const auto size = data["size"].toString() + " bytes · ";
            if (data["kind"] == "binary")
                state->setText(size + "Binary or not UTF-8. No preview.");
            else if (data["kind"] == "too_large")
                state->setText(size + "Over the 64 KiB limit. No partial preview.");
            else if (data["kind"] == "text" && data["content"].isString()) {
                state->setText(size + (mode == "120000" ? "Symbolic link target text only" : "Stored UTF-8 text"));
                body->setPlainText(visibleMessage(data["content"].toString()));
                body->setFocus();
            } else {
                state->setText("Could not verify the selected text.");
            }
        }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
    }

    static QString object(const QJsonValue &value)
    {
        if (value.isNull()) return "Absent";
        const auto entry = value.toObject();
        const auto mode = entry["mode"].toString();
        const auto kind = mode == "160000" ? "Submodule" : mode == "120000" ? "Symbolic link"
            : mode == "100755" ? "Executable" : "File";
        return QString(kind) + " · " + mode + " · " + entry["oid"].toString();
    }
};
