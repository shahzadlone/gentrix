#include "restart_impact.h"
#include "announce.h"
#include "fetch.h"
#include "filtered_tree.h"
#include "keys.h"
#include "search.h"
#include "tree_place.h"

#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include "local_field.h"
#include <QPlainTextEdit>
#include <QPushButton>
#include <QScreen>
#include <QScrollArea>
#include <QShortcut>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QVBoxLayout>

namespace {
enum Column { State, Record, Leader, Output, Owner, Run };

class ImpactRow final : public QTreeWidgetItem {
public:
    ImpactRow(const QJsonObject &entry, bool temporary) : entry(entry)
    {
        const auto target = entry["target"].toObject();
        const auto id = entry[temporary ? "operation" : "task"].toString();
        setData(State, Qt::UserRole, target);
        setText(State, temporary ? QString("temporary") : entry["state"].toString());
        setText(Record, id.left(10));
        setText(Run, target["run"].toString().left(10));
        const auto status = temporary ? entry["status"].toObject() : entry;
        const auto exit = status["exit"].toInteger();
        setText(Leader, status.isEmpty() ? QString("Unknown") : status["exit"].isNull() ? QString("No exit observed") :
                        exit < 0 ? QString("Signal %1").arg(-exit) : QString("Exited (%1)").arg(exit));
        setText(Output, status.isEmpty() ? "Unknown" : status["eof"].toBool() ? "Drained" : "Drain unconfirmed");
        const auto lost = entry["ownerUnavailable"];
        setText(Owner, !lost.isBool() ? "Not reported" : lost.toBool() ? "Unavailable" : "No loss reported");
    }

    bool matches(const QString &query) const
    {
        if (query.isEmpty() || text(State).contains(query, Qt::CaseInsensitive)) return true;
        const auto target = entry["target"].toObject();
        const auto instance = target["instance"].toObject();
        for (const auto key : {"task", "operation", "space", "tab"})
            if (entry[key].toString().contains(query, Qt::CaseInsensitive)) return true;
        for (const auto key : {"pane", "run", "attempt", "occupant"})
            if (target[key].toString().contains(query, Qt::CaseInsensitive)) return true;
        return instance["boot"].toString().contains(query, Qt::CaseInsensitive) ||
               instance["keeper"].toString().contains(query, Qt::CaseInsensitive);
    }

    QString description() const
    {
        const auto target = entry["target"].toObject();
        const auto instance = target["instance"].toObject();
        QString result = "State: " + text(State) + " · Leader: " + text(Leader) + " · Output: " + text(Output) +
                         " · Owner: " + text(Owner);
        if (entry.contains("operation")) {
            result += "\nOperation: " + entry["operation"].toString();
        } else {
            result += "\nTask: " + entry["task"].toString() + " · Space: " + entry["space"].toString() +
                      "\nTab: " + entry["tab"].toString() + " · Tab revision: " + entry["tabRevision"].toString();
        }
        return result + "\nPane: " + target["pane"].toString() + " · Occupant: " + target["occupant"].toString() +
               "\nRun: " + target["run"].toString() + " · Attempt: " + target["attempt"].toString() +
               "\nKeeper: " + instance["keeper"].toString() + " · Boot: " + instance["boot"].toString();
    }

    QVariant data(int column, int role) const override
    {
        if (column == State && role == Qt::AccessibleDescriptionRole && !isHidden()) return description();
        return QTreeWidgetItem::data(column, role);
    }

private:
    const QJsonObject entry;
};

class RestartImpact final : public QDialog {
public:
    RestartImpact(QWidget *parent, const QJsonObject &owner) : QDialog(parent), instance(owner)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("restartImpact");
        setWindowTitle("Restart impact · Local · " + QSysInfo::machineHostName());
        resize(QSize(880, 660).boundedTo(screen()->availableGeometry().size()));
        auto *box = new QVBoxLayout(this);
        auto *scroll = new QScrollArea;
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        auto *body = new QWidget;
        auto *content = new QVBoxLayout(body);
        content->setContentsMargins(0, 0, 0, 0);
        auto *identity = new QLabel("Local keeper: " + instance["keeper"].toString() + " · Boot: " + instance["boot"].toString());
        auto *advice = new QLabel(
            "Closing the desk disconnects its views without stopping keeper jobs.\n"
            "Restarting only gentrix-node disconnects clients. Keeper jobs are independent. Check missing replies in Operations before retrying.\n"
            "Replacing gentrix-keeper can interrupt jobs and loses live terminal history and temporary sessions. Managed descendants may survive.");
        auto *scope = new QLabel(
            "All spaces, including hidden and minimized panes. Layout records need both a confirmed leader exit and drained output to leave this list. "
            "No observed exit does not prove a job is running. Temporary records include drained sessions.\n"
            "Not shutdown clearance, even if empty. Unrelated builds, descendants and in-flight launches may be missing.");
        summary->setObjectName("impactSummary");
        status->setObjectName("impactStatus");
        for (auto *label : {identity, advice, summary, scope, status}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            content->addWidget(label);
        }
        auto font = summary->font();
        font.setBold(true);
        summary->setFont(font);
        filter->setObjectName("impactFilter");
        filter->setPlaceholderText("Filter by state or ID: task, operation, space, tab, pane, run…");
        filter->setAccessibleName(filter->placeholderText());
        filter->setClearButtonEnabled(true);
        content->addWidget(filter);
        rows->setObjectName("impactRows");
        rows->setAccessibleName("Layout records at risk and temporary records");
        rows->setHeaderLabels({"State", "Task / operation", "Leader", "Output", "Owner", "Run"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        content->addWidget(rows, 3);
        detail->setObjectName("impactDetail");
        detail->setAccessibleName("Selected record and full private IDs");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        content->addWidget(detail, 2);
        scroll->setWidget(body);
        box->addWidget(scroll, 1);
        auto *footer = new QHBoxLayout;
        refresh->setObjectName("impactRefresh");
        refresh->setAutoDefault(false);
        refresh->setToolTip("Read this keeper again · F5");
        footer->addWidget(refresh);
        footer->addStretch();
        auto *close = new QPushButton("Close");
        close->setObjectName("impactClose");
        close->setAutoDefault(false);
        footer->addWidget(close);
        box->addLayout(footer);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, &RestartImpact::read);
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        new QShortcut(QKeySequence::Find, this, [this] {
            filter->setFocus();
            filter->selectAll();
        });
        installListKeys(filter, rows, {}, ListEntry::FirstIfEmpty);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &RestartImpact::describe);
        connect(filter, &QLineEdit::textChanged, this, [this] {
            if (rows->topLevelItemCount()) applyFilter({}, true);
        });
        open();
        filter->setFocus();
        read();
    }

private:
    ImpactRow *selected() const
    {
        auto *row = static_cast<ImpactRow *>(rows->currentItem());
        return row && row->isSelected() && !row->isHidden() ? row : nullptr;
    }

    void describe()
    {
        if (const auto *row = selected()) detail->setPlainText(row->description());
        else detail->clear();
    }

    void applyFilter(const QVariant &previous, bool chooseFirst)
    {
        const QSignalBlocker block(rows);
        const auto query = filter->text().trimmed();
        ImpactRow *match = nullptr;
        int shown = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = static_cast<ImpactRow *>(rows->topLevelItem(i));
            row->setHidden(!row->matches(query));
            if (row->isHidden()) continue;
            ++shown;
            if (!match && (chooseFirst || row->data(State, Qt::UserRole) == previous)) match = row;
        }
        rows->publishOrder();
        rows->setCurrentItem(match, State, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        if (match) rows->scrollToItem(match);
        describe();
        QString text = counts;
        if (!query.isEmpty()) text += shown ? QString(" · %1 matching").arg(shown) : " · No matches";
        summary->setText(text);
    }

    bool populate(const QJsonObject &reply)
    {
        const auto tasks = reply["tasks"].toArray();
        const auto temporary = reply["temporary"];
        const auto programs = reply["programs"].toInt(-1);
        if (reply["instance"] != instance || reply["revision"].toString().isEmpty() || reply["sequence"].toString().isEmpty() ||
            !reply["tasks"].isArray() || programs < tasks.size() || !(temporary.isNull() || temporary.isArray())) return false;
        int parked = 0;
        const auto add = [this, &parked](const QJsonObject &entry, bool temporary) {
            const auto target = entry["target"].toObject();
            if (target["instance"] != instance || !destinationId(target["pane"].toString()) || !destinationId(target["run"].toString()) ||
                !destinationId(target["attempt"].toString()) || target["occupant"].toString().isEmpty()) return false;
            if (temporary) {
                if (!destinationId(entry["operation"].toString())) return false;
            } else {
                const auto state = entry["state"], lost = entry["ownerUnavailable"];
                if (!destinationId(entry["task"].toString()) || !destinationId(entry["space"].toString()) ||
                    !destinationId(entry["tab"].toString()) || entry["tabRevision"].toString().isEmpty() ||
                    !(state == "open" || state == "parked" || state == "ended" || state == "removed") ||
                    !(lost.isNull() || lost.isBool())) return false;
                if (state == "parked") ++parked;
            }
            if (!temporary || !entry["status"].isNull()) {
                const auto status = temporary ? entry["status"].toObject() : entry;
                if (!status["eof"].isBool() || !(status["exit"].isNull() || status["exit"].isDouble())) return false;
            }
            rows->addTopLevelItem(new ImpactRow(entry, temporary));
            return true;
        };
        for (const auto &task : tasks)
            if (!add(task.toObject(), false)) return false;
        for (const auto &shell : temporary.toArray())
            if (!add(shell.toObject(), true)) return false;
        counts = QString("Layout records at risk: %1 of %2 · Parked: %3 · Temporary records: %4")
                     .arg(tasks.size()).arg(programs).arg(parked)
                     .arg(temporary.isNull() ? QString("unknown") : QString::number(temporary.toArray().size()));
        return true;
    }

    void read()
    {
        refresh->setEnabled(false);
        status->setText(counts.isEmpty() ? "Reading this local keeper…" : "Refreshing · Showing the previous snapshot…");
        fetch(this, {"health", "--impact", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this](const QJsonObject &reply) {
            // Keep edits, selection and the independently scrolled viewport up to reply time.
            const auto place = TreePlace::capture(rows);
            const auto *current = selected();
            const auto previous = current ? current->data(State, Qt::UserRole) : QVariant();
            const QSignalBlocker block(rows);
            rows->clear();
            refresh->setEnabled(true);
            if (!populate(reply)) {
                rows->clear();
                detail->clear();
                summary->clear();
                counts.clear();
                status->setText(reply["refused"] == "stale" ? "Keeper changed. Reopen the desk to check restart impact." :
                                "Restart impact unavailable. Could not verify this keeper’s records.");
                announce(status, status->text());
                return;
            }
            status->setText("Read-only snapshot · Revision " + reply["revision"].toString() + " · Sequence " +
                            reply["sequence"].toString() + " · F5 to refresh");
            applyFilter(previous, first);
            first = false;
            rows->parentWidget()->layout()->activate();
            place.restore(rows);
            announce(summary, summary->text());
        });
    }

    const QJsonObject instance;
    bool first = true;
    QString counts;
    QLabel *summary = new QLabel, *status = new QLabel;
    QLineEdit *filter = new LocalField;
    FilteredTree *rows = new FilteredTree;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh");
};
} // namespace

void showRestartImpact(QWidget *parent, const QJsonObject &instance)
{
    new RestartImpact(parent, instance);
}
