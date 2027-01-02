#include "zoom_cue.h"
#include "scene.h"

#include <QApplication>
#include <QEvent>
#include <QPainter>

void ZoomShape::play(QVariantAnimation &clock, bool subtle)
{
    clock.setDuration(subtle ? 95 : 230);
    clock.setStartValue(0.);
    clock.setEndValue(1.);
    clock.setEasingCurve(subtle ? QEasingCurve::Linear : QEasingCurve::InOutCubic);
    clock.start();
}

QRegion ZoomShape::corners(double phase) const
{
    const auto at = [this, phase](QPoint from, QPoint to) {
        return subtle ? to : (QPointF(from) + QPointF(to - from) * phase).toPoint();
    };
    const QRect bounds(at(before.topLeft(), after.topLeft()), at(before.bottomRight(), after.bottomRight()));
    const int arm = qBound(3, qMin(bounds.width(), bounds.height()) / 5, 24);
    QRegion region;
    for (int x : {bounds.left(), bounds.right() - arm + 1}) {
        for (int y : {bounds.top(), bounds.bottom() - arm + 1}) {
            region += QRect(x, y == bounds.top() ? y : y + arm - 2, arm, 2);
            region += QRect(x == bounds.left() ? x : x + arm - 2, y, 2, arm);
        }
    }
    return region;
}

ZoomCue::ZoomCue(QWidget *canvas, DeskScene *scene) : QWidget(canvas)
{
    setObjectName("zoomCue");
    clock.setObjectName("zoomTransition");
    DeskScene::decorate(this);
    hide();
    connect(scene, &DeskScene::motionChanged, this, &ZoomCue::settle);
    connect(&clock, &QVariantAnimation::valueChanged, this, &ZoomCue::advance);
    connect(&clock, &QVariantAnimation::finished, this, &ZoomCue::settle);
}

void ZoomCue::reflect(const ZoomShape &next)
{
    shape = next;
    setGeometry(parentWidget()->rect());
    raise();
    ZoomShape::play(clock, shape.subtle);
    advance();
    show();
    qApp->installEventFilter(this);
}

void ZoomCue::advance()
{
    const auto phase = clock.currentValue().toDouble();
    if (!shape.subtle || isHidden()) setMask(shape.corners(phase));
    update(mask());
}

void ZoomCue::settle()
{
    if (isHidden()) return;
    qApp->removeEventFilter(this);
    clock.stop();
    hide();
}

void ZoomCue::hideEvent(QHideEvent *)
{
    // Hiding an ancestor must not resume this transition on a later visit.
    settle();
}

bool ZoomCue::eventFilter(QObject *object, QEvent *event)
{
    // Observe only while the cue is on screen. Never consume the gesture.
    switch (event->type()) {
    case QEvent::KeyPress:
    case QEvent::MouseButtonPress:
    case QEvent::Wheel:
    case QEvent::TouchBegin:
    case QEvent::InputMethod:
    case QEvent::FocusOut:
    case QEvent::WindowDeactivate:
    case QEvent::ScreenChangeInternal:
    case QEvent::LayoutDirectionChange:
#if QT_VERSION >= QT_VERSION_CHECK(6, 6, 0)
    case QEvent::DevicePixelRatioChange:
#endif
        settle();
        break;
    case QEvent::Move:
    case QEvent::Resize:
        if (object == parentWidget() || object == window()) settle();
        break;
    default: break;
    }
    return false;
}

void ZoomCue::paintEvent(QPaintEvent *)
{
    QPainter p(this);
    p.setOpacity(1. - double(clock.currentTime()) / clock.duration());
    p.fillRect(rect(), palette().link());
}
