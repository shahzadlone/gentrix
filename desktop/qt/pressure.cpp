#include "pressure.h"
#include "colors.h"
#include "fetch.h"
#include "resource_overview.h"
#include "tree_place.h"

#include <QComboBox>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QPushButton>
#include <QScreen>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QVBoxLayout>

namespace {
QString reasonName(const QJsonValue &signal)
{
    if (signal == "available") return "Low available RAM";
    if (signal == "swap_free") return "Low free swap";
    if (signal == "high") return "Near reclaim threshold";
    if (signal == "max") return "Near memory cap";
    if (signal == "swap_max") return "Near swap cap";
    if (signal == "some_stall") return "Some tasks stalled";
    if (signal == "full_stall") return "All active tasks stalled";
    return "Unknown signal";
}

QString phaseName(const QJsonValue &phase)
{
    if (phase == "recovering") return "Recovering";
    if (phase == "critical") return "Critical";
    if (phase == "warning") return "Warning";
    return "Evidence missing";
}

QString identity(const QJsonObject &alert)
{
    const auto group = alert["group"].toObject();
    return group["device"].toString() + ':' + group["inode"].toString() + ':' + alert["openedMs"].toString();
}

QString scopeName(const QJsonObject &alert)
{
    if (alert["group"].isNull()) return "Host";
    const auto group = alert["group"].toObject();
    if (group["keeper"].toBool()) return "Keeper group " + group["inode"].toString();
    return (group["runs"].toArray().isEmpty() ? QString("Unverified group ") : QString("Group ")) + group["inode"].toString();
}

class Warnings final : public QDialog {
public:
    Warnings(QWidget *parent, PressureNotice *feed) : QDialog(parent), feed(feed)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("pressureWarnings");
        setWindowTitle("Memory warnings · Local · " + QSysInfo::machineHostName());
        resize(QSize(820, 420).boundedTo(screen()->availableGeometry().size()));
        auto *box = new QVBoxLayout(this);
        status->setObjectName("pressureState");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        rows->setObjectName("pressureRows");
        rows->setAccessibleName("Memory warnings by scope");
        rows->setRootIsDecorated(false);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHeaderLabels({"Scope", "Peak", "Signal", "State", "At update", "Runs"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        auto *affected = new QHBoxLayout;
        auto *caption = new QLabel("Affected run");
        runs->setObjectName("pressureRuns");
        runs->setAccessibleName(caption->text());
        caption->setBuddy(runs);
        affected->addWidget(caption);
        affected->addWidget(runs, 1);
        inspect->setObjectName("pressureInspect");
        affected->addWidget(inspect);
        review->setObjectName("pressureReviewStop");
        review->setVisible(bool(feed->reviewStop));
        review->setToolTip("Review one open job. No other group member is included.");
        affected->addWidget(review);
        box->addLayout(affected);
        auto *note = new QLabel("Runs share the selected group, not necessarily the cause. Parent groups can include unrelated work. "
                                "Inspect before starting another build or reviewing a stop. No job or system policy was changed.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *buttons = new QHBoxLayout;
        auto *compare = new QPushButton("Compare all tasks…");
        auto *close = new QPushButton("Close");
        for (auto *button : {inspect, review, compare, close}) button->setAutoDefault(false);
        buttons->addWidget(compare);
        buttons->addStretch();
        buttons->addWidget(close);
        box->addLayout(buttons);
        connect(compare, &QPushButton::clicked, this, [this] { showResourceOverview(this, instance()); });
        connect(inspect, &QPushButton::clicked, this, [this] {
            if (this->feed->current() && !runs->currentText().isEmpty())
                showResourceOverview(this, instance(), runs->currentText());
        });
        connect(review, &QPushButton::clicked, this, [this] {
            const auto run = runs->currentText();
            if (!this->feed->reviewStop || !this->feed->current() || run.isEmpty()) return;
            auto current = [this, generation = choice, run] {
                return this->feed->current() && choice == generation && runs->currentText() == run;
            };
            if (!this->feed->reviewStop(this, run, current))
                status->setText("Cannot review this run. Check that the workspace is current and writable and the job is in an open tab. No signal sent.");
        });
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(runs, &QComboBox::currentIndexChanged, this, [this] {
            ++choice;
            controls();
        });
        connect(rows, &QTreeWidget::itemSelectionChanged, this, [this] { select(false); });
        connect(feed, &PressureNotice::changed, this, [this] { refresh(false); });
        refresh(true);
        open();
    }

private:
    QJsonObject instance() const { return feed->report()["instance"].toObject(); }

    void controls()
    {
        const bool selected = feed->current() && runs->currentIndex() >= 0;
        inspect->setEnabled(selected);
        review->setEnabled(selected && bool(feed->reviewStop));
    }

    void select(bool returning)
    {
        const auto previous = runs->currentText();
        const QSignalBlocker block(runs);
        inspect->setDown(false);
        review->setDown(false);
        runs->hidePopup();
        runs->clear();
        auto *row = rows->currentItem();
        if (row && row->isSelected() && feed->current()) {
            for (const auto &run : row->data(0, Qt::UserRole + 1).toJsonArray()) runs->addItem(run.toString());
        }
        runs->setPlaceholderText(!runs->count() ? "No associated run selected" : "Choose a run");
        runs->setCurrentIndex(returning ? runs->findText(previous) : runs->count() == 1 ? 0 : -1);
        runs->setEnabled(runs->count() > 0);
        if (!returning || previous != runs->currentText()) ++choice;
        controls();
    }

    void refresh(bool initial)
    {
        const auto &report = feed->report();
        const auto alerts = report["alerts"].toArray();
        const auto sampled = report["sampledMs"].toString().toULongLong();
        status->setText(!feed->current() ? "Watch paused · Earlier warnings only. Refresh the workspace to check the original keeper." :
            alerts.isEmpty() ? "No current warnings. Missing coverage or a departed group is not proof of recovery." :
            "Watching for changes · Duration is time from signal onset to the last update, not a live counter.");
        const auto place = TreePlace::capture(rows);
        const QSignalBlocker block(rows);
        const auto *current = rows->currentItem();
        const auto key = current && current->isSelected() ? current->data(0, Qt::UserRole).toString() : QString();
        rows->clear();
        QTreeWidgetItem *match = nullptr;
        for (const auto &value : alerts) {
            const auto alert = value.toObject();
            const auto group = alert["group"].toObject();
            const auto affected = group["runs"].toArray();
            QStringList signalsText, states, durations;
            for (const auto &item : alert["reasons"].toArray()) {
                const auto reason = item.toObject();
                signalsText << reasonName(reason["signal"]);
                states << phaseName(reason["phase"]);
                const auto since = reason["sinceMs"].toString().toULongLong();
                durations << (sampled >= since && reason["phase"] != "unknown" ?
                              QString::number((sampled - since) / 1000) + " s" : QString("Unknown"));
            }
            const auto id = identity(alert);
            auto *row = new QTreeWidgetItem(rows, {scopeName(alert), alert["critical"].toBool() ? "Critical" : "Warning",
                signalsText.join('\n'), states.join('\n'), durations.join('\n'),
                group.isEmpty() ? QString("All") : affected.isEmpty() && !group["keeper"].toBool() ?
                    QString("Unknown") : QString::number(affected.size())});
            row->setData(0, Qt::UserRole, id);
            row->setData(0, Qt::UserRole + 1, affected);
            if (id == key || (initial && !match)) match = row;
        }
        rows->setCurrentItem(match, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        place.restore(rows);
        select(!initial);
    }

    PressureNotice *feed;
    QLabel *status = new QLabel;
    QTreeWidget *rows = new QTreeWidget;
    QComboBox *runs = new QComboBox;
    QPushButton *inspect = new QPushButton("Inspect run…");
    QPushButton *review = new QPushButton("Review stop…");
    quint64 choice = 0;
};
} // namespace

PressureNotice::PressureNotice()
{
    setObjectName("pressureNotice");
    setFocusPolicy(Qt::TabFocus);
    deskStyle(this, "QToolButton { padding: 3px 6px; border: 1px solid palette(link-visited); border-radius: 4px; }"
                    "QToolButton:hover, QToolButton:focus { border-color: palette(link); }");
    hide();
}

void PressureNotice::inspect(QWidget *parent)
{
    if (!snapshot.isEmpty()) new Warnings(parent, this);
}

void PressureNotice::follow(const QJsonObject &instance)
{
    if (subscription || (!owner.isEmpty() && owner != instance)) return;
    owner = instance;
    subscription = new QObject(this);
    next();
}

void PressureNotice::next()
{
    QStringList args{"pressure", "--alerts"};
    if (verified) args << "--after" << snapshot["revision"].toString();
    args << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
    fetch(subscription, args, [this](const QJsonObject &data) {
        if (receive(owner, data)) {
            QTimer::singleShot(0, subscription, [this] { next(); });
        } else {
            subscription->deleteLater();
            subscription = nullptr;
        }
    }, {}, verified ? FetchLifetime::Subscription : FetchLifetime::Bounded);
}

bool PressureNotice::receive(const QJsonObject &instance, const QJsonObject &data)
{
    const auto revision = data["revision"].toString().toULongLong();
    const auto prior = snapshot["revision"].toString().toULongLong();
    if (instance.isEmpty() || (!owner.isEmpty() && instance != owner) || data["instance"] != instance ||
        !revision || revision < prior || (verified && revision == prior) || !data["alerts"].isArray() || !data["sampledMs"].isString()) {
        verified = false;
        setText("Memory watch paused");
        setToolTip("Refresh the workspace to check the original keeper. No recovery inferred.");
        setAccessibleName(text());
        setVisible(!snapshot.isEmpty());
        emit changed();
        return false;
    }
    owner = instance;
    verified = true;
    snapshot = data;
    const auto alerts = data["alerts"].toArray();
    QStringList lines;
    bool critical = false, warning = false, unknown = false;
    for (const auto &value : alerts) {
        const auto alert = value.toObject();
        for (const auto &item : alert["reasons"].toArray()) {
            const auto reason = item.toObject();
            critical |= reason["phase"] == "critical";
            warning |= reason["phase"] == "warning";
            unknown |= reason["phase"] == "unknown";
            if (lines.size() < 4)
                lines << scopeName(alert) + " · " + reasonName(reason["signal"]) + " · " + phaseName(reason["phase"]);
        }
    }
    const QString state = critical ? "Memory critical" : warning ? "Memory pressure" : unknown ? "Memory uncertain" : "Memory easing";
    setText(alerts.isEmpty() ? QString("Memory warnings") : state + " · " + QString::number(alerts.size()));
    setToolTip(lines.isEmpty() ? QString("No current warnings") : lines.join('\n'));
    setAccessibleName(text() + " · " + toolTip());
    setVisible(!alerts.isEmpty());
    emit changed();
    return true;
}
