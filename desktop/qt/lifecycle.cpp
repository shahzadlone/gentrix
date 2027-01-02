#include "lifecycle.h"
#include "recovery.h"
#include "announce.h"
#include "scene.h"

#include <QEvent>
#include <QHash>
#include <QLabel>
#include <QPainter>
#include <QPainterPath>
#include <QPushButton>
#include <QUuid>
#include <cmath>
#include <limits>
#include <utility>

LayoutRequest LayoutRequest::address(QStringList &args, const QJsonObject &owner)
{
    const auto &command = args.first();
    // Pane transfer review already supplied both its identity and owner.
    if (command == "move-pane") return {args.last(), "Move pane"};
    const bool group = command == "park-tabs";
    QString action;
    if (group || command == "park") action = "Park";
    else if (command == "recover") action = "Recover";
    else if (command == "arrange") action = "Arrange · " + args[3];
    else return {};
    // Undo and redo name an earlier edit. This application is a different
    // operation, including when the earlier edit originated in this window.
    const auto operation = QUuid::createUuid().toString(QUuid::Id128);
    const int at = group ? 6 : 3;
    args.insert(at, "--operation");
    args.insert(at + 1, operation);
    // The picker pins its preview. Direct grip drops have no CLI preview.
    if (!group && !args.contains("--instance"))
        args << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
    return {operation, action};
}

bool LayoutRequest::arrangementAccepted(const QStringList &args, const QJsonObject &owner, const QJsonObject &result)
{
    const auto revision = args[2].toULongLong();
    if (!revision || revision == std::numeric_limits<quint64>::max()) return false;
    const QJsonObject changed{{"instance", owner}, {"tab", args[1]}, {"revision", QString::number(revision + 1)},
                              {"hold", QJsonValue::Null}};
    return result.size() == 1 && result["changed"] == changed;
}

HoldReceipt HoldReceipt::read(const QStringList &args, const QString &op,
                              const QJsonObject &result, const QJsonObject &before)
{
    const bool group = args.first() == "park-tabs";
    const bool recovering = args.first() == "recover";
    const auto change = result[group ? "parked_tabs" : "changed"].toObject();
    const auto held = change["hold"];
    if (result.size() != 1 || change["instance"] != before["instance"] || change.contains("stops") ||
        change.contains("closed") || change.contains("destination") || (recovering ? !held.isNull() : held.toObject()["operation"] != op))
        return {};
    if (!recovering) {
        const auto seconds = held.toObject()["seconds"];
        if (args[5] == "unlimited" ? !seconds.isNull() : seconds.toInt() != args[5].toInt()) return {};
    }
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
    const double start = reverse ? shape.folded : recover ? 1. : 0.;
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
    announce(label, summary);

    const auto motion = scene->effectiveMotion();
    shape.target = recover ? priorAnchor : anchor();
    if (motion == "Still" || shape.target.isEmpty())
        return;
    returning = recover;
    const bool subtle = motion == "Subtle";
    tab = receipt.tab();
    hold = receipt.holdId;
    // Never portray a background tab or a batch as the current terminal.
    // Those changes light the real shelf count without travelling.
    if (!subtle && count == 1)
        shape.regions = cells;
    shape.full = QRectF(pages->mapTo(window(), QPoint()), pages->size());
    setGeometry(window()->rect());
    raise();
    show();
    shape.play(animation, subtle, recover, start);
    advance();
}

void ShelfMotion::settle()
{
    animation.stop();
    hide();
    shape = {};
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

void DividerShape::play(QVariantAnimation &clock, bool subtle)
{
    clock.setDuration(subtle ? 95 : 360);
    clock.setStartValue(0.);
    clock.setEndValue(1.);
    clock.setEasingCurve(subtle ? QEasingCurve::Linear : QEasingCurve::InOutCubic);
    clock.start();
}

void DividerShape::paint(QPainter &p, const QPalette &colors, double phase, bool subtle) const
{
    p.save();
    if (subtle) {
        p.setOpacity(.5 + .5 * phase);
        phase = 1.;
    }
    const auto point = [phase](QPointF a, QPointF b) { return a + (b - a) * phase; };
    for (const auto &tile : tiles) {
        const QRectF cell(point(tile.before.topLeft(), tile.after.topLeft()),
                          point(tile.before.bottomRight(), tile.after.bottomRight()));
        if (cell.width() > 2 && cell.height() > 2)
            p.fillRect(cell.adjusted(1, 1, -1, -1), tile.active ? colors.link() : colors.shadow());
    }
    if (!beforeLine.isNull()) {
        p.setPen(QPen(colors.linkVisited().color(), 2));
        p.drawLine(point(beforeLine.p1(), afterLine.p1()), point(beforeLine.p2(), afterLine.p2()));
    }
    p.restore();
}

void playRemoval(QVariantAnimation &clock, bool subtle)
{
    clock.setDuration(subtle ? 95 : 260);
    clock.setStartValue(0.);
    clock.setEndValue(1.);
    clock.setEasingCurve(QEasingCurve::Linear);
    clock.start();
}

void paintRemoval(QPainter &p, const QRectF &tile, const QColor &ink, double phase, bool subtle)
{
    if (tile.isEmpty() || phase >= 1.) return;
    p.save();
    p.setClipRect(tile, Qt::IntersectClip);
    if (subtle || phase <= 0.) {
        p.setOpacity(1. - phase);
        p.fillRect(tile, ink);
    } else {
        // Short strips recede inside the affected cell. Nothing travels to
        // the shelf and no pixels from the underlying terminal are sampled.
        for (int i = 0; i < 12; ++i) {
            const auto width = tile.width() * (1. - qBound(0., phase * 1.4 - (i * 7 % 12) / 30., 1.));
            const auto dy = tile.height() / 12.;
            p.fillRect(QRectF(tile.x(), tile.y() + i * dy, width, dy), ink);
        }
    }
    p.restore();
}

void playRowAccent(QVariantAnimation &clock, bool subtle)
{
    clock.setDuration(subtle ? 95 : 230);
    clock.setStartValue(0.);
    clock.setEndValue(1.);
    clock.setEasingCurve(QEasingCurve::Linear);
    clock.start();
}

void paintQuestionPulse(QPainter &p, const QRect &badge, const QColor &ink, double phase, bool subtle)
{
    // The count, focus border and hit target stay still. Paint only inside
    // the padding, once per grouped summary rather than per question.
    p.setRenderHint(QPainter::Antialiasing);
    p.setBrush(Qt::NoBrush);
    p.setPen(QPen(ink, 2));
    p.setOpacity(subtle ? 1. - phase : 4. * phase * (1. - phase));
    p.drawRoundedRect(QRectF(badge).adjusted(3, 3, -3, -3), 4, 4);
}

void paintSpaceEntry(QPainter &p, const QRect &row, const QColor &ink, double phase, bool subtle, bool rtl)
{
    // Stay in the row padding. The real focus outline and label never move.
    auto line = QRectF(row).adjusted(7, row.height() - 5, -7, -3);
    if (line.isEmpty()) return;
    if (!subtle) {
        const auto tail = line.width() * (1. - phase) * (1. - phase);
        line.adjust(rtl ? tail : 0., 0., rtl ? 0. : -tail, 0.);
    }
    p.setOpacity(1. - phase * phase);
    p.fillRect(line, ink);
}

void ShelfShape::play(QVariantAnimation &clock, bool subtle, bool returning, double start) const
{
    clock.setEasingCurve(QEasingCurve::InOutCubic);
    clock.setDuration(subtle ? 95 : regions.isEmpty() ? 210 : qMax(95, qRound(380 * (returning ? start : 1.))));
    clock.setStartValue(start);
    clock.setEndValue(returning ? 0. : 1.);
    clock.start();
}

QRectF ShelfShape::bounds() const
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
    if ((!returning && shape.target != anchor()) ||
        (!shape.regions.isEmpty() && shape.full != QRectF(pages->mapTo(window(), QPoint()), pages->size()))) {
        settle();
        return;
    }
    shape.folded = animation.currentValue().toDouble();
    const auto next = shape.bounds().toAlignedRect().adjusted(-4, -4, 4, 4);
    update(QRegion(damage) | next | shape.target.toAlignedRect().adjusted(-4, -4, 4, 4));
    damage = next;
}

void ShelfMotion::paintEvent(QPaintEvent *)
{
    QPainter p(this);
    shape.paint(p, palette().link().color(), double(animation.currentTime()) / animation.duration());
}

void ShelfShape::paint(QPainter &p, const QColor &ink, double t) const
{
    p.setRenderHint(QPainter::Antialiasing);
    if (!regions.isEmpty()) {
        // All splits share one transform so their edges stay together.
        const auto area = bounds();
        const double bend = folded * (1. - folded) * 2.8;
        const double facing = target.center().x() > full.center().x() ? 1. : 0.;
        const auto point = [&](double x, double y) {
            const double u = x + (facing - x) * bend * (1. - y) * (1. - y);
            return QPointF(area.left() + u * area.width(), area.top() + y * area.height());
        };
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
