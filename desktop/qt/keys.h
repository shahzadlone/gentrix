#pragma once

#include <QDeadlineTimer>
#include <QStringList>
#include <QHash>
#include <QJsonObject>
#include <QPointer>
#include <QTimer>
#include <QWidget>
#include <functional>
#include <optional>

class QKeyEvent;
class QLabel;
class QLineEdit;
class QListWidget;
class QTreeWidget;

// The focused destination need not be the selected (active) space.
bool revealFocusedRow(QListWidget *list);

// Borrow keys only inside this filter and its results, never window-wide.
enum class ListEntry { Current, FirstIfEmpty };
void installListKeys(QLineEdit *query, QTreeWidget *rows, const QJsonObject &keys, ListEntry entry = ListEntry::Current);

// Pair a release with its original physical stroke even when changing Shift
// changes the Qt key symbol. Never expose platform scan codes to the keeper.
quint64 strokeId(const QKeyEvent &event);
bool layoutCommit(const QKeyEvent &event);
// Record a physical Linux chord, not the composed text or a portable alias.
// An empty result without a reason is a modifier, not a spelling error.
QString recordChord(const QKeyEvent &event, bool afterLeader, QString &reason);

struct ShortcutTrace {
    QString title, detail;
    int leader = 0;
};
ShortcutTrace traceShortcut(const QKeyEvent &event, const QJsonObject &keyboard, int prefix);
QStringList alternateLeaders(const QJsonObject &keyboard);
QString shortcutLegend(const QString &chord);

// Positive positions are one-based; -1 is the final visible member.
using TabBindings = QHash<int, QStringList>;
using TabLegends = std::function<void(const TabBindings &all, const TabBindings &held)>;

// The desk can open the tab choosers; inspector controls can also switch panels.
// Only the focused terminal owns literal bytes and program commands.
class KeyTable final : public QObject {
public:
    enum Result { Pass, Handled, Leader, Literal, Quoted, Find };
    enum class Scope { Terminal, Inspector, Desk };
    struct TaskDeck {
        QStringList labels;
        std::function<bool(int)> visit;
    };
    KeyTable(QObject *parent, QLabel *hint, std::function<bool(const QString &)> invoke, TabLegends legends,
             std::function<TaskDeck()> recent);
    void install(const QJsonObject &keyboard);
    enum class OrderChange { Strip = 1, Layout = 2, Agents = 4, Panes = 8 };
    void orderChanged(OrderChange change);
    void setLauncher(bool empty, bool canCreate, bool hostAllowed);
    bool claims(const QKeyEvent &event) const;
    Result press(QWidget *widget, const QKeyEvent &event, Scope scope, bool writer = false);
    bool chromeEvent(QWidget *widget, QEvent *event, Scope scope);
    void repeatPress(QWidget *widget, const QKeyEvent &event);
    void release(QWidget *widget, const QKeyEvent &event);
    void cancel(QWidget *widget = nullptr);
    void reparenting(QWidget *widget);
    bool pending() const { return owner && (resizing || repeat.isEmpty()); }
    QString shortcut(const QString &command) const { return preferred.value(command); }
    const QJsonObject &installedKeys() const { return installed; }
    QJsonObject listKeys(const QString &scope) const { return installed["lists"].toObject()[scope].toObject(); }

    void message(const QString &text);

private:
    void showGuide(const QStringList &entries);
    void showTasks();
    void showPanel(const QString &html);
    void resizeKey(const QKeyEvent &event, int code);
    bool chromeBinding(int code, Scope scope) const;
    void reset();
    void showModifiers(QWidget *widget, int modifiers);
    TabLegends legends;
    TabBindings positions;
    QHash<int, TabBindings> keycaps;
    QPointer<QWidget> capOwner;
    int displayed = 0;
    struct Binding {
        QString command;
        bool enabled, inspector, desk;
        bool applies(Scope scope) const { return enabled && (scope == Scope::Inspector ? inspector : desk); }
    };
    QHash<int, Binding> direct, leaves;
    std::optional<QHash<int, Binding>> beforeReload;
    QFlags<OrderChange> heldChange, leaderChange;
    bool terminalModifiers = false;
    QHash<QString, QString> preferred;
    QJsonObject installed;
    QPointer<QWidget> owner;
    QPointer<QWidget> moving;
    bool interrupted = false;
    QTimer timer;
    QDeadlineTimer deadline;
    QLabel *hint, *panel;
    const QString normal;
    QString launcher, guide, terminalGuide, repeat;
    QStringList entries, inspectorEntries, deskEntries;
    QPointer<QWidget> composingChrome;
    quint64 heldKey = 0;
    int timeout = 0, repeatCode = 0, primary = 0, prefixCode = 0;
    bool released = false, quoting = false, resizing = false;
    std::function<bool(const QString &)> invoke;
    std::function<TaskDeck()> recent;
    std::optional<TaskDeck> deck;
    quint64 modifierStroke = 0;
    int trigger = 0, selection = 0;
};
