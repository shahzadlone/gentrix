#pragma once

#include "announce.h"
#include "fetch.h"
#include "list_activation.h"
#include "search.h"

#include <QClipboard>
#include <QComboBox>
#include <QFormLayout>
#include <QPlainTextEdit>
#include <QSpinBox>
#include <QVBoxLayout>
#include <climits>

// Independent of Activity refresh and the desk's current input owner. A wait
// follows one occupant, except for End, which follows one original tab.
class TaskWait final : public QDialog {
public:
    TaskWait(QWidget *desk, const Ticket &source) : QDialog(desk), ticket(source)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("taskWait");
        setWindowTitle("Wait · Local activity");
        resize(620, 405);
        auto *box = new QVBoxLayout(this);
        auto *address = new QPlainTextEdit;
        address->setObjectName("waitAddress");
        address->setAccessibleName("Original local task, pane, run, tab and keeper");
        address->setReadOnly(true);
        address->setTabChangesFocus(true);
        address->setPlainText("task:" + ticket.task + "\nPane " + ticket.pane() + "\nRun " + ticket.target["run"].toString() +
                              "\nOriginal tab " + ticket.tab + "\nKeeper " + owner["keeper"].toString());
        box->addWidget(address);
        auto *form = new QFormLayout;
        condition->setObjectName("waitCondition");
        condition->addItem("Leader exits", "exit");
        condition->addItem("Leader exits and output drains", "drain");
        condition->addItem("Pane is removed or its tab ends", "pane");
        condition->addItem("Original tab ends", "tab");
        form->addRow("&Wait until", condition);
        seconds->setObjectName("waitSeconds");
        seconds->setRange(0, 86400);
        seconds->setSuffix(" s");
        seconds->setSpecialValueText("Check now");
        form->addRow("&Time limit", seconds);
        box->addLayout(form);
        explanation->setWordWrap(true);
        box->addWidget(explanation);
        result->setObjectName("waitResult");
        result->setWordWrap(true);
        result->setTextFormat(Qt::PlainText);
        result->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(result);
        auto *bar = new QHBoxLayout;
        auto *copy = new QPushButton("Copy command");
        copy->setObjectName("waitCopy");
        auto *close = new QPushButton("Close");
        start->setObjectName("waitStart");
        stop->setObjectName("waitCancel");
        for (auto *button : {copy, close, stop, start}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        bar->insertStretch(1, 1);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(seconds, &QSpinBox::valueChanged, this, &TaskWait::preview);
        connect(condition, &QComboBox::currentIndexChanged, this, &TaskWait::preview);
        activation.bind(start, [this] { begin(); });
        activation.bind(stop, [this] { cancel("Wait cancelled. Nothing was stopped."); });
        activation.bind(copy, [this] {
            auto args = arguments();
            // Target is a compact protocol record of identifiers, not guest text.
            const int pin = args.indexOf("--target");
            if (pin >= 0) args[pin + 1] = "'" + args[pin + 1] + "'";
            QApplication::clipboard()->setText("gentrix " + args.join(' '));
            announce(result, "Wait command copied. Not run.");
        });
        guard.setSingleShot(true);
        connect(&guard, &QTimer::timeout, this, [this] { cancel("No reply. The outcome is unknown."); });
        stop->setEnabled(false);
        preview();
        show();
        condition->setFocus();
    }

private:
    void preview()
    {
        activation.cancel();
        start->setText(seconds->value() ? "Start wait" : "Check now");
        const auto until = condition->currentData().toString();
        if (until == "exit")
            explanation->setText("Check the original leader. Descendants may still be writing after it exits.");
        else if (until == "drain")
            explanation->setText("Check the original leader and terminal output. Drained output does not mean the pane was removed.");
        else if (until == "pane")
            explanation->setText("Follow the pane across moves. Exit, Park and closing a window do not count as removal.");
        else
            explanation->setText("Check the original tab only, even if this pane moves out. A transfer that retires the tab is not End.");
        result->setText("Read-only. Cancelling or closing stops only this wait.");
    }

    QStringList arguments() const
    {
        const auto until = condition->currentData().toString();
        const auto limit = QString::number(seconds->value());
        QStringList args;
        if (until == "tab") {
            args << "wait-close" << "--observe" << ticket.tab << limit;
        } else {
            if (until == "pane") args << "wait-close" << "--observe" << "--pane";
            else args << "wait" << "--observe";
            args << "task:" + ticket.task << limit;
            if (until == "exit") args << "--exit";
            args << "--target" << QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact));
        }
        args << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
        return args;
    }

    void begin()
    {
        request = new QObject(this);
        stop->setEnabled(true);
        if (start->hasFocus()) stop->setFocus();
        start->setEnabled(false);
        seconds->setEnabled(false);
        condition->setEnabled(false);
        result->setText("Checking… Cancelling or closing stops only this wait.");
        // The child owns the actual deadline. A stalled transport is not
        // evidence that the condition was still pending at that deadline.
        guard.start(seconds->value() * 1000 + 8000);
        fetch(request, arguments(), [this](const QJsonObject &data) {
            std::exchange(request, nullptr)->deleteLater();
            finish(observation(data));
        }, {}, FetchLifetime::Subscription);
    }

    void cancel(const QString &message)
    {
        delete std::exchange(request, nullptr);
        finish(message);
    }

    void finish(const QString &message)
    {
        guard.stop();
        activation.cancel();
        condition->setEnabled(true);
        seconds->setEnabled(true);
        start->setEnabled(true);
        // Do not turn a held cancellation into another wait on release.
        if (stop->hasFocus()) condition->setFocus();
        stop->setEnabled(false);
        result->setText(message);
        announce(result, message);
    }

    QString observation(const QJsonObject &data) const
    {
        if (data["refused"] == "stale") return "Keeper changed or the original target no longer matches. Reopen Activity to choose a new target.";
        if (data["refused"] == "offline") return "Terminal unavailable. This check cannot confirm exit or drained output. Check Activity for the last observations.";
        if (data["refused"] == "unsupported") return "This keeper does not support the selected wait. No completion inferred.";
        if (data["refused"] == "gap") return "Gap in activity. Closure could not be verified. Check again for a fresh snapshot.";
        const QString unknown = "Could not verify the original target or result. No completion inferred. Refresh Activity.";
        const auto until = condition->currentData().toString();
        if (until == "tab" && data["refused"] == "retired")
            return "Original tab retired when its last pane moved. This was not End. To follow the pane, choose “Pane is removed or its tab ends”.";
        if (until == "tab" && data["refused"] == "missing")
            return "Original tab not found. Neither End nor retirement could be verified. Refresh Activity.";
        if (data["refused"] == "missing")
            return "Original task or pane not found. This does not prove exit or removal. Refresh Activity.";
        if (!data["observed"].isBool() || data["until"] != until) return unknown;
        const bool observed = data["observed"].toBool();
        const QString pending = seconds->value() ? "Time limit reached. Condition not observed." : "Not observed at this check.";
        if (until != "tab" && data["target"] != ticket.target) return unknown;
        if (until == "pane" || until == "tab") {
            const auto tab = data["tab"].toString();
            const auto op = data["operation"].toString();
            if (data["instance"] != owner || tab.isEmpty() || (until == "tab" && (tab != ticket.tab || !data["target"].isNull())) ||
                (observed ? op.isEmpty() : !data["operation"].isNull())) return unknown;
            const auto where = "\nTab " + tab;
            if (!observed) return pending + where;
            return (until == "tab" ? "Original tab ended." : "Pane removed or its tab ended.") + where + "\nOperation " + op;
        }
        const auto code = data["exit"];
        const bool drained = data["eof"].toBool();
        if (!data["eof"].isBool() || (!code.isNull() && code.toInteger(LLONG_MIN) != code.toInt()) ||
            observed != (code.isDouble() && (until == "exit" || drained))) return unknown;
        const auto leader = code.isNull() ? QString("No leader exit observed") : code.toInt() < 0
            ? QString("Leader terminated by signal %1").arg(-code.toInteger()) : QString("Leader exited (%1)").arg(code.toInt());
        return (observed ? QString() : pending + '\n') + leader + (drained ? " · Output drained" : " · Output still open");
    }

    const Ticket ticket;
    const QJsonObject owner = ticket.target["instance"].toObject();
    QComboBox *condition = new QComboBox;
    QSpinBox *seconds = new QSpinBox;
    QLabel *explanation = new QLabel, *result = new QLabel;
    QPushButton *start = new QPushButton, *stop = new QPushButton("Cancel wait");
    ButtonActivation activation{this};
    QTimer guard;
    QObject *request = nullptr;
};
