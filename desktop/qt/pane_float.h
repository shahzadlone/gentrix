#pragma once

#include <QPointer>
#include <QWidget>
#include <functional>
#include <optional>

class QMenu;
class QToolButton;

struct FloatPlacement {
    enum class Snap { Free, Left, Right, Top, Bottom, First, Middle, Last };
    QRect free;
    Snap snap = Snap::Free;
};

class PaneFloat final : public QWidget {
public:
    PaneFloat(QWidget *canvas, QWidget *pane, int index, std::function<void()> dock, std::function<void()> zoom);
    void dock();
    void project(bool visible, bool maximized, bool zoomed);
    void focusHandle();
    QWidget *slot() const { return anchor; }
    FloatPlacement placement() const { return drag ? drag->prior : preferred; }
    void restorePlacement(FloatPlacement prior) { preferred = prior; }

private:
    void paintEvent(QPaintEvent *) override;
    bool eventFilter(QObject *, QEvent *) override;
    void resizeEvent(QResizeEvent *) override;
    void change(QRect from, Qt::Edges edges, QPoint delta);
    void cancel();
    Qt::Edges edgesAt(QPoint p) const;
    QRect bounded(QRect box) const;
    using Snap = FloatPlacement::Snap;
    QRect region(Snap snap) const;
    void place();
    void chooseSnap();
    void closeChoices();

    QWidget *pane, *anchor;
    QToolButton *handle, *corner, *zoomButton, *snapButton;
    QPointer<QMenu> choices;
    QSize offered;
    FloatPlacement preferred;
    bool full = false;
    struct Drag {
        QPoint origin;
        QRect start;
        QSize room;
        FloatPlacement prior;
        Qt::Edges edges;
    };
    std::optional<Drag> drag;
};
