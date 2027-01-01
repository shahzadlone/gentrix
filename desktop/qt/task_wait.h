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
        condition->addItem("New output since a mark", "bytes");
        form->addRow("&Wait until", condition);
        mark->setObjectName("waitMark");
        mark->setAutoDefault(false);
        mark->setToolTip("Read only the current output counter. A new mark replaces the previous baseline.");
        form->addRow(mark);
        activation.bind(mark, [this] { begin(true); });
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
        mark->setVisible(until == "bytes");
        start->setEnabled(until != "bytes" || !cursor.isEmpty());
        copy->setEnabled(start->isEnabled());
        if (until == "bytes") {
            const QString from = cursor.isEmpty() ? "Mark the current output counter first." : "Since byte " + QString::number(baseline) + ". Checks keep this mark.";
            explanation->setText(from + " Counts echo and invisible controls, not resizes. New bytes don’t prove readiness or success.");
        } else if (until == "exit")
            explanation->setText("Check the original leader. Descendants may still be writing after it exits.");
        else if (until == "drain")
            explanation->setText("Check the original leader and terminal output. Drained output does not mean the pane was removed.");
        else if (until == "pane")
            explanation->setText("Follow the pane across moves. Exit, Park and closing a window do not count as removal.");
        else
            explanation->setText("Check the original tab only, even if this pane moves out. A transfer that retires the tab is not End.");
        result->setText("Read-only. Cancelling or closing stops only this wait.");
    }

    QStringList arguments(bool marking = false) const
    {
        const auto until = condition->currentData().toString();
        const auto limit = QString::number(seconds->value());
        QStringList args;
        if (until == "tab") {
            args << "wait-close" << "--observe" << ticket.tab << limit;
        } else {
            if (marking) args << "output-cursor";
            else if (until == "bytes") args << "wait-output" << "--observe";
            else if (until == "pane") args << "wait-close" << "--observe" << "--pane";
            else args << "wait" << "--observe";
            args << "task:" + ticket.task;
            if (!marking) {
                args << limit;
                if (until == "exit") args << "--exit";
                if (until == "bytes") args << "--after" << cursor;
            }
            args << "--target" << QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact));
        }
        args << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
        return args;
    }

    void begin(bool marking = false)
    {
        if (marking) {
            cursor.clear();
            preview();
        }
        mark->setEnabled(false);
        request = new QObject(this);
        stop->setEnabled(true);
        if (start->hasFocus()) stop->setFocus();
        start->setEnabled(false);
        seconds->setEnabled(false);
        condition->setEnabled(false);
        result->setText("Checking… Cancelling or closing stops only this wait.");
        // The child owns the actual deadline. A stalled transport is not
        // evidence that the condition was still pending at that deadline.
        guard.start((marking ? 0 : seconds->value() * 1000) + 8000);
        fetch(request, arguments(marking), [this, marking](const QJsonObject &data) {
            std::exchange(request, nullptr)->deleteLater();
            if (marking && data["target"] == ticket.target && data["eof"].isBool() && verifiedCounter(data)) {
                baseline = data["parsed"].toString().toULongLong();
                cursor = data["resume"].toString();
                finish(data["eof"].toBool() ? "Marked after output closed. No more bytes expected." : "Output marked. No text read.");
            } else {
                finish(observation(data));
            }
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
        mark->setEnabled(true);
        preview();
        // Do not turn a held cancellation into another wait on release.
        if (stop->hasFocus()) condition->setFocus();
        stop->setEnabled(false);
        result->setText(message);
        announce(result, message);
    }

    bool verifiedCounter(const QJsonObject &data) const
    {
        bool ok;
        const auto parsed = data["parsed"].toString();
        const auto value = parsed.toULongLong(&ok);
        if (!ok || parsed != QString::number(value)) return false;
        // The cursor can become part of a copied shell command. Accept only
        // the canonical counter for this exact terminal, never guest text.
        return data["resume"] == QStringList{owner["boot"].toString(), owner["keeper"].toString(), ticket.pane(),
            ticket.target["occupant"].toString(), ticket.target["run"].toString(), ticket.target["attempt"].toString(), parsed}.join(':');
    }

    QString observation(const QJsonObject &data) const
    {
        if (data["refused"] == "stale") return "Keeper changed or the original target no longer matches. Reopen Activity to choose a new target.";
        if (data["refused"] == "offline") return "Terminal unavailable. This check cannot confirm exit or drained output. Check Activity for the last observations.";
        if (data["refused"] == "unsupported") return "This keeper does not support the selected wait. No completion inferred.";
        if (data["refused"] == "gap") return condition->currentData() == "bytes" ? "Output counter gap. Check the original task before making a new mark." : "Gap in activity. Closure could not be verified. Check again for a fresh snapshot.";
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
        if (until == "bytes") {
            if (!verifiedCounter(data) || !data["eof"].isBool() || cursor.isEmpty()) return unknown;
            const auto parsed = data["parsed"].toString().toULongLong();
            const bool eof = data["eof"].toBool();
            if (parsed < baseline || data["newBytes"] != QString::number(parsed - baseline) || observed != (parsed > baseline) ||
                data["outcome"] != (observed ? "match" : eof ? "eof" : "deadline")) return unknown;
            if (!observed) return eof ? "Output closed without new bytes. This does not establish leader exit." : pending;
            return QString("%1 new bytes since the mark.").arg(parsed - baseline) + (eof ? " Output closed." : " Output still open.");
        }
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
    QPushButton *copy = new QPushButton("Copy command"), *mark = new QPushButton("Mark output");
    QString cursor;
    quint64 baseline = 0;
    ButtonActivation activation{this};
    QTimer guard;
    QObject *request = nullptr;
};
