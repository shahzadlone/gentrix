#include "agent_rail.h"
#include "colors.h"
#include "palette.h"
#include "space_list.h"
#include "visible_message.h"

#include <QButtonGroup>
#include <QCryptographicHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMenu>
#include <QPainter>
#include <QPointer>
#include <QTextDocument>
#include <QSlider>
#include <QToolButton>
#include <QVBoxLayout>
#include <limits>
#include <tuple>

// Same ordered ASCII tuple as gentrix gents inbox --delivery --by-session.
// Pin identity and activation still use the original full scope.
QString AgentRail::sessionKey(const QJsonObject &scope)
{
    const QJsonArray route{scope["installation"], scope["nodeDid"], scope["agentDid"],
                           scope["requesterDid"], scope["sessionId"], scope["createdAt"]};
    QCryptographicHash digest(QCryptographicHash::Sha256);
    digest.addData(QByteArrayLiteral("gentrix.v1.gents-session\0"));
    digest.addData(QJsonDocument(route).toJson(QJsonDocument::Compact));
    return QString::fromLatin1(digest.result().toHex());
}

namespace {

constexpr int SessionKey = Qt::UserRole + 4;
constexpr int Route = Qt::UserRole + 5;
constexpr int PinNumber = Qt::UserRole + 6;

// Preserve the user's order among roots and among sessions with no active
// question. The issuer, not a display timestamp, orders the waiting group.
class Pin final : public QListWidgetItem {
public:
    explicit Pin(quint64 position) : position(position) {}
    bool operator<(const QListWidgetItem &other) const override
    {
        const auto &pin = static_cast<const Pin &>(other);
        return std::tie(priority, position) < std::tie(pin.priority, pin.position);
    }
    int priority = 0;
    const quint64 position;
};

class ViewButton final : public QToolButton {
public:
    ViewButton(QWidget *parent, bool inbox) : QToolButton(parent), inbox(inbox)
    {
        setObjectName(inbox ? "agentInbox" : "agentNested");
        setAccessibleName(inbox ? "Inbox" : "Nested sub-agents");
        setAccessibleDescription(inbox ? "Oldest active questions first, then other pins. Does not start checks."
                                       : "Pin order. Gents rc8 does not report parent sessions. Each pin is a root.");
        setToolTip(accessibleName() + " · " + accessibleDescription());
        setCheckable(true);
        setFocusPolicy(Qt::TabFocus);
        setFixedSize(30, 26);
    }

private:
    void paintEvent(QPaintEvent *event) override
    {
        QToolButton::paintEvent(event);
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        p.translate(rect().center() + QPoint(1, 1));
        p.setPen(QPen(isChecked() ? palette().link() : palette().buttonText(), 1.6));
        if (inbox) {
            p.drawPolyline(QPolygon{{-8, 0}, {-5, -6}, {5, -6}, {8, 0}});
            p.drawPolygon(QPolygon{{-8, 0}, {-3, 0}, {-2, 2}, {2, 2}, {3, 0}, {8, 0}, {8, 6}, {-8, 6}});
        } else {
            p.drawLine(-5, -3, -5, 6);
            for (int y : {0, 6}) {
                p.drawLine(-5, y, 2, y);
                p.drawEllipse(QPoint(4, y), 2, 2);
            }
            p.drawEllipse(QPoint(-5, -5), 2, 2);
        }
    }
    const bool inbox;
};

class RailBalance final : public QSlider {
public:
    RailBalance(RailList *spaces, RailList *agents) : QSlider(Qt::Vertical), spaces(spaces), agents(agents)
    {
        setObjectName("railBalance");
        setAccessibleName("Spaces share of navigation, percent");
        setAccessibleDescription("Up gives Agents more room, Down gives Spaces more room. Home balances the lists.");
        setToolTip("Resize Spaces and Agents · Up / Down · Double-click to balance · Esc to cancel drag");
        setRange(20, 80);
        setValue(50);
        setSingleStep(5);
        setPageStep(5);
        setInvertedAppearance(true);
        setInvertedControls(true);
        setFocusPolicy(Qt::TabFocus);
        setCursor(Qt::SplitVCursor);
        setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        setFixedHeight(12);
    }

private:
    void paintEvent(QPaintEvent *) override
    {
        QPainter p(this);
        const auto color = dragging || hasFocus() || underMouse() ? palette().link().color() : palette().mid().color();
        p.fillRect(4, height() / 2, width() - 8, 1, color);
        p.fillRect(width() / 2 - 15, height() / 2 - 1, 30, 3, color);
    }

    bool event(QEvent *event) override
    {
        switch (event->type()) {
        case QEvent::Enter: case QEvent::Leave: update(); break;
        case QEvent::ShortcutOverride:
            if (dragging && static_cast<QKeyEvent *>(event)->key() == Qt::Key_Escape) {
                event->accept();
                return true;
            }
            break;
        case QEvent::FocusOut: case QEvent::Hide: case QEvent::TouchCancel: case QEvent::WindowBlocked:
        case QEvent::WindowDeactivate: case QEvent::UngrabMouse:
            if (dragging) finish(true);
            break;
        default: break;
        }
        return QSlider::event(event);
    }

    void mousePressEvent(QMouseEvent *event) override
    {
        if (event->buttons() != Qt::LeftButton || event->button() != Qt::LeftButton) return;
        original = value();
        start = event->globalPosition().y();
        previous = window()->focusWidget();
        dragging = true;
        setFocus(Qt::MouseFocusReason);
        update();
    }

    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (!dragging) return;
        const int available = spaces->height() + agents->height();
        if (available) setValue(original + qRound(100 * (event->globalPosition().y() - start) / available));
    }

    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (dragging && event->button() == Qt::LeftButton) {
            mouseMoveEvent(event);
            finish(false);
        }
    }

    void mouseDoubleClickEvent(QMouseEvent *event) override
    {
        if (event->button() == Qt::LeftButton) setValue(50);
    }

    void wheelEvent(QWheelEvent *event) override { event->ignore(); }

    void keyPressEvent(QKeyEvent *event) override
    {
        if (dragging) {
            if (event->key() == Qt::Key_Escape) finish(true);
            return;
        }
        if (event->key() == Qt::Key_Home) setValue(50);
        else QSlider::keyPressEvent(event);
    }

    void finish(bool cancel)
    {
        dragging = false;
        if (cancel) setValue(original);
        if (hasFocus() && previous && previous->isVisible()) previous->setFocus();
        previous.clear();
        update();
    }

    RailList *spaces, *agents;
    QPointer<QWidget> previous;
    bool dragging = false;
    int original = 50;
    qreal start = 0;
};

QToolButton *heading(const QString &name)
{
    auto *button = new QToolButton;
    button->setObjectName("fold" + name);
    button->setText(name);
    button->setCheckable(true);
    button->setChecked(true);
    button->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
    button->setFocusPolicy(Qt::TabFocus);
    button->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    return button;
}

} // namespace

AgentRail::AgentRail(QWidget *parent, RailList *spaces) : QWidget(parent), spaces(spaces), pins(new RailList(nullptr)),
    spaceHeading(heading("Spaces")), agentHeading(heading("Agents")), balance(new RailBalance(spaces, pins)), box(new QVBoxLayout(this))
{
    box->setContentsMargins(0, 0, 0, 0);
    box->setSpacing(2);
    box->addWidget(spaceHeading);
    box->addWidget(spaces);
    box->addWidget(balance);
    box->addWidget(agentHeading);
    auto *modes = new QHBoxLayout;
    auto *choice = new QButtonGroup(this);
    nested = new ViewButton(this, false);
    inbox = new ViewButton(this, true);
    nested->setChecked(true);
    for (auto *button : {nested, inbox}) {
        choice->addButton(button);
        modes->addWidget(button);
        deskStyle(button, "QToolButton { border: 1px solid palette(mid); border-radius: 4px; background: palette(button); }"
                          "QToolButton:checked { border-color: palette(bright-text); background: palette(alternate-base); }"
                          "QToolButton:focus { border: 2px solid palette(link); }");
    }
    connect(inbox, &QToolButton::toggled, this, &AgentRail::filter);
    needs = new QToolButton;
    needs->setObjectName("agentNeeds");
    needs->setCheckable(true);
    needs->setFocusPolicy(Qt::TabFocus);
    needs->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
    needs->setFixedHeight(26);
    needs->setToolTip("Active questions matching pinned sessions at the last delivery check. No match is not proof of agent availability.");
    modes->addWidget(needs, 1);
    modes->addStretch(0);
    box->addLayout(modes);
    connect(needs, &QToolButton::toggled, this, &AgentRail::filter);
    box->addWidget(pins);
    box->addStretch();
    for (auto *list : {spaces, pins}) {
        list->setMinimumHeight(38);
        list->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Ignored);
    }
    pins->setObjectName("agentPins");
    pins->setAccessibleName("Pinned Gents sessions in this window");
    pins->setAccessibleDescription("Arrows preview. Enter checks the session. Space opens actions including local saved tasks. Escape returns to the desk. Pins are not running status.");
    pins->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    pins->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
    pins->setTextElideMode(Qt::ElideMiddle);
    pins->setUniformItemSizes(true);
    deskStyle(pins, "QListWidget { border: none; outline: 0; } QListWidget::item { padding: 6px 3px; }"
                    "QListWidget::item:focus { border: 1px solid palette(link); }");
    connect(pins, &QListWidget::itemActivated, this, [this](QListWidgetItem *row) {
        if (open) open(row->data(Qt::UserRole).toJsonObject(), Open::Inspect);
    });
    pins->actions = [this](QListWidgetItem *row, QPoint point) { showMenu(row->data(Qt::UserRole).toJsonObject(), point); };
    connect(pins, &QListWidget::currentItemChanged, this, &AgentRail::cancelMenu);
    connect(pins->verticalScrollBar(), &QScrollBar::valueChanged, this, &AgentRail::cancelMenu);
    pins->leave = [this] { if (leave) leave(); };
    for (auto *button : {spaceHeading, agentHeading}) connect(button, &QToolButton::toggled, this, &AgentRail::arrange);
    connect(balance, &QSlider::valueChanged, this, &AgentRail::arrange);
    arrange();
}

int AgentRail::index(const QJsonObject &scope) const
{
    for (int i = 0; i < pins->count(); ++i)
        if (pins->item(i)->data(Qt::UserRole).toJsonObject() == scope) return i;
    return -1;
}

bool AgentRail::contains(const QJsonObject &scope) const { return index(scope) >= 0; }

void AgentRail::cancelMenu()
{
    if (offer) {
        auto *menu = offer.data();
        offer.clear();
        menu->close();
    }
}

void AgentRail::showMenu(const QJsonObject &scope, const QPoint &point)
{
    if (QApplication::activeModalWidget() || QApplication::activePopupWidget() || !window()->isActiveWindow()) return;
    auto *menu = new QMenu(pins);
    menu->setObjectName("agentActions");
    menu->setAttribute(Qt::WA_DeleteOnClose);
    offer = menu;
    const auto label = visibleMessage(scope["sessionId"].toString());
    // Some menu styles draw a section as a bare separator.
    const auto tag = " · " + sessionKey(scope).left(8);
    menu->setAccessibleName(label + tag);
    menu->addAction(menu->fontMetrics().elidedText(label, Qt::ElideMiddle, 230) + tag)->setEnabled(false);
    menu->addSeparator();
    // Current selection alone cannot fence change-away-and-back or an
    // unpin/re-pin. A new projection revokes the offer before reordering.
    const auto take = [this, menu, scope] {
        if (offer != menu) return false;
        offer.clear();
        const auto *row = pins->currentItem();
        return row && !row->isHidden() && row->data(Qt::UserRole).toJsonObject() == scope &&
               pins->isVisible() && window()->isActiveWindow() && !QApplication::activeModalWidget();
    };
    const auto action = [this, menu, scope, take](const QString &title, Open mode) {
        menu->addAction(title, this, [this, scope, take, mode] {
            if (take() && open) open(scope, mode);
        });
    };
    action("Saved tasks…", Open::Tasks);
    if (const auto active = questions(scope).size()) action(QString("Needs you · %1…").arg(active), Open::Questions);
    action("Inspect session…", Open::Inspect);
    action("Add to Focus", Open::Focus);
    action("Gather visible pins…", Open::Gather);
    menu->addSeparator();
    menu->addAction("Unpin session", this, [this, scope, take] {
        if (!take()) return;
        toggle(scope, {});
        if (!pins->isVisible() && leave) leave();
    });
    menu->popup(point);
}

bool AgentRail::hasPins() const { return pins->count() > 0; }

void AgentRail::gather(const QJsonObject &instance, const LinkedPreview &preview, bool visibleOnly) const
{
    QList<GatherSession> entries;
    for (int i = 0; i < pins->count(); ++i) {
        auto *row = pins->item(i);
        if (visibleOnly && row->isHidden()) continue;
        const auto key = row->data(SessionKey).toString();
        entries.append({row->data(Qt::UserRole).toJsonObject(), {{"Agents / Pinned in this window · " + key.left(8), {}}}, counts.value(key).keys});
    }
    if (!entries.isEmpty()) showGather(window(), instance, std::move(entries), known, preview);
}

bool AgentRail::toggle(const QJsonObject &scope, const QString &description)
{
    const int at = index(scope);
    if (at >= 0) {
        delete pins->takeItem(at);
    } else {
        // The short suffix disambiguates repeated session names visually;
        // every activation uses the full native scope, never the suffix.
        auto *row = new Pin(++nextPin);
        pins->addItem(row);
        row->setData(Qt::UserRole, scope);
        row->setData(SessionKey, sessionKey(scope));
        row->setData(PinNumber, row->position);
        row->setData(Route, description);
        row->setToolTip(Qt::convertFromPlainText(description));
        // A pin can own keyboard focus, never the active-space highlight.
        pins->setCurrentItem(row, QItemSelectionModel::NoUpdate);
        if (pins->count() == 1) agentHeading->setChecked(true);
    }
    if (!pins->count()) {
        ++series;
        known = false;
        counts.clear();
    }
    emit membership(pins->count() != 0);
    filter();
    emit updated();
    return at < 0;
}

QSet<QString> AgentRail::questions(const QJsonObject &scope) const
{
    const int row = index(scope);
    return row < 0 ? QSet<QString>{} : counts.value(pins->item(row)->data(SessionKey).toString()).keys;
}

QString AgentRail::view() const { return inbox->isChecked() ? "inbox" : "nested_sub_agents"; }

void AgentRail::setView(const QString &name)
{
    ++series; // A profile applied since departure wins over a window override.
    (name == "inbox" ? inbox : nested)->setChecked(true);
}

AgentRail::Reading AgentRail::reading() const
{
    if (!pins->count()) return {};
    // Remember only window-local pin numbers. Removing and pinning the
    // same session again must not transfer a previous keyboard choice.
    const auto *row = static_cast<Pin *>(pins->currentItem());
    return {TreePlace::capture(pins, PinNumber), series, row ? row->position : 0,
            delivery, agentHeading->isChecked(), inbox->isChecked(), needs->isChecked()};
}

void AgentRail::restore(const Reading &point)
{
    if (point.series != series) return;
    {
        const QSignalBlocker mode(inbox), limit(needs), fold(agentHeading);
        (point.inbox ? inbox : nested)->setChecked(true);
        if (point.delivery == delivery) needs->setChecked(point.limited);
        agentHeading->setChecked(point.expanded);
    }
    filter();
    box->activate();
    Pin *choice = nullptr;
    for (int i = 0; point.current && i < pins->count(); ++i) {
        auto *row = static_cast<Pin *>(pins->item(i));
        if (row->position == point.current && !row->isHidden()) {
            choice = row;
            break;
        }
    }
    pins->setCurrentItem(choice, QItemSelectionModel::NoUpdate);
    point.top.restore(pins, PinNumber);
}

void AgentRail::observe(const QHash<QString, SessionQuestions> &matches, bool verified, bool enabled)
{
    verified &= pins->count() != 0;
    if (known == verified && following == enabled && (!verified || counts == matches)) return;
    if (following != enabled) ++delivery;
    following = enabled;
    known = verified;
    if (verified) counts = matches;
    else counts.clear();
    filter();
    emit updated();
}

void AgentRail::filter()
{
    cancelMenu();
    pins->revoke();
    const auto place = TreePlace::capture(pins);
    const bool limited = known && needs->isChecked();
    auto *current = pins->currentItem();
    const bool keepVisible = current && pins->hasFocus() && pins->viewport()->rect().intersects(pins->visualItemRect(current));
    bool moved = false;
    int total = 0;
    const bool grouped = inbox->isChecked();
    for (int i = 0; i < pins->count(); ++i) {
        auto *row = static_cast<Pin *>(pins->item(i));
        const auto key = row->data(SessionKey).toString();
        const auto sample = counts.constFind(key);
        const int n = sample == counts.cend() ? 0 : sample->keys.size();
        total += n;
        row->priority = grouped && n ? sample->oldest : std::numeric_limits<int>::max();
        if (i && *row < *pins->item(i - 1)) moved = true;
        const auto prefix = n ? QString("%1 waiting · ").arg(n) : !grouped ? QString() :
            known ? QString("No match · ") : following ? QString("Unknown · ") : QString("Not checked · ");
        const auto name = visibleMessage(row->data(Qt::UserRole).toJsonObject()["sessionId"].toString());
        row->setText(prefix + name + "\nGents · " + key.left(8));
        row->setData(Qt::AccessibleTextRole, prefix + "Pinned local Gents session · " + row->data(Route).toString());
    }
    if (moved) pins->sortItems();
    for (int i = 0; i < pins->count(); ++i) {
        auto *row = pins->item(i);
        row->setHidden(limited && !counts.contains(row->data(SessionKey).toString()));
    }
    if (current && current->isHidden()) pins->setCurrentItem(nullptr, QItemSelectionModel::NoUpdate);
    else if (current) pins->setCurrentItem(current, QItemSelectionModel::NoUpdate);
    place.restore(pins);
    if (keepVisible && !current->isHidden() && !pins->viewport()->rect().intersects(pins->visualItemRect(current)))
        pins->scrollToItem(current);
    pins->setAccessibleName((grouped ? inbox : nested)->accessibleName() + " · Pinned Gents sessions in this window");
    waiting = total;
    needs->setEnabled(known);
    needs->setText(known ? QString("Needs you · %1").arg(total) : "Needs you · Unknown");
    if (!following) {
        const QSignalBlocker block(needs);
        needs->setChecked(false);
    }
    arrange();
}

void AgentRail::arrange()
{
    const bool top = spaceHeading->isChecked(), bottom = pins->count() && agentHeading->isChecked();
    if (!bottom) cancelMenu();
    for (auto *button : {spaceHeading, agentHeading}) {
        button->setArrowType(button->isChecked() ? Qt::DownArrow : isRightToLeft() ? Qt::LeftArrow : Qt::RightArrow);
        button->setAccessibleDescription(button->isChecked() ? "Expanded. Activate to fold." : "Folded. Activate to expand.");
    }
    agentHeading->setText(!bottom && known && waiting ? QString("Agents · %1 waiting").arg(waiting) :
                          QString("Agents · %1 pinned").arg(pins->count()));
    agentHeading->setVisible(pins->count() > 0);
    spaces->setVisible(top);
    pins->setVisible(bottom);
    nested->setVisible(bottom);
    inbox->setVisible(bottom);
    needs->setVisible(bottom && following);
    balance->setVisible(top && bottom);
    box->setStretchFactor(spaces, top ? balance->value() : 0);
    box->setStretchFactor(pins, bottom ? 100 - balance->value() : 0);
    box->setStretch(box->count() - 1, top || bottom ? 0 : 1);
}
