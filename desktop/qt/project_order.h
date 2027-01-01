#pragma once

#include "announce.h"
#include "project_mark.h"
#include "list_activation.h"
#include "visible_choice.h"
#include "visible_message.h"
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonObject>
#include <QLabel>
#include <QPainter>
#include <QSignalBlocker>
#include <QVBoxLayout>

namespace ProjectOrder {

// Keep the gesture inside this list. No native drag payload containing a
// private path, and no external drop or parent/child conversion.
class Rows final : public QTreeWidget {
public:
    std::function<void()> changed;

    bool allowed(int index) const
    {
        auto *to = topLevelItem(index);
        auto *from = currentItem();
        return from && from->isSelected() && to && to != from && to->data(0, Qt::UserRole) == from->data(0, Qt::UserRole);
    }

    void shift(int index)
    {
        cancel();
        if (!allowed(index)) return;
        auto *row = takeTopLevelItem(indexOfTopLevelItem(currentItem()));
        insertTopLevelItem(index, row);
        setCurrentItem(row);
        scrollToItem(row);
        changed();
    }

    QJsonArray order() const
    {
        QJsonArray result;
        for (int i = 0; i < topLevelItemCount(); ++i) result.append(topLevelItem(i)->text(2));
        return result;
    }

private:
    void cancel()
    {
        pressed = QPersistentModelIndex{};
        if (destination >= 0) viewport()->update();
        destination = -1;
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        const bool held = pressed.isValid();
        cancel();
        if (held && event->key() == Qt::Key_Escape) return;
        if (event->modifiers() == Qt::ControlModifier && (event->key() == Qt::Key_Up || event->key() == Qt::Key_Down)) {
            shift(indexOfTopLevelItem(currentItem()) + (event->key() == Qt::Key_Up ? -1 : 1));
            return;
        }
        QTreeWidget::keyPressEvent(event);
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        cancel();
        QTreeWidget::mousePressEvent(event);
        if (event->buttons() == Qt::LeftButton && event->modifiers() == Qt::NoModifier && itemAt(event->pos()) == currentItem()) {
            start = event->pos();
            pressed = currentIndex();
        }
    }

    int dropAt(QMouseEvent *mouse) const
    {
        if (!pressed.isValid() || currentIndex() != pressed || mouse->modifiers() != Qt::NoModifier ||
            !viewport()->rect().contains(mouse->pos()) || (start - mouse->pos()).manhattanLength() < QApplication::startDragDistance()) return -1;
        const auto index = indexAt(mouse->pos()).row();
        return allowed(index) ? index : -1;
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (!pressed.isValid()) return QTreeWidget::mouseMoveEvent(event);
        if (event->buttons() != Qt::LeftButton) return cancel();
        const int next = dropAt(event);
        if (destination != next) {
            destination = next;
            viewport()->update();
        }
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        const int next = event->button() == Qt::LeftButton && event->buttons() == Qt::NoButton &&
                         destination >= 0 && destination == dropAt(event) ? destination : -1;
        const auto source = pressed;
        cancel();
        QTreeWidget::mouseReleaseEvent(event);
        // The base release can deselect the source when the pointer is
        // over another row. Only the reviewed press owns this move.
        if (next >= 0 && source.isValid()) {
            setCurrentItem(itemFromIndex(source), source.column(), QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
            shift(next);
        }
    }

    bool viewportEvent(QEvent *event) override
    {
        if (event->type() == QEvent::UngrabMouse || event->type() == QEvent::WindowDeactivate ||
            event->type() == QEvent::Hide || event->type() == QEvent::TouchCancel) cancel();
        return QTreeWidget::viewportEvent(event);
    }

    void paintEvent(QPaintEvent *event) override
    {
        QTreeWidget::paintEvent(event);
        if (destination < 0 || !pressed.isValid()) return;
        const auto rect = visualItemRect(topLevelItem(destination));
        const int y = destination < pressed.row() ? rect.top() : rect.bottom() - 1;
        QPainter painter(viewport());
        painter.fillRect(0, y, viewport()->width(), 2, palette().link());
    }

    QPersistentModelIndex pressed;
    QPoint start;
    int destination = -1;
};

inline void review(QDialog *parent, QTreeWidget *catalog, const QJsonArray &defaults, const QJsonObject &personal,
                   const QString &selection, std::function<void(QJsonObject)> save)
{
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Projects · Review order");
    dialog->setObjectName("projectOrder");
    dialog->resize(860, 440);
    auto *box = new QVBoxLayout(dialog);
    auto *hint = new QLabel("Drag onto another row or use Ctrl+Up / Ctrl+Down within the pinned or unpinned group. "
                            "Includes hidden and archived projects. Only this device’s Projects order changes.");
    hint->setWordWrap(true);
    box->addWidget(hint);
    auto *rows = new Rows;
    rows->setObjectName("projectOrderRows");
    rows->setAccessibleName("Project order");
    rows->setAccessibleDescription(hint->text());
    rows->setHeaderLabels({"Project", "Saved root", "Project ID"});
    rows->setRootIsDecorated(false);
    rows->header()->setStretchLastSection(false);
    rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    box->addWidget(rows, 1);
    auto *guide = choiceHint(rows);
    box->addWidget(guide);
    auto *bar = new QHBoxLayout;
    auto *gesture = new ButtonActivation(dialog);
    gesture->setParent(dialog);
    auto *choice = new VisibleChoice(rows, *gesture);
    choice->setParent(dialog);
    const auto button = [bar](const QString &name, const QString &text) {
        auto *button = new QPushButton(text);
        button->setObjectName(name);
        button->setAutoDefault(false);
        bar->addWidget(button);
        return button;
    };
    auto *up = button("projectEarlier", "Move up");
    auto *down = button("projectLater", "Move down");
    auto *reset = button("projectDefaultOrder", "Catalog order");
    auto *position = new QLabel;
    bar->addWidget(position, 1);
    auto *close = button("", "Cancel");
    auto *apply = button("projectSaveOrder", "Save order");
    box->addLayout(bar);
    const auto labels = personal["v1"].toObject();
    QTreeWidgetItem *current = nullptr;
    for (int i = 0; i < catalog->topLevelItemCount(); ++i) {
        auto *source = catalog->topLevelItem(i);
        const auto id = source->text(3);
        auto *row = new QTreeWidgetItem(rows, {visibleMessage(source->text(0)), visibleMessage(source->text(1)), id});
        row->setData(0, Qt::UserRole, labels[id].toObject()["pinned"].toBool());
        row->setData(1, Qt::UserRole, source->text(1));
        ProjectMark::copy(source, row);
        if (id == selection) current = row;
    }
    const auto initial = rows->order();
    const auto update = [=] {
        gesture->cancel();
        const int index = rows->indexOfTopLevelItem(rows->currentItem());
        up->setEnabled(rows->allowed(index - 1));
        down->setEnabled(rows->allowed(index + 1));
        const auto order = rows->order();
        reset->setEnabled(order != defaults);
        apply->setEnabled(order != initial);
        position->setText(QString("Position %1 of %2").arg(index + 1).arg(order.size()));
    };
    rows->changed = [update, position] { update(); announce(position, position->text()); };
    QObject::connect(rows, &QTreeWidget::itemSelectionChanged, dialog, update);
    choice->bind(up, guide, [rows] { rows->shift(rows->indexOfTopLevelItem(rows->currentItem()) - 1); });
    choice->bind(down, guide, [rows] { rows->shift(rows->indexOfTopLevelItem(rows->currentItem()) + 1); });
    gesture->bind(reset, [rows, defaults] {
        auto *selected = rows->currentItem();
        const QSignalBlocker block(rows);
        for (int i = 0; i < defaults.size(); ++i) {
            auto *row = rows->findItems(defaults.at(i).toString(), Qt::MatchExactly, 2).value(0);
            if (row && row != rows->topLevelItem(i)) rows->insertTopLevelItem(i, rows->takeTopLevelItem(rows->indexOfTopLevelItem(row)));
        }
        rows->setCurrentItem(selected);
        rows->changed();
    });
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    gesture->bind(apply, [=] {
        QJsonArray roots;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            roots.append(QJsonObject{{"project", row->text(2)}, {"root", row->data(1, Qt::UserRole).toString()}});
        }
        const bool reset = rows->order() == defaults;
        if (acceptLayer(dialog, parent)) save({{"roots", roots}, {"reset", reset}});
    });
    rows->setCurrentItem(current ? current : rows->topLevelItem(0));
    update();
    dialog->open();
    rows->setFocus();
}

} // namespace ProjectOrder
