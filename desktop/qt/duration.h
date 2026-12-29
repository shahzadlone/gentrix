#pragma once

#include <QJsonValue>
#include <QWidget>
#include <functional>

class QComboBox;
class QLineEdit;
class QPushButton;

class RecoveryDuration final : public QWidget {
    Q_OBJECT
public:
    RecoveryDuration(const QString &id, const QString &name);
    void load(QJsonValue seconds);
    QJsonValue seconds() const;
    QString preview(const QString &timed, const QString &unlimited) const;

signals:
    void changed();

private:
    bool eventFilter(QObject *object, QEvent *event) override;
    void refresh();
    void step(int delta);
    int maximum() const;
    int amount() const;
    QLineEdit *number;
    QComboBox *unit;
    QPushButton *minus, *plus;
    QString held;
};

void editRecovery(QWidget *parent, const QByteArray &draft, std::function<void(const QByteArray &)> staged);
