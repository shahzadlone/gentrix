#pragma once

#include <QWidget>
#include <functional>
#include <optional>

class QMenu;
class QToolButton;

// Child of a single tab page. Every restore action follows the existing leaf,
// not a visible index, a tab name, or the current pane in another window.
class PaneTray final : public QWidget {
public:
    PaneTray(QWidget *page, std::function<void(QWidget *)> restore);
    void add(QWidget *leaf);
    void remove(QWidget *leaf);
    bool contains(QWidget *leaf) const { return items.contains(leaf); }
    int count() const { return int(items.size()); }
    int stripHeight() const;
    void position(int top);
    bool above() const { return upper; }
    std::function<void()> moved;

private:
    bool eventFilter(QObject *watched, QEvent *event) override;
    void corner(bool top, bool left);
    void updateCount();
    QMenu *menu;
    QToolButton *handle, *list, *all;
    QHash<QWidget *, QToolButton *> items;
    std::function<void(QWidget *)> restore;
    bool upper = false, left = false;
    std::optional<QPoint> origin;
    int offset = 0;
};
