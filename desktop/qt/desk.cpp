#include "desk.h"
#include "colors.h"
#include "drop_marker.h"
#include "focus_desk.h"
#include "list_activation.h"
#include "private_copy.h"
#include "profile.h"
#include "scene.h"
#include "search.h"
#include "spaces.h"
#include "announce.h"
#include "tab_list.h"
#include "terminal.h"
#include "temporary.h"
#include "workspace.h"

#include <QAction>
#include <QApplication>
#include <QButtonGroup>
#include <QElapsedTimer>
#include <QFocusEvent>
#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QKeyEvent>
#include <QLabel>
#include <QMouseEvent>
#include <QPointer>
#include <QPushButton>
#include <QRegion>
#include <QScreen>
#include <QScrollArea>
#include <QScrollBar>
#include <QShortcut>
#include <QStackedWidget>
#include <QStyle>
#include <QHash>
#include <QTimer>
#include <QToolButton>
#include <QWheelEvent>
#include <algorithm>
#include <limits>
#include <utility>

namespace {

// Tab order is local presentation. Each button owns a stable connection to its
// page, never an index into the stack. Moving focus is not an activation.
class Tabs final : public QScrollArea {
public:
    Tabs(QStackedWidget *pages, QHBoxLayout *top, QHBoxLayout *body, QHBoxLayout *bottom)
        : pages(pages), top(top), body(body), bottom(bottom), dock(top)
    {
        handle = new QToolButton;
        handle->setObjectName("showTabs");
        handle->setText("Tabs · F6");
        handle->setAccessibleName("Reveal tabs");
        handle->setFocusPolicy(Qt::TabFocus);
        handle->setToolTip("Reveal tabs · F6 to explore · Settings → Tabs to restore");
        deskStyle(handle, "QToolButton { padding: 6px; border: 1px solid palette(mid); border-radius: 6px; }"
                          "QToolButton:hover, QToolButton:focus { border-color: palette(link); }");
        handle->hide();
        handle->installEventFilter(this);
        top->addWidget(handle, 0, Qt::AlignLeft);
        top->addWidget(this, 1);
        // Leave the unused width here, not between the mark and wordmark,
        // when the strip is hidden or on another edge.
        top->addStretch();
        connect(handle, &QToolButton::clicked, this, &Tabs::toggleFocus);
        conceal.setSingleShot(true);
        connect(&conceal, &QTimer::timeout, this, &Tabs::updateVisibility);
        connect(qApp, &QApplication::focusChanged, this, [this](QWidget *, QWidget *) {
            if (!persistent() && isVisible())
                conceal.start(0);
        });
        setAccessibleName("Tabs");
        setObjectName("tabStrip");
        setMinimumWidth(horizontalMinimum);
        setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        setFocusPolicy(Qt::NoFocus);
        setFrameShape(NoFrame);
        setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        setWidgetResizable(true);
        setWidget(new QWidget);
        widget()->setObjectName("tabs");
        row = new QHBoxLayout(widget());
        row->setContentsMargins(inset, inset, inset, inset);
        row->setSpacing(6);
        row->setAlignment(Qt::AlignLeft);
        row->setSizeConstraint(QLayout::SetMinimumSize);
        marker = new DropMarker(widget());
        marker->setObjectName("drop");
        marker->setAttribute(Qt::WA_TransparentForMouseEvents);
        marker->hide();
        for (auto *edge : {before, after}) {
            const bool left = edge == before;
            edge->setObjectName(left ? "tabsBefore" : "tabsAfter");
            edge->setFocusPolicy(Qt::NoFocus);
            deskStyle(edge, "QToolButton { border: 1px solid palette(mid); border-radius: 6px; }"
                                "QToolButton:hover { border-color: palette(link); }"
                                "QToolButton:disabled { color: palette(shadow); }");
            edge->hide();
            connect(edge, &QToolButton::clicked, this, [this, left] { reveal(left); });
            edge->setContextMenuPolicy(Qt::CustomContextMenu);
            connect(edge, &QToolButton::customContextMenuRequested, this, [this, left] {
                showHidden(left, QApplication::focusWidget());
            });
        }
        more->setObjectName("moreTabs");
        more->setText("▾");
        more->setFocusPolicy(Qt::NoFocus);
        more->setAccessibleName("More tabs");
        more->setToolTip("More tabs · F6 then M");
        deskStyle(more, "QToolButton { border: 1px solid palette(mid); border-radius: 6px; }"
                            "QToolButton:hover { border-color: palette(link); }");
        more->hide();
        connect(more, &QToolButton::clicked, this, [this] { showList(active); });
        for (auto *bar : {horizontalScrollBar(), verticalScrollBar()}) {
            connect(bar, &QScrollBar::valueChanged, this, &Tabs::counts);
            connect(bar, &QScrollBar::valueChanged, this, [this] {
                // An arrow or wheel can hide a focused tab without a
                // focus change. Never let the old release open it.
                if (activation.armed() && !inSight(focusWidget())) activation.cancel();
            });
            connect(bar, &QScrollBar::rangeChanged, this, &Tabs::counts);
        }
        connect(&scroll, &QTimer::timeout, this, [this] {
            reveal(edge == before);
            if (!edge->isEnabled())
                scroll.stop();
        });
        relayout.setSingleShot(true);
        connect(&relayout, &QTimer::timeout, this, &Tabs::layoutEdges);
        hide(); // The first actual tab decides visibility and placement.
    }

    void setDisplay(const QString &setting, const QJsonObject &display)
    {
        distance = setting == "off" ? 0 : setting == "deliberate" ? 96 : setting == "fast" ? 24 : 48;
        remainder = 0;
        setToolTip(distance ? "Wheel to reveal tabs without switching · F6 to explore" :
                              "Tab wheel off · F6 to explore");
        const auto side = display["tab_edge"].toString();
        const auto mode = display["tab_visibility"].toString();
        const auto labels = display["tab_labels"].toString();
        const bool fill = display["tab_fill"] == "even";
        const int width = display["tab_width"].toInt();
        const int scale = display["tab_text"].toInt();
        if (side == placement && mode == visibility && labels == labelMode && fill == even && width == railWidth && scale == textScale)
            return;
        cancelDrag();
        priorClick.clear();
        visibility = mode;
        labelMode = labels;
        even = fill;
        railWidth = width;
        textScale = scale;
        if (side != placement) {
            // All four slots have the same parent. Move only the scroll area,
            // never its pages, their focus proxies, or the terminal streams.
            dock->removeWidget(this);
            placement = side;
            vertical = side == "left" || side == "right";
            dock = vertical ? body : side == "bottom" ? bottom : top;
            // Focus and the live pages alternate in one slot. Stay outside
            // both even if the profile changes while one of them is hidden.
            if (vertical)
                dock->insertWidget(side == "right" ? body->indexOf(pages) + 1 : body->indexOf(focusDesk), this);
            else if (dock == top)
                dock->insertWidget(1, this, 1);
            else
                dock->addWidget(this, 1);
            row->setDirection(vertical ? QBoxLayout::TopToBottom : QBoxLayout::LeftToRight);
            setViewportMargins(0, 0, 0, 0);
            for (auto *control : {before, after, more})
                control->hide();
            horizontalScrollBar()->setValue(0);
            verticalScrollBar()->setValue(0);
        }
        row->setAlignment(vertical ? Qt::AlignTop : even ? Qt::Alignment() : Qt::AlignLeft);
        for (int i = 0; i < row->count(); ++i)
            fit(static_cast<TabButton *>(row->itemAt(i)->widget()), i);
        sizeStrip();
        updateVisibility();
        revealFocus = true;
        relayout.start(0);
    }

    void setLegends(const TabBindings &labels, const TabBindings &held)
    {
        const bool changed = labels != bindings;
        if (!changed && held == caps)
            return;
        bindings = labels;
        caps = held;
        refreshPositions(0, changed);
    }

    TabButton *add(const QString &id, QWidget *page)
    {
        auto *tab = new TabButton(id, widget());
        tab->describe(id.toHtmlEscaped(), "Arrows to explore, M for all tabs, Page Up or Page Down for hidden tabs before or after, release Enter or Space to open, Ctrl+Left or Ctrl+Right to move");
        tab->setCheckable(true);
        // A sole autoExclusive button can toggle itself off when a space
        // restores its active tab. A group keeps even one tab selected.
        selection.addButton(tab);
        // Only the explicit left-button path takes focus. In particular a
        // middle click must not send a background terminal any input.
        tab->setFocusPolicy(Qt::TabFocus);
        tab->installEventFilter(this);
        if (!order.contains(id))
            order.append(id);
        tab->setPinned(pins.contains(id));
        visible.insert(id, tab);
        const int index = positionOf(tab);
        tab->canEditInPlace = [this, tab] {
            if (pressed || middle || (tab->hasFocus() && revealFocused(tab))) return false;
            priorClick.clear();
            return true;
        };
        connect(tab->pin, &QAction::triggered, this, [this, tab, id] {
            if (!tab->canEditInPlace()) return;
            if (tab->pinned)
                pins.removeOne(id);
            else
                pins.prepend(id);
            tab->setPinned(!tab->pinned);
            place(tab, positionOf(tab));
        });
        row->insertWidget(index, tab);
        fit(tab, index);
        totalsChanged = true;
        refreshPositions(qMax(0, index - 1));
        tab->show();
        pages->addWidget(page);
        connect(tab, &QPushButton::clicked, this, [this, tab, page, id] {
            cancelDrag();
            active = tab;
            pages->setCurrentWidget(page);
            window()->setWindowTitle("Gentrix · " + id);
            revealTab(tab);
            page->setFocus();
        });
        if (!active) {
            sizeStrip();
            active = tab;
            tab->setChecked(true);
            window()->setWindowTitle("Gentrix · " + id);
        }
        updateVisibility();
        relayout.start(0);
        return tab;
    }

    void remove(TabButton *tab, QWidget *page)
    {
        if (pressed == tab || anchor == tab)
            cancelDrag();
        const auto index = row->indexOf(tab);
        const bool selected = active == tab;
        if (tab->hasFocus())
            setFocus(); // Do not route a pending Enter to another tab or the guest.
        if (selected)
            active = nullptr;
        visible.remove(tab->id);
        row->removeWidget(tab);
        delete tab;
        totalsChanged = true;
        // The workspace retains parked pages, including private selections and
        // split proportions. Removing a strip entry is not a lifecycle event.
        pages->removeWidget(page);
        if (selected && row->count()) {
            active = static_cast<TabButton *>(row->itemAt(qMin(index, row->count() - 1))->widget());
            active->setChecked(true);
            pages->setCurrentWidget(pages->findChild<QWidget *>(active->id, Qt::FindDirectChildrenOnly));
            window()->setWindowTitle("Gentrix · " + active->id);
        } else if (selected) {
            window()->setWindowTitle({});
        }
        refreshPositions(qMax(0, index - 1));
        updateVisibility();
        relayout.start(0);
    }

    bool navigate(const QString &which)
    {
        if (!active || row->count() == 0)
            return false;
        if (which == "list") {
            showList(active, QApplication::focusWidget());
            return true;
        }
        const int target = stripDestination(which, row->indexOf(active), row->count());
        if (target < 0)
            return false;
        static_cast<QPushButton *>(row->itemAt(target)->widget())->click();
        return true;
    }

    QPointer<SpaceDrop> spaceDrop;
    QPointer<FocusDesk> focusDesk;
    QPointer<KeyTable> keys;
    bool pointing() const
    {
        return (pressed && (!dragging || rect().contains(mapFromGlobal(pointer)))) ||
               (choices && choices->pointing());
    }

    void revised(TabButton *tab)
    {
        // A new split or a departing pane can change the eventual input
        // recipient without changing the tab button or its strip position.
        activation.revoke(tab);
        if (pressed == tab || anchor == tab) cancelDrag();
        if (middle == tab) middle.clear();
        if (priorClick == tab) priorClick.clear();
        if (choices && choices->isVisible()) choices->revised(tab);
    }

    QList<TabButton *> ordered() const
    {
        QList<TabButton *> result;
        result.reserve(row->count());
        for (int i = 0; i < row->count(); ++i)
            result.append(static_cast<TabButton *>(row->itemAt(i)->widget()));
        return result;
    }

    void toggleFocus()
    {
        if (!active)
            return;
        if (hasFocus() || isAncestorOf(QApplication::focusWidget())) {
            returnToView();
        } else {
            expose();
            active->setFocus();
        }
    }

private:
    void returnToView()
    {
        if (focusDesk && focusDesk->isVisible()) focusDesk->enter();
        else if (auto *page = pages->currentWidget()) page->setFocus();
    }

    // Keep the original order intact while pinned. Both orders include tabs
    // temporarily out of this space so switching spaces never discards a pin.
    int positionOf(const TabButton *tab) const
    {
        int index = 0;
        if (tab->pinned) {
            for (const auto &id : pins) {
                if (id == tab->id)
                    break;
                index += visible.contains(id);
            }
        } else {
            bool preceding = true;
            for (const auto &id : order) {
                const auto *other = visible.value(id);
                if (other == tab)
                    preceding = false;
                else if (other && (preceding || other->pinned))
                    ++index;
            }
        }
        return index;
    }

    static bool sameGroup(TabButton *one, TabButton *two)
    {
        return one->pinned == two->pinned;
    }

    bool persistent() const
    {
        return visibility == "always" || (visibility == "multiple" && row->count() > 1);
    }

    void expose()
    {
        if (!isHidden() || !row->count())
            return;
        show();
        revealFocus = true;
        relayout.start(0);
    }

    void updateVisibility()
    {
        if (!row->count()) {
            handle->hide();
            hide();
            return;
        }
        const bool keep = persistent();
        handle->setVisible(!keep);
        if (keep || hasFocus() || isAncestorOf(QApplication::focusWidget()) || pressed ||
            (choices && choices->isVisible()) || (visibility == "hover" && (handle->underMouse() || underMouse())))
            expose();
        else
            hide();
    }

    void enterEvent(QEnterEvent *event) override
    {
        QScrollArea::enterEvent(event);
        if (visibility == "hover")
            conceal.stop();
    }

    void leaveEvent(QEvent *event) override
    {
        QScrollArea::leaveEvent(event);
        if (visibility == "hover")
            conceal.start(350);
    }

    void fit(TabButton *tab, int index)
    {
        QFont label = font();
        if (label.pointSizeF() > 0)
            label.setPointSizeF(label.pointSizeF() * textScale / 100);
        else
            label.setPixelSize(qMax(1, label.pixelSize() * textScale / 100));
        tab->fit(vertical, even && !vertical, label, labelMode);
        row->setStretch(index, even && !vertical ? 1 : 0);
    }

    // Leave a complete, readable tab between the two counters and chooser.
    static constexpr int counter = 48, chooser = 32, inset = 2;
    static constexpr int horizontalMinimum = 2 * counter + chooser + 2 * inset + 140;

    void sizeStrip()
    {
        if (vertical) {
            setMaximumSize(railWidth, QWIDGETSIZE_MAX);
            setMinimumSize(140, 160);
            setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Expanding);
        } else {
            const int height = row->count() ? row->itemAt(0)->widget()->sizeHint().height() + 6 : 46;
            setMaximumSize(QWIDGETSIZE_MAX, height);
            setMinimumSize(horizontalMinimum, height);
            setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        }
        updateGeometry();
    }

    QSize sizeHint() const override
    {
        return vertical ? QSize(railWidth, 200) : QScrollArea::sizeHint();
    }

    void refreshPositions(int first, bool updateLabels = true)
    {
        for (int i = first; i < row->count(); ++i) {
            auto *tab = static_cast<TabButton *>(row->itemAt(i)->widget());
            const bool last = i + 1 == row->count();
            if (updateLabels)
                tab->setPosition(i + 1, row->count(), bindings);
            tab->showKeys(i + 1, last, caps);
        }
        if (updateLabels && choices && choices->isVisible())
            choices->refreshBindings();
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (event->type() == QEvent::WindowDeactivate) {
            priorClick.clear();
            middle.clear();
        }
        if (object == handle && visibility == "hover") {
            if (event->type() == QEvent::Enter)
                expose();
            if (event->type() == QEvent::Leave)
                conceal.start(350);
        }
        if (object == widget() && (event->type() == QEvent::LayoutRequest || event->type() == QEvent::Resize))
            relayout.start(0);
        auto *tab = dynamic_cast<TabButton *>(object);
        if (!tab)
            return QScrollArea::eventFilter(object, event);
        if (activation.filter(tab, pressed || middle ? nullptr : tab, event, tab->previewPanes)) {
            if (activation.armed() && revealFocused(tab)) activation.cancel();
            return true;
        }
        if (middle == tab && (event->type() == QEvent::UngrabMouse || event->type() == QEvent::Hide ||
                              event->type() == QEvent::TouchCancel))
            middle.clear();
        switch (event->type()) {
        case QEvent::FocusIn:
            if (static_cast<QFocusEvent *>(event)->reason() != Qt::MouseFocusReason)
                revealTab(tab);
            break;
        case QEvent::Wheel:
            wheelEvent(static_cast<QWheelEvent *>(event));
            return true;
        case QEvent::FocusOut:
        case QEvent::UngrabMouse:
        case QEvent::WindowDeactivate:
        case QEvent::WindowBlocked:
        case QEvent::TouchCancel:
        case QEvent::Hide:
            if (pressed == tab)
                cancelDrag();
            break;
        case QEvent::KeyPress: {
            auto *key = static_cast<QKeyEvent *>(event);
            if (!key->isAutoRepeat()) revealedMove = false;
            const int index = row->indexOf(tab);
            int next = index;
            switch (key->key()) {
            case Qt::Key_S:
                if (!key->isAutoRepeat() && key->modifiers() == Qt::NoModifier && !pressed)
                    if (auto *toggle = window()->findChild<QToolButton *>("toggleRail"))
                        toggle->click();
                return true;
            case Qt::Key_M:
                if (!key->isAutoRepeat() && key->modifiers() == Qt::NoModifier && !pressed)
                    showList(tab);
                return true;
            case Qt::Key_PageUp:
            case Qt::Key_PageDown:
                if (!key->isAutoRepeat() && key->modifiers() == Qt::NoModifier &&
                    activation.available(tab, tab) && !layoutCommit(*key))
                    showHidden(key->key() == Qt::Key_PageUp, tab);
                return true;
            case Qt::Key_Home: next = 0; break;
            case Qt::Key_End: next = row->count() - 1; break;
            case Qt::Key_Left: next += mirrored() ? 1 : -1; break;
            case Qt::Key_Right: next += mirrored() ? -1 : 1; break;
            case Qt::Key_Up: --next; break;
            case Qt::Key_Down: ++next; break;
            case Qt::Key_Escape:
            case Qt::Key_Tab:
            case Qt::Key_Backtab:
                cancelDrag();
                returnToView();
                return true;
            default: return false;
            }
            if (!pressed && next >= 0 && next < row->count()) {
                if (key->modifiers() == Qt::ControlModifier) {
                    if (revealedMove || (revealedMove = revealFocused(tab))) return true;
                    // Home and End stay within the current reorder group.
                    while (next != index && !sameGroup(tab, static_cast<TabButton *>(row->itemAt(next)->widget())))
                        next += next > index ? -1 : 1;
                    if (next != index)
                        moveTab(tab, next);
                } else {
                    row->itemAt(next)->widget()->setFocus();
                }
            }
            return true;
        }
        case QEvent::MouseButtonDblClick:
        case QEvent::MouseButtonPress: {
            auto *mouse = static_cast<QMouseEvent *>(event);
            middle.clear();
            if (pressed || mouse->buttons() != mouse->button()) {
                cancelDrag();
                priorClick.clear();
                return true;
            }
            if (mouse->button() == Qt::MiddleButton) {
                priorClick.clear();
                if (event->type() == QEvent::MouseButtonPress && !pressed && mouse->modifiers() == Qt::NoModifier &&
                    mouse->buttons() == Qt::MiddleButton && hit(mouse->globalPosition().toPoint()) == tab) {
                    middle = tab;
                    middleOrigin = mouse->globalPosition().toPoint();
                }
                return true;
            }
            if (mouse->button() != Qt::LeftButton)
                break;
            // Native double clicks are press/release/double-click/release.
            // By the second press an inactive tab has already been selected.
            const bool second = event->type() == QEvent::MouseButtonDblClick;
            const bool eligible = mouse->modifiers() == Qt::NoModifier && active == tab && window()->isActiveWindow();
            rename = second && eligible && priorClick == tab;
            priorClick.clear();
            rememberClick = !second && eligible;
            tab->setFocus(Qt::MouseFocusReason);
            pressed = tab;
            origin = mouse->globalPosition().toPoint();
            tab->setDown(true);
            return true;
        }
        case QEvent::MouseMove: {
            const auto pos = static_cast<QMouseEvent *>(event)->globalPosition().toPoint();
            if (middle == tab) {
                if ((pos - middleOrigin).manhattanLength() >= QApplication::startDragDistance())
                    middle.clear();
                return true;
            }
            if (pressed != tab)
                break;
            if (!dragging && (pos - origin).manhattanLength() < QApplication::startDragDistance())
                return true;
            dragging = true;
            tab->setDown(false);
            const auto here = mapFromGlobal(pos);
            auto *next = before->isVisible() && before->geometry().contains(here) ? before :
                         after->isVisible() && after->geometry().contains(here) ? after : nullptr;
            if (edge != next) {
                edge = next;
                scroll.stop();
                if (edge && edge->isEnabled())
                    scroll.start(360);
            }
            pointer = pos;
            auto *candidate = hit(pos);
            if (candidate && (candidate == tab || !sameGroup(tab, candidate))) candidate = nullptr;
            if (anchor != candidate) {
                anchor = candidate;
                marker->invalidate();
            }
            if (spaceDrop)
                spaceDrop->hover(pos);
            showDrop();
            return true;
        }
        case QEvent::MouseButtonRelease: {
            auto *mouse = static_cast<QMouseEvent *>(event);
            if (mouse->button() == Qt::MiddleButton) {
                const auto pos = mouse->globalPosition().toPoint();
                const bool review = middle == tab && mouse->modifiers() == Qt::NoModifier && !pressed &&
                    (pos - middleOrigin).manhattanLength() < QApplication::startDragDistance() && hit(pos) == tab;
                middle.clear();
                if (review)
                    if (auto *action = tab->findChild<QAction *>("reviewTabPark"); action && action->isEnabled())
                        action->trigger();
                return true;
            }
            if (mouse->button() != Qt::LeftButton || pressed != tab)
                break;
            auto *target = hit(mouse->globalPosition().toPoint());
            const bool click = !dragging && target == tab;
            const bool move = dragging && target && target == anchor && hit(pointer) == anchor &&
                              marker->displayed() && marker->geometry() == dropBounds();
            if (dragging && !target && spaceDrop)
                spaceDrop->release(tab->id, mouse->globalPosition().toPoint());
            const bool edit = click && rename && active == tab && window()->isActiveWindow();
            if (click && rememberClick)
                priorClick = tab;
            cancelDrag();
            if (edit) {
                if (auto *action = tab->findChild<QAction *>("renameTab")) {
                    action->trigger();
                    return true;
                }
            }
            if (click)
                tab->click();
            else if (move)
                moveTab(tab, row->indexOf(target));
            return true;
        }
        default: break;
        }
        return QScrollArea::eventFilter(object, event);
    }

    void showList(QPushButton *highlight, QWidget *origin = nullptr)
    {
        if (choices && choices->isVisible())
            return choices->setFocus();
        if (highlight) {
            expose();
            window()->layout()->activate();
            choices = new TabList(this, row, highlight, origin);
        }
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (event->key() == Qt::Key_Escape)
            returnToView();
        else if (active && (event->key() == Qt::Key_Left || event->key() == Qt::Key_Right ||
                            event->key() == Qt::Key_Up || event->key() == Qt::Key_Down))
            active->setFocus();
        else
            event->accept();
    }

    void resizeEvent(QResizeEvent *event) override
    {
        QScrollArea::resizeEvent(event);
        relayout.start(0);
    }

    QScrollBar *axis() const { return vertical ? verticalScrollBar() : horizontalScrollBar(); }
    int extent(const QSize &size) const { return vertical ? size.height() : size.width(); }
    // QScrollArea measures from the leading edge, including in RTL. Keep
    // order, counts and reveal in that coordinate system; mirror only X.
    bool mirrored() const { return !vertical && isRightToLeft(); }
    int leading(const QRect &r) const { return vertical ? r.top() : mirrored() ? widget()->width() - 1 - r.right() : r.left(); }
    int trailing(const QRect &r) const { return vertical ? r.bottom() : mirrored() ? widget()->width() - 1 - r.left() : r.right(); }

    void changeEvent(QEvent *event) override
    {
        QScrollArea::changeEvent(event);
        if (event->type() == QEvent::LayoutDirectionChange) {
            cancelDrag();
            // At offset zero the scrollbar does not signal a change, but
            // the content origin still moves to the opposite physical edge.
            scrollContentsBy(0, 0);
            revealFocus = true;
            relayout.start(0);
        }
    }

    bool inSight(QWidget *tab) const
    {
        return tab && viewport()->rect().contains(tab->mapTo(viewport(), tab->rect().center()));
    }

    bool revealFocused(QWidget *tab)
    {
        if (inSight(tab)) return false;
        revealTab(tab);
        announce(tab, "Focused tab shown. Check it and press again.");
        return true;
    }

    void revealTab(QWidget *tab)
    {
        revealed = tab;
        const auto r = tab->geometry();
        const int span = extent(viewport()->size());
        auto *bar = axis();
        if (leading(r) < bar->value() + inset) bar->setValue(leading(r) - inset);
        else if (trailing(r) >= bar->value() + span - inset) bar->setValue(trailing(r) + 1 + inset - span);
    }

    QRect dropBounds() const
    {
        const auto r = anchor->geometry();
        // The outer gutter can be narrower than the inter-tab gap. Keep
        // the center of the marker inside the content at either extreme.
        if (vertical) {
            const int y = r.y() > pressed->y() ? r.bottom() + 2 : r.top() - 4;
            return {r.x(), qBound(0, y, widget()->height() - 3), r.width(), 3};
        }
        const int x = r.x() > pressed->x() ? r.right() + 2 : r.left() - 4;
        return {qBound(0, x, widget()->width() - 3), r.y(), 3, r.height()};
    }

    void showDrop()
    {
        // Reflow may move the shown tab away from a stationary pointer.
        // Only a new pointer move can nominate its replacement, never paint.
        if (anchor && hit(pointer) != anchor) anchor = nullptr;
        if (!anchor) {
            marker->hide();
            return;
        }
        const auto bounds = dropBounds();
        if (marker->geometry() != bounds) {
            marker->invalidate();
            marker->setGeometry(bounds);
        }
        marker->show();
    }

    void layoutEdges()
    {
        // Coalesce a batch of additions/removals into one pass for the
        // unchanged prefix, whose position stayed put but total changed.
        if (totalsChanged) {
            totalsChanged = false;
            refreshPositions(0);
        }
        if (isHidden())
            return;
        const int lane = vertical ? 36 : counter, menu = vertical ? 0 : chooser;
        // Decide from unconstrained labels, never the previous viewport. A
        // wide button must not count as hidden on both sides, or consume two
        // arrow presses. Clear the cap when returning to a vertical strip.
        int needed = 2 * inset;
        for (int i = 0; !vertical && i < row->count() && needed <= width(); ++i) {
            auto *tab = row->itemAt(i)->widget();
            needed += (i ? row->spacing() : 0) + (even ? tab->minimumSizeHint() : tab->sizeHint()).width();
        }
        const bool overflow = vertical ? row->minimumSize().height() > height() : row->count() > 1 && needed > width();
        const int cap = vertical ? QWIDGETSIZE_MAX : width() - 2 * inset - (overflow ? 2 * lane + menu : 0);
        for (int i = 0; i < row->count(); ++i) {
            auto *tab = row->itemAt(i)->widget();
            if (tab->maximumWidth() != cap)
                tab->setMaximumWidth(cap);
        }
        row->activate();
        const auto margins = !overflow ? QMargins{} : vertical ? QMargins(0, lane, 0, lane)
                             : mirrored() ? QMargins(lane + menu, 0, lane, 0)
                                          : QMargins(lane, 0, lane + menu, 0);
        if (viewportMargins() != margins)
            setViewportMargins(margins);
        if (overflow == before->isHidden()) {
            more->setVisible(overflow);
            before->setVisible(overflow);
            after->setVisible(overflow);
            remainder = 0;
        }
        if (overflow && vertical) {
            before->setGeometry(2, 0, width() - 4, lane - 4);
            after->setGeometry(2, height() - lane + 4, width() - 40, lane - 4);
            more->setGeometry(width() - 34, height() - lane + 4, 32, lane - 4);
        } else if (overflow) {
            const auto laneRect = [this](int x, int span) {
                return QStyle::visualRect(layoutDirection(), rect(), QRect(x, 3, span - 4, height() - 6));
            };
            before->setGeometry(laneRect(0, lane));
            after->setGeometry(laneRect(width() - lane - menu + 4, lane));
            more->setGeometry(laneRect(width() - menu + 4, menu));
        }
        if (revealFocus) {
            revealFocus = false;
            if (auto *tab = widget()->focusWidget(); tab && tab->hasFocus())
                revealTab(tab);
            else if (active)
                revealTab(active);
        } else if (!pressed && (revealed || active)) {
            // Follow the explored identity across title, map and window
            // changes without activating it or snapping back to the writer.
            revealTab(revealed ? revealed.data() : active);
        }
        if (choices && choices->isVisible())
            choices->place();
        if (dragging) showDrop();
        counts();
    }

    void describeCounts(const QString &summary)
    {
        if (summary == accessibleDescription()) return;
        setAccessibleDescription(summary);
        more->setAccessibleDescription(summary);
        if (choices && choices->isVisible()) choices->updateCounts();
    }

    void counts()
    {
        if (before->isHidden()) return describeCounts("All tabs visible");
        const auto start = axis()->value();
        const auto end = start + extent(viewport()->size());
        int left = 0, right = 0;
        for (int i = 0; i < row->count(); ++i) {
            const auto rect = row->itemAt(i)->geometry();
            left += leading(rect) < start;
            right += trailing(rect) >= end;
        }
        if (mirrored()) std::swap(left, right);
        auto describe = [this](QToolButton *button, int n, bool left) {
            button->setEnabled(n != 0);
            const QString label = vertical ? (left ? "⌃ %1" : "%1 ⌄") : (left ? "‹ %1" : "%1 ›");
            button->setText(label.arg(n));
            const auto name = QString("%1 tabs partly or fully hidden ").arg(n) +
                (vertical ? (left ? "above" : "below") : (left ? "on the left" : "on the right"));
            button->setAccessibleName(name);
            button->setToolTip(name + " · Click to reveal · Right-click to list nearest first · F6 then " +
                               (button == before ? "Page Up" : "Page Down"));
        };
        describe(mirrored() ? after : before, left, true);
        describe(mirrored() ? before : after, right, false);
        const QString summary = vertical ? "%1 tabs hidden above, %2 below" : "%1 tabs hidden left, %2 right";
        describeCounts(summary.arg(left).arg(right) + " · Home and End reveal the first and last");
    }

    TabButton *nearestHidden(bool earlier) const
    {
        const int start = axis()->value(), end = start + extent(viewport()->size());
        for (int i = 0; i < row->count(); ++i) {
            auto *item = row->itemAt(earlier ? row->count() - 1 - i : i);
            const auto rect = item->geometry();
            if (earlier ? leading(rect) < start : trailing(rect) >= end)
                return static_cast<TabButton *>(item->widget());
        }
        return nullptr;
    }

    void reveal(bool earlier)
    {
        if (auto *tab = nearestHidden(earlier)) revealTab(tab);
    }

    void showHidden(bool earlier, QWidget *origin)
    {
        if (pressed || middle || (choices && choices->isVisible())) return;
        const auto side = vertical ? (earlier ? "above" : "below") : (earlier != mirrored() ? "on the left" : "on the right");
        if (auto *tab = before->isHidden() ? nullptr : nearestHidden(earlier))
            choices = new TabList(this, row, tab, origin, QString("Hidden %1").arg(side), earlier);
        else if (origin)
            announce(origin, QString("No tabs hidden %1.").arg(side));
    }

    void wheelEvent(QWheelEvent *event) override
    {
        event->accept();
        if (!distance || before->isHidden() || pressed || event->phase() == Qt::ScrollMomentum ||
            event->phase() == Qt::ScrollEnd || event->modifiers() & (Qt::AltModifier | Qt::ControlModifier | Qt::MetaModifier)) {
            remainder = 0;
            return;
        }
        const bool pixels = !event->pixelDelta().isNull();
        const auto delta = pixels ? event->pixelDelta() : event->angleDelta();
        const bool horizontal = qAbs(delta.x()) > qAbs(delta.y());
        if (vertical && horizontal) {
            remainder = 0;
            event->ignore();
            return;
        }
        const int amount = horizontal ? (mirrored() ? -delta.x() : delta.x()) : delta.y();
        if (!amount)
            return;
        if (event->phase() == Qt::ScrollBegin || !lastWheel.isValid() || lastWheel.elapsed() > 320 ||
            pixelWheel != pixels || horizontalWheel != horizontal || (remainder < 0) != (amount < 0))
            remainder = 0;
        pixelWheel = pixels;
        horizontalWheel = horizontal;
        lastWheel.start();
        const int threshold = pixels ? distance : distance * 120 / 48;
        remainder += qBound(-3 * threshold, amount, 3 * threshold);
        while (qAbs(remainder) >= threshold) {
            reveal(amount > 0);
            remainder += amount > 0 ? -threshold : threshold;
        }
    }

    TabButton *hit(QPoint global) const
    {
        if (!viewport()->rect().contains(viewport()->mapFromGlobal(global)))
            return nullptr;
        return dynamic_cast<TabButton *>(widget()->childAt(widget()->mapFromGlobal(global)));
    }

    void cancelDrag()
    {
        scroll.stop();
        edge = nullptr;
        remainder = 0;
        if (spaceDrop)
            spaceDrop->cancel();
        if (pressed)
            pressed->setDown(false);
        pressed = anchor = nullptr;
        dragging = false;
        marker->hide();
    }

    void moveTab(TabButton *tab, int index)
    {
        const auto *anchor = static_cast<TabButton *>(row->itemAt(index)->widget());
        auto &group = tab->pinned ? pins : order;
        group.move(group.indexOf(tab->id), group.indexOf(anchor->id));
        place(tab, index);
    }

    void place(QPushButton *tab, int index)
    {
        const int previous = row->indexOf(tab);
        if (keys && previous != index) keys->orderChanged(KeyTable::OrderChange::Strip);
        const int first = qMin(index, previous);
        row->removeWidget(tab);
        row->insertWidget(index, tab, even && !vertical ? 1 : 0);
        refreshPositions(first);
        row->activate();
        revealTab(tab);
        counts();
    }

    QStackedWidget *pages;
    QBoxLayout *row;
    QHBoxLayout *top, *body, *bottom, *dock;
    QToolButton *handle;
    QString placement = "top", visibility = "always", labelMode = "full";
    int railWidth = 210, textScale = 100;
    bool even = false, vertical = false, revealFocus = false;
    QTimer conceal;
    QToolButton *before = new QToolButton(this), *after = new QToolButton(this), *edge = nullptr;
    QToolButton *more = new QToolButton(this);
    TabActivation activation;
    bool revealedMove = false;
    QPointer<TabList> choices;
    QPointer<QWidget> revealed;
    QTimer relayout, scroll;
    QElapsedTimer lastWheel;
    int distance = 48, remainder = 0;
    bool pixelWheel = false, horizontalWheel = false;
    DropMarker *marker;
    QStringList order, pins;
    QHash<QString, TabButton *> visible;
    QButtonGroup selection;
    bool totalsChanged = false;
    TabButton *active = nullptr;
    TabButton *pressed = nullptr;
    TabButton *anchor = nullptr;
    TabBindings bindings, caps;
    QPointer<QPushButton> priorClick, middle;
    QPoint middleOrigin;
    bool rename = false, rememberClick = false;
    QPoint origin, pointer;
    bool dragging = false;
};

// Use the available rectangles, not the bounding box of a virtual desktop:
// different display scales can leave unreachable gaps between them.
void fitDisplay(QWidget *window)
{
    if (!window->isVisible() || window->isMinimized() || window->isMaximized() || window->isFullScreen()) return;
    const auto *screen = window->screen();
    if (!screen) return;
    if (QGuiApplication::platformName().startsWith("wayland")) {
        // The compositor owns global placement, including monitor removal.
        const auto size = screen->availableGeometry().size();
        if (!size.isEmpty()) window->resize(window->size().boundedTo(size));
        return;
    }
    const auto frame = window->frameGeometry();
    const auto center = frame.center();
    QRegion visible;
    QRect nearest;
    auto best = std::numeric_limits<qint64>::max();
    for (const auto *display : screen->virtualSiblings()) {
        const auto area = display->availableGeometry();
        if (area.isEmpty()) continue;
        visible += area;
        const qint64 dx = center.x() - qBound(area.left(), center.x(), area.right());
        const qint64 dy = center.y() - qBound(area.top(), center.y(), area.bottom());
        const auto distance = dx * dx + dy * dy;
        if (distance < best) {
            best = distance;
            nearest = area;
        }
    }
    if (nearest.isEmpty() || (QRegion(frame) - visible).isEmpty()) return;
    const auto decorations = frame.size() - window->size();
    const auto size = window->size().boundedTo(nearest.size() - decorations).expandedTo(window->minimumSize());
    const auto outer = size + decorations;
    const auto x = qBound(nearest.left(), frame.left(), qMax(nearest.left(), nearest.right() + 1 - outer.width()));
    const auto y = qBound(nearest.top(), frame.top(), qMax(nearest.top(), nearest.bottom() + 1 - outer.height()));
    window->resize(size);
    window->move(x, y);
}

class Desk final : public QWidget {
public:
    Desk()
    {
        qApp->installEventFilter(this);
        // A single topology change can first report a removed screen, then
        // new scale and work areas. Let Qt migrate the native windows first.
        reflow.setSingleShot(true);
        connect(&reflow, &QTimer::timeout, this, [this] {
            fitDisplay(this);
            for (auto *window : QApplication::topLevelWidgets()) {
                if (window->windowType() != Qt::Dialog && window->windowType() != Qt::Tool) continue;
                for (auto *parent = window->parentWidget(); parent; parent = parent->parentWidget()) {
                    if (parent != this) continue;
                    fitDisplay(window);
                    break;
                }
            }
        });
        const auto changed = [this] { reflow.start(0); };
        const auto watch = [this, changed](QScreen *screen) {
            connect(screen, &QScreen::geometryChanged, this, changed);
            connect(screen, &QScreen::availableGeometryChanged, this, changed);
        };
        for (auto *screen : QGuiApplication::screens()) watch(screen);
        connect(qApp, &QGuiApplication::screenAdded, this, watch);
        connect(qApp, &QGuiApplication::screenRemoved, this, changed);
        contrast->setObjectName("appearanceWarning");
        contrast->setTextFormat(Qt::PlainText);
        contrast->setWordWrap(true);
        deskStyle(contrast, "color: palette(link-visited)");
        contrast->hide();
        typeWarning->setObjectName("typeFallback");
        typeWarning->setTextFormat(Qt::PlainText);
        typeWarning->setWordWrap(true);
        connect(scene, &DeskScene::typeChanged, this, [this] {
            const auto &warning = scene->type().warning;
            typeWarning->setText(warning);
            typeWarning->setVisible(!warning.isEmpty());
        });
        applyAppearance({});
    }

    bool applyAppearance(const QJsonObject &look)
    {
        scene->configure(look);
        const auto base = look["theme"].toString("Source");
        const auto colors = base == "Custom" ? look["custom"].toObject() : QJsonObject();
        const bool compact = look["density"] == "Compact";
        const bool resizeRows = compact != property("compactRows").toBool();
        if (resizeRows) setProperty("compactRows", compact);
        if (base == theme && colors == custom) {
            if (resizeRows) {
                for (auto *widget : findChildren<QWidget *>())
                    if (widget->property("deskStyle").toString().contains("rows("))
                        refreshDeskStyle(widget, palette());
            }
            return false;
        }
        theme = base;
        custom = colors;
        const bool adjusted = base == "Custom" && deskContrastAdjusted(look);
        contrast->setVisible(adjusted);
        if (adjusted)
            contrast->setText("Custom colors adjusted for contrast in this window · Saved colors unchanged.");
        const auto roles = deskColors(look);
        setPalette(roles);
        const auto children = findChildren<QWidget *>();
        for (auto *widget : children)
            widget->setPalette(roles);
        refreshDeskStyle(this, roles);
        for (auto *widget : children)
            refreshDeskStyle(widget, roles);
        return true;
    }

    InputFence fence;
    DeskScene *scene = new DeskScene(this);
    QLabel *brand = new QLabel("Gentrix", this);
    QWidget *viewerPane = nullptr;
    QString viewerTask;
    quint64 viewerNumber = 0;
    QLabel *contrast = new QLabel(this);
    QLabel *typeWarning = new QLabel(this);

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        const auto type = event->type();
        if (type == QEvent::KeyPress || type == QEvent::InputMethod || type == QEvent::Wheel ||
            type == QEvent::MouseButtonPress || type == QEvent::MouseButtonRelease ||
            type == QEvent::TouchUpdate || (type == QEvent::MouseMove && static_cast<QMouseEvent *>(event)->buttons())) {
            if (object->isWidgetType() && static_cast<QWidget *>(object)->window() == this)
                scene->deferBackground();
        }
        if (event->type() == QEvent::Polish && object->isWidgetType()) {
            auto *widget = static_cast<QWidget *>(object);
            auto *root = widget;
            while (root->parentWidget())
                root = root->parentWidget();
            if (root == this && widget != this) {
                widget->setPalette(palette());
                refreshDeskStyle(widget, palette());
            }
        }
        return false;
    }

    QTimer reflow;
    QString theme;
    QJsonObject custom;
};

std::unique_ptr<Desk> buildDesk(const QStringList &panes, bool readOnly, const QByteArray &selection,
                                bool temporary = false, const QString &directory = {}, DeskStart start = DeskStart::Normal)
{
    auto desk = std::make_unique<Desk>();
    desk->setWindowIcon(QIcon(":/weave.png"));
    desk->resize(1000, 640);
    desk->setObjectName("desk");
    deskStyle(desk.get(), deskWindowStyle());
    auto *layout = new QVBoxLayout(desk.get());
    layout->setContentsMargins(14, 8, 14, 10);
    layout->setSpacing(6);
    auto *header = new QHBoxLayout;
    layout->addLayout(header);
    auto *weave = new QLabel;
    weave->setPixmap(desk->windowIcon().pixmap(QSize(32, 32)));
    header->addWidget(weave);
    desk->brand->setObjectName("brand");
    header->addWidget(desk->brand);
    auto *pages = new QStackedWidget;
    auto *top = new QHBoxLayout;
    header->addLayout(top, 1);
    auto *body = new WorkspaceBody;
    body->addWidget(pages, 1);
    layout->addLayout(body, 1);
    auto *bottom = new QHBoxLayout;
    layout->addLayout(bottom);
    auto *tabs = new Tabs(pages, top, body, bottom);
    auto *hint = new QLabel("F6  Tabs    ·    ← →  Explore    ·    Ctrl + ← →  Move    ·    Enter  Open    ·    Esc  Return    ·    Ctrl + Shift + W  Close window");
    hint->setObjectName("keyboardHelp");
    hint->setWordWrap(true);
    layout->addWidget(hint);
    layout->addWidget(desk->contrast);
    layout->addWidget(desk->typeWarning);
    if (panes.isEmpty()) {
        openWorkspace(pages, header, body, desk->fence, readOnly, {
            [tabs](const QString &id, QWidget *page) { return tabs->add(id, page); },
            [tabs](TabButton *tab, QWidget *page) { tabs->remove(tab, page); },
            [tabs](const QString &which) { return tabs->navigate(which); },
            [tabs](SpaceDrop *drop, FocusDesk *focus) {
                tabs->spaceDrop = drop;
                tabs->focusDesk = focus;
            },
            [tabs](const QString &wheel, const QJsonObject &display) { tabs->setDisplay(wheel, display); },
            [window = desk.get()](const QJsonObject &look) { return window->applyAppearance(look); },
            [strip = QPointer<Tabs>(tabs)](const TabBindings &labels, const TabBindings &held) {
                if (strip)
                    strip->setLegends(labels, held);
            },
            [tabs] { return tabs->ordered(); },
            [tabs] { return tabs->pointing(); },
            [tabs](TabButton *tab) { tabs->revised(tab); }
        }, directory, start);
        tabs->keys = desk->fence.keys;
    } else {
        auto *warning = new QLabel;
        warning->setTextFormat(Qt::PlainText);
        warning->setWordWrap(true);
        deskStyle(warning, "color: palette(link-visited)");
        warning->hide();
        layout->addWidget(warning);
        auto *window = desk.get();
        auto refresh = watchProfile(window, [window] {
            return window->fence.composing || QApplication::activePopupWidget() || QApplication::activeModalWidget();
        }, [window, warning](const QJsonObject &data, const QString &error) {
            if (!data.isEmpty())
                window->applyAppearance(data["appearance"].toObject());
            warning->setText(error);
            warning->setVisible(!error.isEmpty());
        });
        refresh();
        const auto access = temporary ? (readOnly ? Access::TemporaryObserve : Access::TemporaryWrite)
                                      : (readOnly ? Access::Observe : Access::Write);
        for (const auto &id : panes)
            tabs->add(id, makePane(pages, id, access, desk->fence, {}, nullptr, selection));
        if (!temporary && !selection.isEmpty()) desk->viewerPane = pages->currentWidget();
    }
    auto *focus = new QShortcut(Qt::Key_F6, desk.get(), tabs, &Tabs::toggleFocus);
    focus->setAutoRepeat(false);
    auto *close = new QShortcut(QKeySequence("Ctrl+Shift+W"), desk.get(), desk.get(), &QWidget::close);
    close->setAutoRepeat(false);
    if (pages->currentWidget())
        pages->currentWidget()->setFocus();
    return desk;
}

class SafeMode final : public QDialog {
public:
    SafeMode()
    {
        setObjectName("safeMode");
        setWindowTitle("Gentrix · Safe mode");
        setWindowIcon(QIcon(":/weave.png"));
        setPalette(deskColors({}));
        deskStyle(this, deskWindowStyle());
        resize(550, 350);
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(20, 16, 20, 16);
        box->setSpacing(10);
        const auto note = [box](const QString &text) {
            auto *label = new QLabel(text);
            label->setWordWrap(true);
            label->setTextFormat(Qt::PlainText);
            box->addWidget(label);
        };
        const auto action = [](const QString &name, const QString &text) {
            auto *button = new QPushButton(text);
            button->setObjectName(name);
            button->setAutoDefault(false);
            return button;
        };
        note("Offline recovery · No services or shell started. Back up the file on disk before repairing it. Nothing is reset automatically.");
        auto *tools = new QHBoxLayout;
        auto *backup = action("safeBackup", "Back up file…");
        auto *settings = action("safeSettings", "Open Settings…");
        tools->addWidget(backup);
        tools->addWidget(settings);
        box->addLayout(tools);
        box->addSpacing(8);
        note("Open a writable desk with built-in shortcuts for this window. This starts local services and connects to existing work, but never launches a program on startup.");
        note("For a new shell, choose Plain shell at Home in the launcher or New tab. A valid Host profile is required.");
        auto *open = action("safeDesk", "Open desk with built-in shortcuts");
        box->addWidget(open);
        box->addStretch();
        auto *close = action("safeClose", "Close");
        box->addWidget(close, 0, Qt::AlignRight);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(backup, [this] { backupProfile(this); });
        activation.bind(settings, [] {
            auto editor = makeSettings();
            editor->setWindowModality(Qt::ApplicationModal);
            showDesk(std::move(editor));
        });
        activation.bind(open, [this] {
            showDesk(buildDesk({}, false, {}, false, {}, DeskStart::SafeMode));
            accept();
        });
        backup->setFocus();
    }

private:
    ButtonActivation activation{this};
};
} // namespace

std::unique_ptr<QWidget> makeSafeMode()
{
    return std::make_unique<SafeMode>();
}

std::unique_ptr<QWidget> makeDesk(const QStringList &panes, bool readOnly, const QString &directory)
{
    return buildDesk(panes, readOnly, {}, false, directory);
}

void showDesk(std::unique_ptr<QWidget> desk)
{
    // Each top-level owns its own lifetime, including the first window.
    // Closing one drops its streams even if another keeps the app alive.
    desk->setAttribute(Qt::WA_DeleteOnClose);
    if (const auto *screen = desk->screen(); screen && !screen->availableGeometry().isEmpty())
        desk->resize(desk->size().boundedTo(screen->availableGeometry().size()));
    desk.release()->show();
}

void showTemporary(const QJsonObject &session, bool readOnly)
{
    const auto target = session["target"].toObject();
    const QJsonArray address{session["operation"], target};
    auto desk = buildDesk({target["pane"].toString()}, readOnly,
                          QJsonDocument(address).toJson(QJsonDocument::Compact), true);
    desk->setObjectName("temporaryDesk");
    auto *banner = new QLabel;
    banner->setObjectName("temporaryWarning");
    banner->setWordWrap(true);
    banner->setTextFormat(Qt::PlainText);
    deskStyle(banner, "color: palette(link-visited); padding: 4px;");
    banner->setText(QString("Temporary · Local host · %1%2\nNo saved session. Closing detaches; exit the shell to finish.")
                        .arg(session["name"].toString(), readOnly ? " · Read-only" : ""));
    static_cast<QVBoxLayout *>(desk->layout())->insertWidget(1, banner);
    desk->setWindowTitle("Gentrix · Temporary · " + session["name"].toString());
    showDesk(std::move(desk));
}

void openObserver(const Ticket &selection)
{
    const QJsonArray address{selection.task, selection.target, selection.space, selection.tab, selection.revision};
    auto desk = buildDesk({selection.pane()}, true, QJsonDocument(address).toJson(QJsonDocument::Compact));
    static quint64 serial = 0;
    desk->viewerNumber = ++serial;
    desk->viewerTask = selection.task;
    desk->brand->setText(QString("Viewer %1").arg(serial));
    desk->setObjectName("taskObserver");
    showDesk(std::move(desk));
}

QHash<QString, QWidgetList> viewerWindows()
{
    QHash<QString, QWidgetList> byTask;
    for (auto *window : QApplication::topLevelWidgets()) {
        auto *desk = dynamic_cast<Desk *>(window);
        if (desk && desk->viewerNumber && desk->viewerPane && desk->isVisible())
            byTask[desk->viewerTask].append(window);
    }
    return byTask;
}

QList<OpenViewer> openViewers(const Ticket &selection, const QWidgetList &windows)
{
    QList<OpenViewer> results;
    if (selection.task.isEmpty()) return results;
    // These windows are pinned readers, never general desks. A layout
    // move does not change their occupant. Do not open a stream, rely on
    // a window title or count a failed initial attachment as a viewer.
    for (auto *window : windows) {
        auto *desk = dynamic_cast<Desk *>(window);
        if (!desk || desk->viewerTask != selection.task || !desk->viewerPane || !desk->isVisible()) continue;
        const auto display = observerDisplay(desk->viewerPane, selection.target);
        if (!display.isEmpty()) results.append({desk, desk->viewerNumber, display});
    }
    std::sort(results.begin(), results.end(), [](const auto &a, const auto &b) { return a.number < b.number; });
    return results;
}

QMap<quint64, QSize> viewerCapacities(const QJsonObject &target)
{
    QMap<quint64, QSize> sizes;
    for (auto *window : QApplication::topLevelWidgets()) {
        auto *desk = dynamic_cast<Desk *>(window);
        if (!desk || !desk->viewerNumber || !desk->viewerPane || !desk->isVisible() || desk->isMinimized()) continue;
        const auto cells = observerCapacity(desk->viewerPane, target);
        if (!cells.isEmpty()) sizes.insert(desk->viewerNumber, cells);
    }
    return sizes;
}
