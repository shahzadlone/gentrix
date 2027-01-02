#include "space_drafts.h"
#include "confirm_choice.h"
#include "fetch.h"
#include "launch_progress.h"
#include "quoted_literal.h"
#include "visible_choice.h"

#include <QHeaderView>
#include <QTreeWidget>
#include <algorithm>

namespace {
QString outcome(const QJsonObject &entry)
{
    const auto state = entry["state"].toString();
    if (state == "started") return "Space and shell created · Input not requested";
    if (state == "created") return "Space created · No shell requested";
    if (state == "startup_changed") return "Startup changed · Not created";
    if (state == "refused") {
        if (entry["reason"] == "conflict") return "Name already in use · Not created";
        return "Creation refused · " + entry["reason"].toString();
    }
    if (state == "shell_not_started") return "Space created · Shell not started";
    if (state == "shell_unknown") return "Space created · Shell not confirmed";
    return "Creation not confirmed · Check receipt before trying again";
}

bool record(const QJsonObject &entry)
{
    const auto owner = entry["instance"].toObject();
    const auto state = entry["state"].toString();
    if (!canonicalId(entry["operation"].toString()) || !canonicalId(owner["boot"].toString()) ||
        !canonicalId(owner["keeper"].toString()) || entry["name"].toString().isEmpty()) return false;
    if (state == "started")
        return canonicalId(entry["space"].toString()) && canonicalId(entry["startupOperation"].toString()) &&
               launchTarget(entry["target"].toObject(), owner);
    if (state == "created" || state == "shell_not_started" || state == "shell_unknown")
        return canonicalId(entry["space"].toString()) && entry["target"].isNull();
    return (state == "refused" || state == "startup_changed" || state == "unknown") &&
           entry["space"].isNull() && entry["target"].isNull();
}

QString proof(const QJsonObject &entry)
{
    const auto instance = entry["instance"].toObject();
    QString message = "Submitted name: " + quotedLiteral(entry["name"]) + " · Startup: " + entry["mode"].toString() +
        "\n" + outcome(entry) + "\nKeeper: " + instance["keeper"].toString() + " · Boot: " + instance["boot"].toString() +
        "\nCreation operation: " + entry["operation"].toString();
    if (entry["space"].isString()) message += "\nCreated space: " + entry["space"].toString();
    if (entry["startupOperation"].isString()) message += "\nShell operation: " + entry["startupOperation"].toString();
    if (entry["target"].isObject()) message += "\nOriginal pane: " + entry["target"]["pane"].toString();
    return message;
}

class Submissions final : public QDialog {
public:
    Submissions(QDialog *parent, const QJsonObject &owner, bool empty, std::function<void(QString)> reopen)
        : QDialog(parent), instance(owner), emptyDraft(empty)
    {
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("spaceDraftsDialog");
        setWindowTitle("Background submissions · This device");
        resize(760, 505);
        auto *box = new QVBoxLayout(this);
        auto *about = new QLabel("Saved names and results, newest first. A receipt is not a live status. Check Operations for shell reminders. Nothing retries or opens a space here.");
        about->setWordWrap(true);
        box->addWidget(about);
        rows->setObjectName("spaceDraftRows");
        rows->setAccessibleName("Submitted spaces and last known outcomes");
        rows->setHeaderLabels({"Submitted name", "Last result"});
        rows->setRootIsDecorated(false);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        box->addWidget(rows, 2);
        details->setObjectName("spaceDraftDetails");
        details->setAccessibleName("Submitted space and original operation identifiers");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        box->addWidget(details, 1);
        status->setObjectName("spaceDraftStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        refresh->setObjectName("spaceDraftRefresh");
        check->setObjectName("spaceDraftCheck");
        restore->setObjectName("spaceDraftReopen");
        dismiss->setObjectName("spaceDraftDismiss");
        for (auto *button : {refresh, check, restore, dismiss}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        bar->addStretch();
        bar->addWidget(close);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, [this] { select(); });
        activation.bind(refresh, [this] { load(); });
        choice.bind(check, status, [this] { inspect(); });
        choice.bind(restore, status, [this, parent, reopen = std::move(reopen)] {
            const auto name = selected()["name"].toString();
            if (acceptLayer(this, parent)) reopen(name);
        });
        choice.bind(dismiss, status, [this] {
            const auto entry = selected();
            confirmChoice(this, "spaceDraftDismiss", "Dismiss this submission?", proof(entry) +
                "\n\nRemoves this device record only. Nothing is cancelled. The space, shell, journal and any launch reminder remain.",
                "Dismiss submission", [this, entry] {
                    if (selected() != entry) return;
                    setBusy("Dismissing submission…");
                    const auto id = entry["operation"].toString();
                    fetch(this, {"space-drafts", "dismiss", id}, [this, id](const QJsonObject &result) {
                        if (result["dismissed"] == id) return load();
                        select();
                        status->setText("Dismissal not confirmed. Refresh to check.");
                    });
                });
        });
        open();
        load();
    }

private:
    QJsonObject selected() const
    {
        const auto *item = rows->currentItem();
        return item && item->isSelected() ? item->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
    }

    void setBusy(const QString &message)
    {
        activation.cancel();
        for (auto *button : {refresh, check, restore, dismiss}) button->setEnabled(false);
        rows->setEnabled(false);
        status->setText(message);
    }

    void select()
    {
        activation.cancel();
        refresh->setEnabled(true);
        rows->setEnabled(true);
        const auto entry = selected();
        const bool chosen = !entry.isEmpty();
        const auto state = entry["state"];
        details->setPlainText(chosen ? proof(entry) : QString());
        check->setEnabled(chosen && entry["instance"] == instance && state != "startup_changed");
        const bool reusable = state == "refused" || state == "startup_changed";
        restore->setEnabled(emptyDraft && reusable);
        dismiss->setEnabled(chosen);
        if (!chosen) status->setText(rows->topLevelItemCount() ? "Select a submission." : "No background submissions saved.");
        else if (restore->isEnabled()) status->setText("Reopen name copies only the name into an empty draft. Check the current startup plan.");
        else if (reusable) status->setText("Your current draft has text. Clear it before reopening another name.");
        else if (!check->isEnabled()) status->setText("Earlier keeper. Cannot check this receipt here.");
        else status->setText("Check the original receipt. No request to create or start anything will be sent.");
    }

    void load()
    {
        rows->clear();
        details->clear();
        setBusy("Reading private submissions…");
        fetch(this, {"space-drafts"}, [this](const QJsonObject &result) {
            const auto entries = result["entries"].toArray();
            if (!result["entries"].isArray() || entries.size() > 64 ||
                std::any_of(entries.begin(), entries.end(), [](const auto &value) { return !record(value.toObject()); })) {
                select();
                return status->setText("Cannot verify saved submissions. Check private storage, then refresh.");
            }
            for (const auto &value : entries) {
                const auto entry = value.toObject();
                auto *item = new QTreeWidgetItem(rows, {quotedLiteral(entry["name"]), outcome(entry)});
                item->setData(0, Qt::UserRole, entry);
            }
            select();
            if (isActiveWindow()) rows->setFocus();
        });
    }

    void inspect()
    {
        const auto entry = selected();
        setBusy("Checking the original operation…");
        fetch(this, {"space-drafts", "check", entry["operation"].toString(), "--instance", instance["boot"].toString(),
                     instance["keeper"].toString()}, [this, entry](const QJsonObject &result) {
            if (selected() != entry || !record(result) || result["instance"] != instance || result["name"] != entry["name"] ||
                result["operation"] != entry["operation"] || result["startupOperation"] != entry["startupOperation"]) {
                select();
                return status->setText("Could not verify that receipt. Refresh and check Operations. No retry sent.");
            }
            auto *row = rows->currentItem();
            row->setText(1, outcome(result));
            row->setData(0, Qt::UserRole, result);
            select();
            status->setText(outcome(result) + ". No retry sent.");
            announce(status, status->text());
        });
    }

    const QJsonObject instance;
    const bool emptyDraft;
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QPushButton *refresh = new QPushButton("Refresh"), *check = new QPushButton("Check receipt");
    QPushButton *restore = new QPushButton("Reopen name"), *dismiss = new QPushButton("Dismiss…");
    ButtonActivation activation{this};
    VisibleChoice choice{rows, activation};
};
} // namespace

void SpaceStarts::remember(const QJsonObject &instance, const QString &mode)
{
    if (mode != "empty" && mode != "shell") return;
    recentOwner = instance;
    recentMode = mode;
}

QString SpaceStarts::recent(const QJsonObject &instance) const
{
    return instance == recentOwner ? recentMode : QString();
}

QString SpaceStarts::status() const
{
    if (!busy()) return last;
    const auto message = QString::number(pending.size()) + " pending · " + quotedLiteral(pending.head().name);
    return last.isEmpty() ? message : message + "\n" + last;
}

void SpaceStarts::submit(const QJsonObject &instance, const QString &name, const QString &review)
{
    pending.enqueue({instance, name, review});
    if (pending.size() == 1) dispatch();
    emit changed();
}

void SpaceStarts::dispatch()
{
    const auto &next = pending.head();
    fetch(this, {"space-submit", next.review, "--instance", next.instance["boot"].toString(), next.instance["keeper"].toString()},
          [this](const QJsonObject &result) {
        const auto sent = pending.dequeue();
        last = quotedLiteral(sent.name) + " · ";
        if (record(result) && result["instance"] == sent.instance && result["name"] == sent.name) {
            last += outcome(result);
            if (result["state"] == "created" || result["state"] == "started")
                remember(sent.instance, result["mode"].toString());
            if (result["state"] == "startup_changed") emit settingsChanged(sent.instance, sent.review);
        } else if (result["refused"] == "storage_blocked" || result["refused"] == "exhausted") {
            last += "Check device storage and submission limits before trying again.";
        } else {
            last += "Result unknown · Check Submissions and Operations. No retry sent.";
        }
        if (busy()) dispatch();
        emit changed();
    }, next.name.toUtf8());
}

void showSpaceDrafts(QDialog *parent, const QJsonObject &instance, bool empty, std::function<void(QString)> reopen)
{
    new Submissions(parent, instance, empty, std::move(reopen));
}
