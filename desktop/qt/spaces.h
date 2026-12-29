#pragma once

#include <QLabel>
#include <QTimer>
#include <functional>

class QJsonObject;
class QListWidget;
class QListWidgetItem;

class SpaceDrop final : public QLabel {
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

void newSpace(QWidget *parent, const QString &keeper, std::function<void(QString, QString)> submit);
void moveTab(QWidget *parent, const QJsonObject &layout, const QString &tab,
             const QString &initial, std::function<void(QString)> moved);
