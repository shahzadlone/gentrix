#include "desk.h"
#include "colors.h"
#include "profile.h"
#include "scene.h"
#include "search.h"
#include "spaces.h"
#include "tab_list.h"
#include "terminal.h"
#include "temporary.h"
#include "workspace.h"

#include <QAction>
#include <QApplication>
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
#include <QScrollArea>
#include <QScrollBar>
#include <QShortcut>
#include <QStackedWidget>
#include <QSet>
#include <QTimer>
#include <QToolButton>
#include <QWheelEvent>
#include <utility>

namespace {

// Tab order is local presentation. Each button owns a stable connection to its
// page, never an index into the stack. Moving focus is not an activation.
class Tabs final : public QScrollArea {
public:
    explicit Tabs(QStackedWidget *pages) : pages(pages)
    {
        setAccessibleName("Tabs");
        setObjectName("tabStrip");
        setMinimumWidth(206);
        setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        setFocusPolicy(Qt::NoFocus);
        setFrameShape(NoFrame);
        setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        setWidgetResizable(true);
        setWidget(new QWidget);
        widget()->setObjectName("tabs");
        row = new QHBoxLayout(widget());
        row->setContentsMargins(2, 2, 2, 2);
        row->setSpacing(6);
        row->setAlignment(Qt::AlignLeft);
        row->setSizeConstraint(QLayout::SetMinimumSize);
        marker = new QWidget(widget());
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
        connect(horizontalScrollBar(), &QScrollBar::valueChanged, this, &Tabs::counts);
        connect(horizontalScrollBar(), &QScrollBar::rangeChanged, this, &Tabs::counts);
        connect(&scroll, &QTimer::timeout, this, [this] {
            reveal(edge == before);
            if (!edge->isEnabled())
                scroll.stop();
        });
        relayout.setSingleShot(true);
        connect(&relayout, &QTimer::timeout, this, &Tabs::layoutEdges);
    }

    void setWheel(const QString &setting)
    {
        distance = setting == "off" ? 0 : setting == "deliberate" ? 96 : setting == "fast" ? 24 : 48;
        remainder = 0;
        setToolTip(distance ? "Wheel to reveal tabs without switching · F6 to explore" :
                              "Tab wheel off · F6 to explore");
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
        auto *tab = new TabButton(id.left(10) + "…" + id.right(6), widget());
        tab->setAccessibleName(id);
        tab->describe(id.toHtmlEscaped(), "Arrows to explore, M for more tabs, Enter to open, Ctrl+Left or Ctrl+Right to move");
        tab->setCheckable(true);
        tab->setAutoExclusive(true);
        tab->setFocusPolicy(Qt::StrongFocus);
        tab->installEventFilter(this);
        if (!order.contains(id))
            order.append(id);
        int index = 0;
        for (const auto &prior : std::as_const(order)) {
            if (prior == id)
                break;
            if (visible.contains(prior))
                ++index;
        }
        visible.insert(id);
        row->insertWidget(index, tab);
        refreshPositions(qMax(0, index - 1));
        tab->show();
        pages->addWidget(page);
        connect(tab, &QPushButton::clicked, this, [this, tab, page, id] {
            cancelDrag();
            active = tab;
            pages->setCurrentWidget(page);
            window()->setWindowTitle("Gentrix · " + id);
            ensureWidgetVisible(tab, 4, 0);
            page->setFocus();
        });
        if (!active) {
            setFixedHeight(tab->sizeHint().height() + 6);
            active = tab;
            tab->setChecked(true);
            window()->setWindowTitle("Gentrix · " + id);
        }
        relayout.start(0);
        return tab;
    }

    void remove(QPushButton *tab, QWidget *page)
    {
        cancelDrag();
        const auto index = row->indexOf(tab);
        const bool selected = active == tab;
        if (tab->hasFocus())
            setFocus(); // Do not route a pending Enter to another tab or the guest.
        if (selected)
            active = nullptr;
        visible.remove(tab->accessibleName());
        row->removeWidget(tab);
        delete tab;
        refreshPositions(qMax(0, index - 1));
        // The workspace retains parked pages, including private selections and
        // split proportions. Removing a strip entry is not a lifecycle event.
        pages->removeWidget(page);
        if (selected && row->count()) {
            active = static_cast<QPushButton *>(row->itemAt(qMin(index, row->count() - 1))->widget());
            active->setChecked(true);
            pages->setCurrentWidget(pages->findChild<QWidget *>(active->accessibleName(), Qt::FindDirectChildrenOnly));
            window()->setWindowTitle("Gentrix · " + active->accessibleName());
        }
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
        const auto index = row->indexOf(active);
        const auto count = row->count();
        const int target = which == "next" ? (index + 1) % count :
                           which == "previous" ? (index + count - 1) % count :
                           which == "last" ? count - 1 : which.toInt() - 1;
        if (target < 0 || target >= count)
            return false;
        static_cast<QPushButton *>(row->itemAt(target)->widget())->click();
        return true;
    }

    QPointer<SpaceDrop> spaceDrop;

    void toggleFocus()
    {
        if (!active)
            return;
        if (hasFocus() || isAncestorOf(QApplication::focusWidget()))
            pages->currentWidget()->setFocus();
        else
            active->setFocus();
    }

private:
    void refreshPositions(int first, bool updateLabels = true)
    {
        for (int i = first; i < row->count(); ++i) {
            auto *tab = static_cast<TabButton *>(row->itemAt(i)->widget());
            const bool last = i + 1 == row->count();
            if (updateLabels)
                tab->setPosition(i + 1, last, bindings);
            tab->showKeys(i + 1, last, caps);
        }
        if (updateLabels && choices && choices->isVisible())
            choices->refreshBindings();
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (event->type() == QEvent::WindowDeactivate)
            priorClick.clear();
        if (object == widget() && (event->type() == QEvent::LayoutRequest || event->type() == QEvent::Resize))
            relayout.start(0);
        auto *tab = qobject_cast<QPushButton *>(object);
        if (!tab)
            return QScrollArea::eventFilter(object, event);
        switch (event->type()) {
        case QEvent::FocusIn:
            if (static_cast<QFocusEvent *>(event)->reason() != Qt::MouseFocusReason)
                ensureWidgetVisible(tab, 4, 0);
            break;
        case QEvent::Wheel:
            wheelEvent(static_cast<QWheelEvent *>(event));
            return true;
        case QEvent::FocusOut:
        case QEvent::UngrabMouse:
        case QEvent::WindowDeactivate:
        case QEvent::TouchCancel:
        case QEvent::Hide:
            if (pressed == tab)
                cancelDrag();
            break;
        case QEvent::KeyPress: {
            auto *key = static_cast<QKeyEvent *>(event);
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
            case Qt::Key_Home: next = 0; break;
            case Qt::Key_End: next = row->count() - 1; break;
            case Qt::Key_Left: case Qt::Key_Up: --next; break;
            case Qt::Key_Right: case Qt::Key_Down: ++next; break;
            case Qt::Key_Escape:
            case Qt::Key_Tab:
            case Qt::Key_Backtab:
                cancelDrag();
                pages->currentWidget()->setFocus();
                return true;
            case Qt::Key_Return:
            case Qt::Key_Enter:
            case Qt::Key_Space:
                if (!key->isAutoRepeat() && !pressed)
                    tab->click();
                return true;
            default: return false;
            }
            if (!pressed && next >= 0 && next < row->count()) {
                if (key->modifiers() == Qt::ControlModifier)
                    moveTab(tab, next);
                else
                    row->itemAt(next)->widget()->setFocus();
            }
            return true;
        }
        case QEvent::MouseButtonDblClick:
        case QEvent::MouseButtonPress: {
            auto *mouse = static_cast<QMouseEvent *>(event);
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
            if (pressed != tab)
                break;
            const auto pos = static_cast<QMouseEvent *>(event)->globalPosition().toPoint();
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
            anchor = hit(pos);
            if (spaceDrop)
                spaceDrop->hover(pos);
            marker->setVisible(anchor && anchor != tab);
            if (anchor && anchor != tab) {
                const auto r = anchor->geometry();
                const int x = anchor->x() > tab->x() ? r.right() + 2 : r.left() - 4;
                marker->setGeometry(x, r.y(), 3, r.height());
            }
            return true;
        }
        case QEvent::MouseButtonRelease: {
            auto *mouse = static_cast<QMouseEvent *>(event);
            if (mouse->button() != Qt::LeftButton || pressed != tab)
                break;
            auto *target = hit(mouse->globalPosition().toPoint());
            const bool click = !dragging && target == tab;
            const bool move = dragging && target && target == anchor && target != tab;
            if (dragging && !target && spaceDrop)
                spaceDrop->release(tab->accessibleName(), mouse->globalPosition().toPoint());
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
        if (highlight)
            choices = new TabList(this, row, highlight, origin);
    }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (event->key() == Qt::Key_Escape && pages->currentWidget())
            pages->currentWidget()->setFocus();
        else if (active && (event->key() == Qt::Key_Left || event->key() == Qt::Key_Right))
            active->setFocus();
        else
            event->accept();
    }

    void resizeEvent(QResizeEvent *event) override
    {
        QScrollArea::resizeEvent(event);
        relayout.start(0);
    }

    void layoutEdges()
    {
        constexpr int lane = 48, menu = 32;
        const bool overflow = row->minimumSize().width() > width();
        if (overflow == before->isHidden()) {
            const int margin = overflow ? lane : 0;
            setViewportMargins(margin, 0, overflow ? lane + menu : 0, 0);
            more->setVisible(overflow);
            before->setVisible(overflow);
            after->setVisible(overflow);
            remainder = 0;
        }
        if (overflow) {
            before->setGeometry(0, 3, lane - 4, height() - 6);
            after->setGeometry(width() - lane - menu + 4, 3, lane - 4, height() - 6);
            more->setGeometry(width() - menu + 4, 3, menu - 4, height() - 6);
        }
        if (choices && choices->isVisible())
            choices->place();
        counts();
    }

    void counts()
    {
        if (before->isHidden()) {
            setAccessibleDescription("All tabs visible");
            return;
        }
        const auto start = horizontalScrollBar()->value();
        const auto end = start + viewport()->width();
        int left = 0, right = 0;
        for (int i = 0; i < row->count(); ++i) {
            const auto rect = row->itemAt(i)->geometry();
            left += rect.left() < start;
            right += rect.right() >= end;
        }
        auto describe = [](QToolButton *button, int n, bool left) {
            button->setEnabled(n != 0);
            button->setText((left ? QString("‹ %1") : QString("%1 ›")).arg(n));
            const auto name = QString("%1 tabs partly or fully hidden on the %2").arg(n).arg(left ? "left" : "right");
            button->setAccessibleName(name);
            button->setToolTip(name + " · Reveal without switching");
        };
        describe(before, left, true);
        describe(after, right, false);
        setAccessibleDescription(QString("%1 tabs hidden left, %2 right · Home and End reveal the first and last").arg(left).arg(right));
        more->setAccessibleDescription(accessibleDescription());
    }

    void reveal(bool left)
    {
        auto *bar = horizontalScrollBar();
        const int start = bar->value(), end = start + viewport()->width();
        // Include partially clipped tabs. Align the obscured edge even for
        // a Detailed map wider than the entire viewport.
        for (int i = 0; i < row->count(); ++i) {
            const auto rect = row->itemAt(left ? row->count() - 1 - i : i)->geometry();
            if (left ? rect.left() < start : rect.right() >= end) {
                bar->setValue(left ? rect.left() - 2 : rect.right() + 3 - viewport()->width());
                return;
            }
        }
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
        const int amount = horizontal ? delta.x() : delta.y();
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

    QPushButton *hit(QPoint global) const
    {
        if (!viewport()->rect().contains(viewport()->mapFromGlobal(global)))
            return nullptr;
        return qobject_cast<QPushButton *>(widget()->childAt(widget()->mapFromGlobal(global)));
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

    void moveTab(QPushButton *tab, int index)
    {
        const auto anchor = row->itemAt(index)->widget()->accessibleName();
        const int first = qMin(index, row->indexOf(tab));
        order.move(order.indexOf(tab->accessibleName()), order.indexOf(anchor));
        row->removeWidget(tab);
        row->insertWidget(index, tab);
        refreshPositions(first);
        row->activate();
        ensureWidgetVisible(tab, 4, 0);
        counts();
    }

    QStackedWidget *pages;
    QHBoxLayout *row;
    QToolButton *before = new QToolButton(this), *after = new QToolButton(this), *edge = nullptr;
    QToolButton *more = new QToolButton(this);
    QPointer<TabList> choices;
    QTimer relayout, scroll;
    QElapsedTimer lastWheel;
    int distance = 48, remainder = 0;
    bool pixelWheel = false, horizontalWheel = false;
    QWidget *marker;
    QStringList order;
    QSet<QString> visible;
    QPushButton *active = nullptr;
    QPushButton *pressed = nullptr;
    QPushButton *anchor = nullptr;
    TabBindings bindings, caps;
    QPointer<QPushButton> priorClick;
    bool rename = false, rememberClick = false;
    QPoint origin;
    bool dragging = false;
};

class Desk final : public QWidget {
public:
    Desk()
    {
        qApp->installEventFilter(this);
        contrast->setObjectName("appearanceWarning");
        contrast->setTextFormat(Qt::PlainText);
        contrast->setWordWrap(true);
        deskStyle(contrast, "color: palette(link-visited)");
        contrast->hide();
        applyAppearance({});
    }

    bool applyAppearance(const QJsonObject &look)
    {
        scene->configure(look);
        const auto base = look["theme"].toString("Source");
        const auto colors = base == "Custom" ? look["custom"].toObject() : QJsonObject();
        if (base == theme && colors == custom)
            return false;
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
    QLabel *contrast = new QLabel(this);

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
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

    QString theme;
    QJsonObject custom;
};

std::unique_ptr<QWidget> buildDesk(const QStringList &panes, bool readOnly, const QByteArray &selection,
                                   bool temporary = false)
{
    auto desk = std::make_unique<Desk>();
    desk->setWindowIcon(QIcon(":/weave.png"));
    desk->resize(1000, 640);
    desk->setObjectName("desk");
    deskStyle(desk.get(), R"(
        QDialog, QMenu, QToolTip { background: palette(window); color: palette(window-text); }
        QMenu::item:selected { background: palette(highlight); color: palette(highlighted-text); }
        QLabel#brand { font-size: 21px; font-weight: 500; padding-right: 14px; }
        QWidget#drop { background: palette(link); }
        QLabel#hint, QLabel#keyboardHelp { color: palette(light); }
        QLabel#status { font-weight: 600; }
        QPushButton { background: palette(button); color: palette(button-text); border: 1px solid palette(mid);
                      border-radius: 8px; padding: 0 14px; min-height: 38px; }
        QPushButton:disabled { color: palette(shadow); }
        QPushButton:hover, QPushButton:pressed { background: palette(midlight); }
        QPushButton:checked { background: palette(alternate-base); border-color: palette(bright-text); color: palette(link); }
        QPushButton:focus { border-color: palette(link); }
        QPlainTextEdit { background: palette(base); color: palette(text); border: 1px solid palette(mid); padding: 10px;
                         selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
        QPlainTextEdit:focus { border-color: palette(bright-text); }
    )");
    auto *layout = new QVBoxLayout(desk.get());
    layout->setContentsMargins(14, 8, 14, 10);
    layout->setSpacing(6);
    auto *header = new QHBoxLayout;
    layout->addLayout(header);
    auto *weave = new QLabel;
    weave->setPixmap(desk->windowIcon().pixmap(QSize(32, 32)));
    header->addWidget(weave);
    auto *brand = new QLabel("Gentrix");
    brand->setObjectName("brand");
    header->addWidget(brand);
    auto *pages = new QStackedWidget;
    auto *tabs = new Tabs(pages);
    header->addWidget(tabs, 1);
    auto *body = new QHBoxLayout;
    body->addWidget(pages, 1);
    layout->addLayout(body, 1);
    auto *hint = new QLabel("F6  Tabs    ·    ← →  Explore    ·    Ctrl + ← →  Move    ·    Enter  Open    ·    Esc  Return    ·    Ctrl + Shift + W  Close window");
    hint->setObjectName("keyboardHelp");
    hint->setWordWrap(true);
    layout->addWidget(hint);
    layout->addWidget(desk->contrast);
    if (panes.isEmpty()) {
        openWorkspace(pages, header, body, desk->fence, readOnly, {
            [tabs](const QString &id, QWidget *page) { return tabs->add(id, page); },
            [tabs](QPushButton *tab, QWidget *page) { tabs->remove(tab, page); },
            [tabs](const QString &which) { return tabs->navigate(which); },
            [tabs](SpaceDrop *drop) { tabs->spaceDrop = drop; },
            [tabs](const QString &setting) { tabs->setWheel(setting); },
            [window = desk.get()](const QJsonObject &look) { return window->applyAppearance(look); },
            [strip = QPointer<Tabs>(tabs)](const TabBindings &labels, const TabBindings &held) {
                if (strip)
                    strip->setLegends(labels, held);
            }
        });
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
    }
    auto *focus = new QShortcut(Qt::Key_F6, desk.get(), tabs, &Tabs::toggleFocus);
    focus->setAutoRepeat(false);
    auto *close = new QShortcut(QKeySequence("Ctrl+Shift+W"), desk.get(), desk.get(), &QWidget::close);
    close->setAutoRepeat(false);
    if (pages->currentWidget())
        pages->currentWidget()->setFocus();
    return desk;
}
} // namespace

std::unique_ptr<QWidget> makeDesk(const QStringList &panes, bool readOnly)
{
    return buildDesk(panes, readOnly, {});
}

void showDesk(std::unique_ptr<QWidget> desk)
{
    // Each top-level owns its own lifetime, including the first window.
    // Closing one drops its streams even if another keeps the app alive.
    desk->setAttribute(Qt::WA_DeleteOnClose);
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
    desk->setObjectName("taskObserver");
    showDesk(std::move(desk));
}
