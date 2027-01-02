#include "colors.h"
#include "activity.h"
#include "leader_result.h"
#include "filtered_tree.h"
#include "omp_history.h"
#include "park.h"
#include "shelf.h"
#include "status_evidence.h"
#include "recovery.h"
#include "watch.h"
#include "task_wait.h"
#include "task_retention.h"
#include "tree_place.h"
#include "visible_choice.h"
#include "visible_message.h"

#include "viewer_picker.h"
#include "fetch.h"
#include "keys.h"
#include "list_activation.h"
#include "palette.h"
#include <QApplication>
#include <QClipboard>
#include <QCheckBox>
#include <QComboBox>
#include <QDateTime>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QKeyEvent>
#include <QLabel>
#include "local_field.h"
#include <QPlainTextEdit>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <utility>

namespace {

// Keep layout order within each group. Exit and PTY EOF are independent;
// neither the tab's placement nor its leader tells us what a child is doing.
enum Group { Unavailable, ExitedOpen, Nonzero, Zero, NoExitDrained, NoExitOpen, GroupCount };

class ProgramRows final : public FilteredTree {
public:
    int shown = 0;
};

class Program final : public QTreeWidgetItem {
public:
    Program(QTreeWidgetItem *groups, Ticket route, const QString &space, const QJsonObject &tab,
            const QJsonObject &program, QString projectId)
        : ticket(std::move(route)), project(std::move(projectId)),
          active(!tab.contains("operation") && !tab["end"].isString() && !tab["hold"].isObject()),
          interrupted(program["ownerLoss"].isObject() ? program : QJsonObject{}),
          stoppable(interrupted.isEmpty() && !tab.contains("operation") && !tab["end"].isString() && program["exit"].isNull() && !program["eof"].toBool()),
          hold(tab["end"].isString() ? QString() : tab["hold"].toObject()["operation"].toString()),
          heldTab(hold.isEmpty() ? QJsonObject{} : tab), removal(tab["operation"].toString())
    {
        const bool closed = tab.contains("operation");
        const QString placement = closed ? "Pane removed" : active ? "Open" : tab["end"].isString() ? "Ended" : "Parked";
        const auto code = program["exit"].toInteger();
        const bool exited = !program["exit"].isNull(), eof = program["eof"].toBool();
        group = !interrupted.isEmpty() ? Unavailable : !exited ? (eof ? NoExitDrained : NoExitOpen) : !eof ? ExitedOpen : code ? Nonzero : Zero;
        groups[group].addChild(this);
        const auto leader = shortLeaderResult(program["exit"]);
        const QString output = eof ? "Drained" : group == Unavailable ? "Unknown" : exited ? "Still open" : "Open";
        setText(0, group == Unavailable ? "Owner unavailable" : leader);
        setText(1, output);
        setText(2, placement);
        setText(3, space);
        setText(4, ticket.task.left(10));
        setText(5, ticket.tab.left(10));
        setData(0, Qt::UserRole, ticket.task);
        const auto size = program["size"].toObject();
        details = "Leader: " + leader + " · Output " + output.toLower() + " · Placement: " + placement +
            QString(" · Grid: %1 × %2").arg(size["cols"].toInt()).arg(size["rows"].toInt()) +
            "\nLocal · " + space + " · Space: " + ticket.space +
            "\ntask:" + ticket.task + "\nTab: " + ticket.tab + " · Revision: " + ticket.revision +
            "\nPane: " + ticket.pane() + "\nRun: " + ticket.target["run"].toString();
        if (group == Unavailable)
            details.prepend("Owner unavailable · Last observations only · Cause unknown\n");
        details += scopeEvidence(program);
        if (closed) {
            details += "\nOriginal placement at removal · Operation " + tab["operation"].toString();
            if (interrupted.isEmpty()) details += "\nRead retained output with gentrix capture task:" + ticket.task;
        } else if (!active)
            details += tab["end"].isString() ? "\nThis tab ended. No program will be restarted."
                                             : "\n" + holdAddress(hold, ticket.tab) + " · Recovery applies to the whole tab.";
    }

    bool drained() const { return group == Zero || group == Nonzero; }
    QString state = "active";
    QString run() const { return ticket.target["run"].toString(); }

    QString position() const
    {
        return QString("Program %1 of %2").arg(number).arg(static_cast<ProgramRows *>(treeWidget())->shown) +
            (text(6).isEmpty() ? QString{} : " · " + text(6));
    }

    QVariant data(int column, int role) const override
    {
        if (column != 0 || role != Qt::AccessibleDescriptionRole)
            return QTreeWidgetItem::data(column, role);
        if (!number || !treeWidget() || isHidden()) return {};
        return position() + " · Output " + text(1) + " · " + text(2) + " · Local · " + text(3) +
            " · Space " + ticket.space + " · Tab " + ticket.tab + " · task:" + ticket.task + " · Pane " + ticket.pane();
    }

    int number = 0;
    const Ticket ticket;
    const QString project;
    const bool active;
    const QJsonObject interrupted;
    const bool stoppable;
    const QString hold;
    const QJsonObject heldTab;
    const QString removal;
    Group group;
    QString details;
};

// This is a later kernel observation, not an attribution of the selected
// report. Keep the caller's private text and record selection untouched.
class Foreground final : public QDialog {
public:
    Foreground(QWidget *parent, const Ticket &source) : QDialog(parent), ticket(source)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("foregroundJobs");
        setWindowTitle("Foreground jobs · Local");
        resize(760, 380);
        auto *layout = new QVBoxLayout(this);
        auto *note = new QLabel("task:" + ticket.task + " · Run: " + ticket.target["run"].toString() +
            "\nThe foreground group can change while a report stays visible. This check cannot identify the report’s author, "
            "verify an agent or tell whether a turn finished.");
        note->setTextFormat(Qt::PlainText);
        note->setWordWrap(true);
        layout->addWidget(note);
        summary->setObjectName("foregroundStatus");
        summary->setTextFormat(Qt::PlainText);
        summary->setWordWrap(true);
        layout->addWidget(summary);
        rows->setObjectName("foregroundProcesses");
        rows->setAccessibleName("Observed foreground group and ancestors");
        rows->setHeaderLabels({"Executable", "Observed role", "PID", "Parent", "Group", "Start tick"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        layout->addWidget(rows);
        auto *bar = new QHBoxLayout;
        bar->addStretch();
        check->setObjectName("foregroundRefresh");
        check->setAutoDefault(false);
        bar->addWidget(check);
        auto *close = new QPushButton("Close");
        bar->addWidget(close);
        layout->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(check, &QPushButton::clicked, this, &Foreground::read);
        open();
        rows->setFocus();
        read();
    }

private:
    void read()
    {
        check->setEnabled(false);
        summary->setText(previousGroup ? "Checking again · Previous observation only." : "Checking the original run…");
        fetch(this, {"jobs", "task:" + ticket.task, "--foreground", "--target",
                     QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact))},
              [this](const QJsonObject &sample) {
            check->setEnabled(true);
            const auto status = sample["status"].toObject();
            if (status["target"] != ticket.target || !sample["processes"].isArray() || !sample["incomplete"].isBool()) {
                summary->setText("Could not verify the original run. Any rows below are from the previous check.");
                return;
            }
            const auto group = status["foreground"].toInt();
            const auto leader = status["pid"].toInt();
            const bool partial = sample["incomplete"].toBool();
            const auto when = QDateTime::currentDateTimeUtc().toString(Qt::ISODateWithMs);
            QString text = QString("Leader PID %1 · ").arg(leader);
            if (!status["exit"].isNull()) {
                text += shortLeaderResult(status["exit"]);
                text += status["eof"].toBool() ? " · Output drained" : " · Output still open";
            } else {
                text += group ? QString("Foreground group %1").arg(group) : QString("Foreground group unknown");
            }
            if (partial) text += " · Incomplete observation";
            rows->clear();
            QHash<int, QTreeWidgetItem *> parents;
            QHash<int, QJsonArray> observed;
            for (const auto &value : sample["processes"].toArray()) {
                const auto p = value.toObject();
                const auto pid = p["pid"].toInt(), parent = p["parent"].toInt(), pgid = p["group"].toInt();
                const auto role = pgid == group ? (pid == leader ? "Leader · Foreground" : "Foreground")
                                                : (pid == leader ? "Leader · Ancestor" : "Ancestor");
                auto *row = new QTreeWidgetItem(QStringList{p["executable"].toString("Unknown"), role,
                    QString::number(pid), QString::number(parent), QString::number(pgid), p["startedTicks"].toString()});
                if (auto *ancestor = parents.value(parent)) ancestor->addChild(row);
                else rows->addTopLevelItem(row);
                parents.insert(pid, row);
                observed.insert(pid, {p["startedTicks"], p["executable"], parent, pgid});
            }
            rows->expandAll();
            if (previousGroup && group && previousGroup != group) {
                text += QString("\nForeground group changed since the last check (was %1).").arg(previousGroup);
            } else if (group && !partial && previousGroup == group && !previous.isEmpty()) {
                text += previous == observed ? "\nNo change observed in group membership, executables or ancestry."
                                             : "\nGroup number unchanged · Membership, executable or ancestry changed.";
            }
            previousGroup = group;
            previous = partial ? QHash<int, QJsonArray>{} : std::move(observed);
            summary->setText(text + "\nReceived " + when + " · Terminal frame " + status["frame"].toString());
            announce(summary, summary->text());
        });
    }

    const Ticket ticket;
    int previousGroup = 0;
    QHash<int, QJsonArray> previous;
    QLabel *summary = new QLabel;
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *check = new QPushButton("Check again");
};

QString reportProgress(const QJsonObject &report)
{
    const auto progress = report["progress"];
    return progress.isDouble() ? QString::number(progress.toInt()) + "%" : QString();
}

QString reportAge(const QJsonObject &report)
{
    const auto age = report["ageMs"].toInteger();
    return age < 1000 ? "<1 s" : QString::number(age / 1000) + " s";
}

// A separate read of root changes, never a history built from the current
// records. The newest change may belong to a different snapshot from them.
class ReportTimeline final : public QDialog {
public:
    ReportTimeline(QWidget *parent, const Ticket &source) : QDialog(parent), ticket(source)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("reportTimeline");
        setWindowTitle("Turn timeline · Local");
        resize(820, 440);
        auto *layout = new QVBoxLayout(this);
        auto *origin = new QLabel("task:" + ticket.task + " · Run: " + ticket.target["run"].toString());
        origin->setTextFormat(Qt::PlainText);
        origin->setWordWrap(true);
        layout->addWidget(origin);
        auto *note = new QLabel("Any terminal writer can send these unverified OSC 7501 root reports. "
            "They are not approval requests or proof of identity or success.\n"
            "Turn shows the sequence of the first working or blocked report, not an agent’s own turn ID. "
            "Idle keeps a turn open. Done, error or a boundary closes it. Repeated states show the first report.");
        note->setWordWrap(true);
        layout->addWidget(note);
        summary->setObjectName("timelineStatus");
        summary->setTextFormat(Qt::PlainText);
        summary->setWordWrap(true);
        layout->addWidget(summary);
        rows->setObjectName("timelineSteps");
        rows->setAccessibleName("Root reports and boundaries, newest first");
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHeaderLabels({"Change", "Turn", "Needs", "Progress", "Sequence", "Age at read"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        layout->addWidget(rows, 1);
        auto *bar = new QHBoxLayout;
        bar->addWidget(new QLabel("Snapshot only · F5 to refresh"));
        bar->addStretch();
        refresh->setObjectName("timelineRefresh");
        refresh->setAutoDefault(false);
        bar->addWidget(refresh);
        auto *close = new QPushButton("Close");
        bar->addWidget(close);
        layout->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &ReportTimeline::read);
        open();
        rows->setFocus();
        read();
    }

private:
    void keyPressEvent(QKeyEvent *key) override
    {
        if (key->key() == Qt::Key_F5 && !key->modifiers() && !layoutCommit(*key)) {
            if (!key->isAutoRepeat()) refresh->click();
            return;
        }
        QDialog::keyPressEvent(key);
    }

    void read()
    {
        refresh->setEnabled(false);
        summary->setText(snapshot.isEmpty() ? "Reading this run…" : "Refreshing · Previous snapshot only\n" + snapshot);
        fetch(this, {"reports", "task:" + ticket.task, "--timeline", "--target",
                     QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact))},
              [this](const QJsonObject &sample) {
            refresh->setEnabled(true);
            if (sample["target"] != ticket.target || !sample["steps"].isArray()) {
                QString reason = sample["refused"] == "unsupported"
                    ? "This host does not support the turn timeline."
                    : "Could not verify the original run. Refresh Activity before choosing another run.";
                if (!snapshot.isEmpty()) reason += " Previous snapshot only.\n" + snapshot;
                summary->setText(reason);
            } else {
                publish(sample);
            }
            announce(summary, summary->text());
        });
    }

    void publish(const QJsonObject &sample)
    {
        // Capture at publication, so browsing during a refresh wins too.
        const auto place = TreePlace::capture(rows);
        const auto *current = rows->currentItem();
        const auto selected = current && current->isSelected() ? current->data(0, Qt::UserRole).toString() : QString();
        const auto steps = sample["steps"].toArray();
        const QSignalBlocker block(rows);
        rows->clear();
        QTreeWidgetItem *match = nullptr;
        for (const auto &value : steps) {
            const auto step = value.toObject();
            const auto sequence = step["sequence"].toString();
            auto *item = new QTreeWidgetItem(rows, {rootChangeLabel(step["change"].toString()), step["turn"].toString(),
                step["kind"].toString(), reportProgress(step), sequence, reportAge(step)});
            item->setData(0, Qt::UserRole, sequence);
            if (sequence == selected || (snapshot.isEmpty() && !match)) match = item;
        }
        rows->setCurrentItem(match);
        snapshot = leaderResult(sample["exit"]) + (sample["eof"].toBool() ? " · Output drained" : " · Output open") +
            " · Frame " + sample["frame"].toString();
        snapshot += steps.isEmpty() ? QString("\nNo root reports observed. Turn status unknown.")
                                    : QString(" · %1 changes, newest first").arg(steps.size());
        if (sample["evicted"].toBool()) snapshot += "\nOlder changes were evicted. Turn starts may be missing.";
        if (!selected.isEmpty() && !match) snapshot += "\nThe selected change is no longer retained.";
        summary->setText(snapshot);
        place.restore(rows);
    }

    const Ticket ticket;
    QString snapshot;
    QLabel *summary = new QLabel;
    QTreeWidget *rows = new QTreeWidget;
    QPushButton *refresh = new QPushButton("Refresh");
};

// This source is scoped to the original run. Neither the OSC records nor
// the last retained event tells us whether a reporter is still active.
class ReporterHistory final : public QDialog {
public:
    ReporterHistory(QWidget *parent, const Ticket &source) : QDialog(parent), ticket(source)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("reporterHistory");
        setWindowTitle("Reporter history · Local");
        resize(860, 560);
        auto *layout = new QVBoxLayout(this);
        auto *origin = new QLabel("task:" + ticket.task + " · Run: " + ticket.target["run"].toString());
        origin->setTextFormat(Qt::PlainText);
        origin->setWordWrap(true);
        layout->addWidget(origin);
        auto *note = new QLabel("Programs in this task’s foreground group can submit private claims. "
            "Source is the first sequence in a series, not a verified identity. "
            "These are not OSC reports, Gents links, approval requests or completed turns.\n"
            "A session change clears the reported status. A release ends the source, not necessarily the program.");
        note->setWordWrap(true);
        layout->addWidget(note);
        summary->setObjectName("reporterStatus");
        summary->setTextFormat(Qt::PlainText);
        summary->setWordWrap(true);
        layout->addWidget(summary);
        rows->setObjectName("reporterEvents");
        rows->setAccessibleName("Reporter changes and boundaries, newest first");
        rows->setAccessibleDescription(note->text());
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHeaderLabels({"Change", "Needs", "Progress", "Source", "Group", "Sequence", "Age at read"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        layout->addWidget(rows, 1);
        detail->setObjectName("reporterDetail");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setAccessibleName("Selected reporter change · Unverified claims");
        detail->setPlaceholderText("Select a retained change to inspect it.");
        layout->addWidget(detail, 1);
        auto *bar = new QHBoxLayout;
        bar->addWidget(new QLabel("Newest first · Snapshot only · F5 to refresh"));
        bar->addStretch();
        refresh->setObjectName("reporterRefresh");
        refresh->setAutoDefault(false);
        bar->addWidget(refresh);
        auto *close = new QPushButton("Close");
        close->setAutoDefault(false);
        bar->addWidget(close);
        layout->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &ReporterHistory::read);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &ReporterHistory::describe);
        connect(rows, &QTreeWidget::currentItemChanged, this, &ReporterHistory::describe);
        open();
        rows->setFocus();
        read();
    }

private:
    void keyPressEvent(QKeyEvent *key) override
    {
        if (key->key() == Qt::Key_F5 && !key->modifiers() && !layoutCommit(*key)) {
            if (!key->isAutoRepeat()) refresh->click();
            return;
        }
        QDialog::keyPressEvent(key);
    }

    static QString label(const QJsonObject &event)
    {
        const auto change = event["change"].toObject();
        if (change["status"].isObject()) return "Reported · " + change["status"].toObject()["state"].toString();
        if (change["session"].isObject()) return "Session claim";
        if (event["reason"] == "explicit") return "Release · Explicit";
        if (event["reason"] == "prompt") return "Release · Prompt";
        if (event["reason"] == "foreground") return "Release · Foreground changed";
        if (event["reason"] == "ended") return "Release · Leader exit or output drain";
        return "Unknown change";
    }

    void describe()
    {
        const auto *row = rows->currentItem();
        if (!row || !row->isSelected()) return detail->clear();
        const auto event = row->data(0, Qt::UserRole + 1).toJsonObject();
        const auto change = event["change"].toObject();
        const bool latest = event["sequence"] == sequence;
        QString text = latest ? "Latest change" : "Earlier change";
        text += " · Sequence " + row->text(5) + " · Source " + row->text(3) + " · Group " + row->text(4) + "\n" + row->text(0);
        if (change["status"].isObject()) {
            const auto status = change["status"].toObject();
            if (!row->text(1).isEmpty()) text += " · Needs: " + row->text(1);
            if (!row->text(2).isEmpty()) text += " · Progress: " + row->text(2);
            text += "\nApp: " + visibleMessage(status["app"].toString()) +
                "\nTitle: " + visibleMessage(status["title"].toString()) +
                "\nMessage: " + visibleMessage(status["message"].toString());
        }
        // Only the latest change can be read alongside the active session.
        // Its original session event may already have been evicted.
        const auto session = latest ? activeSession : change["session"].toObject();
        if (!session.isEmpty()) {
            text += latest ? "\nCurrent adapter: " : "\nAdapter: ";
            text += visibleMessage(session["adapter"].toString()) + "\nSession ID: " + visibleMessage(session["sessionId"].toString());
        }
        detail->setPlainText(text);
    }

    void publish(const QJsonObject &sample)
    {
        // Keep the selection and reading position reached while the fetch was in flight.
        const auto place = TreePlace::capture(rows);
        const auto *current = rows->currentItem();
        const auto selected = current && current->isSelected() ? current->data(0, Qt::UserRole).toString() : QString();
        const auto events = sample["events"].toArray();
        sequence = sample["sequence"].toString();
        const auto active = sample["active"].toObject();
        activeSession = active["session"].toObject();
        const QSignalBlocker guard(rows);
        rows->clear();
        QTreeWidgetItem *match = nullptr;
        for (const auto &value : events) {
            const auto event = value.toObject();
            const auto id = event["sequence"].toString();
            const auto status = event["change"].toObject()["status"].toObject();
            auto *row = new QTreeWidgetItem(rows, {label(event), status["kind"].toString(), reportProgress(status),
                event["source"].toString(), QString::number(event["group"].toInt()), id, reportAge(event)});
            row->setData(0, Qt::UserRole, id);
            row->setData(0, Qt::UserRole + 1, event);
            row->setData(0, Qt::AccessibleDescriptionRole, row->text(0) + " · Source " + row->text(3) +
                " · Group " + row->text(4) + " · Sequence " + id + " · " + row->text(6) + " ago at read");
            if (id == selected || (snapshot.isEmpty() && !match)) match = row;
        }
        rows->publishOrder();
        rows->setCurrentItem(match);
        describe();
        place.restore(rows);
        snapshot = "Sequence " + sequence + " · Foreground group " +
            (sample["foreground"].isNull() ? QString("unknown") : QString::number(sample["foreground"].toInt()));
        if (active.isEmpty()) {
            snapshot += "\nNo active reporter · Status unknown.";
        } else {
            const auto status = active["status"].toObject();
            snapshot += "\nActive source " + active["source"].toString() + " · Group " + QString::number(active["group"].toInt());
            snapshot += status.isEmpty() ? " · Status unknown" : " · Reported: " + status["state"].toString();
            if (status["kind"].isString()) snapshot += " · Needs: " + status["kind"].toString();
            if (status["progress"].isDouble()) snapshot += " · " + reportProgress(status);
            snapshot += activeSession.isEmpty() ? " · No session claim" : " · Session claimed";
        }
        if (events.isEmpty()) snapshot += "\nNo reporter history retained.";
        if (sample["evicted"].toBool()) snapshot += "\nOlder changes were evicted. Source starts and session claims may be missing.";
        if (!selected.isEmpty() && !match) snapshot += "\nThe selected change is no longer retained.";
        summary->setText(snapshot);
    }

    void read()
    {
        refresh->setEnabled(false);
        summary->setText(snapshot.isEmpty() ? "Reading this run…" : "Refreshing · Previous snapshot only\n" + snapshot);
        fetch(this, {"reports", "task:" + ticket.task, "--reporter", "--target",
                     QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact))},
              [this](const QJsonObject &sample) {
            refresh->setEnabled(true);
            if (sample["target"] != ticket.target || !sample["sequence"].isString() || !sample["events"].isArray() ||
                !sample["evicted"].isBool() || !(sample["active"].isNull() || sample["active"].isObject())) {
                QString reason = sample["refused"] == "unsupported" ? "This host does not support reporter history."
                    : "Could not verify the original run. Refresh Activity before choosing another run.";
                if (!snapshot.isEmpty()) reason += " Previous snapshot only.\n" + snapshot;
                summary->setText(reason);
            } else publish(sample);
            announce(summary, summary->text());
        });
    }

    const Ticket ticket;
    QString snapshot, sequence;
    QJsonObject activeSession;
    QLabel *summary = new QLabel;
    FilteredTree *rows = new FilteredTree;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh");
};
// Keep guest messages out of the desk-wide activity snapshot and away
// from its stop controls. Read only for the explicitly selected run.
class Reports final : public QDialog {
public:
    Reports(QWidget *parent, const Ticket &source) : QDialog(parent), ticket(source)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Program reports · Local");
        setObjectName("programReports");
        resize(920, 560);
        auto *layout = new QVBoxLayout(this);
        auto *origin = new QLabel("Pane: " + ticket.pane() + "\nRun: " + ticket.target["run"].toString());
        origin->setTextFormat(Qt::PlainText);
        origin->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        layout->addWidget(origin);
        auto *note = new QLabel("Unverified OSC 7501 reports · Any program writing to this terminal can send them. "
                                "A report is not an approval request, a verified identity or proof of completion.");
        note->setWordWrap(true);
        layout->addWidget(note);
        summary->setObjectName("reportSummary");
        summary->setTextFormat(Qt::PlainText);
        summary->setWordWrap(true);
        layout->addWidget(summary);
        rows->setObjectName("reportRecords");
        rows->setAccessibleName("Program claims and helpers, newest branch first");
        rows->setUniformRowHeights(true);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHeaderLabels({"Record", "Reported state", "Needs", "Progress", "App", "Blocked below", "Age at read"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Interactive);
        rows->setColumnWidth(0, 230);
        layout->addWidget(rows, 2);
        detail->setObjectName("reportText");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setAccessibleName("Unverified program title and message");
        layout->addWidget(detail, 1);
        auto *actions = new QHBoxLayout;
        auto *timeline = new QPushButton("Turn timeline…");
        timeline->setObjectName("reportTurns");
        timeline->setAutoDefault(false);
        timeline->setToolTip("Read this run’s recent root reports and boundaries separately, without messages or child records.");
        actions->addWidget(timeline);
        connect(timeline, &QPushButton::clicked, this, [this] { new ReportTimeline(this, ticket); });
        auto *reporter = new QPushButton("Reporter history…");
        reporter->setObjectName("reportReporter");
        reporter->setAutoDefault(false);
        reporter->setToolTip("Read private status and session claims submitted by foreground programs, separately from OSC reports.");
        actions->addWidget(reporter);
        connect(reporter, &QPushButton::clicked, this, [this] { new ReporterHistory(this, ticket); });
        auto *jobs = new QPushButton("Check foreground…");
        jobs->setObjectName("reportForeground");
        jobs->setAutoDefault(false);
        jobs->setToolTip("Read the current process group and its ancestors separately. No arguments, environment or provider check.");
        actions->addWidget(jobs);
        connect(jobs, &QPushButton::clicked, this, [this] { new Foreground(this, ticket); });
        actions->addStretch();
        layout->addLayout(actions);
        auto *footer = new QHBoxLayout;
        auto *explain = new QPushButton("Explain status…");
        explain->setObjectName("explainStatus");
        explain->setAutoDefault(false);
        explain->setToolTip("Compare this run’s claims. Inspecting live rows requires a separate action.");
        footer->addWidget(explain);
        activation.bind(explain, [this, explain] {
            auto *dialog = openStatusEvidence(this, ticket);
            connect(dialog, &QDialog::finished, explain, [explain] {
                if (explain->isVisible() && explain->isEnabled()) explain->setFocus();
            });
        });
        blocked->setObjectName("reportNextBlocked");
        blocked->setAutoDefault(false);
        blocked->setEnabled(false);
        blocked->setToolTip("Reveal the next blocked claim in this snapshot, even in a folded group. No reply is sent.");
        footer->addWidget(blocked);
        connect(blocked, &QPushButton::clicked, this, [this] { nextBlocked(); });
        footer->addStretch();
        refresh->setAutoDefault(false);
        refresh->setObjectName("reportRefresh");
        footer->addWidget(refresh);
        auto *close = new QPushButton("Close");
        footer->addWidget(close);
        layout->addLayout(footer);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &Reports::read);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Reports::describe);
        open();
        rows->setFocus();
        read();
    }

private:
    static QString path(const QString &id) { return "/" + id; }

    void keyPressEvent(QKeyEvent *key) override
    {
        if (key->key() == Qt::Key_F5 && !key->modifiers() && !layoutCommit(*key)) {
            if (!key->isAutoRepeat()) refresh->click();
            return;
        }
        QDialog::keyPressEvent(key);
    }

    static QJsonObject record(const QTreeWidgetItem *item)
    {
        return item->data(0, Qt::UserRole + 1).toJsonObject();
    }

    void describe(QTreeWidgetItem *item)
    {
        if (!item) return detail->clear();
        const auto r = record(item);
        QString description = "Record: " + item->data(0, Qt::UserRole).toString();
        if (!item->text(5).isEmpty()) description += " · Blocked below: " + item->text(5);
        if (r.isEmpty()) return detail->setPlainText(description + "\nNo report for this path. Only its helpers were observed.");
        if (r["inheritedFrom"].isString())
            description += " · App inherited from " + path(r["inheritedFrom"].toString());
        detail->setPlainText(description + "\nTitle: " + r["title"].toString() + "\nMessage: " + r["message"].toString());
    }

    void nextBlocked()
    {
        QTreeWidgetItemIterator it(rows);
        QTreeWidgetItem *first = nullptr;
        bool past = false;
        for (; *it; ++it) {
            if (record(*it)["state"] == "blocked") {
                if (past) { first = *it; break; }
                if (!first) first = *it;
            }
            if (*it == rows->currentItem()) past = true;
        }
        if (!first) return;
        for (auto *p = first->parent(); p; p = p->parent()) p->setExpanded(true);
        rows->setCurrentItem(first);
        rows->scrollToItem(first);
        focusListSelection(rows);
    }

    void publish(const QJsonObject &sample)
    {
        // A path can outlive its actual report. An ancestor inserted for
        // context is never a substitute for a previously selected claim.
        const auto place = TreePlace::capture(rows);
        const auto *old = rows->currentItem();
        const auto selected = old && old->isSelected() ? old->data(0, Qt::UserRole).toString() : QString();
        const bool wasClaim = old && !record(old).isEmpty();
        QSet<QString> folded;
        for (QTreeWidgetItemIterator it(rows); *it; ++it)
            if ((*it)->childCount() && !(*it)->isExpanded()) folded.insert((*it)->data(0, Qt::UserRole).toString());
        const QSignalBlocker guard(rows);
        rows->clear();
        const auto records = sample["osc7501"].toArray();
        QHash<QString, QTreeWidgetItem *> nodes;
        QTreeWidgetItem *newest = nullptr;
        int waits = 0;
        // Sibling order is the newest update anywhere in each branch. A
        // later parent record fills its existing row without moving it.
        for (const auto &value : records) {
            const auto r = value.toObject();
            const auto id = r["id"].toString();
            auto *parent = rows->invisibleRootItem();
            qsizetype end = 0;
            for (;;) {
                const auto key = path(id.left(end));
                auto *&row = nodes[key];
                if (!row) {
                    row = new QTreeWidgetItem(parent, {key, "No report"});
                    row->setData(0, Qt::UserRole, key);
                }
                parent = row;
                if (end == id.size()) break;
                end = id.indexOf('/', end + 1);
                if (end < 0) end = id.size();
            }
            if (!newest) newest = parent;
            parent->setData(0, Qt::UserRole + 1, r);
            parent->setText(1, r["state"].toString());
            parent->setText(2, r["kind"].toString());
            parent->setText(3, reportProgress(r));
            parent->setText(4, r["app"].toString());
            parent->setText(6, reportAge(r));
            if (r["state"] == "blocked") {
                ++waits;
                for (auto *p = parent->parent(); p; p = p->parent())
                    p->setData(5, Qt::DisplayRole, p->data(5, Qt::DisplayRole).toInt() + 1);
            }
        }
        for (auto *row : std::as_const(nodes)) {
            if (row->childCount()) row->setExpanded(!folded.contains(row->text(0)));
            auto label = row->text(1);
            if (!row->text(2).isEmpty()) label += " · " + row->text(2);
            if (!row->text(5).isEmpty()) label += " · Blocked below: " + row->text(5);
            row->setData(0, Qt::AccessibleDescriptionRole, label);
        }
        auto *match = initial ? newest : nodes.value(selected);
        if (match && !initial && wasClaim != !record(match).isEmpty()) match = nullptr;
        initial = false;
        rows->setCurrentItem(match);
        describe(match);
        if (!match && !records.isEmpty() && !selected.isEmpty())
            detail->setPlainText("The previous record is gone or changed. Select a report to inspect it.");
        if (const auto *anchor = nodes.value(place.key.toString())) place.restore(rows, rows->indexFromItem(anchor));
        blocked->setEnabled(waits > 0);
        QString label = shortLeaderResult(sample["exit"]) + (sample["eof"].toBool() ? " · Output drained" : " · Output open") +
            " · Frame " + sample["frame"].toString();
        label += records.isEmpty() ? QString("\nNo current reports. Program status unknown.")
                                   : QString(" · %1 reports · %2 blocked").arg(records.size()).arg(waits);
        if (sample["evicted"].toBool()) label += "\nOlder records were evicted. This list may be incomplete.";
        summary->setText(label);
    }

    void read()
    {
        refresh->setEnabled(false);
        summary->setText(initial ? "Checking this run…" : "Refreshing · Previous snapshot only");
        fetch(this, {"reports", "task:" + ticket.task, "--target",
                     QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact))},
              [this](const QJsonObject &sample) {
            refresh->setEnabled(true);
            if (sample["target"] != ticket.target || !sample["osc7501"].isArray()) {
                summary->setText((initial ? QString() : QString("Previous snapshot only. ")) +
                    (sample["refused"] == "unsupported" ? "This host does not support program reports."
                     : "Could not verify the original program. Refresh Activity before choosing another run."));
            } else publish(sample);
            announce(summary, summary->text());
        });
    }

    const Ticket ticket;
    ButtonActivation activation{this};
    bool initial = true;
    QPushButton *blocked = new QPushButton("Next &blocked");
    QLabel *summary = new QLabel;
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh");
};

class Activity final : public QDialog {
public:
    Activity(QWidget *parent, const QJsonObject &instance, const QJsonObject &keys,
             std::optional<ActivityReading> previous, std::function<void(ActivityReading)> jump,
             std::function<QWidget *(const Ticket &)> control, ActivityHold review, DismissInterruptions acknowledge, ActivityCut &cut)
        : QDialog(parent), instance(instance), recovery(bool(acknowledge)), cut(cut), returning(std::move(previous))
    {
        setObjectName("taskActivity");
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle((recovery ? "Recovery · Local · " : "Activity · Local · ") + QSysInfo::machineHostName());
        resize(880, 550);
        deskStyle(this, R"(
            QLineEdit, QTreeWidget { background: palette(base); border: 1px solid palette(mid); padding: 6px; }
            QLineEdit:focus, QTreeWidget:focus { border-color: palette(bright-text); }
            rows(tasks)
            QHeaderView::section { border: none; background: palette(button); padding: 5px; }
        )");
        auto *box = new QVBoxLayout(this);
        query->setObjectName("activityQuery");
        query->setAccessibleName("Filter local program activity");
        query->setPlaceholderText("Filter by exit, output, placement, space or ID");
        query->setClearButtonEnabled(true);
        if (recovery) {
            auto *summary = new QLabel("Terminal connections lost · Grouped by host, not by cause. "
                                       "A missing owner does not prove the process ended. Nothing restarted.");
            summary->setWordWrap(true);
            box->addWidget(summary);
            query->setPlaceholderText("Filter affected tasks by placement, space or ID");
            dismiss = new QPushButton("Dismiss notice");
            dismiss->setObjectName("dismissInterruptions");
            dismiss->setToolTip("Dismiss these notices in this window only. The original panes and Activity keep their evidence.");
            dismiss->setAutoDefault(false);
            activation.bind(dismiss, [this, acknowledge = std::move(acknowledge)] {
                if (!loaded || !query->text().trimmed().isEmpty()) return;
                QStringList runs;
                for (int i = 0; i < rows->topLevelItemCount(); ++i)
                    runs.append(static_cast<Program *>(rows->topLevelItem(i))->ticket.target["run"].toString());
                acknowledge(runs);
                accept();
            });
        }
        if (recovery) box->addWidget(query);
        else {
            auto *filters = new QHBoxLayout;
            filters->addWidget(query, 1);
            scope = new QComboBox;
            scope->setObjectName("activityScope");
            scope->setAccessibleName("Personal task list on this device");
            scope->setSizeAdjustPolicy(QComboBox::AdjustToContents);
            scope->addItem("Current", "active");
            scope->addItem("Settled", "settled");
            scope->addItem("Archived", "archived");
            scope->addItem("All lists", "all");
            scope->setEnabled(false);
            filters->addWidget(scope);
            putAway = new QPushButton("Put away…");
            putAway->setObjectName("activityPutAway");
            putAway->setAutoDefault(false);
            putAway->setVisible(bool(control));
            filters->addWidget(putAway);
            undoMove = new QPushButton;
            undoMove->setObjectName("activityUndoMove");
            undoMove->setAutoDefault(false);
            undoMove->setToolTip("Review the last personal list change in this window, even if its task is hidden.");
            undoMove->hide();
            filters->addWidget(undoMove);
            activation.bind(undoMove, [this] { reviewState(true); });
            box->addLayout(filters);
            connect(scope, &QComboBox::currentIndexChanged, this, [this] { if (loaded) filter(nullptr); });
            choice.bind(putAway, note, [this] { reviewState(); });
        }
        counts->setObjectName("activityCounts");
        counts->setWordWrap(true);
        auto *heading = new QHBoxLayout;
        heading->addWidget(counts, 1);
        reports->setObjectName("activityReports");
        reports->setToolTip("Read private, unverified reports for the selected terminal");
        reports->setAutoDefault(false);
        heading->addWidget(reports);
        choice.bind(reports, note, [this] {
            if (const auto *item = current(); loaded && item)
                new Reports(this, item->ticket);
        });
        linked->setObjectName("linkedHistory");
        linked->setAutoDefault(false);
        linked->setToolTip("Look up this task’s saved Gents reference, not a terminal claim. No provider read.");
        heading->addWidget(linked);
        choice.bind(linked, note, [this] {
            const auto &ticket = current()->ticket;
            inspectGentsLink(this, this->instance, ticket.task, ticket.target);
        });
        heading->addWidget(omp);
        choice.bind(omp, note, [this] {
            const auto &ticket = current()->ticket;
            inspectOmpHistory(this, this->instance, ticket.task, ticket.target);
        });
        wait->setObjectName("activityWait");
        wait->setAutoDefault(false);
        wait->setVisible(!recovery);
        heading->addWidget(wait);
        choice.bind(wait, note, [this] {
            const auto *item = current();
            if (!item || recovery) return;
            const auto ticket = item->ticket;
            const bool interrupted = item->group == Unavailable;
            auto *desk = parentWidget();
            if (acceptLayer(this)) new TaskWait(desk, ticket, interrupted);
        });
        watch->setObjectName("activityWatchOpen");
        watch->setToolTip("Watch all tabs in a separate read-only window from this snapshot");
        watch->setAutoDefault(false);
        heading->addWidget(watch);
        watch->setVisible(!recovery);
        watchTab->setObjectName("activityWatchTab");
        watchTab->setAutoDefault(false);
        watchTab->setVisible(!recovery);
        heading->addWidget(watchTab);
        choice.bind(watchTab, note, [this] {
            const auto *item = current();
            if (!item || stale || recovery || resume.isEmpty()) return;
            const auto tab = item->ticket.tab;
            auto *desk = parentWidget();
            if (acceptLayer(this)) watchActivity(desk, this->instance, resume, tab);
        });
        reports->setVisible(!recovery);
        if (dismiss) heading->addWidget(dismiss);
        box->addLayout(heading);
        activation.bind(watch, [this] {
            auto *desk = parentWidget();
            if (acceptLayer(this)) watchActivity(desk, this->instance, resume, {});
        });
        rows->setObjectName("activityRows");
        rows->setAccessibleName(recovery ? "Interrupted tasks across local spaces" : "Local programs grouped by leader exit and output");
        rows->setHeaderLabels({"Leader", "Output", "Placement", "Space", "Task", "Tab", "Activity", "List"});
        rows->setColumnHidden(6, true);
        rows->setColumnHidden(7, true);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(3, QHeaderView::Stretch);
        box->addWidget(rows, 1);
        if (!recovery) setupClear(box);
        preview->setObjectName("activityPreview");
        preview->setAccessibleName("Program activity and local address");
        preview->setReadOnly(true);
        preview->setTabChangesFocus(true);
        preview->setMaximumHeight(165);
        box->addWidget(preview);
        box->addWidget(viewers);
        note->setObjectName("activityGuide");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *actions = new QHBoxLayout;
        refresh->setObjectName("activityRefresh");
        refresh->setToolTip("Refresh the original desk · F5 in the filter or list");
        copy->setObjectName("activityCopy");
        observer->setObjectName("activityObserver");
        observer->setToolTip("View the selected task in a separate read-only window");
        go->setObjectName("activityJump");
        auto *close = new QPushButton("Close");
        close->setObjectName("activityClose");
        emergency->setObjectName("emergencyStop");
        emergency->setToolTip("Review a single SIGTERM request without a durable receipt, even when storage is blocked");
        emergency->setVisible(bool(control));
        if (control) {
            choice.bind(emergency, note, [this, control = std::move(control)] {
                const auto *item = current();
                if (!loaded || !item || !item->stoppable)
                    return;
                const auto &ticket = item->ticket;
                const QJsonObject version{{"tab", ticket.tab}, {"revision", ticket.revision}};
                const QJsonObject scope{{"target", ticket.target}, {"tab", version},
                                        {"hold", item->hold.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(item->hold)}};
                reviewEmergency(this, scope, item->text(3), item->active ? control(ticket) : nullptr);
            });
        }
        output->setObjectName("activityOutput");
        choice.bind(output, note, [this] {
            const auto *item = current();
            if (!loaded || !item) return;
            if (item->group == Unavailable)
                inspectOwnerLoss(this, item->ticket, item->interrupted);
            else if (!item->active)
                showEvidence(this, item->ticket, item->text(2) + " · No job was started.");
        });
        parked->setObjectName("activityParked");
        parked->setToolTip("Review the original parked tab and every pane in it. Nothing is recovered automatically.");
        choice.bind(parked, note, [this, review = std::move(review)] {
            const auto *item = current();
            if (!review(this, item->ticket, item->heldTab)) {
                query->setFocus();
                parked->setEnabled(false);
                preview->appendPlainText("This hold does not match the desk. Close Activity and refresh the desk before reviewing it.");
            }
        });
        for (auto *button : {refresh, copy, emergency, close, observer, output, parked, go}) {
            button->setAutoDefault(false);
            actions->addWidget(button);
        }
        actions->insertStretch(3);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &Activity::read);
        choice.bind(copy, note, [this] {
            QApplication::clipboard()->setText("task:" + current()->ticket.task);
        });
        choice.bind(observer, note, [this] {
            const auto ticket = current()->ticket;
            if (acceptLayer(this)) openObserver(ticket);
        });
        connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, this, [this] { revealedFrom.reset(); });
        activation.bind(go, [this, jump = std::move(jump)] {
            const auto *item = current();
            if (!item || recovery || stale) return;
            auto top = revealedFrom ? *revealedFrom : TreePlace::capture(rows);
            if (!choice.review(note)) {
                revealedFrom = std::move(top);
                return;
            }
            ActivityReading point{item->ticket, query->text(), scope->currentData().toString(), item->state,
                blurredRange ? *blurredRange : SearchFilter::QueryRange::capture(query), std::move(top),
                showCleared->isChecked(), this->cut.cleared.contains(item->run())};
            if (acceptLayer(this)) jump(std::move(point));
        });
        connect(query, &QLineEdit::textChanged, this, [this] {
            returning.reset();
            blurredRange.reset();
            if (loaded) filter(nullptr);
        });
        connect(rows, &QTreeWidget::currentItemChanged, this, &Activity::describe);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Activity::describe);
        connect(rows, &QTreeWidget::itemDoubleClicked, this, [this](QTreeWidgetItem *item) {
            if (item == current()) (recovery ? output : go)->click();
        });
        installListKeys(query, rows, keys, ListEntry::FirstIfEmpty);
        query->installEventFilter(this);
        rows->installEventFilter(this);
        query->setFocus();
        open();
        if (returning) {
            const QSignalBlocker guard(query);
            query->setText(returning->query);
            returning->range.restore(query);
            scope->setCurrentIndex(scope->findData(returning->scope));
            showCleared->setChecked(returning->showCleared);
        }
        read();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == query) {
            if (event->type() == QEvent::FocusOut) blurredRange = SearchFilter::QueryRange::capture(query);
            if (event->type() == QEvent::FocusIn) blurredRange.reset();
        }
        if (activation.filter(object, event)) return true;
        if (event->type() != QEvent::KeyPress || activation.composing())
            return QDialog::eventFilter(object, event);
        const auto *key = static_cast<QKeyEvent *>(event);
        if (layoutCommit(*key)) return false;
        if (key->key() == Qt::Key_F5 && !key->modifiers()) {
            if (!key->isAutoRepeat()) refresh->click();
            return true;
        }
        if (object == rows && key->matches(QKeySequence::Copy)) {
            if (!key->isAutoRepeat()) copy->click();
            return true;
        }
        return false;
    }

    Program *current() const
    {
        auto *item = static_cast<Program *>(rows->currentItem());
        return loaded && item && item->isSelected() && !item->isHidden() ? item : nullptr;
    }

    // Undo belongs to the confirmed edit, not the selection. An intervening
    // edit invalidates it even if another window put every label back.
    const Program *lastMoved() const
    {
        const auto &move = cut.listMove;
        if (move.isEmpty() || move["revision"] != revision) return nullptr;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            const auto *item = static_cast<Program *>(rows->topLevelItem(i));
            if (move["task"] == item->ticket.task && move["target"] == item->ticket.target && move["state"] == item->state &&
                (move["previous"] == "active" || item->drained())) return item;
        }
        return nullptr;
    }

    void reviewState(bool restoring = false)
    {
        const auto *item = restoring ? lastMoved() : current();
        if (!item || stale || revision.isEmpty()) return;
        const auto ticket = item->ticket;
        const auto original = item->state;
        auto *dialog = new QDialog(this);
        dialog->setObjectName("taskDisposition");
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setWindowTitle(restoring ? "Activity · Undo personal list change" : "Activity · Put away or reopen");
        dialog->resize(590, 360);
        auto *box = new QVBoxLayout(dialog);
        auto *info = new QLabel("Only the personal list for this completed run changes. Settle means done for now. Archive keeps it in Archived. "
                                "Reopen returns it to Current without restarting it. No questions, unread marks, files, history, terminals or linked sessions change.");
        info->setWordWrap(true);
        box->addWidget(info);
        auto *evidence = new QPlainTextEdit(item->details);
        evidence->setObjectName("dispositionEvidence");
        evidence->setAccessibleName("Reviewed task and original run");
        evidence->setReadOnly(true);
        evidence->setTabChangesFocus(true);
        box->addWidget(evidence, 1);
        auto *actions = new QHBoxLayout;
        auto *destination = new QComboBox;
        destination->setObjectName("dispositionChoice");
        destination->setAccessibleName("Move completed task to");
        const auto offer = [&](const QString &label, const QString &state) {
            if (original != state && (!restoring || cut.listMove["previous"] == state)) destination->addItem(label, state);
        };
        offer("Reopen · Current", "active");
        if (item->drained()) {
            offer("Settle · Done for now", "settled");
            offer("Archive · Keep history", "archived");
        }
        if (restoring) {
            const auto list = item->text(7).isEmpty() ? QStringLiteral("Current") : item->text(7);
            info->setText("Undo the last list change in this window: " + list + " → " + destination->currentText() +
                          ". Only the run below changes. Any newer list change blocks Undo. No program is started or stopped.");
            destination->setEnabled(false);
        }
        auto *retained = new QPushButton("What stays…");
        retained->setObjectName("dispositionRetention");
        retained->setAutoDefault(false);
        actions->addWidget(retained);
        connect(retained, &QPushButton::clicked, dialog, [dialog, ticket, project = item->project] {
            new TaskRetention(dialog, ticket, project);
        });
        actions->addWidget(destination, 1);
        auto *cancel = new QPushButton("Cancel");
        auto *apply = new QPushButton(restoring ? "Undo move" : "Move task");
        apply->setObjectName("dispositionApply");
        cancel->setAutoDefault(false);
        apply->setAutoDefault(false);
        actions->addWidget(cancel);
        actions->addWidget(apply);
        box->addLayout(actions);
        connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
        auto *gesture = new ButtonActivation(dialog);
        connect(destination, &QComboBox::currentIndexChanged, dialog, [gesture] { gesture->cancel(); });
        gesture->bind(apply, [this, dialog, destination, ticket, original, restoring, expected = revision] {
            const auto state = destination->currentData().toString();
            if (state.isEmpty() || !acceptLayer(dialog, this) || stale || expected != revision) return;
            const auto *source = restoring ? lastMoved() : current();
            if (!source || source->ticket != ticket || source->state != original) return;
            if (restoring) query->setFocus();
            stale = true;
            refresh->setEnabled(false);
            watch->setEnabled(false);
            describe();
            counts->setText("Saving the task list on this device…");
            const QJsonObject request{{"task", ticket.task}, {"target", ticket.target}, {"state", state}};
            fetch(this, {"task-state", expected, "--instance", instance["boot"].toString(), instance["keeper"].toString()},
                  [this, request, original, restoring](const QJsonObject &result) {
                if (result["task"] == request["task"] && result["target"] == request["target"] && result["state"] == request["state"] &&
                    result["previous"] == original && destinationId(result["revision"].toString())) {
                    cut.listMove = restoring ? QJsonObject{} : result;
                    read();
                    return;
                }
                refresh->setEnabled(true);
                counts->setText(result["refused"] == "stale" ? "Task list changed · Nothing overwritten · Refresh to review." :
                                result["refused"] == "busy" ? "Private records busy · Refresh and try again." :
                                "Move not confirmed · Refresh to check the task list.");
                announce(counts, counts->text());
            }, QJsonDocument(request).toJson(QJsonDocument::Compact));
        });
        dialog->open();
        if (restoring) cancel->setFocus();
        else destination->setFocus();
    }

    void personal(const QJsonObject &record)
    {
        const auto marks = record["v1"].toObject();
        revision = record["revision"].isNull() ? "none" : record["revision"].toString();
        if (!record["v1"].isObject() || (revision != "none" && !destinationId(revision))) revision.clear();
        QHash<QString, int> totals;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *item = static_cast<Program *>(rows->topLevelItem(i));
            const auto entry = marks.value(item->ticket.task).toObject();
            if (entry["target"] == item->ticket.target && (entry["state"] == "settled" || entry["state"] == "archived")) {
                item->state = entry["state"].toString();
                item->setText(7, item->state == "settled" ? "Settled" : "Archived");
                item->details += "\nPersonal list: " + item->text(7) + " · This device only";
            }
            ++totals[item->state];
        }
        if (!revision.isEmpty() && !cut.listMove.isEmpty() && cut.listMove["revision"] != revision)
            cut.listMove = {};
        const auto *moved = lastMoved();
        if (moved) undoMove->setText(moved->state == "archived" ? "Undo archive…" :
                                     moved->state == "settled" ? "Undo settle…" : "Undo reopen…");
        undoMove->setVisible(moved && !putAway->isHidden());
        rows->setColumnHidden(7, marks.isEmpty());
        scope->setEnabled(!revision.isEmpty());
        const QSignalBlocker guard(scope);
        if (revision.isEmpty()) scope->setCurrentIndex(3);
        scope->setItemText(0, QString("Current · %1").arg(totals.value("active")));
        scope->setItemText(1, QString("Settled · %1").arg(totals.value("settled")));
        scope->setItemText(2, QString("Archived · %1").arg(totals.value("archived")));
        scope->setItemText(3, revision.isEmpty() ? "Lists unavailable · Showing all" : QString("All lists · %1").arg(rows->topLevelItemCount()));
    }

    void setupClear(QVBoxLayout *box)
    {
        auto *bar = new QHBoxLayout;
        clear = new QPushButton("Clear drained");
        clear->setObjectName("activityClear");
        clear->setToolTip("Hide matching leader exits with drained output in this window. No task, question, tab or output is changed.");
        undo = new QPushButton("Undo clear");
        undo->setObjectName("activityUndo");
        restore = new QPushButton("Restore row");
        restore->setObjectName("activityRestore");
        showCleared = new QCheckBox("Show cleared");
        showCleared->setObjectName("activityShowCleared");
        for (auto *button : {clear, undo, restore}) button->setAutoDefault(false);
        bar->addWidget(clear);
        bar->addWidget(undo);
        bar->addWidget(showCleared);
        bar->addWidget(restore);
        bar->addWidget(new QLabel("This window only · History kept"));
        bar->addStretch();
        retained = new QPushButton("What stays…");
        retained->setObjectName("activityRetention");
        retained->setAutoDefault(false);
        retained->setToolTip("Check retained rows and saved reference status for this run. No content, folder access or provider contact.");
        bar->addWidget(retained);
        choice.bind(retained, note, [this] {
            if (const auto *item = current(); !stale && item) new TaskRetention(this, item->ticket, item->project);
        });
        box->addLayout(bar);
        activation.bind(clear, [this] {
            if (stale || eligible.isEmpty()) return;
            cut.undo = eligible;
            cut.cleared.unite(eligible);
            updateCut(QString("Cleared %1 drained programs in this window.").arg(eligible.size()));
        });
        activation.bind(undo, [this] {
            if (stale || cut.undo.isEmpty()) return;
            cut.cleared.subtract(cut.undo);
            cut.undo.clear();
            updateCut("Last clear undone. Other cleared rows are unchanged.");
        });
        choice.bind(restore, note, [this] {
            if (stale || !current()) return;
            const auto run = current()->run();
            cut.cleared.remove(run);
            cut.undo.remove(run);
            updateCut("Restored this program to Activity.");
        });
        connect(showCleared, &QCheckBox::toggled, this, [this] { if (loaded) updateCut({}); });
    }

    void updateCut(const QString &message)
    {
        const auto *item = current();
        const auto pin = item ? item->ticket : Ticket{};
        filter(&pin);
        if (!message.isEmpty()) announce(counts, message);
    }

    void read()
    {
        stale = true;
        refresh->setEnabled(false);
        watch->setEnabled(false);
        if (dismiss) dismiss->setEnabled(false);
        describe();
        counts->setText(loaded ? "Refreshing · Previous snapshot for reading only." : "Reading local program activity…");
        QStringList args{"events"};
        if (!recovery) args << "--personal";
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        fetch(this, args, [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            // Capture at publication: a later scroll, filter or deliberate
            // deselection during the read supersedes the initial position.
            const auto place = TreePlace::capture(rows);
            const auto *item = current();
            const auto choice = item ? item->ticket : Ticket{};
            const bool preserve = loaded;
            const QSignalBlocker block(rows);
            if (!populate(data["snapshot"].toObject())) {
                counts->setText(loaded ? "Refresh failed · Previous snapshot for reading only. Try Refresh again."
                                       : "Local activity unavailable");
                if (!loaded) preview->setPlainText("Could not verify a snapshot of this local desk. It may be offline or replaced.");
                announce(counts, counts->text());
                return;
            }
            if (!recovery) personal(data["disposition"].toObject());
            loaded = true;
            stale = false;
            resume = data["resume"].toString();
            watch->setEnabled(!resume.isEmpty());
            if (returning) {
                filter(&returning->selected);
                returning->top.restore(rows);
                returning.reset();
            } else {
                filter(preserve ? &choice : nullptr);
                place.restore(rows);
            }
        });
    }

    bool populate(const QJsonObject &snapshot)
    {
        const auto layout = snapshot["layout"].toObject();
        if (instance["boot"].toString().isEmpty() || instance["keeper"].toString().isEmpty() ||
            layout["instance"] != instance || !layout["tabs"].isArray() || !snapshot["programs"].isArray())
            return false;

        QHash<QString, QString> spaces;
        QHash<QString, QJsonObject> tasks;
        const auto home = layout["space"].toString();
        spaces.insert(home, "Home");
        for (const auto &value : layout["spaces"].toArray()) {
            const auto space = value.toObject();
            spaces.insert(space["id"].toString(), space["name"].toString());
        }
        for (const auto &value : layout["tasks"].toArray()) {
            const auto binding = value.toObject();
            tasks.insert(binding["run"].toString(), binding);
        }
        QHash<QString, QJsonObject> programs;
        for (const auto &value : snapshot["programs"].toArray()) {
            const auto program = value.toObject();
            programs.insert(program["target"].toObject()["pane"].toString(), program);
        }

        // Stage detached groups until every layout target has exactly its own
        // program and task. Never join a status to a pane by position alone.
        QTreeWidgetItem groups[GroupCount];
        for (const auto &value : layout["tabs"].toArray()) {
            const auto tab = value.toObject();
            const auto space = tab["space"].toString(home);
            auto add = [&](const QJsonObject &target) {
                const auto binding = tasks.take(target["run"].toString());
                Ticket ticket{space, tab["id"].toString(), binding["task"].toString(), target,
                              tab["revision"].toString()};
                const auto program = programs.take(ticket.pane());
                if (program["target"] != target || target["instance"] != instance || ticket.task.isEmpty() ||
                    ticket.pane().isEmpty() || ticket.tab.isEmpty() || ticket.revision.isEmpty() || !spaces.contains(space))
                    return false;
                if (!recovery || (!tab.contains("end") && interruptedWork(program)))
                    new Program(groups, std::move(ticket), spaces.value(space), tab, program, binding["project"].toString());
                return true;
            };
            if (!add(tab["root"].toObject()))
                return false;
            for (const auto &split : tab["splits"].toArray())
                if (!add(split.toObject()["target"].toObject()))
                    return false;
        }
        for (const auto &value : layout["closed"].toArray()) {
            const auto closed = value.toObject();
            const auto target = closed["target"].toObject();
            const auto space = closed["space"].toString();
            const auto binding = tasks.take(target["run"].toString());
            Ticket ticket{space, closed["tab"].toString(), binding["task"].toString(), target,
                          closed["revision"].toString()};
            const auto program = programs.take(ticket.pane());
            if (program["target"] != target || target["instance"] != instance || ticket.task.isEmpty() ||
                ticket.pane().isEmpty() || ticket.tab.isEmpty() || ticket.revision.isEmpty() || !spaces.contains(space) ||
                !program["eof"].toBool() || !closed["exit"].isDouble() || closed["exit"] != program["exit"] ||
                closed["operation"].toString().isEmpty())
                return false;
            if (!recovery)
                new Program(groups, std::move(ticket), spaces.value(space), closed, program, binding["project"].toString());
        }
        if (!programs.isEmpty() || !tasks.isEmpty())
            return false;
        rows->clear();
        for (auto &group : groups)
            rows->addTopLevelItems(group.takeChildren());
        if (!recovery) {
            if (cut.instance != instance) cut = {instance, {}, {}, {}};
            if (!cut.cleared.isEmpty()) {
                QSet<QString> stillDrained;
                for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                    const auto *item = static_cast<Program *>(rows->topLevelItem(i));
                    if (item->drained() && cut.cleared.contains(item->run())) stillDrained.insert(item->run());
                }
                cut.cleared = std::move(stillDrained);
                cut.undo.intersect(cut.cleared);
            }
        }
        return true;
    }

    void filter(const Ticket *pin)
    {
        const QSignalBlocker blocker(rows);
        const auto text = query->text().trimmed();
        const auto colon = text.indexOf(':');
        const auto field = colon < 0 ? QString() : text.left(colon).toLower();
        const auto value = QStringView(text).sliced(colon + 1).trimmed();
        const bool exact = destinationId(text);
        const auto matches = [&](const Program *item) {
            const auto &ticket = item->ticket;
            if (field == "name") return item->text(3).contains(value, Qt::CaseInsensitive);
            if (field == "task") return ticket.task.startsWith(value, Qt::CaseInsensitive);
            if (field == "pane") return ticket.pane().startsWith(value, Qt::CaseInsensitive);
            if (field == "run") return ticket.target["run"].toString().startsWith(value, Qt::CaseInsensitive);
            if (field == "tab") return ticket.tab.startsWith(value, Qt::CaseInsensitive);
            if (field == "space") return ticket.space.startsWith(value, Qt::CaseInsensitive);
            if (field == "hold") return !item->hold.isEmpty() &&
                (!item->hold.compare(value, Qt::CaseInsensitive) || !holdAddress(item->hold, ticket.tab).compare(text, Qt::CaseInsensitive));
            if (exact) return !ticket.task.compare(text, Qt::CaseInsensitive) || !ticket.tab.compare(text, Qt::CaseInsensitive) ||
                !ticket.pane().compare(text, Qt::CaseInsensitive) || !ticket.space.compare(text, Qt::CaseInsensitive) ||
                !ticket.target["run"].toString().compare(text, Qt::CaseInsensitive) || !item->hold.compare(text, Qt::CaseInsensitive) ||
                !item->removal.compare(text, Qt::CaseInsensitive);
            return item->details.contains(text, Qt::CaseInsensitive);
        };
        Program *match = nullptr;
        int shown = 0, exits = 0, draining = 0;
        eligible.clear();
        const bool addressed = exact || field == "task" || field == "run" || field == "pane";
        const bool reveal = !recovery && (showCleared->isChecked() || addressed);
        const auto list = recovery ? QStringLiteral("all") : scope->currentData().toString();
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *item = static_cast<Program *>(rows->topLevelItem(i));
            const bool cleared = !recovery && item->drained() && cut.cleared.contains(item->run());
            item->setText(6, cleared ? "Cleared here" : "");
            const bool inList = list == "all" || list == item->state || (list == "active" &&
                (item->group == Unavailable || addressed || (!text.isEmpty() && item->state == "settled")));
            item->setHidden(!inList || (cleared && !reveal) || !matches(item));
            if (item->isHidden())
                continue;
            if (!recovery && item->drained() && !cleared) eligible.insert(item->run());
            if (!match && (!pin || item->ticket == *pin) && (!returning ||
                (!revision.isEmpty() && returning->state == item->state && returning->cleared == cleared && item->group != Unavailable)))
                match = item;
            item->number = ++shown;
            exits += item->group == ExitedOpen || item->group == Zero || item->group == Nonzero ||
                     (item->group == Unavailable && item->interrupted["exit"].isDouble());
            draining += item->group == ExitedOpen;
        }
        // Keep the refresh or failure notice visible while filtering.
        if (!stale && recovery) {
            dismiss->setEnabled(text.isEmpty() && shown);
            counts->setText(QString("Affected tasks: %1 of %2 · No exit observed: %3 · Exit observed: %4")
                                .arg(shown).arg(rows->topLevelItemCount()).arg(shown - exits).arg(exits));
        } else if (!stale) {
            counts->setText(QString("Programs: %1 of %2 · Leader exits: %3 · Output still open after exit: %4 · No exit observed: %5")
                                .arg(shown).arg(rows->topLevelItemCount()).arg(exits).arg(draining).arg(shown - exits));
        }
        if (!recovery) {
            rows->setColumnHidden(6, !reveal || cut.cleared.isEmpty());
            clear->setText(QString("Clear drained · %1").arg(eligible.size()));
            undo->setText(QString("Undo clear · %1").arg(cut.undo.size()));
            showCleared->setText(QString("Show cleared · %1").arg(cut.cleared.size()));
        }
        rows->shown = shown;
        rows->publishOrder();
        if (!pin && (field == "hold" || (shown > 1 && (exact || field == "task" || field == "pane" || field == "run" ||
                                                       field == "tab" || field == "space")))) match = nullptr;
        rows->setCurrentItem(match);
        describe();
        if (pin && !pin->task.isEmpty() && !match) {
            const QString lost = "The previous selection changed or is no longer visible.";
            if (shown) preview->setPlainText(lost + " Select a program to continue.");
            announce(counts, lost);
        }
    }

    void describe()
    {
        revealedFrom.reset();
        activation.cancel();
        note->setText(recovery ? "Snapshot only · Enter to inspect · Dismiss hides this notice here, not the original panes or Activity." :
                                 "Snapshot only · Refresh to check for changes · Down to browse · Enter to jump to an open tab");
        const auto *item = current();
        const bool verified = item && !stale;
        if (!recovery) {
            retained->setEnabled(verified);
            putAway->setEnabled(verified && !revision.isEmpty() && (item->drained() || item->state != "active"));
            undoMove->setEnabled(!stale);
            putAway->setToolTip(revision.isEmpty() ? "Personal lists unavailable · Refresh to check again" :
                "Review this task after leader exit and output drain. Reopen never starts a program.");
            clear->setEnabled(!stale && !eligible.isEmpty());
            undo->setEnabled(!stale && !cut.undo.isEmpty());
            restore->setEnabled(verified && item->drained() && cut.cleared.contains(item->run()));
            showCleared->setEnabled(loaded && (showCleared->isChecked() || !cut.cleared.isEmpty()));
        }
        query->setAccessibleDescription(!loaded ? QString() : item ? item->position() + " · Down to review" :
            rows->shown ? "No program selected · Down to choose" : "No matching local programs");
        copy->setEnabled(verified);
        const bool lost = item && item->group == Unavailable;
        reports->setEnabled(verified && !lost);
        wait->setEnabled(!recovery && verified);
        watchTab->setEnabled(!recovery && verified && !resume.isEmpty());
        watchTab->setToolTip(watchTab->isEnabled() ? "Watch tab " + item->ticket.tab +
            " from this snapshot. Includes every pane in this tab. Does not follow a pane to a different tab." :
            "Select a program in a verified snapshot to watch its tab.");
        watchTab->setAccessibleDescription(watchTab->toolTip());
        wait->setToolTip(lost ? "Owner unavailable. Only pane removal and original tab End can be checked." :
                              "Check leader exit, drained output, new bytes, bells, text, pane removal or original tab End without taking control");
        wait->setAccessibleDescription(wait->toolTip());
        // Saved references survive the terminal owner. They do not attest
        // to the identity of a program that wrote to this terminal.
        linked->setEnabled(verified);
        omp->setEnabled(verified);
        go->setEnabled(verified && item->active && !lost);
        const bool held = item && !lost && !item->hold.isEmpty();
        go->setVisible(!held);
        parked->setVisible(held);
        parked->setEnabled(verified && held);
        observer->setEnabled(go->isEnabled() && !lost);
        observer->setVisible(!recovery && (!item || (item->active && !lost)));
        if (viewers->isAncestorOf(QApplication::focusWidget())) query->setFocus();
        viewers->offer(!recovery && observer->isEnabled() ? item->ticket : Ticket{});
        output->setText(lost ? "Recovery details…" : "Retained output…");
        output->setVisible(item && (!item->active || lost));
        output->setEnabled(verified && (!item->active || lost));
        emergency->setEnabled(verified && item->stoppable);
        if (!loaded)
            preview->clear();
        else if (item) {
            const auto text = item->text(6).isEmpty() ? item->details : "Cleared here · History retained\n" + item->details;
            if (preview->toPlainText() != text) preview->setPlainText(text);
        } else if (rows->topLevelItemCount()) {
            preview->setPlainText(rows->shown ? "Select a program to continue." : "No matching local programs.");
        } else
            preview->setPlainText(recovery ? "No interrupted tasks in this snapshot." : "No local programs in this snapshot.");
    }

    const QJsonObject instance;
    const bool recovery;
    ActivityCut &cut;
    std::optional<ActivityReading> returning;
    std::optional<TreePlace> revealedFrom;
    std::optional<SearchFilter::QueryRange> blurredRange;
    QSet<QString> eligible;
    QString revision;
    QComboBox *scope = nullptr;
    QPushButton *putAway = nullptr, *undoMove = nullptr, *retained = nullptr;
    QPushButton *clear = nullptr, *undo = nullptr, *restore = nullptr;
    QCheckBox *showCleared = nullptr;
    QPushButton *dismiss = nullptr;
    bool loaded = false, stale = true;
    QLineEdit *query = new LocalField;
    QLabel *counts = new QLabel;
    ProgramRows *rows = new ProgramRows;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QString resume;
    QPushButton *reports = new QPushButton("Program reports…");
    QPushButton *linked = new QPushButton("Linked history…");
    QPushButton *omp = ompHistoryButton("activityOmp");
    QPushButton *wait = new QPushButton("Wait…");
    QPushButton *watch = new QPushButton("Watch…");
    QPushButton *watchTab = new QPushButton("Watch tab…");
    QPushButton *refresh = new QPushButton("Refresh");
    QPushButton *copy = new QPushButton("Copy task address");
    QPushButton *observer = new QPushButton("View in new window");
    QPushButton *output = new QPushButton("Retained output…");
    QPushButton *emergency = new QPushButton("Emergency stop…");
    QPushButton *parked = new QPushButton("Review in Parked…");
    QPushButton *go = new QPushButton("Jump");
    ListActivation activation{this, rows, recovery ? output : go};
    QLabel *note = new QLabel;
    VisibleChoice choice{rows, activation};
    ViewerPicker *viewers = new ViewerPicker(this, choice, note);
};
} // namespace

void openActivity(QWidget *parent, const QJsonObject &instance, const QJsonObject &keys,
                  std::optional<ActivityReading> returning, std::function<void(ActivityReading)> jump,
                  std::function<QWidget *(const Ticket &)> control,
                  ActivityHold review, DismissInterruptions dismiss, ActivityCut &cut)
{
    new Activity(parent, instance, keys, std::move(returning), std::move(jump), std::move(control), std::move(review), std::move(dismiss), cut);
}
