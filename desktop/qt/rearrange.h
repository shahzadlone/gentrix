#pragma once

#include <QHash>
#include <QIcon>
#include <QJsonObject>
#include <QSet>
#include <QStringList>
#include <functional>

class QDialog;
class QWidget;
class QToolButton;

class DropMarker;
struct GripDrop {
    QString pane, side;
    QRect cell;
    QString tab;
    bool operator==(const GripDrop &) const = default;
};
DropMarker *makeDropMarker(QWidget *page);

struct GripHost {
    QWidget *page;
    const QString &revision;
    const QHash<QString, QWidget *> &leaves;
    std::function<void(const QString &, const QString &, const QString &)> place;
    std::function<void(QString, QString)> transfer;
    GripDrop hit(QPoint global, const QString &source) const;
};

QToolButton *makeGrip(const QString &pane);
void placeGrip(QToolButton *grip, const GripHost *host);

inline QString forkId(const QJsonObject &branch, int index)
{
    const auto id = branch["fork"].toString();
    return id.isEmpty() ? QString::number(index + 2) : id;
}

struct SplitChild {
    int count = 1, root = -1;
};
struct SplitExtent {
    SplitChild anchor, incoming;
};
QList<SplitExtent> splitExtents(const QJsonArray &branches);

using ArrangementMap = std::function<QIcon(const QJsonObject &, const QString &, const QSet<QString> &)>;
QDialog *reviewArrangement(QWidget *parent, const QJsonObject &tab, const QString &pane, const QString &initial,
                           const ArrangementMap &diagram, std::function<QString(const QJsonObject &)> fit,
                           std::function<void(QStringList)> apply);
