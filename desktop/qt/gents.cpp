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
#include <QRegularExpression>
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

QString identity(const QJsonObject &scope)
{
    return "Session: " + scope["sessionId"].toString() + "\nNode: " + scope["nodeDid"].toString() +
        "\nAgent: " + scope["agentDid"].toString() + "\nRequester: " + scope["requesterDid"].toString() +
        "\nInstallation: " + scope["installation"].toString() + "\nCreated: " + scope["createdAt"].toString();
}

class Requests final : public QDialog {
public:
    enum View { History, Queue };
    Requests(QWidget *parent, const QJsonObject &instance, const QJsonObject &scope, const QString &pin, View view, bool writable)
        : QDialog(parent), instance(instance), scope(scope), queued(view == Queue),
          guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()},
          args(QStringList{"gents", queued ? "queue" : "requests", pin} + guard)
    {
        setWindowTitle(queued ? "Work · Pending Gents queue" : "Work · Physical Gents requests");
        setObjectName(queued ? "gentsQueue" : "gentsRequests");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(910, 440);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("Session: " + scope["sessionId"].toString() +
            (queued ? "\nPending user messages in Gents order. Groups show compatible neighbors. Running turns and approvals are excluded."
                    : " · Read-only snapshot\nNewest creation time first. Ties use request ID, not queue order. Pending does not mean an approval is needed."));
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
        if (queued && writable) {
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
            connect(earlier, &QPushButton::clicked, this, [this] { review(-1); });
            connect(later, &QPushButton::clicked, this, [this] { review(1); });
        }
        bar->addStretch();
        refresh->setObjectName("gentsRequestRefresh");
        message->setObjectName("gentsReadMessage");
        message->setEnabled(false);
        for (auto *b : {message, refresh, close}) {
            b->setAutoDefault(false);
            bar->addWidget(b);
        }
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &Requests::reject);
        connect(refresh, &QPushButton::clicked, this, &Requests::load);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Requests::controls);
        connect(message, &QPushButton::clicked, this, [this] {
            const auto *row = rows->currentItem();
            if (row && row->isSelected())
                readMessage(this, this->scope, guard, row->text(4), row->text(0), queued ? row->text(3) : QString());
        });
        open();
        load();
    }

private:
    void reject() override
    {
        if (!writing)
            QDialog::reject();
    }

    // Positions are display coordinates only. Both CLI calls bind the full
    // observed queue and the two physical documents, never a row number.
    const QTreeWidgetItem *neighbor(int step) const
    {
        auto *row = rows->currentItem();
        if (snapshot.isEmpty() || !row || !row->isSelected())
            return nullptr;
        const auto index = rows->indexOfTopLevelItem(row);
        const auto entries = snapshot["entries"].toArray();
        const auto group = entries.at(index).toObject().value("group");
        return group.isDouble() && group == entries.at(index + step).toObject().value("group")
            ? rows->topLevelItem(index + step) : nullptr;
    }

    void controls()
    {
        const auto *row = rows->currentItem();
        message->setEnabled(rows->isEnabled() && row && row->isSelected());
        if (earlier) {
            earlier->setVisible(!snapshot.isEmpty());
            later->setVisible(!snapshot.isEmpty());
            earlier->setEnabled(rows->isEnabled() && neighbor(-1));
            later->setEnabled(rows->isEnabled() && neighbor(1));
        }
    }

    void clearSnapshot()
    {
        snapshot = {};
        rows->clear();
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
        const auto encoded = QString::fromUtf8(QJsonDocument(snapshot).toJson(QJsonDocument::Compact));
        fetch(this, QStringList{"gents", "queue-review", encoded, source, destination} + guard,
              [this, source, destination, order, change](const QJsonObject &data) {
            const auto request = data["request"].toObject();
            const auto operation = request["operation"].toString(), token = data["review"].toString();
            static const QRegularExpression id("\\A[0-9a-f]{32}\\z"), digest("\\A[0-9a-f]{64}\\z");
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
        });
    }

    void confirm(const QJsonObject &request, const QString &token, const QString &change)
    {
        auto *dialog = new QDialog(this);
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
        connect(approve, &QPushButton::clicked, dialog, &QDialog::accept);
        connect(dialog, &QDialog::finished, this, [this, request, token, approve](int result) {
            approve->setEnabled(false);
            if (result == QDialog::Accepted)
                return submit(request, token);
            rows->setCurrentItem(nullptr);
            rows->setEnabled(true);
            refresh->setEnabled(true);
            controls();
            status->setText("Move cancelled. Nothing submitted. Select a message to start a new review.");
            rows->setFocus();
        }, Qt::SingleShotConnection);
        dialog->open();
        cancel->setFocus();
    }

    void submit(const QJsonObject &request, const QString &token)
    {
        writing = true;
        close->setEnabled(false);
        clearSnapshot();
        const auto operation = request["operation"].toString();
        outcome->setText("Operation: " + operation);
        outcome->show();
        status->setText("Submitting this move once. Keep the operation ID until confirmed.");
        const auto encoded = QString::fromUtf8(QJsonDocument(request).toJson(QJsonDocument::Compact));
        fetch(this, QStringList{"gents", "queue-move", encoded, token} + guard, [this, operation](const QJsonObject &data) {
            writing = false;
            close->setEnabled(true);
            rows->setEnabled(true);
            refresh->setEnabled(true);
            const auto receipt = data["gents_reordered"].toObject();
            const auto refusal = data["refused"].toString();
            QString result;
            if (receipt["instance"] == instance && receipt["operation"] == operation &&
                receipt["replacements"].toArray().size() == 2 && !receipt["commandId"].toString().isEmpty())
                result = "Move recorded. Both requests were replaced. Inspect the receipt in Operations. This is not proof of delivery.";
            else if (!refusal.isEmpty() && refusal != "unknown" && refusal != "busy")
                result = "Move refused: " + refusal + ". No retry sent.";
            else
                result = "Move unconfirmed. Do not repeat it. Inspect this ID in Operations on the original desk.";
            outcome->setText(result + "\nOperation: " + operation);
            status->setText("Refresh to read the current queue. No previous position will be reused.");
            refresh->setFocus();
        });
    }

    void load()
    {
        // Never arm a move from a previous selection, even if the same
        // physical message survived a refresh.
        const auto *item = earlier ? nullptr : rows->currentItem();
        const auto original = item ? item->text(4) : QString();
        const auto created = item ? item->text(0) : QString();
        const auto document = queued && item ? item->text(3) : QString();
        clearSnapshot();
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
                    cells << request["lifecycle"].toString() << request["admission"].toString() << request["origin"].toString("unknown")
                          << request["requestId"].toString() << request["claimedAt"].toString("unknown") << request["retries"].toString("unknown");
                }
                auto *row = new QTreeWidgetItem(rows, cells);
                if (row->text(4) == original && row->text(0) == created && (!queued || row->text(3) == document))
                    match = row;
            }
            if (earlier && compatible && data["canReorder"].toBool())
                snapshot = data;
            rows->setCurrentItem(match);
            controls();
            QString summary;
            if (queued) {
                summary = requests.isEmpty() ? "No pending user messages." : QString("Pending: %1. Positions can change. This is not a delivery receipt.").arg(requests.size());
                summary += snapshot.isEmpty() ? " Read-only snapshot." :
                    " Select a message to review a move by one position within its group.";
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

    const QJsonObject instance, scope;
    const bool queued;
    const QStringList guard, args;
    QJsonObject snapshot;
    bool writing = false;
    QPushButton *earlier = nullptr, *later = nullptr;
    QLabel *outcome = nullptr;
    QPushButton *close = new QPushButton("Close");
    QPushButton *message = new QPushButton("Read private message");
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *refresh = new QPushButton("Refresh");
    QLabel *status = new QLabel;
};

class Work final : public QDialog {
public:
    Work(QWidget *parent, const QJsonObject &owner, const QJsonObject &verified, bool writable) : QDialog(parent), instance(owner)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Work · Local Gents sessions");
        setObjectName("gentsWork");
        resize(790, 550);
        auto *layout = new QVBoxLayout(this);
        auto *note = new QLabel("Session inspection is read-only and uses the configured local Gents rc8 CLI. "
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
        connect(history, &QPushButton::clicked, this, [this] { new Requests(this, instance, scope, encoded(), Requests::History, false); });
        connect(queue, &QPushButton::clicked, this, [this, writable] { new Requests(this, instance, scope, encoded(), Requests::Queue, writable); });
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
        details->setPlainText("List preview · Inspect to verify the exact session.\n" + identity(scope));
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
            details->setPlainText(identity(scope) + "\nLatest observed request: " +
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

void showGents(QWidget *parent, const QJsonObject &instance, const QJsonObject &verified, bool writable)
{
    new Work(parent, instance, verified, writable);
}
