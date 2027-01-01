#include "focus_desk.h"
#include "agent_rail.h"
#include "announce.h"
#include "visible_message.h"

#include <QFrame>
#include <QGridLayout>
#include <QLabel>
#include <QMessageBox>
#include <QPlainTextEdit>
#include <QScrollArea>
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
} // namespace

struct FocusDesk::View final : QFrame {
    explicit View(const GatherSession &session) : source{session.scope, session.origins, {}}
    {
        setObjectName("focusView");
        setFrameShape(QFrame::StyledPanel);
        auto *box = new QVBoxLayout(this);
        auto *title = label("focusSession");
        const auto name = visibleMessage(source.scope["sessionId"].toString()) + " · " + AgentRail::sessionKey(source.scope).left(8);
        title->setText(name + " · Read only");
        setAccessibleName(title->text());
        box->addWidget(title);
        state = label("focusState");
        state->setText("Not checked in Focus");
        box->addWidget(state);
        detail = new QPlainTextEdit;
        detail->setObjectName("focusSource");
        detail->setAccessibleName("Sources at addition and exact identity of " + name);
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setMinimumHeight(98);
        detail->setPlainText(visibleMessage(source.description()));
        box->addWidget(detail, 1);
        auto *bar = new QHBoxLayout;
        saved = action(bar, "focusTasks", "Saved tasks…");
        bar->addStretch();
        remove = action(bar, "focusRemove", "Remove");
        remove->setAccessibleName("Remove " + name + " from Focus only");
        box->addLayout(bar);
    }
    const GatherSession source;
    QLabel *state;
    QPlainTextEdit *detail;
    QPushButton *saved, *remove;
};

FocusDesk::FocusDesk(QWidget *parent) : QWidget(parent), activation(parent->window())
{
    hide();
    setObjectName("focusDesk");
    setAccessibleName("Focus · Gents links in this window");
    auto *box = new QVBoxLayout(this);
    box->setContentsMargins(0, 0, 0, 0);
    auto *top = new QHBoxLayout;
    summary = label("focusSummary");
    top->addWidget(summary, 1);
    auto *exit = action(top, "focusExit", "Exit Focus");
    box->addLayout(top);
    auto *bar = new QHBoxLayout;
    projects = action(bar, "focusProjects", "Projects…");
    pins = action(bar, "focusPins", "Pins…");
    pins->setToolTip("Gather this window’s pins and choose links to keep");
    compare = action(bar, "focusGather", "Gather…");
    compare->setToolTip("Compare these links and preview their original paths");
    check = action(bar, "focusRefresh", "Refresh");
    check->setToolTip("Check the local Gents session list. No message text.");
    clear = action(bar, "focusClear", "Clear…");
    bar->addStretch();
    box->addLayout(bar);
    notice = label("focusNotice");
    box->addWidget(notice);
    scroll = new QScrollArea;
    scroll->setWidgetResizable(true);
    scroll->setFrameShape(QFrame::NoFrame);
    auto *surface = new QWidget;
    grid = new QGridLayout(surface);
    grid->setContentsMargins(0, 0, 0, 0);
    scroll->setWidget(surface);
    scroll->viewport()->installEventFilter(this);
    box->addWidget(scroll, 1);
    setFocusProxy(exit);
    activation.bind(exit, [this] { emit leave(); });
    activation.bind(projects, [this] { emit projectsRequested(); });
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

int FocusDesk::keep(const QList<GatherSession> &sessions)
{
    const auto before = views.size();
    for (const auto &session : sessions) {
        if (included.contains(session.scope)) continue;
        auto *view = new View(session);
        views.append(view);
        included.insert(session.scope, view);
        activation.bind(view->remove, [this, view] { remove(view); });
        activation.bind(view->saved, [this, view] { tasks(view->source.scope); });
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

void FocusDesk::available(const QJsonObject &instance, bool havePins, bool haveProjects)
{
    if (owner != instance) {
        delete std::exchange(reader, nullptr);
        owner = instance;
        for (auto *view : std::as_const(views)) view->state->setText("Unknown · Check this source again");
    }
    const bool ready = !owner.isEmpty();
    pins->setEnabled(ready && havePins);
    projects->setEnabled(haveProjects);
    compare->setEnabled(ready && !views.isEmpty());
    check->setEnabled(ready && !views.isEmpty() && !reader);
    for (auto *view : std::as_const(views)) view->saved->setEnabled(ready);
}

void FocusDesk::enter()
{
    show();
    if (views.isEmpty()) setFocus();
    else if (auto *last = focusWidget(); last && last->isVisible() && last->isEnabled()) last->setFocus();
    else views.first()->detail->setFocus();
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
        "No links yet. In Projects, check links and choose Gather. Or open Pins. Check the sessions to keep, then choose Add to Focus. No terminal is started.");
    clear->setEnabled(count);
    available(owner, pins->isEnabled(), projects->isEnabled());
    columns = 0;
    arrange();
    emit countChanged(count);
}

bool FocusDesk::eventFilter(QObject *target, QEvent *event)
{
    if (target == scroll->viewport() && event->type() == QEvent::Resize) arrange();
    return false;
}

void FocusDesk::arrange()
{
    const int fit = qMax(1, scroll->viewport()->width() / 330);
    const int next = qMin(fit, int(views.size()));
    if (next == columns) return;
    columns = next;
    activation.cancel();
    for (int i = 0; i < views.size(); ++i) {
        auto *view = views.at(i);
        grid->removeWidget(view);
        grid->addWidget(view, i / columns, i % columns);
        view->show();
    }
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
    grid->removeWidget(view);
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
        for (auto *view : std::as_const(views)) delete view;
        views.clear();
        included.clear();
        updateCount();
        emit leave();
    });
    ask->open();
}
