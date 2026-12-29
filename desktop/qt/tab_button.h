#pragma once

#include "keys.h"
#include <QPushButton>
#include <QStyleOptionButton>
#include <QStylePainter>

// The title follows the chosen tab identity. Shortcuts follow the visible
// position. Never put a binding in QPushButton::shortcut or resize on Alt.
class TabButton final : public QPushButton {
public:
    TabButton(const QString &title, QWidget *parent) : QPushButton(title, parent) {}

    void describe(const QString &tip, const QString &description)
    {
        if (tip == details && description == summary)
            return;
        details = tip;
        summary = description;
        updateDescription();
    }

    void setPosition(int number, bool last, const TabBindings &labels)
    {
        auto text = QString("Tab %1").arg(number);
        const auto position = labels.value(number);
        if (!position.isEmpty())
            text += " · " + position.join(" / ");
        if (last && labels.contains(-1))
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

    void fit(bool vertical, bool stretch, const QFont &font)
    {
        rail = vertical;
        even = stretch;
        setFont(font);
        setSizePolicy(rail ? QSizePolicy::Ignored : even ? QSizePolicy::Expanding : QSizePolicy::Fixed,
                      QSizePolicy::Fixed);
        updateGeometry();
    }

    QSize minimumSizeHint() const override
    {
        auto size = QPushButton::minimumSizeHint();
        if (rail)
            size.setWidth(1);
        else if (even)
            size.setWidth(140);
        return size;
    }

protected:
    void paintEvent(QPaintEvent *event) override
    {
        if (overlay.isEmpty() && width() >= sizeHint().width())
            return QPushButton::paintEvent(event);
        QStyleOptionButton option;
        initStyleOption(&option);
        // Keep the accessible name, chooser title and diagram intact. Only
        // the painted label yields space to the rail and to other tabs.
        int room = width() - 34;
        if (!overlay.isEmpty() || room < option.iconSize.width() + 70)
            option.icon = {};
        if (!option.icon.isNull())
            room -= option.iconSize.width() + 4;
        const auto label = overlay.isEmpty() ? option.text.replace("&&", "&") : overlay;
        option.text = fontMetrics().elidedText(label, Qt::ElideRight, qMax(1, room)).replace('&', "&&");
        QStylePainter(this).drawControl(QStyle::CE_PushButton, option);
    }

private:
    void updateDescription()
    {
        setToolTip(location + '\n' + details);
        setAccessibleDescription(location + " · " + summary);
    }

    QString location, details, summary, overlay;
    bool rail = false, even = false;
};
