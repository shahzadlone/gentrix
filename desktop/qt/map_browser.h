#pragma once

#include "map_entries.h"

#include <QHeaderView>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QShortcut>
#include <QScrollBar>
#include <QTreeView>
#include <QVBoxLayout>
#include <functional>

class MapBrowser final : public QWidget {
public:
    MapBrowser(const QString &name, const QString &description)
    {
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        auto *bar = new QHBoxLayout;
        query->setObjectName(name + "Find");
        query->setAccessibleName("Find in " + description);
        query->setPlaceholderText("Find name, ID, kind or state · Ctrl+F");
        query->setClearButtonEnabled(true);
        query->installEventFilter(this);
        bar->addWidget(query, 1);
        count->setObjectName(name + "Count");
        bar->addWidget(count);
        box->addLayout(bar);
        rows->setObjectName(name);
        rows->setAccessibleName(description);
        rows->setModel(&model);
        rows->setUniformRowHeights(true);
        rows->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        rows->setEditTriggers(QAbstractItemView::NoEditTriggers);
        rows->setSelectionBehavior(QAbstractItemView::SelectRows);
        rows->header()->setStretchLastSection(false);
        rows->header()->setResizeContentsPrecision(32);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->setIndentation(16);
        rows->installEventFilter(this);
        box->addWidget(rows, 1);
        setFocusProxy(rows);
        new QShortcut(QKeySequence::Find, this, [this] { query->setFocus(); query->selectAll(); });
        connect(query, &QLineEdit::textChanged, this, [this](const QString &text) {
            const auto term = text.trimmed();
            if (term == filter) return;
            filter = term;
            rebuild(nullptr, model.key(rows->currentIndex()));
        });
        connect(rows, &QTreeView::collapsed, this, [this](const QModelIndex &index) {
            if (rebuilding) return;
            if (!filtered()) folds.insert(model.key(index));
            for (auto at = rows->currentIndex().parent(); at.isValid(); at = at.parent()) {
                if (at == index) {
                    rows->setCurrentIndex(index);
                    break;
                }
            }
        });
        connect(rows, &QTreeView::expanded, this, [this](const QModelIndex &index) {
            if (!rebuilding && !filtered()) folds.remove(model.key(index));
        });
        connect(rows->selectionModel(), &QItemSelectionModel::selectionChanged, this, [this] {
            if (!rebuilding && selected) selected(false);
        });
    }

    std::function<void(bool)> selected;
    bool filtered() const { return !filter.isEmpty(); }
    bool empty() const { return !model.count(); }
    QJsonObject entry() const
    {
        const auto current = rows->currentIndex();
        return rows->selectionModel()->isSelected(current) ? current.data(Qt::UserRole).toJsonObject() : QJsonObject{};
    }
    QString state() const { return rows->currentIndex().siblingAtColumn(2).data().toString(); }
    void load(const QJsonObject &data, const QString &id = {}) { rebuild(&data, id); }

    void refresh(const QJsonObject &data)
    {
        // The selection can be many pages from what is being read. Anchor
        // the top entry independently of the selected bookmark and its rank.
        const auto top = rows->indexAt(QPoint(rows->viewport()->width() / 2, 0));
        const auto anchor = model.key(top);
        const int offset = top.isValid() ? -rows->visualRect(top).top() : 0;
        const int horizontal = rows->horizontalScrollBar()->value();
        const auto held = entry();
        rebuild(&data, held["id"].toString(), &held);
        const auto target = model.find(anchor);
        if (!target.isValid()) return;
        for (auto parent = target.parent(); parent.isValid(); parent = parent.parent())
            if (!rows->isExpanded(parent)) return;
        rows->scrollTo(target, QAbstractItemView::PositionAtTop);
        auto *bar = rows->verticalScrollBar();
        const auto rect = rows->visualRect(target);
        bar->setValue(bar->value() + rect.top() + qBound(0, offset, qMax(0, rect.height() - 1)));
        rows->horizontalScrollBar()->setValue(horizontal);
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (event->type() != QEvent::KeyPress) return false;
        const auto *key = static_cast<QKeyEvent *>(event);
        if (key->modifiers() & ~Qt::KeypadModifier) return false;
        if (key->key() == Qt::Key_Escape && !query->text().isEmpty()) {
            query->clear();
            return true;
        }
        if (object != query || (key->key() != Qt::Key_Return && key->key() != Qt::Key_Enter && key->key() != Qt::Key_Down))
            return false;
        auto index = rows->currentIndex();
        if (!index.isValid() || !model.matchesQuery(index)) {
            index = model.index(0, 0);
            while (index.isValid() && !model.matchesQuery(index)) index = rows->indexBelow(index);
        }
        if (index.isValid()) {
            rows->setCurrentIndex(index);
            rows->scrollTo(index);
            rows->setFocus();
        }
        return true;
    }

    void rebuild(const QJsonObject *data, const QString &id, const QJsonObject *held = nullptr)
    {
        rebuilding = true;
        if (data) model.load(*data, filter);
        else model.filter(filter);
        rows->expandAll();
        if (!filtered()) {
            for (const auto &group : std::as_const(folds)) rows->collapse(model.find(group));
        }
        auto current = model.find(id);
        if (held && current.data(Qt::UserRole).toJsonObject() != *held) current = {};
        if (!held && data && id.isEmpty() && !filtered()) current = model.index(0, 0);
        for (auto parent = current.parent(); parent.isValid(); parent = parent.parent()) {
            if (!rows->isExpanded(parent)) {
                current = {};
                break;
            }
        }
        rows->setCurrentIndex(current);
        if (current.isValid()) rows->scrollTo(current);
        count->setText(filtered() ? QString("%1 of %2 matches").arg(model.matchCount()).arg(model.count())
                                  : QString("%1 entries").arg(model.count()));
        rows->setAccessibleDescription(count->text() + ". Left and Right fold and expand groups. Ctrl+F finds entries.");
        rebuilding = false;
        if (selected) selected(data != nullptr);
    }

    MapEntries model;
    QTreeView *rows = new QTreeView;
    QLineEdit *query = new QLineEdit;
    QLabel *count = new QLabel;
    QSet<QString> folds;
    QString filter;
    bool rebuilding = false;
};
