#include "memory_strip.h"

#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QPushButton>
#include <QScreen>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <ctime>
#include <optional>

namespace {
using Counter = std::optional<quint64>;

Counter count(const QJsonValue &value)
{
    bool ok;
    const auto n = value.toString().toULongLong(&ok);
    if (!ok || value != QString::number(n)) return {};
    return n;
}

QString bytes(Counter n)
{
    if (!n) return "Unknown";
    if (*n < 1024) return QString::number(*n) + " B";
    if (*n < 1 << 20) return QString::number(double(*n) / 1024, 'f', 1) + " KiB";
    if (*n < 1 << 30) return QString::number(double(*n) / (1 << 20), 'f', 1) + " MiB";
    return QString::number(double(*n) / (1 << 30), 'f', 2) + " GiB";
}

QString limit(const QJsonValue &control)
{
    return control == "max" ? QString("No cap") : bytes(count(control.toObject()["bytes"]));
}

QString stall(const QJsonObject &level, const char *kind)
{
    const auto points = level["stalls"].toObject()[kind].toObject()["avg10BasisPoints"].toInt(-1);
    if (points < 0 || points > 10000) return "Unknown";
    return QString::number(points / 100., 'f', 2) + "%";
}

QString hostLine(const QJsonObject &host)
{
    const auto swap = count(host["swapTotalBytes"]);
    return "RAM available " + bytes(count(host["availableBytes"])) + " of " + bytes(count(host["totalBytes"])) +
           (swap == 0 ? QString(" · Swap disabled") : " · Swap free " + bytes(count(host["swapFreeBytes"])) + " of " + bytes(swap));
}

QString pressure(const QJsonObject &host)
{
    return "Host stalls (10 s) · Some " + stall(host, "some") + " · Full " + stall(host, "full");
}

QString levelName(int i)
{
    return i ? QString("Parent %1").arg(i) : QString("Leaf");
}

QString scopeLine(const QJsonObject &data)
{
    const bool keeper = data["target"].isNull();
    if (data["leaderExited"].toBool()) return "Leader exited · No current leader group";
    const auto scope = data["scope"].toObject();
    const auto groups = scope["groups"].toArray();
    if (groups.isEmpty()) return keeper ? "Keeper group unavailable" : "Leader group unavailable · Isolation unverified";
    const auto leaf = groups.first().toObject();
    QString line = keeper ? "Keeper group" : scope["keeperInLeaf"].toBool() ? "Leader shares the keeper group" : "Leader group · Isolation unverified";
    line += " · Used " + bytes(count(leaf["currentBytes"]));
    Counter lowest;
    int at = 0;
    for (int i = 0; i < groups.size(); ++i) {
        const auto cap = count(groups[i].toObject()["max"].toObject()["bytes"]);
        if (cap && (!lowest || *cap < *lowest)) {
            lowest = cap;
            at = i;
        }
    }
    if (lowest) line += " · Lowest visible cap " + bytes(lowest) + " (" + levelName(at) + ")";
    else line += " · No finite cap observed";
    return line;
}

QString age(quint64 end)
{
    timespec now{};
    const bool known = clock_gettime(CLOCK_BOOTTIME, &now) == 0;
    const auto ms = quint64(now.tv_sec) * 1000 + now.tv_nsec / 1000000;
    return known && ms >= end ? QString("%1 s ago").arg((ms - end) / 1000) : QString("Age unknown");
}

QLabel *label(const QString &text)
{
    auto *out = new QLabel;
    out->setWordWrap(true);
    out->setTextFormat(Qt::PlainText);
    out->setText(text);
    return out;
}
} // namespace

MemoryStrip::MemoryStrip(const QJsonObject &owner, const QJsonObject &target)
    : owner(owner), target(target), summary(label({})), details(new QPushButton("Memory details…"))
{
    auto *box = new QHBoxLayout(this);
    box->setContentsMargins(0, 0, 0, 0);
    summary->setObjectName("memorySummary");
    details->setObjectName("memoryDetails");
    details->setAutoDefault(false);
    box->addWidget(summary, 1);
    box->addWidget(details);
    connect(details, &QPushButton::clicked, this, &MemoryStrip::inspect);
    reset();
}

void MemoryStrip::reset()
{
    clock.stop();
    clock.disconnect(this);
    sample = {};
    summary->setText("Memory sample unavailable");
    details->setEnabled(false);
}

void MemoryStrip::display(const QJsonObject &data)
{
    reset();
    const auto start = count(data["startMs"]), end = count(data["endMs"]);
    if (!start || !end || *end < *start || owner.isEmpty() || data["instance"] != owner || !data["host"].isObject()) return;
    if (target.isEmpty()) {
        if (!data["target"].isNull() || !data["leaderExited"].isNull()) return;
    } else if (data["target"] != target || !data["leaderExited"].isBool() ||
               (data["leaderExited"].toBool() && !data["scope"].isNull())) return;
    sample = data;
    const auto host = data["host"].toObject();
    const auto text = hostLine(host) + "\n" + (target.isEmpty() ? pressure(host) : scopeLine(data));
    const auto update = [this, text, end] { summary->setText(text + " · " + age(*end)); };
    update();
    connect(&clock, &QTimer::timeout, this, update);
    clock.start(1000);
    details->setEnabled(true);
}

void MemoryStrip::inspect()
{
    auto *dialog = new QDialog(this);
    dialog->setObjectName("memoryBreakdown");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Memory · Local · " + QSysInfo::machineHostName());
    dialog->resize(QSize(940, 490).boundedTo(screen()->availableGeometry().size()));
    auto *box = new QVBoxLayout(dialog);
    const auto host = sample["host"].toObject();
    const auto groups = sample["scope"].toObject()["groups"].toArray();
    auto *heading = label(hostLine(host) + "\n" + pressure(host) + "\n" + scopeLine(sample));
    heading->setObjectName("memoryHeading");
    heading->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
    box->addWidget(heading);
    auto *rows = new QTreeWidget;
    rows->setObjectName("memoryLevels");
    rows->setAccessibleName("Visible cgroup memory controls, leaf first");
    rows->setRootIsDecorated(false);
    rows->setUniformRowHeights(true);
    rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
    rows->setHeaderLabels({"Group", "Used", "High", "Max", "Swap used", "Swap max", "Some (10 s)", "Full (10 s)"});
    rows->header()->setStretchLastSection(false);
    rows->header()->setMinimumSectionSize(78);
    rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    box->addWidget(rows, 1);
    auto *facts = label({});
    facts->setObjectName("memoryFacts");
    facts->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
    box->addWidget(facts);
    for (int i = 0; i < groups.size(); ++i) {
        const auto group = groups[i].toObject();
        auto *row = new QTreeWidgetItem(rows, {levelName(i), bytes(count(group["currentBytes"])), limit(group["high"]),
            limit(group["max"]), bytes(count(group["swapCurrentBytes"])), limit(group["swapMax"]),
            stall(group, "some"), stall(group, "full")});
        for (int j = 1; j < rows->columnCount(); ++j) row->setTextAlignment(j, Qt::AlignRight | Qt::AlignVCenter);
    }
    connect(rows, &QTreeWidget::itemSelectionChanged, dialog, [rows, facts, groups] {
        auto *row = rows->currentItem();
        if (!row || !row->isSelected()) {
            facts->clear();
            return;
        }
        const auto group = groups.at(rows->indexOfTopLevelItem(row)).toObject();
        const auto counter = [&](const char *key) { return group[key].toString("Unknown"); };
        const auto used = count(group["currentBytes"]), cap = count(group["max"].toObject()["bytes"]);
        const auto left = used && cap ? bytes(*cap > *used ? *cap - *used : 0) : QString("Unknown");
        facts->setText(row->text(0) + " · Room to max: " + (group["max"] == "max" ? QString("No cap") : left) +
                       " · High events: " + counter("highEvents") + " · OOM events: " + counter("oomEvents") +
                       " · OOM kills: " + counter("oomKills"));
    });
    if (groups.isEmpty()) {
        rows->hide();
        facts->hide();
    } else {
        rows->setCurrentItem(rows->topLevelItem(0));
        box->addWidget(label("High starts reclaim. Each parent includes other work; compare usage and limits on the same row. "
                             "Isolation is not verified. Group counters are cumulative, not an explanation for an exit."));
    }
    box->addWidget(label("Some: at least one task stalled on memory. Full: all non-idle tasks stalled. Unknown means not measured."));
    auto *footer = new QHBoxLayout;
    const auto who = target.isEmpty() ? QString("Keeper") : "Pane " + target["pane"].toString();
    const auto end = sample["endMs"].toString().toULongLong();
    const auto span = end - sample["startMs"].toString().toULongLong();
    auto *stamp = label({});
    const auto update = [stamp, end, span, who] {
        stamp->setText(who + " · Sampled " + age(end) + QString(" · %1 ms scan").arg(span));
    };
    update();
    connect(&clock, &QTimer::timeout, dialog, update);
    footer->addWidget(stamp, 1);
    auto *close = new QPushButton("Close");
    connect(close, &QPushButton::clicked, dialog, &QDialog::accept);
    footer->addWidget(close);
    box->addLayout(footer);
    dialog->open();
}
