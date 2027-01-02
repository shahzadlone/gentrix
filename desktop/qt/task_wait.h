#pragma once

#include "announce.h"
#include "fetch.h"
#include "leader_result.h"
#include "list_activation.h"
#include "method_scope.h"
#include "recovery.h"

#include <QCheckBox>
#include <QClipboard>
#include <QComboBox>
#include <QFormLayout>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QSpinBox>
#include <QVBoxLayout>
#include <algorithm>
#include <climits>
#include <optional>

// Independent of Activity refresh and the desk's current input owner. A wait
// follows one occupant, except for End, which follows one original tab.
class TaskWait final : public QDialog {
public:
    TaskWait(QWidget *desk, const Ticket &source, bool interrupted) : QDialog(desk), ticket(source), interrupted(interrupted)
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
        // The keeper can still attest to layout events after the PTY owner
        // disappears. No process result follows from those events.
        if (!interrupted) {
            condition->addItem("Leader exits", "exit");
            condition->addItem("Leader exits and output drains", "drain");
        } else {
            auto *notice = new QLabel("Terminal owner unavailable. Only layout changes can be checked, not exit or output.");
            notice->setWordWrap(true);
            box->addWidget(notice);
        }
        condition->addItem("Pane is removed or its tab ends", "pane");
        condition->addItem("Original tab ends", "tab");
        if (!interrupted) {
            condition->addItem("New output since a mark", "bytes");
            condition->addItem("Next bell since a mark", "bells");
            condition->addItem("Text appears on screen", "screen");
            condition->addItem("Text appears on screen or in recent history", "recent");
        }
        form->addRow("&Wait until", condition);
        mark->setObjectName("waitMark");
        mark->setAutoDefault(false);
        form->addRow(mark);
        activation.bind(mark, [this] { begin(true); });
        auto *options = new QVBoxLayout(match);
        options->setContentsMargins(0, 0, 0, 0);
        literal->setObjectName("waitLiteral");
        literal->setAccessibleName("Private literal output pattern");
        literal->setInputMethodHints(Qt::ImhSensitiveData | Qt::ImhNoPredictiveText);
        literal->setPlaceholderText("Exact text · case sensitive · spaces count");
        options->addWidget(literal);
        auto *modifiers = new QHBoxLayout;
        recent->setObjectName("waitHistory");
        recent->setAccessibleName("Preceding history rows to check");
        recent->setRange(1, 64);
        recent->setValue(64);
        recent->setSuffix(" history rows");
        line->setObjectName("waitLine");
        physical->setObjectName("waitPhysical");
        physical->setToolTip("Do not join soft wraps, including at the history boundary");
        modifiers->addWidget(recent);
        modifiers->addWidget(line);
        modifiers->addWidget(physical);
        modifiers->addStretch();
        options->addLayout(modifiers);
        form->addRow(match);
        connect(literal, &QLineEdit::textChanged, this, &TaskWait::preview);
        connect(recent, &QSpinBox::valueChanged, this, &TaskWait::preview);
        for (auto *option : {line, physical}) connect(option, &QCheckBox::toggled, this, &TaskWait::preview);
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
        auto *reading = new QHBoxLayout;
        reading->addWidget(result, 1);
        recovery->setObjectName("waitRecovery");
        recovery->setAutoDefault(false);
        auto *checks = new QVBoxLayout;
        checks->addWidget(recovery);
        activation.bind(recovery, [this] { inspectOwnerLoss(this, ticket); });
        receipt->setObjectName("waitReceipt");
        receipt->setAutoDefault(false);
        receipt->setToolTip("Copy a JSON request for gentrix observe. Read only the closing operation’s journal entry, without reconciliation.");
        checks->addWidget(receipt);
        activation.bind(receipt, [this] {
            QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(receiptRead).toJson(QJsonDocument::Compact)));
            announce(result, "Receipt request copied for gentrix observe. Not run.");
        });
        reading->addLayout(checks);
        box->addLayout(reading);
        auto *bar = new QHBoxLayout;
        copy->setObjectName("waitCopy");
        copyRequest->setObjectName("waitRequest");
        copyRequest->setToolTip("Copy one bounded JSON read for gentrix observe. Private text patterns are never copied.");
        auto *close = new QPushButton("Close");
        start->setObjectName("waitStart");
        stop->setObjectName("waitCancel");
        for (auto *button : {copy, copyRequest, close, stop, start}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        bar->insertStretch(2, 1);
        box->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(seconds, &QSpinBox::valueChanged, this, &TaskWait::preview);
        connect(condition, &QComboBox::currentIndexChanged, this, &TaskWait::preview);
        activation.bind(start, [this] { begin(); });
        activation.bind(stop, [this] { cancel("Wait cancelled. Nothing was stopped."); });
        activation.bind(copyRequest, [this] {
            QApplication::clipboard()->setText(QString::fromUtf8(readRequest(false)));
            announce(result, textWait() ? "Request copied without the pattern. Use gentrix observe --file PATH --pattern-stdin."
                                        : "Request copied for gentrix observe. Not run.");
        });
        activation.bind(copy, [this] {
            auto args = arguments();
            // Target is a compact protocol record of identifiers, not guest text.
            const int pin = args.indexOf("--target");
            if (pin >= 0) args[pin + 1] = "'" + args[pin + 1] + "'";
            QApplication::clipboard()->setText("gentrix " + args.join(' '));
            announce(result, textWait() ? "Command copied without the pattern. Supply the literal on stdin without a newline." : "Wait command copied. Not run.");
        });
        guard.setSingleShot(true);
        connect(&guard, &QTimer::timeout, this, [this] { cancel("No reply. The outcome is unknown."); });
        stop->setEnabled(false);
        preview();
        show();
        condition->setFocus();
    }

private:
    bool textWait() const
    {
        const auto value = condition->currentData();
        return value == "screen" || value == "recent";
    }

    struct Counter {
        QString cursor;
        quint64 count = 0;
    };

    bool bellWait() const { return condition->currentData() == "bells"; }
    bool counterWait() const { return bellWait() || condition->currentData() == "bytes"; }
    const Counter &baseline() const { return bellWait() ? bellMark : byteMark; }

    QByteArray readRequest(bool marking) const
    {
        const auto until = condition->currentData().toString();
        const auto method = until == "exit" ? "program.exit" : until == "drain" ? "program.wait" :
                            bellWait() ? "output.bells" : (until == "bytes" || textWait()) ? "output.wait" : "events.subscribe";
        const QJsonObject scope = until == "tab"
            ? QJsonObject{{"tab", QJsonObject{{"instance", owner}, {"id", ticket.tab}}}}
            : QJsonObject{{"task", QJsonObject{{"id", ticket.task}, {"target", ticket.target}}}};
        QJsonObject read{{"version", 1}, {"capability", method}, {"scope", scope}};
        if (!marking) {
            QJsonObject wait{{"until", until}, {"seconds", seconds->value()}};
            if (counterWait()) wait["after"] = baseline().cursor;
            if (textWait()) {
                QJsonObject options{{"line", line->isChecked()}, {"physical", physical->isChecked()}};
                if (until == "recent") options["rows"] = recent->value();
                wait["stdin"] = options;
            }
            read["wait"] = wait;
        }
        return QJsonDocument(read).toJson(QJsonDocument::Compact);
    }

    void clearReceipt()
    {
        receipt->hide();
        receiptRead = {};
    }

    void preview()
    {
        activation.cancel();
        clearReceipt();
        recovery->setVisible(interrupted);
        start->setText(seconds->value() ? "Start wait" : "Check now");
        const auto until = condition->currentData().toString();
        mark->setVisible(counterWait());
        mark->setText(bellWait() ? "Mark bells" : "Mark output");
        match->setVisible(textWait());
        copyRequest->setEnabled(!counterWait() || !baseline().cursor.isEmpty());
        recent->setVisible(until == "recent");
        if (textWait()) {
            const auto text = literal->text();
            const bool invalid = text.toUtf8().size() > 4096 || std::any_of(text.cbegin(), text.cend(), [](QChar c) {
                return c.category() == QChar::Other_Control;
            });
            start->setEnabled(!text.isEmpty() && !invalid);
            copy->setEnabled(true);
            explanation->setText("A quick redraw can hide a match. Matching text does not prove success. Neither copy includes the pattern. For JSON use gentrix observe --file PATH --pattern-stdin.");
            result->setText(invalid ? "Use up to 4096 UTF-8 bytes without controls or a trailing newline." :
                "Read-only. The pattern goes to the local client on stdin, not the task or clipboard.");
            return;
        }
        start->setEnabled(copyRequest->isEnabled());
        copy->setEnabled(start->isEnabled());
        if (counterWait()) {
            const auto &base = baseline();
            QString from;
            if (bellWait()) {
                from = base.cursor.isEmpty() ? "Mark the current bell count first." : QString("Bell count at mark: %1. Checks keep this mark.").arg(base.count);
                explanation->setText(from + " Counts new terminal bells without playing a sound or reading text. A bell does not prove completion.");
            } else {
                from = base.cursor.isEmpty() ? "Mark the current output counter first." : QString("Since byte %1. Checks keep this mark.").arg(base.count);
                explanation->setText(from + " Counts echo and invisible controls, not resizes. New bytes don’t prove readiness or success.");
            }
            mark->setToolTip(explanation->text() + " A new mark replaces this baseline.");
            mark->setAccessibleDescription(mark->toolTip());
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

    QStringList arguments() const
    {
        const auto until = condition->currentData().toString();
        const auto limit = QString::number(seconds->value());
        QStringList args;
        if (until == "tab") {
            args << "wait-close" << "--observe" << ticket.tab << limit;
        } else {
            if (counterWait() || textWait()) args << "wait-output" << "--observe";
            else if (until == "pane") args << "wait-close" << "--observe" << "--pane";
            else args << "wait" << "--observe";
            args << "task:" + ticket.task << limit;
            if (until == "exit") args << "--exit";
            if (counterWait()) args << (bellWait() ? "--after-bell" : "--after") << baseline().cursor;
            if (textWait()) {
                args << "--stdin";
                if (until == "recent") args << "--recent" << QString::number(recent->value());
                else args << "--screen";
                if (line->isChecked()) args << "--line";
                if (physical->isChecked()) args << "--physical";
            }
            args << "--target" << QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact));
        }
        args << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
        return args;
    }

    void begin(bool marking = false)
    {
        clearReceipt();
        if (marking) {
            (bellWait() ? bellMark : byteMark) = {};
            preview();
        }
        mark->setEnabled(false);
        recovery->setEnabled(false);
        request = new QObject(this);
        stop->setEnabled(true);
        if (start->hasFocus()) stop->setFocus();
        start->setEnabled(false);
        seconds->setEnabled(false);
        condition->setEnabled(false);
        match->setEnabled(false);
        result->setText("Checking… Cancelling or closing stops only this wait.");
        // The child owns the actual deadline. A stalled transport is not
        // evidence that the condition was still pending at that deadline.
        guard.start((marking ? 0 : seconds->value() * 1000) + 8000);
        // Use the typed read for marks so unsupported hosts report a refusal,
        // not an empty count. Never include private pattern text in this read.
        const auto input = marking ? readRequest(true) : textWait() ? literal->text().toUtf8() : QByteArray();
        fetch(request, marking ? QStringList{"observe"} : arguments(), [this, marking](const QJsonObject &data) {
            std::exchange(request, nullptr)->deleteLater();
            if (marking && data[bellWait() ? "newBells" : "newBytes"].isNull()) {
                if (const auto sample = verifiedCounter(data)) {
                    (bellWait() ? bellMark : byteMark) = *sample;
                    if (data["eof"].toBool()) finish("Marked after output closed. No more output expected.");
                    else finish(bellWait() ? "Bell count marked. No sound played." : "Output marked. No text read.");
                    return;
                }
            }
            QJsonObject read;
            const auto message = observation(data, read);
            finish(message, data["refused"] == "offline", read);
        }, input, FetchLifetime::Subscription);
    }

    void cancel(const QString &message)
    {
        delete std::exchange(request, nullptr);
        finish(message);
    }

    void finish(const QString &message, bool offline = false, const QJsonObject &read = {})
    {
        guard.stop();
        activation.cancel();
        condition->setEnabled(true);
        match->setEnabled(true);
        seconds->setEnabled(true);
        mark->setEnabled(true);
        preview();
        recovery->setEnabled(true);
        if (offline) recovery->show();
        if (!read.isEmpty()) {
            receiptRead = read;
            receipt->show();
        }
        // Do not turn a held cancellation into another wait on release.
        if (stop->hasFocus()) condition->setFocus();
        stop->setEnabled(false);
        result->setText(message);
        announce(result, message);
    }

    std::optional<Counter> verifiedCounter(const QJsonObject &data) const
    {
        if (data["target"] != ticket.target || !data["eof"].isBool()) return {};
        bool ok;
        const auto count = data[bellWait() ? "bells" : "parsed"].toString();
        const auto value = count.toULongLong(&ok);
        if (!ok || count != QString::number(value)) return {};
        // The cursor can become part of a copied shell command. Accept only
        // the canonical counter for this exact terminal and mark kind.
        QStringList fields{owner["boot"].toString(), owner["keeper"].toString(), ticket.pane(),
            ticket.target["occupant"].toString(), ticket.target["run"].toString(), ticket.target["attempt"].toString(), count};
        if (bellWait()) fields.prepend("bells");
        const auto cursor = fields.join(':');
        if (data["resume"] != cursor) return {};
        return Counter{cursor, value};
    }

    QString observation(const QJsonObject &data, QJsonObject &read) const
    {
        if (data["refused"] == "stale") return "Keeper changed or the original target no longer matches. Reopen Activity to choose a new target.";
        if (data["refused"] == "offline") return "Terminal unavailable. No completion inferred. Recovery details checks for last observations.";
        if (data["refused"] == "unsupported") return "This keeper does not support the selected wait. No completion inferred.";
        if (data["refused"] == "gap") {
            if (textWait()) return "The frame or history changed before the check finished. No match inferred.";
            return counterWait() ? "Output counter gap. Check the original task before making a new mark." : "Gap in activity. Closure could not be verified. Check again for a fresh snapshot.";
        }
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
        if (textWait()) {
            const auto outcome = data["outcome"].toString();
            const auto frame = data["frame"].toString();
            const int rows = data["historyRows"].toInt(-1);
            const bool history = until == "recent" && !data["alternate"].toBool();
            if (!data["alternate"].isBool() || !data["existing"].isBool() || frame.isEmpty() ||
                data["physical"] != physical->isChecked() || data["line"] != line->isChecked() ||
                (observed ? outcome != "match" : (outcome != "deadline" && outcome != "eof") || data["existing"].toBool()) ||
                (history ? !data["historyGap"].isBool() || rows < 0 || rows > recent->value() : !data["historyGap"].isNull() || rows != 0))
                return unknown;
            QString state = observed ? (data["existing"].toBool() ? "Matched the first frame checked." : "Matched a later frame.") :
                outcome == "eof" ? "Output closed without a match." : pending;
            state += "\nFrame " + frame + (data["alternate"].toBool() ? " · Alternate screen only" : " · Screen");
            if (history) state += QString(" + %1 history rows").arg(rows) + (data["historyGap"].toBool() ? " · Earlier history lost" : "");
            return state;
        }
        if (counterWait()) {
            const auto sample = verifiedCounter(data);
            const auto &base = baseline();
            if (!sample || base.cursor.isEmpty() || sample->count < base.count) return unknown;
            const auto delta = sample->count - base.count;
            const bool eof = data["eof"].toBool();
            if (data[bellWait() ? "newBells" : "newBytes"] != QString::number(delta) || observed != (delta != 0) ||
                data["outcome"] != (observed ? "match" : eof ? "eof" : "deadline")) return unknown;
            if (!observed && !eof) return pending;
            const QString unit = bellWait() ? (delta == 1 ? "bell" : "bells") : (delta == 1 ? "byte" : "bytes");
            if (!observed) return "Output closed without new " + unit + ". This does not establish leader exit.";
            return QString("%1 new %2 since the mark.").arg(delta).arg(unit) + (eof ? " Output closed." : " Output still open.");
        }
        if (until == "pane" || until == "tab") {
            const auto tab = data["tab"].toString();
            const auto op = data["operation"].toString();
            const auto closure = data["closure"];
            if (data["instance"] != owner || !destinationId(tab) ||
                (until == "tab" && (tab != ticket.tab || !data["target"].isNull()))) return unknown;
            const auto where = "\nTab " + tab;
            if (!observed) return data["operation"].isNull() && closure.isNull() ? pending + where : unknown;
            if (!destinationId(op) || (closure != "ended" && !(until == "pane" && closure == "removed"))) return unknown;
            const auto request = data["receipt"].toObject();
            if (exactReceipt(request, owner, op)) read = request;
            const QString action = until == "tab" ? "Original tab ended." :
                                   closure == "removed" ? "Pane removed." : "Tab ended with this pane.";
            return action + where + "\nOperation " + op;
        }
        const auto code = data["exit"];
        const bool drained = data["eof"].toBool();
        if (!data["eof"].isBool() || (!code.isNull() && code.toInteger(LLONG_MIN) != code.toInt()) ||
            observed != (code.isDouble() && (until == "exit" || drained))) return unknown;
        return (observed ? QString() : pending + '\n') + leaderResult(code) + (drained ? " · Output drained" : " · Output still open");
    }

    const Ticket ticket;
    const bool interrupted;
    QPushButton *recovery = new QPushButton("Recovery details…");
    QPushButton *receipt = new QPushButton("Copy receipt request");
    QJsonObject receiptRead;
    const QJsonObject owner = ticket.target["instance"].toObject();
    QComboBox *condition = new QComboBox;
    QSpinBox *seconds = new QSpinBox;
    QLabel *explanation = new QLabel, *result = new QLabel;
    QPushButton *start = new QPushButton, *stop = new QPushButton("Cancel wait");
    QPushButton *copy = new QPushButton("Copy command"), *mark = new QPushButton;
    QPushButton *copyRequest = new QPushButton("Copy request");
    QWidget *match = new QWidget;
    QLineEdit *literal = new QLineEdit;
    QSpinBox *recent = new QSpinBox;
    QCheckBox *line = new QCheckBox("Whole line"), *physical = new QCheckBox("Physical rows");
    Counter byteMark, bellMark;
    ButtonActivation activation{this};
    QTimer guard;
    QObject *request = nullptr;
};
