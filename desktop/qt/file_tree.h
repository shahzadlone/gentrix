#pragma once

#include "keys.h"
#include "project_tree.h"

#include <QApplication>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QPersistentModelIndex>
#include <functional>

// A changed selection alone is not permission to read a file. In particular,
// selection changes on press, before we know whether this will be a drag.
class FileTree final : public ProjectTree {
public:
    enum Gesture { Select, Open, Keep };
    std::function<void(Gesture)> request;

private:
    void keyPressEvent(QKeyEvent *event) override
    {
        cancel();
        previous = QPersistentModelIndex{};
        const bool plain = event->modifiers() == Qt::NoModifier && !layoutCommit(*event);
        if (!(event->modifiers() & ~Qt::KeypadModifier) && (event->key() == Qt::Key_Return || event->key() == Qt::Key_Enter)) {
            if (!event->isAutoRepeat()) request(Open);
            event->accept();
            return;
        }
        const QPersistentModelIndex before(currentIndex());
        QTreeWidget::keyPressEvent(event);
        if (plain && before != currentIndex() && currentIndex().isValid()) request(Select);
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        cancel();
        previous = QPersistentModelIndex{};
        if (event->buttons() == Qt::LeftButton && event->modifiers() == Qt::NoModifier) {
            start = event->pos();
            pressed = indexAt(start);
            if (!visualRect(pressed).contains(start)) cancel();
        }
        QTreeWidget::mousePressEvent(event);
    }

    void mouseDoubleClickEvent(QMouseEvent *event) override
    {
        // An arriving folder page can put a different row under the same
        // pixel between clicks. A second press cannot authorize that row.
        if (!previous.isValid() || previous != indexAt(event->pos()) || previous != currentIndex()) {
            cancel();
            previous = QPersistentModelIndex{};
            event->accept();
            return;
        }
        mousePressEvent(event);
        twice = pressed.isValid();
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (pressed.isValid() && (start - event->pos()).manhattanLength() >= QApplication::startDragDistance()) cancel();
        QTreeWidget::mouseMoveEvent(event);
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        const auto item = pressed;
        const bool keep = twice;
        cancel();
        QTreeWidget::mouseReleaseEvent(event);
        if (!item.isValid() || event->button() != Qt::LeftButton || event->buttons() != Qt::NoButton ||
            event->modifiers() != Qt::NoModifier || (start - event->pos()).manhattanLength() >= QApplication::startDragDistance() ||
            indexAt(event->pos()) != item || currentIndex() != item) return;
        if (!keep) previous = item;
        request(keep ? Keep : Select);
    }

    bool viewportEvent(QEvent *event) override
    {
        if (event->type() == QEvent::UngrabMouse || event->type() == QEvent::Hide ||
            event->type() == QEvent::WindowDeactivate) cancel();
        return QTreeWidget::viewportEvent(event);
    }

    void cancel()
    {
        pressed = QPersistentModelIndex{};
        twice = false;
    }

    QPersistentModelIndex pressed, previous;
    QPoint start;
    bool twice = false;
};
