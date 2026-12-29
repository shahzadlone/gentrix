#include "colors.h"
#include "rearrange.h"

#include <QApplication>
#include <QKeyEvent>
#include <QLabel>
#include <QMouseEvent>
#include <QPainter>
#include <QToolButton>
#include <utility>

namespace {
struct Drop {
    QString pane, side;
    QRect cell;
    bool operator==(const Drop &) const = default;
};

// Use implicit mouse capture on the grip, never a drag payload that can
// escape to another window, text editor or terminal.
class Grip final : public QToolButton {
public:
    Grip(QWidget *page, const QString &pane, const QString &revision,
         const QHash<QString, QWidget *> &leaves, std::function<void(QStringList)> commit)
        : QToolButton(page), page(page), pane(pane), revision(revision), leaves(leaves), commit(std::move(commit))
    {
        setObjectName("paneGrip");
        setAccessibleName("Arrange pane " + pane);
        setToolTip("Click to arrange · Drag to another pane's center to swap, or an edge to place · Esc cancels");
        setFocusPolicy(Qt::StrongFocus);
        setFixedSize(26, 34);
        setCursor(Qt::OpenHandCursor);
    }

private:
    QRect bounds(QWidget *leaf) const { return QRect(leaf->mapTo(page, QPoint()), leaf->size()); }

    Drop hit(QPoint global) const
    {
        const auto point = page->mapFromGlobal(global);
        auto *leaf = page->childAt(point);
        while (leaf && leaf != page && leaves.value(leaf->objectName()) != leaf)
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
        return {leaf->objectName(), side, cell};
    }

    void cancel()
    {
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
        switch (event->type()) {
        case QEvent::WindowDeactivate:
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
        if (event->button() != Qt::LeftButton) {
            cancel();
            return;
        }
        setFocus(Qt::MouseFocusReason);
        pressed = revision;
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
            source = new QWidget(page);
            source->setAttribute(Qt::WA_TransparentForMouseEvents);
            source->setObjectName("dragSource");
            deskStyle(source, "#dragSource { background: transparent; border: 2px dashed palette(window-text); }");
            source->setGeometry(bounds(leaves.value(pane)));
            source->show();
            marker = new QLabel(page);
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
        if (drop.pane.isEmpty()) {
            marker->hide();
            return;
        }
        marker->setText(drop.side.isEmpty() ? "Swap panes" : "Place " + drop.side);
        marker->setGeometry(drop.cell);
        marker->show();
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (pressed.isEmpty() || event->button() != Qt::LeftButton)
            return;
        const bool open = !marker && rect().contains(event->position().toPoint());
        QStringList args;
        if (marker && !drop.pane.isEmpty() && pressed == revision && hit(event->globalPosition().toPoint()) == drop) {
            args = {"arrange", page->objectName(), pressed};
            if (drop.side.isEmpty())
                args << "swap" << pane << drop.pane;
            else
                args << "place" << pane << drop.side << drop.pane;
        }
        cancel();
        if (open) {
            click();
        } else {
            leaves.value(pane)->setFocus();
            if (!args.isEmpty())
                commit(std::move(args));
        }
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (event->key() == Qt::Key_Escape) {
            cancel();
            leaves.value(pane)->setFocus();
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

    QWidget *page;
    const QString pane;
    const QString &revision;
    const QHash<QString, QWidget *> &leaves;
    std::function<void(QStringList)> commit;
    QString pressed;
    QPoint origin;
    QWidget *source = nullptr;
    QLabel *marker = nullptr;
    Drop drop;
};
} // namespace

QToolButton *makeGrip(QWidget *page, const QString &pane, const QString &revision,
                      const QHash<QString, QWidget *> &leaves, std::function<void(QStringList)> commit)
{
    return new Grip(page, pane, revision, leaves, std::move(commit));
}
