#include "completed.h"
#include "fetch.h"
#include "filtered_tree.h"
#include "search.h"
#include "visible_choice.h"

#include <QCheckBox>
#include <QHeaderView>
#include <QJsonArray>
#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QSet>
#include <QShortcut>
#include <QSignalBlocker>
#include <QVBoxLayout>
#include <algorithm>

namespace {
bool receipt(const QJsonValue &value)
{
    static const QRegularExpression token("\\A[0-9a-f]{64}\\z");
    return token.match(value.toString()).hasMatch();
}

bool counter(const QJsonValue &value)
{
    const auto text = value.toString();
    return QString::number(text.toULongLong()) == text;
}

QString age(qint64 ms)
{
    return ms < 1000 ? QString::number(ms) + " ms" : QString::number(ms / 1000) + " s";
}

struct Turn {
    // The receipt can change without changing the evidence or its reading position.
    QJsonObject key;
    QJsonValue revision, read;
    QString space, tab, state;
    qint64 ageMs;
    bool evicted;
    QTreeWidgetItem *row = nullptr;

    bool error() const { return key["change"] == "error"; }
    QString claim() const { return error() ? "Error" : "Done"; }
    QString mark() const { return read.isNull() ? "Read unknown" : read.toBool() ? "Read" : "Unread"; }
    QString run() const { return key["target"].toObject()["run"].toString(); }

    void display()
    {
        auto request = key;
        request.insert("revision", revision);
        row->setData(0, Qt::UserRole, request);
        row->setText(0, claim() + " · " + mark());
        row->setData(0, Qt::AccessibleTextRole, row->text(0) + " · Turn " + key["turn"].toString() +
            " · " + age(ageMs) + " ago at scan · " + state + " · task:" + key["task"].toString() + " · Run: " + run());
    }

    QString preview() const
    {
        auto text = "Reported: " + claim() + " · Turn " + key["turn"].toString() + " · Sequence " + key["sequence"].toString() +
            " · " + age(ageMs) + " ago at scan · " + mark() + "\ntask:" + key["task"].toString() + "\nRun: " + run() +
            "\nPlacement at scan: " + state + " · Space: " + space + "\nTab: " + tab + " · Pane: " + key["target"].toObject()["pane"].toString();
        if (evicted) text += "\nOlder changes evicted. The start of this turn may be missing.";
        return text;
    }

    // Never combine a new timeline with a previous result, even within the same run.
    QString timeline(const QJsonObject &reply) const
    {
        const auto steps = reply["steps"].toArray();
        if (steps.isEmpty() || !reply["evicted"].isBool()) return {};
        const auto start = key["turn"].toString().toULongLong();
        auto expected = key["sequence"].toString().toULongLong();
        QString text;
        for (const auto &value : steps) {
            const auto step = value.toObject();
            const auto change = step["change"].toString(), kind = step["kind"].toString();
            const auto progress = step["progress"].toInt(-1);
            const auto ms = step["ageMs"].toInteger(-1);
            if (step["turn"] != key["turn"] || expected < start || step["sequence"] != QString::number(expected) || ms < 0 ||
                (text.isEmpty() ? step["change"] != key["change"] : change != "working" && change != "blocked" && change != "idle") ||
                (expected == start && change == "idle") ||
                (!step["kind"].isNull() && kind != "permission" && kind != "question" && kind != "auth") ||
                (!step["progress"].isNull() && (progress < 0 || progress > 100))) return {};
            text += "\n#" + step["sequence"].toString() + " · " + change + " · " + age(ms) + " ago";
            if (!kind.isEmpty()) text += " · Needs: " + kind;
            if (progress >= 0) text += " · Progress: " + QString::number(progress) + "%";
            --expected;
        }
        if (expected >= start && !reply["evicted"].toBool()) return {};
        return text;
    }
};

bool collect(const QJsonObject &data, QList<Turn> &turns)
{
    const auto runs = data["runs"].toArray();
    const auto scanned = data["scanned"].toInt(-1), eligible = data["eligible"].toInt(-1);
    const auto gaps = data["evicted"].toInt(-1), unavailable = data["unavailable"].toInt(-1);
    if (!counter(data["revision"]) || !data["runs"].isArray() || scanned < runs.size() ||
        eligible < scanned || unavailable < 0 || unavailable > eligible - scanned || gaps < 0 || gaps > scanned || !data["limited"].isBool())
        return false;
    const bool known = !data["unread"].isNull();
    int unread = 0;
    QSet<QString> seen;
    for (const auto &value : runs) {
        const auto run = value.toObject(), target = run["target"].toObject();
        const auto id = target["run"].toString(), task = run["task"].toString();
        const auto space = run["space"].toString(), tab = run["tab"].toString(), state = run["state"].toString();
        const auto items = run["items"].toArray();
        if (target.size() != 5 || target["instance"] != data["instance"] || !destinationId(id) || !destinationId(target["pane"].toString()) ||
            !destinationId(target["attempt"].toString()) || !counter(target["occupant"]) ||
            !destinationId(task) || !destinationId(space) || !destinationId(tab) || seen.contains(id) || items.isEmpty() ||
            !run["evicted"].isBool() || (state != "open" && state != "parked" && state != "ended" && state != "removed")) return false;
        seen.insert(id);
        quint64 previous = 0;
        for (const auto &entry : items) {
            const auto item = entry.toObject();
            const auto sequence = item["sequence"].toString().toULongLong(), turn = item["turn"].toString().toULongLong();
            const auto ms = item["ageMs"].toInteger(-1);
            if (!counter(item["sequence"]) || !counter(item["turn"]) || !turn || turn >= sequence || (previous && sequence >= previous) ||
                (item["change"] != "done" && item["change"] != "error") || ms < 0 ||
                (known ? !item["read"].isBool() || !receipt(item["revision"]) : !item["read"].isNull() || !item["revision"].isNull())) return false;
            previous = turn;
            unread += item["read"] == false;
            turns.append(Turn{{{"task", task}, {"target", target}, {"sequence", item["sequence"]}, {"turn", item["turn"]},
                               {"change", item["change"]}}, item["revision"], item["read"], space, tab, state, ms, run["evicted"].toBool()});
        }
    }
    return !known || unread == data["unread"].toInt(-1);
}

class Completed final : public QDialog {
public:
    Completed(QWidget *parent, const QJsonObject &owner) : QDialog(parent), instance(owner)
    {
        setObjectName("completedTurns");
        setWindowTitle("Completed turns · Local");
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        resize(qBound(340, parent->width() - 32, 780), qBound(400, parent->height() - 32, 610));
        auto *box = new QVBoxLayout(this);
        auto *guide = new QLabel("Any terminal writer can report done or error. These root reports don’t prove identity, success or exit. "
                                 "Preview changes nothing. Enter or Open turn records a read mark only on this device.");
        guide->setWordWrap(true);
        box->addWidget(guide);
        coverage->setObjectName("completedCoverage");
        coverage->setTextFormat(Qt::PlainText);
        coverage->setWordWrap(true);
        box->addWidget(coverage);
        auto *bar = new QHBoxLayout;
        onlyUnread->setObjectName("completedOnlyUnread");
        bar->addWidget(onlyUnread);
        bar->addStretch();
        refresh->setObjectName("completedRefresh");
        refresh->setToolTip("F5 · Check reports and device marks again");
        bar->addWidget(refresh);
        box->addLayout(bar);

        rows->setObjectName("completedList");
        rows->setAccessibleName("Completed turns · Errors first, then newest within each result");
        rows->setAccessibleDescription(guide->text());
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setSelectionMode(QAbstractItemView::SingleSelection);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHeaderLabels({"Report · This device", "Age at scan", "Turn", "Task", "Placement"});
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        detail->setObjectName("completedDetail");
        detail->setAccessibleName("Turn preview or opened report history");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setPlaceholderText("Select a turn to preview it. No program input is sent.");
        box->addWidget(detail, 1);
        status->setObjectName("completedStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        showTurn->setObjectName("completedOpen");
        showTurn->setToolTip("Open only this turn and mark it read on this device");
        unread->setObjectName("completedUnread");
        unread->setToolTip("Remove only this turn’s local read mark");
        auto *close = new QPushButton("Close");
        close->setObjectName("completedClose");
        actions->addWidget(showTurn);
        actions->addWidget(unread);
        actions->addStretch();
        actions->addWidget(close);
        box->addLayout(actions);
        for (auto *button : {showTurn, unread, refresh, close}) {
            button->setAutoDefault(false);
            button->installEventFilter(this);
        }
        rows->installEventFilter(this);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Completed::select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Completed::select);
        connect(onlyUnread, &QCheckBox::toggled, this, [this] {
            const auto place = TreePlace::capture(rows, Identity);
            filter(current(), place);
            select();
            announce(coverage, coverage->text());
        });
        activation.bind(refresh, [this] { load(); });
        choice.bind(showTurn, status, [this] { change(true); });
        activation.bind(unread, [this] {
            if (filteredOpen || choice.review(status)) change(false);
        });
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        open();
        rows->setFocus();
        load();
    }

private:
    static constexpr int Identity = Qt::UserRole + 1;

    bool eventFilter(QObject *object, QEvent *event) override
    {
        return activation.filter(object, event, qobject_cast<QPushButton *>(object));
    }

    void report(const QString &message)
    {
        status->setText(message);
        announce(status, message);
    }

    Turn *current()
    {
        auto *row = rows->currentItem();
        return row && row->isSelected() && !row->isHidden() ? &turns[rows->indexOfTopLevelItem(row)] : nullptr;
    }

    void controls()
    {
        activation.cancel();
        refresh->setEnabled(!busy);
        onlyUnread->setEnabled(!busy && (known || onlyUnread->isChecked()));
        const auto *item = current();
        const bool enabled = !busy && !stale && known;
        showTurn->setEnabled(enabled && item);
        unread->setEnabled(enabled && (filteredOpen || (item && item->read.toBool())));
    }

    void select()
    {
        // Browsing while an open is in flight cancels its display, not its local edit.
        reviewing = filteredOpen = nullptr;
        const auto *item = current();
        detail->setPlainText(item ? item->preview() : QString());
        controls();
        if (!busy && !stale) status->setText(!known && onlyUnread->isChecked() ? "Read marks unavailable. Clear Unread only to preview all turns." :
            !known ? "Local read marks unavailable. Preview only · F5 to check again." :
            turns.isEmpty() ? "No completed turns observed in the available history. Other activity is unknown." :
            onlyUnread->isChecked() && !unreadCount ? "No unread turns in this snapshot." :
            item ? "Preview only · Errors first, newest within each result · F5 to refresh" : "Select a turn to preview it · F5 to refresh");
    }

    void filter(Turn *keep, const TreePlace &place)
    {
        const QSignalBlocker block(rows);
        QTreeWidgetItem *top = nullptr;
        const auto anchor = place.key.toJsonObject();
        for (auto &item : turns) {
            item.row->setHidden(onlyUnread->isChecked() && item.read != false);
            if (!item.row->isHidden() && item.key == anchor) top = item.row;
        }
        rows->publishOrder();
        rows->setCurrentItem(keep && !keep->row->isHidden() ? keep->row : nullptr);
        if (top) place.restore(rows, rows->indexFromItem(top));
        coverage->setText(summary + "\n" + QString::number(turns.size()) + " completed turns · " +
            (known ? QString::number(unreadCount) + " unread on this device" : QString("Read marks unavailable")) +
            (onlyUnread->isChecked() ? " · Unread only" : ""));
    }

    void fail(const QJsonObject &reply, bool edit)
    {
        busy = false;
        stale = true;
        controls();
        const auto reason = reply["refused"].toString();
        QString message = reason == "unsupported" ? "This host does not support completed turns." :
            reason == "storage_blocked" ? "Local read marks unavailable. Check device storage." :
            reason == "stale" ? "The run, turn or read mark changed." :
            edit ? "Local read mark unconfirmed." : "Could not verify completed turns for the original desk.";
        if (!summary.isEmpty()) message += " Previous snapshot only.";
        report(message + " Refresh before trying again.");
    }

    void load()
    {
        if (busy) return;
        if (instance["boot"].toString().isEmpty() || instance["keeper"].toString().isEmpty()) return fail({}, false);
        busy = true;
        controls();
        status->setText(summary.isEmpty() ? "Reading completed turns…" : "Refreshing · Previous snapshot only…");
        fetch(this, QStringList{"completed"} + guard, [this](const QJsonObject &data) {
            QList<Turn> next;
            if (data["instance"] != instance || !collect(data, next)) return fail(data, false);
            std::stable_sort(next.begin(), next.end(), [](const Turn &a, const Turn &b) {
                return a.error() != b.error() ? a.error() : a.ageMs < b.ageMs;
            });
            // Capture at publication. Never promote a replacement at the same index.
            const auto place = TreePlace::capture(rows, Identity);
            const auto *previous = current();
            const auto key = previous ? previous->key : filteredOpen ? filteredOpen->key : QJsonObject{};
            const bool first = summary.isEmpty();
            const QSignalBlocker block(rows);
            rows->clear();
            turns = std::move(next);
            Turn *match = nullptr;
            for (auto &item : turns) {
                item.row = new QTreeWidgetItem(rows, {QString(), age(item.ageMs), item.key["turn"].toString(),
                    item.key["task"].toString().left(10), item.state});
                item.row->setData(0, Identity, item.key);
                item.display();
                if ((first && !match) || item.key == key) match = &item;
            }
            known = data["unread"].isDouble();
            unreadCount = data["unread"].toInt();
            summary = QString("Snapshot · Scanned %1 of %2 runs · Unavailable: %3 · Runs with evicted changes: %4")
                .arg(data["scanned"].toInt()).arg(data["eligible"].toInt()).arg(data["unavailable"].toInt()).arg(data["evicted"].toInt());
            if (data["limited"].toBool()) summary += " · Scan limited";
            busy = stale = false;
            filter(match, place);
            select();
            if (!key.isEmpty() && !current() && known) report("The selected turn is no longer visible. No replacement selected.");
            announce(coverage, coverage->text());
            announceListSelection(rows);
        });
    }

    void change(bool reading)
    {
        auto *item = filteredOpen ? filteredOpen : current();
        if (busy || stale || !known || !item || (!reading && !item->read.toBool())) return;
        busy = true;
        reviewing = item;
        controls();
        status->setText("Checking the exact turn and device mark…");
        const auto input = item->row->data(0, Qt::UserRole).toJsonObject();
        fetch(this, QStringList{"completed", reading ? "open" : "unread", "--stdin"} + guard,
              [this, reading, item](const QJsonObject &reply) {
            const auto history = item->timeline(reply);
            if (reply["instance"] != instance || reply["task"] != item->key["task"] || reply["target"] != item->key["target"] ||
                reply["sequence"] != item->key["sequence"] || reply["turn"] != item->key["turn"] || reply["change"] != item->key["change"] ||
                reply["read"] != QJsonValue(reading) || !receipt(reply["revision"]) || history.isEmpty() ||
                (item->read != reply["read"] && item->revision == reply["revision"])) return fail(reply, true);
            const auto place = TreePlace::capture(rows, Identity);
            const bool show = reviewing == item;
            auto *keep = show ? item : current();
            if (item->read != reply["read"]) unreadCount += reading ? -1 : 1;
            item->read = reply["read"];
            item->revision = reply["revision"];
            item->evicted = reply["evicted"].toBool();
            item->display();
            busy = false;
            filter(keep, place);
            reviewing = filteredOpen = nullptr;
            if (show && reading) {
                // Under Unread only, the opened detail remains the explicit undo target.
                if (item->row->isHidden()) filteredOpen = item;
                detail->setPlainText(item->preview() + "\nThis turn only · Newest first · Age at open" + history);
            } else if (keep == item) {
                detail->setPlainText(item->row->isHidden() ? QString() : item->preview());
            }
            controls();
            report(!reading ? "Marked unread on this device." : !show ? "Original turn marked read. Selection changed." :
                filteredOpen ? "Opened · Read on this device. Hidden by Unread only. Mark unread applies to the opened turn." :
                "Opened · Read on this device. No program input sent.");
        }, QJsonDocument(input).toJson(QJsonDocument::Compact));
    }

    const QJsonObject instance;
    const QStringList guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()};
    QList<Turn> turns;
    Turn *reviewing = nullptr, *filteredOpen = nullptr;
    bool busy = false, stale = false, known = false;
    int unreadCount = 0;
    QString summary;
    QLabel *coverage = new QLabel, *status = new QLabel;
    QCheckBox *onlyUnread = new QCheckBox("Unread only");
    FilteredTree *rows = new FilteredTree;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh · F5");
    QPushButton *showTurn = new QPushButton("Open turn");
    QPushButton *unread = new QPushButton("Mark unread");
    ListActivation activation{this, rows, showTurn};
    VisibleChoice choice{rows, activation};
};
} // namespace

void showCompleted(QWidget *parent, const QJsonObject &instance)
{
    new Completed(parent, instance);
}
