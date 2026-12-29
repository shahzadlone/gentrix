#pragma once

#include <QJsonArray>
#include <QTimer>
#include <QWidget>

class QLabel;
class QMenu;
class QToolButton;

class SpaceStatus final : public QWidget {
public:
    explicit SpaceStatus(QWidget *parent = nullptr);
    void setOrder(const QJsonArray &values);
    void setCounts(int tabs, int panes, int parked);
    QSize sizeHint() const override;
    QSize minimumSizeHint() const override;

private:
    void showEvent(QShowEvent *) override;
    void hideEvent(QHideEvent *) override;
    void resizeEvent(QResizeEvent *) override;
    void changeEvent(QEvent *) override;
    void refresh();
    void fit();
    void populateMenu();

    struct Item {
        QString key, text, detail;
    };
    QJsonArray order;
    QList<Item> items;
    int tabs = 0, panes = 0, parked = 0, shown = 0;
    QLabel *text;
    QToolButton *more;
    QMenu *menu;
    QTimer minute;
};
