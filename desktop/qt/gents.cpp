#include "agent_rail.h"
#include "card_report.h"
#include "palette.h"
#include "fetch.h"
#include "focus_desk.h"
#include "guide.h"
#include "list_activation.h"
#include "visible_message.h"
#include "private_watch.h"
#include "question_delivery.h"
#include "request_marks.h"
#include "recovery.h"
#include "search.h"
#include "shelf.h"
#include "tree_place.h"
#include "visible_choice.h"

#include "filtered_tree.h"
#include <QApplication>
#include <QClipboard>
#include <QCheckBox>
#include <QComboBox>
#include <QCryptographicHash>
#include <QDateTime>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QKeyEvent>
#include "local_field.h"
#include <QShortcut>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRegularExpression>
#include <QSet>
#include <algorithm>
#include <type_traits>
#include <utility>
#include <QTreeWidget>
#include <QVBoxLayout>

QString gentsRepair(const QString &issue)
{
    if (issue == "not_configured")
        return "Not configured. Set GENTRIX_GENTS_RC8 and GENTRIX_GENTS_HOME for the Gentrix node. A plain terminal still works.";
    if (issue == "unsupported_build")
        return "Gents CLI missing or incompatible. Restore the supported Linux rc8 executable. No other installation was tried.";
    if (issue == "home_unavailable")
        return "The selected runtime home is missing or not private. Check its owner and permissions.";
    if (issue == "runtime_unavailable")
        return "Local Gents unavailable. Check the running node and client identity. Nothing was started or paired.";
    if (issue == "queue_changed")
        return "The queue changed during inspection. Refresh to see the current order. No old position was reused.";
    if (issue == "request_unavailable")
        return "The selected physical request or its text is unavailable. Refresh history and verify it in Gents.";
    if (issue == "tools_changed")
        return "The request changed while reading tool activity. Check the same request again for a fresh snapshot.";
    if (issue == "usage_changed")
        return "The request changed during the usage read. Check the same request again for a fresh snapshot.";
    if (issue == "reply_changed")
        return "The request changed while reading its output. Refresh history and check the same request again.";
    if (issue == "question_changed")
        return "The question changed or closed. Refresh and select an open question again.";
    if (issue == "identity_changed" || issue == "session_unavailable")
        return "Cannot verify this exact session. Check the runtime, agent and requester, then read sessions again. No replacement was opened.";
    if (issue == "busy" || issue == "timed_out")
        return "Gents reader busy or timed out. Retry when the local node is responsive.";
    if (issue == "unsupported")
        return "This Gentrix node does not support the requested Gents observation. No fallback was attempted.";
    if (issue == "limit")
        return "This response exceeded the read limit. No partial result is shown. Inspect it in Gents.";
    return "Could not verify this response. Check the original Gentrix node and Gents version.";
}

namespace {
QString noReply(const QString &selection)
{
    if (selection == "terminal_no_message") return "Gents recorded no final message.";
    if (selection == "absent") return "No output observed.";
    if (selection == "live" || selection == "settling" || selection == "published")
        return "Not final. Live and intermediate text is not shown.";
    if (selection == "loading") return "Final selection not available yet. Check again later.";
    if (selection == "retracted") return "Output was retracted.";
    if (selection == "retained_partial") return "Diagnostic fragment only. No selected message.";
    if (selection == "denied") return "Gents denied access to this output.";
    return "Could not verify a selected answer. Inspect the request in Gents.";
}

enum class RequestText { Input, Reply };

QLabel *requestOrigin(const QJsonObject &key)
{
    auto *label = new QLabel(visibleMessage("Local Gents · Session: " + key["scope"].toObject()["sessionId"].toString() +
        "\nRequest: " + key["requestId"].toString() + " · Created: " + key["createdAt"].toString() +
        "\nDocument: " + key["documentId"].toString()));
    label->setObjectName("gentsRequestOrigin");
    return label;
}

void readText(QWidget *owner, const QJsonObject &key, const QStringList &guard, RequestText field)
{
    auto *dialog = new QDialog(owner);
    const bool reply = field == RequestText::Reply;
    dialog->setWindowTitle(reply ? "Work · Private Gents reply" : "Work · Private Gents message");
    dialog->setObjectName(reply ? "gentsReply" : "gentsMessage");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->resize(760, 390);
    auto *box = new QVBoxLayout(dialog);
    auto *origin = requestOrigin(key);
    auto *status = new QLabel(reply ? "Checking the exact request and its selected output…"
                                    : "Checking the exact request and reading its private text…");
    status->setObjectName(reply ? "gentsReplyStatus" : "gentsMessageStatus");
    auto *body = new QPlainTextEdit;
    body->setObjectName(reply ? "gentsReplyBody" : "gentsMessageBody");
    body->setAccessibleName(reply ? "Private assistant text, read only" : "Private request text, read only");
    body->setReadOnly(true);
    body->setTabChangesFocus(true);
    auto *note = new QLabel(reply
        ? "Read-only snapshot of the assistant text selected by Gents. No reasoning, tool records or live stream. Links are plain text. This does not confirm task success."
        : "Stored input only. No reply, attachments or tool records. Control and direction marks are shown as code points. This is not proof of delivery.");
    for (auto *label : {origin, status, note}) {
        label->setWordWrap(true);
        label->setTextFormat(Qt::PlainText);
        label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        box->addWidget(label);
    }
    box->insertWidget(2, body, 1);
    auto *close = new QPushButton("Close");
    box->addWidget(close, 0, Qt::AlignRight);
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    dialog->open();
    const QStringList args{"gents", reply ? "reply" : "message", "--stdin"};
    fetch(dialog, args + guard, [key, reply, status, body](const QJsonObject &data) {
        const auto lifecycle = data["lifecycle"].toString();
        if (data["key"] != key || lifecycle.isEmpty() || (!reply && !data["content"].isString())) {
            status->setText(gentsRepair(data["refused"].toString()));
            return;
        }
        if (!reply) {
            const auto text = data["content"].toString();
            status->setText("Lifecycle after reading: " + lifecycle + " · "
                            + QString::number(text.toUtf8().size()) + " bytes · Read-only snapshot");
            body->setPlainText(visibleMessage(text));
            return;
        }
        const auto selection = data["selection"].toString();
        const auto message = data["message"].toObject();
        if (data["documentId"] != key["documentId"] || selection.isEmpty() ||
            (selection == "terminal_message" ? !message["content"].isString() || !message["partial"].isBool() ||
                !message["recovered"].isBool() || !message["sequence"].isDouble() || !message["createdAt"].isString()
                : !data["message"].isNull())) {
            status->setText(gentsRepair({}));
            return;
        }
        const auto label = selection == "terminal_message" ? QString("Selected assistant message")
            : QString("Output: ") + QString(selection).replace('_', ' ');
        const auto state = "Request: " + lifecycle + " · " + label + "\n";
        if (message.isEmpty()) {
            status->setText(state + noReply(selection));
            return;
        }
        const auto text = message["content"].toString();
        status->setText(state + (message["partial"].toBool() ? "Partial" : "Complete") +
            (message["recovered"].toBool() ? " · Recovered" : " · Execution") +
            " · Message #" + QString::number(message["sequence"].toInteger()) + " · " + message["createdAt"].toString() +
            (text.isEmpty() ? " · No visible text" : ""));
        body->setPlainText(visibleMessage(text));
    }, QJsonDocument(key).toJson(QJsonDocument::Compact));
}

QString identity(const QJsonObject &scope)
{
    return "Session: " + scope["sessionId"].toString() + "\nNode: " + scope["nodeDid"].toString() +
        "\nAgent: " + scope["agentDid"].toString() + "\nRequester: " + scope["requesterDid"].toString() +
        "\nInstallation: " + scope["installation"].toString() + "\nCreated: " + scope["createdAt"].toString();
}

QString recordedPlacement(const QJsonObject &link)
{
    const auto owner = link["target"].toObject()["instance"].toObject();
    return "Placement at review · Space: " + link["space"].toString() +
        "\nTab: " + link["tab"].toString() + " · Revision " + link["tabRevision"].toString() +
        "\nProject: " + link["project"].toString("Not bound") + "\nKeeper: " + owner["keeper"].toString() +
        "\nBoot: " + owner["boot"].toString();
}

QString linkDetails(const QJsonObject &link)
{
    const auto target = link["target"].toObject(), entry = link["entry"].toObject();
    return visibleMessage("task:" + link["task"].toString() + "\nPane: " + target["pane"].toString() +
        " · Occupant " + target["occupant"].toString() + "\nRun: " + target["run"].toString() +
        "\nAttempt: " + target["attempt"].toString() + "\n\n" + identity(entry["scope"].toObject()) +
        "\nRequest: " + entry["requestId"].toString() + " · " + entry["createdAt"].toString() +
        "\nDocument: " + entry["documentId"].toString() + "\n\n" + recordedPlacement(link) +
        "\nOperation: " + link["operation"].toString());
}

QStringList linkCommand(const QString &verb, const QString &task, const QJsonObject &target)
{
    return {"gents", verb, "task:" + task, "--target", QString::fromUtf8(QJsonDocument(target).toJson(QJsonDocument::Compact))};
}

class LinkReview final : public QDialog {
public:
    LinkReview(QWidget *parent, const Ticket &origin, const QStringList &guard, const QJsonObject &entry, const ReviewLog &record)
        : QDialog(parent)
    {
        setObjectName("gentsLinkReview");
        setWindowTitle("Review Gents history link");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(790, 605);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("Save one permanent private reference for this task? This is your choice of history, not proof "
                                "that the terminal started the conversation. No text, launch command or approval is saved.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *proof = new QPlainTextEdit;
        proof->setObjectName("gentsLinkProof");
        proof->setAccessibleName("Original task and selected Gents document");
        proof->setReadOnly(true);
        proof->setTabChangesFocus(true);
        box->addWidget(proof, 1);
        auto *status = new QLabel("Checking this physical request and the original pane…");
        status->setObjectName("gentsLinkStatus");
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        auto *cancel = new QPushButton("Cancel"), *save = new QPushButton("Save history link");
        cancel->setDefault(true);
        save->setObjectName("gentsLinkConfirm");
        save->setAutoDefault(false);
        save->setEnabled(false);
        bar->addStretch();
        bar->addWidget(cancel);
        bar->addWidget(save);
        box->addLayout(bar);
        connect(cancel, &QPushButton::clicked, this, &LinkReview::reject);
        open();
        cancel->setFocus();
        fetch(this, linkCommand("link-review", origin.task, origin.target) + guard,
              [this, origin, entry, record, proof, status, cancel, save](const QJsonObject &data) {
            const auto request = data["request"].toObject();
            const auto token = data["review"].toString();
            const auto issue = data["refused"].toString();
            if (request["entry"] != entry || request["task"] != origin.task || request["target"] != origin.target ||
                request["tab"] != origin.tab || request["tabRevision"] != origin.revision || request["space"] != origin.space ||
                request["operation"].toString().size() != 32 || token.size() != 64) {
                status->setText(issue == "conflict" ? "This task already has a history link. Nothing changed." :
                    issue == "stale" || !request.isEmpty() ? "The original task or placement changed. Reopen from that task. Nothing saved." :
                    "Cannot save a link. " + gentsRepair(issue));
                return;
            }
            proof->setPlainText(linkDetails(request));
            status->setText("Check both identities. Saving does not send a message, start a process or resume work.");
            save->setEnabled(true);
            activation.bind(save, [this, record, request, token, cancel, save, status] {
                busy = true;
                cancel->setEnabled(false);
                save->setEnabled(false);
                saveTaskReference(this, TaskReference::History, record, request, token, status, [this, cancel](bool) {
                    busy = false;
                    cancel->setText("Close");
                    cancel->setEnabled(true);
                    if (QApplication::activeModalWidget() == this) cancel->setFocus();
                });
            });
        }, QJsonDocument(entry).toJson(QJsonDocument::Compact));
    }
private:
    void reject() override { if (!busy) QDialog::reject(); }
    ButtonActivation activation{this};
    bool busy = false;
};

QString usageDetail(const QJsonObject &call)
{
    const auto value = [&](const char *field) { return visibleMessage(call[field].toString("Unknown")); };
    return "Model: " + value("model") + "\nBackend: " + value("backendId") + "\nProfile: " + value("profileId") +
        "\nCall: " + value("callId") + " · Document: " + value("documentId") +
        "\nQueued: " + value("queuedAt") + "\nStarted: " + value("startedAt") + "\nEnded: " + value("endedAt") +
        "\n\nInput includes cache reads: " + value("cacheRead") + " · Cache writes: " + value("cacheWrite") +
        "\nOutput includes reasoning tokens: " + value("reasoning") + " · Provider total: " + value("providerTotal") +
        "\nLimit used: " + value("limitUsed") + " · Limit tokens: " + value("limitTokens") +
        " · Window (minutes): " + value("limitMinutes") + "\nLimit resets: " + value("limitResetsAt");
}

QString toolDetail(const QJsonObject &tool)
{
    const auto value = [&](const char *field) { return visibleMessage(tool[field].toString("Unknown")); };
    return "Tool: " + value("name") + " · Message sequence: " + value("sequence") +
        "\nTool document: " + value("documentId") + "\nCall ID: " + value("callId") +
        "\n\nStatus: " + value("status") + " · Lifecycle: " + value("lifecycle") + " · Mode: " + value("awaitMode") +
        "\nFailure class: " + value("failureClass") + "\nStarted: " + value("startedAt") +
        "\nCompleted: " + value("completedAt") + "\nDeadline: " + value("deadlineAt");
}

enum class Activity { Usage, Tools };

void showActivity(QWidget *parent, const QJsonObject &key, const QStringList &guard, Activity kind)
{
    const bool tools = kind == Activity::Tools;
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setObjectName(tools ? "gentsTools" : "gentsUsage");
    dialog->setWindowTitle(tools ? "Work · Gents tool activity" : "Work · Gents request usage");
    dialog->resize(920, 585);
    auto *layout = new QVBoxLayout(dialog);
    auto *origin = requestOrigin(key);
    auto *status = new QLabel(tools ? "Checking the request and reading tool records…" : "Checking the request and reading call counters…");
    status->setObjectName(tools ? "gentsToolsStatus" : "gentsUsageStatus");
    for (auto *label : {origin, status}) {
        label->setTextFormat(Qt::PlainText);
        label->setWordWrap(true);
        label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        layout->addWidget(label);
    }
    auto *calls = new QTreeWidget;
    calls->setObjectName(tools ? "gentsToolRows" : "gentsCalls");
    calls->setAccessibleName(tools ? "Tool documents by message sequence. Select a record for IDs and timing."
                                   : "Inference calls in queue time order. Select a call for source, token subsets and limits.");
    calls->setRootIsDecorated(false);
    if (tools)
        calls->setHeaderLabels({"Sequence", "Tool", "Status", "Lifecycle", "Mode", "Failure class", "Started"});
    else
        calls->setHeaderLabels({"Sequence", "Attempt", "Kind", "State", "Coverage", "Input", "Output", "Model"});
    calls->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    layout->addWidget(calls, 1);
    auto *details = new QPlainTextEdit;
    details->setObjectName(tools ? "gentsToolDetails" : "gentsCallDetails");
    details->setReadOnly(true);
    details->setTabChangesFocus(true);
    details->setAccessibleName(tools ? "Selected tool identity, recorded state and timing" : "Selected model call and reported provider counters");
    layout->addWidget(details, 2);
    QObject::connect(calls, &QTreeWidget::currentItemChanged, details, [details, tools](QTreeWidgetItem *item) {
        const auto describe = tools ? toolDetail : usageDetail;
        details->setPlainText(item ? describe(item->data(0, Qt::UserRole).toJsonObject()) : QString());
    });
    auto *note = new QLabel(tools
        ? "Recorded state, not a live process check or proof of success. No arguments, commands or output. Close and reopen to refresh."
        : "One request, not a session bill. Input plus output counts each observed call once. "
        "Provider totals and limit windows are separate. Price, account and payer are unknown. Close and reopen to refresh.");
    note->setWordWrap(true);
    layout->addWidget(note);
    auto *close = new QPushButton("Close");
    layout->addWidget(close, 0, Qt::AlignRight);
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    dialog->open();
    const QStringList args{"gents", tools ? "tools" : "usage", "--stdin"};
    fetch(dialog, args + guard, [key, status, calls, tools](const QJsonObject &data) {
        const auto records = data[tools ? "tools" : "calls"];
        bool valid = false;
        const auto observed = data["observedUnixMs"].toString().toLongLong(&valid);
        if (data["key"] != key || data["documentId"] != key["documentId"] || !valid || observed <= 0 ||
            data["lifecycle"].toString().isEmpty() || !records.isArray()) {
            status->setText(gentsRepair(data["refused"].toString()));
            return;
        }
        const auto rows = records.toArray();
        const QStringList columns = tools
            ? QStringList{"sequence", "name", "status", "lifecycle", "awaitMode", "failureClass", "startedAt"}
            : QStringList{"sequence", "attempt", "kind", "state", "coverage", "input", "output", "model"};
        for (const auto &value : rows) {
            const auto call = value.toObject();
            QStringList fields;
            for (const auto &field : columns)
                fields << visibleMessage(call[field].toString("Unknown"));
            auto *row = new QTreeWidgetItem(calls, fields);
            row->setData(0, Qt::UserRole, call);
        }
        const auto when = QDateTime::fromMSecsSinceEpoch(observed).toUTC().toString(Qt::ISODateWithMs);
        const auto summary = tools
            ? (rows.isEmpty() ? QString("No tool records observed.") : QString("Tool records: %1.").arg(rows.size()))
            : (rows.isEmpty() ? QString("No calls observed.") : QString("Calls: %1.").arg(rows.size())) +
                " Input + output tokens: " + data["observedTokens"].toString("Unknown");
        status->setText("Observed: " + when + " · Request: " + data["lifecycle"].toString() + "\n" + summary);
        if (!rows.isEmpty()) {
            calls->setCurrentItem(calls->topLevelItem(0));
            calls->setFocus();
        }
    }, QJsonDocument(key).toJson(QJsonDocument::Compact));
}

// Single-document readers never consult the current session selection or
// substitute the newest request. Every kind of evidence is a separate read.
class RequestReaders final : public QWidget {
public:
    RequestReaders(QDialog *dialog, const QStringList &guard, bool response = false)
        : activation(dialog)
    {
        auto *bar = new QHBoxLayout(this);
        bar->setContentsMargins(0, 0, 0, 0);
        auto add = [&](const QString &title, const QString &name, auto field) {
            auto *button = new QPushButton(title);
            button->setAutoDefault(false);
            button->setObjectName(name);
            bar->addWidget(button);
            activation.bind(button, [this, dialog, guard, field] {
                if constexpr (std::is_same_v<decltype(field), RequestText>)
                    readText(dialog, key, guard, field);
                else
                    showActivity(dialog, key, guard, field);
            });
        };
        add(response ? "Read private response" : "Read private message", response ? "gentsWinningInput" : "gentsReadMessage", RequestText::Input);
        add(response ? "Read assistant reply" : "Read private reply", response ? "gentsWinningOutput" : "gentsReadReply", RequestText::Reply);
        add("Request usage…", response ? "gentsWinningUsage" : "gentsReadUsage", Activity::Usage);
        add("Tool activity…", response ? "gentsWinningTools" : "gentsReadTools", Activity::Tools);
        bar->addStretch();
        setEnabled(false);
    }

    void select(const QJsonObject &entry)
    {
        activation.cancel();
        key = entry;
        setEnabled(!key.isEmpty());
    }

private:
    ButtonActivation activation;
    QJsonObject key;
};

// Derive spoken metadata from the current cells, not a cached selection or
// a private message. A filtered rank is not a new issuer queue position.
class GentsRows final : public FilteredTree {
public:
    enum Kind { Session, History, Pending, Inbox, Question, Gathered };

    QTreeWidgetItem *append(Kind kind, const QStringList &cells = {}) { return new Row(this, kind, cells); }

    int publish()
    {
        shown = 0;
        for (int i = 0; i < topLevelItemCount(); ++i) {
            auto *row = static_cast<Row *>(topLevelItem(i));
            row->number = row->isHidden() ? 0 : ++shown;
        }
        publishOrder();
        return shown;
    }

private:
    int shown = 0;
    struct Row final : QTreeWidgetItem {
        Row(GentsRows *tree, Kind kind, const QStringList &cells) : QTreeWidgetItem(tree, cells), kind(kind) {}
        int number = 0;
        const Kind kind;

        QVariant data(int column, int role) const override
        {
            if (role != Qt::AccessibleDescriptionRole || (column && treeWidget()->header()->visualIndex(column) != 0))
                return QTreeWidgetItem::data(column, role);
            if (!number || isHidden()) return {};
            const auto position = QString(" %1 of %2 · ").arg(number).arg(static_cast<GentsRows *>(treeWidget())->shown);
            switch (kind) {
            case Session:
                return "Session" + position + text(1) + " · Agent: " + text(2) + " · Requester: " +
                       visibleMessage(data(0, Qt::UserRole).toJsonObject()["requesterDid"].toString()) + " · Created: " + text(4);
            case Gathered:
                return "Read-only session" + position + text(1) + " · Agent: " + text(2) + " · Requests: " + text(3) +
                       " · Source: " + text(4) + " · Needs you at check: " + text(5) +
                       (text(6).isEmpty() ? QString() : " · Focus: " + text(6));
            case History:
                return (text(RequestMarks::State) == "Saved" ? "Linked request" : "Request") + position + text(1) +
                       (text(RequestMarks::State).isEmpty() ? QString() : " · " + text(RequestMarks::State)) +
                       " · ID: " + text(4) + " · Document: " + text(RequestMarks::Document);
            case Pending:
                return "Pending" + position + "Queue position: " + text(1) + " · Group: " + text(2) +
                       " · Request: " + text(4) + " · Document: " + text(3);
            case Inbox:
                return "Question" + position + text(4) + " · Deadline: " + text(2) + " · Document: " + text(3);
            case Question:
                return "Question" + position + text(5) + " · Deadline: " + text(2) + " · Document: " + text(0);
            }
            return {};
        }
    };
};

// Only the metadata already in this snapshot is searchable. A current
// keyboard index is not evidence of a selection (e.g. after Ctrl+click).
class GentsFind final : public QWidget {
public:
    GentsFind(GentsRows *tree, QPushButton *refresh, QLabel *hint, const QString &name, const QString &prompt)
        : rows(tree), refresh(refresh)
    {
        auto *bar = new QHBoxLayout(this);
        bar->setContentsMargins(0, 0, 0, 0);
        query->setObjectName(name + "Find");
        query->setAccessibleName(prompt + ", metadata only");
        query->setPlaceholderText(prompt + " · Ctrl+F");
        refresh->setToolTip("F5 from the filter or list · Refresh metadata only");
        query->setClearButtonEnabled(true);
        query->setMaxLength(256);
        query->installEventFilter(this);
        rows->installEventFilter(this);
        bar->addWidget(query, 1);
        matches->setObjectName(name + "Matches");
        bar->addWidget(matches);
        bar->addWidget(hint);
        connect(query, &QLineEdit::textChanged, hint, &QLabel::clear);
        connect(refresh, &QPushButton::clicked, hint, &QLabel::clear);
        new QShortcut(QKeySequence::Find, this, [this] { query->setFocus(); query->selectAll(); });
        connect(query, &QLineEdit::textChanged, this, [this] {
            blurred.reset();
            apply();
            if (changed) changed();
        });
    }

    std::function<bool(QTreeWidgetItem *)> includes;
    std::function<void()> changed;
    bool filtered() const { return !query->text().trimmed().isEmpty(); }
    void resetCount() { matches->clear(); }

    InboxReading reading(const QJsonObject &question) const
    {
        const auto range = !query->hasFocus() && blurred ? *blurred : SearchFilter::QueryRange::capture(query);
        return {{}, question, query->text(), range, TreePlace::capture(rows)};
    }

    void restore(const InboxReading &point)
    {
        const QSignalBlocker block(query);
        query->setText(point.query);
        point.range.restore(query);
        blurred = point.range;
    }

    QTreeWidgetItem *selected() const
    {
        auto *row = rows->currentItem();
        return row && row->isSelected() && !row->isHidden() ? row : nullptr;
    }

    void apply()
    {
        const auto term = query->text().trimmed();
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            bool show = term.isEmpty();
            if (!show) {
                const auto route = row->data(0, Qt::UserRole + 1);
                if (route.isValid()) show = route.toString().contains(term, Qt::CaseInsensitive);
                else for (int column = 0; !show && column < rows->columnCount(); ++column)
                    show = row->text(column).contains(term, Qt::CaseInsensitive);
            }
            if (show && includes) show = includes(row);
            if (!show && row == rows->currentItem()) rows->setCurrentItem(nullptr);
            row->setHidden(!show);
        }
        const int visible = rows->publish();
        matches->setText(term.isEmpty() ? QString() : QString("Showing %1 of %2").arg(visible).arg(rows->topLevelItemCount()));
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (event->type() == QEvent::InputMethod)
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        if (object == query && event->type() == QEvent::FocusOut) blurred = SearchFilter::QueryRange::capture(query);
        if (event->type() == QEvent::FocusOut || event->type() == QEvent::Hide) composing = false;
        if (event->type() != QEvent::KeyPress || composing || !isEnabled()) return false;
        const auto *key = static_cast<QKeyEvent *>(event);
        if ((key->modifiers() & ~Qt::KeypadModifier) || layoutCommit(*key)) return false;
        if (key->key() == Qt::Key_F5) {
            if (!key->isAutoRepeat()) refresh->click();
            return true;
        }
        if (key->key() == Qt::Key_Escape && !query->text().isEmpty()) {
            query->clear();
            return true;
        }
        // QTreeView can start at row zero for End with no current index.
        // Select the actual visible endpoint, never a filtered-out neighbor.
        const bool edge = object == rows && (key->key() == Qt::Key_Home || key->key() == Qt::Key_End);
        if (!edge && (object != query || (key->key() != Qt::Key_Return && key->key() != Qt::Key_Enter && key->key() != Qt::Key_Down)))
            return false;
        auto *row = edge ? nullptr : selected();
        const int count = rows->topLevelItemCount();
        for (int i = 0; !row && i < count; ++i) {
            auto *candidate = rows->topLevelItem(key->key() == Qt::Key_End ? count - 1 - i : i);
            if (!candidate->isHidden()) row = candidate;
        }
        if (row) {
            rows->setCurrentItem(row, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
            rows->scrollToItem(row);
            focusListSelection(rows);
        }
        return true;
    }

    GentsRows *rows;
    QPushButton *refresh;
    bool composing = false;
    std::optional<SearchFilter::QueryRange> blurred;
    QLineEdit *query = new LocalField;
    QLabel *matches = new QLabel;
};

FocusDesk *windowFocus(QWidget *parent)
{
    while (parent->parentWidget()) parent = parent->parentWidget();
    return parent->findChild<FocusDesk *>();
}

// A temporary comparison of existing native sessions. The frozen source
// set belongs to the opening gesture. A refresh can replace observations,
// never the selected identities, local drafts or task return points.
class Gather final : public QDialog {
public:
    enum Source { Originals, Inventory };

    static QPushButton *inventoryButton(QWidget *parent, const QJsonObject &owner, const LinkedPreview &preview,
                                        ButtonActivation &activation)
    {
        auto *all = new QPushButton("Gather all sessions…");
        all->setObjectName("gatherAllSessions");
        all->setAutoDefault(false);
        all->setToolTip("Compare all sessions listed by local Gents, across projects. This is a separate set, not a replacement for your selection.");
        activation.bind(all, [parent, owner, preview] { new Gather(parent, owner, {}, false, preview, Inventory); });
        return all;
    }

    Gather(QWidget *parent, const QJsonObject &instance, QList<GatherSession> sessions, bool counted,
           const LinkedPreview &preview, Source source = Originals)
        : QDialog(parent), entries(std::move(sessions)), counted(counted), owner(instance)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("sessionGather");
        setWindowTitle(source == Inventory ? "Gather · All local Gents sessions · Read only" : "Gather · Local Gents · Read only");
        loadingSet = source == Inventory;
        resize(960, 540);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QHBoxLayout;
        summary->setObjectName("gatherSummary");
        summary->setWordWrap(true);
        scope->addWidget(summary, 1);
        if (source == Originals) {
            all = inventoryButton(this, owner, preview, activation);
            scope->addWidget(all);
        } else {
            sampleQuestions = new QPushButton("Check questions");
            sampleQuestions->setObjectName("gatherCheckQuestions");
            sampleQuestions->setToolTip("Check active question counts for this listing once. Excludes snoozed revisions. No private text or delivery subscription.");
            sampleQuestions->setAutoDefault(false);
            scope->addWidget(sampleQuestions);
            activation.bind(sampleQuestions, [this] { checkQuestions(); });
        }
        if (counted || sampleQuestions) {
            questions = new QPushButton("Matching questions…");
            if (!counted) questions->hide();
            questions->setObjectName("gatherQuestions");
            questions->setAutoDefault(false);
            questions->setToolTip("Check the distinct questions counted for visible sessions. Use Chosen only to restrict the set. No private text opens.");
            scope->addWidget(questions);
            activation.bind(questions, [this, preview] {
                showCountedQuestions(this, owner, preview, "the visible Gather sessions", matchingQuestions);
            });
        }
        box->addLayout(scope);
        if (sampleQuestions) {
            questionNote = new QLabel;
            questionNote->setObjectName("gatherQuestionStatus");
            questionNote->setWordWrap(true);
            questionNote->hide();
            box->addWidget(questionNote);
        }
        auto *filter = new QHBoxLayout;
        auto *hint = choiceHint(rows);
        find = new GentsFind(rows, refresh, hint, "gather", "Filter sessions, origins or state");
        filter->addWidget(find, 1);
        chosen->setObjectName("gatherChosen");
        waiting->setObjectName("gatherWaiting");
        if (!counted) waiting->hide();
        filter->addWidget(chosen);
        filter->addWidget(waiting);
        box->addLayout(filter);
        rows->setObjectName("gatherRows");
        rows->setAccessibleName("Read-only native sessions · Space selects for comparison");
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHeaderLabels({"Session", "State", "Agent", "Requests", "Origin at open", "Needs you", "Focus"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        for (int i : {0, 4}) rows->header()->setSectionResizeMode(i, QHeaderView::Stretch);
        rows->setColumnHidden(5, !counted);
        box->addWidget(rows, 2);
        auto *paths = new QHBoxLayout;
        path->setObjectName("gatherPath");
        if (!preview) path->hide();
        path->setEnabled(false);
        path->setAccessibleName("Original to preview · Location at open");
        path->setPlaceholderText("Choose an original…");
        path->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        path->setMinimumContentsLength(14);
        paths->addWidget(path, 1);
        original->setObjectName("gatherPreview");
        if (!preview) original->hide();
        original->setEnabled(false);
        original->setAutoDefault(false);
        original->setToolTip("Check the current location of the original. Only Jump leaves the comparison.");
        paths->addWidget(original);
        box->addLayout(paths);
        connect(path, &QComboBox::currentIndexChanged, this, [this](int index) {
            activation.cancel();
            original->setEnabled(index >= 0);
        });
        choice.bind(original, hint, [this, preview] {
            auto *row = find->selected();
            if (!row || path->currentIndex() < 0) return;
            const auto &item = entry(row);
            const auto &link = item.origins.at(path->currentIndex()).link;
            if (link.isEmpty()) showSessionTasks(this, owner, item.scope, preview);
            else preview.open(this, link, {});
        });
        detail->setObjectName("gatherOrigin");
        detail->setAccessibleName("Original session identity and sources at open");
        detail->setPlaceholderText("Select a row for its full identity and origins. Links are return points, not proof a shell runs an agent.");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        box->addWidget(detail, 1);
        status->setObjectName("gatherStatus");
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        auto *note = new QLabel("Space selects for comparison · Refresh checks the same identities, not new links or questions.");
        note->setWordWrap(true);
        bar->addWidget(note, 1);
        auto *release = new QPushButton("Release");
        release->setObjectName("gatherRelease");
        focus = windowFocus(parent);
        if (focus) {
            connect(focus, &FocusDesk::countChanged, this, &Gather::membership);
            keep = new QPushButton;
            keep->setObjectName("gatherKeep");
            keep->setAutoDefault(false);
            keep->setToolTip("Keep the checked sessions shown here as read-only links in this window. Existing views keep their place.");
            bar->addWidget(keep);
            activation.bind(keep, [this] {
                QList<GatherSession> chosen;
                for (int i = 0; i < entries.size(); ++i) {
                    const auto *row = rows->topLevelItem(i);
                    if (!row->isHidden() && row->checkState(0) == Qt::Checked) chosen.append(entries.at(i));
                }
                const int added = focus->keep(chosen);
                receipt->setText(QString("Focus · %1 added · %2 already linked. ").arg(added).arg(chosen.size() - added) +
                    (focus->isVisible() ? "Close the open dialogs to return to Focus." : "Close the open dialogs, then open Focus in the header."));
                receipt->show();
                announce(receipt, receipt->text());
            });
            receipt = new QLabel;
            receipt->setObjectName("gatherReceipt");
            receipt->setWordWrap(true);
            receipt->hide();
            box->addWidget(receipt);
        } else rows->setColumnHidden(6, true);
        populate();
        refresh->setObjectName("gatherRefresh");
        for (auto *button : {refresh, release}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        box->addLayout(bar);
        find->includes = [this](QTreeWidgetItem *row) {
            return (!chosen->isChecked() || row->checkState(0) == Qt::Checked) &&
                   (!waiting->isChecked() || !entry(row).questions.isEmpty());
        };
        find->changed = [this] { describe(); };
        for (auto *button : {chosen, waiting}) connect(button, &QCheckBox::toggled, this, [this] { project(); });
        connect(rows, &QTreeWidget::itemChanged, this, [this] {
            // Checking a row changes its visible slot only under Chosen only.
            // Keep the reader's current cell alive for ordinary Space toggles.
            if (chosen->isChecked()) project();
            else describe();
        });
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Gather::describe);
        connect(refresh, &QPushButton::clicked, this, &Gather::check);
        connect(release, &QPushButton::clicked, this, &QDialog::reject);
        rows->setFocus();
        open();
        project();
        check();
    }

private:
    void membership()
    {
        const QSignalBlocker block(rows);
        for (int i = 0; i < entries.size(); ++i)
            rows->topLevelItem(i)->setText(6, focus->contains(entries[i].scope) ? "Kept" : "Not linked");
    }

    void populate()
    {
        for (const auto &entry : std::as_const(entries)) {
            const auto first = entry.origins.first().path.section('\n', 0, 0);
            auto *row = rows->append(GentsRows::Gathered, {entry.scope["sessionId"].toString(), "Checking…", "Unknown", "—",
                visibleMessage(entry.origins.size() == 1 ? first : QString("%1 origins · ").arg(entry.origins.size()) + first),
                counted ? QString::number(entry.questions.size()) : QString("Not checked")});
            row->setData(0, Qt::UserRole, entry.scope);
            const auto route = entry.description();
            row->setData(0, Qt::UserRole + 2, route);
            row->setData(0, Qt::UserRole + 1, route);
            row->setCheckState(0, Qt::Unchecked);
        }
        if (focus) membership();
    }

    const GatherSession &entry(QTreeWidgetItem *row) const
    {
        return entries.at(rows->indexOfTopLevelItem(row));
    }

    void describe()
    {
        activation.cancel();
        auto *row = find->selected();
        if (row != reading) {
            reading = row;
            path->clear();
            if (row) {
                const auto &item = entry(row);
                item.fillPaths(path);
                original->setText(item.origins.first().link.isEmpty() ? "Saved tasks…" : "Preview original…");
                detail->setPlainText(visibleMessage(row->data(0, Qt::UserRole + 2).toString()));
            } else {
                original->setText("Preview original…");
                detail->clear();
            }
            original->setEnabled(path->currentIndex() >= 0);
            path->setEnabled(path->count() > 1);
        }
        int visible = 0, selected = 0, eligible = 0;
        matchingQuestions.clear();
        for (int i = 0; i < entries.size(); ++i) {
            const auto *item = rows->topLevelItem(i);
            const bool checked = item->checkState(0) == Qt::Checked;
            selected += checked;
            if (item->isHidden()) continue;
            ++visible;
            eligible += checked;
            if (counted) matchingQuestions.unite(entries[i].questions);
        }
        chosen->setText(QString("Chosen only · %1").arg(selected));
        if (keep) {
            keep->setEnabled(eligible > 0 && !checkingQuestions);
            keep->setText(QString("Add to Focus · %1").arg(eligible));
        }
        if (entries.isEmpty()) {
            summary->setText(loadingSet ? "All local sessions · No verified listing yet." :
                "No sessions at first check. Release and reopen Gather all sessions to check for new ones.");
            return;
        }
        summary->setText(QString("Read only · Local · %1 of %2 sessions").arg(visible).arg(entries.size()) +
            (counted ? QString(" · Distinct questions at check: %1").arg(matchingQuestions.size()) : " · Questions not checked") +
            (visible ? QString() : " · No matches. Clear the filters to see all sources."));
        if (questions) {
            questions->setEnabled(!checkingQuestions && !matchingQuestions.isEmpty());
            questions->setAccessibleDescription(summary->text());
        }
    }

    void project()
    {
        const QSignalBlocker block(rows);
        if (!counted && !waiting->isChecked()) waiting->hide();
        find->apply();
        describe();
    }

    void checkQuestions()
    {
        activation.cancel();
        checkingQuestions = true;
        refresh->setEnabled(false);
        sampleQuestions->setEnabled(false);
        questions->setEnabled(false);
        if (keep) keep->setEnabled(false);
        questionNote->setText("Checking active questions once. Previous counts are not live.");
        questionNote->show();
        fetch(this, {"gents", "inbox", "--delivery", "--by-session", "--instance", owner["boot"].toString(), owner["keeper"].toString()},
              [this](const QJsonObject &data) {
            const auto sample = DeliverySample::parse(data, owner, true, DeliverySample::sourceFor(entries.first().scope));
            const auto top = TreePlace::capture(rows);
            const QSignalBlocker block(rows);
            counted = sample.verified;
            int outside = sample.active.size();
            for (int i = 0; i < entries.size(); ++i) {
                auto &entry = entries[i];
                const auto group = sample.matches.constFind(AgentRail::sessionKey(entry.scope));
                entry.questions = group == sample.matches.cend() ? QSet<QString>{} : group->keys;
                outside -= entry.questions.size();
                rows->topLevelItem(i)->setText(5, counted ? QString::number(entry.questions.size()) : "Unknown");
            }
            questionNote->setText(counted ? QString("Questions at %1 UTC · %2 active outside this listing · %3 snoozed across local Gents")
                    .arg(QDateTime::currentDateTimeUtc().toString("HH:mm:ss")).arg(outside).arg(sample.snoozed) :
                sample.replaced ? "Questions unknown. Gents identity changed. Release and reopen to check the new listing." :
                    "Questions unknown. Check local Gents and snoozes, then retry.");
            // A failed check must never broaden a Needs you selection.
            waiting->setVisible(counted || waiting->isChecked());
            questions->setVisible(counted);
            rows->setColumnHidden(5, !counted);
            checkingQuestions = false;
            refresh->setEnabled(true);
            sampleQuestions->setEnabled(true);
            project();
            top.restore(rows);
            announce(questionNote, questionNote->text());
        });
    }

    void check()
    {
        refresh->setEnabled(false);
        if (sampleQuestions) sampleQuestions->setEnabled(false);
        if (all) all->setEnabled(false);
        status->setText("Checking the local Gents session list · Previous observations are not live status.");
        activation.cancel();
        readGentsSessions(this, owner, [this](const SessionSample &sample) {
            const auto top = TreePlace::capture(rows);
            const QSignalBlocker block(rows);
            if (loadingSet && sample.verified) {
                loadingSet = false;
                entries.reserve(sample.sessions.size());
                for (const auto &record : sample.sessions) {
                    const auto scope = record.toObject()["scope"].toObject();
                    entries.append(GatherSession{scope, {{"Local Gents / Listed at " + sample.when, {}}}, {}});
                }
                populate();
            }
            if (all) all->setEnabled(true);
            if (sampleQuestions) sampleQuestions->setEnabled(!entries.isEmpty());
            int found = 0;
            for (int i = 0; i < entries.size(); ++i) {
                auto *row = rows->topLevelItem(i);
                const auto &source = entries[i];
                const auto session = sample.session(source.scope);
                found += sample.listed.contains(source.scope);
                row->setText(1, session.state);
                row->setText(2, session.agent);
                row->setText(3, session.requests);
                row->setData(0, Qt::UserRole + 1, row->data(0, Qt::UserRole + 2).toString() + "\n" + row->text(1) + "\n" + row->text(2));
            }
            project();
            top.restore(rows);
            refresh->setEnabled(true);
            status->setText(sample.verified ? QString("Listed at %1: %2 of %3 · Agent readiness is not session activity.")
                .arg(sample.when).arg(found).arg(entries.size()) : sample.error);
        });
    }

    QList<GatherSession> entries;
    bool counted, loadingSet, checkingQuestions = false;
    QPushButton *sampleQuestions = nullptr;
    QLabel *questionNote = nullptr;
    FocusDesk *focus = nullptr;
    QPushButton *all = nullptr;
    const QJsonObject owner;
    GentsRows *rows = new GentsRows;
    ButtonActivation activation{this};
    VisibleChoice choice{rows, activation};
    QTreeWidgetItem *reading = nullptr;
    QComboBox *path = new QComboBox;
    QPushButton *original = new QPushButton("Preview original…");
    QPushButton *keep = nullptr;
    QPushButton *questions = nullptr;
    QSet<QString> matchingQuestions;
    QLabel *receipt = nullptr;
    GentsFind *find;
    QLabel *summary = new QLabel, *status = new QLabel;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QCheckBox *chosen = new QCheckBox, *waiting = new QCheckBox("Needs you");
    QPushButton *refresh = new QPushButton("Refresh");
};

class Requests final : public QDialog {
public:
    enum View { History, Queue, Linked };
    Requests(QWidget *parent, const QJsonObject &instance, const QJsonObject &source, View view, bool writable,
             const Ticket &origin = {}, const ReviewLog &record = {}, std::function<void(const QJsonObject &)> pick = {})
        : QDialog(parent), instance(instance), scope(view == Linked ? source["scope"].toObject() : source),
          queued(view == Queue), record(record),
          guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()},
          args(QStringList{"gents", queued ? "queue" : "updates", "--stdin"} + guard)
    {
        setWindowTitle(pick ? "Session Map · Choose a physical request" :
                       view == Linked ? "Linked request · Gents history · Read only" :
                       queued ? "Work · Pending Gents queue" : "Work · Physical Gents requests");
        setObjectName(queued ? "gentsQueue" : "gentsRequests");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(910, 440);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("Session: " + scope["sessionId"].toString() +
            (pick ? "\nChoose one request to bookmark. Only metadata is shown. No message opened or update marked."
             : view == Linked ? "\nSaved marks the linked request. No conversation resumed, messages read or updates marked."
             : queued ? "\nPending user messages in Gents order. Groups show compatible neighbors. Running turns and approvals are excluded."
                    : " · Newest requests first, not queue order\nUpdates count unread activity in this snapshot. Marking one doesn’t answer a question or read a message."));
        note->setTextFormat(Qt::PlainText);
        note->setWordWrap(true);
        box->addWidget(note);
        auto *hint = choiceHint(rows);
        find = new GentsFind(rows, refresh, hint, "gentsRequest", queued ? "Find position, group, date, document or request ID" : "Find request ID, date, lifecycle, admission or origin");
        find->changed = [this] {
            // Never carry a choice made in a partial order into a move.
            if (earlier) rows->setCurrentItem(nullptr);
            controls();
        };
        box->addWidget(find);
        rows->setObjectName("gentsRequestRows");
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setAccessibleName(queued ? "Pending user messages in native queue order" : "Physical requests for this exact session");
        rows->setRootIsDecorated(false);
        if (queued) {
            rows->setHeaderLabels({"Created", "Position", "Group", "Document ID", "Request ID"});
            rows->header()->moveSection(1, 0);
            rows->header()->moveSection(2, 1);
        } else {
            rows->setHeaderLabels({"Created", "Lifecycle", "Admission", "Origin", "Request ID", "Claimed", "Retries", "Update", "Finished", "Document ID"});
            if (pick) rows->hideColumn(RequestMarks::State);
            else rows->header()->moveSection(RequestMarks::State, 0);
        }
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        auto *selection = new QHBoxLayout;
        target->setObjectName("gentsRequestTarget");
        target->setAccessibleName("Selected physical request for all actions");
        target->setReadOnly(true);
        target->setPlaceholderText("No request selected");
        selection->addWidget(new QLabel("Selected request"));
        selection->addWidget(target, 1);
        reveal->setObjectName("gentsRevealRequest");
        reveal->setAutoDefault(false);
        reveal->setToolTip("Return to the selected request in this snapshot. No message text is read.");
        selection->addWidget(reveal);
        if (view == Linked) {
            saved = QStringList{source["requestId"].toString(), source["createdAt"].toString(), source["documentId"].toString()};
            rows->headerItem()->setText(RequestMarks::State, "Link");
            returnToLink = new QPushButton("Show linked");
            returnToLink->setObjectName("gentsShowLinked");
            returnToLink->setAutoDefault(false);
            returnToLink->setToolTip("Select the saved document in this history. Clear the filter if it is hidden.");
            selection->addWidget(returnToLink);
            activation.bind(returnToLink, [this] {
                rows->setCurrentItem(linkedRow, RequestMarks::State, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
                rows->scrollTo(rows->indexFromItem(linkedRow, RequestMarks::State), QAbstractItemView::PositionAtCenter);
                focusListSelection(rows);
            });
        }
        if (!pick && view == History && writable && record && !origin.task.isEmpty()) {
            link = new QPushButton("Link to task…");
            link->setObjectName("gentsLink");
            link->setAutoDefault(false);
            link->setEnabled(false);
            link->setToolTip("Review a private reference from task:" + origin.task + " to this request. No message sent.");
            selection->addWidget(link);
            choice.bind(link, hint, [this, origin] {
                if (const auto *row = find->selected())
                    new LinkReview(this, origin, guard, physicalKey(row), this->record);
            });
        }
        box->addLayout(selection);
        activation.bind(reveal, [this] {
            if (auto *row = find->selected()) {
                rows->scrollTo(rows->indexFromItem(row, 4), QAbstractItemView::PositionAtCenter);
                focusListSelection(rows);
            }
        });
        if (!pick && view == History) {
            marks = new RequestMarks(rows, hint, guard, [this](bool active) {
                writing = active;
                rows->setEnabled(!active);
                refresh->setEnabled(!active);
                close->setEnabled(!active);
                controls();
            });
            box->addWidget(marks);
        }
        status->setObjectName("gentsRequestStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        if (queued && writable && record) {
            outcome = new QLabel;
            outcome->setObjectName("gentsMoveOutcome");
            outcome->setTextFormat(Qt::PlainText);
            outcome->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
            outcome->setWordWrap(true);
            outcome->hide();
            box->addWidget(outcome);
            earlier = new QPushButton("Move earlier…");
            later = new QPushButton("Move later…");
            earlier->setObjectName("gentsEarlier");
            later->setObjectName("gentsLater");
            for (auto *button : {earlier, later}) {
                button->setAutoDefault(false);
                button->hide();
                bar->addWidget(button);
            }
            choice.bind(earlier, hint, [this] { review(-1); });
            choice.bind(later, hint, [this] { review(1); });
        }
        bar->addStretch();
        refresh->setObjectName("gentsRequestRefresh");
        primary->setObjectName(pick ? "gentsUseRequest" : "gentsReadMessage");
        primary->setText(pick ? "Review bookmark…" : "Read private message");
        primary->setEnabled(false);
        if (!queued && !pick) {
            const auto activity = [this, bar, hint](const QString &label, const QString &name, Activity kind) {
                auto *button = new QPushButton(label);
                button->setObjectName(name);
                button->setAutoDefault(false);
                button->setEnabled(false);
                bar->addWidget(button);
                choice.bind(button, hint, [this, kind] {
                    if (const auto *row = find->selected())
                        showActivity(this, physicalKey(row), guard, kind);
                });
                return button;
            };
            tools = activity("Tool activity…", "gentsReadTools", Activity::Tools);
            usage = activity("Request usage…", "gentsReadUsage", Activity::Usage);
            reply = new QPushButton("Read private reply");
            reply->setObjectName("gentsReadReply");
            reply->setAutoDefault(false);
            reply->setEnabled(false);
            bar->addWidget(reply);
            choice.bind(reply, hint, [this] { showText(RequestText::Reply); });
        }
        for (auto *b : {primary, refresh, close}) {
            b->setAutoDefault(false);
            bar->addWidget(b);
        }
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &Requests::reject);
        connect(refresh, &QPushButton::clicked, this, &Requests::load);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Requests::controls);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Requests::controls);
        choice.bind(primary, hint, [this, pick = std::move(pick)] {
            if (!pick) return showText(RequestText::Input);
            if (const auto *row = find->selected()) {
                const auto key = physicalKey(row);
                if (acceptLayer(this, qobject_cast<QDialog *>(parentWidget()))) pick(key);
            }
        });
        open();
        load();
    }

private:
    QJsonObject physicalKey(const QTreeWidgetItem *row) const
    {
        return {{"scope", scope}, {"requestId", row->text(4)}, {"createdAt", row->text(0)},
                {"documentId", row->text(queued ? 3 : RequestMarks::Document)}};
    }

    void showText(RequestText field)
    {
        if (const auto *row = find->selected())
            readText(this, physicalKey(row), guard, field);
    }

    void reject() override
    {
        if (!writing)
            QDialog::reject();
    }

    // Positions are display coordinates only. Both CLI calls bind the full
    // observed queue and the two physical documents, never a row number.
    const QTreeWidgetItem *neighbor(int step) const
    {
        auto *row = find->selected();
        if (!verified || snapshot.isEmpty() || !row || find->filtered())
            return nullptr;
        const auto index = rows->indexOfTopLevelItem(row);
        const auto entries = snapshot["entries"].toArray();
        const auto group = entries.at(index).toObject().value("group");
        return group.isDouble() && group == entries.at(index + step).toObject().value("group")
            ? rows->topLevelItem(index + step) : nullptr;
    }

    void controls()
    {
        activation.cancel();
        find->setEnabled(rows->isEnabled() && rows->topLevelItemCount());
        const auto *row = find->selected();
        const bool ready = verified && rows->isEnabled() && row;
        primary->setEnabled(ready);
        reveal->setEnabled(ready);
        const auto key = row ? row->data(0, Qt::UserRole) : QVariant{};
        if (key != shown) {
            shown = key;
            if (!row) target->clear();
            else {
                target->setText(row->text(4) + " · " + row->text(0) + " · Document: " + row->text(queued ? 3 : RequestMarks::Document));
                target->setCursorPosition(0);
            }
        }
        if (marks) {
            marks->setEnabled(verified);
            marks->select();
        }
        if (returnToLink) returnToLink->setEnabled(verified && linkedRow && !linkedRow->isHidden());
        for (auto *button : {link, reply, usage, tools})
            if (button) button->setEnabled(ready);
        if (earlier) {
            const auto hint = find->filtered() ? "Clear the filter and select a message in the full queue to review a move." : "Move one position within a compatible group.";
            earlier->setToolTip(hint);
            later->setToolTip(hint);
            earlier->setVisible(!snapshot.isEmpty());
            later->setVisible(!snapshot.isEmpty());
            earlier->setEnabled(rows->isEnabled() && neighbor(-1));
            later->setEnabled(rows->isEnabled() && neighbor(1));
        }
    }

    void clearSnapshot()
    {
        snapshot = {};
        if (marks) marks->clear();
        rows->clear();
        find->resetCount();
        controls();
    }

    void review(int step)
    {
        const auto *other = neighbor(step);
        if (!other || !rows->isEnabled())
            return;
        const auto *row = rows->currentItem();
        const auto source = row->text(3), destination = other->text(3);
        const QJsonArray order = step < 0 ? QJsonArray{source, destination} : QJsonArray{destination, source};
        const auto describe = [](const QTreeWidgetItem *item) {
            return " · Position " + item->text(1) + " · Created " + item->text(0) +
                "\nRequest: " + item->text(4) + "\nDocument: " + item->text(3);
        };
        const auto change = "Source" + describe(row) + "\n\nDestination" + describe(other) +
            "\n\nNew order by original document\n" + (step < 0 ? other : row)->text(1) + ". " + order[0].toString() +
            "\n" + (step < 0 ? row : other)->text(1) + ". " + order[1].toString();
        rows->setEnabled(false);
        refresh->setEnabled(false);
        controls();
        status->setText("Rechecking the entire queue and session before review…");
        const QJsonObject selection{{"queue", snapshot}, {"source", source}, {"destination", destination}};
        fetch(this, QStringList{"gents", "queue-review", "--stdin"} + guard,
              [this, source, destination, order, change](const QJsonObject &data) {
            const auto request = data["request"].toObject();
            const auto operation = request["operation"].toString(), token = data["review"].toString();
            static const QRegularExpression id("\\A[0-9a-f]{32}\\z"), digest("\\A[0-9a-f]{64}\\z");
            if (QApplication::activeModalWidget() != this) {
                cancelMove();
                return;
            }
            if (!id.match(operation).hasMatch() || operation == QString(32, '0') || !digest.match(token).hasMatch() ||
                request["instance"] != instance || request["queue"] != snapshot || request["source"] != source ||
                request["destination"] != destination || data["order"] != order) {
                clearSnapshot();
                rows->setEnabled(true);
                refresh->setEnabled(true);
                status->setText("Move could not be verified. No change submitted. Refresh and select a current message.");
                refresh->setFocus();
                return;
            }
            confirm(request, token, change);
        }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
    }

    void cancelMove()
    {
        rows->setCurrentItem(nullptr);
        rows->setEnabled(true);
        refresh->setEnabled(true);
        controls();
        status->setText("Move cancelled. Nothing submitted. Select a message to start a new review.");
        if (QApplication::activeModalWidget() == this) rows->setFocus();
    }

    void confirm(const QJsonObject &request, const QString &token, const QString &change)
    {
        class Review final : public QDialog {
        public:
            using QDialog::QDialog;
            ButtonActivation approval{this};
        };
        auto *dialog = new Review(this);
        dialog->setObjectName("gentsMoveReview");
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setWindowTitle("Review pending Gents move");
        dialog->resize(860, 610);
        auto *box = new QVBoxLayout(dialog);
        auto *note = new QLabel("Move the source to the destination’s position? Gents replaces both pending requests with new IDs "
                                "and may process them in this new order. No message text changes. Nothing is sent to the active turn.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *proof = new QPlainTextEdit;
        proof->setObjectName("gentsMoveProof");
        proof->setAccessibleName("Documents to replace, proposed order and exact Gents session");
        proof->setReadOnly(true);
        proof->setTabChangesFocus(true);
        proof->setPlainText(visibleMessage(change + "\n\n" + identity(scope) + "\nKeeper: " + instance["keeper"].toString() +
            "\nBoot: " + instance["boot"].toString() + "\nOperation: " + request["operation"].toString()));
        box->addWidget(proof, 1);
        auto *bar = new QHBoxLayout;
        auto *cancel = new QPushButton("Cancel");
        auto *approve = new QPushButton("Confirm move");
        cancel->setObjectName("gentsMoveCancel");
        approve->setObjectName("gentsMoveConfirm");
        cancel->setDefault(true);
        approve->setAutoDefault(false);
        bar->addStretch();
        bar->addWidget(cancel);
        bar->addWidget(approve);
        box->addLayout(bar);
        connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
        connect(dialog, &QDialog::rejected, this, &Requests::cancelMove, Qt::SingleShotConnection);
        dialog->approval.bind(approve, [this, dialog, request, token] {
            QPointer<Requests> owner(this);
            if (acceptLayer(dialog, this)) submit(request, token);
            else if (owner) cancelMove();
        });
        dialog->open();
        cancel->setFocus();
    }

    void submit(const QJsonObject &request, const QString &token)
    {
        writing = true;
        close->setEnabled(false);
        clearSnapshot();
        const auto operation = request["operation"].toString();
        record(operation, "Gents queue move");
        outcome->setText("Operation: " + operation);
        outcome->show();
        status->setText("Submitting this move once. Keep the operation ID until confirmed.");
        fetch(this, QStringList{"gents", "queue-move", "--stdin", token} + guard, [this, operation, token](const QJsonObject &data) {
            resolveMove(operation, token, data, false);
        }, QJsonDocument(request).toJson(QJsonDocument::Compact));
    }

    void resolveMove(const QString &operation, const QString &token, const QJsonObject &data, bool inspected)
    {
        const auto receipt = data["gents_reordered"].toObject();
        // queue-review returns SHA-256 of the exact request binding. An
        // inspect by operation ID alone does not prove this was our move.
        QByteArray binding;
        for (const auto &byte : receipt["binding"].toArray()) {
            const int value = byte.toInt(-1);
            if (value < 0 || value > 255) { binding.clear(); break; }
            binding.append(char(value));
        }
        const auto refusal = data["refused"].toString();
        QString result;
        if (data.size() == 1 && receipt["instance"] == instance && receipt["operation"] == operation &&
            receipt["replacements"].toArray().size() == 2 && !receipt["commandId"].toString().isEmpty() &&
            binding.size() == 32 && QCryptographicHash::hash(binding, QCryptographicHash::Sha256).toHex() == token.toLatin1()) {
            result = "Move recorded. Both requests were replaced. This is not proof of delivery.";
            if (inspected) result += " Receipt recovered. Nothing retried.";
        } else if (!inspected && !refusal.isEmpty() && refusal != "unknown" && refusal != "busy") {
            result = "Move refused: " + refusal + ". No retry sent.";
        } else if (!inspected) {
            status->setText("Checking the move receipt once. Nothing retried.");
            fetch(this, QStringList{"inspect", operation} + guard, [this, operation, token](const QJsonObject &reply) {
                resolveMove(operation, token, reply, true);
            });
            return;
        } else {
            result = "Move unconfirmed. Do not repeat it. Inspect this ID in Operations on the original desk.";
        }
        writing = false;
        close->setEnabled(true);
        rows->setEnabled(true);
        refresh->setEnabled(true);
        outcome->setText(result + "\nOperation: " + operation);
        status->setText("Refresh to read the current queue. No previous position will be reused.");
        if (QApplication::activeModalWidget() == this) refresh->setFocus();
    }

    void load()
    {
        verified = false;
        refresh->setEnabled(false);
        controls();
        if (!rows->topLevelItemCount()) rows->setFocus();
        status->setText(rows->topLevelItemCount() ? "Refreshing · Previous request list for reading only." :
                        queued ? "Checking the exact pending order…" : "Checking session identity and request metadata…");
        fetch(this, args, [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto records = data[queued ? "entries" : "requests"];
            const auto requests = records.toArray();
            const auto missingIdentity = [this](const QJsonValue &value) {
                const auto request = value.toObject();
                const auto document = queued ? request : request["update"].toObject();
                return request["createdAt"].toString().isEmpty() || request["requestId"].toString().isEmpty() ||
                       document["documentId"].toString().isEmpty();
            };
            if (data["scope"] != scope || !records.isArray() ||
                (!queued && (!data["sessionCount"].isString() || !data["limited"].isBool())) ||
                std::any_of(requests.cbegin(), requests.cend(), missingIdentity)) {
                status->setText(gentsRepair(data["refused"].toString()) + (rows->topLevelItemCount() ?
                    " Previous request list for reading only. Refresh before acting." : ""));
                return;
            }
            // A mutable queue always needs a fresh choice in the new order.
            // Otherwise preserve the latest physical selection, not its index.
            const auto *item = earlier ? nullptr : find->selected();
            const bool returning = returnToLink && !rows->topLevelItemCount();
            const auto original = item ? item->data(0, Qt::UserRole) : QVariant{};
            const auto place = TreePlace::capture(rows);
            QSignalBlocker block(rows);
            snapshot = {};
            linkedRow = nullptr;
            bool ambiguous = false;
            if (marks) marks->clear();
            rows->clear();
            QTreeWidgetItem *match = nullptr;
            int previousGroup = -1;
            bool compatible = false;
            for (const auto &value : requests) {
                const auto request = value.toObject();
                QStringList cells{request["createdAt"].toString()};
                if (queued) {
                    const int group = request["group"].toInt(-1);
                    compatible |= group >= 0 && group == previousGroup;
                    previousGroup = group;
                    cells << QString::number(rows->topLevelItemCount() + 1) << (group >= 0 ? QString::number(group) : "Read only")
                          << request["documentId"].toString() << request["requestId"].toString();
                } else {
                    const auto update = request["update"].toObject();
                    cells << request["lifecycle"].toString() << request["admission"].toString() << request["origin"].toString("unknown")
                          << request["requestId"].toString() << request["claimedAt"].toString("unknown") << request["retries"].toString("unknown")
                          << QString() << update["terminalizedAt"].toString("—") << update["documentId"].toString();
                }
                auto *row = rows->append(queued ? GentsRows::Pending : GentsRows::History, cells);
                // This dialog is already bound to the exact session. Physical
                // identity does not include the lifecycle or queue position.
                const QStringList key{cells[4], cells[0], cells[queued ? 3 : RequestMarks::Document]};
                row->setData(0, Qt::UserRole, key);
                if (marks) {
                    // Local read changes must never refilter the provider snapshot.
                    row->setData(0, Qt::UserRole + 1, cells.join('\n'));
                    row->setData(0, RequestMarks::RequestRole, request);
                    row->setText(RequestMarks::State, "Checking");
                } else if (returnToLink && key == saved) {
                    ambiguous |= linkedRow != nullptr;
                    linkedRow = row;
                    row->setText(RequestMarks::State, "Saved");
                }
                if (key == original) match = row;
            }
            // A verified session is not a substitute for the physical
            // document. Never land on a newer request at the same index.
            if (returnToLink && (!linkedRow || ambiguous)) {
                linkedRow = nullptr;
                rows->clear();
                find->resetCount();
                block.unblock();
                controls();
                status->setText(!ambiguous && data["limited"].toBool() ?
                    "Saved request not found in the latest 64. Go back and use Check request. No replacement selected." :
                    "Cannot verify a unique saved request here. Go back and use Check request. No replacement selected.");
                announce(status, status->text());
                return;
            }
            if (returning) match = linkedRow;
            if (earlier && compatible && data["canReorder"].toBool())
                snapshot = data;
            if (marks) marks->load(data);
            find->apply();
            if (match && match->isHidden()) match = nullptr;
            rows->setCurrentItem(match);
            block.unblock();
            verified = true;
            controls();
            QString summary;
            if (queued) {
                summary = requests.isEmpty() ? "No pending user messages." : QString("Pending: %1. Positions can change. This is not a delivery receipt.").arg(requests.size());
                summary += snapshot.isEmpty() ? " Read-only snapshot." :
                    " Select a message to review a move by one position within its group.";
            } else {
                summary = requests.isEmpty() ? QString("No matching physical requests returned.") : QString("Physical requests in snapshot: %1.").arg(requests.size());
                if (data["limited"].toBool())
                    summary += " Older requests omitted.";
                summary += " Separate session count: " + data["sessionCount"].toString() + ". These observations are not a transcript or a delivery receipt.";
            }
            if (original.isValid() && !match)
                summary += " Selected request no longer visible in this window.";
            status->setText(summary);
            if (returning && match) {
                rows->scrollTo(rows->indexFromItem(match, RequestMarks::State), QAbstractItemView::PositionAtCenter);
                announce(status, "Linked request selected. No message opened.");
            } else place.restore(rows);
        }, QJsonDocument(scope).toJson(QJsonDocument::Compact));
    }

    const QJsonObject instance, scope;
    const bool queued;
    const ReviewLog record;
    const QStringList guard, args;
    GentsFind *find;
    RequestMarks *marks = nullptr;
    QJsonObject snapshot;
    bool verified = false, writing = false;
    QPushButton *earlier = nullptr, *later = nullptr;
    QPushButton *link = nullptr, *returnToLink = nullptr;
    QStringList saved;
    QTreeWidgetItem *linkedRow = nullptr;
    QLabel *outcome = nullptr;
    QPushButton *close = new QPushButton("Close");
    QVariant shown;
    QLineEdit *target = new QLineEdit;
    QPushButton *reveal = new QPushButton("Show selected");
    QPushButton *primary = new QPushButton;
    QPushButton *reply = nullptr;
    QPushButton *usage = nullptr;
    QPushButton *tools = nullptr;
    GentsRows *rows = new GentsRows;
    ListActivation activation{this, rows, primary};
    VisibleChoice choice{rows, activation};
    QPushButton *refresh = new QPushButton("Refresh");
    QLabel *status = new QLabel;
};

constexpr int UnverifiedQuestion = Qt::UserRole + 2;

// A local view of an explicit Inbox snapshot. Expiry and file notifications
// update the attention column only; neither can start another Gents read.
class QuestionAttention final : public QWidget {
public:
    QuestionAttention(QTreeWidget *rows, QLabel *status, QLabel *hint, const QStringList &guard, std::function<void(bool)> busy)
        : rows(rows), status(status), guard(guard), busy(std::move(busy))
    {
        auto *bar = new QHBoxLayout(this);
        bar->setContentsMargins(0, 0, 0, 0);
        summary->setObjectName("gentsAttention");
        summary->setWordWrap(true);
        bar->addWidget(summary, 1);
        oldest->setObjectName("gentsOldestActive");
        oldest->setAutoDefault(false);
        oldest->setToolTip("Select the oldest active question among visible matches. No question text is read.");
        bar->addWidget(oldest);
        activation.bind(oldest, [this] {
            if (auto *row = firstActive()) {
                this->rows->setCurrentItem(row, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
                this->rows->scrollToItem(row);
                focusListSelection(this->rows);
            }
        });
        duration->setObjectName("gentsSnoozeDuration");
        duration->setAccessibleName("Snooze duration on this device");
        duration->setToolTip("Choose a duration, then press Snooze. This does not extend the question deadline.");
        duration->addItem("1 minute", 60);
        duration->addItem("10 minutes", 600);
        duration->addItem("30 minutes", 1800);
        duration->addItem("1 hour", 3600);
        duration->addItem("4 hours", 14400);
        duration->addItem("24 hours", 86400);
        connect(duration, &QComboBox::currentIndexChanged, this, [this] {
            activation.cancel();
            snooze->setAccessibleName("Snooze for " + duration->currentText());
        });
        duration->setCurrentIndex(duration->findData(600));
        bar->addWidget(duration);
        snooze->setObjectName("gentsSnooze");
        restore->setObjectName("gentsRestore");
        for (auto *button : {snooze, restore}) {
            button->setAutoDefault(false);
            button->setToolTip("This device only. No answer, dismissal or change to the question deadline.");
            bar->addWidget(button);
        }
        choice.bind(snooze, hint, [this] { change(true); });
        choice.bind(restore, hint, [this] { change(false); });
        select({});
    }

    // The shortcut asks once, not whenever the list, clock or private file
    // changes. A newer gesture wins even if it leaves no selected row.
    void seekOldest()
    {
        seeking = true;
        qApp->installEventFilter(this);
    }

    bool seekingOldest() const { return seeking; }

    bool cancelSeek()
    {
        if (!seeking) return false;
        qApp->removeEventFilter(this);
        seeking = false;
        return true;
    }

    void select(const QJsonObject &entry)
    {
        // This projection can change at expiry without changing the row.
        activation.cancel();
        if (!entry.isEmpty()) cancelSeek();
        selected = entry;
        oldest->setEnabled(firstActive() != nullptr);
        const auto doc = entry["item"].toObject().value("documentId").toString();
        const bool enabled = rows->isEnabled() && !doc.isEmpty() && !revision.isEmpty();
        const bool quiet = asleep.contains(doc);
        duration->setEnabled(enabled && !quiet);
        snooze->setEnabled(enabled && !quiet);
        restore->setEnabled(enabled && quiet);
    }

    void reload()
    {
        delete watch;
        watch = nullptr;
        clock.watch({}, [](auto) {});
        revision.clear();
        asleep.clear();
        select(selected);
        summary->clear();
        QJsonArray entries;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            if (!row->data(0, UnverifiedQuestion).toBool())
                entries.append(row->data(0, Qt::UserRole).toJsonObject());
        }
        if (entries.isEmpty()) {
            if (rows->topLevelItemCount()) summary->setText("Active count unknown · Refresh to verify questions");
            cancelSeek();
            return;
        }
        summary->setText("Checking local snoozes…");
        watch = new PrivateWatch(this, "question-snoozes", QStringList{"gents", "attention"} + guard,
            [this](const QJsonObject &data, bool armed) { observe(data, armed); },
            QJsonDocument(entries).toJson(QJsonDocument::Compact));
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        const auto type = event->type();
        if (type == QEvent::MouseButtonPress || type == QEvent::KeyPress || type == QEvent::Shortcut ||
            type == QEvent::Wheel || type == QEvent::TouchBegin || type == QEvent::InputMethod ||
            (object == rows && type == QEvent::FocusOut) ||
            ((type == QEvent::WindowDeactivate || type == QEvent::WindowBlocked || type == QEvent::Hide) && object == window()))
            cancelSeek();
        return false;
    }

    QTreeWidgetItem *firstActive() const
    {
        if (revision.isEmpty() || !rows->isEnabled()) return nullptr;
        // Keep the issuer's ordering (including the document tie break).
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            if (!row->isHidden() && !row->data(0, UnverifiedQuestion).toBool() &&
                !asleep.contains(row->data(0, Qt::UserRole).toJsonObject()["item"].toObject()["documentId"].toString()))
                return row;
        }
        return nullptr;
    }

    void observe(const QJsonObject &data, bool armed)
    {
        QList<quint64> times;
        const auto pending = data["snoozed"].toObject();
        for (const auto &value : pending)
            times.append(value.toString().toULongLong());
        clock.watch(std::move(times), [this, data, pending, armed](std::optional<ShelfClock::Reading> reading) {
            const bool known = reading && data["snoozed"].isObject() && !data["revision"].toString().isEmpty();
            // Wall time is only a display estimate. Use one boot-time sample
            // for both the snooze state and the remaining interval.
            const auto local = known && reading->due < pending.size() ? QDateTime::currentDateTime() : QDateTime{};
            revision = known ? data["revision"].toString() : QString();
            asleep.clear();
            int unverified = 0;
            for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                auto *row = rows->topLevelItem(i);
                if (row->data(0, UnverifiedQuestion).toBool()) {
                    ++unverified;
                    continue;
                }
                const auto doc = row->data(0, Qt::UserRole).toJsonObject()["item"].toObject()["documentId"].toString();
                const auto until = pending[doc].toString().toULongLong();
                if (known && until > reading->now) {
                    asleep.insert(doc);
                    const auto label = "Snoozed · ~" + local.addMSecs(until - reading->now).toString("MMM d HH:mm");
                    row->setText(4, label);
                } else {
                    row->setText(4, known ? "Active" : "Unknown");
                }
            }
            select(selected);
            summary->setText(!known ? "Local snoozes unavailable. All questions remain visible." :
                QString("Active: %1 · Snoozed: %2").arg(rows->topLevelItemCount() - unverified - asleep.size())
                    .arg(asleep.size()) + (unverified ? QString(" · Unverified: %1").arg(unverified) : QString()) +
                    " · This device" + (armed ? "" : " · Refresh to check other windows"));
            if (cancelSeek() && rows->hasFocus() && oldest->isEnabled()) oldest->click();
        });
    }

    void change(bool quiet)
    {
        const auto doc = selected.value("item").toObject().value("documentId").toString();
        const auto input = QJsonDocument(selected).toJson(QJsonDocument::Compact);
        QStringList args{"gents"};
        const auto interval = quiet ? duration->currentText() : QString{};
        if (quiet)
            args << "snooze" << duration->currentData().toString();
        else
            args << "restore-question";
        args << revision;
        busy(true);
        summary->setText("Rechecking this question before changing local attention…");
        fetch(this, args + guard, [this, doc, interval](const QJsonObject &result) {
            revision.clear();
            busy(false);
            watch->request();
            if (result["documentId"] == doc && !result["revision"].toString().isEmpty())
                status->setText(interval.isEmpty() ? "Local snooze removed. No answer sent."
                                                   : "Snoozed for " + interval + " on this device. No answer sent.");
            else if (result["refused"] == "stale")
                status->setText("The question or local snoozes changed. Refresh before changing attention again.");
            else if (result["refused"] == "exhausted")
                status->setText("Local snoozes full. Restore a question or wait for expiry.");
            else
                status->setText("Could not verify the change. Refresh to check the question and local snoozes.");
        }, input);
    }

    QTreeWidget *rows;
    QLabel *status;
    const QStringList guard;
    const std::function<void(bool)> busy;
    PrivateWatch *watch = nullptr;
    ShelfClock clock;
    QString revision;
    QJsonObject selected;
    QSet<QString> asleep;
    bool seeking = false;
    QLabel *summary = new QLabel;
    QPushButton *oldest = new QPushButton("Oldest active");
    QComboBox *duration = new QComboBox;
    QPushButton *snooze = new QPushButton("Snooze"), *restore = new QPushButton("Restore now");
    ListActivation activation{rows->window(), rows, oldest};
    VisibleChoice choice{rows, activation};
};

void questionColumns(QTreeWidget *rows, bool inbox)
{
    rows->setObjectName("gentsQuestionRows");
    rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
    rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
    rows->setRootIsDecorated(false);
    if (inbox)
        rows->setHeaderLabels({"Session", "Asked", "Deadline", "Document ID", "Attention · local time"});
    else {
        rows->setHeaderLabels({"Document ID", "Updated", "Deadline", "Request ID", "Created", "Evidence"});
        rows->header()->moveSection(5, 0);
    }
    rows->header()->setStretchLastSection(false);
    rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    if (inbox) rows->header()->setSectionResizeMode(3, QHeaderView::Stretch);
}

QTreeWidgetItem *questionRow(GentsRows *rows, const QJsonObject &entry, bool inbox)
{
    const auto item = entry["item"].toObject();
    const auto owner = entry["scope"].toObject();
    const auto doc = visibleMessage(item["documentId"].toString());
    const auto asked = visibleMessage(item["createdAt"].toString());
    const auto deadline = visibleMessage(item["deadlineAt"].toString("None"));
    auto *row = rows->append(inbox ? GentsRows::Inbox : GentsRows::Question,
        inbox ? QStringList{visibleMessage(owner["sessionId"].toString()), asked, deadline, doc}
        : QStringList{doc, visibleMessage(item["updatedAt"].toString()), deadline, visibleMessage(item["requestId"].toString()), asked});
    row->setData(0, Qt::UserRole, entry);
    if (inbox)
        row->setData(0, Qt::UserRole + 1, visibleMessage("Document: " + item["documentId"].toString() +
            "\nRequest: " + item["requestId"].toString() + " · Updated: " + item["updatedAt"].toString() +
            "\n" + identity(owner)));
    return row;
}

class SavedTasks final : public QDialog {
public:
    SavedTasks(QWidget *parent, const LinkedPreview &preview, std::optional<InboxReading> point = {}) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("gentsOrigin");
        setWindowTitle("Work · Linked tasks");
        resize(880, 515);
        auto *box = new QVBoxLayout(this);
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        status->setObjectName("originStatus");
        box->addWidget(status);
        body->setObjectName("originRequest");
        body->setReadOnly(true);
        body->setTabChangesFocus(true);
        box->addWidget(body, 1);
        rows->setObjectName("originTasks");
        rows->setAccessibleName("Saved task links, not evidence of running programs");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Task address", "Original pane", "Keeper"});
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        box->addWidget(rows, 1);
        details->setObjectName("originDetails");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setAccessibleName("Selected link at review, not current placement");
        details->setPlaceholderText("These are saved return points. A link does not prove which program created the request.");
        box->addWidget(details, 1);
        auto *bar = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        copy->setObjectName("originCopy");
        inspect->setObjectName("originPreview");
        copy->setEnabled(false);
        inspect->setEnabled(false);
        inspect->setVisible(bool(preview));
        auto *hint = choiceHint(rows);
        bar->addWidget(hint);
        bar->addStretch();
        for (auto *button : {close, copy, inspect}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        box->addLayout(bar);
        const auto select = [this] {
            activation.cancel();
            const auto link = selected();
            copy->setEnabled(!link.isEmpty());
            inspect->setEnabled(!link.isEmpty());
            const auto target = link["target"].toObject();
            const auto entry = link["entry"].toObject();
            const auto request = entry.isEmpty() ? QString() : visibleMessage(
                "Request: " + entry["requestId"].toString() + " · Created: " + entry["createdAt"].toString() +
                "\nDocument: " + entry["documentId"].toString() + "\n");
            details->setPlainText(link.isEmpty() ? QString() : request + "At review · Space: " + link["space"].toString() +
                " · Tab: " + link["tab"].toString() + "\nRun: " + target["run"].toString() +
                " · Attempt: " + target["attempt"].toString() + "\nKeeper: " + target["instance"].toObject()["keeper"].toString() +
                " · Occupant: " + target["occupant"].toString() + "\nLink operation: " + link["operation"].toString());
        };
        connect(rows, &QTreeWidget::currentItemChanged, this, select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, select);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        choice.bind(copy, hint, [this] { QApplication::clipboard()->setText("task:" + selected()["task"].toString()); });
        choice.bind(inspect, hint, [this, open = preview.open, point = std::move(point)] { open(this, selected(), point); });
        rows->installEventFilter(this);
        close->setFocus();
    }

    void question(const QJsonObject &result, const QString &keeper)
    {
        const auto request = result["request"].toObject(), item = result["question"].toObject();
        const auto links = result["links"].toArray();
        const auto checked = QDateTime::fromMSecsSinceEpoch(result["observedUnixMs"].toString().toLongLong());
        status->setText((links.isEmpty() ? QString("No task linked to this request.") :
            QString("Linked tasks: %1. Select a task to check its current location.").arg(links.size())) +
            " Question open at " + checked.toString(Qt::ISODate) + ".");
        body->setAccessibleName("Verified question and originating request, metadata only");
        body->setPlainText(visibleMessage("Session: " + request["scope"].toObject()["sessionId"].toString() +
            "\nQuestion document: " + item["documentId"].toString() + " · Updated: " + item["updatedAt"].toString() +
            "\nRequest: " + request["requestId"].toString() + " · Created: " + request["createdAt"].toString() +
            "\nRequest document: " + request["documentId"].toString()));
        populate(links, keeper);
        open();
    }

    void session(const QJsonObject &scope, const QJsonObject &instance)
    {
        setWindowTitle("Work · Saved tasks for this session");
        body->setAccessibleName("Exact session for local task references");
        body->setPlainText(visibleMessage(identity(scope)));
        rows->setHeaderLabels({"Task address", "Original pane", "Keeper", "Request at review"});
        status->setText("Reading local task references only. Not checking Gents or the running program…");
        open();
        const auto keeper = instance["keeper"].toString();
        fetch(this, {"gents", "session-links", "--instance", instance["boot"].toString(), keeper},
              [this, scope, keeper](const QJsonObject &data) {
            if (data["scope"] != scope || !data["links"].isArray()) {
                populate({}, keeper);
                const auto issue = data["refused"].toString();
                status->setText(issue == "limit" ? "More than 64 saved tasks. No partial list shown. Check individual task references." :
                    issue == "storage_blocked" ? "Saved task references unavailable. Check local storage." :
                    issue == "unsupported" ? "This node does not support session lookup. Check individual task references." :
                    "Saved task references unavailable. Check the desk and retry.");
                return;
            }
            const auto links = data["links"].toArray();
            populate(links, keeper);
            status->setText(links.isEmpty() ? "No saved task references for this exact session." :
                QString("Saved tasks: %1. These are return points, not proof of activity. Select one to check its location.").arg(links.size()));
        }, QJsonDocument(scope).toJson(QJsonDocument::Compact));
    }

private:
    void populate(const QJsonArray &links, const QString &keeper)
    {
        for (const auto &value : links) {
            const auto link = value.toObject(), target = link["target"].toObject();
            const bool here = target["instance"].toObject()["keeper"] == keeper;
            auto *row = new QTreeWidgetItem(rows, {"task:" + link["task"].toString(), target["pane"].toString(),
                                                   here ? "Current" : "Earlier"});
            if (link.contains("entry")) row->setText(3, visibleMessage(link["entry"].toObject()["requestId"].toString()));
            row->setData(0, Qt::UserRole, link);
        }
        rows->setCurrentItem(nullptr);
        rows->setVisible(!links.isEmpty());
        details->setVisible(!links.isEmpty());
        copy->setVisible(!links.isEmpty());
        if (links.isEmpty()) inspect->hide();
    }

    QLabel *status = new QLabel;
    QPlainTextEdit *body = new QPlainTextEdit, *details = new QPlainTextEdit;
    QPushButton *copy = new QPushButton("Copy task address");
    bool eventFilter(QObject *object, QEvent *event) override
    {
        return activation.filter(object, event) || QDialog::eventFilter(object, event);
    }

    QJsonObject selected() const
    {
        const auto *row = rows->currentItem();
        return row && row->isSelected() ? row->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
    }

    QTreeWidget *rows = new QTreeWidget;
    QPushButton *inspect = new QPushButton("Preview in Search…");
    ListActivation activation{this, rows, inspect};
    VisibleChoice choice{rows, activation};
};

class Questions final : public QDialog {
public:
    Questions(QWidget *parent, const QJsonObject &instance, const QJsonObject &scope, const LinkedPreview &preview,
              InboxSelection selection = InboxSelection::None, const QString &address = {}, const QSet<QString> &keys = {})
        : QDialog(parent), scope(scope), inbox(scope.isEmpty()),
          guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()},
          counted(keys.size())
    {
        setWindowTitle(inbox ? "Inbox · Local Gents questions" : "Work · Open Gents questions");
        setObjectName(inbox ? "gentsInbox" : "gentsQuestions");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(960, 420);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel;
        note->setTextFormat(Qt::PlainText);
        note->setWordWrap(true);
        const auto origin = inbox ? QString("Open questions across local Gents sessions, oldest first. Excludes tool approvals and queued messages.") :
            visibleMessage("Session: " + scope["sessionId"].toString() + "\nFrom agent: " + scope["agentDid"].toString() +
                           "\nTo requester: " + scope["requesterDid"].toString());
        auto source = origin;
        if (counted) {
            setWindowTitle("Inbox · Questions at check");
            source = "Questions counted for " + address + "\nRefresh checks only those revisions. Go back and check questions again for a new count.";
            QJsonArray selected;
            for (const auto &key : keys) selected.append(key);
            input = QJsonDocument(selected).toJson(QJsonDocument::Compact);
        } else if (!inbox) {
            input = QJsonDocument(scope).toJson(QJsonDocument::Compact);
        }
        note->setObjectName("gentsQuestionScope");
        note->setText(source + "\nRead-only mailbox snapshot. Select a question, then choose Read private question to see its text.");
        box->addWidget(note);
        auto *hint = choiceHint(rows);
        if (inbox) {
            find = new GentsFind(rows, refresh, hint, "gentsInbox", "Find session, agent, requester, document or request ID");
            if (!counted && selection == InboxSelection::None) returning = preview.returning;
            find->changed = [this] { attention->cancelSeek(); choiceChanged(); };
            box->addWidget(find);
        }
        questionColumns(rows, inbox);
        rows->setAccessibleName(inbox ? "Open local Gents questions, metadata only" : "Open agent questions for this session, metadata only");
        box->addWidget(rows, 1);
        if (inbox) {
            route = new QPlainTextEdit;
            route->setObjectName("gentsInboxRoute");
            route->setAccessibleName("Selected session, requester and question identity");
            route->setReadOnly(true);
            route->setTabChangesFocus(true);
            box->addWidget(route, 1);
            attention = new QuestionAttention(rows, status, hint, guard, [this](bool active) { busy(active); });
            box->addWidget(attention);
            resize(960, 600);
        }
        status->setObjectName("gentsQuestionStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        close->setObjectName("gentsQuestionClose");
        read->setObjectName("gentsReadQuestion");
        originTasks->setObjectName("gentsOriginTasks");
        refresh->setObjectName("gentsQuestionRefresh");
        if (!inbox) bar->addWidget(hint);
        if (inbox && !counted) {
            // The Inbox also opens from a nested session picker. Only the
            // owning desk can host delivery after these dialogs close.
            auto *desk = parent->window();
            while (desk->isWindow() && desk->parentWidget()) desk = desk->parentWidget()->window();
            if (auto *delivery = desk->findChild<QuestionDelivery *>()) {
                auto *settings = new QPushButton("Delivery…");
                settings->setObjectName("gentsDelivery");
                settings->setAutoDefault(false);
                connect(settings, &QPushButton::clicked, this, [this, delivery, instance, preview] {
                    delivery->inspect(this, instance, preview);
                });
                bar->addWidget(settings);
            }
        }
        bar->addStretch();
        for (auto *button : {originTasks, read, refresh, close}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, [this] { load(false); });
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Questions::choiceChanged);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Questions::choiceChanged);
        choice.bind(read, hint, [this] { readSelected(); });
        choice.bind(originTasks, hint, [this, preview] { checkOrigin(preview); });
        connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, this, [this] {
            if (lookup) choiceChanged();
        });
        // Disabling the filter and rows during the issuer read would move
        // focus into the route editor, indistinguishable from a chosen focus.
        if (selection == InboxSelection::OldestActive) close->setFocus();
        open();
        if (selection == InboxSelection::OldestActive) attention->seekOldest();
        load(true);
    }

private:
    QJsonObject selected() const
    {
        const auto *row = rows->currentItem();
        return row && !row->isHidden() && row->isSelected() ? row->data(0, Qt::UserRole).toJsonObject() : QJsonObject();
    }

    bool event(QEvent *event) override
    {
        if (lookup && (event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate ||
                       event->type() == QEvent::Hide))
            choiceChanged();
        return QDialog::event(event);
    }

    void choiceChanged()
    {
        if (lookup) {
            delete std::exchange(lookup, nullptr);
            status->setText("Lookup interrupted. Choose the question again to open it.");
        }
        controls();
    }

    void controls()
    {
        const auto selection = selected();
        const bool verified = !lookup && !selection.isEmpty() && !rows->currentItem()->data(0, UnverifiedQuestion).toBool();
        activation.cancel();
        read->setEnabled(refresh->isEnabled() && verified);
        originTasks->setEnabled(read->isEnabled());
        if (!route)
            return;
        attention->select(verified ? selection : QJsonObject{});
        const auto item = selection["item"].toObject();
        if (selection == displayed) return;
        displayed = selection;
        route->setPlainText(item.isEmpty() ? QString() : rows->currentItem()->data(0, Qt::UserRole + 1).toString());
    }

    void busy(bool active, bool reading = false)
    {
        // Browsing an older snapshot is safe during a read. An attention
        // edit still owns the selection until its result comes back.
        const bool browse = !active || (reading && rows->topLevelItemCount());
        refresh->setEnabled(!active);
        if (attention) attention->setEnabled(!active);
        rows->setEnabled(browse);
        if (find) find->setEnabled(browse && rows->topLevelItemCount());
        controls();
    }

    void evidenceFor(QTreeWidgetItem *row, bool verified)
    {
        row->setData(0, UnverifiedQuestion, !verified);
        row->setText(inbox ? 4 : 5, !verified ? "Unverified" : inbox ? "Checking" : "Open");
    }

    // Losing contact is not an answer. Retain the last metadata and route,
    // but never offer a private read or a snooze against uncertain evidence.
    void failed(const QJsonObject &data, QTreeWidgetItem *one = nullptr)
    {
        if (one) evidenceFor(one, false);
        else for (int i = 0; i < rows->topLevelItemCount(); ++i)
            evidenceFor(rows->topLevelItem(i), false);
        if (attention) attention->reload();
        busy(false);
        QString message = gentsRepair(data["refused"].toString());
        if (rows->topLevelItemCount()) message += " Last snapshot retained. Refresh to verify before acting.";
        status->setText(message);
    }

    void load(bool opening)
    {
        ++visit;
        delete std::exchange(lookup, nullptr);
        if (!opening && attention) attention->cancelSeek();
        const bool seeking = attention && attention->seekingOldest();
        busy(true, true);
        status->setText(rows->topLevelItemCount() ? "Refreshing · Previous question list for reading only." :
                        inbox ? "Checking open questions across local Gents sessions…" : "Checking the session and open question metadata…");
        auto args = inbox ? QStringList{"gents", "inbox"} : QStringList{"gents", "questions", "--stdin"};
        if (counted) args.append("--selected");
        fetch(this, args + guard, [this, opening, seeking](const QJsonObject &data) {
            if ((!inbox && data["scope"] != scope) || !data["questions"].isArray())
                return failed(data);
            if (inbox) {
                if (data["installation"].toString().isEmpty() || data["nodeDid"].toString().isEmpty() || !data["sessionCount"].isDouble())
                    return failed(data);
                if (!installation.isEmpty() && (data["installation"] != installation || data["nodeDid"] != node)) {
                    failed(data);
                    status->setText("Local Gents identity changed. Reopen the Inbox to review the new source.");
                    return;
                }
                installation = data["installation"].toString();
                node = data["nodeDid"].toString();
            }
            const auto questions = data["questions"].toArray();
            for (const auto &value : questions) {
                const auto entry = value.toObject();
                const auto item = inbox ? entry["item"].toObject() : entry;
                const auto owner = inbox ? entry["scope"].toObject() : scope;
                if (item["documentId"].toString().isEmpty() || item["updatedAt"].toString().isEmpty() ||
                    owner["sessionId"].toString().isEmpty() || (inbox && (owner["installation"] != installation || owner["nodeDid"] != node)))
                    return failed(data);
            }
            // Capture the latest choice. Block the intermediate empty model
            // so a surviving route keeps its own cursor and scroll position.
            auto point = std::exchange(returning, std::nullopt);
            const auto source = point ? point->question["scope"].toObject() : QJsonObject{};
            const bool replaced = point && (source["installation"] != installation || source["nodeDid"] != node);
            if (replaced) point.reset();
            const auto original = point ? point->question : selected();
            const auto place = point ? point->top : TreePlace::capture(rows);
            QSignalBlocker block(rows);
            rows->clear();
            if (point && !questions.isEmpty()) find->restore(*point);
            QTreeWidgetItem *match = nullptr;
            for (const auto &value : questions) {
                const auto entry = inbox ? value.toObject() : QJsonObject{{"scope", scope}, {"item", value}};
                auto *row = questionRow(rows, entry, inbox);
                evidenceFor(row, true);
                if (entry == original)
                    match = row;
            }
            if (find) find->apply();
            else rows->publish();
            rows->setCurrentItem(match);
            block.unblock();
            if (attention)
                attention->reload();
            busy(false);
            QString summary = questions.isEmpty() ? QString("No open questions.") : QString("Open questions: %1.").arg(questions.size());
            if (counted) {
                summary = QString("Still open: %1 of %2 counted here.").arg(questions.size()).arg(counted);
                if (questions.size() < counted) summary += " Missing revisions may have changed or closed.";
            } else if (inbox) {
                summary += QString(" Local sessions checked: %1.").arg(data["sessionCount"].toInt());
            }
            if (replaced) summary += " Gents source changed since the visit. No filter or question restored.";
            else if (!original.isEmpty() && !match) summary += " The selected question changed or closed.";
            status->setText(summary);
            place.restore(rows);
            if (opening && (!seeking || attention->seekingOldest()) && (!route || !route->hasFocus())) {
                if (questions.isEmpty()) refresh->setFocus();
                else focusListSelection(rows);
            }
        }, input);
    }

    // Only the current visit may reveal a question or its links. Destroying
    // the fetch owner also disconnects results already waiting for delivery.
    void inspect(const QStringList &args, std::function<void(const QJsonObject &)> present, const QByteArray &input = {})
    {
        rows->setFocus();
        lookup = new QObject(this);
        controls();
        fetch(lookup, args + guard, [this, entry = selected(), present = std::move(present)](const QJsonObject &data) {
            std::exchange(lookup, nullptr)->deleteLater();
            if (selected() != entry || QApplication::activeModalWidget() != this) {
                controls();
                status->setText("Lookup interrupted. Choose the question again to open it.");
                return;
            }
            present(data);
        }, input);
    }

    void checkOrigin(const LinkedPreview &preview)
    {
        const auto entry = selected();
        status->setText("Checking the original question, request document and saved task links…");
        inspect({"gents", "origin"}, [this, entry, preview](const QJsonObject &data) {
            const auto request = data["request"].toObject();
            if (data["question"] != entry["item"] || request["scope"] != entry["scope"] ||
                request["requestId"] != entry["item"].toObject()["requestId"] || request["documentId"].toString().isEmpty() ||
                !data["links"].isArray() || !data["observedUnixMs"].isString()) {
                const auto issue = data["refused"].toString();
                if (issue == "storage_blocked" || issue == "unsupported" || issue == "limit") {
                    controls();
                    status->setText(issue == "storage_blocked" ? "Task links unavailable. Check local storage." : gentsRepair(issue));
                    return;
                }
                return failed(data, rows->currentItem());
            }
            controls();
            status->setText("Checked the selected question and request. Refresh for a new list.");
            std::optional<InboxReading> point;
            if (inbox && !counted) point = find->reading(entry);
            auto *dialog = new SavedTasks(this, preview, std::move(point));
            dialog->question(data, guard.last());
            connect(dialog, &QDialog::rejected, this, [this, entry] {
                if (QApplication::activeModalWidget() == this && selected() == entry && originTasks->isEnabled())
                    originTasks->setFocus(Qt::OtherFocusReason);
            });
        }, QJsonDocument(entry).toJson(QJsonDocument::Compact));
    }

    void readSelected()
    {
        const auto selection = selected();
        const auto item = selection["item"].toObject();
        const auto owner = selection["scope"].toObject();
        if (item.isEmpty())
            return;
        status->setText("Rechecking the exact question and reading its private text…");
        const QJsonObject key{{"scope", owner}, {"documentId", item["documentId"]}, {"updatedAt", item["updatedAt"]}};
        inspect({"gents", "question", "--stdin"}, [this, owner, item](const QJsonObject &data) {
            const auto question = data["question"].toObject();
            if (data["scope"] != owner || data["item"] != item || !data["sourceHash"].toString().startsWith("sha256:") ||
                !data["title"].isString() || !question["version"].isDouble() || !question["prompt"].isString() ||
                !question["options"].isArray() || !question["multiSelect"].isBool() ||
                !question["allowFreeText"].isBool() || !question["optional"].isBool())
                return failed(data, rows->currentItem());
            controls();
            status->setText("Read-only snapshot. Refresh to check which questions are still open.");
            showQuestion(data, item, question);
        }, QJsonDocument(key).toJson(QJsonDocument::Compact));
    }

    void showQuestion(const QJsonObject &data, const QJsonObject &item, const QJsonObject &question)
    {
        auto *dialog = new QDialog(this);
        dialog->setWindowTitle("Work · Private Gents question");
        dialog->setObjectName("gentsQuestion");
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->resize(880, 640);
        auto *box = new QVBoxLayout(dialog);
        auto *note = new QLabel("Read-only snapshot. To respond, use a Gents client that binds answers to the original question source. "
                                "Reading grants no access and does not confirm delivery.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *body = new QPlainTextEdit;
        body->setObjectName("gentsQuestionBody");
        body->setAccessibleName("Private question and choices, read only");
        body->setReadOnly(true);
        body->setTabChangesFocus(true);
        QString text = "Title: " + data["title"].toString();
        if (data["summary"].isString())
            text += "\nSummary: " + data["summary"].toString();
        text += "\n\nQuestion (v" + QString::number(question["version"].toInt()) + "): " + question["prompt"].toString();
        const auto options = question["options"].toArray();
        for (const auto &value : options) {
            const auto option = value.toObject();
            text += "\n\n[" + option["id"].toString() + "] " + option["label"].toString();
            if (option["description"].isString())
                text += "\nDescription: " + option["description"].toString();
            if (option["prompt"].isString())
                text += "\nPrompt: " + option["prompt"].toString();
        }
        const auto yesNo = [](bool value) { return value ? QString("Yes") : QString("No"); };
        text += "\n\nMultiple choices: " + yesNo(question["multiSelect"].toBool()) +
            " · Free text: " + yesNo(question["allowFreeText"].toBool()) + " · Optional: " + yesNo(question["optional"].toBool());
        if (question["recommendedOrder"].isArray()) {
            text += "\nRecommended order:";
            const auto order = question["recommendedOrder"].toArray();
            for (const auto &id : order)
                text += " [" + id.toString() + "]";
        }
        body->setPlainText(visibleMessage(text));
        box->addWidget(body, 1);
        // Keep the verified route outside the agent-controlled text.
        auto *source = new QPlainTextEdit;
        source->setObjectName("gentsQuestionSource");
        source->setAccessibleName("Exact Gents question source and route, read only");
        source->setReadOnly(true);
        source->setTabChangesFocus(true);
        source->setPlainText("Document: " + item["documentId"].toString() + "\nRequest: " + item["requestId"].toString() +
            "\nAsked: " + item["createdAt"].toString() + " · Updated: " + item["updatedAt"].toString() +
            "\nDeadline: " + item["deadlineAt"].toString("None") + "\nSource: " + data["sourceHash"].toString() +
            "\n\n" + identity(data["scope"].toObject()));
        box->addWidget(new QLabel("Verified session and question source"));
        box->addWidget(source, 1);
        auto *outcome = new QLabel("Open when read. Check the issuer for a later resolution.");
        outcome->setObjectName("gentsQuestionOutcome");
        outcome->setTextFormat(Qt::PlainText);
        outcome->setWordWrap(true);
        outcome->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(outcome);
        auto *bar = new QHBoxLayout;
        auto *check = new QPushButton("Check resolution");
        check->setObjectName("gentsCheckResolution");
        check->setToolTip("Check the same question in Gents. No answer is sent or read.");
        check->setAutoDefault(false);
        bar->addWidget(check);
        auto *evidence = new RequestReaders(dialog, guard, true);
        evidence->hide();
        bar->addWidget(evidence);
        bar->addStretch();
        auto *close = new QPushButton("Close");
        bar->addWidget(close);
        box->addLayout(bar);
        const QJsonObject key{{"scope", data["scope"]}, {"item", item}, {"sourceHash", data["sourceHash"]}};
        connect(check, &QPushButton::clicked, dialog, [this, dialog, check, outcome, key, evidence, origin = visit] {
            evidence->hide();
            evidence->select({});
            outcome->setText("Checking the original question and issuer record…");
            check->setEnabled(false);
            fetch(dialog, QStringList{"gents", "question-state"} + guard,
                  [this, dialog, check, outcome, key, evidence, origin](const QJsonObject &result) {
                if (!dialog->isVisible() || !isVisible() || origin != visit) return;
                check->setEnabled(true);
                const auto observation = result["observation"].toObject();
                const auto state = observation["status"].toString();
                const auto when = observation["resolvedAt"].toString();
                QString message;
                bool resolved = false;
                const bool open = result["pin"] == key && state == "open";
                if (open) {
                    message = "Still open at last check. No resolution recorded.";
                } else if (result["pin"] == key && !when.isEmpty() && state == "dismissed") {
                    resolved = true;
                    message = "Dismissed in Gents · " + when + " · No answer recorded.";
                } else if (result["pin"] == key && !when.isEmpty() && state == "acted" &&
                           !observation["requestId"].toString().isEmpty() && !observation["documentId"].toString().isEmpty() &&
                           !observation["createdAt"].toString().isEmpty() && !observation["lifecycle"].toString().isEmpty()) {
                    resolved = true;
                    evidence->select({{"scope", key["scope"]}, {"requestId", observation["requestId"]},
                                      {"createdAt", observation["createdAt"]}, {"documentId", observation["documentId"]}});
                    evidence->show();
                    message = "Gents accepted a response · " + when + "\nRequest: " + observation["requestId"].toString() +
                        " · State: " + observation["lifecycle"].toString() + "\nDocument: " + observation["documentId"].toString();
                } else {
                    message = "Resolution unknown. " + gentsRepair(result["refused"].toString());
                }
                outcome->setText(visibleMessage(message));
                const auto selection = selected();
                if (key["item"] != selection["item"] || key["scope"] != selection["scope"]) return;
                auto *row = rows->currentItem();
                if (resolved) {
                    rows->setCurrentItem(nullptr);
                    delete row;
                    if (find) find->apply();
                    else rows->publish();
                    status->setText("Gents confirmed the selected question is closed. Refresh the list.");
                } else {
                    evidenceFor(row, open);
                    status->setText(open ? "Still open at last check. Refresh to check the list."
                                         : "Resolution unknown. Last snapshot retained. Refresh before acting.");
                }
                if (attention) attention->reload();
                controls();
            }, QJsonDocument(key).toJson(QJsonDocument::Compact));
        });
        connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
        dialog->open();
    }

    const QJsonObject scope;
    const bool inbox;
    const QStringList guard;
    const qsizetype counted;
    std::optional<InboxReading> returning;
    QByteArray input;
    quint64 visit = 0;
    QObject *lookup = nullptr;
    QString installation, node;
    GentsFind *find = nullptr;
    QJsonObject displayed;
    QPlainTextEdit *route = nullptr;
    QuestionAttention *attention = nullptr;
    GentsRows *rows = new GentsRows;
    QPushButton *read = new QPushButton("Read private question");
    QPushButton *originTasks = new QPushButton("Find linked tasks…");
    ListActivation activation{this, rows, read};
    VisibleChoice choice{rows, activation};
    QPushButton *refresh = new QPushButton("Refresh");
    QLabel *status = new QLabel;
};

QString requestObservation(const QJsonObject &sample)
{
    bool valid = false;
    const auto observed = sample["observedUnixMs"].toString().toLongLong(&valid);
    if (!valid || observed <= 0 || sample["lifecycle"].toString().isEmpty() || !sample["terminal"].isBool()) return {};
    const auto when = QDateTime::fromMSecsSinceEpoch(observed).toUTC().toString(Qt::ISODateWithMs);
    const auto finish = sample["terminal"].toBool()
        ? "Ended · " + sample["terminalizedAt"].toString("Time not recorded")
        : QString("Not finished at last check. Do not resubmit based on a lost terminal.");
    return "Request: " + sample["lifecycle"].toString() + " · Observed: " + when + "\n" + finish;
}

// The first read discloses the destination, not a command. Copy is a
// second read of that exact session with the issuer's review token.
class Continuation final : public QDialog {
public:
    enum Source { Session, Linked };
    Continuation(QWidget *parent, const QJsonObject &owner, const QJsonObject &original, Source source = Session)
        : QDialog(parent), linked(source == Linked), instance(owner), input(original),
          scope(linked ? input["entry"].toObject()["scope"].toObject() : input)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Work · Manual Gents continuation");
        setObjectName("gentsContinuationReview");
        resize(810, 590);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel(linked
            ? "Continue the current state of this session, not the saved request. It may include newer work even if that "
              "request ended. No replay, rollback or fork. Copy rechecks both and copies a local POSIX shell command "
              "with the executable, home and session ID. Gentrix won’t run it or send a message."
            : "Review this session for a local POSIX shell. Copy command rechecks the original and puts "
              "the executable path, home and session ID on your clipboard. Gentrix won’t run it or send a message.");
        note->setWordWrap(true);
        box->addWidget(note);
        proof->setObjectName("gentsContinuationProof");
        proof->setAccessibleName(linked ? "Saved task and request, current Gents session and verified local installation"
                                        : "Original Gents session and verified local installation");
        proof->setReadOnly(true);
        proof->setTabChangesFocus(true);
        box->addWidget(proof, 1);
        auto *warning = new QLabel("The requester is historical. Runtime readiness does not verify current provider sign-in, "
                                   "ownership, pricing or who pays.\n\nRunning the command yourself can start or repair the runtime "
                                   "or ask for setup. If prompted unexpectedly, stop and check the original installation and session. "
                                   "If anything changes, discard the command and review again.");
        warning->setWordWrap(true);
        box->addWidget(warning);
        status->setObjectName("gentsContinuationStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        refresh->setObjectName("gentsContinuationRefresh");
        refresh->setToolTip("F5 · Check the same session again without copying");
        refresh->setAutoDefault(false);
        bar->addWidget(refresh);
        bar->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setDefault(true);
        bar->addWidget(cancel);
        copy->setObjectName("gentsContinuationCopy");
        copy->setAutoDefault(false);
        copy->setEnabled(false);
        bar->addWidget(copy);
        box->addLayout(bar);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(refresh, [this] { check(false); });
        activation.bind(copy, [this] { check(true); });
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        connect(QApplication::clipboard(), &QClipboard::dataChanged, this, &Continuation::cancelCopy);
        open();
        cancel->setFocus();
        check(false);
    }

private:
    void report(const QString &text)
    {
        status->setText(text);
        if (isActiveWindow() && QApplication::activeModalWidget() == this) announce(status, text);
    }

    void withdraw(const QString &text)
    {
        reviewed = {};
        if (linked) proof->clear();
        report(text);
    }

    void cancelCopy()
    {
        activation.cancel();
        if (!lookup || reviewed.isEmpty()) return;
        delete std::exchange(lookup, nullptr);
        withdraw("Copy interrupted. Nothing copied. Refresh to review again.");
    }

    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate || event->type() == QEvent::Hide)
            cancelCopy();
        return QDialog::event(event);
    }

    void check(bool confirm)
    {
        // Refresh also withdraws a pending copy, even if its reply is
        // already buffered. Destroying the owner disconnects that callback.
        delete std::exchange(lookup, nullptr);
        activation.cancel();
        copy->setEnabled(false);
        refresh->setEnabled(confirm);
        QStringList args{"gents", "continuation"};
        if (linked) args << "--linked";
        args << "--stdin";
        if (confirm) {
            args << "--confirm" << reviewed["review"].toString();
            report(linked ? "Rechecking the saved link, request, session and local installation before copying…"
                          : "Rechecking this session, executable and home before copying…");
        } else {
            reviewed = {};
            if (linked) proof->clear();
            else proof->setPlainText(visibleMessage(identity(scope)));
            report(linked ? "Checking the saved link, exact request, session and local installation…"
                          : "Checking the original session and local installation…");
        }
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        lookup = new QObject(this);
        fetch(lookup, args, [this, confirm](const QJsonObject &data) {
            std::exchange(lookup, nullptr)->deleteLater();
            refresh->setEnabled(true);
            const auto issue = data["refused"].toString();
            if (linked && (issue == "missing" || issue == "storage_blocked"))
                return withdraw(issue == "missing"
                    ? "Saved link unavailable. Nothing copied. Reopen Linked history from the original task."
                    : "Private storage blocked. Nothing copied. Check Data health, then reopen Linked history.");
            if (issue == "stale")
                return changed();
            const auto observed = data["observedUnixMs"].toString().toLongLong();
            if (data.contains("refused") || observed <= 0)
                return withdraw("Nothing copied. " + gentsRepair(issue));
            QString observation;
            if (linked) {
                const auto sample = data["status"].toObject();
                const auto ended = sample["terminalizedAt"];
                observation = requestObservation(sample);
                if (data["link"] != input || sample.size() != 4 || observation.isEmpty() ||
                    (!ended.isNull() && (!sample["terminal"].toBool() || ended.toString().isEmpty())))
                    return changed();
                if (confirm) {
                    const auto previous = reviewed["status"].toObject();
                    for (const auto *field : {"lifecycle", "terminal", "terminalizedAt"})
                        if (sample[field] != previous[field]) return changed();
                }
            }
            if (confirm) return finishCopy(data);
            present(data, observed, observation);
        }, QJsonDocument(input).toJson(QJsonDocument::Compact));
    }

    void changed()
    {
        withdraw(linked
            ? "The saved link, request or session review changed. Nothing copied. Refresh to review again. "
              "If the link cannot be verified, reopen Linked history from the original task."
            : "The review changed. Nothing copied. Check the original source and refresh.");
    }

    void present(const QJsonObject &data, qint64 observed, const QString &observation)
    {
        const auto session = data["session"].toObject();
        const auto state = session["state"].toString(), agent = session["agent"].toString();
        const auto executable = data["executable"].toString(), home = data["home"].toString();
        const auto count = session["requestCount"].toString(), readiness = data["readiness"].toString();
        static const QRegularExpression controls("[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}]"), token("\\Asha256:[0-9a-f]{64}\\z");
        if (data["instance"] != instance || session["scope"] != scope || !data["command"].isNull() ||
            data["build"] != "Gents 1.0.0-rc8 · Linux x86-64" ||
            data["sha256"] != "edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72" ||
            !executable.startsWith('/') || !home.startsWith('/') || executable.contains(controls) || home.contains(controls) ||
            readiness.isEmpty() || state.isEmpty() || agent.isEmpty() || count.isEmpty() ||
            (!session["latestRequest"].isNull() && !session["latestRequest"].isString()))
            return report(gentsRepair({}));
        QString blocked;
        if (state != "open" || data["blocked"] == "session_not_open")
            blocked = "This session is not open. Check the original session in Gents. No command available.";
        else if (agent != "ready" || data["blocked"] == "agent_not_ready")
            blocked = "The original agent is not ready. Check that agent in Gents, then refresh. No command available.";
        else if (!data["blocked"].isNull() || !token.match(data["review"].toString()).hasMatch())
            return report(gentsRepair({}));
        if (linked && !blocked.isEmpty()) return report(blocked);

        QString saved;
        if (linked) {
            const auto entry = input["entry"].toObject();
            saved = "task:" + input["task"].toString() + " · Saved request\nRequest: " + entry["requestId"].toString() +
                " · Created: " + entry["createdAt"].toString() + "\nDocument: " + entry["documentId"].toString() +
                "\n" + observation + "\n\n";
        }
        const auto when = QDateTime::fromMSecsSinceEpoch(observed).toUTC().toString(Qt::ISODateWithMs);
        proof->setPlainText(visibleMessage(saved + identity(scope) +
            "\n\nSession state: " + state + " · Requests: " + count +
            "\nLatest observed request: " + session["latestRequest"].toString("unknown") +
            "\nRuntime: " + readiness + " · Agent: " + agent + " · Checked: " + when +
            "\n\n" + data["build"].toString() + "\nExecutable: " + executable + "\nHome: " + home +
            "\nBinary SHA-256: " + data["sha256"].toString()));
        if (!blocked.isEmpty()) return report(blocked);
        reviewed = data;
        copy->setEnabled(true);
        report("Session open · Agent ready. Check the paths and identities before copying. No session resumed.");
    }

    void finishCopy(const QJsonObject &data)
    {
        for (const auto *field : {"instance", "session", "readiness", "executable", "home", "build", "sha256", "blocked", "review"})
            if (data[field] != reviewed[field])
                return changed();
        // Accept only the issuer's canonical single-quoted POSIX invocation.
        const auto quote = [](QString value) { return "'" + value.replace('\'', "'\\''") + "'"; };
        const auto command = data["command"].toString();
        if (command != quote(data["executable"].toString()) + " --home " + quote(data["home"].toString()) +
                       " --continue " + quote(scope["sessionId"].toString()))
            return withdraw("Cannot verify the command. Nothing copied. Check the original Gents installation.");
        if (!isVisible() || QApplication::activeModalWidget() != this)
            return withdraw("Copy interrupted. Nothing copied. Refresh to review again.");
        QApplication::clipboard()->setText(command);
        report("POSIX shell command copied, not run. Refresh for a new review before copying again.");
    }

    const bool linked;
    const QJsonObject instance, input, scope;
    QJsonObject reviewed;
    QObject *lookup = nullptr;
    QPlainTextEdit *proof = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QPushButton *refresh = new QPushButton("Refresh review");
    QPushButton *copy = new QPushButton("Copy command");
    ButtonActivation activation{this};
};

class Work final : public QDialog {
    enum class Query { Adapter, Runtime, Sessions, Exact };
public:
    Work(QWidget *parent, const QJsonObject &owner, const QJsonObject &verified, bool writable, const Ticket &origin,
         const LinkedPreview &preview, const ReviewLog &record, const QString &entry = {},
         std::function<void(const QJsonObject &)> selected = {})
        : QDialog(parent), instance(owner)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Work · Local Gents sessions");
        setObjectName("gentsWork");
        resize(790, 550);
        auto *layout = new QVBoxLayout(this);
        auto *note = new QLabel;
        note->setTextFormat(Qt::PlainText);
        if (selected) {
            setWindowTitle("Session Map · Choose a Gents session");
            note->setText("Map entry: " + entry + "\nRead sessions and inspect one, then bookmark the session or choose a request. "
                          "Nothing is copied or resumed. The map changes only after confirmation.");
        } else {
            note->setText("Session inspection is read-only and uses the configured local Gents rc8 CLI. "
                          "No conversation is started, continued or paired with a terminal. No messages or approvals are sent.");
        }
        note->setWordWrap(true);
        layout->addWidget(note);
        auto *checks = new QHBoxLayout;
        adapter->setObjectName("gentsAdapter");
        adapter->setToolTip("Check the local binary, private home and supported operations without running Gents.");
        runtime->setObjectName("gentsRuntime");
        runtime->setToolTip("Check the configured local runtime without listing sessions or starting an agent.");
        for (auto *button : {adapter, runtime}) {
            button->setAutoDefault(false);
            checks->addWidget(button);
        }
        checks->addStretch();
        if (!selected && (rail = parent->findChild<AgentRail *>())) {
            pin = new QPushButton;
            pin->setObjectName("gentsPinSession");
            pin->setToolTip("Keep this exact session under Agents in this window only. Does not link a terminal or start checks.");
            pin->setAutoDefault(false);
            checks->addWidget(pin);
            counted = new QPushButton;
            counted->setObjectName("gentsPinQuestions");
            counted->setAutoDefault(false);
            counted->setToolTip("Check only the revisions counted for this pin by question delivery. No question text.");
            counted->hide();
            checks->addWidget(counted);
            connect(rail, &AgentRail::updated, this, &Work::countsChanged);
        }
        if (!selected && (focus = parent->findChild<FocusDesk *>())) {
            keep = new QPushButton;
            keep->setObjectName("gentsKeep");
            keep->setAutoDefault(false);
            keep->setToolTip("Keep the inspected session in this window’s Focus desk. No pin, terminal attachment or input control.");
            checks->addWidget(keep);
            connect(focus, &FocusDesk::countChanged, this, [this] { actionsFor(scopeAction->isEnabled()); });
        }
        layout->addLayout(checks);
        status->setObjectName("gentsStatus");
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        layout->addWidget(status);
        auto *hint = choiceHint(rows);
        if (counted) choice.bind(counted, hint, [this, preview] {
            showCountedQuestions(this, instance, preview, "pinned session " + visibleMessage(scope["sessionId"].toString()), activeKeys);
        });
        if (keep) choice.bind(keep, hint, [this] {
            focus->keep({GatherSession{scope, {{"Work / Local Gents / Inspected session", {}}}, {}}});
            status->setText(focus->isVisible() ? "Kept in Focus. Close Work to return to your links."
                                               : "Kept in this window. Close Work and open Focus in the header.");
            announce(status, status->text());
        });
        if (pin) choice.bind(pin, hint, [this] {
            const bool added = rail->toggle(scope, visibleMessage(identity(scope)));
            actionsFor(scopeAction->isEnabled());
            status->setText(added ? "Pinned under Agents in this window. Opening the pin checks the exact session again."
                                  : "Unpinned in this window. No session, task or saved link changed.");
        });
        find = new GentsFind(rows, list, hint, "gentsSession", "Find session, node, agent, requester or state");
        find->changed = [this] { activation.cancel(); cancelContinuation(); };
        rows->installEventFilter(this);
        find->setEnabled(false);
        layout->addWidget(find);
        rows->setObjectName("gentsRows");
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setAccessibleName("Existing Gents sessions. Enter to inspect the exact session.");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Native session", "Session state", "Agent", "Requests", "Created"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        layout->addWidget(rows, 1);
        details->setObjectName("gentsDetails");
        details->setAccessibleName("Gents session identity and observed state");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        layout->addWidget(details, 1);
        auto *bar = new QHBoxLayout;
        list->setObjectName("gentsList");
        inspect->setObjectName("gentsInspect");
        scopeAction->setObjectName(selected ? "gentsUseForMap" : "gentsCopy");
        scopeAction->setText(selected ? "Review session bookmark…" : "Copy scope JSON");
        auto *close = new QPushButton("Close");
        history->setObjectName("gentsHistory");
        queue->setObjectName("gentsPending");
        questions->setObjectName("gentsOpenQuestions");
        inbox->setObjectName("gentsInboxOpen");
        inbox->setToolTip("Check open agent questions across all local Gents sessions. No question text.");
        for (auto *button : {list, inspect, scopeAction, inbox}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        bar->addStretch();
        if (!selected) {
            gather = Gather::inventoryButton(this, instance, preview, activation);
            bar->addWidget(gather);
        }
        layout->addLayout(bar);
        auto *actions = new QHBoxLayout;
        for (auto *button : {history, queue, questions, close}) {
            button->setAutoDefault(false);
            actions->addWidget(button);
        }
        if (!selected) {
            savedTasks = new QPushButton("Saved tasks…");
            savedTasks->setObjectName("gentsSavedTasks");
            savedTasks->setToolTip("Find local task references for this exact session, including earlier keepers. No Gents read.");
            savedTasks->setAutoDefault(false);
            actions->insertWidget(3, savedTasks);
            choice.bind(savedTasks, hint, [this, preview] { showSessionTasks(this, instance, scope, preview); });
            continuation = new QPushButton("Manual continuation…");
            continuation->setObjectName("gentsContinuation");
            continuation->setToolTip("Review a command for this exact session. No launch, input or terminal attachment.");
            continuation->setAutoDefault(false);
            actions->insertWidget(4, continuation);
            choice.bind(continuation, hint, [this] {
                review = new Continuation(this, instance, scope);
                connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, review.data(), &QDialog::reject);
            });
        }
        actions->insertStretch(actions->count() - 1);
        if (selected) {
            for (auto *button : {inbox, queue, questions}) button->hide();
            history->setText("Choose a request…");
            history->setToolTip("Bookmark one physical request instead of the whole session. No message text or read marks.");
        }
        if (!origin.task.isEmpty()) {
            auto *linked = new QPushButton("Linked history…");
            linked->setObjectName("linkedHistory");
            linked->setAutoDefault(false);
            linked->setToolTip("Read the saved reference for task:" + origin.task + ", independent of session selection.");
            actions->insertWidget(3, linked);
            connect(linked, &QPushButton::clicked, this, [this, origin] {
                inspectGentsLink(this, instance, origin.task, origin.target);
            });
        }
        layout->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(adapter, [this] { read(Query::Adapter); });
        activation.bind(runtime, [this] { read(Query::Runtime); });
        connect(list, &QPushButton::clicked, this, [this] { read(Query::Sessions); });
        choice.bind(inspect, hint, [this] { read(Query::Exact); });
        choice.bind(history, hint, [this, writable, origin, record, selected] {
            if (!selected) {
                new Requests(this, instance, scope, Requests::History, writable, origin, record);
                return;
            }
            new Requests(this, instance, scope, Requests::History, false, {}, {},
                [this, at = visit, selected](const QJsonObject &key) {
                    if (at != visit || !history->isEnabled() || key["scope"] != scope) {
                        status->setText("Session changed. Inspect the session and choose a request again.");
                        return;
                    }
                    if (acceptLayer(this, qobject_cast<QDialog *>(parentWidget()))) selected(key);
                });
        });
        choice.bind(queue, hint, [this, writable, record] { new Requests(this, instance, scope, Requests::Queue, writable, {}, record); });
        choice.bind(questions, hint, [this, preview] { new Questions(this, instance, scope, preview); });
        connect(inbox, &QPushButton::clicked, this, [this, preview] { showGentsInbox(this, instance, preview); });
        connect(rows, &QTreeWidget::itemDoubleClicked, this, [this](QTreeWidgetItem *row) {
            if (row == find->selected()) inspect->click();
        });
        connect(rows, &QTreeWidget::currentItemChanged, this, &Work::select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Work::select);
        choice.bind(scopeAction, hint, [this, selected = std::move(selected)] {
            if (selected) {
                const auto verified = scope;
                if (acceptLayer(this, qobject_cast<QDialog *>(parentWidget()))) selected(verified);
                return;
            }
            QApplication::clipboard()->setText(encoded());
            status->setText("Private session identifiers copied. No command or access grant.");
        });
        actionsFor(false);
        open();
        list->setFocus();
        if (!verified.isEmpty()) {
            const auto key = verified["sessions"].toArray().first().toObject()["scope"].toObject();
            present(verified, key, true);
        }
    }

    void followSession(const QJsonObject &key)
    {
        auto *row = rows->append(GentsRows::Session, {key["sessionId"].toString(), "Not checked", "Unknown", "—", key["createdAt"].toString()});
        row->setData(0, Qt::UserRole, key);
        row->setData(0, Qt::UserRole + 1, identity(key));
        find->setEnabled(true);
        find->apply();
        rows->setCurrentItem(row);
        read(Query::Exact);
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        return activation.filter(object, event) || QDialog::eventFilter(object, event);
    }

    QString encoded() const { return QString::fromUtf8(QJsonDocument(scope).toJson(QJsonDocument::Compact)); }

    void cancelContinuation()
    {
        if (review && review->isVisible()) review->reject();
    }

    void actionsFor(bool verified)
    {
        activation.cancel();
        if (!verified) cancelContinuation();
        if (continuation) continuation->setEnabled(verified);
        inspect->setEnabled(list->isEnabled() && !oldSource && !stale && !scope.isEmpty());
        if (gather) gather->setEnabled(list->isEnabled());
        for (auto *button : {scopeAction, history, queue, questions}) button->setEnabled(verified);
        const bool saved = rail && rail->contains(scope);
        const bool held = focus && focus->contains(scope);
        const bool local = verified || (saved && list->isEnabled());
        if (savedTasks) savedTasks->setEnabled(local || (held && list->isEnabled()));
        if (keep) {
            keep->setText(held ? "Kept in Focus" : "Add to Focus");
            keep->setEnabled(verified && !held);
        }
        if (pin) {
            pin->setText(saved ? "Unpin session" : "Pin session");
            pin->setEnabled(local);
            countsChanged();
        }
    }

    void countsChanged()
    {
        const auto next = scopeAction->isEnabled() ? rail->questions(scope) : QSet<QString>{};
        if (activeKeys == next) return;
        // Even the same count can now refer to different requests.
        activation.cancel();
        activeKeys = next;
        counted->setText(QString("Needs you · %1…").arg(activeKeys.size()));
        counted->setVisible(!activeKeys.isEmpty());
    }

    void select()
    {
        const auto *row = find->selected();
        const auto next = row ? row->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
        if (next == scope) return;
        ++visit;
        scope = next;
        actionsFor(false);
        preview();
        if (list->isEnabled() && !stale) status->setText(oldSource ? sourceWarning : "Select an existing session and inspect it to verify its route.");
    }

    void preview()
    {
        if (scope.isEmpty()) details->clear();
        else details->setPlainText("List preview · Session not verified.\n" + identity(scope));
    }

    void read(Query query)
    {
        QStringList args{"gents"};
        if (query == Query::Exact)
            args << "show" << "--stdin";
        else
            args << (query == Query::Adapter ? "adapter" : query == Query::Runtime ? "runtime" : "list");
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        adapter->setEnabled(false);
        runtime->setEnabled(false);
        list->setEnabled(false);
        inbox->setEnabled(false);
        actionsFor(false);
        if (query == Query::Sessions) preview();
        else details->clear();
        if (query != Query::Sessions || !find->isAncestorOf(focusWidget())) rows->setFocus();
        status->setText(query == Query::Adapter ? "Checking the installed adapter without running Gents…" :
                        query == Query::Runtime ? "Checking local Gents readiness without reading sessions…" :
                        query == Query::Sessions && rows->topLevelItemCount() ? "Refreshing · Previous session list for reading only." :
                        "Reading local Gents metadata…");
        fetch(this, args, [this, query, at = visit](const QJsonObject &data) {
            adapter->setEnabled(true);
            runtime->setEnabled(true);
            list->setEnabled(true);
            inbox->setEnabled(true);
            actionsFor(false);
            if (query == Query::Adapter || query == Query::Runtime) return presentCheck(data, query, at == visit);
            // A → B → A is not the visit that requested this inspection.
            if (query == Query::Exact && at != visit) {
                status->setText("Selection changed during inspection. Inspect the current session again.");
                return;
            }
            // List reads never verify a session. Preserve what the user is
            // reading now, not the row that was selected at dispatch.
            const auto wanted = oldSource ? QJsonObject{} : scope;
            const auto place = query == Query::Sessions && !oldSource ? TreePlace::capture(rows) : TreePlace{};
            present(data, wanted, query == Query::Exact);
            place.restore(rows);
        }, query == Query::Exact ? QJsonDocument(scope).toJson(QJsonDocument::Compact) : QByteArray{});
    }

    void presentCheck(const QJsonObject &data, Query query, bool sameVisit)
    {
        const bool local = query == Query::Adapter;
        const auto sample = local ? data["adapter"].toObject() : data;
        const auto observed = sample["observedUnixMs"].toString().toLongLong();
        const auto count = data["runnableAgentCount"];
        const auto installation = sample["installation"].toString(), node = data["nodeDid"].toString();
        const auto access = sample["executeAccess"];
        const bool valid = local ? data["instance"] == instance && !sample["build"].toString().isEmpty() &&
            data["negotiated"].toArray().contains("gents.adapter") && sample["queueEditsEnabled"].isBool() &&
            (access.isBool() || access.isNull()) : !node.isEmpty() && !data["readiness"].toString().isEmpty() &&
            (count.isNull() || count.isDouble());
        if (!valid || installation.isEmpty() || observed <= 0) {
            status->setText((oldSource ? QString(sourceWarning) + " " : stale ? QString(staleWarning) + " " : QString()) + gentsRepair(data["refused"].toString()));
            return;
        }
        const auto when = QDateTime::fromMSecsSinceEpoch(observed).toUTC().toString(Qt::ISODateWithMs);
        const auto *first = rows->topLevelItem(0);
        const auto listed = first ? first->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
        // A different source invalidates every route, even if the user moved
        // through the list while the check was running. Only relisting resets it.
        if (first && (listed["installation"] != installation || (!local && listed["nodeDid"] != node))) {
            oldSource = true;
            actionsFor(false);
        }
        status->setText(oldSource ? sourceWarning : stale ? staleWarning
            : local ? "Adapter checked locally · Runtime and sign-in not checked. No sessions read."
            : first ? "Runtime checked · Session list unchanged. Inspect the exact session again."
                    : "Runtime checked · No sessions read. Choose Read sessions to list them.");
        if (!sameVisit) return;
        if (local) {
            QStringList methods;
            for (const auto &value : data["negotiated"].toArray()) methods << value.toString();
            const auto permission = access.isNull() ? QString("Unknown") : access.toBool() ? QString("Allowed") : QString("Denied");
            const auto policy = sample["queueEditsEnabled"].toBool() ? QString("Enabled by node policy; requires separate review") : QString("Off");
            details->setPlainText(sample["build"].toString() + " · " + when +
                "\nVerified executable: " + visibleMessage(sample["executable"].toString("Path unavailable")) +
                "\nExecution permission: " + permission + " · Private home verified" +
                "\nInstallation: " + installation + "\nQueue edits: " + policy +
                "\n\nNo agent launch, session continuation, message submission or approval through this adapter. "
                "Use Check runtime for availability, then inspect a session separately."
                "\n\nNegotiated operations · Not grants or proof of availability\n" + methods.join(" · ") +
                "\n\nBinary SHA-256: " + sample["sha256"].toString());
            return;
        }
        details->setPlainText("Local Gents rc8 · " + when + "\nReadiness: " + data["readiness"].toString() +
            "\nRunnable agents: " + (count.isNull() ? QString("unknown") : QString::number(count.toInteger())) +
            "\nNode: " + node + "\nInstallation: " + installation +
            "\n\nA reachable runtime does not verify a session, model or billing account.");
    }

    void present(const QJsonObject &data, const QJsonObject &wanted, bool exact)
    {
        const auto sessions = data["sessions"].toArray();
        if (!data["sessions"].isArray() || data["exact"] != exact ||
            (exact && (wanted.isEmpty() || sessions.size() != 1 || sessions.first().toObject()["scope"] != wanted))) {
            auto message = gentsRepair(data["refused"].toString());
            if (exact && ((rail && rail->contains(wanted)) || (focus && focus->contains(wanted))))
                details->setPlainText("Session not verified\n" + visibleMessage(identity(wanted)));
            if (!exact && rows->topLevelItemCount()) {
                stale = true;
                actionsFor(false);
                message += " " + QString(oldSource ? sourceWarning : staleWarning);
            }
            status->setText(message);
            return;
        }
        if (!exact) {
            oldSource = stale = false;
            rows->clear();
        }
        QTreeWidgetItem *match = nullptr;
        for (const auto &value : sessions) {
            const auto entry = value.toObject();
            const auto key = entry["scope"].toObject();
            // A bookmark starts with one verified row; an inspection in
            // the inventory updates just that row, never its neighbours.
            auto *row = exact ? rows->currentItem() : nullptr;
            if (!row) {
                row = rows->append(GentsRows::Session);
                row->setData(0, Qt::UserRole, key);
                row->setText(0, key["sessionId"].toString());
                row->setText(4, key["createdAt"].toString());
            }
            row->setText(1, entry["state"].toString());
            row->setText(2, entry["agent"].toString());
            row->setText(3, entry["requestCount"].toString());
            row->setData(0, Qt::UserRole + 1, identity(key) + "\n" + row->text(1) + "\n" + row->text(2));
            if (key == wanted) match = row;
        }
        find->setEnabled(!sessions.isEmpty());
        find->apply();
        if (match && match->isHidden()) {
            status->setText("The session is hidden by the filter. Clear it and select a session to inspect.");
            return;
        }
        if (rows->currentItem() != match) rows->setCurrentItem(match);
        const auto prefix = "Gents rc8 · Runtime: " + data["readiness"].toString() + " · ";
        if (exact) {
            status->setText(prefix + (rows->topLevelItemCount() > 1
                ? "Selected session verified · Other rows are from the previous list."
                : "Exact session verified · Snapshot only"));
            details->setPlainText(identity(scope) + "\nLatest observed request: " +
                sessions.first().toObject()["latestRequest"].toString("unknown") +
                "\nRequest counts do not establish turn completion, pending approvals or cost.");
            actionsFor(true);
        } else {
            status->setText(prefix + (sessions.isEmpty() ? "No sessions returned."
                : !wanted.isEmpty() && !match ? "Original session not found. Select a session explicitly."
                : "Select an existing session to inspect it."));
        }
    }

    const QJsonObject instance;
    GentsFind *find;
    quint64 visit = 0;
    bool oldSource = false, stale = false;
    AgentRail *rail = nullptr;
    QPushButton *pin = nullptr, *counted = nullptr, *savedTasks = nullptr;
    QPushButton *continuation = nullptr;
    QPointer<Continuation> review;
    QPushButton *gather = nullptr;
    FocusDesk *focus = nullptr;
    QPushButton *keep = nullptr;
    QSet<QString> activeKeys;
    static constexpr auto sourceWarning = "Gents source changed. Previous list only. Choose Read sessions and select a session again.";
    static constexpr auto staleWarning = "Previous session list for reading only. Choose Read sessions to verify the list again.";
    QJsonObject scope;
    QLabel *status = new QLabel("No provider read yet.");
    GentsRows *rows = new GentsRows;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *adapter = new QPushButton("Check adapter");
    QPushButton *runtime = new QPushButton("Check runtime");
    QPushButton *list = new QPushButton("Read sessions");
    QPushButton *inbox = new QPushButton("Question Inbox…");
    QPushButton *inspect = new QPushButton("Inspect exact session");
    QPushButton *history = new QPushButton("Request history…");
    QPushButton *queue = new QPushButton("Pending queue…");
    QPushButton *questions = new QPushButton("Open questions…");
    QPushButton *scopeAction = new QPushButton;
    ListActivation activation{this, rows, inspect};
    VisibleChoice choice{rows, activation};
};
} // namespace

QWidget *practiceInbox(const QJsonArray &questions, const QJsonObject &chosen)
{
    auto *rows = new GentsRows;
    questionColumns(rows, true);
    rows->setAccessibleName("Practice question inbox · sample metadata only");
    rows->setFocusPolicy(Qt::NoFocus);
    rows->setAttribute(Qt::WA_TransparentForMouseEvents);
    rows->setMinimumHeight(115);
    rows->setColumnHidden(2, true);
    for (const auto &entry : questions) {
        auto *row = questionRow(rows, entry.toObject(), true);
        row->setText(4, "Active");
        if (entry == chosen) rows->setCurrentItem(row);
    }
    rows->publish();
    return rows;
}

void showGentsInbox(QWidget *parent, const QJsonObject &instance, const LinkedPreview &preview, InboxSelection selection)
{
    new Questions(parent, instance, {}, preview, selection);
}

void checkTaskQuestions(QObject *owner, const QJsonObject &instance, const QString &revision,
                        std::function<void(QuestionCounts)> done)
{
    fetch(owner, {"gents", "inbox", "--tasks", "--layout", revision, "--instance",
                  instance["boot"].toString(), instance["keeper"].toString()},
          [instance, revision, done = std::move(done)](const QJsonObject &data) {
        QuestionCounts report;
        const auto active = data["active"].toArray();
        const int snoozed = data["snoozed"].toInt(-1);
        if (data["instance"] != instance || data["revision"] != revision || !data["active"].isArray() || snoozed < 0) {
            report.status = data["refused"] == "stale" ? "Layout changed. Refresh the desk and check questions again." :
                data["refused"] == "exhausted" ? "Check limit reached. Inspect individual questions in Question Inbox." :
                "Questions unknown. Check Gents, saved links and local snoozes, then try again.";
        } else {
            report.verified = true;
            int unlinked = 0;
            for (const auto &value : active) {
                const auto entry = value.toObject();
                const auto tasks = entry["tasks"].toArray();
                unlinked += tasks.isEmpty();
                for (const auto &task : tasks) report.byTask[task.toString()].insert(entry["key"].toString());
            }
            report.status = QString("Gents at %1 UTC · %2 active · %3 without a current pane · %4 snoozed")
                .arg(QDateTime::currentDateTimeUtc().toString("HH:mm:ss")).arg(active.size()).arg(unlinked).arg(snoozed);
        }
        done(std::move(report));
    });
}

void GatherSession::fillPaths(QComboBox *path) const
{
    for (const auto &origin : origins) {
        const auto pane = origin.link["target"].toObject()["pane"].toString();
        path->addItem(visibleMessage(origin.path.section('\n', 0, 0)) + (pane.isEmpty() ? QString() : " · " + pane));
    }
    path->setCurrentIndex(origins.size() == 1 ? 0 : -1);
}

QString GatherSession::description() const
{
    auto route = identity(scope);
    for (const auto &origin : origins) route += "\n\n" + origin.path;
    return route;
}

SessionSample::Observation SessionSample::session(const QJsonObject &scope) const
{
    const auto match = listed.constFind(scope);
    if (match != listed.cend()) return *match;
    return {verified ? "Not listed" : "Unknown", "Unknown", "—"};
}

void readGentsSessions(QObject *reader, const QJsonObject &instance, std::function<void(const SessionSample &)> done)
{
    fetch(reader, {"gents", "list", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
          [done = std::move(done)](const QJsonObject &data) {
        SessionSample sample;
        sample.when = QDateTime::currentDateTimeUtc().toString("HH:mm:ss 'UTC'");
        sample.verified = data["exact"] == false && data["sessions"].isArray();
        if (sample.verified) {
            sample.sessions = data["sessions"].toArray();
            for (const auto &value : std::as_const(sample.sessions)) {
                const auto session = value.toObject();
                sample.listed.insert(session["scope"], SessionSample::Observation{session["state"].toString(),
                    session["agent"].toString(), session["requestCount"].toString()});
            }
        } else sample.error = "Session status unknown. " + gentsRepair(data["refused"].toString());
        done(sample);
    });
}

void showGather(QWidget *parent, const QJsonObject &instance, QList<GatherSession> sessions, bool counted,
                const LinkedPreview &preview)
{
    new Gather(parent, instance, std::move(sessions), counted, preview);
}

void showSessionTasks(QWidget *parent, const QJsonObject &instance, const QJsonObject &scope, const LinkedPreview &preview)
{
    (new SavedTasks(parent, preview))->session(scope, instance);
}

void showCountedQuestions(QWidget *parent, const QJsonObject &instance, const LinkedPreview &preview,
                          const QString &source, const QSet<QString> &keys)
{
    if (!keys.isEmpty()) new Questions(parent, instance, {}, preview, InboxSelection::None, source, keys);
}

void showGents(QWidget *parent, const QJsonObject &instance, const QJsonObject &verified, bool writable,
               const Ticket *origin, const LinkedPreview &preview, const ReviewLog &record)
{
    new Work(parent, instance, verified, writable, origin ? *origin : Ticket{}, preview, record);
}

void inspectGentsSession(QWidget *parent, const QJsonObject &instance, const QJsonObject &scope, const LinkedPreview &preview)
{
    auto *work = new Work(parent, instance, {}, false, {}, preview, {});
    work->followSession(scope);
}

void chooseGentsForMap(QDialog *parent, const QJsonObject &instance, const QString &entry,
                       std::function<void(const QJsonObject &)> selected)
{
    new Work(parent, instance, {}, false, {}, {}, {}, entry, std::move(selected));
}

bool showGentsBookmark(QWidget *parent, const QJsonObject &instance, const QJsonObject &entry,
                       const QJsonObject &sample, const QString &description)
{
    const auto observed = requestObservation(sample);
    if (observed.isEmpty()) return false;
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Session Map · Verified Gents request");
    dialog->setObjectName("mapRequest");
    dialog->resize(740, 420);
    auto *box = new QVBoxLayout(dialog);
    auto *status = new QLabel(observed);
    status->setTextFormat(Qt::PlainText);
    status->setObjectName("mapRequestStatus");
    status->setWordWrap(true);
    box->addWidget(status);
    auto *details = new QPlainTextEdit;
    details->setObjectName("mapRequestDetails");
    details->setAccessibleName("Exact request and private bookmark");
    details->setReadOnly(true);
    details->setTabChangesFocus(true);
    details->setPlainText(description);
    box->addWidget(details, 1);
    auto *note = new QLabel("Snapshot only. Nothing resumed, delivered or marked read. Recent history may not include older requests.");
    note->setWordWrap(true);
    box->addWidget(note);
    const QStringList guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()};
    auto *readers = new RequestReaders(dialog, guard);
    readers->select(entry);
    box->addWidget(readers);
    auto *bar = new QHBoxLayout;
    auto *context = new QPushButton("Show in recent history…");
    context->setObjectName("mapRequestHistory");
    auto *close = new QPushButton("Close");
    for (auto *button : {context, close}) {
        button->setAutoDefault(false);
        bar->addWidget(button);
    }
    bar->insertStretch(1);
    box->addLayout(bar);
    auto *activation = new ButtonActivation(dialog);
    activation->setParent(dialog);
    activation->bind(context, [dialog, instance, entry] {
        new Requests(dialog, instance, entry, Requests::Linked, false);
    });
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    dialog->open();
    close->setFocus();
    return true;
}

void inspectGentsLink(QWidget *parent, const QJsonObject &instance, const QString &task, const QJsonObject &target,
                      std::function<void(const QString &)> report)
{
    auto *dialog = new QDialog(parent);
    dialog->setObjectName("gentsLinked");
    dialog->setWindowTitle("Linked history · Local · Read only");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->resize(790, 570);
    auto *box = new QVBoxLayout(dialog);
    auto *status = new QLabel("Checking this task’s saved reference. No Gents connection requested…");
    status->setWordWrap(true);
    status->setObjectName("gentsLinkedStatus");
    status->setTextFormat(Qt::PlainText);
    status->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
    box->addWidget(status);
    auto *details = new QPlainTextEdit;
    details->setReadOnly(true);
    details->setTabChangesFocus(true);
    details->setObjectName("gentsLinkedDetails");
    details->setAccessibleName("Recorded history reference");
    details->setPlainText("task:" + task);
    box->addWidget(details, 1);
    auto *note = new QLabel("A saved Gents link is a return point, not proof of what ran in this terminal. "
                            "Check request reads status only. Nothing is resumed or submitted. Verify task completion separately.");
    note->setWordWrap(true);
    box->addWidget(note);
    auto *activation = new ButtonActivation(dialog);
    activation->setParent(dialog);
    CardReport *onCard = nullptr;
    if (report) {
        onCard = new CardReport(dialog, *activation, "showRequestEvidence",
            "Show the checked request identity, status and observation time on this card. No message or reply.", std::move(report));
        box->addWidget(onCard, 0, Qt::AlignLeft);
    }
    const QStringList guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()};
    auto *readers = new RequestReaders(dialog, guard);
    box->addWidget(readers);
    auto *bar = new QHBoxLayout;
    auto *check = new QPushButton("Check request");
    check->setObjectName("gentsCheckRequest");
    auto *context = new QPushButton("Show in history…");
    context->setObjectName("gentsLinkedContext");
    context->setToolTip("Check for this exact document in the latest 64 requests. Metadata only, no read marks.");
    auto *continuation = new QPushButton("Manual continuation…");
    continuation->setObjectName("gentsLinkedContinuation");
    continuation->setToolTip("Check the saved request and review its session as it is now. No replay or terminal control.");
    for (auto *button : {check, context, continuation}) {
        button->setAutoDefault(false);
        button->setEnabled(false);
        bar->addWidget(button);
    }
    auto *focus = windowFocus(parent);
    QPushButton *keep = nullptr;
    if (focus) {
        keep = new QPushButton("Add to Focus");
        keep->setObjectName("gentsLinkedKeep");
        keep->setEnabled(false);
        keep->setAutoDefault(false);
        keep->setToolTip("Keep this session and the recorded task path as a read-only link. No connection or message read.");
        bar->addWidget(keep);
    }
    auto *close = new QPushButton("Close");
    close->setDefault(true);
    bar->addStretch();
    bar->addWidget(close);
    box->addLayout(bar);
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    dialog->open();
    close->setFocus();
    fetch(dialog, linkCommand("linked", task, target) + guard,
          [dialog, guard, status, details, check, readers, task, target, activation, context, continuation, instance, onCard, focus, keep](const QJsonObject &link) {
        const auto entry = link["entry"].toObject();
        const auto scope = entry["scope"].toObject();
        if (link["task"] != task || link["target"] != target || link["operation"].toString().size() != 32 ||
            link["space"].toString().isEmpty() || link["tab"].toString().isEmpty() || link["tabRevision"].toString().isEmpty() ||
            (!link["project"].isNull() && link["project"].toString().isEmpty()) ||
            scope["sessionId"].toString().isEmpty() || scope["installation"].toString().isEmpty() ||
            scope["nodeDid"].toString().isEmpty() || scope["agentDid"].toString().isEmpty() ||
            scope["requesterDid"].toString().isEmpty() || scope["createdAt"].toString().isEmpty() ||
            entry["documentId"].toString().isEmpty() || entry["requestId"].toString().isEmpty() || entry["createdAt"].toString().isEmpty()) {
            const auto refusal = link["refused"].toString();
            status->setText(refusal == "missing" ? "No saved history link for this task. No session guessed." :
                            refusal == "storage_blocked" ? "Private storage blocked. Check Data health before looking up this task again." :
                            refusal == "unsupported" ? "This host does not support saved Gents links. No session guessed." :
                            "Cannot verify the saved reference. No other session was selected.");
            return;
        }
        status->setText("Saved reference · Read only. Native availability has not been checked.");
        details->setPlainText(linkDetails(link));
        if (keep) {
            auto membership = [focus, keep, scope] {
                const bool kept = focus->contains(scope);
                keep->setText(kept ? "Kept in Focus" : "Add to Focus");
                keep->setEnabled(!kept);
            };
            QObject::connect(focus, &FocusDesk::countChanged, keep, membership);
            membership();
            activation->bind(keep, [focus, keep, scope, task, target, placement = recordedPlacement(link)] {
                const GatherOrigin origin{placement + "\nPane: " + target["pane"].toString() + " · task:" + task,
                                          {{"task", task}, {"target", target}}};
                if (focus->keep({GatherSession{scope, {origin}, {}}}))
                    announce(keep, "Kept in Focus. No session opened or control changed.");
            });
        }
        check->setEnabled(true);
        context->setEnabled(true);
        continuation->setEnabled(true);
        activation->bind(continuation, [dialog, instance, link] {
            auto *review = new Continuation(dialog, instance, link, Continuation::Linked);
            QObject::connect(dialog, &QDialog::finished, review, &QDialog::reject);
        });
        activation->bind(context, [dialog, instance, entry] {
            new Requests(dialog, instance, entry, Requests::Linked, false);
        });
        readers->select(entry);
        activation->bind(check, [dialog, guard, status, check, readers, link, task, target, context, continuation, onCard] {
            readers->setEnabled(false);
            for (auto *button : {check, context, continuation}) button->setEnabled(false);
            if (onCard) onCard->setObservation({});
            status->setText("Checking the saved request with Gents…");
            fetch(dialog, linkCommand("link-check", task, target) + guard, [status, check, readers, link, context, continuation, onCard](const QJsonObject &data) {
                readers->setEnabled(true);
                for (auto *button : {check, context, continuation}) button->setEnabled(true);
                const auto observed = requestObservation(data["status"].toObject());
                if (data["link"] != link || observed.isEmpty()) {
                    status->setText("Request status unknown. " + gentsRepair(data["refused"].toString()));
                    return;
                }
                status->setText(observed);
                if (onCard) onCard->setObservation("Past Gents check · Not refreshed with launch evidence\n" + observed +
                    "\nTask completion and external effects unverified.\n\n" + linkDetails(link));
            });
        });
    });
}
