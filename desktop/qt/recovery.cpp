#include "cold_layout.h"
#include "colors.h"
#include "fetch.h"
#include "filtered_tree.h"
#include "host_shell.h"
#include "leader_result.h"
#include "local_field.h"
#include "visible_choice.h"
#include "visible_message.h"
#include "managed_budget.h"
#include "method_scope.h"
#include "omp_history.h"
#include "palette.h"
#include "recovery.h"
#include "rearrange.h"
#include "saved_output.h"

#include <QApplication>
#include <QCheckBox>
#include <QClipboard>
#include <QComboBox>
#include <QDateTime>
#include <QDialog>
#include <QHash>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QScrollArea>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QTabWidget>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <optional>
#include <utility>

QString savedThrough(const QJsonObject &checkpoint)
{
    bool ok = false;
    const auto ms = checkpoint["savedUnixMs"].toString().toLongLong(&ok);
    const auto date = QDateTime::fromMSecsSinceEpoch(ms).toUTC().toString(Qt::ISODateWithMs);
    return (ok && !date.isEmpty() ? "Saved through " + date : QString("Save time unavailable"))
        + (checkpoint["fallback"].toBool() ? " · Fallback: newer generation incomplete" : "")
        + (checkpoint["historyFallback"].toBool() ? " · Earlier layouts incomplete" : "");
}

QString bootComparison(const QJsonObject &original, const QJsonObject &current)
{
    const auto before = original["boot"].toString(), now = current["boot"].toString();
    if (!destinationId(before) || !destinationId(now)) return "Boot comparison unavailable";
    return before == now ? "Same boot ID" : "Different boot ID";
}

QString scopeEvidence(const QJsonObject &record)
{
    QString text;
    auto append = [&text](const QString &label, const QJsonObject &event) {
        if (event.isEmpty()) return;
        text += "\n" + label + " scope";
        if (event["kills"].isString()) text += " · Kernel OOM kills: " + event["kills"].toString();
        const auto report = event["oomd"].toObject();
        if (!report.isEmpty()) {
            const auto reason = report["reason"].toString();
            const QString why = reason == "memory-pressure" ? "memory pressure" : reason == "memory-used" ? "memory and swap use" : "reason unknown";
            text += " · Targeted by systemd-oomd (" + why + ")\nReport received " + report["receivedMs"].toString() + " ms since boot";
        }
        text += QString(" · Victim PID unverified") +
                "\nInvocation: " + event["invocation"].toString() + " · Cgroup: " + event["device"].toString() + ":" + event["inode"].toString() +
                "\nObserved between " + event["sinceMs"].toString() + " and " + event["observedMs"].toString() + " ms since boot";
    };
    append("Workload", record["workloadOom"].toObject());
    append("Terminal owner", record["ownerLoss"].toObject()["ownerOom"].toObject());
    return text;
}

static QString lossFacts(const QJsonObject &record)
{
    const auto loss = record["ownerLoss"].toObject();
    if (loss.isEmpty()) return {};
    auto time = [loss](const char *key) {
        return loss[key].isString() ? loss[key].toString() + " ms since boot" : QString("Unknown");
    };
    return "\nTerminal owner unavailable · Cause · Unknown" + scopeEvidence(record) +
        "\nLast owner update · " + time("lastContactMs") + "\nLoss observed · " + time("observedMs");
}

static bool sameLossPlacement(const QJsonObject &layout, const Ticket &ticket)
{
    if (layout["instance"] != ticket.target["instance"]) return false;
    const auto current = locate(layout, ticket.pane());
    if (!current.task.isEmpty()) return current == ticket;
    // Resource comparison also lists removed panes at the removal revision.
    for (const auto &entry : layout["closed"].toArray()) {
        const auto closed = entry.toObject();
        if (closed["target"] != ticket.target || closed["tab"] != ticket.tab || closed["space"] != ticket.space ||
            closed["revision"] != ticket.revision) continue;
        for (const auto &value : layout["tasks"].toArray()) {
            const auto binding = value.toObject();
            if (binding["run"] == ticket.target["run"]) return binding["task"] == ticket.task;
        }
    }
    return false;
}

// Each observation belongs to this card. A fresh process check never reopens
// a file, folder, snapshot or conversation, nor clears an earlier observation.
static auto addPastChecks(QVBoxLayout *box, QPlainTextEdit *details, ButtonActivation &activation)
{
    auto *checks = new QTabWidget;
    checks->setObjectName("pastRecoveryChecks");
    checks->setAccessibleName("Past checks on this card only");
    checks->setTabBarAutoHide(true);
    checks->hide();
    box->addWidget(checks, 1);
    QObject::connect(checks, &QTabWidget::currentChanged, &activation, &ButtonActivation::cancel);
    return [details, checks, &activation](const QString &kind) {
        auto *page = new QWidget(checks);
        page->hide();
        auto *line = new QHBoxLayout(page);
        auto *past = new QPlainTextEdit;
        past->setObjectName("recovery" + kind + "Observation");
        past->setAccessibleName("Past " + kind.toLower() + " check, independent of process evidence");
        past->setReadOnly(true);
        past->setTabChangesFocus(true);
        past->setMinimumHeight(5 * past->fontMetrics().lineSpacing() + 30);
        past->hide();
        auto *clear = new QPushButton("Clear " + kind.toLower() + " check");
        clear->setObjectName("clear" + kind + "Evidence");
        clear->setAutoDefault(false);
        clear->hide();
        line->addWidget(past, 1);
        line->addWidget(clear);
        page->setFocusProxy(past);
        activation.bind(clear, [details, checks, page, past, clear] {
            past->clear();
            past->hide();
            clear->hide();
            checks->removeTab(checks->indexOf(page));
            if (checks->count()) checks->currentWidget()->setFocus();
            else {
                checks->hide();
                details->setFocus();
            }
        });
        return [checks, page, kind, past, clear](const QString &result) {
            past->setPlainText(result);
            if (checks->indexOf(page) < 0) checks->addTab(page, kind);
            checks->setCurrentWidget(page);
            past->show();
            clear->show();
            checks->show();
            past->setFocus();
        };
    };
}

// A new action or even a temporary cover retires the request before it
// can open a private reader or ask the keyring to unlock the collection.
class RecoveryChecks final : public ButtonActivation {
public:
    using ButtonActivation::ButtonActivation;

    void cancel() override
    {
        ButtonActivation::cancel();
        delete std::exchange(pending, nullptr);
    }

    QObject *pending = nullptr;
};

class TextComparison final : public QLabel {
public:
    SavedTextMark snapshot, copy;

    void compare()
    {
        if (snapshot.id.isEmpty() || copy.id.isEmpty()) {
            clear();
            hide();
            return;
        }
        QString result;
        if (copy.id == snapshot.id) result = "Same snapshot";
        else if (copy.original == snapshot.original) result = "Same original save, different snapshot IDs";
        else if (copy.frame == snapshot.frame) result = "Same frame, separate saves";
        else result = copy.frame < snapshot.frame ? "Earlier frame" : "Later frame";
        // The parser can advance without a repaint, and a resize can change
        // the frame without output. Neither counter is a wall clock.
        if (copy.parsed < snapshot.parsed)
            result += QString(" · %1 fewer parsed PTY bytes").arg(snapshot.parsed - copy.parsed);
        else if (copy.parsed > snapshot.parsed)
            result += QString(" · %1 more parsed PTY bytes").arg(copy.parsed - snapshot.parsed);
        else if (copy.frame != snapshot.frame)
            result += " · Same parsed byte count";
        setText("Copy vs selected snapshot · " + result + ". Latest output unknown.");
        show();
    }
};

static QWidget *textChecks(QDialog *card, RecoveryChecks &activation, const QString &task,
                           const QJsonObject &target, std::optional<OutputAnchor> checkpoint = std::nullopt)
{
    auto *group = new QWidget(card);
    auto *box = new QVBoxLayout(group);
    box->setContentsMargins(0, 0, 0, 0);
    QLabel *notice = nullptr;
    if (!checkpoint) {
        notice = new QLabel("Saved position unavailable. You can still read this run’s saved text.");
        notice->setObjectName("recoveryPositionNotice");
        notice->setWordWrap(true);
        notice->hide();
        box->addWidget(notice);
    }
    auto *comparison = new TextComparison;
    comparison->setObjectName("recoveryTextComparison");
    comparison->setTextFormat(Qt::PlainText);
    comparison->setWordWrap(true);
    comparison->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
    comparison->hide();
    auto observation = [&](const QString &name, const QString &initial, QPushButton *button, auto inspect, SavedTextMark *mark) {
        auto *line = new QHBoxLayout;
        auto *last = new QLabel(initial);
        last->setObjectName(name);
        last->setTextFormat(Qt::PlainText);
        last->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        last->setWordWrap(true);
        line->addWidget(last, 1);
        button->setAutoDefault(false);
        line->addWidget(button);
        box->addLayout(line);
        activation.bind(button, [card, last, task, target, checkpoint, inspect, notice, comparison, mark, &activation] {
            const auto open = [card, last, task, target, inspect, comparison, mark](const OutputAnchor &anchor) {
                inspect(card, task, target, anchor, [last, comparison, mark](const QString &result, const SavedTextMark &checked) {
                    last->setText(result);
                    *mark = checked;
                    comparison->compare();
                });
            };
            // An interrupted layout owns a frozen choice (including no mark).
            // A live loss card instead checks the current device mark on demand.
            if (checkpoint) return open(*checkpoint);
            activation.pending = new QObject(&activation);
            fetch(activation.pending, {"recovery-focus", "position", "task:" + task, "--target",
                  QString::fromUtf8(QJsonDocument(target).toJson(QJsonDocument::Compact))},
                  [card, open, notice, &activation](const QJsonObject &reply) {
                std::exchange(activation.pending, nullptr)->deleteLater();
                if (!card->isVisible() || QApplication::activeModalWidget() != card) return;
                const auto point = reply["position"];
                notice->setVisible(!point.isNull() && !point.isObject());
                open(OutputAnchor::fromJson(point.toObject()));
            });
        });
    };
    auto *local = new QPushButton("Saved text…");
    local->setObjectName("checkRecoverySnapshots");
    local->setToolTip("Check this run’s saved and restored snapshots. The login keyring may ask for access.");
    observation("recoverySnapshotStatus", "Saved text · No snapshot selected for this card.", local, inspectSavedOutput,
                &comparison->snapshot);
    auto *check = new QPushButton("Check text copy…");
    check->setObjectName("checkRecoveryCopy");
    check->setToolTip("Check one encrypted copy for this exact run with the original keyring. No text opened or restored.");
    observation("recoveryCopyStatus", "Separate text copy · Not checked in this window.", check, checkSavedCopy, &comparison->copy);
    box->addWidget(comparison);
    return group;
}

namespace {
using CheckReport = std::function<void(const QString &)>;
void cardFolder(QDialog *card, const QJsonObject &instance, const Ticket &ticket, CheckReport folder, CheckReport file);
}

void inspectOwnerLoss(QWidget *parent, const Ticket &ticket, const QJsonObject &program)
{
    if (ticket.task.isEmpty() || (!program.isEmpty() && (ticket.target != program["target"] || !program["ownerLoss"].isObject()))) return;
    auto *dialog = new QDialog(parent);
    dialog->setObjectName("ownerRecovery");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Terminal owner unavailable · Local · Read only");
    dialog->resize(745, 560);
    auto *box = new QVBoxLayout(dialog);
    auto *summary = new QLabel("Checking the original task, tab and terminal owner…");
    summary->setObjectName("ownerStatus");
    summary->setWordWrap(true);
    box->addWidget(summary);
    auto *details = new QPlainTextEdit;
    details->setReadOnly(true);
    details->setTabChangesFocus(true);
    details->setObjectName("ownerEvidence");
    details->setAccessibleName("Last verified terminal evidence");
    const auto instance = ticket.target["instance"].toObject();
    box->addWidget(details, 1);
    auto *activation = new RecoveryChecks(dialog);
    activation->setParent(dialog);
    const auto pastCheck = addPastChecks(box, details, *activation);
    auto *output = textChecks(dialog, *activation, ticket.task, ticket.target);
    box->addWidget(output);
    auto *buttons = new QHBoxLayout;
    auto *copy = new QPushButton("Copy task reference");
    copy->setObjectName("ownerCopyTask");
    auto *close = new QPushButton("Close");
    auto *history = new QPushButton("Linked history…");
    history->setObjectName("linkedHistory");
    for (auto *button : {history, copy, close}) button->setAutoDefault(false);
    buttons->addWidget(history);
    auto *omp = ompHistoryButton("ownerOmp");
    buttons->addWidget(omp);
    activation->bind(omp, [dialog, instance, ticket] {
        inspectOmpHistory(dialog, instance, ticket.task, ticket.target);
    });
    auto *folder = new QPushButton("Recovery folder…");
    folder->setObjectName("inspectRecoveryFolder");
    folder->setAutoDefault(false);
    buttons->addWidget(folder);
    activation->bind(folder, [dialog, instance, ticket, report = pastCheck("Folder"), file = pastCheck("File")] {
        cardFolder(dialog, instance, ticket, report, file);
    });
    activation->bind(history, [dialog, instance, ticket, report = pastCheck("Request")] {
        inspectGentsLink(dialog, instance, ticket.task, ticket.target, report);
    });
    buttons->addWidget(copy);
    buttons->addStretch();
    buttons->addWidget(close);
    box->addLayout(buttons);
    activation->bind(copy, [task = ticket.task] {
        QApplication::clipboard()->setText("task:" + task);
    });
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    const auto enableChecks = [output, history, omp, folder, copy](bool enabled) {
        output->setEnabled(enabled);
        for (auto *button : {history, omp, folder, copy}) button->setEnabled(enabled);
    };
    const auto display = [summary, details, ticket, instance, enableChecks](const QJsonObject &record) {
        const auto leader = record["exit"].isNull() ? QString("Unknown · No exit observed") : shortLeaderResult(record["exit"]);
        summary->setText("The terminal connection was lost. Nothing was restarted or resent.");
        details->setPlainText("Leader · " + leader + "\nOutput · " + (record["eof"].toBool() ? "Drained" : "Unknown") +
            lossFacts(record) +
            "\n\nTask · task:" + ticket.task + "\nSpace · " + ticket.space + "\nTab · " + ticket.tab + " · Revision " + ticket.revision +
            "\nPane · " + ticket.pane() + "\nRun · " + ticket.target["run"].toString() + "\nAttempt · " + ticket.target["attempt"].toString() +
            "\nKeeper · " + instance["keeper"].toString() + "\nBoot · " + instance["boot"].toString() +
            "\n\nCheck the recovery folder and linked request separately. Backup freshness is unknown. "
            "Verify pending operations and external effects before repeating work.");
        enableChecks(true);
    };
    if (!program.isEmpty()) display(program);
    else {
        enableChecks(false);
        fetch(dialog, {"tabs", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [dialog, ticket, summary, display](const QJsonObject &data) {
            if (!dialog->isVisible()) return;
            if (sameLossPlacement(data["layout"].toObject(), ticket)) {
                for (const auto &value : data["unavailable"].toArray()) {
                    const auto record = value.toObject();
                    if (record["target"] == ticket.target && record["ownerLoss"].isObject()) {
                        display(record);
                        announce(summary, summary->text());
                        return;
                    }
                }
            }
            summary->setText("Could not verify the original placement and owner loss. Close and refresh the list. No other task selected.");
            announce(summary, summary->text());
        });
    }
    dialog->open();
}

namespace {

class FocusReview final : public QDialog {
public:
    FocusReview(QWidget *parent, const Ticket &candidate, const OutputAnchor &held, const DockedProportions &current)
        : QDialog(parent), candidate(candidate), proposedPosition(held.json()), proposedDividers(current.intent), branches(current.branches)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("focusReview");
        setWindowTitle("Recovery focus · This device");
        resize(640, 365);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QLabel("Remember one pane for the next desktop start. A matching live pane opens without "
                                 "requesting input. After a keeper change, only its saved row can be selected in "
                                 "Interrupted layout. Nothing is restarted, unparked or typed.");
        scope->setWordWrap(true);
        box->addWidget(scope);
        auto *privateData = new QLabel("Stores identifiers and optional divider proportions, byte count or reading coordinates on this device. No terminal text, searches, commands, grants or paths. "
                                       "Forgetting this choice does not remove the pane or change the checkpoint.");
        privateData->setWordWrap(true);
        box->addWidget(privateData);
        for (auto *label : {saved, proposed, status}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        box->addStretch();
        saved->setObjectName("savedFocus");
        status->setObjectName("focusStatus");
        proposed->setVisible(!candidate.task.isEmpty());
        proposed->setText("Proposed: task:" + candidate.task + "\nPane: " + candidate.pane());
        track->setObjectName("focusTrackOutput");
        track->setVisible(!candidate.task.isEmpty());
        track->setToolTip("Count PTY output, including control sequences. This does not measure unread messages or work completed.");
        box->addWidget(track);
        position->setObjectName("focusPosition");
        position->setAccessibleName("Remembered reading position");
        position->setToolTip("Hold output with Review to remember the visible row and selection. Rectangles need the same frame and terminal cell boundaries, live or saved.");
        position->hide();
        box->addWidget(position);
        dividers->setObjectName("focusDividers");
        dividers->setAccessibleName("Docked divider proportions for this tab revision");
        dividers->setToolTip("A changed tab skips the proportions. Never restores floating windows, terminal grids or control.");
        dividers->hide();
        box->addWidget(dividers);
        preview->setObjectName("focusDividerPreview");
        preview->setAccessibleName("Docked shares and pane counts on each side of every divider");
        preview->setReadOnly(true);
        preview->setTabChangesFocus(true);
        preview->setLineWrapMode(QPlainTextEdit::NoWrap);
        preview->hide();
        box->addWidget(preview);
        auto *actions = new QHBoxLayout;
        forget->setObjectName("forgetFocus");
        save->setObjectName("saveFocus");
        save->setVisible(!candidate.task.isEmpty());
        for (auto *button : {forget, save}) {
            button->setEnabled(false);
            button->setAutoDefault(false);
            actions->addWidget(button);
        }
        actions->addStretch();
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(save, [this] {
            QStringList args{"save", revision, "task:" + this->candidate.task, "--target",
                             QString::fromUtf8(QJsonDocument(this->candidate.target).toJson(QJsonDocument::Compact))};
            if (track->isChecked()) args << "--track-output";
            const auto sizes = dividers->currentData().toJsonObject();
            if (!sizes.isEmpty()) args << "--dividers" << QString::fromUtf8(QJsonDocument(sizes).toJson(QJsonDocument::Compact));
            const auto point = position->currentData().toJsonObject();
            if (!point.isEmpty()) args << "--position" << QString::fromUtf8(QJsonDocument(point).toJson(QJsonDocument::Compact));
            submit(std::move(args));
        });
        activation.bind(forget, [this] { submit({"forget", revision}); });
        open();
        close->setFocus();
        submit({});
    }
private:
    void reject() override
    {
        if (!writing) QDialog::reject();
    }

    void fitReview()
    {
        // Word-wrapped evidence grows independently of the fixed-height
        // preview. Let the action row move down when either becomes visible.
        const int required = layout()->totalHeightForWidth(width());
        if (height() < required) resize(width(), required);
    }

    void submit(QStringList args)
    {
        const auto action = args.value(0);
        writing = !action.isEmpty();
        forget->setEnabled(false);
        save->setEnabled(false);
        track->setEnabled(false);
        position->setEnabled(false);
        dividers->setEnabled(false);
        status->setText(action.isEmpty() ? "Reading private focus…" : "Updating private focus…");
        args.prepend("recovery-focus");
        fetch(this, args, [this, action](const QJsonObject &data) {
            writing = false;
            const auto value = data["focus"];
            const auto mark = value.toObject(), target = mark["target"].toObject();
            const auto task = mark["task"].toString();
            const bool tracked = mark["parsed"].isString();
            const auto point = mark["position"].toObject();
            const auto sizes = mark["dividers"].toObject();
            revision = mark["revision"].toString("none");
            if ((!value.isNull() && (revision == "none" || task.isEmpty() || !target["pane"].isString())) ||
                (action == "save" && (task != candidate.task || target != candidate.target || tracked != track->isChecked() ||
                                      point != position->currentData().toJsonObject() || sizes != dividers->currentData().toJsonObject())) ||
                (action == "forget" && !value.isNull())) {
                saved->clear();
                status->setText(action.isEmpty() ? "Private focus unavailable. No changes made." :
                                "Change not confirmed. The task, choice or storage may have changed. Reopen to inspect before retrying.");
                return;
            }
            saved->setText(value.isNull() ? "No pane remembered" : "Remembered: task:" + task + "\nPane: " + target["pane"].toString() +
                           (tracked ? "\nOutput counter saved: " + mark["parsed"].toString() + " bytes" : QString()) +
                           (sizes.isEmpty() ? QString() : QString("\n%1 divider shares saved · Tab %2 · Revision %3")
                                .arg(sizes["pairs"].toArray().size()).arg(sizes["tab"].toString(), sizes["revision"].toString())) +
                           (point.isEmpty() ? QString() : "\nReading position saved · Frame " + point["frame"].toString() +
                               (point["rectangle"].toBool() ? " · Rectangle" : "")));
            if (!action.isEmpty()) {
                status->setText(value.isNull() ? "Recovery focus forgotten." : "Recovery focus saved.");
                fitReview();
                return;
            }
            status->clear();
            forget->setEnabled(!value.isNull());
            if (candidate.task.isEmpty()) return;
            const bool same = task == candidate.task && target == candidate.target;
            track->setChecked(same && tracked);
            track->setEnabled(true);
            position->addItem("Do not save a reading position");
            if (same && !point.isEmpty()) {
                position->addItem((point["rectangle"].toBool() ? "Keep saved rectangle · Frame " : "Keep saved position · Frame ") +
                                  point["frame"].toString(), point);
                position->setCurrentIndex(1);
            }
            if (!proposedPosition.isEmpty() && (!same || point != proposedPosition)) {
                const auto held = OutputAnchor::fromJson(proposedPosition);
                const QString what = held.rectangle ? "Save this Review position and rectangle" :
                                     held.start == held.end ? "Save this Review position" : "Save this Review position and selection";
                position->addItem(what + " · Frame " + held.frame, proposedPosition);
            }
            position->setVisible(position->count() > 1);
            position->setEnabled(true);
            dividers->addItem("Do not save divider proportions");
            const auto savedPairs = sizes["pairs"].toArray();
            bool keep = same && sizes["tab"] == candidate.tab && sizes["revision"] == candidate.revision &&
                        savedPairs.size() == branches.size();
            for (int i = 0; keep && i < branches.size(); ++i)
                keep = savedPairs.at(i).toObject()["fork"] == forkId(branches.at(i).toObject(), i);
            if (keep) {
                dividers->addItem("Keep saved divider proportions", sizes);
                dividers->setCurrentIndex(1);
            } else if (same && !sizes.isEmpty()) {
                status->setText("Tab changed. Updating focus will remove the previous divider proportions.");
            }
            if (!proposedDividers.isEmpty() && (!keep || sizes != proposedDividers))
                dividers->addItem("Save current docked proportions for this tab revision", proposedDividers);
            dividers->setVisible(dividers->count() > 1);
            dividers->setEnabled(true);
            const auto showPairs = [this] {
                const auto pairs = dividers->currentData().toJsonObject()["pairs"].toArray();
                QStringList lines;
                if (!pairs.isEmpty()) {
                    const auto extents = splitExtents(branches);
                    const auto describe = [](const QString &edge, int share, int count) {
                        return QString("%1 %2% (%3 %4)").arg(edge).arg(share / 100.0, 0, 'f', 2)
                            .arg(count).arg(count == 1 ? "pane" : "panes");
                    };
                    for (int i = 0; i < pairs.size(); ++i) {
                        const auto pair = pairs.at(i).toObject();
                        const auto branch = branches.at(i).toObject();
                        const auto side = branch["side"].toString();
                        const bool horizontal = side == "left" || side == "right";
                        const bool first = side == "left" || side == "above";
                        const auto incoming = pair["incoming"].toInt();
                        const auto share = first ? incoming : 10000 - incoming;
                        const auto &[a, b] = extents.at(i);
                        lines << "Divider " + pair["fork"].toString() + " · " +
                            describe(horizontal ? "Left" : "Top", share, first ? b.count : a.count) + " · " +
                            describe(horizontal ? "Right" : "Bottom", 10000 - share, first ? a.count : b.count);
                    }
                }
                preview->setPlainText(lines.join('\n'));
                preview->setFixedHeight((qMin<qsizetype>(4, lines.size()) + 1) * preview->fontMetrics().lineSpacing() + 30);
                preview->setVisible(!pairs.isEmpty());
                fitReview();
            };
            connect(dividers, &QComboBox::currentIndexChanged, this, showPairs);
            showPairs();
            const auto offer = [this, same, tracked, point, sizes, existing = !value.isNull()] {
                activation.cancel();
                const bool changed = point != position->currentData().toJsonObject() || sizes != dividers->currentData().toJsonObject();
                save->setEnabled(!same || changed || tracked || track->isChecked());
                save->setText(!same ? (existing ? "Replace saved focus" : "Save focus") : changed ? "Update focus" :
                              !tracked ? "Save counter" : track->isChecked() ? "Update counter" : "Remove counter");
            };
            connect(position, &QComboBox::currentIndexChanged, this, offer);
            connect(dividers, &QComboBox::currentIndexChanged, this, offer);
            connect(track, &QCheckBox::toggled, this, offer);
            offer();
        });
    }

    ButtonActivation activation{this};
    bool writing = false;
    const Ticket candidate;
    const QJsonObject proposedPosition, proposedDividers;
    const QJsonArray branches;
    QComboBox *dividers = new QComboBox;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QComboBox *position = new QComboBox;
    QString revision;
    QLabel *saved = new QLabel, *proposed = new QLabel, *status = new QLabel;
    QCheckBox *track = new QCheckBox("Show output bytes since this save on the next warm return");
    QPushButton *forget = new QPushButton("Forget focus"), *save = new QPushButton("Save focus");
};

QString laterStatus(const QJsonObject &decision)
{
    const auto effect = decision["effect"];
    if (effect == "ended")
        return "End recorded";
    if (effect.toObject().contains("removed"))
        return "Removed";
    if (effect.toObject().contains("signal"))
        return "Stop review · " + effect.toObject()["signal"].toString();
    return "Request unresolved";
}

QString removalResult(const QJsonValue &exit)
{
    return exit.isDouble() ? leaderResult(exit) + " · Output drained before removal"
                           : QStringLiteral("Output drained before removal. Exit code not recorded.");
}

QString exitFacts(const QJsonObject &observation, const QJsonObject &loss)
{
    if (observation.isEmpty()) return loss["drained"].toBool() ? "Leader exit unknown · Output drained" : "Leader exit and final output: unknown.";
    QString text = leaderResult(observation["code"]) + (observation["drained"].toBool() ? " · Output drained" : " · Final output unknown");
    if (observation["code"].toInteger() < 0) text += "\nSignal source unknown.";
    return text + scopeEvidence(observation);
}

QString laterFacts(const QJsonObject &decision, const QJsonObject &observation, const QJsonObject &loss)
{
    if (decision.isEmpty()) return exitFacts(observation, loss) + lossFacts(loss);
    const auto effect = decision["effect"];
    const auto exit = effect.toObject()["removed"].toObject()["exit"];
    QString text = (effect == "unresolved" ? "At this revision: " : "After this snapshot: ")
        + laterStatus(decision) + "\nOperation: " + decision["operation"].toString();
    if (effect.toObject().contains("removed"))
        return text + "\n" + removalResult(exit);
    if (effect == "unresolved")
        text += "\nNo receipt. Dispatch and delivery are unknown.";
    if (observation.isEmpty() && effect.toObject()["signal"] == "exited")
        return text + "\nLeader already exited at review. Exit code unknown." +
            (loss["drained"].toBool() ? " Output drained." : " Final output unknown.") + lossFacts(loss);
    return text + "\n" + exitFacts(observation, loss) + lossFacts(loss);
}

// These rows have no live Page, terminal view, client or operation channel.
struct Evidence final : QTreeWidgetItem {
    using QTreeWidgetItem::QTreeWidgetItem;
    QJsonObject tab;
    QString pane, task, detail, boundary, project;
    QJsonObject target, later, observed, loss;
    QString spaceId, tabId;
    bool expanded = false;

    QVariant data(int column, int role) const override
    {
        if (column || role != Qt::AccessibleDescriptionRole || target.isEmpty())
            return QTreeWidgetItem::data(column, role);
        if (isHidden()) return {};
        QString text = tab.isEmpty() ? "Removed pane · Read only" : "Saved pane · Read only";
        text += " · Space " + spaceId + " · Tab " + tabId + " · Pane " + pane + " · Run " + target["run"].toString();
        if (!task.isEmpty()) text += " · task:" + task;
        return text;
    }

    bool matches(const DestinationAddress &address) const
    {
        return !target.isEmpty() && (address.matchesId(QLatin1String("pane"), pane) ||
               address.matchesId(QLatin1String("task"), task) || address.matchesId(QLatin1String("tab"), tabId) ||
               address.matchesId(QLatin1String("space"), spaceId) || address.matchesProject(project) ||
               address.matchesId(QLatin1String("run"), target["run"].toString()));
    }

    bool canReview() const
    {
        return !task.isEmpty() && !tab.isEmpty() && !tab.contains("end") && later.isEmpty() && observed.isEmpty() && loss.isEmpty();
    }

    OutputAnchor position(const QJsonObject &focus) const
    {
        return focus["task"] == task && focus["target"] == target ?
            OutputAnchor::fromJson(focus["position"].toObject()) : OutputAnchor{};
    }

    void identify(const QJsonObject &target, const QJsonObject &binding)
    {
        this->target = target;
        pane = target["pane"].toString();
        task = binding["task"].toString();
        detail += "\nPane: " + pane + " · Occupant " + target["occupant"].toString()
            + "\nRun: " + target["run"].toString() + "\nAttempt: " + target["attempt"].toString()
            + (task.isEmpty() ? "\nTask: not recorded" : "\ntask:" + task);
        project = binding["project"].toString();
        if (!project.isEmpty())
            detail += "\nProject reference: " + project;
    }
};

QStringList evidenceCommand(const QJsonObject &instance, const QJsonObject &key, bool earlier, const QString &project = {})
{
    QStringList args{"recovery-evidence", "task:" + key["task"].toString(), key["serial"].toString()};
    if (earlier)
        args << "--earlier";
    if (!project.isEmpty())
        args << "--file" << project;
    args << "--target" << QString::fromUtf8(QJsonDocument(key["target"].toObject()).toJson(QJsonDocument::Compact))
         << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
    return args;
}

class FileCheck final : public QDialog {
public:
    FileCheck(QDialog *parent, const QJsonObject &owner, const QJsonObject &evidence, const QString &root,
              QStringList command, CheckReport report)
        : QDialog(parent), instance(owner), record(evidence), root(root), command(std::move(command))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle("Check one file · Local");
        setObjectName("recoveryFile");
        resize(650, 465);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QLabel("task:" + record["key"].toObject()["task"].toString() + "\n" + location());
        scope->setTextFormat(Qt::PlainText);
        scope->setWordWrap(true);
        box->addWidget(scope);
        auto *note = new QLabel("Reads only the named files locally, up to 16 MiB each. No links, folder scan, storage or upload. "
                                "A match does not establish backup freshness or verify a restore.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto field = [&](QLineEdit *edit, const QString &name, const QString &title) {
            edit->setObjectName(name);
            edit->setAccessibleName(title);
            auto *label = new QLabel(title);
            label->setBuddy(edit);
            box->addWidget(label);
            box->addWidget(edit);
            connect(edit, &QLineEdit::textChanged, this, &FileCheck::reset);
        };
        field(path, "recoveryFilePath", "Path relative to this folder");
        field(expected, "recoveryFileExpected", "Expected SHA-256 from a trusted copy (optional)");
        compare->setObjectName("recoveryCompareCopy");
        box->addWidget(compare);
        copy->setObjectName("recoveryCopyPath");
        copy->setAccessibleName("Absolute path to the separate local file");
        copy->setPlaceholderText("/absolute/path/to/separate/file");
        copy->hide();
        box->addWidget(copy);
        connect(copy, &QLineEdit::textChanged, this, &FileCheck::reset);
        connect(compare, &QCheckBox::toggled, this, [this](bool enabled) {
            copy->setVisible(enabled);
            inspect->setText(enabled ? "Compare files" : "Check file");
            reset();
            if (enabled) copy->setFocus();
        });
        result->setObjectName("recoveryFileResult");
        result->setAccessibleName("Local file observation");
        result->setReadOnly(true);
        result->setTabChangesFocus(true);
        box->addWidget(result, 1);
        auto *actions = new QHBoxLayout;
        actions->addStretch();
        onCard->setObjectName("showFileEvidence");
        onCard->setToolTip("Show this check’s paths, dates and digests on this card only. No file contents or reread.");
        onCard->setAutoDefault(false);
        onCard->setEnabled(false);
        actions->addWidget(onCard);
        activation.bind(onCard, [this, parent, report = std::move(report)] {
            auto observation = "Past file check · Not refreshed with launch evidence\nPath: " + path->text() +
                               "\n" + result->toPlainText() + "\n" + location();
            if (compare->isChecked()) observation += "\nSeparate copy: " + copy->text();
            if (!expected->text().isEmpty()) observation += "\nExpected SHA-256: " + expected->text();
            if (acceptLayer(this, parent)) report(observation);
        });
        inspect->setObjectName("recoveryFileCheck");
        inspect->setAutoDefault(false);
        inspect->setEnabled(false);
        actions->addWidget(inspect);
        auto *close = new QPushButton("Close");
        close->setAutoDefault(false);
        actions->addWidget(close);
        box->addLayout(actions);
        activation.bind(inspect, [this] { read(); });
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        open();
        path->setFocus();
    }
private:
    void reset()
    {
        activation.cancel();
        onCard->setEnabled(false);
        result->clear();
        inspect->setEnabled(!path->text().isEmpty() && (!compare->isChecked() || !copy->text().isEmpty()));
    }

    QString location() const
    {
        const auto op = record["operation"].toString();
        return op.isEmpty() ? "Project root: " + visibleMessage(root) :
                              "Recovery folder: " + visibleMessage(root) + "\nSaved by operation: " + op;
    }

    static QString facts(const QJsonObject &file)
    {
        bool ok;
        const auto ms = file["modifiedUnixMs"].toString().toLongLong(&ok);
        const auto date = ok ? QDateTime::fromMSecsSinceEpoch(ms).toUTC().toString(Qt::ISODateWithMs) : QString();
        return file["bytes"].toString() + " bytes · Modified: " + (date.isEmpty() ? "unknown" : date) +
               "\nSHA-256: " + file["sha256"].toString();
    }

    void read()
    {
        inspect->setEnabled(false);
        onCard->setEnabled(false);
        path->setReadOnly(true);
        expected->setReadOnly(true);
        compare->setEnabled(false);
        copy->setReadOnly(true);
        result->setPlainText("Checking the saved task, folder and selected files…");
        QJsonObject request{{"path", path->text()}, {"root", root}};
        if (compare->isChecked())
            request["copy"] = copy->text();
        if (!expected->text().isEmpty())
            request["sha256"] = expected->text();
        fetch(this, command, [this](const QJsonObject &data) {
            path->setReadOnly(false);
            expected->setReadOnly(false);
            copy->setReadOnly(false);
            compare->setEnabled(true);
            inspect->setEnabled(true);
            const auto file = data["file"].toObject();
            const bool paired = compare->isChecked();
            const auto other = file["copy"].toObject();
            const bool reference = !expected->text().isEmpty();
            const auto checks = file["referenceMatches"].toObject();
            const auto complete = [](const QJsonObject &item) {
                return item["sha256"].toString().size() == 64 && item["bytes"].isString();
            };
            if (data["instance"] != instance || data["evidence"] != record || !complete(file) ||
                (paired && !complete(other)) || ((paired || reference) && !file["matches"].isBool()) ||
                (paired && reference && (!checks["selected"].isBool() || !checks["copy"].isBool()))) {
                const auto reason = data["refused"].toString();
                result->setPlainText(reason == "missing" ? (paired ? "File not found. Check both paths." : "File not found under this folder.") :
                    reason == "conflict" ? "These paths name the same file. Choose a separate copy." :
                    reason == "invalid" && paired ? "Enter a relative path and an absolute copy path without dot components. A supplied SHA-256 needs 64 hexadecimal digits." :
                    reason == "invalid" ? "Enter a relative path without dot components and, if supplied, 64 hexadecimal digits." :
                    reason == "exhausted" ? "File or request too large. File limit: 16 MiB." :
                    reason == "denied" ? "Cannot read this path. Check permissions, links, mount boundaries and file type." :
                    reason == "stale" ? "The file, folder, keeper or checkpoint changed. Recheck recovery evidence." :
                    "File observation unavailable. No comparison made.");
                return;
            }
            const bool same = file["matches"].toBool();
            QString comparison = paired ? (same ? "Files match by SHA-256." : "Files differ by SHA-256.") :
                !reference ? "No reference digest supplied." :
                same ? "File matches the supplied SHA-256." : "File differs from the supplied SHA-256.";
            if (paired && reference) {
                const bool selected = checks["selected"].toBool(), restored = checks["copy"].toBool();
                const QString verdict = selected ? (restored ? "Both files match" : "Only the selected file matches") :
                                                   (restored ? "Only the separate copy matches" : "Neither file matches");
                comparison.prepend(verdict + " the supplied SHA-256.\n");
            }
            auto text = comparison + "\nChecked: " + QDateTime::currentDateTimeUtc().toString(Qt::ISODateWithMs) +
                        "\nSelected file · " + facts(file);
            if (paired) text += "\nSeparate copy · " + facts(other);
            result->setPlainText(text);
            onCard->setEnabled(true);
        }, QJsonDocument(request).toJson(QJsonDocument::Compact));
    }
    const QJsonObject instance, record;
    const QString root;
    const QStringList command;
    QLineEdit *path = new QLineEdit, *expected = new QLineEdit;
    QCheckBox *compare = new QCheckBox("Compare with a separate local file");
    QLineEdit *copy = new QLineEdit;
    QPlainTextEdit *result = new QPlainTextEdit;
    QPushButton *inspect = new QPushButton("Check file");
    QPushButton *onCard = new QPushButton("Show on card");
    ButtonActivation activation{this};
};

void cardFolder(QDialog *card, const QJsonObject &instance, const Ticket &ticket, CheckReport folder, CheckReport file)
{
    inspectRecoveryFolder(card, instance, ticket, {}, std::move(folder),
                          [card, instance, ticket, file = std::move(file)](const QJsonObject &link) {
        const auto op = link["operation"].toString();
        const QJsonObject key{{"task", ticket.task}, {"target", ticket.target}};
        const QString root = link["entry"].toObject()["path"].toString();
        QStringList args{"recovery-folder", "file", "task:" + ticket.task, "--target",
                         QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact)),
                         "--operation", op, "--instance", instance["boot"].toString(), instance["keeper"].toString()};
        new FileCheck(card, instance, {{"key", key}, {"operation", op}}, root, std::move(args), file);
    });
}

// A historical launch receipt must not go through live operation inspection:
// that path can reconcile unresolved requests. No launch callback in this view.
class RecoveryCard final : public QDialog {
public:
    RecoveryCard(QWidget *parent, const Evidence &item, const QJsonObject &checkpoint, const QJsonObject &owner)
        : QDialog(parent), instance(owner), project(item.project), serial(checkpoint["serial"].toString()),
          saved(checkpoint["savedUnixMs"].toString()), fallback(checkpoint["fallback"].toBool()),
          earlier(checkpoint["earlier"].toBool()),
          key{{"task", item.task}, {"target", item.target}, {"serial", serial}}, later(item.later), observed(item.observed), loss(item.loss)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("recoveryCard");
        setWindowTitle("Recovery evidence · Local · Read only");
        resize(745, 600);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QLabel("task:" + item.task + "\n" + savedThrough(checkpoint) + " · Generation " + serial);
        scope->setTextFormat(Qt::PlainText);
        scope->setWordWrap(true);
        scope->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(scope);
        details->setObjectName("recoveryEvidence");
        details->setAccessibleName("Independent recovery observations");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        box->addWidget(details, 1);
        const auto pastCheck = addPastChecks(box, details, activation);
        box->addWidget(textChecks(this, activation, item.task, item.target, item.position(checkpoint["recoveryFocus"].toObject())));
        auto *lookups = new QHBoxLayout;
        lookupNote->setTextFormat(Qt::PlainText);
        lookupNote->setWordWrap(true);
        lookups->addWidget(lookupNote, 1);
        const auto lookup = [this, lookups](QPushButton *button, const QString &name, const QString &method, const QString &label) {
            button->setObjectName(name);
            button->setAutoDefault(false);
            button->setToolTip("Copy an exact gentrix observe request, not the saved " + label + ". Running it reveals private metadata.");
            lookups->addWidget(button);
            activation.bind(button, [this, method, label] {
                const auto read = requests[method].toObject();
                QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(read).toJson(QJsonDocument::Compact)));
                lookupNote->setText("Copied " + label + " lookup · Not run.");
                announce(lookupNote, lookupNote->text());
            });
        };
        lookup(copyHistory, "copyHistoryLookup", "gents.link", "history");
        lookup(copyFolder, "copyFolderLookup", "layout.folder", "folder");
        box->addLayout(lookups);
        auto *caution = new QLabel("This checks the local launch, not commands run inside the terminal. Verify any external result with its issuer before repeating work.");
        caution->setWordWrap(true);
        box->addWidget(caution);
        auto *actions = new QHBoxLayout;
        history->setObjectName("linkedHistory");
        history->setAutoDefault(false);
        history->setToolTip("Check for a private Gents reference for this exact task. No conversation is resumed.");
        actions->addWidget(history);
        activation.bind(history, [this, report = pastCheck("Request")] {
            inspectGentsLink(this, instance, key["task"].toString(), key["target"].toObject(), report);
        });
        auto *omp = ompHistoryButton("interruptedOmp");
        actions->addWidget(omp);
        activation.bind(omp, [this] {
            inspectOmpHistory(this, instance, key["task"].toString(), key["target"].toObject());
        });
        folder->setObjectName("inspectRecoveryFolder");
        folder->setAutoDefault(false);
        actions->addWidget(folder);
        const auto reportFile = pastCheck("File");
        activation.bind(folder, [this, report = pastCheck("Folder"), reportFile] {
            cardFolder(this, instance, {{}, {}, key["task"].toString(), key["target"].toObject(), {}}, report, reportFile);
        });
        actions->addStretch();
        file->setObjectName("checkRecoveryFile");
        file->setAutoDefault(false);
        actions->addWidget(file);
        activation.bind(file, [this, reportFile] {
            new FileCheck(this, instance, checked, root, evidenceCommand(instance, key, earlier, project), reportFile);
        });
        refresh->setObjectName("refreshEvidence");
        refresh->setAutoDefault(false);
        actions->addWidget(refresh);
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        activation.bind(refresh, [this] { read(); });
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        open();
        details->setFocus();
        read();
    }

private:
    void read()
    {
        refresh->setEnabled(false);
        requests = {};
        for (auto *button : {copyHistory, copyFolder}) button->hide();
        lookupNote->hide();
        details->setPlainText("Checking this saved task and its local launch receipt…");
        history->setEnabled(false);
        folder->setEnabled(false);
        file->hide();
        fetch(this, evidenceCommand(instance, key, earlier), [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto record = data["evidence"].toObject();
            // Historical references have their own exact-target checks. A
            // replaced checkpoint must not erase access to the original pins.
            history->setEnabled(true);
            folder->setEnabled(true);
            if (data["instance"] != instance || record["key"] != key || record["savedUnixMs"] != saved ||
                record["fallback"] != fallback || record["project"].toString() != project || record["later"].toObject() != later ||
                record["observedExit"].toObject() != observed || record["observedLoss"].toObject() != loss) {
                details->setPlainText(data["refused"] == "stale" ?
                    "The keeper or checkpoint changed. Only the original snapshot is available here. No launch requested." :
                    "Unable to verify this snapshot. The host, storage or evidence service may be unavailable. No launch requested.");
                return;
            }
            const auto placement = record["placement"].toObject();
            const auto removal = placement["removed"].toObject();
            const auto op = record["launchOperation"].toString();
            const bool stopWithExit = later["effect"].toObject().contains("signal") && !observed.isEmpty();
            const QString state = stopWithExit ? "Exit observed" : !later.isEmpty() ? laterStatus(later) : !removal.isEmpty() ? "Removed" :
                                  placement.contains("ended") ? "End recorded" : !observed.isEmpty() ? "Exit observed" :
                                  !loss.isEmpty() ? "Unknown after owner loss" : "Interrupted";
            const auto original = key["target"].toObject()["instance"].toObject();
            QString text = "Process · " + state + " · Not attached\n" + bootComparison(original, instance) +
                           "\nOriginal keeper: " + original["keeper"].toString() +
                           "\nSaved boot: " + original["boot"].toString() + "\nCurrent boot: " + instance["boot"].toString();
            text += op.isEmpty() ? "\nLaunch receipt: unknown. No unique matching record." : "\nLaunch recorded · Operation " + op;
            if (!removal.isEmpty()) {
                text += "\n" + removalResult(removal["exit"]) + "\nRemoval: " + removal["operation"].toString();
            } else {
                if (placement.contains("ended"))
                    text += "\nEnd recorded: " + placement["ended"].toString();
                else if (placement.contains("parked"))
                    text += "\nParked at save time: " + placement["parked"].toString();
                text += "\n" + laterFacts(later, observed, loss);
            }
            const auto references = record["references"].toObject();
            const auto native = references["gents"].toString(), location = references["folder"].toString();
            auto inspectable = [](const QString &state) { return state.isEmpty() || state == "recorded"; };
            history->setEnabled(inspectable(native));
            folder->setEnabled(inspectable(location));
            requests = data["requests"].toObject();
            const auto canCopy = [this](const QString &method) {
                return exactReference(requests[method].toObject(), method, instance, key["task"].toString(), key["target"].toObject());
            };
            const bool linked = native == "recorded" && canCopy("gents.link");
            const bool savedFolder = location == "recorded" && canCopy("layout.folder");
            copyHistory->setVisible(linked);
            copyFolder->setVisible(savedFolder);
            lookupNote->setText("gentrix observe · Copies IDs only. Results are private.");
            lookupNote->setVisible(linked || savedFolder);
            text += "\n\nConversation · ";
            if (native == "recorded")
                text += "Gents request saved · Availability not checked by this lookup.\nRead only. Idle startup and fresh approval prompts are not verified.";
            else if (native == "missing")
                text += "No Gents reference saved. No session guessed.";
            else if (native == "mismatch")
                text += "Gents reference belongs to a different binding. No session selected.";
            else
                text += "Reference status unavailable.";
            text += "\nPending work and external effects: unverified.\n\nRecovery folder · ";
            text += location == "recorded" ? "Saved · Location not checked by this lookup." :
                    location == "missing" ? "No folder saved." :
                    location == "mismatch" ? "Different binding. No folder selected." : "Reference status unavailable.";
            text += "\nWorkspace · ";
            if (project.isEmpty()) {
                text += "No adopted project.";
            } else {
                text += "Project: " + project + "\nRecorded root: " + data["root"].toString("unavailable") + "\n";
                const auto state = data["rootState"].toString();
                if (state == "available" && data["root"].isString()) {
                    root = data["root"].toString();
                    checked = record;
                    file->show();
                }
                text += state == "available" ? "Original directory identity matched." :
                        state == "changed" ? "Directory changed. Do not substitute this folder." :
                        state == "missing" ? "Original directory missing." : "Could not verify directory identity.";
            }
            text += "\nNo automatic file scan. Unsaved changes: unknown.\n"
                    "\nWorkspace files · Backup freshness and last successful restore: unknown.\nRestoring terminal text does not restore files or jobs.";
            details->setPlainText(text);
        });
    }

    const QJsonObject instance;
    const QString project, serial, saved;
    const bool fallback, earlier;
    const QJsonObject key, later, observed, loss;
    RecoveryChecks activation{this};
    QJsonObject checked, requests;
    QString root;
    QLabel *lookupNote = new QLabel;
    QPushButton *copyHistory = new QPushButton("Copy history lookup"), *copyFolder = new QPushButton("Copy folder lookup");
    QPushButton *history = new QPushButton("Linked history…"), *folder = new QPushButton("Recovery folder…");
    QPushButton *file = new QPushButton("Check one file…");
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Check again");
};

// Bind a separate, cancel-first proposal to the selected evidence. No
// executable, path or argument comes from an interrupted terminal screen.
class NewShell final : public QDialog {
public:
    NewShell(QDialog *parent, const Evidence &item, const QString &serial, const RecoveryLaunch &launch)
        : QDialog(parent), launch(launch)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("freshShellReview");
        setWindowTitle("Review independent shell · Local");
        resize(720, 610);
        auto *outer = new QVBoxLayout(this);
        auto *scroll = new QScrollArea;
        scroll->setWidgetResizable(true);
        scroll->setFrameShape(QFrame::NoFrame);
        auto *form = new QWidget;
        auto *box = new QVBoxLayout(form);
        scroll->setWidget(form);
        outer->addWidget(scroll, 1);
        auto *scope = new QLabel("A new job in the live Home space · Not a resume or a rerun. The next saved layout "
                                 "will describe the new desk. Check Earlier layouts for retained snapshots.");
        scope->setWordWrap(true);
        box->addWidget(scope);
        auto *cancel = new QPushButton("Cancel");
        cancel->setAutoDefault(false);
        cancel->setDefault(true);
        auto *review = new QPushButton("Review again");
        review->setObjectName("reviewShellLimits");
        review->setAutoDefault(false);
        editor = new ManagedBudgetEditor(review, [this, review, cancel] {
            invalidate();
            cancel->setDefault(!editor->limited());
            review->setEnabled(editor->valid());
            details->setPlainText(review->isEnabled() ? "Limits changed. Review again before starting any shell."
                                                      : ManagedBudgetEditor::guidance());
        });
        box->addWidget(editor);
        details->setObjectName("freshShellDetails");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setMinimumHeight(8 * details->fontMetrics().lineSpacing() + 24);
        box->addWidget(details, 1);
        auto *risk = new QLabel("The shell may run its own startup files and change real files. No command, draft, "
                                "permission or external approval is restored. Check earlier results before repeating work.");
        risk->setWordWrap(true);
        box->addWidget(risk);
        auto *actions = new QHBoxLayout;
        actions->addWidget(review);
        actions->addStretch();
        actions->addWidget(cancel);
        confirm->setObjectName("confirmFreshShell");
        confirm->setAutoDefault(false);
        confirm->setEnabled(false);
        actions->addWidget(confirm);
        outer->addLayout(actions);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(confirm, [this, parent] {
            if (!acceptLayer(this, parent)) return;
            auto start = std::move(this->launch.start);
            auto args = std::move(command);
            if (acceptLayer(parent)) start(std::move(args));
        });
        open();
        cancel->setFocus();
        const auto instance = launch.instance;
        const QStringList from{"task:" + item.task, serial};
        const QStringList guard{"--target", QString::fromUtf8(QJsonDocument(item.target).toJson(QJsonDocument::Compact)),
                                "--instance", instance["boot"].toString(), instance["keeper"].toString()};
        const auto present = [this, instance, from, guard, target = item.target, task = item.task, serial]
                             (const QJsonObject &plan, const QStringList &options) {
            if (plan["instance"] != instance || plan["target"] != target || plan["task"] != task || plan["serial"] != serial) {
                details->setPlainText("Proposal unavailable. The interrupted evidence, live desk or storage changed, "
                                      "or admission could not be verified. No launch requested.");
                return;
            }
            const auto folder = plan["cwd"].toString();
            QString facts = "Source: task:" + task + " · Generation " + serial +
                (plan["fallback"].toBool() ? " (fallback)" : "") + "\n";
            if (plan["folderState"].isString())
                facts += "Saved working folder: " + plan["folderState"].toString().replace('_', ' ') + "\n";
            if (plan["project"].isString())
                facts += "Adopted project: " + plan["project"].toString() + "\nRoot identity: " + plan["rootState"].toString("not verified") + "\n";
            else if (!plan["folderState"].isString())
                facts += "Original folder not recorded. This proposes your current Home folder, not the old working directory.\n";
            if (!folder.isEmpty())
                facts += "Folder: " + quotedLiteral(folder) + "\n";
            const auto op = plan["operation"].toString(), token = plan["review"].toString();
            const auto mode = hostShellMode(plan);
            if (mode.isEmpty() && plan.contains("shell")) {
                details->setPlainText(facts + "\n" + hostShellIssue(plan) + "\nCheck SHELL and review again. Nothing started.");
                return;
            }
            if (plan.contains("blocked") || mode.isEmpty() || op.size() != 32 || token.size() != 64 || plan["environment"] != "Host" ||
                plan["startup"] != "Plain shell" || !plan["program"].isString() || folder.isEmpty() ||
                !plan["args"].isArray() || !plan["args"].toArray().isEmpty()) {
                details->setPlainText(facts + "\n" + plan["blocked"].toString("Cannot verify this proposal") + ". Nothing started.");
                return;
            }
            if (!editor->matches(plan)) {
                details->setPlainText("Cannot verify the requested memory limits. No launch requested.");
                return;
            }
            facts.prepend(editor->limited() ? managedBudgetText(plan["budget"].toObject()) + '\n' :
                          QString("No separate memory limit. Previous limits are not restored.\n"));
            facts += "\nNew shell · Local · " + QSysInfo::machineHostName() + "\nHost / Plain shell · Home space " + plan["space"].toString()
                + "\nProgram: " + quotedLiteral(plan["program"]) + "\n" + mode + "\nArguments: none"
                  "\nEnvironment: inherited from the current keeper, not the interrupted job. New task ID, TERM=xterm-256color, "
                  "COLORTERM=truecolor; LINES and COLUMNS removed.\nKeeper: " + instance["keeper"].toString() + "\nOperation: " + op;
            details->setPlainText(facts);
            command = QStringList{"recovery-shell"} + from + QStringList{op, token} + options + guard;
            confirm->setEnabled(true);
        };
        activation.bind(review, [this, from, guard, review, scroll, present] {
            invalidate();
            review->setEnabled(false);
            details->setPlainText("Checking the original checkpoint, directory, startup policy and new keeper…");
            scroll->ensureWidgetVisible(details);
            const auto options = editor->options();
            fetch(this, QStringList{"recovery-review"} + from + options + guard,
                  [this, review, present, options, issued = generation](const QJsonObject &plan) {
                if (issued != generation || !isVisible()) return;
                review->setEnabled(true);
                present(plan, options);
            });
        });
        review->click();
    }
private:
    void invalidate()
    {
        ++generation;
        activation.cancel();
        command.clear();
        confirm->setEnabled(false);
        confirm->setText(editor->limited() ? "Start capped shell" : "Start independent shell");
    }
    quint64 generation = 0;
    ManagedBudgetEditor *editor;
    RecoveryLaunch launch;
    QStringList command;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *confirm = new QPushButton("Start independent shell");
    ButtonActivation activation{this};
};

class Recovery final : public QDialog {
public:
    Recovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map, RecoveryLaunch launch, const QJsonObject &picked)
        : QDialog(parent), map(std::move(map))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("recoveryDialog");
        const SavedObservations factsAtSave(checkpoint);
        const auto layout = checkpoint["layout"].toObject();
        populate(layout, factsAtSave);
        indexReview(factsAtSave);
        const bool interrupted = !review[All].isEmpty();
        setWindowTitle(checkpoint["earlier"].toBool() ? "Earlier layout · Local · Read only" :
                       interrupted ? "Interrupted layout · Local · Read only" : "Saved layout · Local · Read only");
        resize(890, 590);
        deskStyle(this, R"(
            QTreeWidget { background: palette(base); border: 1px solid palette(mid); padding: 5px; }
            QTreeWidget:focus { border-color: palette(bright-text); }
            rows(tasks)
            QLabel#recoveryTime { color: palette(link-visited); font-weight: 600; }
            QLabel#recoveryFacts { color: palette(light); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *time = new QLabel(savedThrough(checkpoint) + " · Generation " + checkpoint["serial"].toString());
        time->setObjectName("recoveryTime");
        time->setWordWrap(true);
        box->addWidget(time);
        auto *boundary = new QLabel(bootComparison(layout["instance"].toObject(), launch.instance) +
            " · Different keeper · No jobs restarted. Times since boot refer to the saved boot. "
            "A leader exit does not prove what its children did. Verify external actions before repeating them.");
        boundary->setObjectName("recoveryBoundary");
        boundary->setWordWrap(true);
        box->addWidget(boundary);
        addReviewBar(box, interrupted);
        auto *body = new QHBoxLayout;
        rows->setObjectName("recoveryTree");
        rows->setAccessibleName("Saved spaces, tabs, panes and removal records");
        rows->installEventFilter(this);
        rows->setHeaderHidden(true);
        rows->setUniformRowHeights(true);
        body->addWidget(rows, 2);
        auto *card = new QVBoxLayout;
        diagram->setObjectName("recoveryMap");
        diagram->setAlignment(Qt::AlignCenter);
        diagram->setMinimumHeight(112);
        diagram->setAccessibleName("Saved split structure, not window sizes");
        card->addWidget(diagram);
        preview->setObjectName("recoveryDetails");
        preview->setAccessibleName("Saved identity and placement");
        preview->setReadOnly(true);
        card->addWidget(preview, 1);
        inspect->setObjectName("checkRecovery");
        inspect->setAutoDefault(false);
        inspect->setEnabled(false);
        inspect->setVisible(!launch.instance.isEmpty());
        auto *checks = new QHBoxLayout;
        checks->addWidget(inspect);
        choice.bind(inspect, hint, [this, checkpoint, owner = launch.instance] {
            new RecoveryCard(this, *selected, checkpoint, owner);
        });
        output->setObjectName("interruptedOutput");
        output->setAutoDefault(false);
        output->setEnabled(false);
        output->setToolTip("Inspect private snapshots for this exact run. The keyring may prompt for access.");
        checks->addWidget(output);
        checks->addStretch();
        card->addLayout(checks);
        choice.bind(output, hint, [this, focus = checkpoint["recoveryFocus"].toObject()] {
            inspectSavedOutput(this, selected->task, selected->target, selected->position(focus));
        });
        body->addLayout(card, 3);
        box->addLayout(body, 1);
        const auto instance = layout["instance"].toObject();
        auto *facts = new QLabel("Original keeper: " + instance["keeper"].toString() + " · Boot: " + instance["boot"].toString()
            + "\nNo text in layout. Saved text is separate. Files, backups, conversations and external receipts: unverified.");
        facts->setObjectName("recoveryFacts");
        facts->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        facts->setWordWrap(true);
        box->addWidget(facts);
        box->addWidget(hint);
        auto *actions = new QHBoxLayout;
        actions->addWidget(new QLabel("Read only · No input or size control"));
        actions->addStretch();
        copy->setObjectName("copySavedTask");
        copy->setAutoDefault(false);
        actions->addWidget(copy);
        fresh->setObjectName("reviewFreshShell");
        fresh->setAutoDefault(false);
        fresh->setEnabled(false);
        fresh->setVisible(interrupted && bool(launch.start));
        actions->addWidget(fresh);
        if (launch.start) {
            choice.bind(fresh, hint, [this, serial = checkpoint["serial"].toString(), launch = std::move(launch)] {
                new NewShell(this, *selected, serial, launch);
            });
        }
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        choice.bind(copy, hint, [this] { QApplication::clipboard()->setText("task:" + selected->task); });
        rows->expandAll();
        connect(rows, &QTreeWidget::currentItemChanged, this, &Recovery::describe);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Recovery::describe);
        connect(rows, &QTreeWidget::itemCollapsed, this, &Recovery::describe);
        connect(rows, &QTreeWidget::itemExpanded, this, &Recovery::describe);
        auto *initial = rows->topLevelItem(0);
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            if (auto *tab = rows->topLevelItem(i)->child(0); tab && tab->childCount()) {
                initial = tab->child(0);
                break;
            }
        }
        const bool searched = checkpoint.contains("searchMatch");
        const auto focus = checkpoint[searched ? "searchMatch" : "recoveryFocus"].toObject();
        if (!picked.isEmpty() || !focus.isEmpty()) {
            Evidence *found = nullptr;
            for (QTreeWidgetItemIterator it(rows); *it; ++it) {
                auto *entry = static_cast<Evidence *>(*it);
                if (!picked.isEmpty() ? entry->target == picked :
                    !entry->task.isEmpty() && entry->task == focus["task"].toString() && entry->target == focus["target"]) {
                    found = entry;
                    break;
                }
            }
            if (found) {
                initial = found;
                if (picked.isEmpty() || picked == focus["target"])
                    found->setText(0, searched ? "Search match · " + found->text(0) : found->text(0) + " · Saved focus");
            }
            const QString selection = !picked.isEmpty() ?
                (found ? "Selected saved pane · Read only." : "Saved pane unavailable · No substitute selected.") : searched ?
                (found ? "Exact task address · Read only." : "Task unavailable in this snapshot · No substitute selected.") :
                (found ? "Selected this device’s saved focus · Read only." : "Saved focus unavailable in this snapshot · No substitute selected.");
            facts->setText(facts->text() + "\n" + selection);
            if (!found) initial = nullptr;
        }
        rows->setCurrentItem(initial);
        if (!initial) describe();
        rows->setFocus();
        open();
    }

private:
    enum Group { All, SignalExit, OwnerLost, Memory, Request, Missing, Undrained, GroupCount };
    QList<Evidence *> review[GroupCount];
    QComboBox *reason = nullptr;

    void indexReview(const SavedObservations &facts)
    {
        // Use the actual tree order, including collapsed branches. Removed
        // panes and retired tabs are historical records, not placements.
        for (QTreeWidgetItemIterator it(rows, QTreeWidgetItemIterator::NoChildren); *it; ++it) {
            auto *item = static_cast<Evidence *>(*it);
            if (item->tab.isEmpty() || item->target.isEmpty() || facts.settled(item->tab, item->target)) continue;
            review[All].append(item);
            if (!item->later.isEmpty()) review[Request].append(item);
            if (!item->loss.isEmpty()) review[OwnerLost].append(item);
            if (item->observed.value("code").toInteger() < 0) review[SignalExit].append(item);
            if (!item->observed.value("workloadOom").toObject().isEmpty() ||
                !item->loss.value("ownerLoss").toObject().value("ownerOom").toObject().isEmpty()) review[Memory].append(item);
            if (item->observed.isEmpty()) {
                if (item->loss.isEmpty() && item->later.isEmpty()) review[Missing].append(item);
            } else if (!item->observed.value("drained").toBool()) review[Undrained].append(item);
        }
    }

    void addGroups(QHBoxLayout *bar)
    {
        reason = new QComboBox;
        reason->setObjectName("recoveryReason");
        reason->setAccessibleName("Saved panes needing review");
        const QString detail = "Counts can overlap. Memory reports describe a scope, not a confirmed victim. F3 next · Shift+F3 previous in the tree.";
        reason->setAccessibleDescription(detail);
        reason->setToolTip(detail);
        auto group = [this](Group kind, const QString &name) {
            if (!review[kind].isEmpty()) reason->addItem(name + " · " + QString::number(review[kind].size()), int(kind));
        };
        group(All, "Needs review");
        group(SignalExit, "Signal exit");
        group(OwnerLost, "Terminal owner unavailable");
        group(Memory, "Memory reports");
        group(Request, "Stop or missing receipt");
        group(Missing, "No outcome recorded");
        group(Undrained, "Exit without confirmed drain");
        connect(reason, &QComboBox::currentIndexChanged, &activation, &ButtonActivation::cancel);
        bar->addWidget(reason, 1);
    }

    void addReviewBar(QVBoxLayout *box, bool interrupted)
    {
        auto *bar = new QHBoxLayout;
        auto *label = new QLabel("Find saved pane");
        bar->addWidget(label);
        label->setBuddy(query);
        query->setObjectName("savedAddress");
        query->setAccessibleName("Find saved pane by address");
        query->setPlaceholderText("Full ID or task: prefix · Ctrl+F");
        query->setToolTip("Search this checkpoint only. Use task:, pane:, run:, tab:, space: or project: and an ID prefix. "
                          "Includes settled and removed panes. Enter reveals a match; Escape clears the address.");
        query->setAccessibleDescription(query->toolTip());
        query->setClearButtonEnabled(true);
        query->installEventFilter(this);
        bar->addWidget(query, 2);
        if (interrupted) addGroups(bar);
        count->setObjectName("savedAddressCount");
        count->hide();
        bar->addWidget(count);
        for (auto *button : {previous, next}) {
            const int direction = button == next ? 1 : -1;
            button->setObjectName(direction < 0 ? "recoveryPrevious" : "recoveryNext");
            button->setAutoDefault(false);
            button->setVisible(interrupted);
            button->setToolTip(direction < 0 ? "Previous matching pane · Shift+F3" : "Next matching pane · F3");
            bar->addWidget(button);
            activation.bind(button, [this, direction] { step(direction); });
        }
        box->addLayout(bar);
        connect(query, &QLineEdit::textChanged, this, &Recovery::filterAddress);
    }

    // The checkpoint is immutable. Keep the original tree and identities;
    // a tab or space match can reveal several distinct saved occupants.
    bool filterBranch(Evidence *item, const std::optional<DestinationAddress> &address, bool clear)
    {
        if (!filtering) item->expanded = item->isExpanded();
        bool show = clear;
        if (address && !address->value.isEmpty() && item->matches(*address)) {
            show = true;
            found.append(item);
        }
        for (int i = 0; i < item->childCount(); ++i)
            show |= filterBranch(static_cast<Evidence *>(item->child(i)), address, clear);
        item->setHidden(!show);
        if (show && item->childCount()) item->setExpanded(!clear || item->expanded);
        return show;
    }

    void filterAddress(const QString &text)
    {
        activation.cancel();
        rows->setCurrentItem(nullptr, 0, QItemSelectionModel::Clear);
        found.clear();
        const auto address = DestinationAddress::parse(text.trimmed());
        {
            const QSignalBlocker blocked(rows);
            for (int i = 0; i < rows->topLevelItemCount(); ++i)
                filterBranch(static_cast<Evidence *>(rows->topLevelItem(i)), address, text.isEmpty());
        }
        filtering = !text.isEmpty();
        rows->publishOrder();
        describe();
        if (reason) reason->setVisible(!filtering);
        for (auto *button : {previous, next}) {
            button->setVisible(filtering || reason);
            button->setEnabled(!filtering || !found.isEmpty());
        }
        if (filtering) {
            const auto result = !address || address->value.isEmpty() ? QString("Enter an ID or typed prefix") :
                                found.size() == 1 ? QString("1 saved pane") : QString("%1 saved panes").arg(found.size());
            const bool changed = count->isHidden() || result != count->text();
            count->setText(result);
            count->show();
            if (changed) announce(count, result);
        } else count->hide();
    }

    void step(int direction)
    {
        activation.cancel();
        const auto &matches = filtering ? found : review[reason ? reason->currentData().toInt() : All];
        if (matches.isEmpty()) return;
        const auto current = matches.indexOf(selected);
        const auto next = current < 0 ? (direction < 0 ? matches.size() - 1 : 0) :
            (current + direction + matches.size()) % matches.size();
        auto *item = matches.at(next);
        for (auto *parent = item->parent(); parent; parent = parent->parent()) parent->setExpanded(true);
        rows->setCurrentItem(item, 0, QItemSelectionModel::ClearAndSelect);
        rows->scrollToItem(item, QAbstractItemView::EnsureVisible);
        focusListSelection(rows);
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (activation.filter(object, event, object == query ? next : nullptr)) return true;
        if (event->type() != QEvent::KeyPress || activation.composing()) return false;
        const auto &key = *static_cast<QKeyEvent *>(event);
        if (layoutCommit(key)) return false;
        if (key.matches(QKeySequence::Find)) {
            query->setFocus();
            query->selectAll();
            return true;
        }
        if (key.key() == Qt::Key_Escape && !key.modifiers() && filtering) {
            if (!key.isAutoRepeat()) {
                query->resetQuery();
                rows->setFocus();
            }
            return true;
        }
        if ((filtering || reason) && key.key() == Qt::Key_F3 && !(key.modifiers() & ~Qt::ShiftModifier)) {
            if (!key.isAutoRepeat()) step(key.modifiers() == Qt::ShiftModifier ? -1 : 1);
            return true;
        }
        if (object == query || !key.matches(QKeySequence::Copy)) return false;
        // Even a group or a deselected cursor must not fall through to
        // Qt's default copy of the tree cell (which can be a private name).
        if (!key.isAutoRepeat()) copy->click();
        return true;
    }

    void describe()
    {
        activation.cancel();
        hint->clear();
        const auto *item = static_cast<Evidence *>(rows->currentItem());
        // A collapsed ancestor can leave the old current index selected.
        if (item && item->isSelected() && !item->isHidden()) {
            for (auto *parent = item->parent(); parent; parent = parent->parent()) {
                if (parent->isExpanded()) continue;
                item = nullptr;
                break;
            }
        } else {
            item = nullptr;
        }
        if (item && item == selected) return;
        selected = item;
        for (auto *button : {copy, inspect, output})
            button->setEnabled(item && !item->task.isEmpty());
        fresh->setEnabled(item && item->canReview());
        if (!item) {
            diagram->clear();
            preview->setPlainText("Choose a saved item to inspect it.");
            return;
        }
        preview->setPlainText(item->detail);
        if (!item->boundary.isEmpty())
            diagram->setText(item->boundary);
        else if (item->tab.isEmpty())
            diagram->setText(item->childCount() ? "Choose a tab to see its splits" : "Empty space at save time");
        else
            diagram->setPixmap(map(item->tab, item->pane).pixmap(200, 112));
    }

    void populate(const QJsonObject &layout, const SavedObservations &facts)
    {
        QHash<QString, Evidence *> spaces;
        auto addSpace = [&](const QString &id, const QString &name) {
            auto *row = new Evidence(rows, {name});
            row->detail = name + "\nSpace: " + id + "\nLayout revision: " + layout["revision"].toString();
            spaces.insert(id, row);
        };
        const auto home = layout["space"].toString();
        addSpace(home, "Home");
        for (const auto &v : layout["spaces"].toArray()) {
            const auto space = v.toObject();
            addSpace(space["id"].toString(), space["name"].toString());
        }
        QHash<QString, QJsonObject> bindings;
        for (const auto &v : layout["tasks"].toArray()) {
            const auto entry = v.toObject();
            bindings.insert(entry["run"].toString(), entry);
        }
        for (const auto &v : layout["tabs"].toArray()) {
            const auto tab = facts.tabView(v.toObject());
            const auto id = tab["id"].toString();
            auto *space = spaces.value(tab["space"].toString(home));
            const auto hold = tab["hold"].toObject();
            const QString state = tab.contains("end") ? "End recorded" : !hold.isEmpty() ? "Parked" : "Open";
            auto *group = new Evidence(space, {"Tab " + id.left(8) + " · " + state});
            group->tab = tab;
            group->detail = space->detail + "\nTab: " + id + " · Revision " + tab["revision"].toString()
                + "\nAt save time: " + state;
            if (tab.contains("savedDividers")) group->detail += "\nMap uses divider proportions saved on this device.";
            if (!hold.isEmpty()) {
                const auto duration = hold["seconds"];
                group->detail += duration.isDouble() ? QString(" · %1 seconds").arg(duration.toInt()) : " · Unlimited";
                group->detail += "\nOriginal hold: " + hold["operation"].toString();
            }
            if (tab.contains("end"))
                group->detail += "\nEnd operation: " + tab["end"].toString() + " (not proof of exit)";
            auto addPane = [&](const QJsonObject &target, const QString &position) {
                auto *item = new Evidence(group, {"Pane " + target["pane"].toString().left(8) + " · " + position});
                item->tab = tab;
                item->later = facts.decision(target);
                item->spaceId = tab["space"].toString(home);
                item->tabId = id;
                item->observed = facts.exit(target);
                item->loss = facts.loss(target);
                item->detail = group->detail + "\n" + laterFacts(item->later, item->observed, item->loss);
                if (!item->later.isEmpty() || !item->observed.isEmpty() || !item->loss.isEmpty()) {
                    group->setText(0, "Tab " + id.left(8) + " · " + state + " at save time");
                    auto label = !item->later.isEmpty() ? laterStatus(item->later) : !item->observed.isEmpty() ? leaderResult(item->observed["code"]) : QString("Owner unavailable");
                    if (item->later.value("effect").toObject().contains("signal") && !item->observed.isEmpty())
                        label += " · " + leaderResult(item->observed["code"]);
                    item->setText(0, label + " · " + item->text(0));
                }
                item->identify(target, bindings.value(target["run"].toString()));
                return item;
            };
            addPane(tab["root"].toObject(), "Root");
            for (const auto &branch : tab["splits"].toArray()) {
                const auto split = branch.toObject();
                auto *item = addPane(split["target"].toObject(), split["side"].toString());
                item->detail += "\nSplit: " + split["side"].toString() + " · Anchor: " + split["anchor"].toString();
            }
        }
        // These are historical placements, not children of the current tab.
        // The source may have moved spaces or disappeared into another tab.
        const auto closed = layout["closed"].toArray();
        if (!closed.isEmpty()) {
            auto *group = new Evidence(rows, {QString("Removed panes · %1").arg(closed.size())});
            group->boundary = "Outside the saved split tree";
            group->detail = "These panes were removed after leader exit and output drain. "
                            "Their text was not saved. An exit result does not verify files or external actions.";
            for (const auto &v : closed) {
                const auto record = v.toObject();
                const auto target = record["target"].toObject();
                auto *item = new Evidence(group, {"Pane " + target["pane"].toString().left(8) + " · Removed"});
                item->boundary = "Removed · No saved screen";
                item->spaceId = record["space"].toString();
                item->tabId = record["tab"].toString();
                item->detail = removalResult(record["exit"])
                    + "\nRemoval operation: " + record["operation"].toString()
                    + "\nOriginal space: " + spaces.value(record["space"].toString())->text(0) + " · " + record["space"].toString()
                    + "\nTab at removal: " + record["tab"].toString() + " · Revision " + record["revision"].toString();
                item->identify(target, bindings.value(target["run"].toString()));
            }
        }
        const auto retired = layout["retired"].toArray();
        if (!retired.isEmpty()) {
            auto *group = new Evidence(rows, {QString("Retired tabs · %1").arg(retired.size())});
            group->boundary = "No remaining split tree";
            group->detail = "The last pane moved to another tab. Retiring a tab is not evidence that any job exited.";
            for (const auto &v : retired) {
                const auto record = v.toObject();
                auto *item = new Evidence(group, {"Tab " + record["tab"].toString().left(8) + " · Retired"});
                item->boundary = group->boundary;
                item->detail = group->detail + "\nTab: " + record["tab"].toString() + " · Final revision " + record["revision"].toString();
            }
        }
    }

    PreviewMap map;
    FilteredTree *rows = new FilteredTree;
    LocalField *query = new LocalField;
    QLabel *count = new QLabel;
    QPushButton *previous = new QPushButton("Previous");
    QPushButton *next = new QPushButton("Next");
    QList<Evidence *> found;
    bool filtering = false;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *diagram = new QLabel;
    QPushButton *inspect = new QPushButton("Check recovery evidence…");
    QPushButton *copy = new QPushButton("Copy task reference");
    QPushButton *fresh = new QPushButton("Review new shell…");
    QPushButton *output = new QPushButton("Saved text…");
    const Evidence *selected = nullptr;
    ListActivation activation{this, rows, inspect};
    VisibleChoice choice{rows, activation};
    QLabel *hint = choiceHint(rows);
};
} // namespace

void reviewRecoveryFocus(QWidget *parent, const Ticket &candidate, const OutputAnchor &held, const DockedProportions &dividers)
{
    new FocusReview(parent, candidate, held, dividers);
}

void inspectRecovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map, RecoveryLaunch launch,
                     const QJsonObject &selected)
{
    new Recovery(parent, checkpoint, std::move(map), std::move(launch), selected);
}

void inspectEarlierLayouts(QWidget *parent, const QJsonObject &instance, const QJsonObject &index, PreviewMap map, bool remember)
{
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setObjectName("earlierDialog");
    dialog->setWindowTitle("Earlier layouts · Local · Read only");
    dialog->resize(780, 360);
    auto *box = new QVBoxLayout(dialog);
    auto *note = new QLabel("Last saved placement from each earlier keeper. Up to eight layouts or 512 KiB. "
                            "Inspecting a layout never opens a shell or changes the live desk.");
    note->setWordWrap(true);
    box->addWidget(note);
    if (index["fallback"].toBool()) {
        auto *warning = new QLabel("History fallback · A newer history generation was incomplete. Some layouts may be missing.");
        warning->setWordWrap(true);
        box->addWidget(warning);
    }
    auto *rows = new QTreeWidget;
    rows->setObjectName("earlierRows");
    rows->setAccessibleName("Earlier keeper layouts, newest first");
    rows->setRootIsDecorated(false);
    rows->setHeaderLabels({"Generation", "Saved through (UTC)", "Spaces", "Tabs", "Panes", "Original keeper"});
    rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    for (const auto &value : index["entries"].toArray()) {
        const auto entry = value.toObject();
        const auto keeper = entry["instance"].toObject()["keeper"].toString();
        const auto date = QDateTime::fromMSecsSinceEpoch(entry["savedUnixMs"].toString().toLongLong()).toUTC().toString(Qt::ISODateWithMs);
        auto *row = new QTreeWidgetItem(rows, {entry["serial"].toString(), date + (entry["fallback"].toBool() ? " · Fallback" : ""),
            QString::number(entry["spaces"].toInt()), QString::number(entry["tabs"].toInt()), QString::number(entry["panes"].toInt()), keeper});
        row->setData(0, Qt::UserRole, entry);
    }
    box->addWidget(rows, 1);
    auto *status = new QLabel;
    status->setObjectName("earlierStatus");
    status->setWordWrap(true);
    status->setTextFormat(Qt::PlainText);
    box->addWidget(status);
    auto *hint = choiceHint(rows);
    box->addWidget(hint);
    auto *actions = new QHBoxLayout;
    auto *inspect = new QPushButton("Inspect layout…"), *close = new QPushButton("Close");
    inspect->setObjectName("inspectEarlier");
    inspect->setAutoDefault(false);
    inspect->setEnabled(false);
    close->setAutoDefault(false);
    actions->addStretch();
    actions->addWidget(inspect);
    actions->addWidget(close);
    box->addLayout(actions);
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    // Consume the whole stroke on the tree. Qt may propagate an activated
    // item's Return to the dialog before the asynchronous lookup completes.
    class Activation final : public QObject {
    public:
        Activation(QTreeWidget *rows, QPushButton *button, QLabel *status)
            : QObject(rows), keys(rows->window(), rows, button), choice(rows, keys), rows(rows), button(button), status(status)
        {
            rows->installEventFilter(this);
            rows->window()->installEventFilter(this);
            connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, this, &Activation::cancelRead);
        }

        bool eventFilter(QObject *object, QEvent *event) override
        {
            if (object == rows) return keys.filter(object, event);
            if (event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate || event->type() == QEvent::Hide)
                cancelRead();
            return false;
        }

        void cancelRead()
        {
            if (!pending) return;
            delete std::exchange(pending, nullptr);
            button->setEnabled(true);
            status->setText("Layout check canceled. Inspect the layout again.");
        }

        ListActivation keys;
        VisibleChoice choice;
        QTreeWidget *rows;
        QPushButton *button;
        QLabel *status;
        QObject *pending = nullptr;
    };
    auto *activation = new Activation(rows, inspect, status);
    const auto describe = [instance](const QJsonObject &original) {
        return bootComparison(original, instance) + " · Original boot: " + original["boot"].toString();
    };
    const auto select = [rows, status, inspect, activation, describe] {
        activation->choice.cancel();
        activation->cancelRead();
        const auto *item = rows->currentItem();
        const bool chosen = item && item->isSelected() && !item->isHidden();
        inspect->setEnabled(chosen && rows->isEnabled());
        status->setText(chosen ? describe(item->data(0, Qt::UserRole).toJsonObject()["instance"].toObject()) : QString());
    };
    QObject::connect(rows, &QTreeWidget::currentItemChanged, dialog, select);
    QObject::connect(rows, &QTreeWidget::itemSelectionChanged, dialog, select);
    QObject::connect(rows, &QTreeWidget::itemDoubleClicked, dialog, [rows, inspect](QTreeWidgetItem *item) {
        if (rows->currentItem() == item) inspect->click();
    });
    activation->choice.bind(inspect, hint, [dialog, rows, status, inspect, instance, map, remember, describe, activation, hint] {
        const auto entry = rows->currentItem()->data(0, Qt::UserRole).toJsonObject();
        const auto original = entry["instance"].toObject();
        QStringList args{"recovery-history", entry["serial"].toString(), original["boot"].toString(), original["keeper"].toString()};
        if (remember) args << "--remember";
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        inspect->setEnabled(false);
        hint->clear();
        status->setText("Checking the selected layout…");
        activation->pending = new QObject(activation);
        fetch(activation->pending, args, [dialog, rows, status, inspect, instance, original, map, entry, describe, activation, hint](const QJsonObject &data) {
            std::exchange(activation->pending, nullptr)->deleteLater();
            if (!dialog->isVisible()) return;
            const auto *item = rows->currentItem();
            inspect->setEnabled(item && item->isSelected() && !item->isHidden());
            if (!inspect->isEnabled() || item->data(0, Qt::UserRole).toJsonObject() != entry ||
                QApplication::activeModalWidget() != dialog) {
                status->setText("Selection changed. Inspect the layout again.");
                return;
            }
            status->setText(describe(original));
            if (!activation->choice.review(hint)) return;
            rows->setFocus();
            auto cut = data["checkpoint"].toObject();
            if (data["instance"] != instance || !data["readOnly"].toBool() || original == instance ||
                cut["layout"].toObject()["instance"] != original || cut["serial"] != entry["serial"] ||
                cut["savedUnixMs"] != entry["savedUnixMs"] || cut["fallback"] != entry["fallback"]) {
                status->setText("Layout unavailable. Refresh the desk and select it again. No other layout was opened.");
                return;
            }
            cut["earlier"] = true;
            cut["recoveryFocus"] = data["recoveryFocus"];
            inspectRecovery(dialog, cut, map, {instance, {}});
        });
    });
    rows->setCurrentItem(rows->topLevelItem(0));
    rows->setFocus();
    dialog->open();
}
