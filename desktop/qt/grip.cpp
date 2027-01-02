#include "colors.h"
#include "drop_marker.h"
#include "rearrange.h"
#include "tab_button.h"

#include <QApplication>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QPainter>
#include <QToolButton>
#include <utility>

DropMarker *makeDropMarker(QWidget *page)
{
    auto *marker = new DropMarker(page->window());
    marker->setObjectName("dropCell");
    marker->setAttribute(Qt::WA_TransparentForMouseEvents);
    marker->setAlignment(Qt::AlignCenter);
    const auto fill = page->palette().color(QPalette::AlternateBase);
    deskStyle(marker, QString("#dropCell { background: rgba(%1, %2, %3, 210); border: 2px solid palette(bright-text); color: palette(window-text); font-weight: 600; }")
                      .arg(fill.red()).arg(fill.green()).arg(fill.blue()));
    return marker;
}

GripDrop GripHost::hit(QPoint global, const QString &source) const
{
    const auto point = page->mapFromGlobal(global);
    if (!page->rect().contains(point)) {
        if (!transfer) return {};
        auto *top = page->window();
        auto *over = dynamic_cast<TabButton *>(top->childAt(top->mapFromGlobal(global)));
        if (over && over->id != page->objectName())
            return {{}, {}, QRect(over->mapTo(top, QPoint()), over->size()), over->id, over->movesLocked()};
        return {};
    }
    auto *leaf = page->childAt(point);
    while (leaf && leaf != page && leaves.value(leaf->objectName()) != leaf)
        leaf = leaf->parentWidget();
    if (!leaf || leaf == page || leaf->objectName() == source) return {};
    QRect cell(leaf->mapTo(page, QPoint()), leaf->size());
    const double x = double(point.x() - cell.x()) / cell.width();
    const double y = double(point.y() - cell.y()) / cell.height();
    const double dx = qMin(x, 1 - x), dy = qMin(y, 1 - y);
    QString side;
    if (qMin(dx, dy) < 0.25) {
        if (dx < dy) {
            side = x < 0.5 ? "left" : "right";
            cell.setWidth(cell.width() / 2);
            if (x >= 0.5) cell.translate(cell.width(), 0);
        } else {
            side = y < 0.5 ? "above" : "below";
            cell.setHeight(cell.height() / 2);
            if (y >= 0.5) cell.translate(0, cell.height());
        }
    }
    return {leaf->objectName(), side, cell.translated(page->mapTo(page->window(), QPoint())), {}};
}

namespace {

// Use implicit mouse capture on the grip, never a drag payload that can
// escape to another window, text editor or terminal.
class Grip final : public QToolButton {
public:
    explicit Grip(const QString &pane) : pane(pane)
    {
        setObjectName("paneGrip");
        setAccessibleName("Arrange pane " + pane);
        setFocusPolicy(Qt::StrongFocus);
        setFixedSize(26, 34);
        lock(false);
    }

    void lock(bool enabled)
    {
        locked = enabled;
        setCursor(locked ? Qt::ForbiddenCursor : Qt::OpenHandCursor);
        setToolTip(locked ? "Pane moves locked in this window · F6 then L to unlock" :
                            "Drag to a pane to swap or place · Drop on another tab to review a move · Esc cancels");
        setAccessibleDescription(locked ? toolTip() : QString());
        update();
    }

    void place(const GripHost *next)
    {
        cancel();
        host = next;
        if (!host)
            setEnabled(false);
    }

private:
    QRect bounds(QWidget *leaf) const { return QRect(leaf->mapTo(host->page, QPoint()), leaf->size()); }

    void cancel()
    {
        activation.cancel();
        if (pressed.isEmpty())
            return;
        pressed.clear();
        setDown(false);
        setCursor(locked ? Qt::ForbiddenCursor : Qt::OpenHandCursor);
        delete std::exchange(source, nullptr);
        delete std::exchange(marker, nullptr);
        drop = {};
    }

    bool event(QEvent *event) override
    {
        if (activation.filter(this, pressed.isEmpty() ? this : nullptr, event)) {
            if (event->type() == QEvent::KeyPress && !pressed.isEmpty()) cancel();
            return true;
        }
        switch (event->type()) {
        case QEvent::WindowBlocked:
        case QEvent::WindowDeactivate:
        case QEvent::InputMethod:
        case QEvent::UngrabMouse:
        case QEvent::TouchCancel:
        case QEvent::FocusOut:
        case QEvent::EnabledChange:
        case QEvent::Hide:
            cancel();
            break;
        default: break;
        }
        return QToolButton::event(event);
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        cancel();
        if (event->button() != Qt::LeftButton || event->buttons() != Qt::LeftButton) return;
        setFocus(Qt::MouseFocusReason);
        pressed = host->revision;
        origin = event->globalPosition().toPoint();
        setDown(true);
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (pressed.isEmpty())
            return;
        const auto pos = event->globalPosition().toPoint();
        if (!marker) {
            if ((pos - origin).manhattanLength() < QApplication::startDragDistance())
                return;
            setCursor(Qt::ClosedHandCursor);
            auto *page = host->page;
            source = new QWidget(page);
            source->setAttribute(Qt::WA_TransparentForMouseEvents);
            source->setObjectName("dragSource");
            deskStyle(source, "#dragSource { background: transparent; border: 2px dashed palette(window-text); }");
            source->setGeometry(bounds(host->leaves.value(pane)));
            source->show();
            marker = makeDropMarker(page);
        }
        const auto next = host->hit(pos, pane);
        if (next == drop)
            return;
        drop = next;
        marker->invalidate();
        if (drop.cell.isEmpty()) {
            marker->hide();
            return;
        }
        marker->setText(drop.locked ? "Locked" : !drop.tab.isEmpty() ? "Review move" :
                        drop.side.isEmpty() ? "Swap panes" : "Place " + drop.side);
        marker->setGeometry(drop.cell);
        marker->show();
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (pressed.isEmpty() || event->button() != Qt::LeftButton)
            return;
        const bool current = !event->buttons() && pressed == host->revision;
        const bool open = current && !marker && rect().contains(event->position().toPoint());
        const auto target = current && marker && marker->displayed() && host->hit(event->globalPosition().toPoint(), pane) == drop
            ? drop : GripDrop{};
        const auto revision = pressed;
        cancel();
        if (open) {
            click();
        } else {
            host->leaves.value(pane)->setFocus();
            if (!host || host->revision != revision || target.locked) return;
            if (!target.tab.isEmpty()) host->transfer(pane, target.tab);
            else if (!target.pane.isEmpty()) host->place(pane, target.pane, target.side);
        }
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (event->key() == Qt::Key_Escape) {
            cancel();
            host->leaves.value(pane)->setFocus();
        } else if (pressed.isEmpty()) {
            QToolButton::keyPressEvent(event);
        }
    }

    void paintEvent(QPaintEvent *) override
    {
        QPainter p(this);
        p.setPen(hasFocus() ? palette().color(QPalette::BrightText) : Qt::transparent);
        p.setBrush(palette().color(isDown() || underMouse() ? QPalette::Midlight : QPalette::Button));
        p.drawRoundedRect(rect().adjusted(1, 1, -1, -1), 4, 4);
        if (locked) {
            p.setPen(QPen(palette().color(QPalette::Active, QPalette::ButtonText), 2));
            p.drawRoundedRect(9, 9, 8, 10, 4, 4);
            p.fillRect(6, 15, 15, 10, palette().brush(QPalette::Active, QPalette::ButtonText));
            p.fillRect(12, 18, 3, 4, palette().button());
            return;
        }
        p.setPen(Qt::NoPen);
        p.setBrush(palette().color(isEnabled() ? QPalette::ButtonText : QPalette::Shadow));
        for (int x : {10, 16})
            for (int y : {11, 17, 23})
                p.drawEllipse(QPointF(x, y), 1.5, 1.5);
    }

    const GripHost *host = nullptr;
    const QString pane;
    bool locked = false;
    QString pressed;
    QPoint origin;
    QWidget *source = nullptr;
    DropMarker *marker = nullptr;
    TabActivation activation;
    GripDrop drop;
};
} // namespace

QToolButton *makeGrip(const QString &pane)
{
    return new Grip(pane);
}

void placeGrip(QToolButton *grip, const GripHost *host)
{
    static_cast<Grip *>(grip)->place(host);
}

void lockGrip(QToolButton *grip, bool locked)
{
    static_cast<Grip *>(grip)->lock(locked);
}
