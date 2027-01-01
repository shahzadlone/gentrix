#include "memory_strip.h"
#include "boot_clock.h"

#include <QComboBox>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QPushButton>
#include <QScreen>
#include <QSet>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <limits>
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

Counter room(Counter used, Counter cap)
{
    if (!used || !cap) return {};
    return *cap > *used ? *cap - *used : 0;
}

struct Minimum {
    Counter value;
    int level = 0;

    void include(Counter n, int i)
    {
        if (n && (!value || *n < *value)) {
            value = n;
            level = i;
        }
    }

    QString format() const { return bytes(value) + " (" + levelName(level) + ")"; }
};

QString margins(const QJsonArray &groups, const QString &key)
{
    Minimum lowest, remaining;
    bool incomplete = false;
    for (int i = 0; i < groups.size(); ++i) {
        const auto group = groups[i].toObject();
        const auto control = group[key];
        if (control == "max") continue;
        const auto cap = count(control.toObject()["bytes"]);
        // A shared parent can have the largest cap and the least room.
        // Its charge already includes this child and potentially others.
        const auto left = room(count(group["currentBytes"]), cap);
        if (key == "max") lowest.include(cap, i);
        remaining.include(left, i);
        if (!left) incomplete = true;
    }
    QString line;
    if (lowest.value) line = "Lowest visible cap " + lowest.format() + " · ";
    if (!remaining.value) {
        if (incomplete) return line + "Room to " + key + ": Unknown";
        return key == "max" ? "No finite cap observed" : "No finite high observed";
    }
    line += "Least observed room to " + key + ": " + remaining.format();
    if (incomplete) line += " · Incomplete " + key + " readings";
    return line;
}

QString usage(const QJsonArray &groups)
{
    return "Used " + bytes(count(groups.first().toObject()["currentBytes"])) + " · " + margins(groups, "max");
}

QString scopeLine(const QJsonObject &data)
{
    const bool keeper = data["target"].isNull();
    if (data["leaderExited"].toBool()) return "Leader exited · No current leader group";
    const auto scope = data["scope"].toObject();
    const auto groups = scope["groups"].toArray();
    if (groups.isEmpty()) return keeper ? "Keeper group unavailable" : "Leader group unavailable · Isolation unverified";
    const auto managed = data["managed"].toObject(), leaf = groups.first().toObject();
    if (!managed.isEmpty()) {
        const bool original = !scope["keeperInLeaf"].toBool(true) && count(managed["device"]) && count(managed["inode"]) &&
                              managed["device"] == leaf["device"] && managed["inode"] == leaf["inode"];
        return (original ? QString("Managed workload · Original group") : QString("Managed workload · Placement changed or unverified")) +
               " · " + usage(groups);
    }
    const QString name = keeper ? "Keeper group" : scope["keeperInLeaf"].toBool() ? "Leader shares the keeper group" : "Leader group · Isolation unverified";
    return name + " · " + usage(groups);
}

QString controls(const QJsonObject &origin, const QJsonArray &groups)
{
    const auto requested = origin["requested"].toObject(), leaf = groups.at(0).toObject();
    return "\nRequested / observed · High " + bytes(count(requested["high"])) + " / " + limit(leaf["high"]) +
           " · Max " + bytes(count(requested["max"])) + " / " + limit(leaf["max"]) +
           " · Swap max " + bytes(count(requested["swap"])) + " / " + limit(leaf["swapMax"]);
}

QString buildLine(const QJsonObject &build)
{
    const auto origin = build["origin"].toObject();
    const auto groups = build["groups"].toArray();
    QString line = "Build " + origin["build"].toString() + " · Run " + origin["run"].toString() + "\n";
    line += groups.isEmpty() ? QString("Group unavailable") : usage(groups);
    return line + controls(origin, groups);
}

QString age(quint64 end)
{
    const auto seconds = bootAgeSeconds(end);
    return seconds ? QString("%1 s ago").arg(*seconds) : QString("Age unknown");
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
    charges.clear();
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
    const auto builds = data["builds"].toArray();
    QSet<QString> seen, units;
    for (const auto &value : builds) {
        const auto build = value.toObject(), origin = build["origin"].toObject();
        const auto run = origin["run"].toString(), id = origin["build"].toString();
        const auto unit = origin["device"].toString() + ':' + origin["inode"].toString();
        const auto leaf = build["groups"].toArray().at(0).toObject();
        if (run.isEmpty() || id.isEmpty() || (!target.isEmpty() && target["run"] != run) ||
            !count(origin["device"]) || !count(origin["inode"]) || seen.contains(id) || units.contains(unit) ||
            (!build["groups"].isNull() && (leaf["device"] != origin["device"] || leaf["inode"] != origin["inode"]))) {
            reset();
            return;
        }
        seen.insert(id);
        units.insert(unit);
        auto &charge = charges[run];
        ++charge.scopes;
        const auto used = count(leaf["currentBytes"]);
        if (!charge.bytes || !used || *used > std::numeric_limits<quint64>::max() - *charge.bytes)
            charge.bytes.reset();
        else
            *charge.bytes += *used;
    }
    sample = data;
    const auto host = data["host"].toObject();
    auto text = hostLine(host) + "\n" + (target.isEmpty() ? pressure(host) : scopeLine(data));
    if (!builds.isEmpty()) {
        text += QString("\nBuild scopes: %1").arg(builds.size());
        if (!target.isEmpty()) text += " · Charged " + bytes(buildCharge(target["run"].toString()).bytes);
        text += " · Not additive with RSS";
    }
    const auto update = [this, text, end] { summary->setText(text + " · " + age(*end)); };
    update();
    connect(&clock, &QTimer::timeout, this, update);
    clock.start(1000);
    details->setEnabled(true);
}

MemoryStrip::BuildCharge MemoryStrip::buildCharge(const QString &run) const
{
    if (!sample["builds"].isArray()) return {0, std::nullopt};
    return charges.value(run);
}

void MemoryStrip::inspect()
{
    breakdown(this, sample, 0, 0);
}

bool MemoryStrip::inspectBuild(QWidget *parent, const QJsonObject &sample, const QJsonObject &origin, const QJsonObject &group)
{
    const auto start = count(sample["startMs"]), end = count(sample["endMs"]);
    if (!start || !end || *start > *end || !sample["target"].isNull() || origin["build"].toString().isEmpty()) return false;
    const auto builds = sample["builds"].toArray();
    for (int i = 0; i < builds.size(); ++i) {
        const auto build = builds[i].toObject();
        if (build["origin"] != origin) continue;
        const auto levels = build["groups"].toArray();
        const auto same = [](const QJsonObject &a, const QJsonObject &b) {
            return count(a["device"]) && count(a["inode"]) && a["device"] == b["device"] && a["inode"] == b["inode"];
        };
        if (!same(origin, levels.at(0).toObject())) return false;
        for (int j = 0; j < levels.size(); ++j) {
            if (!same(group, levels[j].toObject())) continue;
            breakdown(parent, sample, i + 1, j);
            return true;
        }
    }
    return false;
}

void MemoryStrip::breakdown(QWidget *parent, const QJsonObject &sample, int initial, int level)
{
    const auto target = sample["target"].toObject();
    auto *dialog = new QDialog(parent);
    dialog->setObjectName("memoryBreakdown");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Memory · Local · " + QSysInfo::machineHostName());
    dialog->resize(QSize(940, 490).boundedTo(parent->screen()->availableGeometry().size()));
    auto *box = new QVBoxLayout(dialog);
    const auto host = sample["host"].toObject();
    const auto builds = sample["builds"].toArray();
    auto *subject = new QComboBox;
    subject->setObjectName("memorySubject");
    subject->setAccessibleName("Memory group");
    subject->addItem(target.isEmpty() ? "Keeper group" : "Task leader group");
    for (const auto &value : builds) {
        const auto build = value.toObject(), origin = build["origin"].toObject();
        const auto used = count(build["groups"].toArray().at(0).toObject()["currentBytes"]);
        subject->addItem("Build " + origin["build"].toString().left(12) + " · Run " + origin["run"].toString().left(12) +
                         " · Used " + bytes(used));
    }
    box->addWidget(subject);
    subject->setVisible(!builds.isEmpty());
    auto *heading = label({});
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
    connect(rows, &QTreeWidget::itemSelectionChanged, dialog, [rows, facts] {
        auto *row = rows->currentItem();
        if (!row || !row->isSelected()) {
            facts->clear();
            return;
        }
        const auto group = row->data(0, Qt::UserRole).toJsonObject();
        const auto counter = [&](const char *key) { return group[key].toString("Unknown"); };
        const auto used = count(group["currentBytes"]);
        const auto left = [&](const char *key) {
            const auto control = group[key];
            return control == "max" ? QString("No cap") : bytes(room(used, count(control.toObject()["bytes"])));
        };
        facts->setText(row->text(0) + " · Room to high: " + left("high") + " · Room to max: " + left("max") +
                       " · High events: " + counter("highEvents") + " · OOM events: " + counter("oomEvents") +
                       " · OOM kills: " + counter("oomKills"));
    });
    auto *note = label({});
    box->addWidget(note);
    auto show = [snapshot = sample, host, builds, heading, rows, facts, note](int index) {
        const auto selected = index ? builds.at(index - 1).toObject() : snapshot["scope"].toObject();
        const auto groups = selected["groups"].toArray();
        auto text = index ? buildLine(selected) : hostLine(host) + "\n" + pressure(host) + "\n" + scopeLine(snapshot);
        const auto managed = snapshot["managed"].toObject();
        if (!index && !managed.isEmpty()) {
            text += QString("\nSeparate PTY owner at launch · PID %1 · Shared parent limits still apply.").arg(managed["ownerPid"].toInt());
            text += controls(managed, groups);
        }
        if (!groups.isEmpty()) text += "\n" + margins(groups, "high");
        heading->setText(text);
        rows->clear();
        facts->clear();
        for (int i = 0; i < groups.size(); ++i) {
            const auto group = groups[i].toObject();
            auto *row = new QTreeWidgetItem(rows, {levelName(i), bytes(count(group["currentBytes"])), limit(group["high"]),
                limit(group["max"]), bytes(count(group["swapCurrentBytes"])), limit(group["swapMax"]),
                stall(group, "some"), stall(group, "full")});
            row->setData(0, Qt::UserRole, group);
            for (int j = 1; j < rows->columnCount(); ++j) row->setTextAlignment(j, Qt::AlignRight | Qt::AlignVCenter);
        }
        rows->setVisible(!groups.isEmpty());
        facts->setVisible(!groups.isEmpty());
        if (!groups.isEmpty()) rows->setCurrentItem(rows->topLevelItem(0));
        note->setText(index ? "Build usage includes descendants still in this group. Do not add it to process RSS. Shared parent limits still apply."
                            : "High starts reclaim. Each parent can include other work. Group counters are cumulative, not an explanation for an exit.");
    };
    subject->setCurrentIndex(initial);
    connect(subject, &QComboBox::currentIndexChanged, dialog, show);
    show(initial);
    if (level) rows->setCurrentItem(rows->topLevelItem(level));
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
    auto *ticker = new QTimer(dialog);
    connect(ticker, &QTimer::timeout, dialog, update);
    ticker->start(1000);
    footer->addWidget(stamp, 1);
    auto *close = new QPushButton("Close");
    connect(close, &QPushButton::clicked, dialog, &QDialog::accept);
    footer->addWidget(close);
    box->addLayout(footer);
    dialog->open();
}
