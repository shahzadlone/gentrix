#pragma once

#include "announce.h"
#include "list_activation.h"
#include "project_mark.h"
#include "visible_message.h"
#include <QCheckBox>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include "local_field.h"
#include <QPlainTextEdit>
#include <QTableWidget>
#include <QVBoxLayout>

// One card per saved project, not per pane or agent. Keep full membership
// separate from the filtered grid: hiding a card must never unassign it.
class ProjectBoard final : public QDialog {
    struct Card {
        QString title, root, group, terms, original;
        QIcon icon;
        bool outside;
    };
    struct Lane {
        QString name;
        QStringList ids;
    };
public:
    ProjectBoard(QDialog *parent, QTreeWidget *catalog, const QJsonArray &columns, const QString &selected,
                 bool writable, std::function<void(ProjectBoard *, const QJsonObject &)> save)
        : QDialog(parent), before(columns), writable(writable), gestures(this)
    {
        setWindowTitle("Projects · Work board");
        setObjectName("projectBoard");
        setAttribute(Qt::WA_DeleteOnClose);
        resize(930, 600);
        lanes.append(Lane{"Unassigned", {}});
        QHash<QString, QString> assigned;
        for (const auto &value : columns) {
            const auto col = value.toObject();
            Lane lane{col["name"].toString(), {}};
            for (const auto &id : col["projects"].toArray()) {
                lane.ids << id.toString();
                assigned.insert(id.toString(), lane.name);
            }
            lanes.append(std::move(lane));
        }
        for (int i = 0; i < catalog->topLevelItemCount(); ++i) {
            const auto *row = catalog->topLevelItem(i);
            const auto id = row->text(3);
            const auto title = visibleMessage(row->text(0));
            const auto root = visibleMessage(row->text(1));
            if (!assigned.contains(id)) lanes[0].ids << id;
            cards.insert(id, {title, root, row->text(9), title + ' ' + root + ' ' + id + ' ' + row->text(8) + ' ' + row->text(9) +
                              ' ' + row->data(0, Qt::AccessibleDescriptionRole).toString(), assigned.value(id, lanes[0].name),
                              row->icon(0), row->isHidden()});
            roots.append(QJsonObject{{"project", id}, {"root", row->text(1)}});
        }
        auto *box = new QVBoxLayout(this);
        auto *hint = new QLabel(writable ? "Delivery on this device only. Moving a card does not change any terminal, agent, question or issue tracker."
                                        : "Read-only · Delivery on this device, independent of agent activity.");
        hint->setWordWrap(true);
        box->addWidget(hint);
        auto *search = new QHBoxLayout;
        query->setObjectName("boardFilter");
        query->setAccessibleName("Filter work board");
        query->setPlaceholderText("Filter by project, root, group, tags or column");
        query->setClearButtonEnabled(true);
        all->setObjectName("boardAll");
        search->addWidget(query, 1);
        search->addWidget(all);
        box->addLayout(search);
        grid->setObjectName("boardCards");
        grid->setAccessibleName("Delivery columns · saved projects");
        grid->setEditTriggers(QAbstractItemView::NoEditTriggers);
        grid->setSelectionMode(QAbstractItemView::SingleSelection);
        grid->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
        grid->horizontalHeader()->setMinimumSectionSize(194);
        grid->horizontalHeader()->setSectionResizeMode(QHeaderView::Stretch);
        grid->verticalHeader()->hide();
        grid->verticalHeader()->setDefaultSectionSize(57);
        box->addWidget(grid, 3);
        detail->setObjectName("boardIdentity");
        detail->setTextFormat(Qt::PlainText);
        detail->setWordWrap(true);
        detail->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(detail);
        auto *movement = new QHBoxLayout;
        destination->setObjectName("boardDestination");
        destination->setAccessibleName("Move selected card to column");
        movement->addWidget(new QLabel("Move to"));
        movement->addWidget(destination, 1);
        movement->addWidget(move);
        box->addLayout(movement);
        auto *edit = new QHBoxLayout;
        column->setObjectName("boardColumn");
        column->setAccessibleName("Column to edit");
        name->setObjectName("boardName");
        name->setAccessibleName("New column name");
        name->setPlaceholderText("New column name");
        edit->addWidget(new QLabel("Columns"));
        edit->addWidget(column, 1);
        edit->addWidget(left);
        edit->addWidget(right);
        edit->addWidget(remove);
        edit->addWidget(name, 1);
        edit->addWidget(add);
        edit->addWidget(rename);
        box->addLayout(edit);
        review->setObjectName("boardReview");
        review->setAccessibleName("Proposed delivery changes including filtered projects");
        review->setReadOnly(true);
        review->setMinimumHeight(76);
        review->setPlaceholderText("No changes. Add a column or select a card to move it. Only empty columns can be removed.");
        box->addWidget(review, 1);
        auto *bar = new QHBoxLayout;
        status->setObjectName("boardStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        bar->addWidget(status, 1);
        auto *cancel = button("boardCancel", writable ? "Cancel" : "Close");
        bar->addWidget(cancel);
        bar->addWidget(apply);
        box->addLayout(bar);
        if (!writable) {
            for (auto *layout : {movement, edit})
                for (int i = 0; i < layout->count(); ++i) layout->itemAt(i)->widget()->hide();
            apply->hide();
            review->hide();
        }
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(query, &QLineEdit::textChanged, this, [this] { render(current()); });
        connect(all, &QCheckBox::toggled, this, [this] { render(current()); });
        connect(grid, &QTableWidget::itemSelectionChanged, this, [this] { controls(); });
        for (auto *selector : {column, destination}) connect(selector, &QComboBox::currentIndexChanged, this, [this] { controls(); });
        connect(name, &QLineEdit::textChanged, this, [this] { controls(); });
        gestures.bind(move, [this] {
            const auto id = current();
            const int to = destination->currentIndex();
            lanes[grid->currentColumn()].ids.removeOne(id);
            lanes[to].ids.append(id);
            changed(id, to);
        });
        gestures.bind(add, [this] {
            lanes.append(Lane{name->text(), {}});
            name->clear();
            changed(current(), lanes.size() - 1);
        });
        gestures.bind(rename, [this] {
            const int i = column->currentIndex() + 1;
            lanes[i].name = name->text();
            name->clear();
            changed(current(), i);
        });
        gestures.bind(remove, [this] {
            const int i = column->currentIndex() + 1;
            lanes.removeAt(i);
            changed(current(), qMin(i, int(lanes.size()) - 1));
        });
        gestures.bind(left, [this] { shift(-1); });
        gestures.bind(right, [this] { shift(1); });
        gestures.bind(apply, [this, save] {
            pending = true;
            setEnabled(false);
            save(this, {{"roots", roots}, {"columns", proposed}});
        });
        changed(selected, 1);
    }

    void failed(const QString &message, bool retry)
    {
        pending = false;
        setEnabled(true);
        blocked = !retry;
        controls();
        status->setText(message);
        announce(status, message);
    }

    void reject() override { if (!pending) QDialog::reject(); }

private:
    static QPushButton *button(const char *id, const char *label)
    {
        auto *b = new QPushButton(label);
        b->setObjectName(id);
        b->setAutoDefault(false);
        return b;
    }

    QString current() const
    {
        const auto *item = grid->currentItem();
        return item && item->isSelected() ? item->data(Qt::UserRole).toString() : QString{};
    }

    void shift(int step)
    {
        const int i = column->currentIndex() + 1;
        lanes.swapItemsAt(i, i + step);
        changed(current(), i + step);
    }

    void changed(const QString &selected, int target)
    {
        const QSignalBlocker a(column), b(destination);
        column->clear();
        destination->clear();
        proposed = {};
        QStringList changes;
        for (int i = 0; i < lanes.size(); ++i) {
            const auto &lane = lanes.at(i);
            destination->addItem(lane.name);
            if (i) {
                column->addItem(lane.name);
                proposed.append(QJsonObject{{"name", lane.name}, {"projects", QJsonArray::fromStringList(lane.ids)}});
            }
            for (const auto &id : lane.ids) {
                const auto &card = cards.constFind(id).value();
                if (card.original != lane.name)
                    changes << card.original + " → " + lane.name + " · " + card.title + " · " + card.root + " · " + id;
            }
        }
        if (proposed != before) changes.prepend("Columns after save: " + (column->count() ? columnNames().join(" · ") : QStringLiteral("Unassigned only")));
        review->setPlainText(changes.join('\n'));
        column->setCurrentIndex(qMax(0, target - 1));
        destination->setCurrentIndex(qMin(target, int(lanes.size()) - 1));
        render(selected);
    }

    QStringList columnNames() const
    {
        QStringList result;
        for (int i = 1; i < lanes.size(); ++i) result << lanes.at(i).name;
        return result;
    }

    void render(const QString &selected)
    {
        const QSignalBlocker block(grid);
        grid->clear();
        grid->setCurrentCell(-1, -1);
        grid->setColumnCount(lanes.size());
        grid->setRowCount(0);
        const auto words = query->text().simplified().split(' ', Qt::SkipEmptyParts);
        QStringList headers;
        QTableWidgetItem *found = nullptr;
        shown = 0;
        for (int i = 0; i < lanes.size(); ++i) {
            const auto &lane = lanes.at(i);
            int n = 0;
            for (const auto &id : lane.ids) {
                const auto &card = cards.constFind(id).value();
                if (card.outside && !all->isChecked()) continue;
                if (!std::all_of(words.cbegin(), words.cend(), [&](const auto &w) {
                    return card.terms.contains(w, Qt::CaseInsensitive) || lane.name.contains(w, Qt::CaseInsensitive);
                })) continue;
                const auto caption = card.title + "\n" + (card.group.isEmpty() ? id.left(10) : card.group + " · " + id.left(10));
                auto *item = new QTableWidgetItem(card.icon, caption);
                item->setData(Qt::UserRole, id);
                item->setData(Qt::AccessibleDescriptionRole, lane.name + " · " + card.root + " · " + id);
                item->setToolTip("<qt>" + (card.title + " · " + card.root + " · " + id).toHtmlEscaped() + "</qt>");
                if (n == grid->rowCount()) grid->insertRow(n);
                grid->setItem(n++, i, item);
                if (selected == id) found = item;
            }
            shown += n;
            headers << lane.name + QString(" · %1/%2").arg(n).arg(lane.ids.size());
        }
        grid->setHorizontalHeaderLabels(headers);
        if (found) grid->setCurrentItem(found);
        controls();
    }

    void controls()
    {
        gestures.cancel();
        const auto id = current();
        const bool selected = !id.isEmpty();
        if (selected) {
            const auto &card = cards.constFind(id).value();
            detail->setText(lanes.at(grid->currentColumn()).name + " · " + card.title + " · " + id + "\n" + card.root);
        } else detail->setText("Select a visible card to inspect its saved root and project ID.");
        const int i = column->currentIndex() + 1;
        const auto text = name->text();
        const bool valid = !text.isEmpty() && text == text.trimmed() && text.toUtf8().size() <= 48 &&
                           visibleMessage(text) == text && !text.contains('\n') && !text.contains('\t');
        bool unique = valid;
        for (const auto &lane : std::as_const(lanes))
            if (!text.compare(lane.name, Qt::CaseInsensitive)) unique = false;
        move->setEnabled(selected && destination->currentIndex() != grid->currentColumn());
        left->setEnabled(i > 1);
        right->setEnabled(i && i + 1 < lanes.size());
        remove->setEnabled(i && lanes.at(i).ids.isEmpty());
        add->setEnabled(unique && lanes.size() <= 12);
        rename->setEnabled(i && (unique || (valid && !text.compare(lanes.at(i).name, Qt::CaseInsensitive) && text != lanes.at(i).name)));
        apply->setEnabled(writable && !blocked && proposed != before && text.isEmpty());
        status->setText(blocked ? "Not saved · Copy changes, cancel and refresh Projects." :
            !text.isEmpty() ? (add->isEnabled() || rename->isEnabled() ? "Add or rename the column, or clear its name before saving." :
                               "Use a distinct name up to 48 UTF-8 bytes. Limit: 12 columns.") :
            QString("%1 of %2 projects · %3").arg(shown).arg(cards.size()).arg(proposed == before ? "No changes" : "Review includes filtered cards"));
    }

    const QJsonArray before;
    const bool writable;
    ButtonActivation gestures;
    QHash<QString, Card> cards;
    QList<Lane> lanes;
    QJsonArray roots, proposed;
    bool pending = false, blocked = false;
    int shown = 0;
    QLineEdit *query = new LocalField, *name = new LocalField;
    QCheckBox *all = new QCheckBox("Include projects outside current filter");
    QTableWidget *grid = new QTableWidget;
    QLabel *detail = new QLabel, *status = new QLabel;
    QComboBox *column = new QComboBox, *destination = new QComboBox;
    QPlainTextEdit *review = new QPlainTextEdit;
    QPushButton *move = button("boardMove", "Move card"), *add = button("boardAdd", "Add"),
                *rename = button("boardRename", "Rename"), *remove = button("boardRemove", "Remove"),
                *left = button("boardLeft", "Left"), *right = button("boardRight", "Right"),
                *apply = button("boardSave", "Save board");
};
