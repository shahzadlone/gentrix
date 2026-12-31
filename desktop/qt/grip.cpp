#include "colors.h"
#include "rearrange.h"
#include "tab_button.h"

#include <QApplication>
#include <QKeyEvent>
#include <QLabel>
#include <QMouseEvent>
#include <QPainter>
#include <QPaintEvent>
#include <QToolButton>
#include <utility>

namespace {
struct Drop {
    QString pane, side;
    QRect cell;
    QString tab;
    bool operator==(const Drop &) const = default;
};

// show() and setGeometry() can both precede the next paint. A release
// during that interval must not commit the newly computed drop.
class DropMarker final : public QLabel {
public:
    using QLabel::QLabel;
    bool painted = false;

    void paintEvent(QPaintEvent *event) override
    {
        QLabel::paintEvent(event);
        if (event->region().contains(rect().center())) painted = true;
    }
};

// Use implicit mouse capture on the grip, never a drag payload that can
// escape to another window, text editor or terminal.
class Grip final : public QToolButton {
public:
    explicit Grip(const QString &pane) : pane(pane)
    {
        setObjectName("paneGrip");
        setAccessibleName("Arrange pane " + pane);
        setToolTip("Drag to a pane to swap or place · Drop on another tab to review a move · Esc cancels");
        setFocusPolicy(Qt::StrongFocus);
        setFixedSize(26, 34);
        setCursor(Qt::OpenHandCursor);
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

    Drop hit(QPoint global) const
    {
        auto *page = host->page;
        const auto point = page->mapFromGlobal(global);
        if (!page->rect().contains(point)) {
            auto *top = page->window();
            auto *over = dynamic_cast<TabButton *>(top->childAt(top->mapFromGlobal(global)));
            if (over && over->id != page->objectName())
                return {{}, {}, QRect(over->mapTo(top, QPoint()), over->size()), over->id};
            return {};
        }
        auto *leaf = page->childAt(point);
        while (leaf && leaf != page && host->leaves.value(leaf->objectName()) != leaf)
            leaf = leaf->parentWidget();
        if (!leaf || leaf == page || leaf->objectName() == pane)
            return {};
        auto cell = bounds(leaf);
        const double x = double(point.x() - cell.x()) / cell.width();
        const double y = double(point.y() - cell.y()) / cell.height();
        const double dx = qMin(x, 1 - x), dy = qMin(y, 1 - y);
        QString side;
        if (qMin(dx, dy) < 0.25) {
            if (dx < dy) {
                side = x < 0.5 ? "left" : "right";
                cell.setWidth(cell.width() / 2);
                if (x >= 0.5)
                    cell.translate(cell.width(), 0);
            } else {
                side = y < 0.5 ? "above" : "below";
                cell.setHeight(cell.height() / 2);
                if (y >= 0.5)
                    cell.translate(0, cell.height());
            }
        }
        return {leaf->objectName(), side, cell.translated(page->mapTo(page->window(), QPoint())), {}};
    }

    void cancel()
    {
        activation.cancel();
        if (pressed.isEmpty())
            return;
        pressed.clear();
        setDown(false);
        setCursor(Qt::OpenHandCursor);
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
            marker = new DropMarker(page->window());
            marker->setObjectName("dropCell");
            marker->setAttribute(Qt::WA_TransparentForMouseEvents);
            marker->setAlignment(Qt::AlignCenter);
            const auto fill = page->palette().color(QPalette::AlternateBase);
            deskStyle(marker, QString("#dropCell { background: rgba(%1, %2, %3, 210); border: 2px solid palette(bright-text); color: palette(window-text); font-weight: 600; }")
                                      .arg(fill.red()).arg(fill.green()).arg(fill.blue()));
        }
        const auto next = hit(pos);
        if (next == drop)
            return;
        drop = next;
        marker->painted = false;
        if (drop.cell.isEmpty()) {
            marker->hide();
            return;
        }
        marker->setText(!drop.tab.isEmpty() ? "Review move" : drop.side.isEmpty() ? "Swap panes" : "Place " + drop.side);
        marker->setGeometry(drop.cell);
        marker->show();
        marker->update();
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (pressed.isEmpty() || event->button() != Qt::LeftButton)
            return;
        const bool current = !event->buttons() && pressed == host->revision;
        const bool open = current && !marker && rect().contains(event->position().toPoint());
        QStringList args;
        const bool confirmed = current && marker && marker->painted && marker->isVisible() &&
                               hit(event->globalPosition().toPoint()) == drop;
        const auto tab = confirmed ? drop.tab : QString();
        if (confirmed && !drop.pane.isEmpty()) {
            args = {"arrange", host->page->objectName(), pressed};
            if (drop.side.isEmpty())
                args << "swap" << pane << drop.pane;
            else
                args << "place" << pane << drop.side << drop.pane;
        }
        cancel();
        if (open) {
            click();
        } else {
            host->leaves.value(pane)->setFocus();
            if (!tab.isEmpty())
                host->transfer(pane, tab);
            else if (!args.isEmpty())
                host->commit(std::move(args));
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
        p.setPen(Qt::NoPen);
        p.setBrush(palette().color(isEnabled() ? QPalette::ButtonText : QPalette::Shadow));
        for (int x : {10, 16})
            for (int y : {11, 17, 23})
                p.drawEllipse(QPointF(x, y), 1.5, 1.5);
    }

    const GripHost *host = nullptr;
    const QString pane;
    QString pressed;
    QPoint origin;
    QWidget *source = nullptr;
    DropMarker *marker = nullptr;
    TabActivation activation;
    Drop drop;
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
