#pragma once

#include "keys.h"
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QAction>
#include <QApplication>
#include <QClipboard>
#include <QPushButton>
#include <QStyleOptionButton>
#include <QStylePainter>
#include <functional>
#include <utility>

// The strip, chooser and pane grip activate on a matching physical release.
// Position and labels may change, but never substitute another button.
class TabActivation {
public:
    bool armed() const { return !pending.isNull(); }
    void cancel() { pending.clear(); }
    void revoke(QAbstractButton *button) { if (pending == button) cancel(); }

    bool available(QWidget *owner, QAbstractButton *choice) const
    {
        return choice && choice->isEnabled() && owner->hasFocus() && owner->isVisible() &&
               owner->window()->isActiveWindow() && !composing;
    }

    bool filter(QWidget *owner, QAbstractButton *choice, QEvent *event, QAction *preview = nullptr)
    {
        switch (event->type()) {
        case QEvent::FocusOut:
        case QEvent::WindowDeactivate:
        case QEvent::WindowBlocked:
            composing = false;
            cancel();
            return false;
        case QEvent::InputMethod:
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
            cancel();
            return false;
        case QEvent::MouseButtonPress:
        case QEvent::MouseButtonDblClick:
            cancel();
            return false;
        case QEvent::KeyPress:
        case QEvent::KeyRelease:
            break;
        default:
            return false;
        }
        const auto &key = *static_cast<QKeyEvent *>(event);
        const bool press = event->type() == QEvent::KeyPress;
        if (press && !key.isAutoRepeat()) cancel();
        const bool inspect = preview && key.key() == Qt::Key_J;
        if (!inspect && key.key() != Qt::Key_Return && key.key() != Qt::Key_Enter && key.key() != Qt::Key_Space)
            return false;
        event->accept();
        if (key.isAutoRepeat()) return true;
        const bool valid = available(owner, choice) && !(key.modifiers() & ~Qt::KeypadModifier) && !layoutCommit(key);
        if (press) {
            if (valid) {
                pending = choice;
                inspecting = inspect;
                stroke = strokeId(key);
            }
        } else if (std::exchange(pending, {}) == choice && valid && inspecting == inspect && stroke == strokeId(key)) {
            if (inspect) {
                // Retire the inline chooser before opening Search. Return
                // focus to this tab, without selecting its terminal.
                if (owner != choice) choice->setFocus(Qt::ShortcutFocusReason);
                preview->trigger();
            } else choice->click();
        }
        return true;
    }

private:
    QPointer<QAbstractButton> pending;
    quint64 stroke = 0;
    bool composing = false, inspecting = false;
};

// Presentation only. Keep the original program title for inspection,
// search and renaming. Never infer a program identity from guest text.
inline QString programLabel(QStringView title, bool smart)
{
    if (smart) {
        // Only a separate leading activity token, not prose or Braille words.
        constexpr auto frames = u"⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏◐◓◑◒";
        if (!title.isEmpty() && (title.size() == 1 || title.at(1).isSpace()) && QStringView(frames).contains(title.front()))
            title = title.sliced(1).trimmed();
        if (title.startsWith(u'/') || title.startsWith(u"~/") || title.startsWith(u"./") || title.startsWith(u"../") ||
            title.contains(u'@') || title == u"~") return "Terminal";
        for (auto generic : {u"bash", u"zsh", u"fish", u"sh", u"shell", u"terminal"})
            if (!title.compare(generic, Qt::CaseInsensitive)) return "Terminal";
    }
    return title.isEmpty() ? QString("Terminal") : QStringLiteral("App · ") + title;
}

// Once the state suffix no longer fits, spend the remaining space on
// the stable address before the name. The preview uses the same rule.
inline QString shortTabLabel(const QFontMetrics &metrics, const QString &name, const QString &address, int available)
{
    const auto title = metrics.elidedText(name, Qt::ElideRight, qMax(0, available));
    return title.isEmpty() ? address.right(6) : title + address;
}

// A small user-chosen shape in the padding, never a replacement for a live
// pane map or a glyph supplied by the foreground program.
enum class TabMark { None, Circle, Diamond, Square, Triangle };

inline QString tabMarkName(TabMark mark)
{
    switch (mark) {
    case TabMark::Circle: return "Circle";
    case TabMark::Diamond: return "Diamond";
    case TabMark::Square: return "Square";
    case TabMark::Triangle: return "Triangle";
    case TabMark::None: return "No icon";
    }
    Q_UNREACHABLE();
}

inline void drawTabMark(QPainter &p, TabMark mark, QPoint center, const QColor &ink)
{
    p.translate(center);
    p.setRenderHint(QPainter::Antialiasing);
    p.setPen(Qt::NoPen);
    p.setBrush(ink);
    switch (mark) {
    case TabMark::Circle: p.drawEllipse(QPoint(), 5, 5); break;
    case TabMark::Diamond: p.drawPolygon(QPolygon{{0, -6}, {6, 0}, {0, 6}, {-6, 0}}); break;
    case TabMark::Square: p.drawRect(-5, -5, 10, 10); break;
    case TabMark::Triangle: p.drawPolygon(QPolygon{{0, -6}, {6, 5}, {-6, 5}}); break;
    case TabMark::None: break;
    }
}

// The title follows the chosen tab identity. Shortcuts follow the visible
// position. Never put a binding in QPushButton::shortcut or resize on Alt.
class TabButton final : public QPushButton {
public:
    TabButton(const QString &address, QWidget *parent)
        : QPushButton(address.left(10) + "…" + address.right(6), parent), id(address)
    {
        setAccessibleName("Terminal · " + id.left(6));
        setContextMenuPolicy(Qt::ActionsContextMenu);
        pin->setObjectName("pinTab");
        pin->setShortcut(QKeySequence(Qt::Key_P));
        pin->setShortcutContext(Qt::WidgetShortcut);
        pin->setAutoRepeat(false);
        addAction(pin);
    }

    void setPinned(bool enabled)
    {
        pinned = enabled;
        pin->setText(pinned ? "Unpin tab in this window" : "Pin tab in this window");
        update();
    }

    void copyId() const { QApplication::clipboard()->setText(id); }

    const QString id;
    QAction *pin = new QAction(this);
    QAction *previewPanes = nullptr;
    std::function<bool()> canEditInPlace;
    QAction *moveLock = nullptr;
    bool movesLocked() const { return moveLock && moveLock->isChecked(); }
    bool pinned = false;

    void describe(const QString &tip, const QString &description)
    {
        if (tip == details && description == summary)
            return;
        details = tip;
        summary = description;
        updateDescription();
    }

    // The strip can contract to a name or number. Choosers and operation
    // reviews must always use the original title and short stable ID.
    QString fullTitle() const
    {
        if (name.isEmpty()) return text();
        return (reported ? programLabel(source, false) : source) + " · " + id.left(6) + suffix + markDescription();
    }

    void setTitle(const QString &title, bool live, const QString &state, TabMark icon, bool offline, bool zoomed)
    {
        if (disconnected != offline || expanded != zoomed) {
            disconnected = offline;
            expanded = zoomed;
            update();
        }
        if (icon != mark) {
            mark = icon;
            updateDescription();
            update();
        }
        if (source == title && reported == live && suffix == state && !name.isEmpty()) return;
        source = title;
        reported = live;
        const auto display = reported ? programLabel(source, mode == "smart") : source;
        if (name == display && suffix == state) return;
        name = display;
        suffix = state;
        updateLabel();
    }

    void setPosition(int number, int total, const TabBindings &labels)
    {
        if (position != number) {
            position = number;
            if (mode == "position")
                updateLabel();
        }
        auto text = QString(pinned ? "Pinned · Tab %1 of %2" : "Tab %1 of %2").arg(number).arg(total);
        const auto position = labels.value(number);
        if (!position.isEmpty())
            text += " · " + position.join(" / ");
        if (number == total && labels.contains(-1))
            text += " · Last · " + labels.value(-1).join(" / ");
        if (text == location)
            return;
        location = text;
        updateDescription();
    }

    void showKeys(int number, bool last, const TabBindings &keys)
    {
        auto labels = keys.value(number);
        if (last)
            labels.append(keys.value(-1));
        const auto value = labels.join(" / ");
        if (value != overlay) {
            overlay = value;
            update();
        }
    }

    const QString &positionLabel() const { return location; }

    void fit(bool vertical, bool stretch, const QFont &font, const QString &labels)
    {
        rail = vertical;
        even = stretch;
        setFont(font);
        const bool restoreTip = mode == "maps" && labels != mode;
        mode = labels;
        if (reported) name = programLabel(source, mode == "smart");
        updateLabel();
        if (restoreTip) updateDescription();
        setSizePolicy(rail ? QSizePolicy::Ignored : even ? QSizePolicy::Expanding : QSizePolicy::Fixed,
                      QSizePolicy::Fixed);
        updateGeometry();
    }

    QSize sizeHint() const override
    {
        auto size = QPushButton::sizeHint();
        // Leave room for a position keycap without reflow on Alt.
        if (mode == "maps") size.setWidth(qMax(size.width(), fontMetrics().horizontalAdvance("Alt+9") + 34));
        return size;
    }

    QSize minimumSizeHint() const override
    {
        auto size = QPushButton::minimumSizeHint();
        if (rail)
            size.setWidth(1);
        else if (even)
            size.setWidth(mode == "maps" ? sizeHint().width() : 140);
        return size;
    }

protected:
    void paintEvent(QPaintEvent *event) override
    {
        if (overlay.isEmpty() && width() >= sizeHint().width()) {
            QPushButton::paintEvent(event);
        } else {
            QStyleOptionButton option;
            initStyleOption(&option);
            // Keep the accessible name, chooser title and diagram intact. Only
            // the painted label yields space to the rail and to other tabs.
            int room = width() - 34;
            const auto metrics = fontMetrics();
            const bool identity = overlay.isEmpty() && showId() && !name.isEmpty();
            const auto address = identity ? " · " + id.left(6) : QString();
            const int reserved = identity ? metrics.horizontalAdvance(address) : 0;
            if (!overlay.isEmpty() || (mode != "maps" && room < option.iconSize.width() + 4 + qMax(70, reserved + 44)))
                option.icon = {};
            if (!option.icon.isNull())
                room -= option.iconSize.width() + 4;
            auto label = overlay.isEmpty() ? option.text.replace("&&", "&") : overlay;
            if (identity && metrics.horizontalAdvance(label) > room) {
                // Keep same-named tasks distinguishable. The full title and
                // pane state remain available through the chooser and AT.
                label = shortTabLabel(metrics, name, address, room - reserved);
            }
            option.text = metrics.elidedText(label, Qt::ElideRight, qMax(1, room)).replace('&', "&&");
            QStylePainter(this).drawControl(QStyle::CE_PushButton, option);
        }
        if (mark != TabMark::None) {
            QPainter painter(this);
            drawTabMark(painter, mark, {width() - 9, height() / 2}, palette().buttonText().color());
        }
        if (expanded) {
            // Zoom is local to this tab. Frame the button, not the map
            // shared with the space row, even when the suffix is elided.
            QPainter painter(this);
            const auto ink = palette().buttonText();
            for (int x : {4, width() - 11}) {
                for (int y : {4, height() - 11}) {
                    painter.fillRect(x, y == 4 ? y : y + 5, 7, 2, ink);
                    painter.fillRect(x == 4 ? x : x + 5, y, 2, 7, ink);
                }
            }
        }
        if (disconnected) {
            // A broken underline survives maps-only mode, elision and Alt
            // overlays without taking the pin or the user's icon position.
            QPainter painter(this);
            painter.setPen(QPen(palette().linkVisited().color(), 3, Qt::DashLine, Qt::FlatCap));
            painter.drawLine(14, height() - 4, width() - 14, height() - 4);
        }
        if (movesLocked()) {
            QPainter painter(this);
            painter.setPen(QPen(palette().buttonText().color(), 1));
            const int x = width() - 20;
            painter.drawRoundedRect(x - 2, 3, 4, 6, 2, 2);
            painter.fillRect(x - 4, 6, 9, 5, palette().buttonText());
        }
        if (pinned) {
            // A mark in the button padding cannot be forged by an OSC title.
            QPainter painter(this);
            painter.setPen(QPen(palette().link().color(), 2));
            const int y = height() / 2;
            painter.drawLine(6, y - 6, 12, y - 6);
            painter.drawRect(7, y - 5, 4, 5);
            painter.drawLine(5, y + 1, 13, y + 1);
            painter.drawLine(9, y + 2, 9, y + 7);
        }
    }

private:
    bool showId() const { return mode == "full" || mode == "smart"; }
    QString markDescription() const { return mark == TabMark::None ? QString() : " · " + tabMarkName(mark) + " icon"; }

    void updateLabel()
    {
        if (name.isEmpty()) return;
        const auto spoken = name + " · " + id.left(6) + suffix;
        if (accessibleName() != spoken) setAccessibleName(spoken);
        if (mode == "maps") {
            setText({});
            updateDescription();
            return;
        }
        auto label = mode == "position" ? QString::number(position) : fontMetrics().elidedText(name, Qt::ElideRight, 176);
        if (showId())
            label += " · " + id.left(6);
        label += suffix;
        setText(label.replace('&', "&&")); // Program titles must not install mnemonics.
    }

    void updateDescription()
    {
        if (mode == "maps") {
            // A live program title must never become tooltip markup.
            const auto tip = location + '\n' + fullTitle() + '\n' + details;
            setToolTip("<qt>" + tip.toHtmlEscaped().replace('\n', "<br>") + "</qt>");
        } else {
            setToolTip(location + markDescription() + '\n' + details);
        }
        setAccessibleDescription(location + markDescription() + " · " + summary + " · ID " + id);
    }

    QString location, details, summary, overlay;
    QString source, name, suffix, mode;
    TabMark mark = TabMark::None;
    bool reported = false, disconnected = false, expanded = false;
    int position = 0;
    bool rail = false, even = false;
};
