#pragma once

#include "keys.h"
#include "projects.h"

#include <QCheckBox>
#include <QRegularExpression>
#include <QSignalBlocker>
#include <QVBoxLayout>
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
    ReviewFolds &folds() { return saved ? saved->folds : localFolds; }

    explicit ChangeSearch(ChangePosition *position) : saved(position)
    {
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        box->setSpacing(3);
        auto *bar = new QHBoxLayout;
        box->addLayout(bar);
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
        auto *types = new QHBoxLayout;
        types->setSpacing(4);
        box->addLayout(types);
        types->addWidget(new QLabel("Hide:"));
        tests->setObjectName("hideTests");
        generated->setObjectName("hideGenerated");
        tests->setToolTip("By name: test, tests or __tests__ folders, test_ prefix, .test, _test and .spec files. Conflicts stay visible.");
        generated->setToolTip("By name: generated or __generated__ folders, .generated files, .min.js and .min.css. Conflicts stay visible.");
        for (auto *option : {tests, generated}) {
            option->setAccessibleName("Hide " + option->text().toLower());
            option->setAccessibleDescription(option->toolTip());
            types->addWidget(option);
        }
        types->addStretch();
        reset->setObjectName("resetChangeKinds");
        types->addWidget(reset);
        connect(reset, &QToolButton::clicked, this, [this] {
            const QSignalBlocker blockTests(tests), blockGenerated(generated);
            tests->setChecked(false);
            generated->setChecked(false);
            filter(true);
            query->setFocus();
        });
        installListKeys(query, rows, {});
        query->installEventFilter(this);
        rows->installEventFilter(this);
        hide();
    }

    // These filters are hints from the name, not a reason to drop a change
    // from the snapshot. Never obscure a conflict or a move out of a class.
    static void classify(QTreeWidgetItem *item, const QJsonObject &row)
    {
        if (row["status"] == "unmerged") return;
        int kinds = categories(row["path"]);
        if (kinds && row["from"].isObject()) kinds &= categories(row["from"]);
        if (kinds) item->setData(0, Kinds, kinds);
    }

    void ready(QLabel *summary, const QString &checkout, const QString &revision,
               QComboBox *readSide = nullptr, QComboBox *comparePair = nullptr)
    {
        side = readSide;
        pair = comparePair;
        pin = checkout;
        index = revision;
        if (saved) {
            query->setText(saved->filter);
            tests->setChecked(saved->hideTests);
            generated->setChecked(saved->hideGenerated);
        }
        const bool restoring = saved && !saved->selection.isEmpty();
        if (rows->topLevelItemCount()) {
            show();
            connect(query, &QLineEdit::textChanged, this, [this] { filter(true); });
            for (auto *option : {tests, generated})
                connect(option, &QCheckBox::toggled, this, [this] { filter(true); });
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
        if (!first && (saved->filter != query->text() || saved->hideTests != tests->isChecked() ||
                       saved->hideGenerated != generated->isChecked())) saved->selection = {};
        saved->filter = query->text();
        saved->hideTests = tests->isChecked();
        saved->hideGenerated = generated->isChecked();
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
    static constexpr int Kinds = Qt::UserRole + 3, Test = 1, Generated = 2;
    static int categories(const QJsonValue &path)
    {
        static const QRegularExpression test(R"((?:^|/)(?:tests?|__tests__)/|(?:^|/)test_[^/]+$|(?:[._]test|\.spec)\.[^/.]+$)", QRegularExpression::CaseInsensitiveOption);
        static const QRegularExpression generated(R"((?:^|/)(?:generated|__generated__)/|\.generated\.[^/]+$|\.min\.(?:js|css)$)", QRegularExpression::CaseInsensitiveOption);
        const auto name = path.toObject()["display"].toString();
        return (test.match(name).hasMatch() ? Test : 0) | (generated.match(name).hasMatch() ? Generated : 0);
    }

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
        const int excluded = (tests->isChecked() ? Test : 0) | (generated->isChecked() ? Generated : 0);
        int visible = 0, hidden = 0;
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
            if (match && excluded && (item->data(0, Kinds).toInt() & excluded)) {
                ++hidden;
                match = false;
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
        count->setText(visible ? QString("%1/%2").arg(visible).arg(total) : hidden ? "All hidden" : "No matches");
        reset->setEnabled(excluded != 0);
        reset->setText(hidden ? QString("Show %1").arg(hidden) : QString("Reset"));
        reset->setToolTip(QString("Clear both path filters · %1 matching changes hidden · keep search text").arg(hidden));
        reset->setAccessibleName(reset->toolTip());
        previous->setEnabled(visible > 1);
        next->setEnabled(visible > 1);
    }

    ChangePosition *const saved;
    ReviewFolds localFolds{16};
    QComboBox *side = nullptr, *pair = nullptr;
    QString pin, index;
    QLineEdit *query = new QLineEdit;
    QLabel *count = new QLabel;
    QToolButton *previous = new QToolButton, *next = new QToolButton;
    QCheckBox *tests = new QCheckBox("Tests"), *generated = new QCheckBox("Generated");
    QToolButton *reset = new QToolButton;
    QTreeWidgetItem *first = nullptr, *last = nullptr;
    bool composing = false;
};
