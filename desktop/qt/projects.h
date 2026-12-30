#pragma once

#include "search.h"
#include <QString>
#include <QWidget>
#include <QJsonObject>
#include <functional>

class QCheckBox;
class QSlider;
class QComboBox;
class QScrollArea;

class ProjectInspector final : public QWidget {
public:
    explicit ProjectInspector(std::function<void()> close);
    QSize sizeHint() const override { return {maximumWidth(), QWidget::sizeHint().height()}; }
    QSize minimumSizeHint() const override { return {1, QWidget::minimumSizeHint().height()}; }
    void follow(const QJsonObject &instance, const QString &project, bool browse);
    void clear();

private:
    void refresh();
    QJsonObject owner;
    QString id;
    bool files = false;
    int filesWidth = 340, changesWidth = 390;
    QSlider *divider;
    QCheckBox *hiddenNames;
    QComboBox *section;
    QScrollArea *scroll;
};

struct ProjectVisit {
    Ticket origin;
    QHash<QString, QString> names;
    PreviewMap map;
    std::function<void(Ticket)> jump;
};

void openProjects(QWidget *parent, const QString &space, const QString &spaceName, const QJsonObject &instance,
                  ProjectVisit visit, bool writable, std::function<void(QString)> openShell);
