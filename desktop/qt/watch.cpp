#include "watch.h"
#include "filtered_tree.h"
#include "announce.h"
#include "fetch.h"
#include "launch_progress.h"
#include "list_activation.h"
#include "method_scope.h"
#include "shelf.h"
#include "tree_place.h"
#include "visible_choice.h"

#include <QKeyEvent>
#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include "local_field.h"
#include <QMenu>
#include <QPointer>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <optional>
#include <utility>

namespace {
// The scope is part of the cursor, not another CLI argument. Only canonical
// identifiers and a decimal sequence may enter a copied shell command.
bool exactCursor(const QString &value, const QJsonObject &instance, const QString &tab)
{
    bool ok = false;
    const auto number = value.section(':', 1, 1).toULongLong(&ok);
    return ok && value == instance["keeper"].toString() + ':' + QString::number(number) +
                           (tab.isEmpty() ? QString() : ':' + tab);
}

class Watch final : public QDialog {
public:
    bool watches(const QJsonObject &owner, const QString &id) const { return owner == instance && id == tab; }

    Watch(QWidget *desk, const QJsonObject &instance, const QString &snapshotCursor, const QString &tab)
        : QDialog(desk), instance(instance), tab(tab), cursor(tab.isEmpty() ? snapshotCursor : snapshotCursor + ':' + tab)
    {
        setObjectName("activityWatch");
        setWindowTitle(tab.isEmpty() ? "Watch · Local activity" : "Watch · Tab " + tab.left(10) + " · Local");
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        resize(860, 610);
        auto *box = new QVBoxLayout(this);
        notice->setObjectName("watchGuide");
        notice->setWordWrap(true);
        box->addWidget(notice);
        status->setObjectName("watchStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *stream = new QHBoxLayout;
        auto *copy = new QPushButton("Copy cursor");
        pause->setObjectName("watchPause");
        reset->setObjectName("watchReset");
        copy->setObjectName("watchCopy");
        follow->setObjectName("watchFollow");
        follow->setToolTip(scopeName() + " · Copy a gentrix observe request for one nonempty page after this sequence. No time limit.");
        command->setObjectName("watchCommand");
        command->setToolTip(scopeName() + " · Copy a continuous gentrix events command after this sequence. "
                            "Does not include the local filter or run the command.");
        command->setAccessibleDescription(command->toolTip());
        for (auto *button : {pause, reset, copy, follow, command}) {
            button->setAutoDefault(false);
            stream->addWidget(button);
        }
        handoff->setObjectName("watchHandoff");
        handoff->setWordWrap(true);
        stream->addStretch();
        box->addLayout(stream);
        box->addWidget(handoff);
        auto *search = new QHBoxLayout;
        query->setObjectName("watchQuery");
        query->setPlaceholderText("Filter loaded events by name, sequence, address, operation or review");
        query->setAccessibleName(query->placeholderText());
        query->setToolTip(scopeName() + " · Use task:, pane:, run:, tab: or space: and an ID prefix, or paste a hold address. "
                          "Only IDs recorded in each event match. Tab means the reporting tab, not the current location.");
        query->setClearButtonEnabled(true);
        query->installEventFilter(this);
        search->addWidget(query, 1);
        counts->setObjectName("watchCount");
        search->addWidget(counts);
        box->addLayout(search);
        rows->setObjectName("watchRows");
        rows->setAccessibleName("Events in keeper sequence order");
        rows->setHeaderLabels({"Sequence", "Event", "Tab", "Operation or review"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        box->addWidget(rows, 3);
        details->setObjectName("watchDetails");
        details->setAccessibleName("Event explanation");
        details->setPlaceholderText(hint);
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        box->addWidget(details, 2);
        auto *holdRow = new QHBoxLayout;
        address->setObjectName("watchHoldAddress");
        address->setReadOnly(true);
        address->setAccessibleName("Original hold address for All parked");
        address->setToolTip("Copy this address into All parked to find this tab and hold only.");
        holdRow->addWidget(address, 1);
        check->setObjectName("watchHoldCheck");
        check->setAutoDefault(false);
        holdRow->addWidget(check);
        box->addLayout(holdRow);
        result->setObjectName("watchHoldResult");
        result->setTextFormat(Qt::PlainText);
        result->setWordWrap(true);
        box->addWidget(result);
        choice.bind(check, notice, [this] { checkHold(); });
        connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, this, &Watch::dismissOffer);
        rows->installEventFilter(this);
        auto describe = [this] {
            activation.cancel();
            notice->setText(scopeName() + (this->tab.isEmpty() ? " · From the Activity snapshot. " :
                " · From the Activity snapshot. A moved pane’s later events stay with its new tab. ") +
                "Keeper observations are not durable receipts. Select an event to see its scope and undo limits. No input or size control.");
            dismissOffer();
            delete std::exchange(checking, nullptr);
            result->clear();
            result->hide();
            const auto *item = selected();
            if (item) details->setPlaceholderText(hint);
            lookup->setEnabled(item && !item->data(0, Lookup).toString().isEmpty());
            receipt->setEnabled(item && !item->data(0, Receipt).toJsonObject().isEmpty());
            details->setPlainText(item ? item->data(0, Description).toString() : QString());
            const auto hold = item ? item->data(0, Hold).toString() : QString();
            address->setText(hold.isEmpty() ? QString() : holdAddress(hold, item->text(2)));
            address->setCursorPosition(0);
            address->setVisible(!hold.isEmpty());
            check->setVisible(!hold.isEmpty());
        };
        describe();
        updateCount();
        connect(query, &QLineEdit::textChanged, this, &Watch::filter);
        connect(rows, &QTreeWidget::currentItemChanged, this, describe);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, describe);
        rows->setContextMenuPolicy(Qt::CustomContextMenu);
        connect(rows, &QTreeWidget::customContextMenuRequested, this, [this](const QPoint &point) {
            auto *item = rows->itemAt(point);
            if (!item) return;
            rows->setCurrentItem(item, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
            auto *menu = new QMenu(rows);
            connect(menu, &QMenu::aboutToHide, menu, &QObject::deleteLater);
            offer = menu;
            // The original item can be evicted while the popup is open.
            // Selection changes revoke the offer even on an A → B → A visit.
            menu->addAction("Explain", this, [this, menu] {
                if (offer != menu) return;
                offer = nullptr;
                showRecord();
            });
            menu->popup(rows->viewport()->mapToGlobal(point));
        });
        auto *buttons = new QHBoxLayout;
        auto *close = new QPushButton("Close");
        lookup->setObjectName("watchLookup");
        lookup->setToolTip("Copy a separate inspection command. Inspect can publish a confirmed result.");
        receipt->setObjectName("watchReceipt");
        receipt->setToolTip("Copy a JSON request for gentrix observe. Read only the original journal entry, without reconciliation.");
        for (auto *action : {receipt, lookup, close}) {
            action->setAutoDefault(false);
            buttons->addWidget(action);
        }
        buttons->insertStretch(2);
        box->addLayout(buttons);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        cut.bind(copy, [this] {
            QApplication::clipboard()->setText(this->cursor);
            copied("Cursor");
        });
        cut.bind(follow, [this] {
            QApplication::clipboard()->setText(QString::fromUtf8(request()));
            copied("Watch request");
        });
        cut.bind(command, [this] {
            QApplication::clipboard()->setText("gentrix " + feed().join(' '));
            copied("Feed command");
        });
        choice.bind(receipt, notice, [this] {
            if (const auto *item = selected()) {
                const auto request = item->data(0, Receipt).toJsonObject();
                QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(request).toJson(QJsonDocument::Compact)));
            }
        });
        choice.bind(lookup, notice, [this] {
            if (const auto *item = selected())
                QApplication::clipboard()->setText(item->data(0, Lookup).toString());
        });
        connect(pause, &QPushButton::clicked, this, [this] {
            if (subscription) {
                cancelFeed();
                pause->setText("Resume");
                status->setText("Paused after " + sequence() + " · Resume checks for a gap.");
            } else {
                resume();
            }
        });
        connect(reset, &QPushButton::clicked, this, &Watch::restart);
        reset->hide();
        query->setFocus();
        show();
        // Reserve the longer label so pausing doesn't move the copy actions.
        pause->setMinimumWidth(pause->sizeHint().width());
        resume();
    }

private:
    enum { Sequence = Qt::UserRole, Description, Record, Lookup, Receipt, Hold, HoldRevision };
    static constexpr auto hint = "Select an event. Press F1 or right-click → Explain for the exact record.";
    QString scopeName() const { return tab.isEmpty() ? QStringLiteral("All tabs") : "Tab " + tab; }

    QByteArray request(bool snapshot = false) const
    {
        const auto scope = tab.isEmpty() ? QJsonObject{{"host", instance}} :
            QJsonObject{{"tab", QJsonObject{{"instance", instance}, {"id", tab}}}};
        QJsonObject read{{"version", 1}, {"capability", "events.subscribe"}, {"scope", scope}};
        if (!snapshot) read.insert("page", QJsonObject{{"after", cursor}, {"waitChange", true}});
        return QJsonDocument(read).toJson(QJsonDocument::Compact);
    }

    QString sequence() const { return cursor.section(':', 1, 1); }
    QStringList pin() const { return {"--instance", instance["boot"].toString(), instance["keeper"].toString()}; }
    QStringList feed() const { return QStringList{"events", "--after", cursor, "--follow", "--explain"} + pin(); }

    void copied(const QString &kind)
    {
        handoff->setText(kind + " copied · " + (tab.isEmpty() ? QStringLiteral("All tabs") : "Tab " + tab.left(10)) +
                         " after " + sequence() + ".");
        announce(handoff, handoff->text());
    }

    // The cursor is independent of row selection and search. A page received
    // during a press must not silently move the start of the copied interval.
    void advance(const QString &next)
    {
        cut.cancel();
        cursor = next;
    }

    void dismissOffer()
    {
        if (offer) {
            offer->close();
            offer = nullptr;
        }
    }

    void updateCount()
    {
        counts->setText(QString("%1 of %2 loaded").arg(shown).arg(rows->topLevelItemCount()));
        query->setAccessibleDescription(counts->text() + (shown ? " · Down to review. " : ". ") + query->toolTip());
    }

    // Read the historical participants, never today's placement or free text
    // from the explanation. A transfer emits a separate row in each tab.
    bool mentions(const QTreeWidgetItem *item, const DestinationAddress &id) const
    {
        const auto event = item->data(0, Record).toJsonObject();
        if (id.matchesId(QLatin1String("tab"), event["tab"].toString())) return true;
        if (id.field.isEmpty() && !item->text(3).compare(id.value, Qt::CaseInsensitive)) return true;
        const auto activity = event["activity"].toObject();
        const auto facts = activity.constBegin().value().toObject();
        if (id.matches(facts)) return true;
        if (activity.contains("opened")) {
            if (id.matches(facts["program"].toObject())) return true;
            const auto split = facts["split"].toArray();
            return !split.isEmpty() && id.matchesId(QLatin1String("pane"), split.first().toString());
        }
        if (activity.contains("moved"))
            return id.matchesId(QLatin1String("space"), facts["source"].toString()) ||
                   id.matchesId(QLatin1String("space"), facts["destination"].toString());
        return id.matchesId(QLatin1String("pane"), facts["pane"].toString()) ||
               id.matchesId(QLatin1String("pane"), facts["stop"].toObject()["pane"].toString());
    }

    bool matches(const QTreeWidgetItem *item) const
    {
        if (term.isEmpty()) return true;
        if (participant) return mentions(item, *participant);
        if (term.startsWith("hold:", Qt::CaseInsensitive)) {
            const auto hold = item->data(0, Hold).toString();
            return !hold.isEmpty() && (QStringView(term).sliced(5).compare(hold, Qt::CaseInsensitive) == 0 ||
                   !term.compare(holdAddress(hold, item->text(2)), Qt::CaseInsensitive));
        }
        for (int i = 0; i < rows->columnCount(); ++i)
            if (item->text(i).contains(term, Qt::CaseInsensitive)) return true;
        return false;
    }

    void filter()
    {
        activation.cancel();
        dismissOffer();
        term = query->text().trimmed();
        participant = DestinationAddress::parse(term);
        const auto place = TreePlace::capture(rows);
        if (auto *item = rows->currentItem(); item && !matches(item))
            rows->setCurrentItem(nullptr, 0, QItemSelectionModel::Clear);
        shown = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *item = rows->topLevelItem(i);
            const bool keep = matches(item);
            item->setHidden(!keep);
            if (keep) ++shown;
        }
        rows->publishOrder();
        updateCount();
        place.restore(rows);
    }

    QTreeWidgetItem *firstMatch() const
    {
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *item = rows->topLevelItem(i);
            if (!item->isHidden()) return item;
        }
        return nullptr;
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (event->type() == QEvent::InputMethod || event->type() == QEvent::FocusOut || event->type() == QEvent::Hide)
            activation.filter(object, event);
        if (event->type() != QEvent::KeyPress && event->type() != QEvent::ShortcutOverride)
            return false;
        const auto &key = *static_cast<QKeyEvent *>(event);
        if (key.modifiers() || layoutCommit(key)) return false;
        if (activation.composing()) {
            // An unhandled Escape from the input method must not reach QDialog.
            if (key.key() != Qt::Key_Escape) return false;
            event->accept();
            return true;
        }
        if (event->type() == QEvent::KeyPress) {
            if (object == query && key.key() == Qt::Key_Down) {
                auto *next = rows->currentItem();
                if (!next || next->isHidden()) next = firstMatch();
                if (next) {
                    rows->setCurrentItem(next, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
                    rows->scrollToItem(next);
                    focusListSelection(rows);
                }
                return true;
            }
            if (object == rows && key.key() == Qt::Key_Up && firstMatch() == rows->currentItem()) {
                query->setFocus();
                return true;
            }
            if (key.key() == Qt::Key_Escape && !query->text().isEmpty()) {
                query->clear();
                query->setFocus();
                return true;
            }
        }
        if (object != rows || key.key() != Qt::Key_F1) return false;
        event->accept();
        if (event->type() == QEvent::KeyPress && !key.isAutoRepeat()) showRecord();
        return true;
    }

    const QTreeWidgetItem *selected() const
    {
        const auto *item = rows->currentItem();
        return item && !item->isHidden() && item->isSelected() ? item : nullptr;
    }

    void showRecord()
    {
        const auto *item = selected();
        if (!item || QApplication::activeModalWidget() || QApplication::activeWindow() != this || !choice.review(notice)) return;
        const auto event = item->data(0, Record).toJsonObject();
        details->setPlainText(item->data(0, Description).toString() + "\n\nEvent record\n" +
                              QString::fromUtf8(QJsonDocument(event).toJson(QJsonDocument::Indented)));
        details->setFocus();
    }

    void checkHold()
    {
        const auto *item = selected();
        if (!item || checking) return;
        const auto hold = item->data(0, Hold).toString();
        const auto tab = item->text(2);
        const auto sequence = item->text(0).toULongLong();
        const auto revision = item->data(0, HoldRevision).toString();
        checking = new QObject(this);
        result->setText("Checking the original hold…");
        result->show();
        // A read independent of Pause and the event stream. Changing selection
        // destroys its request, even for a round trip to the same event.
        fetch(checking, QStringList{"events", "--tab", tab} + pin(), [this, hold, tab, sequence, revision](const QJsonObject &data) {
            std::exchange(checking, nullptr)->deleteLater();
            const auto snapshot = data["snapshot"].toObject();
            const auto cut = snapshot["cursor"].toObject();
            const auto layout = snapshot["layout"].toObject();
            const auto tabs = layout["tabs"].toArray();
            const auto at = cut["sequence"].toString();
            QString message;
            if (data["refused"] == "stale") {
                message = "Keeper changed. The original hold cannot be checked here.";
            } else if (layout["instance"] != instance || cut["keeper"] != instance["keeper"] || cut["tab"] != tab ||
                       at.toULongLong() < sequence || tabs.size() != 1 || tabs.first().toObject()["id"] != tab) {
                message = "Could not verify the original hold. Check again when connected.";
            } else {
                const auto current = tabs.first().toObject();
                message = "At sequence " + at + " · ";
                if (current["end"].isString()) message += "This tab ended. The hold no longer applies.";
                else if (current["hold"].isNull()) message += "This tab was no longer parked.";
                else if (current["hold"].toObject()["operation"] != hold) message += "Different hold. This reminder does not apply.";
                else if (current["revision"] != revision) message += "Same hold, changed tab. Review the new revision in Parked.";
                else message += "Original hold still parked. Review in All parked.";
            }
            result->setText(message);
            announce(result, message);
        });
    }

    void restart()
    {
        reset->setEnabled(false);
        status->setText("Reading a new snapshot. The missing interval cannot be reconstructed.");
        fetch(this, {"observe"}, [this](const QJsonObject &data) {
            const auto snapshot = data["snapshot"].toObject();
            const auto layout = snapshot["layout"].toObject();
            if (layout["instance"] != instance || snapshot["cursor"].toObject()["tab"].toString() != tab ||
                !exactCursor(data["resume"].toString(), instance, tab) ||
                !layout["tabs"].isArray() || !snapshot["programs"].isArray()) {
                reset->setEnabled(true);
                if (data["refused"] == "stale") return stop("stale");
                if (data["refused"] == "retired") return stop("retired");
                // An interrupted reset is not a resumable subscription.
                status->setText("Gap after " + sequence() + ". New snapshot unavailable. Previous events kept. Try New snapshot again.");
                return;
            }
            advance(data["resume"].toString());
            follow->setEnabled(true);
            command->setEnabled(true);
            handoff->clear();
            const auto scope = tab.isEmpty() ? QString::number(layout["tabs"].toArray().size()) + " tabs" : "Tab " + tab.left(10);
            baseline = QString("New snapshot at %1 · %2 · %3 programs · Prior interval unavailable. ")
                .arg(sequence(), scope).arg(snapshot["programs"].toArray().size());
            rows->clear();
            shown = 0;
            updateCount();
            details->clear();
            details->setPlaceholderText(hint);
            trimmed = false;
            reset->hide();
            reset->setEnabled(true);
            pause->setEnabled(true);
            resume();
        }, request(true));
    }

    void cancelFeed()
    {
        // Disarm callbacks before killing the process. Pause never advances
        // over unread lines, even if Resume starts before the old child exits.
        if (auto *previous = std::exchange(subscription, nullptr)) previous->kill();
    }

    void stop(const QString &reason)
    {
        cancelFeed();
        const bool gap = reason == "gap";
        const bool stale = reason == "stale";
        const bool retired = reason == "retired";
        const bool resumable = !gap && !stale && !retired;
        const bool lost = !reset->isHidden();
        pause->setText(retired ? "Stopped" : "Resume");
        pause->setEnabled(resumable);
        follow->setEnabled(resumable);
        command->setEnabled(resumable);
        if (!resumable) handoff->clear();
        reset->setVisible(gap);
        if (retired) {
            const auto prefix = lost ? "Gap after " + sequence() + ". Prior interval unavailable. " : baseline;
            status->setText(prefix + "Tab retired when its last pane moved. This was not End. Watch stopped. "
                                     "Open Activity to choose another tab.");
        } else {
            status->setText(gap ? "Gap after " + sequence() + ". New snapshot clears this list and starts after the lost interval." :
                            stale ? "Keeper changed. This watch cannot follow a replacement. Reopen Activity." :
                            "Watch interrupted after " + sequence() + ". Resume checks the same cursor. No completion inferred.");
        }
        if (isActiveWindow()) announce(status, status->text());
    }

    void resume()
    {
        pause->setText("Pause");
        status->setText(baseline + "Watching after " + sequence() + "…");
        auto *client = new QProcess(qApp);
        subscription = client;
        client->setWorkingDirectory(QDir::homePath());
        client->setStandardInputFile(QProcess::nullDevice());
        client->setStandardErrorFile(QProcess::nullDevice());
        connect(this, &QObject::destroyed, client, &QProcess::kill);
        connect(client, &QProcess::finished, client, &QObject::deleteLater);
        connect(client, &QProcess::errorOccurred, client, [client](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) client->deleteLater();
        });
        connect(client, &QProcess::errorOccurred, this, [this, client](QProcess::ProcessError error) {
            if (subscription == client && error == QProcess::FailedToStart) stop({});
        });
        connect(client, &QProcess::readyReadStandardOutput, this, [this, client] { drain(client); });
        connect(client, &QProcess::finished, this, [this, client] {
            drain(client);
            if (subscription == client) stop({});
        });
        client->start(QCoreApplication::applicationDirPath() + "/gentrix", feed());
    }

    void drain(QProcess *client)
    {
        // One read may contain a fraction of a page or several complete
        // pages. Apply only terminated records; EOF never commits a prefix.
        constexpr int maxLine = 2 * 1024 * 1024;
        while (subscription == client && client->canReadLine()) {
            const auto line = client->readLine(maxLine + 2);
            if (line.size() > maxLine || !line.endsWith('\n')) return stop({});
            receive(QJsonDocument::fromJson(line).object());
        }
        if (subscription == client && client->bytesAvailable() > maxLine) stop({});
    }

    void receive(const QJsonObject &data)
    {
        const auto events = data["events"].toArray();
        const auto explanations = data["explanations"].toArray();
        const auto next = data["resume"].toString();
        if (!exactCursor(next, instance, tab) || events.isEmpty() || events.size() > 64 || !data["snapshot"].isNull() ||
            explanations.size() != events.size())
            return stop(data["refused"].toString());
        // The CLI validated continuity in this scope. Check the projection join
        // before appending any part of the page to this window.
        for (int i = 0; i < events.size(); ++i)
            if (events[i].toObject()["sequence"] != explanations[i].toObject()["sequence"])
                return stop("gap");
        // Filtering changes only the loaded view. Trim the entire feed,
        // including hidden events, and preserve the reader's top sequence.
        const auto place = rows->topLevelItemCount() + events.size() > limit
            ? TreePlace::capture(rows) : TreePlace{};
        bool retired = false;
        for (int i = 0; i < events.size(); ++i) {
            const auto event = events[i].toObject();
            append(event, explanations[i].toObject());
            if (!tab.isEmpty()) {
                // Both sides report this move. Only the source retires.
                const auto transfer = event["activity"].toObject()["transferred"].toObject();
                if (transfer["retired"].toBool() && transfer["source"].toObject()["tab"] == tab) retired = true;
            }
        }
        if (!events.isEmpty() && trimmed) rows->publishOrder();
        updateCount();
        place.restore(rows);
        advance(next);
        if (retired) return stop("retired");
        status->setText(baseline + "Watching after " + sequence() +
                        (trimmed ? " · Latest 256 loaded. Earlier rows left this window." : " · Up to 256 rows."));
    }

    void append(const QJsonObject &event, const QJsonObject &explanation)
    {
        if (rows->topLevelItemCount() == limit) {
            trimmed = true;
            if (!rows->topLevelItem(0)->isHidden()) --shown;
            if (rows->currentItem() == rows->topLevelItem(0)) {
                if (lookup->hasFocus() || receipt->hasFocus() || address->hasFocus() || check->hasFocus()) rows->setFocus();
                const auto sequence = rows->currentItem()->text(0);
                rows->setCurrentItem(nullptr);
                const auto message = "Event " + sequence + " left the latest 256. Select another event.";
                details->setPlaceholderText(message);
                announce(status, message);
            }
            delete rows->takeTopLevelItem(0);
        }
        const auto activity = event["activity"].toObject();
        const auto facts = activity.constBegin().value().toObject();
        const auto operation = facts["operation"].toString(facts["review"].toString());
        const auto tab = event["tab"].toString("Desk");
        auto *item = new QTreeWidgetItem;
        item->setText(0, event["sequence"].toString());
        item->setData(0, Sequence, event["sequence"].toString());
        item->setText(1, explanation["title"].toString());
        item->setText(2, tab);
        item->setText(3, operation);
        const auto lookup = explanation["inspect"].toString();
        auto description = item->text(1) + " · Event " + item->text(0) + " · " + (event["tab"].isString() ? "Tab " + tab : tab)
            + "\n" + explanation["scope"].toString();
        item->setData(0, Qt::AccessibleDescriptionRole, description);
        description += "\n\n" + explanation["limit"].toString() + "\nUndo: " + explanation["undo"].toString();
        if (!lookup.isEmpty())
            description += "\n\nInspect separately: " + lookup;
        item->setData(0, Description, description);
        item->setData(0, Record, event);
        const auto hold = activity.contains("review_due") ? operation : facts["hold"].toObject()["operation"].toString();
        if (!hold.isEmpty()) {
            item->setData(0, Hold, hold);
            item->setData(0, HoldRevision, facts["revision"].toString());
        }
        item->setData(0, Lookup, lookup);
        const auto request = explanation["receipt"].toObject();
        if (exactReceipt(request, instance, facts["operation"].toString()))
            item->setData(0, Receipt, request);
        rows->addTopLevelItem(item);
        if (matches(item)) ++shown;
        else item->setHidden(true);
    }

    static constexpr int limit = 256;
    int shown = 0;
    QString term;
    std::optional<DestinationAddress> participant;
    QLineEdit *query = new LocalField;
    QLabel *counts = new QLabel;
    const QJsonObject instance;
    const QString tab;
    QString cursor, baseline;
    QProcess *subscription = nullptr;
    bool trimmed = false;
    QLabel *status = new QLabel;
    FilteredTree *rows = new FilteredTree;
    QPlainTextEdit *details = new QPlainTextEdit;
    QObject *checking = nullptr;
    QLineEdit *address = new QLineEdit;
    QPushButton *check = new QPushButton("Check hold");
    QLabel *result = new QLabel;
    QPushButton *pause = new QPushButton("Resume"), *reset = new QPushButton("New snapshot"),
                *lookup = new QPushButton("Copy inspect command"), *receipt = new QPushButton("Copy receipt request");
    QPushButton *follow = new QPushButton("Copy watch request");
    QPushButton *command = new QPushButton("Copy feed command");
    QLabel *handoff = new QLabel;
    ButtonActivation cut{this};
    ListActivation activation{this, rows, lookup};
    QLabel *notice = new QLabel;
    VisibleChoice choice{rows, activation};
    QPointer<QMenu> offer;
};
} // namespace

void watchActivity(QWidget *desk, const QJsonObject &instance, const QString &cut, const QString &tab)
{
    if (!canonicalId(instance["boot"].toString()) || !canonicalId(instance["keeper"].toString()) ||
        (!tab.isEmpty() && !canonicalId(tab)) || !exactCursor(cut, instance, {})) return;
    for (auto *window : desk->findChildren<QDialog *>("activityWatch")) {
        // A closed WA_DeleteOnClose peer may still be awaiting deferred deletion.
        auto *watch = dynamic_cast<Watch *>(window);
        if (window->isHidden() || !watch || !watch->watches(instance, tab)) continue;
        window->showNormal();
        window->raise();
        window->activateWindow();
        return;
    }
    new Watch(desk, instance, cut, tab);
}
