#include "palette.h"
#include "fetch.h"

#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>

namespace {
QString repair(const QString &issue)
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

// Untrusted input. Preserve ordinary line breaks and script joining, but make
// terminal controls and direction overrides visible rather than executing them.
QString visibleMessage(const QString &text)
{
    QString result;
    result.reserve(text.size());
    for (auto c : text) {
        if ((c.category() == QChar::Other_Control && c != '\n' && c != '\t') ||
            (c.category() == QChar::Other_Format && c != QChar(0x200c) && c != QChar(0x200d)) ||
            c == QChar::LineSeparator || c == QChar::ParagraphSeparator)
            result += QString("⟨U+%1⟩").arg(uint(c.unicode()), 4, 16, QChar('0')).toUpper();
        else
            result += c;
    }
    return result;
}

void readMessage(QWidget *owner, const QJsonObject &scope, const QStringList &guard, const QString &id,
                 const QString &created, const QString &document)
{
    auto *dialog = new QDialog(owner);
    dialog->setWindowTitle("Work · Private Gents message");
    dialog->setObjectName("gentsMessage");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->resize(760, 390);
    auto *box = new QVBoxLayout(dialog);
    auto *origin = new QLabel("Local Gents · Session: " + scope["sessionId"].toString() + "\nRequest: " + id + " · Created: " + created);
    auto *status = new QLabel("Checking the exact request and reading its private text…");
    status->setObjectName("gentsMessageStatus");
    auto *body = new QPlainTextEdit;
    body->setObjectName("gentsMessageBody");
    body->setAccessibleName("Private request text, read only");
    body->setReadOnly(true);
    body->setTabChangesFocus(true);
    auto *note = new QLabel("Stored input only. No reply, attachments or tool records. Control and direction marks are shown as code points. This is not proof of delivery.");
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
    QJsonObject key{{"scope", scope}, {"requestId", id}, {"createdAt", created}};
    const auto pin = QString::fromUtf8(QJsonDocument(scope).toJson(QJsonDocument::Compact));
    QStringList args{"gents", "message", pin, id, created};
    if (!document.isEmpty()) {
        args << "--document" << document;
        key["documentId"] = document;
    }
    fetch(dialog, args + guard, [key, status, body](const QJsonObject &data) {
        if (data["key"] != key || !data["content"].isString() || !data["lifecycle"].isString()) {
            status->setText(repair(data["refused"].toString()));
            return;
        }
        const auto text = data["content"].toString();
        status->setText("Lifecycle after reading: " + data["lifecycle"].toString() + " · "
                        + QString::number(text.toUtf8().size()) + " bytes · Read-only snapshot");
        body->setPlainText(visibleMessage(text));
    });
}

class Requests final : public QDialog {
public:
    enum View { History, Queue };
    Requests(QWidget *parent, const QJsonObject &instance, const QJsonObject &scope, const QString &pin, View view)
        : QDialog(parent), scope(scope), queued(view == Queue), guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()},
          args(QStringList{"gents", queued ? "queue" : "requests", pin} + guard)
    {
        setWindowTitle(queued ? "Work · Pending Gents queue" : "Work · Physical Gents requests");
        setObjectName(queued ? "gentsQueue" : "gentsRequests");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(910, 440);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("Session: " + scope["sessionId"].toString() + " · Read-only snapshot\n" +
            (queued ? "Pending user messages in Gents order. Groups show compatible neighbors, not an edit grant. Excludes running turns and approvals."
                    : "Newest creation time first. Ties use request ID, not queue order. Pending does not mean an approval is needed."));
        note->setTextFormat(Qt::PlainText);
        note->setWordWrap(true);
        box->addWidget(note);
        rows->setObjectName("gentsRequestRows");
        rows->setAccessibleName(queued ? "Pending user messages in native queue order" : "Physical requests for this exact session");
        rows->setRootIsDecorated(false);
        if (queued) {
            rows->setHeaderLabels({"Created", "Position", "Group", "Document ID", "Request ID"});
            rows->header()->moveSection(1, 0);
            rows->header()->moveSection(2, 1);
        } else {
            rows->setHeaderLabels({"Created", "Lifecycle", "Admission", "Origin", "Request ID", "Claimed", "Retries"});
        }
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        status->setObjectName("gentsRequestStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        refresh->setObjectName("gentsRequestRefresh");
        message->setObjectName("gentsReadMessage");
        message->setEnabled(false);
        for (auto *b : {message, refresh, close}) {
            b->setAutoDefault(false);
            bar->addWidget(b);
        }
        bar->insertStretch(0);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &Requests::load);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, [this] {
            const auto *row = rows->currentItem();
            message->setEnabled(row && row->isSelected());
        });
        connect(message, &QPushButton::clicked, this, [this] {
            const auto *row = rows->currentItem();
            if (row && row->isSelected())
                readMessage(this, this->scope, guard, row->text(4), row->text(0), queued ? row->text(3) : QString());
        });
        open();
        load();
    }

private:
    void load()
    {
        const auto *item = rows->currentItem();
        const auto original = item ? item->text(4) : QString();
        const auto created = item ? item->text(0) : QString();
        const auto document = queued && item ? item->text(3) : QString();
        message->setEnabled(false);
        rows->clear();
        refresh->setEnabled(false);
        status->setText(queued ? "Checking the exact pending order…" : "Checking session identity and request metadata…");
        fetch(this, args, [this, original, created, document](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto records = data[queued ? "entries" : "requests"];
            if (data["scope"] != scope || !records.isArray() ||
                (!queued && (!data["sessionCount"].isString() || !data["limited"].isBool()))) {
                status->setText(repair(data["refused"].toString()));
                refresh->setFocus();
                return;
            }
            QTreeWidgetItem *match = nullptr;
            const auto requests = records.toArray();
            for (const auto &value : requests) {
                const auto request = value.toObject();
                QStringList cells{request["createdAt"].toString()};
                if (queued) {
                    const int group = request["group"].toInt();
                    cells << QString::number(rows->topLevelItemCount() + 1) << (group ? QString::number(group) : "Read only")
                          << request["documentId"].toString() << request["requestId"].toString();
                } else {
                    cells << request["lifecycle"].toString() << request["admission"].toString() << request["origin"].toString("unknown")
                          << request["requestId"].toString() << request["claimedAt"].toString("unknown") << request["retries"].toString("unknown");
                }
                auto *row = new QTreeWidgetItem(rows, cells);
                if (row->text(4) == original && row->text(0) == created && (!queued || row->text(3) == document))
                    match = row;
            }
            rows->setCurrentItem(match);
            QString summary;
            if (queued) {
                summary = requests.isEmpty() ? "No pending user messages." : QString("Pending: %1. Positions can change. This is not a delivery receipt.").arg(requests.size());
            } else {
                summary = requests.isEmpty() ? QString("No matching physical requests returned.") : QString("Physical requests shown: %1.").arg(requests.size());
                if (data["limited"].toBool())
                    summary += " Older requests omitted.";
                summary += " Separate session count: " + data["sessionCount"].toString() + ". These observations are not a transcript or a delivery receipt.";
            }
            if (!original.isEmpty() && !match)
                summary += " Selected request no longer in this window.";
            status->setText(summary);
            if (requests.isEmpty() || (!original.isEmpty() && !match)) refresh->setFocus();
            else rows->setFocus();
        });
    }

    const QJsonObject scope;
    const bool queued;
    const QStringList guard, args;
    QPushButton *message = new QPushButton("Read private message");
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *refresh = new QPushButton("Refresh");
    QLabel *status = new QLabel;
};

class Work final : public QDialog {
public:
    Work(QWidget *parent, const QJsonObject &owner, const QJsonObject &verified) : QDialog(parent), instance(owner)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Work · Local Gents sessions");
        setObjectName("gentsWork");
        resize(790, 550);
        auto *layout = new QVBoxLayout(this);
        auto *note = new QLabel("Read-only · Read sessions runs the configured Gents rc8 CLI against the local runtime. "
                                "No conversation is started, continued or paired with a terminal. No messages or approvals are sent.");
        note->setWordWrap(true);
        layout->addWidget(note);
        status->setObjectName("gentsStatus");
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        layout->addWidget(status);
        rows->setObjectName("gentsRows");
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
        copy->setObjectName("gentsCopy");
        auto *close = new QPushButton("Close");
        history->setObjectName("gentsHistory");
        queue->setObjectName("gentsPending");
        for (auto *button : {list, inspect, history, queue, copy, close}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        bar->insertStretch(5);
        layout->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(list, &QPushButton::clicked, this, [this] { read(false); });
        connect(inspect, &QPushButton::clicked, this, [this] { read(true); });
        connect(history, &QPushButton::clicked, this, [this] { new Requests(this, instance, scope, encoded(), Requests::History); });
        connect(queue, &QPushButton::clicked, this, [this] { new Requests(this, instance, scope, encoded(), Requests::Queue); });
        connect(rows, &QTreeWidget::itemActivated, inspect, &QPushButton::click);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Work::select);
        connect(copy, &QPushButton::clicked, this, [this] {
            QApplication::clipboard()->setText(encoded());
            status->setText("Private session identifiers copied. No command or access grant.");
        });
        select();
        open();
        list->setFocus();
        if (!verified.isEmpty()) {
            scope = verified["sessions"].toArray().at(0).toObject()["scope"].toObject();
            present(verified, true);
        }
    }

private:
    QString encoded() const { return QString::fromUtf8(QJsonDocument(scope).toJson(QJsonDocument::Compact)); }

    void select()
    {
        auto *row = rows->currentItem();
        inspect->setEnabled(row);
        copy->setEnabled(false);
        history->setEnabled(false);
        queue->setEnabled(false);
        details->clear();
        if (!row)
            return;
        scope = row->data(0, Qt::UserRole).toJsonObject();
        details->setPlainText("List preview · Inspect to verify the exact session.\n" + identity());
    }

    QString identity() const
    {
        return "Session: " + scope["sessionId"].toString() + "\nNode: " + scope["nodeDid"].toString() +
            "\nAgent: " + scope["agentDid"].toString() + "\nRequester: " + scope["requesterDid"].toString() +
            "\nInstallation: " + scope["installation"].toString() + "\nCreated: " + scope["createdAt"].toString();
    }

    void read(bool exact)
    {
        QStringList args{"gents"};
        if (exact)
            args << "show" << encoded();
        else
            args << "list";
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        list->setEnabled(false);
        rows->clear();
        select();
        status->setText("Reading local Gents metadata…");
        fetch(this, args, [this, exact](const QJsonObject &data) { present(data, exact); });
    }

    void present(const QJsonObject &data, bool exact)
    {
        list->setEnabled(true);
        const auto sessions = data["sessions"].toArray();
        if (!data["sessions"].isArray() || data["exact"] != exact ||
            (exact && (sessions.size() != 1 || sessions.first().toObject()["scope"] != scope))) {
            status->setText(repair(data["refused"].toString()));
            list->setFocus();
            return;
        }
        QTreeWidgetItem *match = nullptr;
        for (const auto &value : sessions) {
            const auto entry = value.toObject();
            const auto key = entry["scope"].toObject();
            auto *row = new QTreeWidgetItem(rows, {key["sessionId"].toString(), entry["state"].toString(),
                entry["agent"].toString(), entry["requestCount"].toString(), key["createdAt"].toString()});
            row->setData(0, Qt::UserRole, key);
            if (key == scope)
                match = row;
        }
        rows->setCurrentItem(match);
        const auto prefix = "Gents rc8 · Runtime: " + data["readiness"].toString() + " · ";
        if (exact) {
            status->setText(prefix + "Exact session verified · Snapshot only");
            details->setPlainText(identity() + "\nLatest observed request: " +
                sessions.first().toObject()["latestRequest"].toString("unknown") +
                "\nRequest counts do not establish turn completion, pending approvals or cost.");
            copy->setEnabled(true);
            history->setEnabled(true);
            queue->setEnabled(true);
            inspect->setFocus();
        } else {
            status->setText(prefix + (sessions.isEmpty() ? "No sessions returned."
                : !scope.isEmpty() && !match ? "Original session not found. Select a session explicitly."
                : "Select an existing session to inspect it."));
            if (sessions.isEmpty() || (!scope.isEmpty() && !match)) list->setFocus();
            else rows->setFocus();
        }
    }

    const QJsonObject instance;
    QJsonObject scope;
    QLabel *status = new QLabel("No provider read yet.");
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *list = new QPushButton("Read sessions");
    QPushButton *inspect = new QPushButton("Inspect exact session");
    QPushButton *history = new QPushButton("Request history…");
    QPushButton *queue = new QPushButton("Pending queue…");
    QPushButton *copy = new QPushButton("Copy scope JSON");
};
} // namespace

void showGents(QWidget *parent, const QJsonObject &instance, const QJsonObject &verified)
{
    new Work(parent, instance, verified);
}
