#pragma once

#include "keys.h"
#include "projects.h"

#include <QComboBox>
#include <QScrollBar>

#include <QHBoxLayout>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QToolButton>
#include <QTreeWidget>

// Only completed Git listings can be filtered. Selection stays on real
// items, so reading or comparing never resolves a path from the search text.
class ChangeSearch final : public QWidget {
public:
    QTreeWidget *const rows = new QTreeWidget;
    bool embedded() const { return saved != nullptr; }

    explicit ChangeSearch(ChangePosition *position) : saved(position)
    {
        auto *bar = new QHBoxLayout(this);
        bar->setContentsMargins(0, 0, 0, 0);
        query->setObjectName("changeFilter");
        query->setPlaceholderText("Filter paths or status");
        query->setAccessibleName("Filter changes by path, previous name or status");
        query->setToolTip("Match every word · / from list · F3 next · Shift+F3 previous · Esc clear");
        query->setMaxLength(256);
        query->setClearButtonEnabled(true);
        bar->addWidget(query, 1);
        count->setObjectName("changeMatches");
        bar->addWidget(count);
        previous->setText("Prev");
        previous->setToolTip("Previous matching change (Shift+F3)");
        next->setText("Next");
        next->setToolTip("Next matching change (F3)");
        for (auto *button : {previous, next}) {
            button->setAccessibleName(button->toolTip());
            bar->addWidget(button);
        }
        connect(previous, &QToolButton::clicked, this, [this] { step(false); });
        connect(next, &QToolButton::clicked, this, [this] { step(true); });
        installListKeys(query, rows, {});
        query->installEventFilter(this);
        rows->installEventFilter(this);
        hide();
    }

    void ready(QLabel *summary, const QString &checkout, const QString &revision,
               QComboBox *readSide = nullptr, QComboBox *comparePair = nullptr)
    {
        side = readSide;
        pair = comparePair;
        pin = checkout;
        index = revision;
        if (saved) query->setText(saved->filter);
        const bool restoring = saved && !saved->selection.isEmpty();
        if (rows->topLevelItemCount()) {
            show();
            connect(query, &QLineEdit::textChanged, this, [this] { filter(true); });
            filter(!restoring);
        }
        if (!restoring) return;
        QTreeWidgetItem *match = nullptr, *top = nullptr;
        if (saved->pin == pin && saved->index == index && (side || saved->selection.value("version").isString())) {
            for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                auto *item = rows->topLevelItem(i);
                if (item->isHidden()) continue;
                if (path(item) == saved->top) top = item;
                if (identity(item) == saved->selection) match = item;
            }
        }
        if (!match) {
            if (!first && rows->topLevelItemCount()) return; // The filter already explains an empty result.
            const auto original = summary->text();
            summary->setText(original + (rows->topLevelItemCount() ?
                "\nPrevious selection changed or missing. Select a row to review." : "\nPrevious selection no longer available."));
            connect(rows, &QTreeWidget::itemSelectionChanged, this, [this, original, summary] {
                if (rows->currentItem() && rows->currentItem()->isSelected()) summary->setText(original);
            });
            return;
        }
        rows->setCurrentItem(match);
        if (side && !saved->side.isEmpty()) side->setCurrentIndex(side->findData(saved->side));
        if (pair && !saved->comparison.isEmpty()) pair->setCurrentIndex(pair->findData(saved->comparison));
        if (top) rows->scrollToItem(top, QAbstractItemView::PositionAtTop);
        else rows->scrollToItem(match);
        rows->horizontalScrollBar()->setValue(saved->horizontal);
    }

    void remember()
    {
        // A loading, refused or stale view must not overwrite the last
        // reviewed revision. In particular, never let a second refresh
        // turn a stale observation into a first-row selection.
        if (isHidden()) return;
        if (!first && saved->filter != query->text()) saved->selection = {};
        saved->filter = query->text();
        auto *item = rows->currentItem();
        if (!item || !item->isSelected() || item->isHidden()) return;
        saved->selection = identity(item);
        saved->pin = pin;
        saved->index = index;
        saved->side = side ? side->currentData().toJsonObject() : QJsonObject{};
        saved->comparison = pair ? pair->currentData().toJsonObject() : QJsonObject{};
        saved->top = path(rows->itemAt(1, 1));
        saved->horizontal = rows->horizontalScrollBar()->value();
    }

private:
    QString path(const QTreeWidgetItem *item) const
    {
        if (!item) return {};
        const auto name = item->data(0, Qt::UserRole).toJsonObject().value("path");
        return side ? name.toObject().value("bytes").toString() : name.toString();
    }

    QJsonObject identity(const QTreeWidgetItem *item) const
    {
        auto key = item->data(0, Qt::UserRole).toJsonObject();
        if (!side && !key.value("version").isString())
            key["version"] = item->data(0, Qt::UserRole + 1).toJsonObject().value("version");
        return key;
    }
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (event->type() == QEvent::InputMethod)
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        if (event->type() == QEvent::FocusOut) composing = false;
        if (event->type() != QEvent::KeyPress && event->type() != QEvent::ShortcutOverride) return false;
        const auto &key = *static_cast<QKeyEvent *>(event);
        const bool plain = key.modifiers() == Qt::NoModifier;
        const bool find = (object == rows && plain && key.key() == Qt::Key_Slash) || key.matches(QKeySequence::Find);
        const bool nextKey = key.key() == Qt::Key_F3 && (plain || key.modifiers() == Qt::ShiftModifier);
        const bool enter = object == query && (key.key() == Qt::Key_Return || key.key() == Qt::Key_Enter) &&
                           !(key.modifiers() & ~Qt::KeypadModifier);
        const bool leave = plain && key.key() == Qt::Key_Escape && (object == query || !query->text().isEmpty());
        if ((!find && !nextKey && !enter && !leave) || layoutCommit(key)) return false;
        event->accept();
        if (event->type() == QEvent::ShortcutOverride || composing || key.isAutoRepeat()) return true;
        if (find) {
            query->setFocus();
            query->selectAll();
        } else if (nextKey) {
            step(plain);
        } else if (leave) {
            query->clear();
            rows->setFocus();
        } else if (rows->currentItem()) {
            rows->setFocus();
        }
        return true;
    }

    void step(bool forward)
    {
        if (!first) return;
        auto *item = rows->currentItem();
        auto *target = !item ? nullptr : forward ? rows->itemBelow(item) : rows->itemAbove(item);
        rows->setCurrentItem(target ? target : forward ? first : last);
        rows->scrollToItem(rows->currentItem());
    }

    void filter(bool choose)
    {
        const auto words = query->text().simplified().split(' ', Qt::SkipEmptyParts);
        const int total = rows->topLevelItemCount();
        int visible = 0;
        first = last = nullptr;
        for (int i = 0; i < total; ++i) {
            auto *item = rows->topLevelItem(i);
            bool match = true;
            for (const auto &word : words) {
                bool found = false;
                for (int c = 0; c < rows->columnCount(); ++c) {
                    if (!rows->isColumnHidden(c) && item->text(c).contains(word, Qt::CaseInsensitive)) {
                        found = true;
                        break;
                    }
                }
                if (!found) { match = false; break; }
            }
            item->setHidden(!match);
            if (!match) continue;
            if (!first) first = item;
            last = item;
            ++visible;
        }
        auto *current = rows->currentItem();
        if (!first) {
            rows->clearSelection();
            rows->setCurrentItem(nullptr);
        } else if (choose && (!current || current->isHidden() || !current->isSelected())) {
            rows->setCurrentItem(first);
        }
        if (rows->currentItem()) rows->scrollToItem(rows->currentItem());
        count->setText(visible ? QString("%1/%2").arg(visible).arg(total) : QString("No matches"));
        previous->setEnabled(visible > 1);
        next->setEnabled(visible > 1);
    }

    ChangePosition *const saved;
    QComboBox *side = nullptr, *pair = nullptr;
    QString pin, index;
    QLineEdit *query = new QLineEdit;
    QLabel *count = new QLabel;
    QToolButton *previous = new QToolButton, *next = new QToolButton;
    QTreeWidgetItem *first = nullptr, *last = nullptr;
    bool composing = false;
};
