#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QTimer>
#include <QVariantAnimation>
#include <QWidget>

class DeskScene;
class QLabel;
class QPushButton;

// A successful command and a matching live layout are separate evidence.
// Neither a timer nor the shelf's visibility is evidence of a recovery.
struct HoldReceipt {
    QString operation, holdId;
    QJsonArray versions;
    QJsonValue hold;
    bool recovering = false;

    static QString address(QStringList &command);
    static HoldReceipt read(const QStringList &command, const QString &operation,
                            const QByteArray &output, const QJsonObject &before);
    bool matches(const QJsonObject &before, const QJsonObject &live) const;
    QString tab() const { return versions.first().toObject()["tab"].toString(); }
};

// A single short-lived decoration per desk. Accepts only geometry, never a
// window capture, terminal frame, input handle or completion callback.
class ShelfMotion final : public QWidget {
    Q_OBJECT
public:
    ShelfMotion(QWidget *desk, QWidget *pages, QPushButton *shelf, QLabel *footer);
    QRect anchor() const;
    void reflect(const HoldReceipt &receipt, const QRect &priorAnchor, const QList<QRectF> &cells);
    void settle();
    void dismiss();

protected:
    bool eventFilter(QObject *object, QEvent *event) override;
    void paintEvent(QPaintEvent *) override;

private:
    void advance();
    QRectF bounds() const;
    QPointF point(double x, double y) const;
    void positionLabel();

    QWidget *pages;
    QPushButton *shelf;
    DeskScene *scene;
    QLabel *label;
    QTimer clear;
    QVariantAnimation animation;
    QString tab, hold;
    QList<QRectF> regions;
    QRectF full, target;
    QRect damage;
    double folded = 0;
    bool returning = false, subtle = false;
};
