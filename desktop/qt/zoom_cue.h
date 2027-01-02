#pragma once

#include <QRegion>
#include <QVariantAnimation>
#include <QWidget>

class DeskScene;

// Only the four corners travel. Neither the animation nor its damage region
// needs a terminal frame, a widget snapshot or even a pane identifier.
struct ZoomShape {
    QRect before, after;
    bool subtle;

    static void play(QVariantAnimation &clock, bool subtle);
    QRegion corners(double phase) const;
};

class ZoomCue final : public QWidget {
public:
    ZoomCue(QWidget *canvas, DeskScene *scene);
    void reflect(const ZoomShape &shape);
    void settle();

private:
    bool eventFilter(QObject *object, QEvent *event) override;
    void hideEvent(QHideEvent *) override;
    void paintEvent(QPaintEvent *) override;
    void advance();

    ZoomShape shape;
    QVariantAnimation clock{this};
};
