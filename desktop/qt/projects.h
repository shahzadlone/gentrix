#pragma once

#include "search.h"
#include <QString>
#include <QWidget>
#include <QJsonObject>
#include <functional>

class QComboBox;
class QScrollArea;

class ChangesPanel final : public QWidget {
public:
    explicit ChangesPanel(std::function<void()> close);
    QSize sizeHint() const override { return {maximumWidth(), QWidget::sizeHint().height()}; }
    QSize minimumSizeHint() const override { return {1, QWidget::minimumSizeHint().height()}; }
    void follow(const QJsonObject &instance, const QString &project);
    void clear();

private:
    void refresh();
    QJsonObject owner;
    QString id;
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
