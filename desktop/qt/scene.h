#pragma once

#include <QColor>
#include <QElapsedTimer>
#include <QImage>
#include <QJsonObject>
#include <QTimer>
#include <QWidget>

class DeskScene final : public QWidget {
    Q_OBJECT

public:
    explicit DeskScene(QWidget *parent);
    void configure(const QJsonObject &appearance);
    static QImage sample(const QString &background, const QPalette &colors);
    static void decorate(QWidget *surface);

    bool running() const { return timer.isActive(); }
    double phase() const { return seconds; }
    const QString &effectiveMotion() const { return motion; }

signals:
    void motionChanged();

protected:
    bool eventFilter(QObject *watched, QEvent *event) override;
    void showEvent(QShowEvent *event) override;
    void hideEvent(QHideEvent *event) override;
    void changeEvent(QEvent *event) override;
    void paintEvent(QPaintEvent *event) override;

private:
    void syncClock();
    void renderFrame();

    QString background = QStringLiteral("Matrix");
    QString preferred = QStringLiteral("Expressive");
    QString motion;
    double intensity = 1;
    double speed = 1;
    double seconds = 0;
    QTimer timer;
    QElapsedTimer elapsed;
    bool shown = false;

    bool dirty = true;
    QColor accent, secondary;
    QImage frame, strips;
};
