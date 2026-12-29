#pragma once

#include <QJsonObject>
#include <QWidget>

class QComboBox;
class QLabel;
class QListWidget;
class QListWidgetItem;

class ThemeGallery final : public QWidget {
    Q_OBJECT
public:
    explicit ThemeGallery(QWidget *parent = nullptr);
    void setChoice(const QString &theme, const QJsonObject &custom);
    bool dismissPreview();

signals:
    void preview(const QString &theme);
    void chosen(const QString &theme);

private:
    bool eventFilter(QObject *object, QEvent *event) override;
    void refilter();
    void select(QListWidgetItem *item);
    void choose(QListWidgetItem *item);
    void previewTile(QListWidgetItem *item);

    QComboBox *filter;
    QLabel *selected;
    QListWidget *tiles;
    QListWidgetItem *customTile;
    QListWidgetItem *choice = nullptr;
    QJsonObject customColors;
    QString previewed;
    bool preedit = false;
};
