#pragma once

#include "colors.h"
#include <QApplication>
#include <QMenu>
#include <QSignalBlocker>
#include <QTimer>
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
        more->setFocusPolicy(Qt::TabFocus);
        deskStyle(more, "QToolButton { border: 1px solid palette(mid); padding: 6px 14px; border-radius: 6px; }"
                            "QToolButton:focus, QToolButton:hover { border-color: palette(link); }");
        auto *menu = new QMenu(more);
        more->setMenu(menu);
        connect(menu, &QMenu::aboutToShow, this, [this, menu] {
            menu->clear();
            offered = true;
            for (auto *button : std::as_const(buttons)) {
                if (!button->isHidden()) continue;
                auto *action = menu->addAction(button->text());
                action->setToolTip(button->toolTip());
                action->setEnabled(button->isEnabled());
                action->setCheckable(button->isCheckable());
                action->setChecked(button->isChecked());
                connect(action, &QAction::triggered, this, [this, button, action] {
                    if (!std::exchange(offered, false) || QApplication::activeModalWidget() || !isVisible() ||
                        !button->isHidden() || !button->isEnabled() || button->text() != action->text()) return;
                    button->click();
                });
            }
        });
        connect(menu, &QMenu::aboutToHide, this, [this, menu] {
            // Qt hides the popup before delivering triggered. Expire an
            // unused offer after dispatch, scoped to this opening only.
            if (offered && !menu->isEmpty())
                QTimer::singleShot(0, menu->actions().first(), [this] { offered = false; });
        });
    }

    void revoke()
    {
        if (std::exchange(offered, false)) more->menu()->close();
    }

    QPushButton *add(const QString &name, bool included = true)
    {
        auto *button = new QPushButton(name, this);
        button->setAccessibleName(name);
        connect(button, &QPushButton::toggled, this, [this] { revoke(); });
        if (included)
            buttons.append(button);
        else
            button->hide();
        return button;
    }

    // Assistive technology can toggle a button without clicking it. Route
    // toggles as intent, but never interpret a restored view as a command.
    void reflect(QPushButton *button, bool checked)
    {
        if (button->isChecked() == checked) return;
        revoke();
        const QSignalBlocker block(button);
        button->setChecked(checked);
    }

    void rename(QPushButton *button, const QString &name)
    {
        button->setText(name);
        button->setAccessibleName(name);
        updateGeometry();
        arrange();
    }

    void shelf(QPushButton *button, bool available)
    {
        if (available && !buttons.contains(button))
            buttons.prepend(button);
        if (!available) {
            buttons.removeOne(button);
            if (restore == button) restore = nullptr;
            if (button->hasFocus() && more->isVisible()) more->setFocus();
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
        revoke();
        const bool overflow = width() < sizeHint().width();
        const int room = width() - (overflow ? more->sizeHint().width() + gap : 0);
        if (overflow) more->show();
        if (!more->hasFocus()) restore = nullptr;
        QPushButton *firstReturning = nullptr;
        int x = 0;
        for (auto *button : std::as_const(buttons)) {
            const auto w = button->sizeHint().width();
            const bool fits = x + w <= room;
            // Move focus before hiding a button. Otherwise Qt picks the
            // next focusable widget, which can be a writable terminal.
            if (!fits && !button->isHidden()) {
                button->setDown(false);
                if (button->hasFocus()) {
                    restore = button;
                    more->setFocus();
                }
            }
            if (fits && button->isHidden() && button->isEnabled() && !firstReturning)
                firstReturning = button;
            button->setVisible(fits);
            if (fits) {
                button->setGeometry(x, 0, w, height());
                x += w + gap;
            }
        }
        if (more->hasFocus()) {
            if (restore && restore->isVisible() && restore->isEnabled()) {
                restore->setFocus();
                restore = nullptr;
            } else if (!overflow && firstReturning) firstReturning->setFocus();
        }
        more->setVisible(overflow);
        if (overflow)
            more->setGeometry(x, 0, more->sizeHint().width(), height());
    }

    static constexpr int gap = 6;
    QList<QPushButton *> buttons;
    QToolButton *more = new QToolButton(this);
    QPushButton *restore = nullptr;
    bool offered = false;
};
