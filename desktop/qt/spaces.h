#pragma once

#include "drop_marker.h"
#include <QTimer>
#include <functional>

class QJsonObject;
class QListWidget;
class QListWidgetItem;
class SpaceStarts;

class SpaceDrop final : public DropMarker {
public:
    SpaceDrop(QListWidget *list, std::function<void(QString, QString)> review);
    void setSource(const QString &space);
    void hover(QPoint global);
    void release(const QString &tab, QPoint global);
    void cancel();

private:
    QListWidgetItem *hit(QPoint global) const;
    void describe(bool ready);
    QListWidget *list;
    std::function<void(QString, QString)> review;
    QTimer pause;
    QString source, target, name;
};

using SpaceCreated = std::function<void(const QString &, const QJsonObject &)>;
void newSpace(QWidget *parent, const QJsonObject &instance, SpaceStarts *starts, SpaceCreated submit);
void renameSpace(QWidget *parent, const QJsonObject &layout, const QString &space,
                 std::function<void(QString)> submitted, std::function<void()> renamed);
void moveTabs(QWidget *parent, const QJsonObject &layout, const QStringList &tabs,
              const QString &initial, std::function<void(QString)> submitted, std::function<void(QString)> moved);
