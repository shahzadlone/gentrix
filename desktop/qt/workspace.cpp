#include "workspace.h"
#include "gentrix.h"
#include "park.h"
#include "profile.h"
#include "terminal.h"

#include <QApplication>
#include <QClipboard>
#include <QDir>
#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QMenu>
#include <QPainter>
#include <QProcess>
#include <QPushButton>
#include <QSet>
#include <QShortcut>
#include <QSocketNotifier>
#include <QSplitter>
#include <QStackedWidget>
#include <QTimer>
#include <QVBoxLayout>
#include <ctime>
#include <utility>
#include <unistd.h>

namespace {

QString paneId(const QJsonValue &target)
{
    return target.toObject()["pane"].toString();
}

// Local Linux keeper deadlines use the boot clock, including suspend. This
// display has no authority to perform an action when the countdown reaches zero.
void updateDeadlines(QMenu *menu)
{
    timespec time{};
    const bool known = clock_gettime(CLOCK_BOOTTIME, &time) == 0;
    const quint64 now = quint64(time.tv_sec) * 1000 + time.tv_nsec / 1000000;
    for (auto *action : menu->actions()) {
        const auto deadline = action->data().toULongLong();
        if (!deadline)
            continue;
        QString timer;
        if (!known)
            timer = "Time unavailable";
        else if (deadline <= now)
            timer = "Needs review";
        else {
            const auto seconds = (deadline - now + 999) / 1000;
            timer = QString("%1:%2 left").arg(seconds / 60).arg(seconds % 60, 2, 10, QChar('0'));
        }
        action->setText("Recover · " + action->objectName().left(8) + " · " + timer);
    }
}

// A branch only ever replaces its named leaf. Keep existing terminal widgets,
// grants, selection and private scroll positions while another pane is added.
class Page final : public QWidget {
public:
    Page(QWidget *parent, InputFence &fence, bool readOnly, const QJsonObject &tab, bool claimRoot)
        : QWidget(parent), id(tab["id"].toString()), fence(fence), readOnly(readOnly)
    {
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        current = paneId(tab["root"]);
        box->addWidget(add(current, claimRoot));
        setFocusProxy(leaves[current]);
        connect(qApp, &QApplication::focusChanged, this, [this](QWidget *, QWidget *next) {
            if (!next || !isAncestorOf(next))
                return;
            for (auto it = leaves.cbegin(); it != leaves.cend(); ++it) {
                if (it.value()->isAncestorOf(next)) {
                    current = it.key();
                    setFocusProxy(it.value());
                    updateMap();
                    return;
                }
            }
        });
    }

    void bindButton(QPushButton *tab)
    {
        button = tab;
        button->setContextMenuPolicy(Qt::ActionsContextMenu);
        copy = new QAction("Copy task reference", button);
        copy->setShortcut(QKeySequence::Copy);
        copy->setShortcutContext(Qt::WidgetShortcut);
        button->addAction(copy);
        connect(copy, &QAction::triggered, this, [this] {
            const auto task = tasks.value(current);
            if (!task.isEmpty())
                QApplication::clipboard()->setText("task:" + task);
        });
    }

    QStringList members() const { return leaves.keys(); }

    bool canDrain() const
    {
        for (auto *leaf : leaves)
            if (!canDrainPane(leaf))
                return false;
        return true;
    }

    void releaseWriters(std::function<void(bool)> done)
    {
        // Completions can be synchronous for a previously released pane.
        outstanding = leaves.size();
        failed = false;
        setEnabled(false);
        for (auto *leaf : std::as_const(leaves)) {
            drainPane(leaf, [this, done](bool released) {
                failed |= !released;
                if (!--outstanding)
                    done(!failed);
            });
        }
    }

    void requestWriters()
    {
        for (auto *leaf : std::as_const(leaves))
            resumePane(leaf);
    }

    void setDetailed(bool enabled)
    {
        if (detailed != enabled) {
            detailed = enabled;
            updateMap();
        }
    }

    void updateTree(const QJsonObject &tab, const QHash<QString, QString> &bindings, bool detailedMaps,
                    bool claimAll, const QString &claimPane)
    {
        detailed = detailedMaps;
        revision = tab["revision"].toString();
        const auto root = tab["root"].toObject();
        tasks.insert(paneId(root), bindings.value(root["run"].toString()));
        for (const auto &value : tab["splits"].toArray()) {
            const auto branch = value.toObject();
            const auto child = paneId(branch["target"]);
            tasks.insert(child, bindings.value(branch["target"].toObject()["run"].toString()));
            if (leaves.contains(child))
                continue;
            const auto anchor = branch["anchor"].toString();
            const auto side = branch["side"].toString();
            auto *leaf = leaves.value(anchor);
            if (!leaf)
                continue;
            const bool horizontal = side == "left" || side == "right";
            auto *split = new QSplitter(horizontal ? Qt::Horizontal : Qt::Vertical);
            split->setAccessibleName(horizontal ? "Horizontal split" : "Vertical split");
            split->setChildrenCollapsible(false);
            split->setHandleWidth(6);
            const bool hadFocus = leaf->isAncestorOf(QApplication::focusWidget());
            if (auto *parent = qobject_cast<QSplitter *>(leaf->parentWidget())) {
                parent->replaceWidget(parent->indexOf(leaf), split);
            } else {
                delete layout()->replaceWidget(leaf, split);
            }
            split->addWidget(leaf);
            auto *added = add(child, claimAll || child == claimPane);
            split->insertWidget(side == "left" || side == "above" ? 0 : 1, added);
            added->show();
            split->setSizes({1, 1});
            connect(split, &QSplitter::splitterMoved, this, [this] { updateMap(); });
            leaf->show();
            split->show();
            if (hadFocus)
                leaf->setFocus();
        }
        updateMap();
    }

    void select(const QString &pane)
    {
        if (auto *leaf = leaves.value(pane)) {
            button->click();
            leaf->setFocus();
        }
    }

    QString id, revision, current;
    QPushButton *button = nullptr;

private:
    QWidget *add(const QString &pane, bool claim)
    {
        const auto access = readOnly ? Access::Observe : claim ? Access::Write : Access::Request;
        auto *leaf = makePane(this, pane, access, fence);
        leaf->setObjectName(pane);
        leaves.insert(pane, leaf);
        return leaf;
    }

    void draw(QPainter &painter, QWidget *widget, QRectF rect) const
    {
        if (auto *split = qobject_cast<QSplitter *>(widget)) {
            if (split->count() != 2)
                return;
            const auto sizes = split->sizes();
            const auto sum = sizes[0] + sizes[1];
            const double f = sum ? double(sizes[0]) / sum : 0.5;
            auto a = rect, b = rect;
            if (split->orientation() == Qt::Horizontal) {
                a.setWidth(rect.width() * f);
                b.setLeft(a.right());
            } else {
                a.setHeight(rect.height() * f);
                b.setTop(a.bottom());
            }
            draw(painter, split->widget(0), a);
            draw(painter, split->widget(1), b);
        } else {
            painter.fillRect(rect.adjusted(1, 1, -1, -1),
                             widget == leaves.value(current) ? QColor("#39e265") : QColor("#66776d"));
            if (detailed && rect.width() >= 15 && rect.height() >= 12) {
                const auto center = rect.center();
                painter.setPen(QPen(QColor("#0b0b0b"), 1.5));
                painter.drawLine(center + QPointF(-5, -3), center + QPointF(-2, 0));
                painter.drawLine(center + QPointF(-2, 0), center + QPointF(-5, 3));
                painter.drawLine(center + QPointF(0, 3), center + QPointF(5, 3));
            }
        }
    }

    void updateMap()
    {
        if (!button)
            return;
        QPixmap map(detailed ? QSize(64, 36) : QSize(36, 24));
        map.fill(Qt::transparent);
        QPainter painter(&map);
        draw(painter, layout()->itemAt(0)->widget(), map.rect());
        painter.end();
        button->setIcon(QIcon(map));
        button->setIconSize(map.size());
        auto title = "Terminal · " + id.left(6);
        if (detailed)
            title += leaves.size() == 1 ? QString(" · 1 pane") : QString(" · %1 panes").arg(leaves.size());
        button->setText(title);
        const auto task = tasks.value(current);
        copy->setEnabled(!task.isEmpty());
        button->setToolTip("Local · Tab " + id + "\nPane " + current +
                           (task.isEmpty() ? QString() : "\ntask:" + task + "\nCtrl+C on tab to copy"));
        button->setAccessibleDescription(QString("%1 terminals · active pane %2").arg(leaves.size()).arg(current));
    }

    InputFence &fence;
    bool readOnly;
    QHash<QString, QWidget *> leaves;
    QHash<QString, QString> tasks;
    QAction *copy = nullptr;
    qsizetype outstanding = 0;
    bool failed = false;
    bool detailed = false;
};

// Layout commands use the installed sibling CLI asynchronously. The terminal
// stream stays on the native Rust bridge; no polling or shell interpolation.
class Workspace final : public QObject {
public:
    Workspace(QStackedWidget *pages, QHBoxLayout *header, InputFence &fence, bool readOnly, Strip strip)
        : QObject(pages), pages(pages), fence(fence), readOnly(readOnly), strip(std::move(strip))
    {
        auto *layout = static_cast<QVBoxLayout *>(pages->parentWidget()->layout());
        notice = new QLabel;
        notice->setTextFormat(Qt::PlainText);
        notice->setWordWrap(true);
        notice->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        layout->insertWidget(1, notice);
        auto button = [header](const QString &name) {
            auto *b = new QPushButton(name);
            b->setAccessibleName(name);
            header->addWidget(b);
            return b;
        };
        create = button("New tab");
        create->setToolTip("Open a plain shell on this host");
        split = button("Split");
        split->setMenu(new QMenu(split));
        park = button("Park tab");
        park->setObjectName("parkTab");
        park->setToolTip("Review all terminals before parking this tab");
        park->setVisible(!readOnly);
        connect(park, &QPushButton::clicked, this, [this] {
            const auto *page = active();
            if (!page || busy || this->readOnly || storageBlocked)
                return;
            reviewPark(page->window(), page->id, page->revision, page->members(),
                       [this, id = page->id, rev = page->revision](QString duration) {
                parkTab(id, rev, duration);
            });
        });
        parked = button("Parked");
        parked->setMenu(new QMenu(parked));
        auto *clock = new QTimer(parked);
        connect(clock, &QTimer::timeout, this, [this] { updateDeadlines(parked->menu()); });
        connect(parked->menu(), &QMenu::aboutToShow, this, [this, clock] {
            updateDeadlines(parked->menu());
            clock->start(1000);
        });
        connect(parked->menu(), &QMenu::aboutToHide, clock, &QTimer::stop);
        reload = button("Refresh");
        if (!readOnly) {
            auto *settings = button("Settings");
            settings->setObjectName("profileSettings");
            settings->setToolTip("Review or import a Gentrix profile · Ctrl+,");
            auto *shortcut = new QShortcut(QKeySequence("Ctrl+,"), settings, settings, &QPushButton::click);
            shortcut->setAutoRepeat(false);
            connect(settings, &QPushButton::clicked, this, [this, settings] {
                settings->setFocus();
                openProfile(settings->window(), [this](bool enabled) {
                    ++styleRevision;
                    detailed = enabled;
                    for (auto *page : std::as_const(byId))
                        page->setDetailed(enabled);
                });
            });
        }
        connect(create, &QPushButton::clicked, this, [this] { run({"open"}); });
        connect(reload, &QPushButton::clicked, this, [this] { run({"tabs"}); });
        connect(split->menu(), &QMenu::aboutToShow, this, [this] {
            auto *menu = split->menu();
            menu->clear();
            const auto *page = active();
            if (!page)
                return;
            for (const auto &side : {QString("left"), QString("right"), QString("above"), QString("below")}) {
                const QStringList args{"split", page->current, side, page->revision};
                auto *item = menu->addAction("Host shell · " + side);
                connect(item, &QAction::triggered, this, [this, args] { run(args); });
            }
        });
        connect(pages, &QStackedWidget::currentChanged, this, [this] { controls(); });
        qApp->installEventFilter(this);
        create->setVisible(!readOnly);
        split->setVisible(!readOnly);
        parked->hide();
        notice->setText("Connecting to the local desk…");
        refresh.setSingleShot(true);
        connect(&refresh, &QTimer::timeout, this, &Workspace::reconcile);
        run({readOnly ? "tabs" : "desk"});
    }

    ~Workspace() override
    {
        stopWatching();
    }

private:
    bool interacting() const
    {
        return fence.composing || QApplication::activeModalWidget() ||
               QApplication::activePopupWidget() || QApplication::mouseButtons();
    }

    void reconcile()
    {
        if (busy || interacting()) {
            refresh.start(100);
            return;
        }
        run({"tabs"}, {}, 0, {}, true);
    }

    void stopWatching()
    {
        if (!watcher)
            return;
        watcher->setEnabled(false);
        ::close(int(watcher->socket()));
        watcher->deleteLater();
        watcher = nullptr;
    }

    void pauseUpdates()
    {
        notice->setText("Live layout updates paused. Refresh to reconnect. No jobs were restarted.");
        notice->show();
    }

    void watch()
    {
        if (watcher)
            return;
        const auto id = keeper.toLatin1();
        const int fd = gx_watch_layout(reinterpret_cast<const uint8_t *>(id.constData()), id.size(), revision);
        if (fd < 0) {
            pauseUpdates();
            return;
        }
        watcher = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(watcher, &QSocketNotifier::activated, this, [this, fd, armed = revision] {
            char token;
            const bool changed = ::read(fd, &token, 1) == 1 && token == 1;
            stopWatching();
            if (!changed)
                pauseUpdates();
            else if (armed != revision)
                watch(); // An explicit refresh already advanced; compare the new cut.
            else
                refresh.start(20);
        });
    }
    bool eventFilter(QObject *object, QEvent *event) override
    {
        // Menu dismissal and reparenting the anchor both emit focus changes.
        // Fence a late selection by a newer gesture, not by those callbacks.
        if (busy && (event->type() == QEvent::MouseButtonPress ||
                     event->type() == QEvent::KeyPress || event->type() == QEvent::InputMethod ||
                     event->type() == QEvent::TouchBegin)) {
            auto *widget = qobject_cast<QWidget *>(object);
            if (widget && widget->window() == pages->window())
                ++visit;
        }
        return false;
    }
    Page *active() const { return static_cast<Page *>(pages->currentWidget()); }
    void controls()
    {
        reload->setEnabled(!busy);
        const bool canEdit = ready && !busy && !readOnly && !storageBlocked;
        create->setEnabled(canEdit);
        split->setEnabled(canEdit && active());
        park->setEnabled(canEdit && active());
        parked->setEnabled(canEdit);
    }
    void parkTab(const QString &id, const QString &rev, const QString &duration)
    {
        auto *page = byId.value(id);
        if (busy)
            return;
        if (storageBlocked || !page || page != active() || page->revision != rev || !page->canDrain()) {
            error("Tab changed or input control unavailable. Check each terminal and refresh before parking.");
            return;
        }
        busy = true;
        releasing = page;
        controls();
        notice->setText("Confirming input delivery and releasing this tab’s writers…");
        notice->show();
        page->releaseWriters([this, id, rev, duration](bool confirmed) {
            busy = false;
            if (!confirmed) {
                error("Writer release not confirmed. No park sent. Inspect each terminal before resuming.");
                return;
            }
            run({"park", id, rev, duration});
        });
    }
    void error(QString message)
    {
        busy = false;
        if (releasing) {
            releasing->setEnabled(true);
            releasing = nullptr;
            message += "\nRefresh to check the tab. Use Resume input for released terminals.";
        }
        notice->setText(message);
        notice->show();
        controls();
    }
    void run(const QStringList &args, const QString &select = {}, quint64 intent = 0,
             const QString &recovered = {}, bool automatic = false)
    {
        if (busy)
            return;
        busy = true;
        controls();
        auto *proc = new QProcess(this);
        proc->setWorkingDirectory(QDir::homePath());
        connect(proc, &QProcess::errorOccurred, this, [this, proc](QProcess::ProcessError e) {
            if (e == QProcess::FailedToStart) {
                error("Could not start the adjacent gentrix client: " + proc->errorString());
                proc->deleteLater();
            }
        });
        connect(proc, &QProcess::finished, this, [this, proc, args, select, intent, recovered, automatic,
                issued = visit, style = styleRevision](int code, QProcess::ExitStatus status) {
            proc->deleteLater();
            busy = false;
            const auto out = proc->readAllStandardOutput();
            const auto diagnostic = QString::fromUtf8(proc->readAllStandardError()).trimmed();
            if (code || status != QProcess::NormalExit) {
                error(diagnostic.isEmpty() ? "No confirmed result. Refresh before trying again." : diagnostic);
                return;
            }
            if (args[0] == "park" || args[0] == "recover") {
                run({"tabs"}, select, issued, args[0] == "recover" ? args[1] : QString());
                return;
            }
            if (args[0] == "open" || args[0] == "split") {
                run({"tabs"}, QString::fromUtf8(out.trimmed()), issued);
                return;
            }
            const auto data = QJsonDocument::fromJson(out).object();
            if (!data["layout"].toObject()["tabs"].isArray()) {
                error("Could not read the live tab layout. No job was retried.");
                return;
            }
            const auto layout = data["layout"].toObject();
            const auto peer = layout["instance"].toObject()["keeper"].toString();
            bool ok = false;
            const auto next = layout["revision"].toString().toULongLong(&ok);
            if (!ok || peer.isEmpty() || (ready && (peer != keeper || next < revision))) {
                error("Local keeper changed or layout is stale. Reopen this window to inspect the new desk.");
                return;
            }
            if (automatic && interacting()) {
                controls();
                refresh.start(100);
                return;
            }
            keeper = peer;
            revision = next;
            if (style == styleRevision && data["tabStyle"].isString())
                detailed = data["tabStyle"].toString() == "detailed_maps";
            if (releasing) {
                releasing->setEnabled(true);
                releasing = nullptr;
            }
            refresh.stop();
            present(data, intent == visit ? select : QString(), recovered);
            watch();
        });
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
    }
    void present(const QJsonObject &data, const QString &select, const QString &recovered)
    {
        const bool first = !ready;
        ready = true;
        const auto layout = data["layout"].toObject();
        auto *menu = parked->menu();
        menu->clear();
        QSet<QString> activeIds, parkedIds;
        QHash<QString, QString> bindings;
        for (const auto &v : layout["tasks"].toArray()) {
            const auto binding = v.toObject();
            bindings.insert(binding["run"].toString(), binding["task"].toString());
        }
        for (const auto &v : layout["tabs"].toArray()) {
            const auto tab = v.toObject();
            const auto id = tab["id"].toString();
            const auto hold = tab["hold"].toObject();
            if (!hold.isEmpty()) {
                parkedIds.insert(id);
                const QStringList args{"recover", id, tab["revision"].toString(), hold["operation"].toString()};
                const auto name = "Recover · " + id.left(8) + " · ";
                auto *action = menu->addAction(name + (hold["seconds"].isNull() ? "Unlimited" : "Timed"));
                action->setObjectName(id);
                action->setData(hold["deadlineMs"].toString());
                const auto *prior = byId.value(id, cached.value(id));
                const auto pane = prior ? prior->current : paneId(tab["root"]);
                connect(action, &QAction::triggered, this, [this, args, pane] { run(args, pane); });
                continue;
            }
            if (tab.contains("end"))
                continue;
            activeIds.insert(id);
            const bool claimAll = first || id == recovered;
            auto *page = byId.value(id);
            if (!page) {
                page = cached.take(id);
                if (!page)
                    page = new Page(pages, fence, readOnly, tab, claimAll || paneId(tab["root"]) == select);
                byId.insert(id, page);
                page->bindButton(strip.add(id, page));
            }
            page->updateTree(tab, bindings, detailed, claimAll, select);
            if (id == recovered)
                page->requestWriters();
            if (!select.isEmpty())
                page->select(select);
        }
        for (const auto &id : byId.keys()) {
            if (!activeIds.contains(id)) {
                auto *page = byId.take(id);
                strip.remove(std::exchange(page->button, nullptr), page);
                if (parkedIds.contains(id))
                    cached.insert(id, page);
                else
                    delete page;
            }
        }
        for (const auto &id : cached.keys())
            if (!parkedIds.contains(id))
                delete cached.take(id);
        if (first && active())
            active()->setFocus();
        parked->setVisible(!menu->isEmpty());
        parked->setText(QString("Parked · %1").arg(menu->actions().size()));
        const auto fault = data["storageFault"].toString();
        storageBlocked = !fault.isEmpty();
        notice->setVisible(storageBlocked || byId.isEmpty());
        if (storageBlocked) {
            notice->setText(QString("Private storage blocked (%1) · Live terminals only. Repair storage and restart the node, not the keeper.").arg(fault));
        } else if (data.contains("interrupted")) {
            const auto prior = data["interrupted"].toObject();
            notice->setText(QString("Interrupted · %1 saved tabs · read-only layout, no processes restored. Use gentrix saved to inspect.")
                .arg(prior["layout"].toObject()["tabs"].toArray().size()));
        } else if (byId.isEmpty()) {
            notice->setText(readOnly ? "No visible terminals" : "No open tabs. Open a new host shell or recover a parked tab.");
        }
        controls();
    }
    QStackedWidget *pages;
    InputFence &fence;
    bool readOnly, busy = false, ready = false, storageBlocked = false;
    Strip strip;
    QHash<QString, Page *> byId, cached;
    Page *releasing = nullptr;
    QLabel *notice;
    QPushButton *create, *split, *park, *parked, *reload;
    quint64 visit = 0, styleRevision = 0;
    QString keeper;
    quint64 revision = 0;
    QSocketNotifier *watcher = nullptr;
    QTimer refresh;
    bool detailed = false;
};
} // namespace

void openWorkspace(QStackedWidget *pages, QHBoxLayout *header, InputFence &fence,
                   bool readOnly, Strip strip)
{
    new Workspace(pages, header, fence, readOnly, std::move(strip));
}
