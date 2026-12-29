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
    if (issue == "identity_changed" || issue == "session_unavailable")
        return "Cannot verify this exact session. Check the runtime, agent and requester, then read sessions again. No replacement was opened.";
    if (issue == "busy" || issue == "timed_out")
        return "Gents reader busy or timed out. Retry when the local node is responsive.";
    if (issue == "unsupported")
        return "This Gentrix node does not support the requested Gents observation. No fallback was attempted.";
    if (issue == "limit")
        return "The session response exceeded the read limit. No partial list is shown. Inspect it in Gents.";
    return "Could not verify this response. Check the original Gentrix node and Gents version.";
}

class Requests final : public QDialog {
public:
    Requests(QWidget *parent, const QJsonObject &instance, const QJsonObject &scope, const QString &pin)
        : QDialog(parent), scope(scope), args{"gents", "requests", pin, "--instance", instance["boot"].toString(), instance["keeper"].toString()}
    {
        setWindowTitle("Work · Physical Gents requests");
        setObjectName("gentsRequests");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(910, 440);
        auto *box = new QVBoxLayout(this);
        auto *note = new QLabel("Session: " + scope["sessionId"].toString() + " · Read-only snapshot\n"
            "Newest creation time first. Ties use request ID, not queue order. Pending does not mean an approval is needed.");
        note->setTextFormat(Qt::PlainText);
        note->setWordWrap(true);
        box->addWidget(note);
        rows->setObjectName("gentsRequestRows");
        rows->setAccessibleName("Physical requests for this exact session");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Created", "Lifecycle", "Admission", "Origin", "Request ID", "Claimed", "Retries"});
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
        for (auto *b : {refresh,close}) {
            b->setAutoDefault(false);
            bar->addWidget(b);
        }
        bar->insertStretch(0);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &Requests::load);
        open();
        load();
    }

private:
    void load()
    {
        const auto *item = rows->currentItem();
        const auto original = item ? item->text(4) : QString();
        rows->clear();
        refresh->setEnabled(false);
        status->setText("Checking session identity and request metadata…");
        fetch(this, args, [this, original](const QJsonObject &data) {
            refresh->setEnabled(true);
            if (data["scope"] != scope || !data["requests"].isArray() || !data["sessionCount"].isString() || !data["limited"].isBool()) {
                status->setText(repair(data["refused"].toString()));
                refresh->setFocus();
                return;
            }
            QTreeWidgetItem *match = nullptr;
            const auto requests = data["requests"].toArray();
            for (const auto &value : requests) {
                const auto request = value.toObject();
                auto *row = new QTreeWidgetItem(rows, {request["createdAt"].toString(), request["lifecycle"].toString(),
                    request["admission"].toString(), request["origin"].toString("unknown"), request["requestId"].toString(),
                    request["claimedAt"].toString("unknown"), request["retries"].toString("unknown")});
                if (row->text(4) == original)
                    match = row;
            }
            rows->setCurrentItem(match);
            const auto count = data["sessionCount"].toString();
            auto message = requests.isEmpty() ? QString("No matching physical requests returned.")
                : QString("Physical requests shown: %1.").arg(requests.size());
            if (data["limited"].toBool())
                message += " Older requests omitted.";
            message += " Separate session count: " + count + ". These observations are not a transcript or a delivery receipt.";
            if (!original.isEmpty() && !match)
                message += " Selected request no longer in this window.";
            status->setText(message);
            if (requests.isEmpty() || (!original.isEmpty() && !match)) refresh->setFocus();
            else rows->setFocus();
        });
    }

    const QJsonObject scope;
    const QStringList args;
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
        for (auto *button : {list, inspect, history, copy, close}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        bar->insertStretch(4);
        layout->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(list, &QPushButton::clicked, this, [this] { read(false); });
        connect(inspect, &QPushButton::clicked, this, [this] { read(true); });
        connect(history, &QPushButton::clicked, this, [this] { new Requests(this, instance, scope, encoded()); });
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
    QPushButton *copy = new QPushButton("Copy scope JSON");
};
} // namespace

void showGents(QWidget *parent, const QJsonObject &instance, const QJsonObject &verified)
{
    new Work(parent, instance, verified);
}
