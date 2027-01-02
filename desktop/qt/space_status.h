#pragma once

#include <QJsonArray>
#include <QTimer>
#include <QWidget>
#include <optional>

class QLabel;
class QMenu;
class QToolButton;

class SpaceStatus final : public QWidget {
public:
    explicit SpaceStatus(QWidget *parent = nullptr);
    void setOrder(const QJsonArray &values);
    struct Counts {
        int tabs, panes, parked, timed;
        std::optional<int> due;
        bool operator==(const Counts &) const = default;
    };
    void setCounts(std::optional<Counts> next);
    struct View {
        QString mode = QStringLiteral("No tab");
        int position = 0, count = 0;
        bool operator==(const View &) const = default;
    };
    bool tracksView() const { return tracking; }
    void setView(const View &next);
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
    View view;
    bool tracking = false;
    QList<Item> items;
    std::optional<Counts> counts;
    int shown = 0;
    QLabel *text;
    QToolButton *more;
    QMenu *menu;
    QTimer minute;
};
