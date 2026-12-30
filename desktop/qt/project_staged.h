#pragma once

#include "fetch.h"
#include "visible_message.h"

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
        connect(rows, &QTreeWidget::currentItemChanged, details, [details](QTreeWidgetItem *item) {
            if (!item) {
                details->clear();
                return;
            }
            const auto row = item->data(0, Qt::UserRole).toJsonObject();
            QString text = "Path: " + item->text(1);
            if (!item->text(2).isEmpty())
                text += "\nPrevious path: " + item->text(2);
            if (row["stages"].isArray()) {
                const auto stages = row["stages"].toArray();
                text += "\n\nUnmerged · no resolved index entry\nStage 1 · base: " + object(stages.at(0)) +
                        "\nStage 2 · ours: " + object(stages.at(1)) + "\nStage 3 · theirs: " + object(stages.at(2));
            } else {
                text += "\n\nBase: " + object(row["base"]) + "\nStaged: " + object(row["staged"]);
            }
            details->setPlainText(text);
        });
        auto *notice = new QLabel("Index only. Unstaged edits, untracked files and changes inside submodules are not checked. "
                                  "Only exact renames are paired. Paths use escapes for controls and unsupported bytes.");
        notice->setWordWrap(true);
        box->addWidget(notice);
        auto *close = new QPushButton("Close");
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        box->addWidget(close, 0, Qt::AlignRight);
        open();
        fetch(this, QStringList{"staged", id, pin} + guard, [status, origin, rows, id, pin, base](const QJsonObject &data) {
            if (data["pin"] != pin || data["project"] != id || data["base"] != base || !data["changes"].isArray()) {
                const auto issue = data["refused"].toString();
                status->setText(issue == "busy" ? "Git index locked. Wait for the writer to finish, then reopen."
                    : issue == "stale" ? "The checkout or index changed. Inspect the checkout again."
                    : issue == "exhausted" ? "Index or change list exceeds the read limit. No partial results shown."
                    : "Cannot verify this index. Check the original repository and reopen the checkout.");
                return;
            }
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
