#include "resource_overview.h"
#include "recovery.h"
#include "filtered_tree.h"
#include "boot_clock.h"
#include "fetch.h"
#include "memory_strip.h"
#include "pressure.h"
#include "search.h"
#include "visible_choice.h"

#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include "local_field.h"
#include <QPushButton>
#include <QScreen>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <optional>
#include <utility>

namespace {
enum Column { Task, State, Rss, Cpu, Processes, Builds, History, Cache, Observation, Leader, Output, Space, Tab, Pane, Run };

class TaskRow final : public QTreeWidgetItem {
public:
    TaskRow(Ticket route, const QJsonObject &record, int hz, MemoryStrip::BuildCharge builds) : ticket(std::move(route))
    {
        setText(Task, ticket.task.left(10));
        setToolTip(Task, "task:" + ticket.task);
        setData(Task, Qt::UserRole, ticket.task);
        setData(Task, Qt::UserRole + 1, ticket.target);
        setText(State, record["state"].toString());
        setText(Space, ticket.space);
        setText(Tab, ticket.tab);
        setText(Pane, ticket.pane());
        setText(Run, ticket.target["run"].toString());
        if (record["unavailable"] == "owner") {
            setText(Leader, "Unknown");
            setText(Output, "Unknown");
            setText(Observation, "Owner unavailable");
            for (int column = Rss; column <= Cache; ++column) setText(column, "Unknown");
            return;
        }
        const auto exit = record["exit"].toInteger();
        const bool exited = !record["exit"].isNull();
        setText(Leader, !exited ? QString("No exit observed") : exit < 0 ? QString("Signal %1").arg(-exit)
                                                                        : QString("Exited (%1)").arg(exit));
        setText(Output, record["eof"].toBool() ? "Drained" : exited ? "Still open" : "Open");
        setText(Observation, record["incomplete"].toBool() ? "Incomplete" : "Complete");

        bool rssOk, cpuOk;
        const auto bytes = record["residentBytes"].toString().toULongLong(&rssOk);
        const auto ticks = record["cpuTicks"].toString().toULongLong(&cpuOk);
        if (rssOk)
            metric(Rss, bytes, QString::number(double(bytes) / 1048576, 'f', 1) + " MiB");
        if (cpuOk)
            metric(Cpu, ticks, QString::number(double(ticks) / hz, 'f', 2) + " s");
        metric(Processes, record["processes"].toInteger());
        if (builds.bytes)
            metric(Builds, *builds.bytes, builds.scopes ? QString::number(double(*builds.bytes) / 1048576, 'f', 1) + " MiB" : QString("None"));
        setToolTip(Builds, builds.scopes ? QString("%1 linked build scopes. See Memory details. Not additive with RSS.").arg(builds.scopes) :
                   builds.bytes ? QString("No linked build scopes at this sample") : QString("Build accounting unavailable"));
        const auto retention = record["retention"].toObject();
        if (!retention.isEmpty()) {
            const auto count = retention["historyRows"].toInteger();
            QString history = QString::number(count);
            if (retention["historyGap"].toBool())
                history += " · Earlier history lost";
            if (retention["alternate"].toBool())
                history += " · Alternate screen";
            metric(History, count, history);
            metric(Cache, retention["encodedBytes"].toInteger());
        }
        for (int column = Rss; column <= Cache; ++column) {
            if (!values[column - Rss])
                setText(column, "Unknown");
            setTextAlignment(column, Qt::AlignRight | Qt::AlignVCenter);
        }
    }

    QVariant data(int column, int role) const override
    {
        if (column != Task || role != Qt::AccessibleDescriptionRole)
            return QTreeWidgetItem::data(column, role);
        if (isHidden()) return {};
        return "task:" + ticket.task + " · " + text(State) + " · " + text(Observation) + " · " + text(Leader) +
               " · Output " + text(Output) + " · space:" + ticket.space + " · tab:" + ticket.tab +
               " · pane:" + ticket.pane() + " · run:" + text(Run);
    }

    bool matches(const QString &query, const std::optional<DestinationAddress> &address) const
    {
        if (address && !address->field.isEmpty()) {
            const auto &field = address->field;
            const auto &prefix = address->value;
            if (field == "task") return ticket.task.startsWith(prefix, Qt::CaseInsensitive);
            if (field == "space") return ticket.space.startsWith(prefix, Qt::CaseInsensitive);
            if (field == "tab") return ticket.tab.startsWith(prefix, Qt::CaseInsensitive);
            if (field == "pane") return ticket.pane().startsWith(prefix, Qt::CaseInsensitive);
            return field == "run" && text(Run).startsWith(prefix, Qt::CaseInsensitive);
        }
        return query.isEmpty() || ticket.task.contains(query, Qt::CaseInsensitive) ||
               ticket.space.contains(query, Qt::CaseInsensitive) || ticket.tab.contains(query, Qt::CaseInsensitive) ||
               text(Pane).contains(query, Qt::CaseInsensitive) || text(Run).contains(query, Qt::CaseInsensitive) ||
               text(State).contains(query, Qt::CaseInsensitive) || !text(Observation).compare(query, Qt::CaseInsensitive);
    }

    bool operator<(const QTreeWidgetItem &item) const override
    {
        const auto &other = static_cast<const TaskRow &>(item);
        const int column = treeWidget()->sortColumn();
        if (column >= Rss && column <= Cache) {
            // Compare original counters, not rounded display values. Unknowns sort last in either direction.
            const auto a = values[column - Rss], b = other.values[column - Rss];
            if (a.has_value() != b.has_value())
                return a.has_value() == (treeWidget()->header()->sortIndicatorOrder() == Qt::AscendingOrder);
            if (a != b)
                return a < b;
        } else if (column != Task && text(column) != other.text(column)) {
            return text(column) < other.text(column);
        }
        return ticket.task < other.ticket.task;
    }

    const Ticket ticket;

private:
    void metric(Column column, quint64 value, const QString &label = {})
    {
        values[column - Rss] = value;
        setText(column, label.isEmpty() ? QString::number(value) : label);
    }

    std::optional<quint64> values[Cache - Rss + 1];
};

class Overview final : public QDialog {
public:
    Overview(QWidget *parent, const QJsonObject &owner) : QDialog(parent), instance(owner)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("resourceOverview");
        setWindowTitle("Resource overview · Local · " + QSysInfo::machineHostName());
        resize(QSize(980, 540).boundedTo(screen()->availableGeometry().size()));
        auto *box = new QVBoxLayout(this);
        filter->setObjectName("overviewFilter");
        filter->setAccessibleName("Filter resources by ID, state or observation");
        filter->setPlaceholderText("Filter by task, space, tab, pane, run or state");
        filter->setClearButtonEnabled(true);
        box->addWidget(filter);
        status->setObjectName("overviewStatus");
        status->setAccessibleName("Resource sample status");
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        box->addWidget(status);
        box->addWidget(memory);
        rows->setObjectName("overviewRows");
        rows->setAccessibleName("Local task resources");
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHeaderLabels({"Task", "State", "RSS (est.)", "CPU time", "Processes", "Build charge", "History rows", "Cache bytes",
                               "Observation", "Leader", "Output", "Space", "Tab", "Pane", "Run"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->sortByColumn(Rss, Qt::DescendingOrder);
        rows->setSortingEnabled(true);
        box->addWidget(rows, 1);
        selection->setTextFormat(Qt::PlainText);
        selection->setWordWrap(true);
        selection->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(selection);
        box->addWidget(hint);
        auto *note = new QLabel("All local spaces except temporary shells. CPU time adds up over each observed process’s lifetime. "
                                "RSS can count shared pages twice. Short-lived or detached processes may be missed; zombies are excluded. "
                                "Details samples the selected task again.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *footer = new QHBoxLayout;
        refresh->setObjectName("overviewRefresh");
        details->setObjectName("overviewDetails");
        recovery->setObjectName("overviewRecovery");
        recovery->hide();
        auto *close = new QPushButton("Close");
        for (auto *button : {refresh, details, recovery, close}) {
            button->setAutoDefault(false);
            footer->addWidget(button);
        }
        if (auto *feed = parent->window()->findChild<PressureNotice *>()) {
            auto *warnings = new QPushButton;
            warnings->setObjectName("overviewWarnings");
            warnings->setAutoDefault(false);
            auto update = [this, feed, warnings] {
                const bool known = feed->report()["instance"] == instance;
                warnings->setEnabled(known);
                warnings->setText(known ? feed->text() + "…" : QString("Warnings unavailable"));
                warnings->setToolTip(feed->toolTip());
            };
            connect(feed, &PressureNotice::changed, this, update);
            connect(warnings, &QPushButton::clicked, this, [this, feed] { feed->inspect(this); });
            update();
            footer->insertWidget(1, warnings);
        }
        footer->insertStretch(1);
        box->addLayout(footer);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &Overview::read);
        choice.bind(details, hint, [this] {
            if (const auto *row = selected())
                showTaskResources(this, row->ticket);
        });
        choice.bind(recovery, hint, [this] {
            if (const auto *row = selected()) inspectOwnerLoss(this, row->ticket);
        });
        installListKeys(filter, rows, {}, ListEntry::FirstIfEmpty);
        filter->installEventFilter(this);
        rows->installEventFilter(this);
        connect(rows->header(), &QHeaderView::sortIndicatorChanged, this, [this] { cancelChoice(); });
        connect(rows, &QTreeWidget::currentItemChanged, this, [this] { cancelChoice(); });
        connect(rows, &QTreeWidget::itemSelectionChanged, this, [this] {
            cancelChoice();
            if (loaded && !selected()) {
                pin = {};
                chooseFirst = false;
            }
            describe();
        });
        connect(filter, &QLineEdit::textChanged, this, [this] {
            if (loaded)
                applyFilter();
        });
        connect(&clock, &QTimer::timeout, this, &Overview::summarize);
        open();
        filter->setFocus();
        read();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (activation.filter(object, event)) return true;
        if (event->type() == QEvent::KeyPress && !activation.composing()) {
            const auto *key = static_cast<QKeyEvent *>(event);
            if (key->key() == Qt::Key_F5 && !key->modifiers() && !layoutCommit(*key)) {
                if (!key->isAutoRepeat()) refresh->click();
                return true;
            }
        }
        return QDialog::eventFilter(object, event);
    }

    void cancelChoice()
    {
        activation.cancel();
        hint->clear();
    }

    TaskRow *selected() const
    {
        auto *row = static_cast<TaskRow *>(rows->currentItem());
        return row && row->isSelected() && !row->isHidden() ? row : nullptr;
    }

    void describe()
    {
        const auto *row = selected();
        const bool lost = row && row->text(Observation) == "Owner unavailable";
        details->setEnabled(!sampling && row && !lost);
        recovery->setVisible(lost);
        recovery->setEnabled(!sampling && lost);
        if (!row) {
            selection->setText(pin.task.isEmpty() ? "Select a task for details." : "Original task not shown. Select a task for details.");
            return;
        }
        pin = row->ticket;
        selection->setText("task:" + pin.task + " · " + row->text(State) + " · " + row->text(Leader) +
                           " · Output " + row->text(Output).toLower() + " · " + row->text(Observation));
    }

    void applyFilter()
    {
        cancelChoice();
        const QSignalBlocker blocker(rows);
        const auto query = filter->text().trimmed();
        const auto address = DestinationAddress::parse(query);
        TaskRow *match = nullptr;
        shown = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<TaskRow *>(rows->topLevelItem(i));
            row->setHidden(!row->matches(query, address));
            if (row->isHidden())
                continue;
            ++shown;
            if ((chooseFirst && !match) || (pin.task == row->ticket.task && pin.target == row->ticket.target))
                match = row;
        }
        if (chooseFirst && address && shown > 1) match = nullptr;
        rows->publishOrder();
        rows->setCurrentItem(match, Task, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        if (match) chooseFirst = false;
        describe();
        summarize();
    }

    void summarize()
    {
        QString text = QString("%1 of %2 tasks").arg(shown).arg(rows->topLevelItemCount());
        if (incomplete)
            text += " · Incomplete observation";
        if (end) {
            const auto seconds = bootAgeSeconds(end);
            text += seconds ? QString(" · Last sampled %1 s ago").arg(*seconds) : " · Sample age unavailable";
            text += QString(" · %1 ms scan span").arg(end - start);
        }
        if (sampling) text.prepend("Refreshing · Previous sample for reading only · ");
        status->setText(text);
    }

    bool populate(const QJsonObject &reply)
    {
        if (instance["boot"].toString().isEmpty() || instance["keeper"].toString().isEmpty() || reply["instance"] != instance ||
            !reply["tasks"].isArray() || !reply["incomplete"].isBool() || reply["revision"].toString().isEmpty())
            return false;
        incomplete = reply["incomplete"].toBool();
        end = 0;
        const auto tasks = reply["tasks"].toArray();
        memory->display(reply["memory"].toObject());
        for (const auto &value : tasks) {
            const auto record = value.toObject(), sample = record["sample"].toObject();
            Ticket ticket{record["space"].toString(), record["tab"].toString(), record["task"].toString(),
                          record["target"].toObject(), record["tabRevision"].toString()};
            bool startOk, endOk;
            const auto first = sample["startMs"].toString().toULongLong(&startOk);
            const auto last = sample["endMs"].toString().toULongLong(&endOk);
            const int hz = sample["ticksPerSecond"].toInt();
            if (ticket.task.isEmpty() || ticket.pane().isEmpty() || ticket.target["instance"] != instance ||
                ticket.target["run"].toString().isEmpty()) return false;
            if (record["unavailable"] == "owner" && incomplete && record["incomplete"].toBool()) {
                rows->addTopLevelItem(new TaskRow(std::move(ticket), record, 0, {}));
                continue;
            }
            if (!startOk || !endOk || last < first || hz <= 0 ||
                !record["incomplete"].isBool() || !record["eof"].isBool() || record["processes"].toInteger(-1) < 0 ||
                (!record["exit"].isNull() && !record["exit"].isDouble()))
                return false;
            if (!end || first < start)
                start = first;
            end = qMax(end, last);
            const auto charge = memory->buildCharge(ticket.target["run"].toString());
            rows->addTopLevelItem(new TaskRow(std::move(ticket), record, hz, charge));
        }
        return true;
    }

    void read()
    {
        cancelChoice();
        sampling = true;
        refresh->setEnabled(false);
        details->setEnabled(false);
        recovery->hide();
        memory->setEnabled(false);
        if (loaded) summarize();
        else status->setText("Sampling local task resources…");
        fetch(this, {"resources", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &reply) {
            // Reading can continue during a slow scan. Keep the last user
            // choice and scroll position, not those at request time.
            cancelChoice();
            const auto place = TreePlace::capture(rows);
            clock.stop();
            const QSignalBlocker block(rows);
            rows->setSortingEnabled(false);
            rows->clear();
            loaded = populate(reply);
            if (!loaded) rows->clear();
            rows->setSortingEnabled(true);
            sampling = false;
            refresh->setEnabled(true);
            memory->setEnabled(true);
            if (!loaded) {
                selection->clear();
                memory->reset();
                status->setText("No verified sample. The keeper changed, is offline or does not support resource reporting.");
                return;
            }
            applyFilter();
            rows->doItemsLayout();
            place.restore(rows);
            if (rows->topLevelItemCount())
                clock.start(1000);
        });
    }

    const QJsonObject instance;
    MemoryStrip *memory = new MemoryStrip(instance);
    QLineEdit *filter = new LocalField;
    QLabel *status = new QLabel;
    FilteredTree *rows = new FilteredTree;
    QLabel *selection = new QLabel;
    QPushButton *refresh = new QPushButton("Refresh");
    QPushButton *details = new QPushButton("Details…");
    QPushButton *recovery = new QPushButton("Recovery details…");
    ListActivation activation{this, rows, details};
    VisibleChoice choice{rows, activation};
    QLabel *hint = choiceHint(rows);
    Ticket pin;
    QTimer clock;
    quint64 start = 0, end = 0;
    int shown = 0;
    bool loaded = false, sampling = false, incomplete = false, chooseFirst = true;
};
} // namespace

void showResourceOverview(QWidget *parent, const QJsonObject &instance)
{
    new Overview(parent, instance);
}
