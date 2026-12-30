#pragma once

#include "keys.h"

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
    explicit ChangeSearch(QTreeWidget *tree) : rows(tree)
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

    void ready()
    {
        if (!rows->topLevelItemCount()) return;
        connect(query, &QLineEdit::textChanged, this, &ChangeSearch::filter);
        filter();
        show();
    }

private:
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
        if (!first || first == last) return;
        auto *item = rows->currentItem();
        auto *target = !item ? nullptr : forward ? rows->itemBelow(item) : rows->itemAbove(item);
        rows->setCurrentItem(target ? target : forward ? first : last);
        rows->scrollToItem(rows->currentItem());
    }

    void filter()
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
        } else if (!current || current->isHidden() || !current->isSelected()) {
            rows->setCurrentItem(first);
        }
        if (rows->currentItem()) rows->scrollToItem(rows->currentItem());
        count->setText(visible ? QString("%1/%2").arg(visible).arg(total) : QString("No matches"));
        previous->setEnabled(visible > 1);
        next->setEnabled(visible > 1);
    }

    QTreeWidget *rows;
    QLineEdit *query = new QLineEdit;
    QLabel *count = new QLabel;
    QToolButton *previous = new QToolButton, *next = new QToolButton;
    QTreeWidgetItem *first = nullptr, *last = nullptr;
    bool composing = false;
};
