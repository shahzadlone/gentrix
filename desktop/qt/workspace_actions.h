#pragma once

#include "colors.h"
#include <QMenu>
#include <QPushButton>
#include <QToolButton>
#include <utility>

// Keep a single button (and thus a single enabled state and command) for
// each action. The narrow menu only proxies buttons outside the available row.
class WorkspaceActions final : public QWidget {
public:
    WorkspaceActions()
    {
        setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Fixed);
        more->setObjectName("workspaceActions");
        more->setText("Actions");
        more->setAccessibleName("More workspace actions");
        more->setPopupMode(QToolButton::InstantPopup);
        deskStyle(more, "QToolButton { border: 1px solid palette(mid); padding: 6px 14px; border-radius: 6px; }"
                            "QToolButton:focus, QToolButton:hover { border-color: palette(link); }");
        auto *menu = new QMenu(more);
        more->setMenu(menu);
        connect(menu, &QMenu::aboutToShow, this, [this, menu] {
            menu->clear();
            for (auto *button : std::as_const(buttons)) {
                if (!button->isHidden())
                    continue;
                auto *action = menu->addAction(button->text(), button, &QPushButton::click);
                action->setEnabled(button->isEnabled());
                action->setCheckable(button->isCheckable());
                action->setChecked(button->isChecked());
            }
        });
    }

    QPushButton *add(const QString &name, bool included = true)
    {
        auto *button = new QPushButton(name, this);
        button->setAccessibleName(name);
        if (included)
            buttons.append(button);
        else
            button->hide();
        return button;
    }

    void shelf(QPushButton *button, bool available)
    {
        if (available && !buttons.contains(button))
            buttons.prepend(button);
        if (!available) {
            buttons.removeOne(button);
            button->hide();
        }
        updateGeometry();
        arrange();
    }

    QSize minimumSizeHint() const override { return {more->sizeHint().width(), sizeHint().height()}; }

    QSize sizeHint() const override
    {
        int width = 0, height = more->sizeHint().height();
        for (auto *button : buttons) {
            const auto size = button->sizeHint();
            width += (width ? gap : 0) + size.width();
            height = qMax(height, size.height());
        }
        return {width, height};
    }

protected:
    void resizeEvent(QResizeEvent *) override { arrange(); }
    void showEvent(QShowEvent *) override { arrange(); }

private:
    void arrange()
    {
        const bool overflow = width() < sizeHint().width();
        const int room = width() - (overflow ? more->sizeHint().width() + gap : 0);
        int x = 0;
        for (auto *button : std::as_const(buttons)) {
            const auto w = button->sizeHint().width();
            const bool fits = x + w <= room;
            button->setVisible(fits);
            if (fits) {
                button->setGeometry(x, 0, w, height());
                x += w + gap;
            }
        }
        more->setVisible(overflow);
        if (overflow)
            more->setGeometry(x, 0, more->sizeHint().width(), height());
    }

    static constexpr int gap = 6;
    QList<QPushButton *> buttons;
    QToolButton *more = new QToolButton(this);
};
