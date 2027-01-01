#include "agent_rail.h"
#include "colors.h"
#include "space_list.h"
#include "tree_place.h"
#include "visible_message.h"

#include <QCryptographicHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QPointer>
#include <QTextDocument>
#include <QSlider>
#include <QToolButton>
#include <QVBoxLayout>

namespace {

constexpr int SessionKey = Qt::UserRole + 4;
constexpr int Route = Qt::UserRole + 5;

// Same ordered ASCII tuple as gentrix gents inbox --delivery --by-session.
// Pin identity and activation still use the original full scope.
QString sessionKey(const QJsonObject &scope)
{
    const QJsonArray route{scope["installation"], scope["nodeDid"], scope["agentDid"],
                           scope["requesterDid"], scope["sessionId"], scope["createdAt"]};
    QCryptographicHash digest(QCryptographicHash::Sha256);
    digest.addData(QByteArrayLiteral("gentrix.v1.gents-session\0"));
    digest.addData(QJsonDocument(route).toJson(QJsonDocument::Compact));
    return QString::fromLatin1(digest.result().toHex());
}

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
    needs = new QToolButton;
    needs->setObjectName("agentNeeds");
    needs->setCheckable(true);
    needs->setFocusPolicy(Qt::TabFocus);
    needs->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    needs->setToolTip("Active questions matching pinned sessions at the last delivery check. No match is not proof of agent availability.");
    box->addWidget(needs);
    connect(needs, &QToolButton::toggled, this, &AgentRail::filter);
    box->addWidget(pins);
    box->addStretch();
    for (auto *list : {spaces, pins}) {
        list->setMinimumHeight(38);
        list->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Ignored);
    }
    pins->setObjectName("agentPins");
    pins->setAccessibleName("Pinned Gents sessions in this window");
    pins->setAccessibleDescription("Arrows preview. Enter checks the exact session. Escape returns to the desk. Pins are not running status.");
    pins->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    pins->setTextElideMode(Qt::ElideMiddle);
    pins->setUniformItemSizes(true);
    deskStyle(pins, "QListWidget { border: none; outline: 0; } QListWidget::item { padding: 6px 3px; }"
                    "QListWidget::item:focus { border: 1px solid palette(link); }");
    connect(pins, &QListWidget::itemActivated, this, [this](QListWidgetItem *row) {
        if (inspect) inspect(row->data(Qt::UserRole).toJsonObject());
    });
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

bool AgentRail::toggle(const QJsonObject &scope, const QString &description)
{
    const int at = index(scope);
    if (at >= 0) {
        delete pins->takeItem(at);
    } else {
        // The short suffix disambiguates repeated session names visually;
        // every activation uses the full native scope, never the suffix.
        auto *row = new QListWidgetItem(pins);
        row->setData(Qt::UserRole, scope);
        row->setData(SessionKey, sessionKey(scope));
        row->setData(Route, description);
        row->setToolTip(Qt::convertFromPlainText(description));
        // A pin can own keyboard focus, never the active-space highlight.
        pins->setCurrentItem(row, QItemSelectionModel::NoUpdate);
        if (pins->count() == 1) agentHeading->setChecked(true);
    }
    if (!pins->count()) {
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
    return row < 0 ? QSet<QString>{} : counts.value(pins->item(row)->data(SessionKey).toString());
}

void AgentRail::observe(const QHash<QString, QSet<QString>> &matches, bool verified, bool enabled)
{
    verified &= pins->count() != 0;
    if (known == verified && following == enabled && (!verified || counts == matches)) return;
    following = enabled;
    known = verified;
    if (verified) counts = matches;
    else counts.clear();
    filter();
    emit updated();
}

void AgentRail::filter()
{
    pins->revoke();
    const auto place = TreePlace::capture(pins);
    const bool limited = known && needs->isChecked();
    auto *current = pins->currentItem();
    int total = 0;
    for (int i = 0; i < pins->count(); ++i) {
        auto *row = pins->item(i);
        const auto key = row->data(SessionKey).toString();
        const int n = counts.value(key).size();
        total += n;
        const auto prefix = n ? QString("%1 waiting · ").arg(n) : QString();
        const auto name = visibleMessage(row->data(Qt::UserRole).toJsonObject()["sessionId"].toString());
        row->setText(prefix + name + "\nGents · " + key.left(8));
        row->setData(Qt::AccessibleTextRole, prefix + "Pinned local Gents session · " + row->data(Route).toString());
        row->setHidden(limited && !n);
    }
    if (current && current->isHidden()) pins->setCurrentItem(nullptr, QItemSelectionModel::NoUpdate);
    else if (current) pins->setCurrentItem(current, QItemSelectionModel::NoUpdate);
    place.restore(pins);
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
    for (auto *button : {spaceHeading, agentHeading}) {
        button->setArrowType(button->isChecked() ? Qt::DownArrow : isRightToLeft() ? Qt::LeftArrow : Qt::RightArrow);
        button->setAccessibleDescription(button->isChecked() ? "Expanded. Activate to fold." : "Folded. Activate to expand.");
    }
    agentHeading->setText(!bottom && known && waiting ? QString("Agents · %1 waiting").arg(waiting) :
                          QString("Agents · %1 pinned").arg(pins->count()));
    agentHeading->setVisible(pins->count() > 0);
    spaces->setVisible(top);
    pins->setVisible(bottom);
    needs->setVisible(bottom && following);
    balance->setVisible(top && bottom);
    box->setStretchFactor(spaces, top ? balance->value() : 0);
    box->setStretchFactor(pins, bottom ? 100 - balance->value() : 0);
    box->setStretch(box->count() - 1, top || bottom ? 0 : 1);
}
