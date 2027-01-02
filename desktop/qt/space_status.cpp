#include "space_status.h"
#include "colors.h"

#include <QAction>
#include <QEvent>
#include <QLabel>
#include <QMenu>
#include <QTime>
#include <QToolButton>
#include <utility>

namespace {
const auto separator = QStringLiteral("  ·  ");
constexpr int gap = 6;
}

SpaceStatus::SpaceStatus(QWidget *parent)
    : QWidget(parent), text(new QLabel(this)), more(new QToolButton(this)), menu(new QMenu(this))
{
    setObjectName("spaceStatus");
    setAccessibleName("Status of this space");
    setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Fixed);
    text->setObjectName("spaceStatusText");
    text->setTextFormat(Qt::PlainText);
    text->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
    more->setObjectName("spaceStatusMore");
    more->setText("…");
    more->setAccessibleName("More status items for this space");
    more->setToolTip(more->accessibleName());
    more->setFocusPolicy(Qt::TabFocus);
    deskStyle(more, "QToolButton { padding: 0 5px; border: 1px solid palette(mid); border-radius: 4px; }"
                    "QToolButton:hover, QToolButton:focus { border-color: palette(link); }");
    menu->setObjectName("spaceStatusMenu");
    menu->setAccessibleName(more->accessibleName());
    connect(more, &QToolButton::clicked, this, [this] {
        populateMenu();
        menu->popup(more->mapToGlobal(QPoint(0, more->height())));
    });
    minute.setSingleShot(true);
    minute.setTimerType(Qt::PreciseTimer);
    connect(&minute, &QTimer::timeout, this, &SpaceStatus::refresh);
    hide();
}

void SpaceStatus::setOrder(const QJsonArray &values)
{
    if (order == values)
        return;
    order = values;
    tracking = order.contains("view") || order.contains("position");
    updateGeometry();
    if (order.isEmpty())
        hide();
    else if (isVisible())
        refresh();
    else
        show();
}

void SpaceStatus::setCounts(std::optional<Counts> next)
{
    if (counts == next) return;
    counts = next;
    if (isVisible())
        refresh();
}

void SpaceStatus::setView(const View &next)
{
    if (view == next) return;
    view = next;
    if (tracking && isVisible()) refresh();
}

QSize SpaceStatus::minimumSizeHint() const
{
    return more->sizeHint().expandedTo(QSize(0, text->fontMetrics().height()));
}

QSize SpaceStatus::sizeHint() const
{
    // Reserve a typical line, never a width (or height) derived from live values.
    QString sample;
    for (const auto &key : order) {
        if (!sample.isEmpty())
            sample += separator;
        sample += key == "tabs" ? "88 tabs" : key == "panes" ? "88 panes" :
                  key == "parked" ? "88 parked" : key == "reviews" ? "88/88 due" :
                  key == "view" ? "All minimized" :
                  key == "position" ? "Pane 88/88" : "88:88";
    }
    return minimumSizeHint().expandedTo(text->fontMetrics().size(Qt::TextSingleLine, sample));
}

void SpaceStatus::showEvent(QShowEvent *)
{
    refresh();
}

void SpaceStatus::hideEvent(QHideEvent *)
{
    minute.stop();
    menu->hide();
}

void SpaceStatus::resizeEvent(QResizeEvent *)
{
    fit();
}

void SpaceStatus::changeEvent(QEvent *event)
{
    QWidget::changeEvent(event);
    if (event->type() == QEvent::FontChange || event->type() == QEvent::StyleChange) {
        updateGeometry();
        fit();
    }
}

void SpaceStatus::refresh()
{
    items.clear();
    for (const auto &value : order) {
        const auto key = value.toString();
        if (key == "tabs") {
            if (counts)
                items.append({key, QString::number(counts->tabs) + (counts->tabs == 1 ? " tab" : " tabs"),
                              QString("Open tabs: %1").arg(counts->tabs)});
            else items.append({key, "Tabs unknown", "Open tab count unavailable"});
        } else if (key == "panes") {
            if (counts)
                items.append({key, QString::number(counts->panes) + (counts->panes == 1 ? " pane" : " panes"),
                              QString("Open panes: %1").arg(counts->panes)});
            else items.append({key, "Panes unknown", "Open pane count unavailable"});
        } else if (key == "parked") {
            if (counts)
                items.append({key, QString::number(counts->parked) + " parked", QString("Parked tabs: %1").arg(counts->parked)});
            else items.append({key, "Holds unknown", "Parked tab count unavailable"});
        } else if (key == "reviews") {
            if (!counts)
                items.append({key, "Check holds", "Park reviews unavailable. Refresh the desk."});
            else if (!counts->parked)
                items.append({key, "No holds", "Park reviews: no parked tabs in this space"});
            else if (!counts->timed)
                items.append({key, "No deadline", "Park reviews: no deadlines in this space"});
            else if (!counts->due)
                items.append({key, "Check time", "Park reviews: deadline clock unavailable"});
            else
                items.append({key, QString("%1/%2 due").arg(*counts->due).arg(counts->timed),
                              QString("Park reviews: %1 of %2 timed holds due in this space").arg(*counts->due).arg(counts->timed)});
        } else if (key == "view") {
            items.append({key, view.mode, "View in this window: " + view.mode});
        } else if (key == "position") {
            if (view.count)
                items.append({key, QString("Pane %1/%2").arg(view.position).arg(view.count),
                              QString("Active pane %1 of %2 in this tab, excluding minimized panes").arg(view.position).arg(view.count)});
            else
                items.append({key, "No pane", "No active pane: " + view.mode});
        } else if (key == "clock") {
            const auto now = QTime::currentTime();
            const auto time = now.toString("HH:mm");
            items.append({key, time, "Local time: " + time});
            if (!minute.isActive())
                minute.start(60000 - now.second() * 1000 - now.msec());
        }
    }
    if (!order.contains("clock"))
        minute.stop();
    fit();
}

void SpaceStatus::fit()
{
    const auto metrics = text->fontMetrics();
    QString line;
    for (const auto &item : std::as_const(items)) {
        if (!line.isEmpty())
            line += separator;
        line += item.text;
    }
    // The children never participate in the parent layout. Reserve the button
    // only when needed, then remove entire items from the low-priority end.
    int available = width();
    shown = int(items.size());
    if (metrics.size(Qt::TextSingleLine, line).width() > available) {
        const int button = more->sizeHint().width();
        more->setGeometry(width() - button, 0, button, height());
        available -= button + gap;
        do {
            --shown;
            line.chop(items.at(shown).text.size() + (shown ? separator.size() : 0));
        } while (shown && metrics.size(Qt::TextSingleLine, line).width() > available);
    }
    QString visible, hidden;
    for (int i = 0; i < items.size(); ++i) {
        auto &description = i < shown ? visible : hidden;
        if (!description.isEmpty())
            description += ", ";
        description += items.at(i).detail;
    }
    text->setText(line);
    text->setAccessibleName(visible);
    text->setToolTip(text->accessibleName());
    text->setGeometry(0, 0, qMax(0, available), height());
    text->setVisible(shown != 0);
    more->setAccessibleDescription(hidden);
    if (hidden.isEmpty())
        menu->hide();
    else if (menu->isVisible())
        populateMenu();
    more->setVisible(!hidden.isEmpty());
}

void SpaceStatus::populateMenu()
{
    // Information only. Preserve the keyboard selection across live updates.
    const auto *active = menu->activeAction();
    const auto selected = active ? active->data().toString() : QString();
    auto actions = menu->actions();
    QAction *current = nullptr;
    for (int i = shown; i < items.size(); ++i) {
        const auto &item = items.at(i);
        auto *action = actions.value(i - shown);
        if (!action)
            action = menu->addAction(item.detail);
        else if (action->text() != item.detail)
            action->setText(item.detail);
        if (action->data() != item.key)
            action->setData(item.key);
        if (item.key == selected)
            current = action;
    }
    while (actions.size() > items.size() - shown)
        delete actions.takeLast();
    if (!selected.isEmpty())
        menu->setActiveAction(current ? current : actions.first());
}
