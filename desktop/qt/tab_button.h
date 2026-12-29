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

protected:
    void paintEvent(QPaintEvent *event) override
    {
        if (overlay.isEmpty())
            return QPushButton::paintEvent(event);
        QStyleOptionButton option;
        initStyleOption(&option);
        option.icon = {};
        option.text = fontMetrics().elidedText(overlay, Qt::ElideRight, qMax(1, width() - 30)).replace('&', "&&");
        QStylePainter(this).drawControl(QStyle::CE_PushButton, option);
    }

private:
    void updateDescription()
    {
        setToolTip(location + '\n' + details);
        setAccessibleDescription(location + " · " + summary);
    }

    QString location, details, summary, overlay;
};
