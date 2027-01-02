#pragma once

#include <QIcon>
#include <QJsonObject>
#include <QWidget>
#include <functional>

class KeyTable;
class QLabel;
class QPushButton;

using GuideMap = std::function<QIcon(const QJsonObject &, const QString &, const QString &)>;

QWidget *practiceInbox(const QJsonArray &questions, const QJsonObject &chosen);
QWidget *practiceRoutes(QWidget *page, const QJsonArray &entries);

class GuideBar final : public QWidget {
public:
    GuideBar(KeyTable *keys, GuideMap map, std::function<bool()> available);
    void offer(const QJsonObject &state);
    void shortcutsChanged();
    void openGuide(QWidget *parent);

private:
    KeyTable *keys;
    GuideMap map;
    std::function<bool()> available;
    QLabel *hint;
    QPushButton *quiet, *guided, *dismiss;
    bool choiceUnsaved = false;
};
