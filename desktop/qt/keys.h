#pragma once

#include <QDeadlineTimer>
#include <QStringList>
#include <QHash>
#include <QJsonObject>
#include <QPointer>
#include <QTimer>
#include <QSet>
#include <QWidget>
#include <functional>

class QKeyEvent;
class QLabel;
class QLineEdit;
class QTreeWidget;

// Borrow keys only inside this filter and its results, never window-wide.
void installListKeys(QLineEdit *query, QTreeWidget *rows, const QJsonObject &keys);

// Pair a release with its original physical stroke even when changing Shift
// changes the Qt key symbol. Never expose platform scan codes to the keeper.
quint64 strokeId(const QKeyEvent &event);
bool layoutCommit(const QKeyEvent &event);
// Record a physical Linux chord, not the composed text or a portable alias.
// An empty result without a reason is a modifier, not a spelling error.
QString recordChord(const QKeyEvent &event, bool afterLeader, QString &reason);

// Positive positions are one-based; -1 is the final visible member.
using TabBindings = QHash<int, QStringList>;
using TabLegends = std::function<void(const TabBindings &all, const TabBindings &held)>;

// Only the project toggles also work in the inspector. Literal bytes stay in the focused terminal;
// a table change, new owner, IME or pointer gesture cancels the pending chord.
class KeyTable final : public QObject {
public:
    enum Result { Pass, Handled, Leader, Literal, Find };
    KeyTable(QObject *parent, QLabel *hint, std::function<bool(const QString &)> invoke, TabLegends legends);
    void install(const QJsonObject &keyboard);
    void setLauncher(bool empty, bool canCreate);
    bool claims(const QKeyEvent &event) const;
    Result press(QWidget *widget, const QKeyEvent &event, bool inspector = false);
    bool inspectorEvent(QWidget *widget, QEvent *event);
    void repeatPress(QWidget *widget, const QKeyEvent &event);
    void release(QWidget *widget, const QKeyEvent &event);
    void cancel(QWidget *widget = nullptr);
    bool pending() const { return owner && repeat.isEmpty(); }
    QString shortcut(const QString &command) const { return preferred.value(command); }
    QJsonObject listKeys(const QString &scope) const { return installed["lists"].toObject()[scope].toObject(); }

private:
    void message(const QString &text);
    void showGuide(const QStringList &entries);
    void reset();
    void showModifiers(QWidget *widget, int modifiers);
    TabLegends legends;
    TabBindings positions;
    QHash<int, TabBindings> keycaps;
    QPointer<QWidget> capOwner;
    int displayed = 0;
    QHash<int, QString> direct, leaves;
    QHash<QString, QString> preferred;
    QJsonObject installed;
    QSet<QString> unavailable;
    QPointer<QWidget> owner;
    QTimer timer;
    QDeadlineTimer deadline;
    QLabel *hint, *panel;
    const QString normal;
    QString launcher, guide, repeat;
    QStringList entries, inspectorEntries;
    QPointer<QWidget> composingInspector;
    quint64 heldKey = 0;
    int timeout = 0, repeatCode = 0;
    bool released = false;
    std::function<bool(const QString &)> invoke;
};
