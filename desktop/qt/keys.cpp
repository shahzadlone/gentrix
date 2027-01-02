#include "announce.h"
#include "colors.h"
#include "keys.h"

#include "filtered_tree.h"
#include <QInputMethodEvent>
#include <QJsonArray>
#include <QKeyEvent>
#include <QKeySequence>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QTreeWidget>
#include <QStringList>
#include <utility>

bool revealFocusedRow(QListWidget *list)
{
    auto *item = list->currentItem();
    if (!item || item->isHidden()) return false;
    const auto bounds = list->visualItemRect(item);
    if (list->viewport()->rect().contains(0, bounds.center().y()) && !bounds.isEmpty()) return false;
    list->scrollToItem(item, QAbstractItemView::PositionAtCenter);
    announce(list, "Focused row shown. Check it and press again.");
    return true;
}

quint64 strokeId(const QKeyEvent &event)
{
    const auto scan = event.nativeScanCode();
    return scan ? (quint64(1) << 32) | scan : quint32(event.key());
}

bool layoutCommit(const QKeyEvent &event)
{
    const auto text = event.text();
    if (text.isEmpty() || text.front().category() == QChar::Other_Control)
        return false;
    const auto mods = event.modifiers();
    return text.size() != 1 || text.front().unicode() > 126 || mods.testFlag(Qt::GroupSwitchModifier) ||
           (mods.testFlag(Qt::ControlModifier) && mods.testFlag(Qt::AltModifier));
}

namespace {
// Rust validates aliases and conflicts. Only canonical profile names cross
// this boundary, with Primary expanded for a Linux terminal, not a text field.
const QHash<QString, int> &namedKeys()
{
    static const QHash<QString, int> named = {
        {"enter", Qt::Key_Return}, {"space", Qt::Key_Space}, {"tab", Qt::Key_Tab},
        {"backspace", Qt::Key_Backspace}, {"delete", Qt::Key_Delete}, {"insert", Qt::Key_Insert},
        {"left", Qt::Key_Left}, {"right", Qt::Key_Right}, {"up", Qt::Key_Up}, {"down", Qt::Key_Down},
        {"home", Qt::Key_Home}, {"end", Qt::Key_End}, {"pageup", Qt::Key_PageUp}, {"pagedown", Qt::Key_PageDown}
    };
    return named;
}

int physical(const QString &name)
{
    const auto pieces = name.split('+');
    const auto key = pieces.last();
    int value = 0;
    for (auto i = 0; i + 1 < pieces.size(); ++i) {
        const auto &part = pieces[i];
        if (part == "ctrl") value |= Qt::ControlModifier;
        else if (part == "shift") value |= Qt::ShiftModifier;
        else if (part == "alt") value |= Qt::AltModifier;
        else if (part == "meta") value |= Qt::MetaModifier;
        else return 0;
    }
    if (key.size() == 1)
        return value | key.front().toUpper().unicode();
    if (key.startsWith('f') && key.mid(1).toInt() > 0)
        return value | (int(Qt::Key_F1) + key.mid(1).toInt() - 1);
    const int code = namedKeys().value(key);
    return code ? value | code : 0;
}

constexpr QLatin1String shifted("~!@#$%^&*()_+{}|:\"<>?");

int physical(const QKeyEvent &event)
{
    int key = event.key();
    auto mods = event.modifiers();
    if (key == Qt::Key_Enter) key = Qt::Key_Return;
    if (key == Qt::Key_Backtab) {
        key = Qt::Key_Tab;
        mods |= Qt::ShiftModifier;
    }
    if (key >= 32 && key <= 126 && mods.testFlag(Qt::ShiftModifier)) {
        constexpr auto bases = "`1234567890-=[]\\;',./";
        const auto i = shifted.indexOf(QChar(key));
        if (i >= 0)
            key = bases[i];
    }
    return key | int(mods & ~Qt::KeypadModifier);
}

bool composing(const QKeyEvent &event)
{
    const auto mods = event.modifiers();
    return (event.key() >= Qt::Key_Dead_Grave && event.key() <= Qt::Key_Dead_Longsolidusoverlay)
        || event.key() == Qt::Key_AltGr || event.key() == Qt::Key_unknown
        || mods.testFlag(Qt::GroupSwitchModifier)
        || layoutCommit(event);
}

bool protectedInput(const QKeyEvent &event)
{
    const auto k = event.key();
    const auto mods = event.modifiers();
    if (mods == Qt::ControlModifier)
        return k == Qt::Key_C || k == Qt::Key_D || k == Qt::Key_Z || k == Qt::Key_V || k == Qt::Key_BracketLeft
            || k == Qt::Key_Backslash || k == Qt::Key_Insert;
    if (mods == (Qt::ControlModifier | Qt::ShiftModifier))
        return k == Qt::Key_C || k == Qt::Key_V || k == Qt::Key_S;
    return (mods == Qt::ShiftModifier && k == Qt::Key_Insert)
        || (mods == Qt::MetaModifier && (k == Qt::Key_C || k == Qt::Key_V));
}

QString legend(int key)
{
    return QKeySequence(QKeyCombination::fromCombined(key)).toString(QKeySequence::NativeText);
}

// The portable “leader leader” rule represents one physical key repeated,
// never two different prefixes. All other leaves use the shared key table.
int leafCode(int code, int prefix, int primary)
{
    if (code == prefix) return primary;
    return code == primary ? 0 : code;
}

class ListKeys final : public QObject {
public:
    ListKeys(QLineEdit *query, QTreeWidget *rows, const QJsonObject &keys, ListEntry entry)
        : QObject(query), query(query), rows(rows), entry(entry)
    {
        for (auto it = keys.begin(); it != keys.end(); ++it) {
            if (const int code = physical(it.value().toString()))
                commands.insert(code, it.key());
        }
        query->installEventFilter(this);
        rows->installEventFilter(this);
    }

private:
    void enterResults(QTreeWidgetItem *item)
    {
        if (entry == ListEntry::FirstIfEmpty && (!item || !item->isSelected() || item->isHidden())) {
            item = nullptr;
            for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                auto *candidate = rows->topLevelItem(i);
                if (!candidate->isHidden()) {
                    item = candidate;
                    break;
                }
            }
        }
        if (!item || item->isHidden()) return;
        if (!item->isSelected() && entry == ListEntry::FirstIfEmpty)
            rows->setCurrentItem(item, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        rows->scrollToItem(item);
        focusListSelection(rows);
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == query && event->type() == QEvent::InputMethod)
            preedit = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        if (object == query && event->type() == QEvent::FocusOut)
            preedit = false;
        if (preedit || (event->type() != QEvent::KeyPress && event->type() != QEvent::ShortcutOverride))
            return false;
        const auto &stroke = *static_cast<QKeyEvent *>(event);
        if (composing(stroke))
            return false;
        const auto code = physical(stroke);
        auto *current = rows->currentItem();
        const bool enter = object == query && code == Qt::Key_Down && (current || entry == ListEntry::FirstIfEmpty);
        const bool leave = object == rows && code == Qt::Key_Up && current && !rows->itemAbove(current);
        const auto action = commands.value(code);
        if (!enter && !leave && action.isEmpty())
            return false;
        event->accept();
        if (event->type() == QEvent::ShortcutOverride)
            return true;
        if (enter)
            enterResults(current);
        else if (leave)
            query->setFocus();
        else if (current && !current->isHidden()) {
            const bool down = action == "next" || action == "last" || action == "page_down";
            const auto height = qMax(1, rows->visualItemRect(current).height());
            int distance = action == "first" || action == "last" ? rows->topLevelItemCount() :
                           action.startsWith("page_") ? qMax(1, rows->viewport()->height() / height - 1) : 1;
            // Qt's visual order skips filtered-out matches. Do not switch
            // focus or emit an intermediate preview for every skipped row.
            while (distance-- > 0) {
                auto *next = down ? rows->itemBelow(current) : rows->itemAbove(current);
                if (!next)
                    break;
                current = next;
            }
            rows->setCurrentItem(current);
            rows->scrollToItem(current);
        }
        return true;
    }

    QLineEdit *query;
    QTreeWidget *rows;
    const ListEntry entry;
    QHash<int, QString> commands;
    bool preedit = false;
};
} // namespace

void installListKeys(QLineEdit *query, QTreeWidget *rows, const QJsonObject &keys, ListEntry entry)
{
    new ListKeys(query, rows, keys, entry);
}

KeyTable::KeyTable(QObject *parent, QLabel *hint, std::function<bool(const QString &)> invoke, TabLegends legends,
                   std::function<TaskDeck()> recent)
    : QObject(parent), legends(std::move(legends)), hint(hint), normal(hint->text()), invoke(std::move(invoke)), recent(std::move(recent))
{
    hint->setTextFormat(Qt::PlainText);
    // A child overlay leaves splitter geometry and input focus untouched.
    panel = new QLabel(hint->window());
    panel->setObjectName("leaderGuide");
    panel->setAttribute(Qt::WA_TransparentForMouseEvents);
    panel->setTextFormat(Qt::RichText);
    deskStyle(panel, "background:palette(alternate-base); color:palette(window-text); border:1px solid palette(link); padding:8px;");
    panel->hide();
    timer.setSingleShot(true);
    timer.setTimerType(Qt::PreciseTimer);
    connect(&timer, &QTimer::timeout, this, [this] {
        if (deck && owner) showTasks();
        else reset();
    });
}

QString shortcutLegend(const QString &chord)
{
    return legend(physical(chord));
}

QStringList alternateLeaders(const QJsonObject &keyboard)
{
    QStringList result;
    for (const auto &entry : keyboard["rules"].toArray()) {
        const auto rule = entry.toObject();
        if (rule["action"] == "leader.alternate") result.append(rule["chord"].toString());
    }
    return result;
}

void KeyTable::install(const QJsonObject &keyboard)
{
    if (keyboard.isEmpty() || keyboard == installed)
        return;
    reset();
    installed = keyboard;
    // A modifier can outlive several reloads. Keep the first map until
    // release so a removed binding cannot become input or a window action.
    if (capOwner && !beforeReload) beforeReload = direct;
    direct.clear();
    leaves.clear();
    preferred.clear();
    positions.clear();
    keycaps.clear();
    displayed = 0;
    entries.clear();
    inspectorEntries.clear();
    deskEntries.clear();
    timeout = keyboard["timeoutMs"].toInt();
    primary = physical(keyboard["leader"].toString());
    const auto prefix = legend(primary);
    auto alternates = alternateLeaders(keyboard);
    for (auto &name : alternates) name = shortcutLegend(name);
    TabBindings afterLeader;
    // Profile rules precede unclaimed defaults. Prefer a direct custom
    // shortcut to a custom sequence, and either over a built-in shortcut.
    for (const auto &value : keyboard["rules"].toArray()) {
        const auto rule = value.toObject();
        const auto origin = rule["origin"].toString();
        const auto key = physical(rule["chord"].toString());
        const auto command = rule["action"].toString();
        if (origin == "window") {
            if (!preferred.contains(command))
                preferred.insert(command, legend(key));
            continue;
        }
        const bool leaf = rule["afterLeader"].toBool();
        const auto contexts = rule["contexts"].toArray();
        const bool enabled = rule["available"].toBool();
        const Binding binding{command, enabled, contexts.contains("inspector"), contexts.contains("desk")};
        (leaf ? leaves : direct).insert(key, binding);
        const auto label = leaf ? prefix + " → " + legend(key) : legend(key);
        if (!preferred.contains(command) || (!leaf && origin == "profile"))
            preferred.insert(command, label);
        if (enabled && command.startsWith("tab.")) {
            const int position = command == "tab.last" ? -1 : command.mid(4).toInt();
            if (position) {
                if (leaf) afterLeader[position].append(legend(key));
                else positions[position].append(label);
                const int mods = key & int(Qt::KeyboardModifierMask);
                if (!leaf && mods)
                    keycaps[mods][position].append(label);
            }
        }
        if (leaf) {
            const auto trigger = key == primary && !alternates.isEmpty() ? QString("Repeat leader") : legend(key);
            entries.append(trigger + '\t' + command + (enabled ? "" : " (unavailable)"));
            if (binding.applies(Scope::Inspector)) inspectorEntries.append(entries.last());
            if (binding.applies(Scope::Desk)) deskEntries.append(entries.last());
        }
    }
    guide = "   ·   Release, then choose within " + QString::number(timeout / 1000.0) + " s   ·   Esc cancels";
    alternates.prepend(prefix);
    const auto prefixes = alternates.join(" or ");
    // Group by position so many alternate leaders and many leaves never
    // produce a cross product in each tab's tooltip and accessible name.
    for (auto it = afterLeader.cbegin(); it != afterLeader.cend(); ++it)
        positions[it.key()].append(prefixes + " → " + it.value().join(" or "));
    terminalGuide = "Leader " + prefixes + guide + '\n' + entries.join('\n');
    hint->setToolTip(terminalGuide);
    legends(positions, {});
}

void KeyTable::showGuide(const QStringList &entries)
{
    const auto *window = hint->window();
    const int width = qMax(1, window->width() - 32);
    const auto metrics = panel->fontMetrics();
    int cell = 0;
    for (const auto &entry : std::as_const(entries))
        cell = qMax(cell, metrics.horizontalAdvance(entry) + 40);
    const int columns = qBound(1, width / qMax(1, cell), 4);
    const int rows = qMax(1, (window->height() / 2 - 48) / (metrics.height() + 8));
    const int count = qMin(int(entries.size()), rows * columns);
    QString html = "<table cellspacing='5'>";
    const auto keyCell = QString("<td><b style='color:%1'>").arg(panel->palette().color(QPalette::Link).name());
    for (int i = 0; i < count; ++i) {
        if (i % columns == 0)
            html += "<tr>";
        const auto &entry = entries.at(i);
        html += keyCell + entry.section('\t', 0, 0).toHtmlEscaped()
            + "</b></td><td>" + entry.section('\t', 1).toHtmlEscaped() + "&nbsp;&nbsp;&nbsp;</td>";
        if ((i + 1) % columns == 0 || i + 1 == count)
            html += "</tr>";
    }
    html += "</table>";
    if (count < entries.size()) {
        const auto help = shortcut("keyboard.help");
        html += &entries == &this->entries && !help.isEmpty() ? "Search all shortcuts: " + help.toHtmlEscaped()
                                                             : QString("More keys in footer tooltip");
    }
    showPanel(html);
    const auto active = "Leader " + legend(prefixCode) + guide;
    message(active);
    const auto description = active + '\n' + entries.join('\n');
    hint->setAccessibleDescription(description);
    hint->setToolTip(description);
}

void KeyTable::showTasks()
{
    timer.stop();
    const auto &items = deck->labels;
    const int count = items.size();
    const auto status = QString("Recent tasks · %1 of %2").arg(selection + 1).arg(count);
    const auto guide = legend(trigger) + " or ↑ ↓ to choose · Release modifier to switch · Esc cancels";
    const auto bounds = hint->window()->size();
    const auto metrics = panel->fontMetrics();
    const int rows = qBound(1, (bounds.height() / 2 - 68) / (metrics.height() + 6), qMin(7, count));
    const int first = qBound(0, selection - rows / 2, count - rows);
    auto html = "<b>" + status + "</b><br>" + guide.toHtmlEscaped() + "<table cellspacing='3'>";
    for (int i = first; i < first + rows; ++i) {
        const auto name = metrics.elidedText(items.at(i), Qt::ElideRight, qMax(1, bounds.width() - 110)).toHtmlEscaped();
        html += i == selection ? "<tr><td>▶</td><td><b>" + name + "</b></td></tr>" :
                                 "<tr><td></td><td>" + name + "</td></tr>";
    }
    showPanel(html + "</table>");
    message(status + " · " + items.at(selection));
    hint->setToolTip(guide);
    // A screen reader can inspect the exact choice. Don't broadcast names or IDs.
    announce(hint, status + ". " + guide);
}

void KeyTable::showPanel(const QString &html)
{
    panel->setText(html);
    panel->setMaximumWidth(qMax(1, hint->window()->width() - 32));
    panel->adjustSize();
    panel->move(hint->x(), qMax(0, hint->y() - panel->height() - 6));
    panel->raise();
    panel->show();
}

void KeyTable::message(const QString &text)
{
    hint->setText(hint->fontMetrics().elidedText(text, Qt::ElideRight, hint->width()));
    hint->setAccessibleDescription(text);
    if (!resizing && !deck) timer.start(timeout);
}

void KeyTable::setLauncher(bool empty, bool canCreate, bool hostAllowed)
{
    QString next;
    if (empty) {
        const auto picker = shortcut("tab.picker");
        if (canCreate && hostAllowed && !picker.isEmpty()) next = picker + "  New tab    ·    ";
        const auto windowKey = [this](QKeyCombination key) {
            return !chromeBinding(key.toCombined(), Scope::Desk);
        };
        if (windowKey(Qt::CTRL | Qt::SHIFT | Qt::Key_P)) next += "Ctrl+Shift+P  Search    ·    ";
        if (canCreate && windowKey(Qt::ALT | Qt::Key_N)) next += "Alt+N  New space    ·    ";
        next += "Tab  Explore actions";
        if (windowKey(Qt::CTRL | Qt::SHIFT | Qt::Key_W)) next += "    ·    Ctrl+Shift+W  Close window";
    }
    if (launcher == next)
        return;
    launcher = next;
    if (!timer.isActive() && !resizing)
        hint->setText(launcher.isEmpty() ? normal : launcher);
}

void KeyTable::reset()
{
    timer.stop();
    if (quoting || !panel->isHidden()) hint->setToolTip(terminalGuide);
    quoting = resizing = interrupted = false;
    deck.reset();
    leaderChange = {};
    panel->hide();
    owner.clear();
    repeat.clear();
    hint->setText(launcher.isEmpty() ? normal : launcher);
    hint->setAccessibleDescription({});
}

void KeyTable::orderChanged(OrderChange change)
{
    // Keep listening for the final key; cancelling would leak it to the
    // guest. Agent order, tab strip and shared layout change independently.
    if (change == OrderChange::Layout && deck) {
        reset();
        message("Layout changed · Task switch cancelled");
    }
    if (change == OrderChange::Panes && resizing) {
        reset();
        message("Pane layout changed · Resize ended");
    } else if (change == OrderChange::Panes && !repeat.isEmpty()) reset();
    if (pending()) leaderChange |= change;
    if (!capOwner) return;
    heldChange |= change;
    if (displayed && (change == OrderChange::Strip || change == OrderChange::Layout)) {
        displayed = 0;
        legends(positions, {});
    }
}

void KeyTable::showModifiers(QWidget *widget, int modifiers)
{
    if (!modifiers || widget != capOwner) {
        beforeReload.reset();
        heldChange = {};
    }
    const bool tabs = terminalModifiers && !heldChange.testFlag(OrderChange::Strip) && !heldChange.testFlag(OrderChange::Layout);
    const int visible = tabs && !beforeReload && keycaps.contains(modifiers) && !pending() ? modifiers : 0;
    capOwner = modifiers ? widget : nullptr;
    if (displayed == visible)
        return;
    displayed = visible;
    legends(positions, keycaps.value(visible));
}

static int modifier(int key)
{
    switch (key) {
    case Qt::Key_Control: return Qt::ControlModifier;
    case Qt::Key_Alt: return Qt::AltModifier;
    case Qt::Key_Meta: return Qt::MetaModifier;
    case Qt::Key_Shift: return Qt::ShiftModifier;
    default: return 0;
    }
}

QString recordChord(const QKeyEvent &event, bool afterLeader, QString &reason)
{
    reason.clear();
    if (modifier(event.key()))
        return {};
    if (composing(event)) {
        reason = "Composition and AltGr text stay with the terminal. Try another key.";
        return {};
    }
    if (protectedInput(event)) {
        reason = "Protected terminal or clipboard shortcut. Try another key.";
        return {};
    }
    const auto combo = QKeyCombination::fromCombined(physical(event));
    const auto mods = combo.keyboardModifiers();
    const auto key = combo.key();
    const bool function = key >= Qt::Key_F1 && key <= Qt::Key_F24;
    if (!afterLeader && !function && !(mods & (Qt::ControlModifier | Qt::MetaModifier | Qt::AltModifier))) {
        reason = "For a direct shortcut, use Ctrl, Meta, Alt or a function key. Plain keys work after the leader.";
        return {};
    }
    QString name;
    if (function)
        name = "f" + QString::number(key - Qt::Key_F1 + 1);
    else if (key > 32 && key <= 126 && !shifted.contains(QChar(int(key))))
        name = QChar(int(key)).toLower();
    else
        name = namedKeys().key(key);
    if (name.isEmpty()) {
        reason = "This key has no matching profile shortcut. Try another key.";
        return {};
    }
    QString result;
    if (afterLeader) result = "leader ";
    if (mods & Qt::ControlModifier) result += "ctrl+";
    if (mods & Qt::MetaModifier) result += "meta+";
    if (mods & Qt::AltModifier) result += "alt+";
    if (mods & Qt::ShiftModifier) result += "shift+";
    return result + name;
}

ShortcutTrace traceShortcut(const QKeyEvent &event, const QJsonObject &keyboard, int prefix)
{
    if (modifier(event.key())) return {};
    // Never retain or display layout text, preedit or clipboard data.
    if (composing(event))
        return {"Composition or AltGr", "Text input takes priority. Any leader sequence is cancelled."};
    const auto code = physical(event);
    const auto chord = legend(code);
    if (protectedInput(event)) {
        const auto mods = event.modifiers();
        const bool primary = mods == (Qt::ControlModifier | Qt::ShiftModifier);
        const auto action = primary && event.key() == Qt::Key_S ? "Toggle Review" :
            primary && event.key() == Qt::Key_C ? "Copy selection" :
            (primary && event.key() == Qt::Key_V) || (mods == Qt::ShiftModifier && event.key() == Qt::Key_Insert) ?
                "Paste into the focused writer" : "Reserved for terminal or system input";
        return {chord + " · " + action, "Protected key. Profile shortcuts cannot claim it. Any leader sequence is cancelled."};
    }
    ShortcutTrace result;
    const bool afterLeader = prefix != 0;
    const auto lookup = afterLeader ? leafCode(code, prefix, physical(keyboard["leader"].toString())) : code;
    QStringList details;
    for (const auto &entry : keyboard["rules"].toArray()) {
        const auto rule = entry.toObject();
        if (rule["afterLeader"].toBool() != afterLeader || physical(rule["chord"].toString()) != lookup) continue;
        const auto action = rule["action"].toString();
        const auto sequence = afterLeader ? legend(prefix) + " → " + chord : chord;
        result.title = sequence + " · " + action;
        if (action == "leader" || action == "leader.alternate") result.leader = code;
        const auto contexts = rule["contexts"].toArray();
        const auto scope = contexts.contains("window") ? "Window shortcut" : contexts.contains("desk") ?
            "Terminal, Files/Changes and workspace controls" : contexts.contains("inspector") ?
            "Terminal and Files/Changes controls" : "Focused terminal only";
        details << rule["origin"].toString() + " · " + rule["source"].toString() + " · " + scope;
        if (!rule["available"].toBool()) details << "Unavailable on this desktop. Nothing is sent.";
        if (rule["shadows"].isString()) details << "Overrides " + rule["shadows"].toString() + " in this scope.";
        if (action == "leader.send") details << "Sends the original leader once to the focused writer.";
        for (const auto &warning : rule["warnings"].toArray()) details << warning.toString();
        break;
    }
    if (result.title.isEmpty()) {
        result.title = afterLeader ? "Unbound leader key" : "No direct shortcut";
        details << (afterLeader ? "The leader consumes this key. Nothing is sent." :
                                  "No desktop binding claims this key. The focused control or program can handle it.");
    }
    if (!afterLeader) {
        const auto lists = keyboard["lists"].toObject();
        for (auto scope = lists.begin(); scope != lists.end(); ++scope) {
            const auto motions = scope.value().toObject();
            for (auto motion = motions.begin(); motion != motions.end(); ++motion) {
                if (motion.value() != "off" && physical(motion.value().toString()) == code)
                    details << chord + " · " + "list_keys." + scope.key() + '_' + motion.key() + " · List only";
            }
        }
    }
    result.detail = details.join('\n');
    return result;
}

void KeyTable::reparenting(QWidget *widget)
{
    auto *prior = moving.data();
    moving = widget;
    if (prior && !prior->hasFocus()) cancel(prior);
}

void KeyTable::cancel(QWidget *widget)
{
    // A splitter can detach and reseat the focused screen synchronously.
    // Keep only the fence on the pending key, never literal or repeat authority.
    if (widget && widget == moving && !resizing && !deck) {
        if (widget == owner && pending()) interrupted = true;
        if (repeat.isEmpty()) return;
    }
    if (capOwner && (!widget || widget == capOwner))
        showModifiers(nullptr, 0);
    if ((!widget || widget == owner) && (owner || timer.isActive()))
        reset();
}

bool KeyTable::claims(const QKeyEvent &event) const
{
    if (composing(event)) return false;
    if (pending()) return true;
    const auto code = physical(event);
    return direct.contains(code) || (capOwner && beforeReload && beforeReload->contains(code));
}

void KeyTable::release(QWidget *widget, const QKeyEvent &event)
{
    if (const auto mod = modifier(event.key()); mod && !event.isAutoRepeat() && widget == capOwner) {
        showModifiers(widget, int(event.modifiers()) & ~mod);
        if (deck && widget == owner) {
            const bool matched = (trigger & mod) && strokeId(event) == modifierStroke && widget->hasFocus() &&
                                 widget->isVisible() && widget->window()->isActiveWindow();
            auto visit = std::move(deck->visit);
            reset();
            if (matched && !visit(selection)) message("Task choice changed · Nothing opened");
            return;
        }
    }
    if (deck) return;
    if (owner != widget || event.isAutoRepeat() || strokeId(event) != heldKey)
        return;
    if (resizing) {
        repeat.clear();
        released = true;
    } else if (!repeat.isEmpty() || deadline.hasExpired()) {
        reset();
    } else if (!released) {
        released = true;
        deadline = QDeadlineTimer(timeout, Qt::PreciseTimer);
        timer.start(timeout);
    }
}

void KeyTable::repeatPress(QWidget *widget, const QKeyEvent &event)
{
    if (owner == widget && !repeat.isEmpty() && strokeId(event) == heldKey && physical(event) == repeatCode)
        invoke(repeat);
}

bool KeyTable::chromeBinding(int code, Scope scope) const
{
    const auto binding = direct.constFind(code);
    return binding != direct.cend() && binding->applies(scope);
}

bool KeyTable::chromeEvent(QWidget *widget, QEvent *event, Scope scope)
{
    if (event->type() == QEvent::FocusOut || event->type() == QEvent::Hide) {
        if (composingChrome == widget) composingChrome.clear();
        cancel(widget);
        return false;
    }
    if (event->type() == QEvent::InputMethod) {
        cancel(widget);
        composingChrome = static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty() ? nullptr : widget;
        return false;
    }
    if (composingChrome == widget || !widget->hasFocus() || widget->inherits("QLineEdit") ||
        widget->inherits("QPlainTextEdit") || widget->inherits("QTextEdit")) return false;
    if (event->type() == QEvent::KeyRelease) {
        release(widget, *static_cast<QKeyEvent *>(event));
        return false;
    }
    if (event->type() != QEvent::ShortcutOverride && event->type() != QEvent::KeyPress) return false;
    const auto &key = *static_cast<QKeyEvent *>(event);
    if (modifier(key.key())) {
        if (event->type() == QEvent::KeyPress && !key.isAutoRepeat()) press(widget, key, scope);
        return false;
    }
    if (composing(key) || protectedInput(key)) {
        cancel(widget);
        return false;
    }
    if (!pending() && !chromeBinding(physical(key), scope) &&
        !(capOwner == widget && beforeReload && beforeReload->value(physical(key)).applies(scope))) return false;
    event->accept();
    if (event->type() == QEvent::KeyPress && !key.isAutoRepeat()) press(widget, key, scope);
    return true;
}

void KeyTable::resizeKey(const QKeyEvent &event, int code)
{
    // The last physical press owns repeat. Never revive an earlier arrow
    // when a second key is released, even if the first is still down.
    repeat.clear();
    if (event.key() == Qt::Key_Escape || code == Qt::Key_Return) {
        reset();
        announce(hint, "Resize ended · Sizes kept");
        return;
    }
    if (!released) return;
    QString command;
    switch (code) {
    case Qt::Key_Left: command = "resize.left"; break;
    case Qt::Key_Right: command = "resize.right"; break;
    case Qt::Key_Up: command = "resize.up"; break;
    case Qt::Key_Down: command = "resize.down"; break;
    default:
        message("Resize · Use the arrows, Enter or Esc · Nothing sent");
        return;
    }
    if (!invoke(command)) {
        message("Resize · No divider in that direction · Enter or Esc to finish");
        return;
    }
    heldKey = strokeId(event);
    repeatCode = code;
    repeat = command;
    message(hint->toolTip());
}

KeyTable::Result KeyTable::press(QWidget *widget, const QKeyEvent &event, Scope scope, bool writer)
{
    const auto key = event.key();
    if (const int mod = modifier(key)) {
        if (deck) reset();
        modifierStroke = strokeId(event);
        terminalModifiers = scope == Scope::Terminal;
        showModifiers(widget, int(event.modifiers()) | mod);
        return Pass;
    }
    if (owner && (owner != widget || (!deck && !resizing && repeat.isEmpty() && deadline.hasExpired())))
        reset();
    if (composing(event) || (!quoting && protectedInput(event))) {
        cancel();
        return Pass;
    }
    const auto code = physical(event);
    if (deck) {
        if (code == trigger || key == Qt::Key_Up || key == Qt::Key_Down) {
            const int count = deck->labels.size();
            const int delta = code != trigger && key == Qt::Key_Up ? -1 : 1;
            selection = (selection + count + delta) % count;
            showTasks();
        } else reset();
        return Handled;
    }
    if (resizing) {
        resizeKey(event, code);
        return Handled;
    }
    if (!repeat.isEmpty())
        reset();
    const bool second = pending();
    if (second && key == Qt::Key_Escape) {
        reset();
        return Handled;
    }
    if (second && !released)
        return Handled;
    if (second && interrupted) {
        reset();
        message("Pane layout changed · Release and repeat the shortcut · Nothing sent");
        return Handled;
    }
    if (second && quoting) {
        reset();
        return writer ? Quoted : Handled;
    }
    const auto binding = second ? leaves.value(leafCode(code, prefixCode, primary)) : direct.value(code);
    const auto &command = binding.command;
    if (scope != Scope::Terminal && second && !binding.applies(scope)) {
        reset();
        message(scope == Scope::Inspector ? "Not an inspector shortcut · Nothing sent" : "Not a desk shortcut · Nothing sent");
        return Handled;
    }
    if (!second && beforeReload && capOwner == widget && beforeReload->value(code).command != command) {
        message("Shortcut changed · Release modifiers and try again · Nothing sent");
        return Handled;
    }
    if (!second && command.isEmpty())
        return Pass;
    const auto change = second ? leaderChange : widget == capOwner ? heldChange : QFlags<OrderChange>{};
    if (second)
        reset();
    if (change.testFlag(OrderChange::Agents) && command.startsWith("agent.")) {
        message("Agent order changed · Release and repeat the shortcut · Nothing sent");
        return Handled;
    }
    if (change.testFlag(OrderChange::Panes) && (command.startsWith("resize.") || command.startsWith("swap.") || command == "pane.next" ||
        command == "pane.previous" || command == "pane.last" || command == "pane.left" || command == "pane.right" ||
        command == "pane.up" || command == "pane.down")) {
        message("Pane layout changed · Release and repeat the shortcut · Nothing sent");
        return Handled;
    }
    const bool layout = change.testFlag(OrderChange::Layout);
    if (((command.startsWith("tab.") && (layout || change.testFlag(OrderChange::Strip))) ||
         (command.startsWith("task.") && layout)) &&
        (command.back().isDigit() || command.endsWith(".next") || command.endsWith(".previous") ||
         command == "tab.last" || command == "tab.recent" || command == "task.hold")) {
        message(layout ? "Layout changed · Release and repeat the shortcut · Nothing sent" :
                         "Tab order changed · Release and repeat the shortcut · Nothing sent");
        return Handled;
    }
    if (command == "task.hold") {
        // Never arm on modifiers carried in from another window. Keep the
        // original terminal focused and commit only on its matching release.
        if (capOwner != widget) {
            message("Press the modifier again in this terminal · Nothing sent");
            return Handled;
        }
        auto offered = recent();
        if (offered.labels.isEmpty()) {
            message("No other recent open task here · Nothing sent");
            return Handled;
        }
        owner = widget;
        deck.emplace(std::move(offered));
        selection = 0;
        trigger = code;
        showModifiers(widget, int(event.modifiers()));
        timer.start(160); // A tap goes straight to the previous visit.
        return Handled;
    }
    if (command == "leader" || command == "leader.alternate" || command == "terminal.quote") {
        if (command == "terminal.quote" && !writer) {
            message("Send one key requires a focused writer · Nothing sent");
            return Handled;
        }
        showModifiers(nullptr, 0);
        owner = widget;
        released = false;
        heldKey = strokeId(event);
        deadline = QDeadlineTimer(timeout, Qt::PreciseTimer);
        quoting = command == "terminal.quote";
        if (quoting) {
            const QString prompt = "Send one key to program · Esc cancels";
            message(prompt);
            hint->setToolTip(prompt);
            announce(hint, prompt);
            return Handled;
        }
        prefixCode = code;
        showGuide(scope == Scope::Terminal ? entries : scope == Scope::Inspector ? inspectorEntries : deskEntries);
        return Leader;
    }
    if (command == "leader.send")
        return Literal;
    if (command == "terminal.find")
        return Find;
    if (command.isEmpty())
        message("Unbound leader key · Nothing sent");
    else if (!binding.enabled || !invoke(command))
        message("Unavailable here · " + command + " · Nothing sent");
    else if (command.startsWith("resize.")) {
        owner = widget;
        heldKey = strokeId(event);
        timer.stop();
        if (command == "resize.mode") {
            resizing = true;
            released = false;
            showModifiers(nullptr, 0);
            const QString prompt = "Resize · Arrows move the nearest divider by 5% · Enter or Esc keeps sizes and exits";
            showPanel("<b>Resize panes</b> &nbsp; ← ↑ ↓ → &nbsp; Move divider &nbsp; · &nbsp; <b>Enter / Esc</b> &nbsp; Finish");
            hint->setToolTip(prompt);
            message(prompt);
            announce(hint, prompt);
        } else {
            repeatCode = code;
            repeat = command;
        }
    }
    return Handled;
}
