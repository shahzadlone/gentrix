#include "colors.h"
#include "confirm_choice.h"
#include "health.h"
#include "host_shell.h"
#include "launch_progress.h"
#include "recovery.h"
#include "fetch.h"
#include "tree_place.h"
#include "visible_choice.h"
#include "managed_budget.h"
#include "method_scope.h"
#include "announce.h"
#include "private_watch.h"

#include <QApplication>
#include <QClipboard>
#include <QComboBox>
#include <QFormLayout>
#include <QDialog>
#include <QInputDialog>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRegularExpression>
#include <QSet>
#include <QSpinBox>
#include <QSysInfo>
#include <QVBoxLayout>
#include <utility>

bool canonicalId(const QString &text)
{
    static const QRegularExpression pattern("\\A[0-9a-f]{32}\\z");
    return pattern.match(text).hasMatch() && text != QStringLiteral("00000000000000000000000000000000");
}

bool launchTarget(const QJsonObject &target, const QJsonObject &instance)
{
    return target["instance"] == instance && target["occupant"] == "1" &&
           canonicalId(target["pane"].toString()) && canonicalId(target["run"].toString()) &&
           canonicalId(target["attempt"].toString());
}

void saveTaskReference(QDialog *owner, TaskReference kind, const ReviewLog &record, const QJsonObject &request,
                       const QString &token, QLabel *status, std::function<void(bool)> done)
{
    const auto operation = request["operation"].toString();
    const auto instance = request["target"].toObject()["instance"].toObject();
    const QStringList guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()};
    const bool folder = kind == TaskReference::Folder;
    const QString label = folder ? "Recovery folder" : "History link";
    const QStringList command = folder ? QStringList{"recovery-folder", "save", token} : QStringList{"gents", "link", token};
    record(operation, label);
    status->setText("Rechecking before saving…");
    fetch(owner, command + guard, [owner, folder, guard, operation, request, label, status, done](const QJsonObject &data) {
        if (data == request) {
            status->setText(label + " saved. No work started.");
            return done(true);
        }
        if (data.size() == 1 && data["refused"].isString() && data["refused"] != "unknown") {
            status->setText(label + " refused. Check the original task and selection. Nothing retried.");
            return done(false);
        }
        status->setText("Checking the original operation. Nothing retried…");
        fetch(owner, QStringList{"inspect", operation} + guard, [folder, request, label, status, done](const QJsonObject &receipt) {
            const bool match = receipt.size() == 1 && receipt[folder ? "saved_folder" : "gents_linked"] == request;
            status->setText(match ? label + " saved. Receipt found after lost reply. Nothing retried." :
                                    QString("Result unknown. Inspect this ID in Operations. Nothing retried."));
            done(match);
        });
    }, QJsonDocument(request).toJson(QJsonDocument::Compact));
}

namespace {
bool opened(const QJsonObject &data, const QJsonObject &instance)
{
    return data.size() == 1 && launchTarget(data["opened"].toObject(), instance);
}

QString receipt(const QJsonObject &data, const QJsonObject &instance, const QString &operation)
{
    const auto refusal = data["refused"].toString();
    if (refusal == "exhausted")
        return "Limit reached. Check Keeper limits and the separate journal. No retry was sent.";
    if (refusal == "storage_blocked")
        return "Private storage blocked. Repair storage and restart the node, not the keeper.";
    if (refusal == "missing")
        return "No reservation found here. This does not prove the action never happened.";
    if (refusal == "stale")
        return "Stale request or different keeper. The current desk cannot confirm the original effect.";
    if (refusal == "busy" || refusal == "unknown" || data.isEmpty())
        return "No confirmed result. Keep the operation ID and check the original desk. Do not submit it again.";
    if (!refusal.isEmpty())
        return "Refused: " + refusal + ". No retry was sent.";
    // The full task link includes a path or private issuer identity. Only the
    // dedicated task views should display those fields, not Operations.
    const bool folder = data.contains("saved_folder");
    const auto link = data[folder ? "saved_folder" : "gents_linked"].toObject();
    const auto target = link["target"].toObject();
    if (data.size() == 1 && link["operation"] == operation && launchTarget(target, instance) &&
        canonicalId(link["task"].toString()) && link["entry"].isObject()) {
        const QString label = folder ? "Recovery folder saved. This does not verify the current location." :
                                       "History link saved. This does not verify current Gents availability.";
        return label + "\nTask: task:" + link["task"].toString() + "\nPane: " + target["pane"].toString() +
               "\nRun: " + target["run"].toString() + "\nAttempt: " + target["attempt"].toString();
    }
    const auto adopted = data["adopted"].toObject()["id"].toString();
    if (data.size() == 1 && canonicalId(adopted))
        return "Project adoption recorded.\nProject: " + adopted;
    const auto promotion = data["promoted_scratch"].toObject();
    const auto binding = promotion["request"].toObject();
    const auto next = promotion["revision"].toString().toULongLong();
    if (data.size() == 1 && binding["operation"] == operation && launchTarget(binding["target"].toObject(), instance) &&
        canonicalId(binding["tab"].toString()) && canonicalId(binding["project"].toString()) &&
        canonicalId(binding["task"].toString()) && next >= 2 && binding["expected"] == QString::number(next - 1))
        return "Scratch tab binding recorded. No files or jobs moved. Check the live tab for current membership.\nTab: " +
            binding["tab"].toString() + " · Revision: " + promotion["revision"].toString() + "\nTask: task:" +
            binding["task"].toString() + "\nProject: " + binding["project"].toString();
    const auto movedRoot = data["project_relocated"].toObject();
    const auto project = movedRoot["project"].toObject()["id"].toString();
    if (data.size() == 1 && movedRoot["instance"] == instance && movedRoot["operation"] == operation && canonicalId(project))
        return "Project path update recorded. Check Projects for the current location.\nProject: " + project;
    const auto file = data["file_created"].toObject();
    if (file["operation"] == operation && file["instance"] == instance)
        return "File creation recorded. This does not confirm the current file or its contents."
            "\nProject: " + file["project"].toString() + "\nCreated version: " + file["version"].toString();
    const auto reordered = data["gents_reordered"].toObject();
    if (reordered["instance"] == instance && reordered["operation"] == operation) {
        QByteArray binding;
        for (const auto &byte : reordered["binding"].toArray())
            binding.append(char(byte.toInt()));
        QString result = "Gents queue move recorded. This is not proof of delivery or the current queue order."
            "\nOperation: " + operation + "\nCommand: " + reordered["commandId"].toString() +
            "\nCommand digest: " + reordered["commandDigest"].toString() +
            "\nRequest binding: " + QString::fromLatin1(binding.toHex()) + "\n\nReplacements in issued order:";
        int position = 0;
        for (const auto &value : reordered["replacements"].toArray()) {
            const auto entry = value.toObject();
            result += "\n" + QString::number(++position) + ". Request: " + entry["requestId"].toString() +
                "\n    Document: " + entry["documentId"].toString();
        }
        return result;
    }
    const auto opened = data["opened"].toObject();
    const auto changed = data["changed"].toObject();
    const auto created = data["created_space"].toObject();
    if (data.size() == 1 && launchTarget(opened, instance))
        return "Launch recorded. Check the live desk for current status.\nPane: " + opened["pane"].toString() +
               " · Occupant " + opened["occupant"].toString() +
               "\nRun: " + opened["run"].toString() + "\nAttempt: " + opened["attempt"].toString();
    if (created["instance"] == instance)
        return "Space creation recorded.\nSpace: " + created["space"].toString() + "\nLayout revision: " + created["revision"].toString();
    const auto renamed = data["renamed_space"].toObject();
    if (data.size() == 1 && renamed.size() == 4 && renamed["instance"] == instance && renamed["operation"] == operation &&
        canonicalId(renamed["space"].toString()) && renamed["revision"].toString().toULongLong() >= 2)
        return "Space rename recorded. Check Spaces for the current name.\nSpace: " + renamed["space"].toString() +
               "\nLayout revision: " + renamed["revision"].toString();
    const auto transfer = data["transferred_pane"].toObject();
    const auto request = transfer["request"].toObject();
    if (request["instance"] == instance) {
        const auto source = transfer["source"].toObject(), destination = transfer["destination"].toObject();
        return "Pane move recorded. Check the live desk for current placement.\nPane: " + request["pane"].toString() +
               "\nFrom tab: " + source["tab"].toString() + (request["retire"].toBool() ? " · Empty tab removed" : "") +
               "\nTo tab: " + destination["tab"].toString() + " · Revision: " + destination["revision"].toString() +
               "\nLayout revision: " + transfer["layout"].toString();
    }
    const auto moved = data["moved_tabs"].toObject();
    const auto parked = data["parked_tabs"].toObject();
    if (moved["instance"] == instance || parked["instance"] == instance) {
        const bool holding = !parked.isEmpty();
        const auto &change = holding ? parked : moved;
        const auto tabs = change["tabs"].toArray();
        QString result = QString(holding ? "Park recorded for %1 tabs. Check Parked for current holds." :
                                           "Move recorded for %1 tabs. Check the live desk for current placement.").arg(tabs.size());
        result += "\nFrom: " + change["source"].toString();
        if (holding) {
            const auto hold = change["hold"].toObject();
            result += "\nHold: " + hold["operation"].toString() + "\nReview: " +
                (hold["seconds"].isNull() ? "Unlimited" : QString("%1 seconds after acceptance").arg(hold["seconds"].toInt()));
        } else {
            result += "\nTo: " + change["destination"].toString();
        }
        result += "\nLayout revision: " + change["layout"].toString();
        for (const auto &member : tabs) {
            const auto tab = member.toObject();
            result += "\nTab: " + tab["tab"].toString() + " · Revision: " + tab["revision"].toString();
        }
        return result;
    }
    if (changed["instance"] == instance) {
        QString result = "Tab change recorded.\nTab: " + changed["tab"].toString() + "\nRevision: " + changed["revision"].toString();
        if (changed["hold"].isObject())
            result += "\nHold: " + changed["hold"].toObject()["operation"].toString();
        if (changed["destination"].isString())
            result += "\nDestination: " + changed["destination"].toString();
        if (changed["closed"].isString())
            result += "\nRemoved finished pane: " + changed["closed"].toString() + " · No signal sent";
        if (changed.contains("stops")) {
            result += "\nSignal outcomes at review time, not proof of exit:";
            for (const auto &member : changed["stops"].toArray()) {
                const auto stop = member.toObject();
                result += "\n" + stop["pane"].toString() + " · " + stop["state"].toString();
            }
        }
        return result;
    }
    return "No verified receipt for this keeper. Nothing retried.";
}

QString journalEntry(const QJsonObject &data, const QJsonObject &instance, const QString &operation)
{
    if (data.isEmpty() || (data.size() == 1 && data["refused"].isString()))
        return "Journal read · " + receipt(data, instance, operation);
    if (data["instance"] == instance && data["operation"] == operation) {
        if (data["state"] == "unpublished" && data["outcome"].isNull())
            return "Reservation found. No published receipt. The request may still be running. Do not repeat it.";
        const auto outcome = data["outcome"].toObject();
        if (data["state"] == "published" && outcome.size() == 1) {
            if (outcome["refused"] == "exhausted")
                return "Recorded refusal: exhausted. Keeper limits and journal checks show current slots, not the cause of that refusal.";
            if (outcome["refused"].isString())
                return "Recorded refusal: " + outcome["refused"].toString() + ". This was the original request's result.";
            return "Published receipt · " + receipt(outcome, instance, operation);
        }
    }
    return "Could not verify the journal entry for this operation. Nothing retried.";
}

// Discovery is the only request made here. Keep this review independent of
// the caller's last journal observation and any outstanding launch proposal.
class ReceiptRequest final : public QDialog {
public:
    ReceiptRequest(QWidget *parent, const QJsonObject &instance, const QString &operation)
        : QDialog(parent), operation(operation), guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()}
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("receiptRequest");
        setWindowTitle("Receipt request · Local · Read only");
        resize(690, 545);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("Run the command or pass the JSON to gentrix observe. Neither repairs a journal entry, starts a job or takes control.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *form = new QFormLayout;
        choice->setObjectName("receiptKind");
        choice->addItem("Journal entry only");
        choice->setEnabled(false);
        form->addRow("&Request", choice);
        seconds->setObjectName("receiptSeconds");
        seconds->setRange(0, 86400);
        seconds->setSuffix(" s");
        seconds->setSpecialValueText("Check now");
        form->addRow("&Time limit", seconds);
        form->setRowVisible(seconds, false);
        box->addLayout(form);
        boundary->setObjectName("receiptBoundary");
        boundary->setWordWrap(true);
        box->addWidget(boundary);
        preview->setObjectName("receiptPreview");
        preview->setAccessibleName("Command and JSON for the selected read-only request");
        preview->setReadOnly(true);
        preview->setTabChangesFocus(true);
        preview->setPlainText("Operation " + operation + "\nBoot " + instance["boot"].toString() + "\nKeeper " + instance["keeper"].toString());
        box->addWidget(preview, 1);
        status->setText("Checking the original keeper’s supported methods…");
        status->setObjectName("receiptStatus");
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        box->addLayout(bar);
        bar->addStretch();
        auto *command = new QPushButton("Copy command"), *request = new QPushButton("Copy JSON");
        command->setObjectName("copyReceiptCommand");
        request->setObjectName("copyReceiptJson");
        for (auto *button : {command, request}) {
            button->setAutoDefault(false);
            button->setEnabled(false);
            bar->addWidget(button);
        }
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        bar->addWidget(close);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        open();
        preview->setFocus();
        fetch(this, QStringList{"describe", "--examples", "operation:" + operation} + guard,
              [this, instance, form, command, request](const QJsonObject &data) {
            const auto info = data["description"].toObject();
            const auto examples = data["examples"].toObject();
            const auto sample = examples["operation.receipt"].toObject();
            const auto read = sample["request"].toObject();
            if (info["version"] != 1 || info["instance"] != instance || info["storageFault"].isString() ||
                data["scope"].toObject()["operation"] != this->operation || sample["command"] != commandFor({}, 0) ||
                !exactReceipt(read, instance, this->operation)) {
                status->setText("Request unavailable. Could not verify journal access on the original keeper. Nothing copied.");
                announce(status, status->text());
                return;
            }
            receiptRead = read;
            // Only offer the exact read advertised for this keeper. Never
            // splice new values into a command returned by discovery.
            for (const QString &until : {QStringLiteral("exit"), QStringLiteral("drain"), QStringLiteral("pane")}) {
                const auto expected = requestFor(until, 0);
                const auto example = examples[expected["capability"].toString()].toObject();
                if (example["request"] == expected && example["command"] == commandFor(until, 0))
                    choice->addItem(until == "pane" ? "Pane is removed or its tab ends" :
                                    until == "exit" ? "Leader exits" : "Leader exits and output drains", until);
            }
            choice->setEnabled(choice->count() > 1);
            connect(choice, &QComboBox::currentIndexChanged, this, [this, form] {
                form->setRowVisible(seconds, choice->currentIndex() != 0);
                updatePreview();
            });
            connect(seconds, &QSpinBox::valueChanged, this, &ReceiptRequest::updatePreview);
            activation.bind(command, [this] { copy(line, "Command copied · Not run."); });
            activation.bind(request, [this] { copy(QString::fromUtf8(QJsonDocument(query).toJson(QJsonDocument::Compact)), "JSON copied · Not run."); });
            command->setEnabled(true);
            request->setEnabled(true);
            updatePreview();
            announce(status, status->text());
        });
    }

private:
    QString commandFor(const QString &until, int limit) const
    {
        const auto prefix = until.isEmpty() ? "gentrix receipt " + operation :
            until == "pane" ? "gentrix wait-close --observe --pane operation:" + operation + " " + QString::number(limit) :
            "gentrix wait --observe operation:" + operation + " " + QString::number(limit) + (until == "exit" ? " --exit" : "");
        return prefix + " " + guard.join(' ');
    }

    QJsonObject requestFor(const QString &until, int limit) const
    {
        auto read = receiptRead;
        if (!until.isEmpty()) {
            read["capability"] = until == "pane" ? "events.subscribe" : until == "exit" ? "program.exit" : "program.wait";
            read["wait"] = QJsonObject{{"until", until}, {"seconds", limit}};
        }
        return read;
    }

    void updatePreview()
    {
        activation.cancel();
        const auto until = choice->currentData().toString();
        const QString effect = until.isEmpty() ? "The journal entry can include private paths and history references." :
            until == "pane" ? "Follows a published launch across moves. Exit does not close the pane.\nCheck observed. The returned operation identifies removal or End." :
            until == "exit" ? "Requires a published launch. Output can remain open after exit.\nCheck observed, not the CLI exit code." :
            "Requires a published launch. Descendants can keep output open after exit.\nCheck observed, not the CLI exit code.";
        boundary->setText(effect);
        choice->setAccessibleDescription(effect);
        line = commandFor(until, seconds->value());
        query = requestFor(until, seconds->value());
        preview->setPlainText(line + "\n\n" + QString::fromUtf8(QJsonDocument(query).toJson()));
        status->setText("Request only · Journal not read. Missing or unpublished entries do not make a retry safe.");
    }

    void copy(const QString &value, const QString &message)
    {
        QApplication::clipboard()->setText(value);
        status->setText(message);
        announce(status, message);
    }

    const QString operation;
    const QStringList guard;
    QJsonObject receiptRead, query;
    QString line;
    QComboBox *choice = new QComboBox;
    QSpinBox *seconds = new QSpinBox;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *status = new QLabel, *boundary = new QLabel;
    ButtonActivation activation{this};
};

class Operations final : public QDialog {
public:
    Operations(QWidget *parent, QJsonObject instance, bool blocked, bool readOnly, const QList<LayoutRequest> &recent)
        : QDialog(parent), instance(std::move(instance)), blocked(blocked), recent(recent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("operationsDialog");
        setWindowTitle("Operations · Local · " + QSysInfo::machineHostName());
        resize(800, 585);
        deskStyle(this, R"(
            QListWidget, QLineEdit { background: palette(base); border: 1px solid palette(mid); padding: 6px;
                selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QListWidget::item { padding: 5px; }
            QLineEdit:focus, QListWidget:focus { border-color: palette(bright-text); }
            QPushButton#readOperation:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *box = new QVBoxLayout(this);
        auto *title = new QHBoxLayout;
        summary->setObjectName("operationSummary");
        summary->setWordWrap(true);
        title->addWidget(summary, 1);
        limits->setObjectName("operationLimits");
        limits->setAutoDefault(false);
        activation.bind(limits, [this] { inspectKeeperLimits(this, this->instance); });
        title->addWidget(limits);
        reload->setAutoDefault(false);
        reload->setObjectName("refreshOperations");
        title->addWidget(reload);
        box->addLayout(title);
        rows->setObjectName("pendingOperations");
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setAccessibleName("Private launch reminders, pending reservations and recent workspace and recovery requests");
        box->addWidget(rows, 1);
        box->addWidget(hint);
        auto *note = new QLabel(readOnly ?
            "Read-only window. Enter reads the journal without recording a result or retrying the request." :
            "Enter reads the journal without changing it. Inspect receipt can record a confirmed result or offer a separate launch review. Neither retries the request.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *line = new QHBoxLayout;
        id->setObjectName("operationId");
        id->setAccessibleName("Operation ID");
        id->setPlaceholderText("Select a reservation or enter an operation ID");
        line->addWidget(id, 1);
        copy->setObjectName("copyOperation");
        handoff->setObjectName("operationRequest");
        handoff->setToolTip("Preview a journal read or a wait on a published launch. Does not read the journal or check the job.");
        read->setObjectName("readOperation");
        inspect->setObjectName("inspectOperation");
        inspect->setVisible(!readOnly);
        for (auto *button : {copy, handoff, read, inspect}) {
            line->addWidget(button);
            button->setAutoDefault(false);
        }
        box->addLayout(line);
        details->setObjectName("operationDetails");
        details->setAccessibleName("Authority and receipt");
        details->setReadOnly(true);
        box->addWidget(details, 2);
        auto *footer = new QHBoxLayout;
        dismiss->setObjectName("dismissReminder");
        dismiss->setAutoDefault(false);
        footer->addWidget(dismiss);
        finish->setObjectName("finishRequest");
        finish->setAutoDefault(false);
        finish->hide();
        footer->addWidget(finish);
        footer->addStretch();
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        footer->addWidget(close);
        box->addLayout(footer);
        rows->installEventFilter(this);
        id->installEventFilter(this);
        bind(dismiss, [this] { forget(); });
        bind(finish, [this] { confirmFinish(); });
        connect(close, &QPushButton::clicked, this, &QDialog::accept);
        activation.bind(reload, [this] { load(); });
        connect(rows, &QListWidget::itemSelectionChanged, this, [this] {
            activation.cancel();
            if (const auto *row = rows->selectedItems().value(0)) id->setText(row->data(Qt::UserRole).toString());
        });
        connect(id, &QLineEdit::textChanged, this, [this](const QString &text) {
            // Losing the original row on refresh is not permission to ask a
            // different keeper about the ID still shown in the field.
            selectedOwner = owners.value(text, this->instance);
            describe();
        });
        connect(id, &QLineEdit::textEdited, rows, [this] { rows->setCurrentRow(-1); });
        bind(copy, [this] { QApplication::clipboard()->setText(id->text()); });
        bind(handoff, [this] { new ReceiptRequest(this, this->instance, id->text()); });
        bind(read, [this] { lookup(false); });
        if (!readOnly) bind(inspect, [this] { lookup(true); });
        open();
        load(true);
    }

private:
    template<class F> void bind(QPushButton *button, F run)
    {
        activation.bind(button, [this, run = std::move(run)] {
            // An independently entered ID, including a reminder no longer
            // listed, still refers to the keeper shown in the details.
            const auto *row = rows->currentItem();
            if (row && row->isSelected() && !choice.review(hint)) return;
            hint->clear();
            run();
        });
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        return activation.filter(object, event, object == id ? read : nullptr);
    }

    QStringList guard() const
    {
        return {"--instance", instance["boot"].toString(), instance["keeper"].toString()};
    }

    void busy(bool value)
    {
        reload->setEnabled(!value);
        id->setEnabled(!value);
        rows->setEnabled(!value);
        describe();
    }

    void load(bool initial = false)
    {
        busy(true);
        hint->clear();
        initialFocus = initial;
        if (initial) reloadFocus = focusWidget();
        summary->setText("Reading private reminders and reservations…");
        fetch(this, {"reminders"}, [this](const QJsonObject &local) {
            if (blocked)
                return populate(local, {});
            fetch(this, QStringList{"pending"} + guard(), [this, local](const QJsonObject &data) {
                populate(local, data);
            });
        });
    }

    void populate(const QJsonObject &local, const QJsonObject &data)
    {
        const auto place = TreePlace::capture(rows);
        const auto *selected = rows->currentItem();
        const auto previous = selected && selected->isSelected() ? selected->data(Qt::UserRole).toString() : QString();
        const bool known = local["reminders"].isArray();
        const bool live = data["pending"].isArray();
        if (known)
            reminders = local["reminders"].toArray();
        if (live)
            pending = data["pending"].toArray();
        rows->clear();
        owners.clear();
        tickets.clear();
        unresolved.clear();
        for (const auto &value : reminders) {
            const auto entry = value.toObject();
            tickets.insert(entry["operation"].toString(), entry);
        }
        const auto add = [this, &previous](const QJsonObject &entry, bool reserved) {
            const auto operation = entry["operation"].toString();
            const auto owner = entry["instance"].toObject();
            if (owners.contains(operation))
                return;
            owners.insert(operation, owner);
            if (reserved)
                unresolved.insert(operation);
            const QString kind = reserved ? (tickets.contains(operation) ? "Reminder + pending" : "Pending") :
                                 entry["recoveryTask"].isString() ? "Independent shell reminder" :
                                 entry["placement"].isObject() ? "Split reminder" : "New tab reminder";
            const QString origin = owner == instance ? "Current keeper" : "Earlier keeper · " + bootComparison(owner, instance);
            auto *row = new QListWidgetItem(operation + "   ·   " + kind + "   ·   " + origin, rows);
            row->setData(Qt::UserRole, operation);
            if (previous == operation && selectedOwner == owner) rows->setCurrentItem(row);
        };
        for (const auto &value : pending)
            add(value.toObject(), true);
        for (const auto &value : reminders)
            add(value.toObject(), false);
        for (const auto &[operation, action] : recent) {
            if (owners.contains(operation)) continue;
            auto *row = new QListWidgetItem(operation + "   ·   " + action + " requested in this window", rows);
            row->setData(Qt::UserRole, operation);
            if (previous == operation && selectedOwner == instance) rows->setCurrentItem(row);
        }
        const auto saved = known ? QString("Private reminders: %1").arg(reminders.size()) :
                                   QString("Private reminders unavailable");
        const auto catalog = blocked ? QString("Storage blocked · Local reminders only") :
                             !live ? QString("Pending list unavailable · Previous entries may be stale") :
                             pending.isEmpty() ? QString("No pending reservations") :
                             QString("Pending at last refresh: %1 · Oldest first").arg(pending.size());
        summary->setText(saved + "   ·   " + catalog);
        // Local history alone isn't a pending request. Keep the lookup field
        // empty and ready for a pasted operation from a different window.
        const bool focus = initialFocus && focusWidget() == reloadFocus && QApplication::activeModalWidget() == this;
        if (initialFocus && id->text().isEmpty() && !owners.isEmpty()) rows->setCurrentRow(0);
        busy(false);
        if (focus) {
            if (rows->currentItem()) rows->setFocus();
            else id->setFocus();
        }
        place.restore(rows);
    }

    void describe()
    {
        activation.cancel();
        ++revision;
        proposal = {};
        finish->hide();
        const auto operation = id->text();
        const bool valid = canonicalId(operation);
        const auto &owner = selectedOwner;
        const auto ticket = tickets.value(operation);
        const bool conflict = (owners.contains(operation) && owners.value(operation) != owner) ||
                              (!ticket.isEmpty() && ticket["instance"] != owner);
        limits->setEnabled(!conflict && owner == instance && id->isEnabled());
        read->setEnabled(valid && !blocked && !conflict && owner == instance && id->isEnabled());
        inspect->setEnabled(read->isEnabled() && !inspect->isHidden());
        handoff->setEnabled(read->isEnabled());
        copy->setEnabled(valid);
        dismiss->setEnabled(!ticket.isEmpty() && !conflict && id->isEnabled());
        authority = "Keeper: " + owner["keeper"].toString() + "\nBoot: " + owner["boot"].toString() + "\n";
        if (owner != instance)
            authority += bootComparison(owner, instance) + " · Current boot: " + instance["boot"].toString() + "\n";
        if (!ticket.isEmpty()) {
            const auto placement = ticket["placement"].toObject();
            authority += "Original space: " + ticket["space"].toString() + " · Layout " + ticket["layout"].toString() + "\n";
            if (!placement.isEmpty()) {
                const auto target = placement["anchor"].toObject();
                authority += "Split " + placement["side"].toString() + " · Tab " + placement["tab"].toString()
                    + " · Revision " + placement["expected"].toString() + "\nAnchor: " + target["pane"].toString()
                    + " · Occupant " + target["occupant"].toString() + "\nOriginal run: " + target["run"].toString()
                    + "\nOriginal attempt: " + target["attempt"].toString() + "\n";
            } else if (ticket["recoveryTask"].isString()) {
                authority += "Independent shell · Interrupted task:" + ticket["recoveryTask"].toString() +
                             "\nNew job only. Not a resume or rerun. The original checkpoint and profile must still match.\n";
            } else {
                authority += "New tab\n";
            }
            if (ticket["project"].isString())
                authority += "Project: " + ticket["project"].toString() + "\n";
            if (ticket["budget"].isObject())
                authority += managedBudgetText(ticket["budget"].toObject()) + '\n';
            if (ticket["scratch"].isString())
                authority += "Scratch folder operation: " + ticket["scratch"].toString() + " · Files remain on disk.\n";
            if (ticket["needsDirectory"].toBool())
                authority += "Starting folder not saved. An unreserved launch requires the original folder.\n";
        }
        authority += "\n";
        details->setPlainText(authority + (conflict ? "Conflicting identities. No receipt can be attributed to this reminder." :
            owner != instance ? "Earlier keeper. This desk cannot reconcile that operation. Do not replay it." :
            !valid ? "Use the full 32-character lowercase, nonzero hexadecimal ID." :
            blocked ? "Private storage blocked. Receipt lookup unavailable." :
            unresolved.contains(operation) ? "No published receipt at last refresh. The request may still be running." :
            "Inspect the exact operation on this desk. A missing entry is not a result."));
    }

    void forget()
    {
        const auto operation = id->text();
        const auto owner = owners.value(operation);
        confirmChoice(this, "dismiss", "Dismiss private reminder?",
            "Operation: " + operation + "\n" + authority +
            "Forget this reminder on this device only. The job, reservation and receipt will not change. "
            "Keep the ID if you may need it later.", "Dismiss reminder", [this, operation, owner, reviewed = revision] {
            if (reviewed != revision) return;
            busy(true);
            fetch(this, {"reminders", "dismiss", operation, owner["boot"].toString(), owner["keeper"].toString()},
                  [this, operation](const QJsonObject &data) {
                if (data["dismissed"].toString() == operation)
                    return load();
                busy(false);
                summary->setText("Dismissal not confirmed. Refresh to check the private list.");
            });
        });
    }

    void lookup(bool reconcile)
    {
        const auto operation = id->text();
        busy(true);
        details->setPlainText(authority + (reconcile ? "Checking the original operation…" : "Reading the journal…"));
        fetch(this, QStringList{reconcile ? "inspect" : "receipt", operation} + guard(),
              [this, operation, reconcile, issued = revision](const QJsonObject &data) {
            if (issued != revision || QApplication::activeModalWidget() != this)
                return busy(false);
            if (!reconcile) {
                busy(false);
                details->setPlainText(authority + journalEntry(data, instance, operation));
                return;
            }
            if (data["refused"] != "missing" || !tickets.contains(operation)
                || unresolved.contains(operation) || tickets.value(operation)["instance"] != instance) {
                busy(false);
                details->setPlainText(authority + receipt(data, instance, operation));
                return;
            }
            if (tickets.value(operation)["needsDirectory"].toBool()) {
                auto *ask = new QInputDialog(this);
                ask->setObjectName("originalDirectory");
                ask->setAttribute(Qt::WA_DeleteOnClose);
                ask->setWindowTitle("Verify starting folder");
                ask->setLabelText("Original absolute folder path · Checked against the private fingerprint. Nothing will start.");
                ask->setOkButtonText("Check folder");
                connect(ask, &QDialog::finished, this, [this, operation, ask, issued](int result) {
                    if (result != QDialog::Accepted || issued != revision || QApplication::activeModalWidget() != this ||
                        !ask->textValue().startsWith('/'))
                        return busy(false);
                    reviewFinish(operation, {"--cwd", ask->textValue()});
                });
                ask->open();
                return;
            }
            reviewFinish(operation, {});
        });
    }

    void reviewFinish(const QString &operation, const QStringList &folder)
    {
        details->setPlainText(authority + "Checking the original shell, placement and keeper reservation…");
        fetch(this, QStringList{"finish-review", operation} + folder + guard(), [this, operation, issued = revision](const QJsonObject &plan) {
            if (issued != revision || QApplication::activeModalWidget() != this)
                return busy(false);
            busy(false);
            const auto ticket = tickets.value(operation);
            if (operation != id->text() || plan["operation"] != operation || plan["instance"] != instance
                || plan["space"] != ticket["space"] || plan["layout"] != ticket["layout"]
                || plan["project"] != ticket["project"] || plan["placement"] != ticket["placement"]
                || plan["budget"] != ticket["budget"] || plan["scratch"] != ticket["scratch"] || hostShellMode(plan).isEmpty()
                || !plan["args"].isArray() || !plan["args"].toArray().isEmpty() || !plan["cwd"].toString().startsWith('/')
                || plan["recoveryTask"] != ticket["recoveryTask"] || plan["review"].toString().size() != 64) {
                details->setPlainText(authority + "No reservation found here. The original launch could not be verified. "
                                      "Do not repeat it. Check the original desk, folder and current settings.");
                return;
            }
            proposal = plan;
            details->setPlainText(authority + "No reservation on the original keeper or in its catalog at inspection. "
                                  "Finish request will recheck before starting a host shell. Nothing was sent.");
            finish->show();
        });
    }

    void confirmFinish()
    {
        if (proposal.isEmpty())
            return;
        const auto operation = id->text();
        const auto token = proposal["review"].toString();
        const QString question = proposal["recoveryTask"].isString() ? "Start an independent local shell?" : "Start the original local host shell?";
        confirmChoice(this, "finish", "Finish request?", question + "\nOperation: " + operation + "\n" + authority +
            "Program: " + quotedLiteral(proposal["program"]) + "\n" + hostShellMode(proposal) +
            "\nArguments: none\nDirectory: " + quotedLiteral(proposal["cwd"]) +
            "\n\nThis can run shell startup files. No previous terminal input will be sent. "
            "The new pane will not take focus. Inspect this ID if the reply is lost.",
            "Finish request", [this, operation, token, reviewed = revision] {
            if (reviewed != revision) return;
            QStringList args{"finish", operation, token};
            if (tickets.value(operation)["needsDirectory"].toBool())
                args << "--cwd" << proposal["cwd"].toString();
            busy(true);
            details->setPlainText(authority + "Rechecking and finishing this request… Keep the ID until confirmed.");
            fetch(this, args + guard(), [this, operation, issued = revision](const QJsonObject &result) {
                if (issued != revision || !isVisible()) return busy(false);
                if (opened(result, instance)) {
                    busy(false);
                    details->setPlainText(authority + receipt(result, instance, operation));
                    return;
                }
                // Do not enter lookup(): a missing receipt here is not a new
                // invitation to supply a folder or finish the same request.
                details->setPlainText(authority + "Checking the original operation. No retry sent.");
                fetch(this, QStringList{"inspect", operation} + guard(), [this, operation, issued](const QJsonObject &data) {
                    if (issued != revision) return busy(false);
                    busy(false);
                    details->setPlainText(authority + (opened(data, instance)
                        ? "Checked original operation · No retry sent.\n" + receipt(data, instance, operation)
                        : "Launch not confirmed. Inspect the original operation again. No retry was sent."));
                });
            });
        });
    }

    const QJsonObject instance;
    const bool blocked;
    const QList<LayoutRequest> recent;
    QJsonObject selectedOwner = instance;
    quint64 revision = 0;
    QJsonObject proposal;
    QPushButton *finish = new QPushButton("Finish request…");
    QJsonArray pending, reminders;
    QHash<QString, QJsonObject> owners, tickets;
    QSet<QString> unresolved;
    QPushButton *dismiss = new QPushButton("Dismiss reminder…");
    QString authority;
    QListWidget *rows = new QListWidget;
    QLineEdit *id = new QLineEdit;
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *summary = new QLabel;
    QPushButton *limits = new QPushButton("Keeper limits…");
    QPushButton *reload = new QPushButton("Refresh list");
    QPushButton *read = new QPushButton("Read journal");
    QPushButton *inspect = new QPushButton("Inspect receipt");
    QPushButton *copy = new QPushButton("Copy ID");
    QPushButton *handoff = new QPushButton("Receipt request…");
    ListActivation activation{this, rows, read};
    VisibleChoice choice{rows, activation};
    QLabel *hint = choiceHint(rows);
    bool initialFocus = false;
    QWidget *reloadFocus = nullptr;
};
} // namespace

std::function<void()> watchReminders(QObject *owner, std::function<void(int, bool)> report)
{
    auto *watch = new PrivateWatch(owner, "reminders", {"reminders", "count"},
        [report = std::move(report)](const QJsonObject &data, bool armed) { report(data["count"].toInt(-1), armed); });
    return [watch] { watch->request(); };
}

void inspectOperations(QWidget *parent, const QJsonObject &instance, bool blocked, bool readOnly, const QList<LayoutRequest> &recent)
{
    new Operations(parent, instance, blocked, readOnly, recent);
}
