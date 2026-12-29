#include "pane_tray.h"
#include "colors.h"
#include "terminal.h"

#include <QAction>
#include <QApplication>
#include <QKeyEvent>
#include <QMenu>
#include <QMouseEvent>
#include <QToolButton>
#include <utility>

PaneTray::PaneTray(QWidget *page, std::function<void(QWidget *)> restore)
    : QWidget(page), menu(new QMenu(this)), handle(new QToolButton(this)), list(new QToolButton(this)),
      all(new QToolButton(this)), restore(std::move(restore))
{
    setObjectName("minimizedPanes");
    setAccessibleName("Minimized panes in this window");
    deskStyle(this, R"(
        QToolButton { padding: 5px 8px; border: 1px solid palette(mid); border-radius: 5px;
            background: palette(button); color: palette(button-text); min-height: 22px; }
        QToolButton:hover, QToolButton:focus { border-color: palette(link); }
        QToolButton#minimizedList { padding-right: 17px; color: palette(link); }
    )");
    handle->setObjectName("movePaneTray");
    handle->setText("Move");
    handle->setAccessibleName("Move minimized panes · Arrow keys choose a corner");
    handle->setToolTip("Drag to a corner or use arrow keys · Escape cancels");
    handle->setCursor(Qt::OpenHandCursor);
    handle->installEventFilter(this);
    handle->setFocusPolicy(Qt::StrongFocus);
    list->setObjectName("minimizedList");
    list->setMenu(menu);
    list->setPopupMode(QToolButton::InstantPopup);
    list->setFocusPolicy(Qt::StrongFocus);
    setFocusProxy(list);
    all->setText("Restore all");
    all->setObjectName("restorePanes");
    all->setFocusPolicy(Qt::StrongFocus);
    connect(handle, &QToolButton::clicked, this, [this] {
        // Click cycles corners; a drag or arrow picks one directly.
        corner(upper == left ? upper : !upper, upper == left ? !left : left);
    });
    connect(all, &QToolButton::clicked, this, [this] { this->restore(nullptr); });
    hide();
}

void PaneTray::add(QWidget *leaf)
{
    if (contains(leaf))
        return;
    auto *button = new QToolButton(this);
    auto *action = new QAction(button);
    button->setObjectName("restorePane");
    button->setAccessibleName("Restore pane " + leaf->objectName());
    button->setDefaultAction(action);
    button->setFocusPolicy(Qt::StrongFocus);
    menu->addAction(action);
    items.insert(leaf, button);
    connect(action, &QAction::triggered, this, [this, leaf] { restore(leaf); });
    connect(action, &QAction::changed, this, [this, action, button] {
        button->setAccessibleDescription(action->text());
        updateCount();
    });
    watchMinimizedPane(leaf, action);
}

void PaneTray::remove(QWidget *leaf)
{
    auto *button = items.take(leaf);
    if (!button)
        return;
    watchMinimizedPane(leaf, nullptr);
    menu->removeAction(button->defaultAction());
    button->hide();
    button->deleteLater();
    updateCount();
}

void PaneTray::updateCount()
{
    int attention = 0;
    for (auto *button : std::as_const(items))
        attention += button->defaultAction()->data().toBool();
    const auto suffix = attention ? QString(" · %1 to check").arg(attention) : QString();
    list->setText(QString("%1 minimized").arg(count()) + suffix);
    list->setAccessibleName(list->text() + " · Choose a pane to restore");
    position(offset);
}

int PaneTray::stripHeight() const
{
    return items.isEmpty() ? 0 : list->sizeHint().height() + 6;
}

void PaneTray::position(int top)
{
    offset = top;
    if (items.isEmpty()) {
        hide();
        return;
    }
    const int available = parentWidget()->width();
    const int h = stripHeight() - 6;
    const int right = all->sizeHint().width();
    int x = 0;
    const auto place = [&](QToolButton *button, int width) {
        button->setGeometry(x, 0, width, h);
        x += width + 5;
        button->show();
    };
    place(handle, handle->sizeHint().width());
    place(list, qMin(list->sizeHint().width(), qMax(1, available - x - right - 10)));
    // Keep every restore action in the menu even when its chip cannot fit.
    for (auto *action : menu->actions()) {
        auto *button = static_cast<QToolButton *>(action->parent());
        const int width = button->sizeHint().width();
        if (x + width + 5 + right <= available)
            place(button, width);
        else {
            if (button->hasFocus())
                list->setFocus();
            button->hide();
        }
    }
    place(all, right);
    const int w = x - 5;
    setGeometry(left ? 0 : available - w, upper ? top : parentWidget()->height() - h, w, h);
    show();
}

void PaneTray::corner(bool top, bool start)
{
    upper = top;
    left = start;
    moved();
}

bool PaneTray::eventFilter(QObject *, QEvent *event)
{
    switch (event->type()) {
    case QEvent::KeyPress: {
        auto *key = static_cast<QKeyEvent *>(event);
        if (key->key() == Qt::Key_Escape) {
            origin.reset();
            handle->setDown(false);
            list->setFocus();
        } else if (key->key() == Qt::Key_Left || key->key() == Qt::Key_Right) {
            corner(upper, key->key() == Qt::Key_Left);
        } else if (key->key() == Qt::Key_Up || key->key() == Qt::Key_Down) {
            corner(key->key() == Qt::Key_Up, left);
        } else {
            return false;
        }
        return true;
    }
    case QEvent::MouseButtonPress: {
        auto *mouse = static_cast<QMouseEvent *>(event);
        if (mouse->button() == Qt::LeftButton)
            origin = mouse->globalPosition().toPoint();
        break;
    }
    case QEvent::MouseButtonRelease: {
        const auto start = std::exchange(origin, {});
        auto *mouse = static_cast<QMouseEvent *>(event);
        if (!start || mouse->button() != Qt::LeftButton)
            break;
        const auto end = mouse->globalPosition().toPoint();
        if ((end - *start).manhattanLength() >= QApplication::startDragDistance()) {
            handle->setDown(false);
            const auto p = parentWidget()->mapFromGlobal(end);
            if (parentWidget()->rect().contains(p))
                corner(p.y() < parentWidget()->height() / 2, p.x() < parentWidget()->width() / 2);
            return true;
        }
        break;
    }
    case QEvent::Hide:
    case QEvent::FocusOut:
    case QEvent::TouchCancel:
    case QEvent::UngrabMouse:
    case QEvent::WindowDeactivate:
        origin.reset();
        handle->setDown(false);
        break;
    default: break;
    }
    return false;
}
