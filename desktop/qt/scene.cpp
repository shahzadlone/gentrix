#include "scene.h"

#include <QAccessibleWidget>
#include <QEvent>
#include <QFontDatabase>
#include <QGuiApplication>
#include <QPainter>
#include <QStyle>
#include <QWindow>
#if QT_VERSION >= QT_VERSION_CHECK(6, 12, 0)
#include <QAccessibilityHints>
#include <QStyleHints>
#endif
#include <algorithm>
#include <cmath>

namespace {

class Decoration final : public QAccessibleWidget {
public:
    explicit Decoration(QWidget *widget) : QAccessibleWidget(widget, QAccessible::NoRole) {}
    QRect rect() const override { return {}; }
    QAccessible::State state() const override
    {
        QAccessible::State state;
        state.invisible = true;
        return state;
    }
};

bool reducedMotion(const QWidget *widget)
{
    if (qEnvironmentVariableIntValue("GENTRIX_REDUCE_MOTION") == 1)
        return true;
#if QT_VERSION >= QT_VERSION_CHECK(6, 12, 0)
    if (QGuiApplication::styleHints()->accessibility()->motionPreference() == Qt::MotionPreference::ReducedMotion)
        return true;
#endif
    // A zero duration disables animations. UI_General, in contrast, defaults
    // to false even on platforms without an effects preference (e.g. offscreen).
    return widget->style()->styleHint(QStyle::SH_Widget_Animation_Duration, nullptr, widget) == 0;
}

// Repeat the study's seed on every frame: position is a function of time,
// not of repaint frequency, palette changes or the length of a pause.
struct Seed {
    quint32 n = 42;
    double next()
    {
        n = 1664525u * n + 1013904223u;
        return n / 4294967296.;
    }
};

constexpr int cell = 16;
constexpr int fieldLimit = 2048;

QImage matrixStrips(const QColor &accent, const QColor &secondary)
{
    const auto glyphs = QStringLiteral("0101ABCDEF23456789{}[]+*=/<>:;");
    QImage strips(16 * cell, 16 * cell, QImage::Format_ARGB32_Premultiplied);
    strips.fill(Qt::transparent);
    QPainter ink(&strips);
    auto font = QFontDatabase::systemFont(QFontDatabase::FixedFont);
    font.setPixelSize(cell - 2);
    ink.setFont(font);
    Seed random;
    for (int x = 0; x < strips.width(); x += cell) {
        const int length = 7 + int(random.next() * 10);
        for (int i = 0; i < length; ++i) {
            ink.setOpacity(std::pow(1. - double(i) / length, 1.4));
            ink.setPen(i < 2 ? secondary : accent);
            ink.drawText(x, strips.height() - (i + 1) * cell, cell, cell, Qt::AlignCenter,
                         QString(glyphs.at(int(random.next() * glyphs.size()))));
        }
    }
    ink.end();
    return strips;
}

void matrix(QPainter &p, int w, int h, const QImage &strips, double time)
{
    Seed random;
    for (int x = 0; x < w; x += 28) {
        const int pitch = cell * (20 + int(random.next() * 12));
        const int left = x + int(random.next() * 9);
        const double top = random.next() * pitch;
        const int strip = int(random.next() * 16) * cell;
        const double speed = (1 + random.next() * 1.6) * cell;
        const int head = int(std::fmod(top + time * speed, pitch));
        for (int y = head - strips.height(); y < h; y += pitch)
            p.drawImage(left, y, strips, strip, 0, cell, strips.height());
    }
}

void aurora(QPainter &p, int w, int h, const QColor &accent, const QColor &secondary, double time)
{
    for (int i = 0; i < 3; ++i) {
        auto color = i == 1 ? secondary : accent;
        QLinearGradient gradient(0, -.56 * h, 0, .18 * h);
        color.setAlpha(0);
        gradient.setColorAt(0, color);
        gradient.setColorAt(1, color);
        color.setAlpha(0x44);
        gradient.setColorAt(.55, color);
        color.setAlpha(0xbb);
        gradient.setColorAt(.75, color);
        const QBrush band(gradient);
        const double phase = time * .18 + i * 2;
        for (int x = 0; x < w; ++x) {
            const double u = double(x) / w;
            const double y = .26 + i * .34 + .17 * std::sin(u * 6 + phase) + .055 * std::sin(u * 13 - phase);
            p.setTransform(QTransform::fromTranslate(x, y * h));
            p.fillRect(QRectF(0, -.56 * h, 1, .74 * h), band);
        }
    }
}

void constellation(QPainter &p, int w, int h, const QColor &accent, const QColor &secondary, double time)
{
    constexpr int gap = 110;
    QPointF row[(fieldLimit + gap - 1) / gap + 1];
    Seed random;
    p.setBrush(secondary);
    // Keep only the previous row; each star checks at most three neighbors.
    for (int y = 0; y < h + gap; y += gap) {
        QPointF diagonal;
        for (int col = 0; col * gap < w + gap; ++col) {
            const double left = (col + random.next() - .5) * gap;
            const double top = y + (random.next() - .5) * gap;
            const double phase = random.next() * 6.28;
            const double radius = .8 + random.next() * 1.8;
            const QPointF star(left + gap * .18 * std::cos(phase + time * .23),
                               top + gap * .18 * std::sin(phase + time * .31));
            auto join = [&](const QPointF &other) {
                const auto delta = star - other;
                const double d = QPointF::dotProduct(delta, delta) / (gap * gap);
                if (d <= 1.8) {
                    p.setOpacity(.7 - d * .34);
                    p.drawLine(star, other);
                }
            };
            p.setPen(accent);
            if (col)
                join(row[col - 1]);
            if (y)
                join(row[col]);
            if (y && col)
                join(diagonal);
            diagonal = row[col];
            row[col] = star;
            p.setPen(Qt::NoPen);
            p.setOpacity(.8 + .2 * std::sin(phase + time));
            p.drawEllipse(star, radius, radius);
        }
    }
}

void ripples(QPainter &p, int w, int h, const QColor &accent, const QColor &secondary, double time)
{
    constexpr int radius = 235;
    Seed random;
    for (int i = 0; i * radius * radius < w * h; ++i) {
        const QPointF center{random.next() * w, random.next() * h};
        const double phase = random.next();
        const double rate = .05 + random.next() * .06;
        p.setPen(QPen(i % 2 ? secondary : accent, 1.5));
        for (int j = 0; j < 3; ++j) {
            const double t = std::fmod(phase + time * rate + j / 3., 1.);
            p.setOpacity((1 - t) * (1 - t));
            p.drawEllipse(center, t * radius, t * radius);
        }
    }
}

void contours(QPainter &p, int w, int h, const QColor &accent, const QColor &secondary, double time)
{
    const int rows = (h + 24) / 25;
    QPointF ridge[65];
    for (int i = 0; i <= rows; ++i) {
        const double y = double(i) / rows;
        p.setPen(i % 5 ? accent : secondary);
        p.setOpacity(i % 5 ? .55 : 1.);
        for (int j = 0; j <= 64; ++j) {
            const double x = j / 64.;
            const double wave = .09 * std::sin(7 * x + 4 * y + time * .3)
                              + .04 * std::cos(12 * x - 7 * y - time * .15);
            ridge[j] = QPointF(x * w, (y + wave) * h);
        }
        p.drawPolyline(ridge, 65);
    }
}

} // namespace

void DeskScene::decorate(QWidget *surface)
{
    QAccessible::registerAccessibleInterface(new Decoration(surface));
    surface->setAttribute(Qt::WA_TransparentForMouseEvents);
    surface->setFocusPolicy(Qt::NoFocus);
}

DeskScene::DeskScene(QWidget *parent) : QWidget(parent)
{
    decorate(this);
    setObjectName("deskScene");
    setAttribute(Qt::WA_OpaquePaintEvent);
    setGeometry(parent->rect());
    lower();
    parent->installEventFilter(this);
    quiet.setSingleShot(true);
    quiet.setInterval(350);
    connect(&quiet, &QTimer::timeout, this, &DeskScene::syncClock);
    connect(qGuiApp, &QGuiApplication::focusWindowChanged, this, &DeskScene::syncClock);
    timer.setInterval(70);
    connect(&timer, &QTimer::timeout, this, [this] {
        seconds += elapsed.restart() * speed * (motion == "Subtle" ? .00045 : .001);
        dirty = true;
        update();
    });
#if QT_VERSION >= QT_VERSION_CHECK(6, 12, 0)
    connect(QGuiApplication::styleHints()->accessibility(), &QAccessibilityHints::motionPreferenceChanged,
            this, &DeskScene::syncClock);
#endif
    syncClock();
    show();
}

void DeskScene::configure(const QJsonObject &appearance)
{
    const auto family = appearance["font"].toString("bundled-mono-1");
    const int pixels = appearance["size"].toInt(14);
    const int padding = appearance["padding"].toInt(TerminalType::DefaultPadding);
    const auto ligatures = appearance["ligatures"].toString(QStringLiteral("font"));
    if (family != requestedFamily || pixels != requestedSize || ligatures != requestedLigatures) {
        requestedFamily = family;
        requestedLigatures = ligatures;
        requestedSize = pixels;
        resolved = terminalType(appearance);
        emit typeChanged();
    } else if (resolved.padding != padding) {
        resolved.padding = padding;
        emit typeChanged();
    }
    const auto surface = appearance["finish"].toString(QStringLiteral("Outline"));
    if (finish != surface) {
        finish = surface;
        emit finishChanged();
    }
    const auto next = appearance.value("background").toString(QStringLiteral("Matrix"));
    const double strength = qBound(10, appearance.value("intensity").toInt(100), 200) / 100.;
    if (background != next || intensity != strength)
        update();
    if (background != next) {
        background = next;
        dirty = true;
        if (background == "Off")
            frame = {};
        if (background != "Matrix")
            strips = {};
    }
    const bool nextShadow = appearance.value("pointer_shadow").toBool(true);
    const bool nextEcho = appearance.value("caret_echo").toBool(true);
    if (shadow != nextShadow || echo != nextEcho) {
        shadow = nextShadow;
        echo = nextEcho;
        emit tracePolicyChanged();
    }
    preferred = appearance.value("motion").toString(QStringLiteral("Expressive"));
    intensity = strength;
    speed = qBound(10, appearance.value("speed").toInt(100), 200) / 100.;
    syncClock();
}

bool DeskScene::systemReducedMotion() const
{
    return reducedMotion(this);
}

QString DeskScene::resolveMotion(const QString &requested) const
{
    return pressured || preference == Rendering::Battery || systemReducedMotion() ? QStringLiteral("Still") : requested;
}

QString DeskScene::renderingName(Rendering mode)
{
    switch (mode) {
    case Rendering::Battery: return "Battery";
    case Rendering::Balanced: return "Balanced";
    case Rendering::Performance: return "Performance";
    }
    Q_UNREACHABLE();
}

int DeskScene::hiddenInterval() const
{
    if (pressured || preference == Rendering::Battery) return 1000;
    return preference == Rendering::Performance ? 125 : 250;
}

void DeskScene::setRendering(Rendering mode)
{
    if (preference == mode) return;
    preference = mode;
    syncClock();
    emit renderingChanged();
}

void DeskScene::setMemoryPressure(bool active)
{
    if (pressured == active) return;
    pressured = active;
    if (active) {
        frame = {};
        strips = {};
        dirty = true;
    }
    syncClock();
    update();
    emit renderingChanged();
}

void DeskScene::deferBackground()
{
    if (!running() && !quiet.isActive() && !composing) return;
    // Keep the cached frame. Never advance the field for time spent typing.
    timer.stop();
    quiet.start();
}

void DeskScene::setComposing(bool active)
{
    if (composing == active) return;
    composing = active;
    syncClock();
}

void DeskScene::syncClock()
{
    const auto next = resolveMotion(preferred);
    if (motion != next) {
        motion = next;
        emit motionChanged();
        emit tracePolicyChanged();
    }
    const bool animate = shown && !window()->isMinimized() && !size().isEmpty() && !composing &&
                         !quiet.isActive() && background != "Off" && motion != "Still" &&
                         window()->windowHandle() && window()->windowHandle() == QGuiApplication::focusWindow();
    if (animate == running())
        return;
    if (animate) {
        elapsed.start();
        timer.start();
    } else {
        timer.stop();
    }
}

bool DeskScene::eventFilter(QObject *watched, QEvent *event)
{
    if (event->type() == QEvent::Resize && watched == parentWidget()) {
        setGeometry(parentWidget()->rect());
        syncClock();
    } else if (event->type() == QEvent::WindowStateChange && watched == window()) {
        syncClock();
    }
    return false;
}

void DeskScene::showEvent(QShowEvent *)
{
    shown = true;
    if (window() != parentWidget())
        window()->installEventFilter(this);
    syncClock();
}

void DeskScene::hideEvent(QHideEvent *)
{
    shown = false;
    quiet.stop();
    if (window() != parentWidget())
        window()->removeEventFilter(this);
    timer.stop();
}

void DeskScene::changeEvent(QEvent *event)
{
    QWidget::changeEvent(event);
    if (event->type() == QEvent::StyleChange)
        syncClock();
}

static void drawFrame(QImage &frame, const QString &background, const QColor &accent,
                      const QColor &secondary, QImage &strips, double seconds)
{
    frame.fill(Qt::transparent);
    QPainter painter(&frame);
    const int w = frame.width(), h = frame.height();
    if (background == "Matrix") {
        if (strips.isNull())
            strips = matrixStrips(accent, secondary);
        matrix(painter, w, h, strips, seconds);
    } else if (background == "Aurora") {
        aurora(painter, w, h, accent, secondary, seconds);
    } else {
        painter.setRenderHint(QPainter::Antialiasing);
        if (background == "Constellation")
            constellation(painter, w, h, accent, secondary, seconds);
        else if (background == "Ripples")
            ripples(painter, w, h, accent, secondary, seconds);
        else if (background == "Contours")
            contours(painter, w, h, accent, secondary, seconds);
    }
}

QImage DeskScene::sample(const QString &background, const QPalette &colors)
{
    QImage card(144, 72, QImage::Format_RGB32);
    card.fill(colors.base().color());
    if (background != "Off") {
        // Sample a whole field. A thumbnail-sized crop can miss every star.
        QImage layer(360, 180, QImage::Format_ARGB32_Premultiplied), strips;
        drawFrame(layer, background, colors.brightText().color(), colors.link().color(), strips, 1.5);
        QPainter painter(&card);
        painter.setRenderHint(QPainter::SmoothPixmapTransform);
        painter.setOpacity(.9);
        painter.drawImage(card.rect(), layer);
    }
    return card;
}

void DeskScene::renderFrame()
{
    drawFrame(frame, background, accent, secondary, strips, seconds);
    dirty = false;
}

void DeskScene::paintEvent(QPaintEvent *)
{
    QPainter painter(this);
    const auto &colors = palette();
    painter.fillRect(rect(), colors.color(QPalette::Base));
    if (pressured || background == "Off")
        return;

    // Cap both the number of pixels and the longest row, even on HiDPI or
    // ultra-wide desktops. Reuse a frame for incidental damage between ticks.
    const double pixels = background == "Aurora" ? 140000. : 2000000.;
    const double scale = std::min({1., std::sqrt(pixels / width() / height()),
                                   double(fieldLimit) / std::max(width(), height())});
    const QSize field(int(std::ceil(width() * scale)), int(std::ceil(height() * scale)));
    if (field != frame.size()) {
        frame = QImage(field, QImage::Format_ARGB32_Premultiplied);
        dirty = true;
    }
    if (accent != colors.color(QPalette::BrightText) || secondary != colors.color(QPalette::Link)) {
        accent = colors.color(QPalette::BrightText);
        secondary = colors.color(QPalette::Link);
        strips = {};
        dirty = true;
    }
    if (dirty)
        renderFrame();
    painter.setOpacity(intensity * (colors.color(QPalette::Window).lightnessF() > .5 ? .14 : .19));
    painter.setRenderHint(QPainter::SmoothPixmapTransform);
    painter.drawImage(rect(), frame);
}
