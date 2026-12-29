#include "keys.h"

#include <QKeyEvent>
#include <QKeySequence>
#include <QLabel>
#include <QStringList>
#include <utility>

namespace {
constexpr int timeout = 2200;

// Rust validates aliases and conflicts. Only canonical profile names cross
// this boundary, with Primary expanded for a Linux terminal, not a text field.
int physical(const QString &name)
{
    const auto pieces = name.split('+');
    const auto key = pieces.last();
    int value = 0;
    for (auto i = 0; i + 1 < pieces.size(); ++i) {
        const auto &part = pieces[i];
        if (part == "primary") value |= Qt::ControlModifier | Qt::ShiftModifier;
        else if (part == "ctrl") value |= Qt::ControlModifier;
        else if (part == "shift") value |= Qt::ShiftModifier;
        else if (part == "alt") value |= Qt::AltModifier;
        else if (part == "meta") value |= Qt::MetaModifier;
        else return 0;
    }
    if (key.size() == 1)
        return value | key.front().toUpper().unicode();
    if (key.startsWith('f') && key.mid(1).toInt() > 0)
        return value | (int(Qt::Key_F1) + key.mid(1).toInt() - 1);
    static const QHash<QString, int> named = {
        {"enter", Qt::Key_Return}, {"space", Qt::Key_Space}, {"tab", Qt::Key_Tab},
        {"backspace", Qt::Key_Backspace}, {"delete", Qt::Key_Delete}, {"insert", Qt::Key_Insert},
        {"left", Qt::Key_Left}, {"right", Qt::Key_Right}, {"up", Qt::Key_Up}, {"down", Qt::Key_Down},
        {"home", Qt::Key_Home}, {"end", Qt::Key_End}, {"pageup", Qt::Key_PageUp}, {"pagedown", Qt::Key_PageDown}
    };
    const int code = named.value(key);
    return code ? value | code : 0;
}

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
        constexpr auto shifted = "~!@#$%^&*()_+{}|:\"<>?";
        constexpr auto bases = "`1234567890-=[]\\;',./";
        const auto i = QLatin1String(shifted).indexOf(QChar(key));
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
        || (mods.testFlag(Qt::ControlModifier) && mods.testFlag(Qt::AltModifier)
            && !event.text().isEmpty() && event.text().front().isPrint());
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
} // namespace

KeyTable::KeyTable(QObject *parent, QLabel *hint, std::function<bool(const QString &)> invoke)
    : QObject(parent), hint(hint), normal(hint->text()), invoke(std::move(invoke))
{
    hint->setTextFormat(Qt::PlainText);
    // A child overlay leaves splitter geometry and input focus untouched.
    panel = new QLabel(hint->window());
    panel->setObjectName("leaderGuide");
    panel->setAttribute(Qt::WA_TransparentForMouseEvents);
    panel->setTextFormat(Qt::RichText);
    panel->setStyleSheet("background:#10271a; color:#ebebeb; border:1px solid #39e265; padding:8px;");
    panel->hide();
    timer.setSingleShot(true);
    timer.setTimerType(Qt::PreciseTimer);
    connect(&timer, &QTimer::timeout, this, &KeyTable::reset);
}

void KeyTable::install(const QJsonObject &bindings)
{
    if (bindings.isEmpty() || bindings == installed)
        return;
    reset();
    installed = bindings;
    direct.clear();
    leaves.clear();
    preferred.clear();
    prefix = 0;
    for (auto it = bindings.begin(); it != bindings.end(); ++it) {
        if (it.key().startsWith("leader "))
            continue;
        const auto key = physical(it.key());
        const auto command = it.value().toString();
        direct.insert(key, command);
        preferred.insert(command, legend(key));
        if (command == "leader")
            prefix = key;
    }
    entries.clear();
    const auto add = [this](int key, const QString &command) {
        if (!key || leaves.contains(key))
            return;
        leaves.insert(key, command);
        if (!preferred.contains(command))
            preferred.insert(command, legend(prefix) + " → " + legend(key));
        entries.append(legend(key) + '\t' + command);
    };
    for (auto it = bindings.begin(); it != bindings.end(); ++it) {
        if (it.key().startsWith("leader "))
            add(it.key() == "leader leader" ? prefix : physical(it.key().mid(7)), it.value().toString());
    }
    for (const auto &direction : {QString("left"), QString("right"), QString("up"), QString("down")}) {
        const auto command = "split." + direction;
        const int key = physical("alt+shift+" + direction);
        if (!direct.contains(key)) {
            direct.insert(key, command);
            if (!preferred.contains(command))
                preferred.insert(command, legend(key));
        }
    }
    add(Qt::Key_P, "palette");
    add(Qt::Key_Z, "pane.zoom");
    add(Qt::Key_Equal, "pane.equalize");
    add(Qt::Key_B, "navigation.back");
    add(Qt::Key_BracketLeft, "pane.previous");
    add(Qt::Key_BracketRight, "pane.next");
    guide = "Leader " + legend(prefix) + "   ·   Release, then choose within 2.2 s   ·   Esc cancels";
    hint->setToolTip(guide + '\n' + entries.join('\n'));
}

void KeyTable::showGuide()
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
    for (int i = 0; i < count; ++i) {
        if (i % columns == 0)
            html += "<tr>";
        const auto &entry = entries.at(i);
        html += "<td><b style='color:#39e265'>" + entry.section('\t', 0, 0).toHtmlEscaped()
            + "</b></td><td>" + entry.section('\t', 1).toHtmlEscaped() + "&nbsp;&nbsp;&nbsp;</td>";
        if ((i + 1) % columns == 0 || i + 1 == count)
            html += "</tr>";
    }
    html += "</table>";
    if (count < entries.size())
        html += "More keys in footer tooltip";
    panel->setText(html);
    panel->setMaximumWidth(width);
    panel->adjustSize();
    panel->move(hint->x(), qMax(0, hint->y() - panel->height() - 6));
    panel->raise();
    panel->show();
    message(guide);
    hint->setAccessibleDescription(hint->toolTip());
}

void KeyTable::message(const QString &text)
{
    hint->setText(hint->fontMetrics().elidedText(text, Qt::ElideRight, hint->width()));
    hint->setAccessibleDescription(text);
    timer.start(timeout);
}

void KeyTable::reset()
{
    timer.stop();
    panel->hide();
    owner.clear();
    repeat.clear();
    hint->setText(normal);
    hint->setAccessibleDescription({});
}

void KeyTable::cancel(QWidget *widget)
{
    if ((!widget || widget == owner) && (owner || timer.isActive()))
        reset();
}

bool KeyTable::claims(const QKeyEvent &event) const
{
    return !composing(event) && (pending() || direct.contains(physical(event)));
}

void KeyTable::release(QWidget *widget, const QKeyEvent &event)
{
    if (owner != widget || event.isAutoRepeat() || event.key() != heldKey)
        return;
    if (!repeat.isEmpty() || deadline.hasExpired()) {
        reset();
    } else if (!released) {
        released = true;
        deadline = QDeadlineTimer(timeout, Qt::PreciseTimer);
        timer.start(timeout);
    }
}

void KeyTable::repeatPress(QWidget *widget, const QKeyEvent &event)
{
    if (owner == widget && !repeat.isEmpty() && physical(event) == repeatCode)
        invoke(repeat);
}

KeyTable::Result KeyTable::press(QWidget *widget, const QKeyEvent &event)
{
    const auto key = event.key();
    if (key == Qt::Key_Control || key == Qt::Key_Alt || key == Qt::Key_Meta || key == Qt::Key_Shift)
        return Pass;
    if (owner && (owner != widget || (repeat.isEmpty() && deadline.hasExpired())))
        reset();
    if (composing(event) || protectedInput(event)) {
        cancel();
        return Pass;
    }
    if (!repeat.isEmpty())
        reset();
    const auto code = physical(event);
    const bool second = pending();
    if (second && key == Qt::Key_Escape) {
        reset();
        return Handled;
    }
    if (second && !released)
        return Handled;
    const auto command = (second ? leaves : direct).value(code);
    if (!second && command.isEmpty())
        return Pass;
    if (second)
        reset();
    if (command == "leader") {
        owner = widget;
        released = false;
        heldKey = key;
        deadline = QDeadlineTimer(timeout, Qt::PreciseTimer);
        showGuide();
        return Leader;
    }
    if (command == "leader.send")
        return Literal;
    if (command.isEmpty())
        message("Unbound leader key · Nothing sent");
    else if (!invoke(command))
        message("Unavailable here · " + command + " · Nothing sent");
    else if (command.startsWith("resize.")) {
        owner = widget;
        heldKey = key;
        repeatCode = code;
        repeat = command;
        timer.stop();
    }
    return Handled;
}
