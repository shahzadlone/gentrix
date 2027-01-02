#include "focus_desk.h"
#include "agent_rail.h"
#include "arrange.h"
#include "divider_review.h"
#include "announce.h"
#include "visible_message.h"

#include <QAbstractTextDocumentLayout>
#include <QComboBox>
#include <QFrame>
#include <QMenu>
#include <QPainter>
#include <QWidgetAction>
#include <QToolButton>
#include <QLabel>
#include <QMessageBox>
#include <QPlainTextEdit>
#include <QScrollArea>
#include <QScrollBar>
#include <QTextBlock>
#include <QTextLayout>
#include <QKeyEvent>
#include <QVBoxLayout>
#include <utility>

namespace {
QLabel *label(const QString &name)
{
    auto *result = new QLabel;
    result->setObjectName(name);
    result->setTextFormat(Qt::PlainText);
    result->setWordWrap(true);
    return result;
}

QPushButton *action(QHBoxLayout *bar, const QString &name, const QString &text)
{
    auto *button = new QPushButton(text);
    button->setObjectName(name);
    bar->addWidget(button);
    return button;
}

// Keep the same controls and tab order. A vertical tab strip can leave
// enough room for only one group, even when the whole window is wide.
class FocusActions final : public QWidget {
public:
    FocusActions()
    {
        bar->setContentsMargins(0, 0, 0, 0);
        bar->addLayout(sources);
        bar->addLayout(links);
        bar->setAlignment(Qt::AlignLeft);
    }

    QSize minimumSizeHint() const override
    {
        return {qMax(sources->minimumSize().width(), links->minimumSize().width()), bar->minimumSize().height()};
    }

    QHBoxLayout *sources = new QHBoxLayout, *links = new QHBoxLayout;

private:
    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::Resize || event->type() == QEvent::LayoutRequest) {
            const int required = sources->sizeHint().width() + bar->spacing() + links->sizeHint().width();
            bar->setDirection(width() < required ? QBoxLayout::TopToBottom : QBoxLayout::LeftToRight);
        }
        return QWidget::event(event);
    }

    QHBoxLayout *bar = new QHBoxLayout(this);
};

Qt::Orientation placementAxis(const QString &side)
{
    return side == "left" || side == "right" ? Qt::Horizontal : Qt::Vertical;
}

// Read the private splitters in place. A proposal never reparents a view,
// changes its size or captures any of the text it is displaying.
class PlacementMap final : public QWidget {
public:
    enum Change { Current, Rotate, Resize, Balance, Swap, Place };

    PlacementMap(QMenu *menu, QWidget *tree, QWidget *source)
        : QWidget(menu), tree(tree), source(source), pair(static_cast<QSplitter *>(source->parentWidget()))
    {
        setObjectName("focusPlacementMap");
        setAttribute(Qt::WA_TransparentForMouseEvents);
        setFixedSize(288, 84 + fontMetrics().lineSpacing() * 2);
        auto *item = new QWidgetAction(menu);
        item->setDefaultWidget(this);
        item->setEnabled(false);
        menu->addAction(item);
        setAccessibleName("Current Focus layout · A is the selected link");
    }

    void offer(QAction *action, Change proposal, QWidget *other = nullptr, const QString &edge = {})
    {
        connect(action, &QAction::hovered, this, [this, action, proposal, other, edge] {
            change = proposal;
            target = other;
            side = edge;
            setAccessibleName("Focus preview · " + action->text() + " · " + source->accessibleName() +
                              (other ? " · Target: " + other->accessibleName() : QString()));
            update();
        });
    }

private:
    void paintEvent(QPaintEvent *) override
    {
        QPainter p(this);
        const auto colors = window()->palette();
        p.setPen(colors.windowText().color());
        const int line = fontMetrics().lineSpacing();
        const int half = width() / 2;
        p.drawText(0, 0, half, line, Qt::AlignCenter, "Before");
        p.drawText(half, 0, half, line, Qt::AlignCenter, change == Resize ? "Divider" : "After");
        p.drawText(0, height() - line, width(), line, Qt::AlignCenter,
                   target ? "A  Selected link     B  Target" : "A  Selected link");
        const auto draw = [&](QWidget *view, QRectF cell) {
            if (cell.width() <= 2 || cell.height() <= 2) return;
            const bool active = view == source;
            p.fillRect(cell.adjusted(1, 1, -1, -1), active ? colors.link() : colors.mid());
            if (!active && view != target) return;
            p.setPen(active ? colors.base().color() : colors.windowText().color());
            if (cell.width() >= 14 && cell.height() >= line)
                p.drawText(cell, Qt::AlignCenter, active ? "A" : "B");
            else p.drawEllipse(cell.center(), 2, 2);
        };
        const auto visit = [&](auto &&visit, QWidget *seat, const QRectF &cell, Change mode) -> void {
            if (auto *fork = qobject_cast<QSplitter *>(seat)) {
                auto *first = fork->widget(0), *second = fork->widget(1);
                if (fork == pair && mode == Place) {
                    visit(visit, first == source ? second : first, cell, mode);
                    return;
                }
                auto axis = fork->orientation();
                const auto sizes = fork->sizes();
                const int total = sizes.first() + sizes.last();
                double fraction = (mode == Balance && !dividerFixed(fork)) || !total ? 0.5 : double(sizes.first()) / total;
                if (fork == pair && mode == Rotate) {
                    if (axis == Qt::Vertical) {
                        std::swap(first, second);
                        fraction = 1.0 - fraction;
                    }
                    axis = axis == Qt::Horizontal ? Qt::Vertical : Qt::Horizontal;
                }
                const auto [a, b] = splitCells(cell, axis, fraction);
                visit(visit, first, a, mode);
                visit(visit, second, b, mode);
                if (fork == pair && mode == Resize) {
                    p.setPen(QPen(colors.windowText().color(), 3));
                    p.drawLine(axis == Qt::Horizontal ? a.topRight() : a.bottomLeft(), a.bottomRight());
                }
            } else if (mode == Place && seat == target) {
                auto [a, b] = splitCells(cell, placementAxis(side), 0.5);
                if (targetFirst(side)) std::swap(a, b);
                draw(target, a);
                draw(source, b);
            } else {
                if (mode == Swap) seat = seat == target ? source : seat == source ? target : seat;
                draw(seat, cell);
            }
        };
        const QRectF bounds(6, line + 4, half - 12, height() - 2 * line - 8);
        visit(visit, tree, bounds, Current);
        visit(visit, tree, bounds.translated(half, 0), change);
    }

    QWidget *const tree, *const source;
    QSplitter *const pair;
    Change change = Current;
    QWidget *target = nullptr;
    QString side;
};
} // namespace

struct FocusDesk::View final : QFrame {
    View(const GatherSession &session, const QString &id) : source{session.scope, session.origins, {}}
    {
        setObjectName(id);
        setFrameShape(QFrame::StyledPanel);
        auto *box = new QVBoxLayout(this);
        auto *title = label("focusSession");
        const auto name = visibleMessage(source.scope["sessionId"].toString()) + " · " + AgentRail::sessionKey(source.scope).left(8);
        title->setText(name + " · Read only");
        setAccessibleName(title->text());
        auto *header = new QHBoxLayout;
        grip = makeGrip(id);
        grip->setAccessibleName("Arrange in Focus · " + name);
        grip->setToolTip("Place this link beside another or swap positions · Click for choices · Escape cancels");
        header->addWidget(grip);
        header->addWidget(title, 1);
        box->addLayout(header);
        state = label("focusState");
        state->setText("Not checked in Focus");
        box->addWidget(state);
        if (!source.origins.first().link.isEmpty()) {
            auto *paths = new QHBoxLayout;
            path = new QComboBox;
            path->setObjectName("focusPath");
            path->setAccessibleName("Original at addition for " + name);
            path->setPlaceholderText("Choose an original…");
            path->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
            path->setMinimumContentsLength(12);
            source.fillPaths(path);
            path->setEnabled(path->count() > 1);
            paths->addWidget(path, 1);
            original = action(paths, "focusPreview", "Preview original…");
            original->setAccessibleName("Preview original for " + name);
            original->setToolTip("Check the current location of this exact task. Only Jump leaves Focus.");
            box->addLayout(paths);
        }
        detail = new QPlainTextEdit;
        detail->setObjectName("focusSource");
        setFocusProxy(detail);
        detail->setAccessibleName("Sources at addition and exact identity of " + name);
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setMinimumHeight(98);
        detail->setPlainText(visibleMessage(source.description()));
        box->addWidget(detail, 1);
        auto *bar = new QHBoxLayout;
        inspect = action(bar, "focusInspect", "Inspect…");
        inspect->setAccessibleName("Inspect exact Gents session · " + name);
        inspect->setToolTip("Check this session in Work. No message text or terminal attachment.");
        saved = action(bar, "focusTasks", "Saved tasks…");
        bar->addStretch();
        remove = action(bar, "focusRemove", "Remove");
        remove->setAccessibleName("Remove " + name + " from Focus only");
        box->addLayout(bar);
    }
    const GatherSession source;
    QToolButton *grip;
    QLabel *state;
    QPlainTextEdit *detail;
    QPushButton *inspect, *saved, *remove;
    QComboBox *path = nullptr;
    QPushButton *original = nullptr;
};

FocusDesk::FocusDesk(QWidget *parent) : QWidget(parent), scroll(new QScrollArea),
    grips{scroll->viewport(), revision, seats, [this](const QString &from, const QString &to, const QString &side) {
        moveView(static_cast<View *>(seats.value(from)), static_cast<View *>(seats.value(to)), side);
    }, {}}, activation(parent->window())
{
    hide();
    setObjectName("focusDesk");
    setAccessibleName("Focus · Gents links in this window");
    auto *box = new QVBoxLayout(this);
    box->setContentsMargins(0, 0, 0, 0);
    auto *top = new QHBoxLayout;
    summary = label("focusSummary");
    top->addWidget(summary, 1);
    fromHome = action(top, "focusHomeLink", "Home link…");
    fromHome->setToolTip("Review the saved Gents reference for the pane you left. No session lookup by title or terminal contents.");
    activation.bind(fromHome, [this] { inspectGentsLink(window(), owner, origin.task, origin.target); });
    auto *exit = action(top, "focusExit", "Exit Focus");
    box->addLayout(top);
    auto *bar = new FocusActions;
    projects = action(bar->sources, "focusProjects", "Projects…");
    sessions = action(bar->sources, "focusSessions", "Sessions…");
    sessions->setToolTip("Open Work to inspect an existing Gents session and add it here. No pin required.");
    pins = action(bar->sources, "focusPins", "Pins…");
    pins->setToolTip("Gather this window’s pins and choose links to keep");
    compare = action(bar->links, "focusGather", "Gather…");
    compare->setToolTip("Compare these links and preview their original paths");
    check = action(bar->links, "focusRefresh", "Refresh");
    check->setToolTip("Check the local Gents session list. No message text.");
    clear = action(bar->links, "focusClear", "Clear…");
    box->addWidget(bar);
    notice = label("focusNotice");
    box->addWidget(notice);
    scroll->setWidgetResizable(true);
    scroll->setFrameShape(QFrame::NoFrame);
    auto *surface = new QWidget;
    tree = new QVBoxLayout(surface);
    tree->setContentsMargins(0, 0, 0, 0);
    tree->setSizeConstraint(QLayout::SetMinimumSize);
    scroll->setWidget(surface);
    box->addWidget(scroll, 1);
    setFocusProxy(exit);
    activation.bind(exit, [this] { emit leave(); });
    activation.bind(projects, [this] { emit projectsRequested(); });
    activation.bind(sessions, [this] { browse(); });
    activation.bind(pins, [this] { gather(true); });
    activation.bind(compare, [this] { gather(false); });
    activation.bind(check, [this] { refresh(); });
    activation.bind(clear, [this] { confirmClear(); });
    updateCount();
}

// Handle propagation from this surface, not a window shortcut. A dialog
// just opened over Focus owns Escape even before its first activation.
void FocusDesk::keyPressEvent(QKeyEvent *event)
{
    if (event->key() != Qt::Key_Escape || event->modifiers()) return QWidget::keyPressEvent(event);
    if (!event->isAutoRepeat() && !QApplication::activeModalWidget()) emit leave();
    event->accept();
}

FocusDesk::View *FocusDesk::createView(const GatherSession &session)
{
    auto *view = new View(session, "focus-" + QString::number(++serial));
    placeGrip(view->grip, &grips);
    connect(view->grip, &QToolButton::clicked, this, [this, view] { arrange(view); });
    seats.insert(view->objectName(), view);
    views.append(view);
    included.insert(session.scope, view);
    activation.bind(view->remove, [this, view] { remove(view); });
    activation.bind(view->saved, [this, view] { tasks(view->source.scope); });
    activation.bind(view->inspect, [this, view] { inspect(view->source.scope); });
    if (view->path) {
        connect(view->path, &QComboBox::currentIndexChanged, this, [this, view](int index) {
            activation.cancel();
            view->original->setEnabled(index >= 0 && !owner.isEmpty());
        });
        activation.bind(view->original, [this, view] { preview(view->source.origins.at(view->path->currentIndex()).link); });
    }
    return view;
}

GripDrop FocusDesk::pinTarget(const QJsonObject &scope, QPoint global) const
{
    auto *port = scroll->viewport();
    if (!isVisible() || !port->rect().contains(port->mapFromGlobal(global))) return {};
    const QRect bounds(port->mapTo(window(), QPoint()), port->size());
    if (views.isEmpty()) return {{}, {}, bounds, {}};
    const auto *held = included.value(scope);
    auto drop = grips.hit(global, held ? held->objectName() : QString());
    if (drop.side.isEmpty()) return {}; // A pin is never a center-swap gesture.
    drop.cell = drop.cell.intersected(bounds);
    return drop;
}

void FocusDesk::placePin(const QJsonObject &scope, const GripDrop &target)
{
    auto *anchor = static_cast<View *>(seats.value(target.pane));
    if (auto *held = included.value(scope)) return moveView(held, anchor, target.side);
    const GatherSession session{scope, {{"Agents / Pinned in this window", {}}}, {}};
    if (!anchor) keep({session});
    else {
        insert(createView(session), anchor, target.side);
        updateCount();
    }
}

int FocusDesk::keep(const QList<GatherSession> &sessions)
{
    const auto before = views.size();
    for (const auto &session : sessions) {
        if (included.contains(session.scope)) continue;
        auto *view = createView(session);
        if (views.size() == 1) {
            tree->addWidget(view);
            view->show();
        } else {
            // Fill the shallowest seat first. Do not rebuild existing pairs
            // or rebalance the user's cuts when another link arrives.
            auto *anchor = tree->itemAt(0)->widget();
            QList<QWidget *> queue{anchor};
            int depth = 0;
            while (auto *split = qobject_cast<QSplitter *>(queue.first())) {
                queue.removeFirst();
                queue.append(split->widget(0));
                queue.append(split->widget(1));
            }
            anchor = queue.first();
            for (auto *p = anchor->parentWidget(); p != scroll->widget(); p = p->parentWidget()) ++depth;
            insert(view, static_cast<View *>(anchor), depth % 2 ? "below" : "right");
        }
    }
    if (before != views.size()) updateCount();
    return views.size() - before;
}

QList<GatherSession> FocusDesk::links() const
{
    QList<GatherSession> result;
    result.reserve(views.size());
    for (auto *view : views) result.append(view->source);
    return result;
}

void FocusDesk::setHome(Ticket ticket)
{
    activation.cancel();
    origin = std::move(ticket);
    fromHome->setAccessibleDescription(origin.task.isEmpty() ? "No home pane" :
        "Review the saved reference for task:" + origin.task + " · Pane: " + origin.pane() + ". No Gents connection.");
}

void FocusDesk::available(const QJsonObject &instance, bool havePins, bool haveProjects)
{
    if (owner != instance) {
        delete std::exchange(reader, nullptr);
        owner = instance;
        for (auto *view : std::as_const(views)) view->state->setText("Unknown · Check this source again");
    }
    const bool ready = !owner.isEmpty();
    fromHome->setEnabled(ready && haveProjects && !origin.task.isEmpty() && origin.target["instance"] == owner);
    sessions->setEnabled(ready);
    pins->setEnabled(ready && havePins);
    projects->setEnabled(haveProjects);
    compare->setEnabled(ready && !views.isEmpty());
    check->setEnabled(ready && !views.isEmpty() && !reader);
    for (auto *view : std::as_const(views)) {
        view->saved->setEnabled(ready);
        view->inspect->setEnabled(ready);
        if (view->path) view->original->setEnabled(ready && view->path->currentIndex() >= 0);
    }
}

FocusDesk::Reading FocusDesk::reading() const
{
    if (isHidden()) return retained;
    Reading result;
    if (views.isEmpty()) return result;
    result.control = focusWidget();
    result.places.reserve(views.size());
    const auto port = scroll->viewport()->rect();
    for (auto *view : views) {
        auto *text = view->detail;
        const auto cursor = text->textCursor();
        const int top = text->verticalScrollBar()->value() ? text->cursorForPosition({0, 0}).position() : 0;
        result.places.append({view->objectName(), view->path ? view->path->currentIndex() : -1,
                              cursor.anchor(), cursor.position(), top});
        const auto origin = view->mapTo(scroll->viewport(), QPoint());
        const auto visible = port.intersected(QRect(origin, view->size()));
        if (visible.isEmpty()) continue;
        if (result.corner.isEmpty() || visible.top() < qMax(0, result.offset.y()) ||
            (visible.top() == qMax(0, result.offset.y()) && visible.left() < qMax(0, result.offset.x()))) {
            result.corner = view->objectName();
            result.offset = origin;
        }
    }
    return result;
}

void FocusDesk::leaveView()
{
    retained = reading();
    hide();
}

void FocusDesk::restore(const Reading &reading)
{
    // A first visit does not reset the shared desk. Defer applying saved
    // positions until the user opens it at its current size and font.
    if (!reading.places.isEmpty()) retained = reading;
}

void FocusDesk::enter()
{
    show();
    const auto saved = std::exchange(retained, {});
    for (const auto &place : saved.places) {
        // Seat IDs are never reused, even if the identical session was
        // removed and added again. Its original paths and text are immutable.
        auto *view = static_cast<View *>(seats.value(place.seat));
        if (!view) continue;
        if (view->path) view->path->setCurrentIndex(place.path);
        auto *text = view->detail;
        auto cursor = text->textCursor();
        if (cursor.anchor() != place.anchor || cursor.position() != place.position) {
            cursor.setPosition(place.anchor);
            cursor.setPosition(place.position, QTextCursor::KeepAnchor);
            text->setTextCursor(cursor);
        }
        int line = 0;
        if (place.top) {
            const auto block = text->document()->findBlock(place.top);
            text->document()->documentLayout()->blockBoundingRect(block);
            const auto wrap = block.layout()->lineForTextPosition(place.top - block.position());
            line = block.firstLineNumber() + (wrap.isValid() ? wrap.lineNumber() : 0);
        }
        text->verticalScrollBar()->setValue(line);
    }
    auto *last = saved.places.isEmpty() ? focusWidget() : saved.control.data();
    if (last && isAncestorOf(last) && last->isVisible() && last->isEnabled()) last->setFocus();
    else if (views.isEmpty() || !saved.places.isEmpty()) setFocus();
    else views.first()->detail->setFocus();
    if (auto *corner = seats.value(saved.corner)) {
        const auto delta = corner->mapTo(scroll->viewport(), QPoint()) - saved.offset;
        auto *x = scroll->horizontalScrollBar(), *y = scroll->verticalScrollBar();
        x->setValue(x->value() + (scroll->isRightToLeft() ? -delta.x() : delta.x()));
        y->setValue(y->value() + delta.y());
    }
}

void FocusDesk::updateCount()
{
    activation.cancel();
    // The in-flight sample was requested for a different set. It must not
    // fill a new tile, even after remove and re-add of the same session.
    delete std::exchange(reader, nullptr);
    const auto count = views.size();
    summary->setText(QString("Focus · Local · %1 linked · 0 editable").arg(count));
    notice->setText(count ? "Read only · Paths at addition. Refresh checks session metadata, not terminal activity." :
        "No links yet. Open Sessions and inspect one, or choose links in Projects or Pins. Select Add to Focus. No terminal is started.");
    clear->setEnabled(count);
    available(owner, pins->isEnabled(), projects->isEnabled());
    for (auto *view : std::as_const(views)) view->grip->setVisible(count > 1);
    revised();
    emit countChanged(count);
}

void FocusDesk::revised()
{
    revision = QString::number(++generation);
    activation.cancel();
    emit layoutChanged();
}

QSplitter *FocusDesk::divider(Qt::Orientation axis)
{
    return makeDivider(axis, this, [this](QSplitter *) { revised(); },
                       [this](QSplitter *split) { reviewShare(split, nullptr); }, [this] { revised(); });
}

void FocusDesk::reviewShare(QSplitter *pair, View *source)
{
    if (!isVisible() || QApplication::activeModalWidget() || !window()->isActiveWindow()) return;
    auto *dialog = reviewFocusShare(this, tree->itemAt(0)->widget(), source, pair,
        [this, cut = revision](const DividerSizes &proposed) {
            if (revision != cut) return;
            for (const auto &entry : proposed)
                if (!dividerFixed(entry.split) && entry.split->sizes() != entry.sizes) entry.split->setSizes(entry.sizes);
            revised();
        });
    connect(this, &FocusDesk::layoutChanged, dialog, [dialog] {
        if (dialog->isVisible()) dialog->reject();
    });
}

void FocusDesk::replace(QWidget *seat, QWidget *next)
{
    if (auto *parent = qobject_cast<QSplitter *>(seat->parentWidget()))
        parent->replaceWidget(parent->indexOf(seat), next);
    else delete tree->replaceWidget(seat, next);
    next->show();
}

// Remove only the vacated fork. Its sibling inherits the whole seat,
// including any nested cuts. Never destroy or reconstruct a reader.
void FocusDesk::lift(View *source)
{
    auto *pair = qobject_cast<QSplitter *>(source->parentWidget());
    auto *sibling = pair->widget(1 - pair->indexOf(source));
    source->setParent(scroll->widget());
    sibling->setParent(scroll->widget());
    replace(pair, sibling);
    delete pair;
}

void FocusDesk::insert(View *source, View *anchor, const QString &side)
{
    auto *pair = divider(placementAxis(side));
    replace(anchor, pair);
    pair->addWidget(anchor);
    pair->insertWidget(targetFirst(side) ? 0 : 1, source);
    source->show();
    anchor->show();
    pair->setSizes({10000, 10000});
}

void FocusDesk::moveView(View *source, View *target, const QString &side)
{
    if (side.isEmpty()) {
        auto *from = static_cast<QSplitter *>(source->parentWidget());
        auto *to = static_cast<QSplitter *>(target->parentWidget());
        if (from == to) {
            const auto sizes = from->sizes();
            from->insertWidget(0, from->widget(1));
            from->setSizes(sizes);
        } else {
            auto *placeholder = new QWidget;
            replace(source, placeholder);
            replace(target, source);
            replace(placeholder, target);
            delete placeholder;
        }
    } else {
        lift(source);
        insert(source, target, side);
    }
    revised();
    source->detail->setFocus();
    scroll->ensureWidgetVisible(source->grip);
}

void FocusDesk::rotate(QSplitter *pair)
{
    const bool across = pair->orientation() == Qt::Horizontal;
    auto *next = divider(across ? Qt::Vertical : Qt::Horizontal);
    const auto sizes = pair->sizes();
    auto *first = pair->widget(0), *second = pair->widget(1);
    replace(pair, next);
    next->addWidget(across ? first : second);
    next->addWidget(across ? second : first);
    first->show();
    second->show();
    next->setSizes(across ? sizes : QList<int>{sizes.last(), sizes.first()});
    if (dividerFixed(pair)) setDividerFixed(next, true);
    delete pair;
    revised();
}

void FocusDesk::arrange(View *source)
{
    auto *menu = new QMenu(source->grip);
    menu->setObjectName("focusPlacement");
    menu->setAttribute(Qt::WA_DeleteOnClose);
    const auto current = [this, cut = revision] {
        return isVisible() && revision == cut && !QApplication::activeModalWidget() && window()->isActiveWindow();
    };
    auto *pair = static_cast<QSplitter *>(source->parentWidget());
    connect(this, &FocusDesk::layoutChanged, menu, &QMenu::close);
    auto *map = new PlacementMap(menu, tree->itemAt(0)->widget(), source);
    auto *turn = menu->addAction("Rotate pair clockwise", this, [this, current, pair, source] {
        if (!current()) return;
        rotate(pair);
        source->detail->setFocus();
    });
    map->offer(turn, PlacementMap::Rotate);
    auto *resize = menu->addAction("Resize pair…", this, [this, current, pair, source] {
        if (current()) reviewShare(pair, source);
    });
    map->offer(resize, PlacementMap::Resize);
    auto *balance = menu->addAction("Balance unfixed pairs", this, [this, current] {
        if (!current()) return;
        for (auto *branch : scroll->findChildren<QSplitter *>())
            if (!dividerFixed(branch)) branch->setSizes({10000, 10000});
        revised();
    });
    map->offer(balance, PlacementMap::Balance);
    menu->addSeparator();
    for (auto *target : std::as_const(views)) {
        if (target == source) continue;
        auto *choices = menu->addMenu(target->accessibleName().replace('&', "&&"));
        map->offer(choices->menuAction(), PlacementMap::Current, target);
        for (const QString side : {"left", "right", "above", "below", ""}) {
            auto *offer = choices->addAction(side.isEmpty() ? "Swap" : "Place " + side, this, [this, current, source, target, side] {
                if (current()) moveView(source, target, side);
            });
            map->offer(offer, side.isEmpty() ? PlacementMap::Swap : PlacementMap::Place, target, side);
        }
    }
    menu->popup(source->grip->mapToGlobal(source->grip->rect().bottomLeft()));
}

void FocusDesk::refresh()
{
    check->setEnabled(false);
    notice->setText("Checking these identities. Previous observations are not live status.");
    reader = new QObject(this);
    readGentsSessions(reader, owner, [this](const SessionSample &sample) {
        std::exchange(reader, nullptr)->deleteLater();
        for (auto *view : std::as_const(views)) {
            const auto seen = sample.session(view->source.scope);
            view->state->setText(seen.state + " · Agent: " + seen.agent + " · Requests: " + seen.requests +
                " · " + sample.when);
        }
        notice->setText(sample.verified ? "Checked at " + sample.when + ". Agent readiness is not session activity." : sample.error);
        check->setEnabled(true);
        announce(notice, notice->text());
    });
}

void FocusDesk::remove(View *view)
{
    const auto index = views.indexOf(view);
    included.remove(view->source.scope);
    views.removeAt(index);
    seats.remove(view->objectName());
    if (views.isEmpty()) tree->removeWidget(view);
    else lift(view);
    view->hide();
    view->deleteLater();
    updateCount();
    if (views.isEmpty()) emit leave();
    else views.at(qMin(index, views.size() - 1))->detail->setFocus();
}

void FocusDesk::confirmClear()
{
    auto *ask = new QMessageBox(QMessageBox::Question, "Clear Focus",
        QString("Remove all %1 read-only links from this window’s Focus desk? No control to return. Original tasks, sessions and pins stay in place.").arg(views.size()),
        QMessageBox::Cancel, window());
    ask->setObjectName("clearFocus");
    ask->setAttribute(Qt::WA_DeleteOnClose);
    auto *confirm = ask->addButton("Clear Focus", QMessageBox::DestructiveRole);
    ask->setDefaultButton(QMessageBox::Cancel);
    connect(this, &FocusDesk::countChanged, ask, &QDialog::reject);
    connect(ask, &QDialog::finished, this, [this, ask, confirm] {
        if (ask->clickedButton() != confirm) return;
        disconnect(this, &FocusDesk::countChanged, ask, &QDialog::reject);
        delete tree->itemAt(0)->widget();
        views.clear();
        seats.clear();
        included.clear();
        updateCount();
        emit leave();
    });
    ask->open();
}
