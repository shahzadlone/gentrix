#pragma once

#include <QWidget>
#include <functional>
#include <optional>

class QToolButton;

class PaneFloat final : public QWidget {
public:
    PaneFloat(QWidget *canvas, QWidget *pane, int index, std::function<void()> dock, std::function<void()> zoom);
    void dock();
    void project(bool visible, bool maximized, bool zoomed);
    void focusHandle();
    QWidget *slot() const { return anchor; }
    QRect bounds() const { return preferred; }
    void restoreBounds(QRect bounds) { preferred = bounds; }

private:
    void paintEvent(QPaintEvent *) override;
    bool eventFilter(QObject *, QEvent *) override;
    void resizeEvent(QResizeEvent *) override;
    void change(QRect from, Qt::Edges edges, QPoint delta);
    void cancel();
    Qt::Edges edgesAt(QPoint p) const;
    QRect bounded(QRect box) const;

    QWidget *pane, *anchor;
    QToolButton *handle, *corner, *zoomButton;
    QRect preferred;
    bool full = false;
    struct Drag {
        QPoint origin;
        QRect start, prior;
        Qt::Edges edges;
    };
    std::optional<Drag> drag;
};
