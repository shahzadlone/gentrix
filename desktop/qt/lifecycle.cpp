#include "lifecycle.h"
#include "scene.h"

#include <QAccessible>
#include <QEvent>
#include <QHash>
#include <QJsonDocument>
#include <QLabel>
#include <QPainter>
#include <QPainterPath>
#include <QPushButton>
#include <QUuid>
#include <cmath>
#include <limits>
#include <utility>

QString HoldReceipt::address(QStringList &args)
{
    const bool group = args.first() == "park-tabs";
    if (!group && args.first() != "park" && args.first() != "recover")
        return {};
    const auto operation = QUuid::createUuid().toString(QUuid::Id128);
    const int at = group ? 6 : 3;
    args.insert(at, "--operation");
    args.insert(at + 1, operation);
    return operation;
}

HoldReceipt HoldReceipt::read(const QStringList &args, const QString &op,
                              const QByteArray &output, const QJsonObject &before)
{
    const bool group = args.first() == "park-tabs";
    const bool recovering = args.first() == "recover";
    const auto result = QJsonDocument::fromJson(output).object();
    const auto change = result[group ? "parked_tabs" : "changed"].toObject();
    const auto held = change["hold"];
    if (result.size() != 1 || change["instance"] != before["instance"] || change.contains("stops") ||
        change.contains("destination") || (recovering ? !held.isNull() : held.toObject()["operation"] != op))
        return {};
    const auto versions = group ? change["tabs"].toArray() : QJsonArray{change};
    if (group && (versions.size() < 2 || args.size() != 8 + 2 * versions.size() || change["source"] != args[3] ||
                  change["layout"] != QString::number(args[4].toULongLong() + versions.size())))
        return {};
    for (int i = 0; i < versions.size(); ++i) {
        const int at = group ? 8 + 2 * i : 1;
        const auto member = versions.at(i).toObject();
        const auto revision = args[at + 1].toULongLong();
        if (!revision || revision == std::numeric_limits<quint64>::max() || member["tab"] != args[at] ||
            member["revision"] != QString::number(revision + 1))
            return {};
    }
    return {op, recovering ? args[5] : op, versions, held, recovering};
}

bool HoldReceipt::matches(const QJsonObject &before, const QJsonObject &live) const
{
    if (operation.isEmpty() || live["instance"] != before["instance"] || live["space"] != before["space"])
        return false;
    QHash<QString, QJsonObject> prior;
    for (const auto &entry : before["tabs"].toArray()) {
        const auto tab = entry.toObject();
        prior.insert(tab["id"].toString(), tab);
    }
    QHash<QString, QString> pending;
    for (const auto &entry : versions) {
        const auto member = entry.toObject();
        pending.insert(member["tab"].toString(), member["revision"].toString());
    }
    for (const auto &entry : live["tabs"].toArray()) {
        const auto tab = entry.toObject();
        const auto id = tab["id"].toString();
        const auto revision = pending.take(id);
        if (revision.isEmpty())
            continue;
        const auto old = prior.value(id);
        if (tab["revision"] != revision || tab["hold"] != hold || tab.contains("end") ||
            old["revision"].toString().toULongLong() + 1 != revision.toULongLong() ||
            old["hold"].isObject() != recovering || (recovering && old["hold"].toObject()["operation"] != holdId) ||
            tab["space"] != old["space"] ||
            tab["root"] != old["root"] || tab["splits"] != old["splits"])
            return false;
    }
    return pending.isEmpty();
}

ShelfMotion::ShelfMotion(QWidget *desk, QWidget *pages, QPushButton *shelf, QLabel *footer)
    : QWidget(desk), pages(pages), shelf(shelf), scene(desk->findChild<DeskScene *>("deskScene")),
      label(new QLabel(footer)), animation(this)
{
    setObjectName("shelfMotion");
    DeskScene::decorate(this);
    hide();
    label->setObjectName("shelfReceipt");
    label->setTextFormat(Qt::PlainText);
    label->setAutoFillBackground(true);
    label->setAttribute(Qt::WA_TransparentForMouseEvents);
    label->hide();
    footer->installEventFilter(this);
    desk->installEventFilter(this);
    clear.setSingleShot(true);
    connect(&clear, &QTimer::timeout, label, &QLabel::hide);
    connect(scene, &DeskScene::motionChanged, this, &ShelfMotion::settle);
    connect(&animation, &QVariantAnimation::valueChanged, this, &ShelfMotion::advance);
    connect(&animation, &QVariantAnimation::finished, this, &ShelfMotion::settle);
}

QRect ShelfMotion::anchor() const
{
    if (!shelf->isVisible() || shelf->window() != window() || shelf->visibleRegion().isEmpty())
        return {};
    const QRect rect(shelf->mapTo(window(), QPoint()), shelf->size());
    return window()->rect().contains(rect) ? rect : QRect();
}

void ShelfMotion::positionLabel()
{
    label->setGeometry(label->parentWidget()->rect());
    label->setText(label->fontMetrics().elidedText(label->accessibleName(), Qt::ElideRight, label->width()));
}

void ShelfMotion::reflect(const HoldReceipt &receipt, const QRect &priorAnchor, const QList<QRectF> &cells)
{
    const bool recover = receipt.recovering;
    const bool reverse = recover && !returning && isVisible() && tab == receipt.tab() && hold == receipt.holdId;
    const double start = reverse ? folded : recover ? 1. : 0.;
    settle();
    if (!window()->isVisible() || window()->isMinimized())
        return;
    const auto count = receipt.versions.size();
    const QString summary = recover ? "Recovered tab " + receipt.tab().left(8) :
        count == 1 ? "Parked tab " + receipt.tab().left(8) : QString("Parked %1 tabs").arg(count);
    label->setAccessibleName(summary + "  ·  Operation " + receipt.operation);
    positionLabel();
    label->show();
    clear.start(5000);
    QAccessibleEvent alert(label, QAccessible::Alert);
    QAccessible::updateAccessibility(&alert);

    const auto motion = scene->effectiveMotion();
    target = recover ? priorAnchor : anchor();
    if (motion == "Still" || target.isEmpty())
        return;
    returning = recover;
    subtle = motion == "Subtle";
    tab = receipt.tab();
    hold = receipt.holdId;
    // Never portray a background tab or a batch as the current terminal.
    // Those changes light the real shelf count without travelling.
    if (!subtle && count == 1)
        regions = cells;
    full = QRectF(pages->mapTo(window(), QPoint()), pages->size());
    setGeometry(window()->rect());
    raise();
    animation.setEasingCurve(QEasingCurve::InOutCubic);
    animation.setDuration(subtle ? 95 : regions.isEmpty() ? 210 : qMax(95, qRound(380 * (recover ? start : 1.))));
    animation.setStartValue(start);
    animation.setEndValue(recover ? 0. : 1.);
    show();
    animation.start();
    advance();
}

void ShelfMotion::settle()
{
    animation.stop();
    hide();
    regions.clear();
    tab.clear();
    hold.clear();
    damage = {};
}

void ShelfMotion::dismiss()
{
    if (isHidden() && !clear.isActive())
        return;
    settle();
    clear.stop();
    label->hide();
}

bool ShelfMotion::eventFilter(QObject *object, QEvent *event)
{
    if (object == window()) {
        switch (event->type()) {
        case QEvent::Hide:
        case QEvent::Close:
            dismiss();
            break;
        case QEvent::WindowStateChange:
            if (window()->isMinimized())
                dismiss();
            break;
        case QEvent::Resize:
        case QEvent::ScreenChangeInternal:
            settle();
            break;
        default: break;
        }
    } else if (event->type() == QEvent::Resize && label->isVisible()) {
        positionLabel();
    }
    return false;
}

QRectF ShelfMotion::bounds() const
{
    if (regions.isEmpty())
        return target;
    const auto center = full.center() * (1. - folded) + target.center() * folded;
    const QSizeF size = full.size() * (1. - folded) + target.size() * folded;
    return {center - QPointF(size.width(), size.height()) / 2, size};
}

void ShelfMotion::advance()
{
    if (!isVisible())
        return;
    if ((!returning && target != anchor()) ||
        (!regions.isEmpty() && full != QRectF(pages->mapTo(window(), QPoint()), pages->size()))) {
        settle();
        return;
    }
    folded = animation.currentValue().toDouble();
    const auto next = bounds().toAlignedRect().adjusted(-4, -4, 4, 4);
    update(QRegion(damage) | next | target.toAlignedRect().adjusted(-4, -4, 4, 4));
    damage = next;
}

// The edge facing the shelf contracts first. Every split uses the same
// continuous transform, so shared edges never separate during the fold.
QPointF ShelfMotion::point(double x, double y) const
{
    const auto area = bounds();
    const double bend = folded * (1. - folded) * 2.8;
    const double facing = target.center().x() > full.center().x() ? 1. : 0.;
    const double u = x + (facing - x) * bend * (1. - y) * (1. - y);
    return {area.left() + u * area.width(), area.top() + y * area.height()};
}

void ShelfMotion::paintEvent(QPaintEvent *)
{
    QPainter p(this);
    p.setRenderHint(QPainter::Antialiasing);
    const double t = double(animation.currentTime()) / animation.duration();
    const auto ink = palette().link().color();
    if (!regions.isEmpty()) {
        auto wash = ink;
        wash.setAlpha(24);
        p.setBrush(wash);
        p.setPen(QPen(ink, 1.5));
        p.setOpacity(.7 * qMin(1., folded * 8));
        for (const auto &r : std::as_const(regions)) {
            QPainterPath tile;
            tile.moveTo(point(r.left(), r.top()));
            tile.lineTo(point(r.right(), r.top()));
            const auto edge = [&](double x, double from, double to) {
                const auto end = point(x, to);
                const auto mid = point(x, (from + to) / 2.);
                tile.quadTo(2 * mid - (point(x, from) + end) / 2., end);
            };
            edge(r.right(), r.top(), r.bottom());
            tile.lineTo(point(r.left(), r.bottom()));
            edge(r.left(), r.bottom(), r.top());
            p.drawPath(tile);
        }
    }
    if (regions.isEmpty() || folded > .88) {
        const double strength = regions.isEmpty() ? std::sin(t * 3.14159265) : (folded - .88) / .12;
        p.setOpacity(qBound(0., strength, 1.));
        p.setPen(QPen(ink, 2));
        p.setBrush(Qt::NoBrush);
        p.drawRoundedRect(target.adjusted(-2, -2, 2, 2), 9, 9);
    }
}
