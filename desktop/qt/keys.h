#pragma once

#include <QDeadlineTimer>
#include <QHash>
#include <QJsonObject>
#include <QPointer>
#include <QTimer>
#include <QSet>
#include <QWidget>
#include <functional>

class QKeyEvent;
class QLabel;

// Only the focused terminal participates. Literal bytes stay in that terminal;
// a table change, new owner, IME or pointer gesture cancels the pending chord.
class KeyTable final : public QObject {
public:
    enum Result { Pass, Handled, Leader, Literal, Find };
    KeyTable(QObject *parent, QLabel *hint, std::function<bool(const QString &)> invoke);
    void install(const QJsonObject &keyboard);
    bool claims(const QKeyEvent &event) const;
    Result press(QWidget *widget, const QKeyEvent &event);
    void repeatPress(QWidget *widget, const QKeyEvent &event);
    void release(QWidget *widget, const QKeyEvent &event);
    void cancel(QWidget *widget = nullptr);
    bool pending() const { return owner && repeat.isEmpty(); }
    QString shortcut(const QString &command) const { return preferred.value(command); }

private:
    void message(const QString &text);
    void showGuide();
    void reset();
    QHash<int, QString> direct, leaves;
    QHash<QString, QString> preferred;
    QJsonObject installed;
    QSet<QString> unavailable;
    QPointer<QWidget> owner;
    QTimer timer;
    QDeadlineTimer deadline;
    QLabel *hint, *panel;
    QString normal, guide, repeat;
    QStringList entries;
    int timeout = 0, heldKey = 0, repeatCode = 0;
    bool released = false;
    std::function<bool(const QString &)> invoke;
};
