#pragma once

#include <QIcon>
#include <QSplitter>
#include <functional>

inline constexpr int dividerWidth = 8;
QSplitter *makeDivider(Qt::Orientation axis, QWidget *page, std::function<void(QSplitter *)> committed,
                       std::function<void(QSplitter *)> review, std::function<void()> protectionChanged);
bool dividerFixed(const QSplitter *split);
void setDividerFixed(QSplitter *split, bool fixed);
void moveDivider(QSplitter *branch, int percent);
bool dividerCaptured(const QWidget *page);
void cancelDividerDrag(const QWidget *page);
class QDialog;
struct SplitPlan {
    QString anchor, side;
    int percent = 50;
    bool floating = false; // Local projection; side and percent describe the retained dock seat.
    bool shareEdited = false;
};

enum class SplitTool { Shell, Folder, Program, Agent };

struct SplitSource {
    QString tab, pane, label;
};

struct Ticket;
QString splitSide(const QString &action);
QDialog *chooseSplit(QWidget *parent, const QString &space, const Ticket &target,
                     bool hostAllowed, const QString &project, const QString &best, std::function<QIcon(const QString &, int)> preview,
                     const QList<SplitSource> &existing, std::function<void(SplitPlan, SplitSource, SplitTool)> commit,
                     const QString &selected, const class KeyTable &keys, bool autoBalance);
