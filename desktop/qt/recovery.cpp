#include "colors.h"
#include "fetch.h"
#include "recovery.h"

#include <QApplication>
#include <QClipboard>
#include <QDateTime>
#include <QDialog>
#include <QHash>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <utility>

QString savedThrough(const QJsonObject &checkpoint)
{
    bool ok = false;
    const auto ms = checkpoint["savedUnixMs"].toString().toLongLong(&ok);
    const auto date = QDateTime::fromMSecsSinceEpoch(ms).toUTC().toString(Qt::ISODateWithMs);
    return (ok && !date.isEmpty() ? "Saved through " + date : QString("Save time unavailable"))
        + (checkpoint["fallback"].toBool() ? " · Fallback: newer generation incomplete" : "");
}

namespace {

class FocusReview final : public QDialog {
public:
    FocusReview(QWidget *parent, const Ticket &candidate) : QDialog(parent), candidate(candidate)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("focusReview");
        setWindowTitle("Recovery focus · This device");
        resize(640, 365);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QLabel("Remember one pane for the next desktop start. A matching live pane opens without "
                                 "requesting input. After a keeper change, only its saved row can be selected in "
                                 "Interrupted layout. Nothing is restarted, unparked or typed.");
        scope->setWordWrap(true);
        box->addWidget(scope);
        auto *privateData = new QLabel("Stores identifiers only in private desktop state. No text, commands, grants or paths. "
                                       "Forgetting this choice does not remove the pane or change the checkpoint.");
        privateData->setWordWrap(true);
        box->addWidget(privateData);
        for (auto *label : {saved, proposed, status}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        box->addStretch();
        saved->setObjectName("savedFocus");
        status->setObjectName("focusStatus");
        proposed->setVisible(!candidate.task.isEmpty());
        proposed->setText("Proposed: task:" + candidate.task + "\nPane: " + candidate.pane());
        auto *actions = new QHBoxLayout;
        forget->setObjectName("forgetFocus");
        save->setObjectName("saveFocus");
        save->setVisible(!candidate.task.isEmpty());
        for (auto *button : {forget, save}) {
            button->setEnabled(false);
            button->setAutoDefault(false);
            actions->addWidget(button);
        }
        actions->addStretch();
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(save, &QPushButton::clicked, this, [this] {
            submit({"save", revision, "task:" + this->candidate.task, "--target",
                    QString::fromUtf8(QJsonDocument(this->candidate.target).toJson(QJsonDocument::Compact))});
        });
        connect(forget, &QPushButton::clicked, this, [this] { submit({"forget", revision}); });
        open();
        close->setFocus();
        submit({});
    }
private:
    void submit(QStringList args)
    {
        const auto action = args.value(0);
        forget->setEnabled(false);
        save->setEnabled(false);
        status->setText(action.isEmpty() ? "Reading private focus…" : "Updating private focus…");
        args.prepend("recovery-focus");
        fetch(this, args, [this, action](const QJsonObject &data) {
            const auto value = data["focus"];
            const auto mark = value.toObject(), target = mark["target"].toObject();
            const auto task = mark["task"].toString();
            revision = mark["revision"].toString("none");
            if ((!value.isNull() && (revision == "none" || task.isEmpty() || !target["pane"].isString())) ||
                (action == "save" && (task != candidate.task || target != candidate.target)) ||
                (action == "forget" && !value.isNull())) {
                saved->clear();
                status->setText(action.isEmpty() ? "Private focus unavailable. No changes made." :
                                "Change not confirmed. The task, choice or storage may have changed. Reopen to inspect before retrying.");
                return;
            }
            saved->setText(value.isNull() ? "No pane remembered" : "Remembered: task:" + task + "\nPane: " + target["pane"].toString());
            if (!action.isEmpty()) {
                status->setText(value.isNull() ? "Recovery focus forgotten." : "Recovery focus saved.");
                return;
            }
            status->clear();
            forget->setEnabled(!value.isNull());
            save->setEnabled(!candidate.task.isEmpty() && target != candidate.target);
            if (!value.isNull())
                save->setText("Replace saved focus");
        });
    }

    const Ticket candidate;
    QString revision;
    QLabel *saved = new QLabel, *proposed = new QLabel, *status = new QLabel;
    QPushButton *forget = new QPushButton("Forget focus"), *save = new QPushButton("Save focus");
};

// These rows have no live Page, terminal view, client or operation channel.
struct Evidence final : QTreeWidgetItem {
    using QTreeWidgetItem::QTreeWidgetItem;
    QJsonObject tab;
    QString pane, task, detail, boundary;
    QJsonObject target;

    void identify(const QJsonObject &target, const QJsonObject &binding)
    {
        this->target = target;
        pane = target["pane"].toString();
        task = binding["task"].toString();
        detail += "\nPane: " + pane + " · Occupant " + target["occupant"].toString()
            + "\nRun: " + target["run"].toString() + "\nAttempt: " + target["attempt"].toString()
            + (task.isEmpty() ? "\nTask: not recorded" : "\ntask:" + task);
        if (binding.contains("project"))
            detail += "\nProject reference: " + binding["project"].toString();
    }
};

// Bind a separate, cancel-first proposal to the selected evidence. No
// executable, path or argument comes from an interrupted terminal screen.
class NewShell final : public QDialog {
public:
    NewShell(QDialog *parent, const Evidence &item, const QString &serial, const RecoveryLaunch &launch)
        : QDialog(parent), launch(launch)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("freshShellReview");
        setWindowTitle("Review independent shell · Local");
        resize(690, 480);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QLabel("A new job in the live Home space · Not a resume or a rerun. The next saved layout "
                                 "will describe the new desk. The interrupted snapshot remains visible in this window only.");
        scope->setWordWrap(true);
        box->addWidget(scope);
        details->setObjectName("freshShellDetails");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setPlainText("Checking the original checkpoint, directory, startup policy and new keeper…");
        box->addWidget(details);
        auto *risk = new QLabel("The shell may run its own startup files and change real files. No command, draft, "
                                "permission or external approval is restored. Check earlier results before repeating work.");
        risk->setWordWrap(true);
        box->addWidget(risk);
        auto *actions = new QHBoxLayout;
        actions->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setDefault(true);
        actions->addWidget(cancel);
        confirm->setObjectName("confirmFreshShell");
        confirm->setAutoDefault(false);
        confirm->setEnabled(false);
        actions->addWidget(confirm);
        box->addLayout(actions);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(confirm, &QPushButton::clicked, this, [this, parent] {
            confirm->setEnabled(false);
            accept();
            parent->accept();
            this->launch.start(command);
        });
        open();
        cancel->setFocus();
        const auto instance = launch.instance;
        const QStringList from{"task:" + item.task, serial};
        const QStringList guard{"--target", QString::fromUtf8(QJsonDocument(item.target).toJson(QJsonDocument::Compact)),
                                "--instance", instance["boot"].toString(), instance["keeper"].toString()};
        fetch(this, QStringList{"recovery-review"} + from + guard,
              [this, instance, from, guard, target = item.target, task = item.task, serial](const QJsonObject &plan) {
            if (plan["instance"] != instance || plan["target"] != target || plan["task"] != task || plan["serial"] != serial) {
                details->setPlainText("Proposal unavailable. The interrupted evidence, live desk or storage changed, "
                                      "or admission could not be verified. No launch requested.");
                return;
            }
            const auto folder = plan["cwd"].toString();
            QString facts = "Source: task:" + task + " · Generation " + serial +
                (plan["fallback"].toBool() ? " (fallback)" : "") + "\n";
            if (plan["project"].isString())
                facts += "Adopted project: " + plan["project"].toString() + "\nRoot identity: " + plan["rootState"].toString() + "\n";
            else
                facts += "Original folder not recorded. This proposes your current Home folder, not the old working directory.\n";
            if (!folder.isEmpty())
                facts += "Folder: " + folder + "\n";
            const auto op = plan["operation"].toString(), token = plan["review"].toString();
            if (plan.contains("blocked") || op.size() != 32 || token.size() != 64 || plan["environment"] != "Host" ||
                plan["startup"] != "Plain shell" || !plan["program"].isString() || folder.isEmpty() ||
                !plan["args"].isArray() || !plan["args"].toArray().isEmpty()) {
                details->setPlainText(facts + "\n" + plan["blocked"].toString("Cannot verify this proposal") + ". Nothing started.");
                return;
            }
            facts += "\nNew shell · Local · " + QSysInfo::machineHostName() + "\nHost / Plain shell · Home space " + plan["space"].toString()
                + "\nProgram: " + plan["program"].toString() + "\nArguments: none"
                  "\nEnvironment: inherited from the current keeper, not the interrupted job. New task ID, TERM=xterm-256color, "
                  "COLORTERM=truecolor; LINES and COLUMNS removed.\nKeeper: " + instance["keeper"].toString() + "\nOperation: " + op;
            details->setPlainText(facts);
            command = QStringList{"recovery-shell"} + from + QStringList{op, token} + guard;
            confirm->setEnabled(true);
        });
    }
private:
    RecoveryLaunch launch;
    QStringList command;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *confirm = new QPushButton("Start independent shell");
};

class Recovery final : public QDialog {
public:
    Recovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map, RecoveryLaunch launch)
        : QDialog(parent), map(std::move(map))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("recoveryDialog");
        setWindowTitle("Interrupted layout · Local · Read only");
        resize(890, 590);
        deskStyle(this, R"(
            QTreeWidget { background: palette(base); border: 1px solid palette(mid); padding: 5px; }
            QTreeWidget:focus { border-color: palette(bright-text); }
            QTreeWidget::item { padding: 5px; }
            QTreeWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }
            QLabel#recoveryTime { color: palette(link-visited); font-weight: 600; }
            QLabel#recoveryFacts { color: palette(light); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *time = new QLabel(savedThrough(checkpoint) + " · Generation " + checkpoint["serial"].toString());
        time->setObjectName("recoveryTime");
        time->setWordWrap(true);
        box->addWidget(time);
        auto *boundary = new QLabel("Different keeper · No jobs restarted. Only removed panes have recorded exit results. "
                                    "Check external actions with their issuer before repeating them.");
        boundary->setWordWrap(true);
        box->addWidget(boundary);
        auto *body = new QHBoxLayout;
        rows->setObjectName("recoveryTree");
        rows->setAccessibleName("Saved spaces, tabs, panes and removal records");
        rows->setHeaderHidden(true);
        rows->setUniformRowHeights(true);
        body->addWidget(rows, 2);
        auto *card = new QVBoxLayout;
        diagram->setObjectName("recoveryMap");
        diagram->setAlignment(Qt::AlignCenter);
        diagram->setMinimumHeight(112);
        diagram->setAccessibleName("Saved split structure, not window sizes");
        card->addWidget(diagram);
        preview->setObjectName("recoveryDetails");
        preview->setAccessibleName("Saved identity and placement");
        preview->setReadOnly(true);
        card->addWidget(preview, 1);
        body->addLayout(card, 3);
        box->addLayout(body, 1);
        const auto layout = checkpoint["layout"].toObject();
        const auto instance = layout["instance"].toObject();
        auto *facts = new QLabel("Original keeper: " + instance["keeper"].toString() + " · Boot: " + instance["boot"].toString()
            + "\nScreen, history and drafts: not recorded. Files, backups, conversations and external receipts: unverified.");
        facts->setObjectName("recoveryFacts");
        facts->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        facts->setWordWrap(true);
        box->addWidget(facts);
        auto *actions = new QHBoxLayout;
        actions->addWidget(new QLabel("Read only · No input or size control"));
        actions->addStretch();
        copy->setObjectName("copySavedTask");
        copy->setAutoDefault(false);
        actions->addWidget(copy);
        fresh->setObjectName("reviewFreshShell");
        fresh->setAutoDefault(false);
        fresh->setEnabled(false);
        fresh->setVisible(bool(launch.start));
        actions->addWidget(fresh);
        if (launch.start) {
            connect(fresh, &QPushButton::clicked, this, [this, serial = checkpoint["serial"].toString(), launch = std::move(launch)] {
                const auto *item = static_cast<Evidence *>(rows->currentItem());
                if (item && !item->task.isEmpty() && !item->tab.isEmpty() && !item->tab.contains("end"))
                    new NewShell(this, *item, serial, launch);
            });
        }
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(copy, &QPushButton::clicked, this, [this] {
            const auto *item = static_cast<Evidence *>(rows->currentItem());
            if (item && !item->task.isEmpty())
                QApplication::clipboard()->setText("task:" + item->task);
        });
        populate(layout);
        connect(rows, &QTreeWidget::currentItemChanged, this, [this](QTreeWidgetItem *current) {
            const auto *item = static_cast<Evidence *>(current);
            if (!item)
                return;
            copy->setEnabled(!item->task.isEmpty());
            fresh->setEnabled(!item->task.isEmpty() && !item->tab.isEmpty() && !item->tab.contains("end"));
            preview->setPlainText(item->detail);
            if (!item->boundary.isEmpty())
                diagram->setText(item->boundary);
            else if (item->tab.isEmpty())
                diagram->setText(item->childCount() ? "Choose a tab to see its splits" : "Empty space at save time");
            else
                diagram->setPixmap(this->map(item->tab, item->pane).pixmap(200, 112));
        });
        rows->expandAll();
        auto *initial = rows->topLevelItem(0);
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            if (auto *tab = rows->topLevelItem(i)->child(0); tab && tab->childCount()) {
                initial = tab->child(0);
                break;
            }
        }
        const auto focus = checkpoint["recoveryFocus"].toObject();
        if (!focus.isEmpty()) {
            Evidence *found = nullptr;
            for (QTreeWidgetItemIterator it(rows); *it; ++it) {
                auto *entry = static_cast<Evidence *>(*it);
                if (!entry->task.isEmpty() && entry->task == focus["task"].toString() && entry->target == focus["target"]) {
                    found = entry;
                    break;
                }
            }
            if (found) {
                initial = found;
                found->setText(0, found->text(0) + " · Saved focus");
            }
            facts->setText(facts->text() + (found ? "\nSelected this device’s saved focus · Read only." :
                "\nSaved focus unavailable in this snapshot · No substitute selected."));
            if (!found) {
                initial = nullptr;
                copy->setEnabled(false);
                preview->setPlainText("Choose a saved item to inspect it.");
            }
        }
        rows->setCurrentItem(initial);
        rows->setFocus();
        open();
    }

private:
    void populate(const QJsonObject &layout)
    {
        QHash<QString, Evidence *> spaces;
        auto addSpace = [&](const QString &id, const QString &name) {
            auto *row = new Evidence(rows, {name});
            row->detail = name + "\nSpace: " + id + "\nLayout revision: " + layout["revision"].toString();
            spaces.insert(id, row);
        };
        const auto home = layout["space"].toString();
        addSpace(home, "Home");
        for (const auto &v : layout["spaces"].toArray()) {
            const auto space = v.toObject();
            addSpace(space["id"].toString(), space["name"].toString());
        }
        QHash<QString, QJsonObject> bindings;
        for (const auto &v : layout["tasks"].toArray()) {
            const auto entry = v.toObject();
            bindings.insert(entry["run"].toString(), entry);
        }
        for (const auto &v : layout["tabs"].toArray()) {
            const auto tab = v.toObject();
            const auto id = tab["id"].toString();
            auto *space = spaces.value(tab["space"].toString(home));
            const auto hold = tab["hold"].toObject();
            const QString state = tab.contains("end") ? "End recorded" : !hold.isEmpty() ? "Parked" : "Open";
            auto *group = new Evidence(space, {"Tab " + id.left(8) + " · " + state});
            group->tab = tab;
            group->detail = space->detail + "\nTab: " + id + " · Revision " + tab["revision"].toString()
                + "\nAt save time: " + state;
            if (!hold.isEmpty()) {
                const auto duration = hold["seconds"];
                group->detail += duration.isDouble() ? QString(" · %1 seconds").arg(duration.toInt()) : " · Unlimited";
                group->detail += "\nOriginal hold: " + hold["operation"].toString();
            }
            if (tab.contains("end"))
                group->detail += "\nEnd operation: " + tab["end"].toString() + " (not proof of exit)";
            auto addPane = [&](const QJsonObject &target, const QString &position) {
                auto *item = new Evidence(group, {"Pane " + target["pane"].toString().left(8) + " · " + position});
                item->tab = tab;
                item->detail = group->detail + "\nLeader exit and final output: unknown.";
                item->identify(target, bindings.value(target["run"].toString()));
                return item;
            };
            addPane(tab["root"].toObject(), "Root");
            for (const auto &branch : tab["splits"].toArray()) {
                const auto split = branch.toObject();
                auto *item = addPane(split["target"].toObject(), split["side"].toString());
                item->detail += "\nSplit: " + split["side"].toString() + " · Anchor: " + split["anchor"].toString();
            }
        }
        // These are historical placements, not children of the current tab.
        // The source may have moved spaces or disappeared into another tab.
        const auto closed = layout["closed"].toArray();
        if (!closed.isEmpty()) {
            auto *group = new Evidence(rows, {QString("Removed panes · %1").arg(closed.size())});
            group->boundary = "Outside the saved split tree";
            group->detail = "These panes were removed after leader exit and output drain. "
                            "Their text was not saved. An exit result does not verify files or external actions.";
            for (const auto &v : closed) {
                const auto record = v.toObject();
                const auto target = record["target"].toObject();
                auto *item = new Evidence(group, {"Pane " + target["pane"].toString().left(8) + " · Removed"});
                item->boundary = "Removed · No saved screen";
                item->detail = QString("Recorded leader exit: %1 · Output drained before removal").arg(record["exit"].toInt())
                    + "\nRemoval operation: " + record["operation"].toString()
                    + "\nOriginal space: " + spaces.value(record["space"].toString())->text(0) + " · " + record["space"].toString()
                    + "\nTab at removal: " + record["tab"].toString() + " · Revision " + record["revision"].toString();
                item->identify(target, bindings.value(target["run"].toString()));
            }
        }
        const auto retired = layout["retired"].toArray();
        if (!retired.isEmpty()) {
            auto *group = new Evidence(rows, {QString("Retired tabs · %1").arg(retired.size())});
            group->boundary = "No remaining split tree";
            group->detail = "The last pane moved to another tab. Retiring a tab is not evidence that any job exited.";
            for (const auto &v : retired) {
                const auto record = v.toObject();
                auto *item = new Evidence(group, {"Tab " + record["tab"].toString().left(8) + " · Retired"});
                item->boundary = group->boundary;
                item->detail = group->detail + "\nTab: " + record["tab"].toString() + " · Final revision " + record["revision"].toString();
            }
        }
    }

    PreviewMap map;
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *diagram = new QLabel;
    QPushButton *copy = new QPushButton("Copy task reference");
    QPushButton *fresh = new QPushButton("Review new shell…");
};
} // namespace

void reviewRecoveryFocus(QWidget *parent, const Ticket &candidate)
{
    new FocusReview(parent, candidate);
}

void inspectRecovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map, RecoveryLaunch launch)
{
    new Recovery(parent, checkpoint, std::move(map), std::move(launch));
}
