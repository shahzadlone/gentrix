#include "pressure.h"
#include "announce.h"
#include "visible_choice.h"
#include "search.h"
#include "colors.h"
#include "fetch.h"
#include "memory_strip.h"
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

// The peak is historical. Announce the most urgent current signal per
// episode, even when a different scope is already at that level.
enum class Level { Easing, Uncertain, Warning, Critical };

Level level(const QJsonObject &alert)
{
    auto result = Level::Easing;
    for (const auto &item : alert["reasons"].toArray()) {
        const auto phase = item.toObject().value("phase");
        if (phase == "critical") return Level::Critical;
        if (phase == "warning") result = Level::Warning;
        else if (phase != "recovering" && result == Level::Easing) result = Level::Uncertain;
    }
    return result;
}

bool incidentsChanged(const QJsonArray &before, const QJsonArray &after)
{
    if (before == after) return false;
    if (before.size() != after.size()) return true;
    QHash<QString, Level> prior;
    for (const auto &value : before) {
        const auto alert = value.toObject();
        prior.insert(identity(alert), level(alert));
    }
    for (const auto &value : after) {
        const auto alert = value.toObject();
        const auto it = prior.constFind(identity(alert));
        if (it == prior.cend() || it.value() != level(alert)) return true;
    }
    return false;
}

QString scopeName(const QJsonObject &alert)
{
    if (alert["group"].isNull()) return "Host";
    const auto group = alert["group"].toObject();
    if (group["keeper"].toBool()) return "Keeper group " + group["inode"].toString();
    if (!group["builds"].toArray().isEmpty()) {
        const auto first = group["builds"].toArray().first().toObject();
        return (first["inode"] == group["inode"] && first["device"] == group["device"] ?
                QString("Build group ") : QString("Build ancestor ")) + group["inode"].toString();
    }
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
        const bool quiet = feed->report()["alerts"].toArray().isEmpty();
        resize((quiet ? QSize(690, 170) : QSize(820, 420)).boundedTo(screen()->availableGeometry().size()));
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
        rows->setHeaderLabels({"Scope", "Peak", "Signal", "State", "At update", "Runs", "Builds"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        auto *detail = new QVBoxLayout(evidence);
        detail->setContentsMargins(0, 0, 0, 0);
        rows->setMinimumHeight(100);
        detail->addWidget(rows, 1);
        auto *affected = new QHBoxLayout;
        auto *caption = new QLabel("Affected work");
        runs->setObjectName("pressureRuns");
        runs->setAccessibleName(caption->text());
        caption->setBuddy(runs);
        affected->addWidget(caption);
        affected->addWidget(runs, 1);
        inspect->setObjectName("pressureInspect");
        affected->addWidget(inspect);
        review->setObjectName("pressureReviewStop");
        review->setToolTip("Review one open job. No other group member is included.");
        affected->addWidget(review);
        detail->addLayout(affected);
        detail->addWidget(hint);
        review->setVisible(bool(feed->reviewStop));
        auto *note = new QLabel("Shared groups do not identify the cause. Inspect a build separately; its caller is not a stop target for that build.");
        note->setWordWrap(true);
        detail->addWidget(note);
        box->addWidget(evidence, 1);
        auto *builds = new QHBoxLayout;
        policy->setWordWrap(true);
        policy->setObjectName("buildPolicy");
        policy->setTextFormat(Qt::PlainText);
        builds->addWidget(policy, 1);
        change->setObjectName("buildAdmission");
        change->setAutoDefault(false);
        builds->addWidget(change);
        box->addLayout(builds);
        change->setVisible(feed->writable);
        admission.bind(change, [this] { changeGate(); });
        auto *buttons = new QHBoxLayout;
        auto *compare = new QPushButton("Compare all tasks…");
        auto *close = new QPushButton("Close");
        for (auto *button : {inspect, review, compare, close}) button->setAutoDefault(false);
        buttons->addWidget(compare);
        retry->setObjectName("retryPressure");
        retry->setAutoDefault(false);
        buttons->addWidget(retry);
        connect(retry, &QPushButton::clicked, this, [feed] {
            if (!feed->current()) feed->follow(feed->instance());
        });
        buttons->addStretch();
        buttons->addWidget(close);
        box->addLayout(buttons);
        connect(compare, &QPushButton::clicked, this, [this] { showResourceOverview(this, instance()); });
        visible.bind(inspect, hint, [this] { inspectMember(); });
        visible.bind(review, hint, [this] {
            const auto run = runs->currentText();
            if (!this->feed->reviewStop || !this->feed->current() || run.isEmpty() || runs->currentData().isValid()) return;
            auto current = [this, generation = choice, run] {
                return this->feed->current() && choice == generation && runs->currentText() == run;
            };
            if (!this->feed->reviewStop(this, run, current))
                status->setText("Cannot review this run. Check that the workspace is current and writable and the job is in an open tab. No signal sent.");
        });
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(runs, &QComboBox::currentIndexChanged, this, [this] {
            ++choice;
            cancelInspection();
            controls();
        });
        connect(rows, &QTreeWidget::itemSelectionChanged, this, [this] { select(false); });
        connect(feed, &PressureNotice::changed, this, [this] { refresh(false); });
        refresh(true);
        open();
    }

private:
    QJsonObject instance() const { return feed->instance(); }

    void cancelInspection()
    {
        activation.cancel();
        hint->clear();
        delete std::exchange(reading, nullptr);
        status->setText(watchState);
    }

    bool event(QEvent *event) override
    {
        if (reading && (event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate ||
                        event->type() == QEvent::Hide)) {
            cancelInspection();
            controls();
        }
        return QDialog::event(event);
    }

    void inspectMember()
    {
        if (!feed->current() || runs->currentIndex() < 0 || reading) return;
        const auto owner = instance(), build = runs->currentData().toJsonObject();
        const auto group = rows->currentItem()->data(0, Qt::UserRole + 1).toJsonObject();
        const auto run = runs->currentText();
        const bool task = build.isEmpty();
        if (task && !destinationId(run)) return;
        // Resolve the warning's run without sampling every task on an
        // already pressured machine. Only the exact target can be inspected.
        QStringList args = task ? QStringList{"address", "--explain", "--stdin"} : QStringList{"memory"};
        args << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
        reading = new QObject(this);
        controls();
        status->setText(task ? "Checking the affected run…" : "Checking the affected build…");
        fetch(reading, args, [this, owner, group, build, run](const QJsonObject &sample) {
            std::exchange(reading, nullptr)->deleteLater();
            controls();
            status->setText(watchState);
            if (QApplication::activeModalWidget() != this || !feed->current()) return;
            if (build.isEmpty()) {
                const auto matches = sample["candidates"].toArray();
                if (sample["instance"] == owner && sample["status"] == "unique" && matches.size() == 1) {
                    const auto record = matches.first().toObject();
                    const auto target = record["target"].toObject();
                    if (target["instance"] == owner && target["run"] == run && destinationId(record["task"].toString())) {
                        showTaskResources(this, {record["space"].toString(), record["tab"].toString(), record["task"].toString(),
                                                 target, record["tabRevision"].toString()});
                        return;
                    }
                }
                status->setText("This run could not be verified on the original desk. No other task was sampled.");
            } else {
                if (sample["instance"] == owner && MemoryStrip::inspectBuild(this, sample, build, group)) return;
                status->setText("This build group could not be verified again. No other build was selected.");
            }
            announce(status, status->text());
        }, task ? "run:" + run.toUtf8() : QByteArray());
    }

    void displayGate()
    {
        const auto gate = feed->report()["builds"].toObject();
        const auto revision = gate["revision"].toString();
        const bool available = feed->current() && !revision.isEmpty() && gate["deferred"].isBool();
        const bool deferred = gate["deferred"].toBool();
        if (revision != pending) {
            pending.clear();
            uncertain = false;
        }
        // A competing defer/allow can restore the same label during a
        // single press. An unrelated warning update leaves the policy alone.
        if (revision != shownRevision) {
            admission.cancel();
            shownRevision = revision;
        }
        change->setEnabled(available && pending.isEmpty());
        change->setText(deferred ? "Allow new builds" : "Defer new builds");
        if (!available) {
            policy->setText("Build controls unavailable. No build policy verified.");
        } else if (!pending.isEmpty()) {
            policy->setText(uncertain ? "Change unconfirmed. Check gentrix build-gate before trying again."
                                      : "Checking build admission on this keeper…");
        } else {
            const QString state = deferred ? "New Gentrix builds deferred" : "New Gentrix builds allowed";
            policy->setText(state + " · All spaces on this keeper. Running jobs and ordinary shell commands are unaffected. Nothing queues.");
        }
    }

    void changeGate()
    {
        if (!feed->current() || !feed->writable || !pending.isEmpty()) return;
        const auto gate = feed->report()["builds"].toObject();
        pending = gate["revision"].toString();
        const bool defer = !gate["deferred"].toBool();
        const auto owner = instance();
        displayGate();
        fetch(this, {"build-gate", defer ? "defer" : "allow", pending, "--instance",
                     owner["boot"].toString(), owner["keeper"].toString()},
              [this, prior = pending, owner, defer](const QJsonObject &reply) {
            // The watch can publish this or a newer change before the
            // receipt arrives. Never let a late reply undo its state.
            if (prior != pending) return;
            uncertain = reply["instance"] != owner || reply["builds"].toObject()["deferred"] != defer;
            displayGate();
        });
    }

    void controls()
    {
        const bool selected = feed->current() && runs->currentIndex() >= 0;
        const bool build = runs->currentData().isValid();
        inspect->setText(build ? "Inspect build…" : "Inspect run…");
        inspect->setEnabled(selected && !reading);
        review->setEnabled(selected && !reading && !build && bool(feed->reviewStop));
    }

    void select(bool returning)
    {
        const auto previous = runs->currentText();
        const auto build = runs->currentData();
        const QSignalBlocker block(runs);
        cancelInspection();
        runs->hidePopup();
        runs->clear();
        auto *row = rows->currentItem();
        if (row && row->isSelected() && feed->current()) {
            const auto group = row->data(0, Qt::UserRole + 1).toJsonObject();
            for (const auto &run : group["runs"].toArray()) runs->addItem(run.toString());
            for (const auto &origin : group["builds"].toArray())
                runs->addItem("Build " + origin.toObject()["build"].toString(), origin.toObject());
        }
        runs->setPlaceholderText(!runs->count() ? "No verified member" : "Choose a run or build");
        const int prior = build.isValid() ? runs->findData(build) : runs->findText(previous);
        runs->setCurrentIndex(returning ? prior : runs->count() == 1 ? 0 : -1);
        runs->setEnabled(runs->count() > 0);
        if (!returning || previous != runs->currentText() || build != runs->currentData()) ++choice;
        controls();
    }

    void refresh(bool initial)
    {
        displayGate();
        const auto &report = feed->report();
        const auto alerts = report["alerts"].toArray();
        retry->setVisible(!feed->current());
        retry->setEnabled(!feed->checking());
        const bool completed = checking && !feed->checking();
        checking = feed->checking();
        if (checking) watchState = "Checking the original keeper…";
        else if (!feed->current()) watchState = alerts.isEmpty() ?
            "Memory watch paused · Memory status unknown. Check the original keeper again." :
            "Memory watch paused · Earlier warnings only. Check the original keeper again.";
        else watchState = alerts.isEmpty() ?
            "No current warnings. Missing coverage or a departed group is not proof of recovery." :
            feed->text() + " · Duration runs from signal onset to the last warning update.";
        const bool speaking = !initial && !checking && QAccessible::isActive() &&
                              QApplication::activeWindow() == this && QApplication::activeModalWidget() == this;
        if (!feed->current() || completed) status->setText(watchState);
        if (completed && speaking) announce(status, watchState);
        // A build policy change must not close a run picker or reset its
        // reading position when the warning set itself did not change.
        if (!initial && verified == feed->current() && previous == alerts) return;
        const bool notify = speaking && !completed && (verified != feed->current() || incidentsChanged(previous, alerts));
        previous = alerts;
        verified = feed->current();
        evidence->setVisible(!alerts.isEmpty());
        const auto sampled = report["sampledMs"].toString().toULongLong();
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
            const auto linked = group["builds"].toArray();
            const bool missing = affected.isEmpty() && linked.isEmpty() && !group["keeper"].toBool();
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
                group.isEmpty() ? QString("All") : missing ? QString("Unknown") : QString::number(affected.size()),
                group.isEmpty() ? QString("All") : missing ? QString("Unknown") : QString::number(linked.size())});
            row->setData(0, Qt::UserRole, id);
            row->setData(0, Qt::UserRole + 1, group);
            if (id == key || (initial && !match)) match = row;
        }
        rows->setCurrentItem(match, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        place.restore(rows);
        select(!initial);
        if (notify) announce(status, feed->current() && alerts.isEmpty() ? watchState : feed->text());
    }

    PressureNotice *feed;
    QWidget *evidence = new QWidget;
    QJsonArray previous;
    bool verified = false, checking = false;
    QPushButton *retry = new QPushButton("Retry watch");
    ButtonActivation activation{this};
    QObject *reading = nullptr;
    QString watchState;
    QLabel *status = new QLabel;
    QTreeWidget *rows = new QTreeWidget;
    VisibleChoice visible{rows, activation};
    QLabel *hint = choiceHint(rows);
    QComboBox *runs = new QComboBox;
    QPushButton *inspect = new QPushButton("Inspect run…");
    QPushButton *review = new QPushButton("Review stop…");
    quint64 choice = 0;
    QLabel *policy = new QLabel;
    QPushButton *change = new QPushButton;
    ButtonActivation admission{this};
    QString shownRevision, pending;
    bool uncertain = false;
};
} // namespace

PressureNotice::PressureNotice(bool writable) : writable(writable)
{
    setObjectName("pressureNotice");
    setFocusPolicy(Qt::TabFocus);
    deskStyle(this, "QToolButton { padding: 3px 6px; border: 1px solid palette(link-visited); border-radius: 4px; }"
                    "QToolButton:hover, QToolButton:focus { border-color: palette(link); }");
    hide();
}

void PressureNotice::inspect(QWidget *parent)
{
    if (canInspect()) new Warnings(parent, this);
}

void PressureNotice::follow(const QJsonObject &instance)
{
    if (subscription || instance.isEmpty() || (!owner.isEmpty() && owner != instance)) return;
    owner = instance;
    subscription = new QObject(this);
    connecting = true;
    if (attempted) emit changed();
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
    connecting = false;
    const auto revision = data["revision"].toString().toULongLong();
    const bool first = !std::exchange(attempted, true);
    const auto prior = snapshot.value("revision").toString().toULongLong();
    const bool speaking = QAccessible::isActive() && QApplication::activeWindow() == window() && !QApplication::activeModalWidget();
    if (instance.isEmpty() || (!owner.isEmpty() && instance != owner) || data["instance"] != instance ||
        !revision || revision < prior || (verified && revision == prior) || !data["alerts"].isArray() || !data["sampledMs"].isString()) {
        const bool paused = verified || first;
        verified = false;
        setText("Memory watch paused");
        setToolTip(sharedPressure() ? "Background and motion remain paused. Open to retry the original keeper." :
                                      "Memory status unknown. Open to retry the original keeper.");
        setAccessibleName(text() + " · " + toolTip());
        setVisible(!owner.isEmpty());
        if (speaking && paused) announce(this, text());
        emit changed();
        return false;
    }
    owner = instance;
    verified = true;
    const auto alerts = data["alerts"].toArray();
    const auto previous = speaking ? snapshot["alerts"].toArray() : QJsonArray();
    const auto previousText = text();
    snapshot = data;
    QStringList lines;
    QSet<QString> shared;
    Level highest = Level::Easing;
    int affected = 0;
    for (const auto &value : alerts) {
        const auto alert = value.toObject();
        const auto group = alert["group"];
        // A group can lose its verified membership during an incident.
        // Keep shedding until this exact episode leaves a valid snapshot.
        if (group.isNull() || group.toObject()["keeper"].toBool() ||
            (!sharedEpisodes.isEmpty() && sharedEpisodes.contains(identity(alert))))
            shared.insert(identity(alert));
        const auto current = level(alert);
        if (current > highest) {
            highest = current;
            affected = 0;
        }
        if (current == highest) ++affected;
        if (lines.size() < 4) {
            for (const auto &item : alert["reasons"].toArray()) {
                const auto reason = item.toObject();
                lines << scopeName(alert) + " · " + reasonName(reason["signal"]) + " · " + phaseName(reason["phase"]);
                if (lines.size() == 4) break;
            }
        }
    }
    const QString state = highest == Level::Critical ? "Memory critical" : highest == Level::Warning ? "Memory pressure" :
                          highest == Level::Uncertain ? "Memory uncertain" : "Memory easing";
    sharedEpisodes = std::move(shared);
    if (sharedPressure()) lines << "Background and motion paused in this workspace";
    const bool deferred = snapshot["builds"].toObject()["deferred"].toBool();
    if (deferred) lines << "New Gentrix builds deferred on this keeper";
    if (alerts.isEmpty()) setText(deferred ? "Builds deferred" : "Memory warnings");
    else setText(state + " · " + QString::number(affected) +
                 (affected == alerts.size() ? QString() : " of " + QString::number(alerts.size())));
    setToolTip(lines.isEmpty() ? QString("No current warnings") : lines.join('\n'));
    setAccessibleName(text() + " · " + toolTip());
    setVisible(!alerts.isEmpty() || deferred);
    // An admission change or a different list of affected runs isn't a
    // fresh incident. A new episode can have the very same badge text.
    if (speaking && !alerts.isEmpty() && (previousText != text() || incidentsChanged(previous, alerts)))
        announce(this, text());
    emit changed();
    return true;
}
