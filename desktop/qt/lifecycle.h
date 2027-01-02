#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QLineF>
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

    static HoldReceipt read(const QStringList &command, const QString &operation,
                            const QJsonObject &result, const QJsonObject &before);
    bool matches(const QJsonObject &before, const QJsonObject &live) const;
    QString tab() const { return versions.first().toObject()["tab"].toString(); }
};

// Drawing shared with the isolated Appearance examples. Geometry only:
// neither a receipt, a live widget nor a terminal frame is needed to draw it.
struct ShelfShape {
    QRectF full, target;
    QList<QRectF> regions;
    double folded = 0.;

    void play(QVariantAnimation &clock, bool subtle, bool returning, double start) const;
    QRectF bounds() const;
    void paint(QPainter &p, const QColor &ink, double phase) const;
};

// Both endpoints are already constrained by the review. One phase for all
// edges keeps nested pairs together without touching a live splitter.
struct DividerShape {
    struct Tile { QRectF before, after; bool active; };
    QList<Tile> tiles;
    QLineF beforeLine, afterLine;

    static void play(QVariantAnimation &clock, bool subtle);
    void paint(QPainter &p, const QPalette &colors, double phase, bool subtle = false) const;
};

void playRemoval(QVariantAnimation &clock, bool subtle);
void paintRemoval(QPainter &p, const QRectF &tile, const QColor &ink, double phase, bool subtle);

void playRowAccent(QVariantAnimation &clock, bool subtle);
void paintQuestionPulse(QPainter &p, const QRect &badge, const QColor &ink, double phase, bool subtle);
void paintSpaceEntry(QPainter &p, const QRect &row, const QColor &ink, double phase, bool subtle, bool rtl);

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
    void positionLabel();

    QWidget *pages;
    QPushButton *shelf;
    DeskScene *scene;
    QLabel *label;
    QTimer clear;
    QVariantAnimation animation;
    QString tab, hold;
    ShelfShape shape;
    QRect damage;
    bool returning = false;
};
