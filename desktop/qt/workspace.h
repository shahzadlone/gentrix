#pragma once
#include <functional>
#include <QString>

class QHBoxLayout;
class QStackedWidget;
class QPushButton;
class QWidget;
struct InputFence;

// The strip owns presentation order. The coordinator owns tab membership.
struct Strip {
    std::function<QPushButton *(const QString &, QWidget *)> add;
    std::function<void(QPushButton *, QWidget *)> remove;
    std::function<bool(const QString &)> navigate;
};

void openWorkspace(QStackedWidget *pages, QHBoxLayout *header, QHBoxLayout *body, InputFence &fence,
                   bool readOnly, Strip strip);
