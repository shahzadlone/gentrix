#pragma once

#include "typography.h"
#include <QColor>
#include <QElapsedTimer>
#include <QImage>
#include <QJsonObject>
#include <QTimer>
#include <QWidget>

class DeskScene final : public QWidget {
    Q_OBJECT

public:
    enum class Rendering { Battery, Balanced, Performance };
    void setRendering(Rendering mode);
    Rendering rendering() const { return preference; }
    static QString renderingName(Rendering mode);
    int hiddenInterval() const;
    explicit DeskScene(QWidget *parent);
    void configure(const QJsonObject &appearance);
    void deferBackground();
    void setComposing(bool active);
    void setMemoryPressure(bool active);
    bool memoryPressure() const { return pressured; }
    bool systemReducedMotion() const;
    static QImage sample(const QString &background, const QPalette &colors);
    static void decorate(QWidget *surface);

    const TerminalType &type() const { return resolved; }
    bool running() const { return timer.isActive(); }
    double phase() const { return seconds; }
    const QString &effectiveMotion() const { return motion; }
    const QString &panelFinish() const { return finish; }
    QString resolveMotion(const QString &requested) const;
    bool pointerShadow() const { return shadow && motion == "Expressive"; }
    bool caretEcho() const { return echo && motion == "Expressive"; }

signals:
    void motionChanged();
    void renderingChanged();
    void tracePolicyChanged();
    void typeChanged();
    void finishChanged();

protected:
    bool eventFilter(QObject *watched, QEvent *event) override;
    void showEvent(QShowEvent *event) override;
    void hideEvent(QHideEvent *event) override;
    void changeEvent(QEvent *event) override;
    void paintEvent(QPaintEvent *event) override;

private:
    void syncClock();
    void renderFrame();

    TerminalType resolved;
    QString requestedFamily, requestedLigatures;
    int requestedSize = 0;
    QString background = QStringLiteral("Matrix");
    QString finish = QStringLiteral("Outline");
    Rendering preference = Rendering::Balanced;
    QString preferred = QStringLiteral("Expressive");
    QString motion;
    double intensity = 1;
    double speed = 1;
    double seconds = 0;
    QTimer timer, quiet;
    QElapsedTimer elapsed;
    bool shown = false, composing = false, pressured = false;
    bool shadow = true, echo = true;

    bool dirty = true;
    QColor accent, secondary;
    QImage frame, strips;
};
