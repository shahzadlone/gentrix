#pragma once
#include "keys.h"
#include <functional>
#include <QString>

class QHBoxLayout;
class QJsonObject;
class QStackedWidget;
class QWidget;
struct InputFence;
class SpaceDrop;
class FocusDesk;
class TabButton;

// Direct shortcuts and action previews count the same window-local strip.
inline int stripDestination(const QString &which, int index, int count)
{
    if (index < 0 || !count) return -1;
    if (which == "next") return (index + 1) % count;
    if (which == "previous") return (index + count - 1) % count;
    if (which == "last") return count - 1;
    const int position = which.toInt();
    return position > 0 && position <= count ? position - 1 : -1;
}

// The strip owns presentation order. The coordinator owns tab membership.
struct Strip {
    std::function<TabButton *(const QString &, QWidget *)> add;
    std::function<void(TabButton *, QWidget *)> remove;
    std::function<bool(const QString &)> navigate;
    std::function<void(SpaceDrop *, FocusDesk *)> bindWorkspace;
    std::function<void(const QString &, const QJsonObject &)> setDisplay;
    std::function<bool(const QJsonObject &)> applyAppearance;
    TabLegends legends;
    std::function<QList<TabButton *>()> ordered;
    std::function<bool()> pointing;
    std::function<void(TabButton *)> revised;
};

enum class DeskStart { Normal, SafeMode };
void openWorkspace(QStackedWidget *pages, QHBoxLayout *header, QHBoxLayout *body, InputFence &fence,
                   bool readOnly, Strip strip, const QString &directory, DeskStart start);
