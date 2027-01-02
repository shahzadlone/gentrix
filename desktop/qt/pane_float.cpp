#include "pane_float.h"
#include "colors.h"

#include <QApplication>
#include <QBoxLayout>
#include <QKeyEvent>
#include <QMenu>
#include <QMouseEvent>
#include <QPainter>
#include <QSplitter>
#include <QToolButton>
#include <utility>

namespace {
constexpr int edge = 6;
constexpr Qt::Edges southeast = Qt::RightEdge | Qt::BottomEdge;

// A one-pane tab has no divider. A transfer can also create or remove
// the divider while the pane is floating, so consult the seat each time.
void replaceSeat(QWidget *seat, QWidget *replacement)
{
    auto *parent = seat->parentWidget();
    if (auto *split = qobject_cast<QSplitter *>(parent))
        split->replaceWidget(split->indexOf(seat), replacement);
    else
        delete parent->layout()->replaceWidget(seat, replacement, Qt::FindDirectChildrenOnly);
}
}

PaneFloat::PaneFloat(QWidget *canvas, QWidget *pane, int index, std::function<void()> dock,
                     std::function<void()> zoom)
    : QWidget(canvas), pane(pane), anchor(new QWidget)
{
    setObjectName("paneFloat");
    setAccessibleName("Floating pane " + pane->objectName());
    setFocusPolicy(Qt::ClickFocus);
    setMouseTracking(true);
    // Leave an addressable seat in the logical tree. The only live view is
    // moved, not duplicated, and stays attached to its existing PTY stream.
    anchor->setProperty("dockFor", pane->objectName());
    anchor->setSizePolicy(pane->sizePolicy());
    replaceSeat(pane, anchor);
    anchor->hide();
    auto *layout = new QVBoxLayout(this);
    layout->setSizeConstraint(QLayout::SetNoConstraint);
    layout->setContentsMargins(edge, edge, edge, edge);
    layout->setSpacing(4);
    auto *row = new QHBoxLayout;
    row->setSpacing(4);
    layout->addLayout(row);
    const auto control = [this, row](const QString &name, const QString &text, const QString &hint) {
        auto *button = new QToolButton(this);
        button->setObjectName(name);
        button->setText(text);
        button->setFocusPolicy(Qt::StrongFocus);
        button->setAccessibleName(hint);
        button->setToolTip(hint);
        deskStyle(button, "QToolButton { border-radius: 4px; border: 1px solid palette(mid); padding: 4px 7px;"
                          "background: palette(button); } QToolButton:hover, QToolButton:focus { border-color: palette(link); }");
        row->addWidget(button);
        return button;
    };
    handle = control("floatMove", "Float · " + pane->objectName().left(6),
                     "Move floating pane · Drag or use arrows · Shift+arrows resize · S snaps · Enter returns to the terminal");
    handle->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Preferred);
    handle->setCursor(Qt::OpenHandCursor);
    snapButton = control("floatSnap", "Snap", "Snap to a half or third of this tab, or restore free placement");
    connect(snapButton, &QToolButton::clicked, this, &PaneFloat::chooseSnap);
    zoomButton = control("floatZoom", "Zoom", "Toggle zoom on this pane");
    auto *returnTile = control("floatDock", "Dock", "Return this pane to its place in the tab");
    connect(returnTile, &QToolButton::clicked, this, std::move(dock));
    connect(zoomButton, &QToolButton::clicked, this, std::move(zoom));
    layout->addWidget(pane, 1);
    pane->show();
    corner = new QToolButton(this);
    corner->setObjectName("floatResize");
    corner->setAccessibleName("Resize floating pane");
    corner->setToolTip("Drag or use arrow keys to resize");
    corner->setFocusPolicy(Qt::StrongFocus);
    corner->setCursor(Qt::SizeFDiagCursor);
    corner->setFixedSize(13, 13);
    deskStyle(corner, "QToolButton { border: none; border-right: 4px solid palette(link); border-bottom: 4px solid palette(link); }"
                      "QToolButton:focus { background: palette(link); }");
    handle->installEventFilter(this);
    corner->installEventFilter(this);
    installEventFilter(this);
    const QSize size(qMax(480, canvas->width() / 2), qMax(280, canvas->height() * 3 / 5));
    const int offset = (index % 6) * 28;
    preferred.free = QRect(QPoint(qMax(16, (canvas->width() - size.width()) / 3) + offset, 32 + offset), size);
}

void PaneFloat::dock()
{
    closeChoices();
    cancel();
    layout()->removeWidget(pane);
    replaceSeat(anchor, pane);
    delete anchor;
    hide();
    deleteLater();
}

void PaneFloat::project(bool visible, bool maximized, bool zoomed)
{
    if (choices && (!visible || maximized || offered != parentWidget()->size())) closeChoices();
    if (!visible || full != maximized || (drag && drag->room != parentWidget()->size())) cancel();
    full = maximized;
    zoomButton->setText(zoomed ? "Restore" : "Zoom");
    handle->setEnabled(!full);
    snapButton->setEnabled(!full);
    corner->setVisible(!full);
    place();
    setVisible(visible);
}

// Divide at shared boundaries so no pixel is lost on odd-sized canvases.
QRect PaneFloat::region(Snap snap) const
{
    const int w = parentWidget()->width(), h = parentWidget()->height();
    switch (snap) {
    case Snap::Left: return {0, 0, w / 2, h};
    case Snap::Right: return {w / 2, 0, w - w / 2, h};
    case Snap::Top: return {0, 0, w, h / 2};
    case Snap::Bottom: return {0, h / 2, w, h - h / 2};
    case Snap::First: return {0, 0, w / 3, h};
    case Snap::Middle: return {w / 3, 0, 2 * w / 3 - w / 3, h};
    case Snap::Last: return {2 * w / 3, 0, w - 2 * w / 3, h};
    case Snap::Free: return bounded(preferred.free);
    }
    Q_UNREACHABLE();
}

void PaneFloat::place()
{
    if (full) return setGeometry(parentWidget()->rect());
    const auto box = region(preferred.snap);
    // An unavailable fraction is temporary. Keep both the choice and the
    // free rectangle so restoring the window restores the requested region.
    setGeometry(preferred.snap == Snap::Free || bounded(box) == box ? box : bounded(preferred.free));
}

void PaneFloat::closeChoices()
{
    if (choices) {
        auto *menu = choices.data();
        choices.clear();
        menu->close();
    }
}

void PaneFloat::chooseSnap()
{
    if (full || drag || !isVisible() || QApplication::activePopupWidget() || QApplication::activeModalWidget()) return;
    auto *menu = new QMenu(this);
    menu->setAttribute(Qt::WA_DeleteOnClose);
    menu->setObjectName("snapChoices");
    menu->setAccessibleName("Floating pane placement in this tab");
    choices = menu;
    offered = parentWidget()->size();
    const auto add = [this, menu](Snap snap, const QString &label) {
        const auto box = region(snap);
        const bool fits = snap == Snap::Free || bounded(box) == box;
        auto *action = menu->addAction(fits ? label : label + " · Needs more room");
        action->setCheckable(true);
        action->setChecked(snap == preferred.snap);
        action->setEnabled(fits);
        connect(action, &QAction::triggered, this, [this, menu, snap, box] {
            if (choices != menu || !isVisible() || full || drag || parentWidget()->size() != offered ||
                region(snap) != box || bounded(box) != box) return;
            preferred.snap = snap;
            setGeometry(box);
            focusHandle();
        });
    };
    add(Snap::Free, "Free placement");
    menu->addSeparator();
    add(Snap::Left, "Left half");
    add(Snap::Right, "Right half");
    add(Snap::Top, "Top half");
    add(Snap::Bottom, "Bottom half");
    menu->addSeparator();
    add(Snap::First, "Left third");
    add(Snap::Middle, "Middle third");
    add(Snap::Last, "Right third");
    menu->popup(snapButton->mapToGlobal(QPoint(0, snapButton->height())));
}

void PaneFloat::focusHandle()
{
    raise();
    handle->setFocus();
}

QRect PaneFloat::bounded(QRect box) const
{
    const auto room = parentWidget()->size();
    box.setSize(box.size().expandedTo(minimumSizeHint()).expandedTo({320, 225}).boundedTo(room));
    box.moveLeft(qBound(0, box.x(), room.width() - box.width()));
    box.moveTop(qBound(0, box.y(), room.height() - box.height()));
    return box;
}

void PaneFloat::paintEvent(QPaintEvent *)
{
    QPainter painter(this);
    painter.fillRect(rect(), palette().window());
    painter.setPen(isAncestorOf(QApplication::focusWidget()) || hasFocus() ? palette().link().color() : palette().mid().color());
    painter.drawRect(rect().adjusted(0, 0, -1, -1));
}

Qt::Edges PaneFloat::edgesAt(QPoint p) const
{
    Qt::Edges result;
    if (p.x() < edge)
        result |= Qt::LeftEdge;
    else if (p.x() >= width() - edge)
        result |= Qt::RightEdge;
    if (p.y() < edge)
        result |= Qt::TopEdge;
    else if (p.y() >= height() - edge)
        result |= Qt::BottomEdge;
    return result;
}

void PaneFloat::change(QRect box, Qt::Edges edges, QPoint delta)
{
    if (!edges) {
        box.translate(delta);
    } else {
        const auto room = parentWidget()->rect();
        const auto minimum = minimumSizeHint().expandedTo({320, 225}).boundedTo(room.size());
        if (edges & Qt::LeftEdge)
            box.setLeft(qBound(0, box.left() + delta.x(), box.right() + 1 - minimum.width()));
        if (edges & Qt::TopEdge)
            box.setTop(qBound(0, box.top() + delta.y(), box.bottom() + 1 - minimum.height()));
        if (edges & Qt::RightEdge)
            box.setRight(qBound(box.left() + minimum.width() - 1, box.right() + delta.x(), room.right()));
        if (edges & Qt::BottomEdge)
            box.setBottom(qBound(box.top() + minimum.height() - 1, box.bottom() + delta.y(), room.bottom()));
    }
    const auto next = bounded(box);
    if (drag && next == drag->start) preferred = drag->prior;
    else if (next != geometry()) preferred = {next};
    setGeometry(next);
}

void PaneFloat::cancel()
{
    if (!drag)
        return;
    preferred = drag->prior;
    drag.reset();
    place();
}

void PaneFloat::resizeEvent(QResizeEvent *)
{
    corner->move(width() - corner->width(), height() - corner->height());
}

bool PaneFloat::eventFilter(QObject *watched, QEvent *event)
{
    switch (event->type()) {
    case QEvent::Hide:
        if (watched == this) closeChoices();
        [[fallthrough]];
    case QEvent::FocusOut:
    case QEvent::WindowDeactivate:
    case QEvent::UngrabMouse:
    case QEvent::EnabledChange:
    case QEvent::TouchCancel:
        cancel();
        break;
    case QEvent::KeyPress: {
        auto *key = static_cast<QKeyEvent *>(event);
        if (key->key() == Qt::Key_Escape || key->key() == Qt::Key_Enter || key->key() == Qt::Key_Return) {
            cancel();
            pane->setFocus();
            return true;
        }
        if (drag || full || (key->modifiers() & ~Qt::ShiftModifier))
            break;
        if (watched == handle && key->key() == Qt::Key_S && !key->modifiers()) {
            if (!key->isAutoRepeat()) chooseSnap();
            return true;
        }
        QPoint delta;
        switch (key->key()) {
        case Qt::Key_Left: delta.setX(-12); break;
        case Qt::Key_Right: delta.setX(12); break;
        case Qt::Key_Up: delta.setY(-12); break;
        case Qt::Key_Down: delta.setY(12); break;
        default: return false;
        }
        change(geometry(), watched == corner || key->modifiers() ? southeast : Qt::Edges(), delta);
        return true;
    }
    case QEvent::MouseButtonPress: {
        auto *mouse = static_cast<QMouseEvent *>(event);
        if (full || mouse->button() != Qt::LeftButton)
            break;
        auto *grip = static_cast<QWidget *>(watched);
        grip->setFocus(Qt::MouseFocusReason);
        raise();
        const auto edges = grip == corner ? southeast : grip == handle ? Qt::Edges() : edgesAt(mouse->position().toPoint());
        drag = Drag{mouse->globalPosition().toPoint(), geometry(), parentWidget()->size(), preferred, edges};
        return true;
    }
    case QEvent::MouseMove:
    case QEvent::MouseButtonRelease: {
        auto *mouse = static_cast<QMouseEvent *>(event);
        if (drag) {
            change(drag->start, drag->edges, mouse->globalPosition().toPoint() - drag->origin);
            if (event->type() == QEvent::MouseButtonRelease)
                drag.reset();
            return true;
        }
        if (watched == this && !full) {
            const auto edges = edgesAt(mouse->position().toPoint());
            const bool x = edges.testAnyFlags(Qt::LeftEdge | Qt::RightEdge);
            const bool y = edges.testAnyFlags(Qt::TopEdge | Qt::BottomEdge);
            setCursor(x && y ? (edges == southeast || edges == (Qt::LeftEdge | Qt::TopEdge) ? Qt::SizeFDiagCursor : Qt::SizeBDiagCursor)
                             : x ? Qt::SizeHorCursor : y ? Qt::SizeVerCursor : Qt::ArrowCursor);
        }
        break;
    }
    default: break;
    }
    return false;
}
