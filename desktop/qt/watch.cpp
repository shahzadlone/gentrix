#include "watch.h"
#include "fetch.h"

#include <QAction>
#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>

namespace {
class Watch final : public QDialog {
public:
    Watch(QWidget *desk, const QJsonObject &instance, const QString &cursor)
        : QDialog(desk), instance(instance), cursor(cursor)
    {
        setObjectName("activityWatch");
        setWindowTitle("Watch · Local activity");
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        resize(860, 610);
        auto *box = new QVBoxLayout(this);
        auto *notice = new QLabel("All tabs · From the Activity snapshot. Keeper observations are not durable receipts. "
                                  "Select an event to see its scope and undo limits. No input or size control.");
        notice->setWordWrap(true);
        box->addWidget(notice);
        status->setObjectName("watchStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        rows->setObjectName("watchRows");
        rows->setAccessibleName("Events in keeper sequence order");
        rows->setHeaderLabels({"Sequence", "Event", "Tab", "Operation or review"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 3);
        details->setObjectName("watchDetails");
        details->setAccessibleName("Event explanation");
        details->setPlaceholderText("Select an event. Right-click → Explain also shows its exact record.");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        box->addWidget(details, 2);
        auto *explain = new QAction("Explain", rows);
        explain->setObjectName("explainEvent");
        explain->setEnabled(false);
        rows->addAction(explain);
        rows->setContextMenuPolicy(Qt::ActionsContextMenu);
        connect(rows, &QTreeWidget::currentItemChanged, this, [this, explain](QTreeWidgetItem *item) {
            explain->setEnabled(item);
            lookup->setEnabled(item && !item->data(0, Lookup).toString().isEmpty());
            details->setPlainText(item ? item->data(0, Description).toString() : QString());
        });
        connect(explain, &QAction::triggered, this, [this] {
            if (const auto *item = rows->currentItem()) {
                const auto event = item->data(0, Record).toJsonObject();
                details->setPlainText(item->data(0, Description).toString() + "\n\nEvent record\n" +
                                      QString::fromUtf8(QJsonDocument(event).toJson(QJsonDocument::Indented)));
                details->setFocus();
            }
        });
        auto *buttons = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        auto *copy = new QPushButton("Copy cursor");
        pause->setObjectName("watchPause");
        reset->setObjectName("watchReset");
        copy->setObjectName("watchCopy");
        lookup->setObjectName("watchLookup");
        lookup->setEnabled(false);
        for (auto *action : {pause, reset, copy, lookup, close}) {
            action->setAutoDefault(false);
            buttons->addWidget(action);
        }
        buttons->insertStretch(2);
        box->addLayout(buttons);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(copy, &QPushButton::clicked, this, [this] { QApplication::clipboard()->setText(this->cursor); });
        connect(lookup, &QPushButton::clicked, this, [this] {
            if (const auto *item = rows->currentItem())
                QApplication::clipboard()->setText(item->data(0, Lookup).toString());
        });
        connect(pause, &QPushButton::clicked, this, [this] {
            if (subscription) {
                // Destroy the request context before a late child reply can
                // advance the cursor. Resume always starts at the last cut.
                delete subscription;
                subscription = nullptr;
                pause->setText("Resume");
                status->setText("Paused after " + sequence() + " · Resume checks for a gap.");
            } else {
                resume();
            }
        });
        connect(reset, &QPushButton::clicked, this, &Watch::restart);
        reset->hide();
        show();
        resume();
    }

private:
    enum { Description = Qt::UserRole, Record, Lookup };
    QString sequence() const { return cursor.section(':', 1, 1); }
    QStringList pin() const { return {"--instance", instance["boot"].toString(), instance["keeper"].toString()}; }

    void restart()
    {
        reset->setEnabled(false);
        status->setText("Reading a new snapshot. The missing interval cannot be reconstructed.");
        fetch(this, QStringList{"events"} + pin(), [this](const QJsonObject &data) {
            const auto snapshot = data["snapshot"].toObject();
            const auto layout = snapshot["layout"].toObject();
            if (layout["instance"] != instance || !data["resume"].isString()) {
                reset->setEnabled(true);
                return stop(data["refused"].toString());
            }
            cursor = data["resume"].toString();
            baseline = QString("New snapshot at %1 · %2 tabs · %3 programs · Prior interval unavailable. ")
                .arg(sequence()).arg(layout["tabs"].toArray().size()).arg(snapshot["programs"].toArray().size());
            rows->clear();
            details->clear();
            trimmed = false;
            reset->hide();
            reset->setEnabled(true);
            pause->setEnabled(true);
            resume();
        });
    }

    void stop(const QString &reason)
    {
        if (subscription) {
            subscription->deleteLater();
            subscription = nullptr;
        }
        const bool gap = reason == "gap";
        const bool stale = reason == "stale";
        pause->setText("Resume");
        pause->setEnabled(!gap && !stale);
        reset->setVisible(gap);
        status->setText(gap ? "Gap after " + sequence() + ". New snapshot clears this list and starts after the lost interval." :
                        stale ? "Keeper changed. This watch cannot follow a replacement. Reopen Activity." :
                        "Watch interrupted after " + sequence() + ". Resume checks the same cursor. No completion inferred.");
    }

    void resume()
    {
        subscription = new QObject(this);
        pause->setText("Pause");
        status->setText(baseline + "Watching after " + sequence() + "…");
        read();
    }

    void read()
    {
        fetch(subscription, QStringList{"events", "--after", cursor, "--wait-change", "--explain"} + pin(),
              [this](const QJsonObject &data) {
            const auto events = data["events"].toArray();
            const auto explanations = data["explanations"].toArray();
            const auto next = data["resume"].toString();
            if (next.isEmpty() || !data["events"].isArray() || !data["explanations"].isArray() ||
                explanations.size() != events.size())
                return stop(data["refused"].toString());
            // The CLI validated global continuity. Check the projection join
            // before appending any part of the page to this window.
            for (int i = 0; i < events.size(); ++i)
                if (events[i].toObject()["sequence"] != explanations[i].toObject()["sequence"])
                    return stop("gap");
            for (int i = 0; i < events.size(); ++i)
                append(events[i].toObject(), explanations[i].toObject());
            cursor = next;
            status->setText(baseline + "Watching after " + sequence() +
                            (trimmed ? " · Latest 256 shown. Earlier rows left this window." : " · Up to 256 rows."));
            QTimer::singleShot(0, subscription, [this] { read(); });
        }, {}, FetchLifetime::Subscription);
    }

    void append(const QJsonObject &event, const QJsonObject &explanation)
    {
        if (rows->topLevelItemCount() == 256) {
            trimmed = true;
            if (rows->currentItem() == rows->topLevelItem(0))
                rows->setCurrentItem(nullptr);
            delete rows->takeTopLevelItem(0);
        }
        const auto activity = event["activity"].toObject();
        const auto facts = activity.constBegin().value().toObject();
        const auto operation = facts["operation"].toString(facts["review"].toString());
        const auto tab = event["tab"].toString("Desk");
        auto *item = new QTreeWidgetItem;
        item->setText(0, event["sequence"].toString());
        item->setText(1, explanation["title"].toString());
        item->setText(2, tab);
        item->setText(3, operation);
        const auto lookup = explanation["inspect"].toString();
        auto description = item->text(1) + " · Event " + item->text(0) + " · " + (event["tab"].isString() ? "Tab " + tab : tab)
            + "\n" + explanation["scope"].toString() + "\n\n" + explanation["limit"].toString() +
            "\nUndo: " + explanation["undo"].toString();
        if (!lookup.isEmpty())
            description += "\n\nInspect separately: " + lookup;
        item->setData(0, Description, description);
        item->setData(0, Record, event);
        item->setData(0, Lookup, lookup);
        rows->addTopLevelItem(item);
    }

    const QJsonObject instance;
    QString cursor, baseline;
    QObject *subscription = nullptr;
    bool trimmed = false;
    QLabel *status = new QLabel;
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *pause = new QPushButton("Pause"), *reset = new QPushButton("New snapshot"),
                *lookup = new QPushButton("Copy inspect command");
};
} // namespace

void watchActivity(QWidget *desk, const QJsonObject &instance, const QString &cursor)
{
    if (auto *window = desk->findChild<QDialog *>("activityWatch")) {
        window->showNormal();
        window->raise();
        window->activateWindow();
        return;
    }
    new Watch(desk, instance, cursor);
}
