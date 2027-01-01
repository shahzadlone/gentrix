#pragma once

#include "filtered_tree.h"
#include "private_watch.h"
#include "visible_choice.h"

#include <QHBoxLayout>
#include <QLabel>
#include <QPushButton>
#include <QTreeWidget>

// The watcher annotates an immutable provider snapshot. It cannot add,
// remove, reorder or select requests, or launch a new provider observation.
class RequestMarks final : public QWidget {
public:
    enum Column { State = 7, Finished, Document };
    static constexpr int RequestRole = Qt::UserRole + 2;

    RequestMarks(QTreeWidget *rows, QLabel *hint, const QStringList &guard, std::function<void(bool)> busy)
        : rows(rows), guard(guard), busy(std::move(busy))
    {
        auto *bar = new QHBoxLayout(this);
        bar->setContentsMargins(0, 0, 0, 0);
        summary->setObjectName("gentsUpdates");
        summary->setTextFormat(Qt::PlainText);
        summary->setWordWrap(true);
        bar->addWidget(summary, 1);
        next->setObjectName("gentsNextUnread");
        read->setObjectName("gentsMarkRead");
        unread->setObjectName("gentsMarkUnread");
        for (auto *button : {next, read, unread}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        next->setToolTip("Select the next unread request among visible matches. Wrap at the end. No message is opened.");
        read->setToolTip("Mark only this update on this device. A later finish will be unread. No question is answered.");
        unread->setToolTip("Remove this local read mark. No message or question changes in Gents.");
        activation.bind(next, [this] {
            if (auto *row = nextUnread()) {
                this->rows->setCurrentItem(row, State, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
                this->rows->scrollTo(this->rows->indexFromItem(row, State));
                focusListSelection(this->rows);
            }
        });
        choice.bind(read, hint, [this] { change(true); });
        choice.bind(unread, hint, [this] { change(false); });
        clear();
    }

    void clear()
    {
        delete watch;
        watch = nullptr;
        marks = {};
        blocked.clear();
        summary->clear();
        select();
        hide();
    }

    void load(const QJsonObject &page)
    {
        show();
        scope = page["scope"].toObject();
        if (!rows->topLevelItemCount()) {
            summary->setText("Updates: 0 in this snapshot");
            return;
        }
        summary->setText("Checking read marks on this device…");
        watch = new PrivateWatch(this, "request-reads", QStringList{"gents", "read-state"} + guard,
            [this](const QJsonObject &data, bool armed) { observe(data, armed); },
            QJsonDocument(page).toJson(QJsonDocument::Compact));
    }

    void select()
    {
        // A local mark update can change Next unread even without a new
        // provider snapshot. Invalidate only gestures on the marks bar.
        activation.cancel();
        const auto *row = selected();
        const auto mark = row ? marks.value(row->text(Document)).toObject() : QJsonObject{};
        const bool enabled = blocked.isEmpty() && !mark.isEmpty();
        read->setEnabled(enabled && !mark["read"].toBool());
        unread->setEnabled(enabled && mark["read"].toBool());
        next->setEnabled(nextUnread() != nullptr);
    }

private:
    QTreeWidgetItem *selected() const
    {
        auto *row = rows->currentItem();
        return rows->isEnabled() && row && row->isSelected() && !row->isHidden() ? row : nullptr;
    }

    QTreeWidgetItem *nextUnread() const
    {
        if (!rows->isEnabled() || marks.isEmpty()) return nullptr;
        const int count = rows->topLevelItemCount();
        auto *current = selected();
        const int start = current ? rows->indexOfTopLevelItem(current) + 1 : 0;
        for (int i = 0; i < count; ++i) {
            auto *row = rows->topLevelItem((start + i) % count);
            if (!row->isHidden() && !marks[row->text(Document)].toObject()["read"].toBool()) return row;
        }
        return nullptr;
    }

    void observe(const QJsonObject &data, bool armed)
    {
        if (!rows->isEnabled()) return; // the writer requests a fresh projection on completion
        const auto incoming = data["marks"].toObject();
        const int count = rows->topLevelItemCount();
        bool known = incoming.size() == count;
        int total = 0;
        for (int i = 0; known && i < count; ++i) {
            const auto mark = incoming[rows->topLevelItem(i)->text(Document)].toObject();
            known = mark["read"].isBool() && !mark["revision"].toString().isEmpty();
            total += !mark["read"].toBool();
        }
        known &= total == data["unread"].toInt(-1);
        marks = known ? incoming : QJsonObject{};
        for (int i = 0; i < count; ++i) {
            auto *row = rows->topLevelItem(i);
            row->setText(State, !known ? "Unknown" : marks[row->text(Document)].toObject()["read"].toBool() ? "Read" : "Unread");
        }
        QString text = !known ? "Updates unknown. Local read marks unavailable." :
            QString("Updates: %1 unread of %2 · This device").arg(total).arg(count);
        if (known && !armed) text += " · Refresh to check other windows";
        if (!blocked.isEmpty()) text += "\n" + blocked;
        summary->setText(text);
        select();
    }

    void change(bool reading)
    {
        const auto *row = selected();
        if (!row) return;
        const auto doc = row->text(Document);
        const auto token = marks[doc].toObject()["revision"].toString();
        const QJsonObject selection{{"scope", scope}, {"request", row->data(0, RequestRole).toJsonObject()}};
        marks = {};
        busy(true);
        summary->setText("Checking this request before saving the local mark…");
        fetch(this, QStringList{"gents", reading ? "mark-read" : "mark-unread", token} + guard,
            [this, doc, reading](const QJsonObject &result) {
                if (result["documentId"] != doc || result["read"] != QJsonValue(reading))
                    blocked = result["refused"] == "stale" ? "Request or mark changed. Refresh before marking again."
                        : "Save unconfirmed. Refresh to check before trying again.";
                busy(false);
                watch->request();
            }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
    }

    QTreeWidget *rows;
    const QStringList guard;
    const std::function<void(bool)> busy;
    PrivateWatch *watch = nullptr;
    QJsonObject scope, marks;
    QString blocked;
    QLabel *summary = new QLabel;
    QPushButton *next = new QPushButton("Next unread");
    QPushButton *read = new QPushButton("Mark read");
    QPushButton *unread = new QPushButton("Mark unread");
    ListActivation activation{rows->window(), rows, next};
    VisibleChoice choice{rows, activation};
};
