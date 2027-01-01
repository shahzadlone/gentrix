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
