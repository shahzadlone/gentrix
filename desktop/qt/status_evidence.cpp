#include "status_evidence.h"
#include "announce.h"
#include "fetch.h"
#include "leader_result.h"
#include "list_activation.h"
#include "search.h"

#include <QLabel>
#include <QPlainTextEdit>
#include <QVBoxLayout>

QString rootChangeLabel(const QString &change)
{
    if (change == "foreground") return "Boundary · Foreground changed";
    if (change == "app_changed") return "Boundary · App changed";
    if (change == "prompt") return "Boundary · Prompt";
    if (change == "clear") return "Boundary · Reports cleared";
    if (change == "ended") return "Boundary · Leader exit or output drain";
    return "Reported · " + change;
}

namespace {
QString screenResult(const QJsonObject &screen)
{
    const auto status = screen["status"].toString();
    if (status == "not_requested") return "not requested";
    if (status == "ended") return "skipped · Run ended";
    if (status == "reported") return "skipped · A current status claim takes priority";
    if (status == "released") return "skipped · Earlier output may predate the prompt or clear";
    if (status == "foreground_unknown") return "skipped · Foreground group unknown";
    if (status == "foreground_changed") return "skipped · Foreground changed during inspection";
    if (status == "ambiguous") return "skipped · No single unambiguous foreground process";
    if (status == "suspended") return "skipped · Foreground process suspended";
    if (status == "unrecognized") return "skipped · Executable name not recognized";
    if (status == "no_match") return "no match · No eligible whole row";
    if (status == "matched")
        return QString("matched · %1 on row %2").arg(screen["rule"].toString()).arg(screen["row"].toInt());
    return "inspection unavailable";
}

QString explanation(const QJsonObject &sample)
{
    const auto source = sample["source"].toString();
    const auto state = sample["state"].toString();
    const auto screen = sample["screen"].toObject();
    QString text = "Status: ";
    if (source == "ended") text += "ended · No current status";
    else if (source == "reporter") text += state + " (reporter)";
    else if (source == "osc") text += state + " (OSC root)";
    else if (source == "screen") text += "possibly " + state + " (screen hint only)";
    else text += "unknown";
    text += "\n" + leaderResult(sample["exit"]) + (sample["eof"].toBool() ? " · Output drained" : " · Output open");
    text += " · Frame " + sample["frame"].toString();
    text += " · Foreground group: " + (sample["foreground"].isDouble() ? QString::number(sample["foreground"].toInteger()) : QString("unknown"));
    text += "\n\nScreen: " + screenResult(screen) + QString(" · rule v%1").arg(screen["version"].toInt());
    if (screen["firstRow"].isDouble())
        text += QString("\nLive rows %1–%2 (physical, counted from 1)").arg(screen["firstRow"].toInt()).arg(screen["lastRow"].toInt());
    if (screen["program"].isString()) text += " · Unverified executable name: " + screen["program"].toString();

    const auto reporter = sample["reporter"].toString();
    const auto root = sample["root"].toString();
    text += "\n\nUnverified claims\nReporter: " + sample["reporter"].toString("no status");
    if (sample["sessionClaim"].toBool())
        text += reporter.isEmpty() ? " · Identity-only session claim, not a status" : " · Session claimed";
    else text += " · No session claim";
    text += "\nOSC 7501 root: " + sample["root"].toString("no current status");
    if (!reporter.isEmpty() && !root.isEmpty() && reporter != root)
        text += "\nConflict: reporter and OSC root disagree. Reporter takes priority on a live run.";
    text += QString("\nHelpers: %1 working · %2 blocked · Counted separately from the run’s status")
                .arg(sample["workingHelpers"].toInt()).arg(sample["blockedHelpers"].toInt());
    text += "\nLast OSC timeline change: " + (sample["lastChange"].isNull() ? QString("none") : rootChangeLabel(sample["lastChange"].toString()));
    if (sample["evicted"].toBool()) text += " · Older changes evicted";
    text += "\nPast changes are history, not current claims. A boundary ends the previous claim."
            "\n\nPriority: an ended run has no current status. Otherwise use reporter status, then current OSC root, "
            "then an optional screen hint, otherwise unknown. Even idle takes priority over a hint."
            "\nNo native session checked. Nothing here verifies identity, requests approval or proves completion.";
    return text;
}

class StatusEvidence final : public QDialog {
public:
    StatusEvidence(QWidget *parent, const Ticket &source) : QDialog(parent), ticket(source)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("statusEvidence");
        setWindowTitle("Explain status · Local");
        resize(740, 540);
        auto *layout = new QVBoxLayout(this);
        auto *origin = new QLabel("task:" + ticket.task + " · Run: " + ticket.target["run"].toString());
        origin->setTextFormat(Qt::PlainText);
        origin->setWordWrap(true);
        layout->addWidget(origin);
        details->setObjectName("statusDetails");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setAccessibleName("Program status evidence · Snapshot only");
        layout->addWidget(details, 1);
        auto *notice = new QLabel("Inspect live bottom checks up to the last 8 physical rows once, only if needed. "
                                  "No scrollback or screen text is returned. Refresh reads claims only.");
        notice->setWordWrap(true);
        layout->addWidget(notice);
        auto *bar = new QHBoxLayout;
        auto *inspect = new QPushButton("Inspect live bottom");
        inspect->setObjectName("inspectBottom");
        inspect->setAutoDefault(false);
        activation.bind(inspect, [this] { read(true); });
        bar->addWidget(inspect);
        auto *refresh = new QPushButton("Refresh claims (F5)");
        refresh->setObjectName("refreshStatus");
        refresh->setAutoDefault(false);
        activation.bind(refresh, [this] { read(false); });
        bar->addWidget(refresh);
        bar->addStretch();
        auto *close = new QPushButton("Close");
        close->setAutoDefault(false);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        bar->addWidget(close);
        layout->addLayout(bar);
        open();
        details->setFocus();
        read(false);
    }

private:
    void keyPressEvent(QKeyEvent *key) override
    {
        if (key->key() == Qt::Key_F5 && !key->modifiers() && !layoutCommit(*key)) {
            if (!key->isAutoRepeat()) read(false);
            return;
        }
        QDialog::keyPressEvent(key);
    }

    void read(bool inspect)
    {
        // Keep keyboard focus on the chosen control. A new request cancels
        // both an unfinished gesture and delivery of the previous snapshot.
        activation.cancel();
        delete request;
        request = new QObject(this);
        details->setPlainText(inspect ? "Checking this run and its live bottom…" : "Reading claims only…");
        QStringList args{"reports", "task:" + ticket.task, "--explain"};
        if (inspect) args << "--screen";
        args << "--target" << QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact));
        fetch(request, args, [this, inspect](const QJsonObject &sample) {
            activation.cancel();
            const auto screen = sample["screen"].toObject();
            QString text;
            if (sample["target"] != ticket.target || !sample["frame"].isString() || !sample["source"].isString() ||
                !sample["evicted"].isBool() || !screen["status"].isString() || !screen["version"].isDouble() ||
                (screen["status"] == "not_requested") == inspect) {
                text = sample["refused"] == "unsupported" ? "This host does not support this status check."
                    : "Could not verify evidence for the original run. Refresh Activity before choosing another run.";
            } else text = explanation(sample);
            details->setPlainText(text);
            announce(details, text);
        });
    }

    const Ticket ticket;
    ButtonActivation activation{this};
    QPlainTextEdit *details = new QPlainTextEdit;
    QObject *request = nullptr;
};
} // namespace

QDialog *openStatusEvidence(QWidget *parent, const Ticket &ticket)
{
    return new StatusEvidence(parent, ticket);
}
