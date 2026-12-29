#include "workspace.h"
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
#include <QSplitter>
#include <QStackedWidget>
#include <QVBoxLayout>
#include <utility>

namespace {

QString paneId(const QJsonValue &target)
{
    return target.toObject()["pane"].toString();
}

// A branch only ever replaces its named leaf. Keep existing terminal widgets,
// grants, selection and private scroll positions while another pane is added.
class Page final : public QWidget {
public:
    Page(QWidget *parent, InputFence &fence, bool readOnly, const QJsonObject &tab)
        : QWidget(parent), id(tab["id"].toString()), fence(fence), readOnly(readOnly)
    {
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        current = paneId(tab["root"]);
        box->addWidget(add(current));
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

    void setDetailed(bool enabled)
    {
        if (detailed != enabled) {
            detailed = enabled;
            updateMap();
        }
    }

    void updateTree(const QJsonObject &tab, const QHash<QString, QString> &bindings, bool detailedMaps)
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
            auto *added = add(child);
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
    QWidget *add(const QString &pane)
    {
        auto *leaf = makePane(this, pane, readOnly, fence);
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
        parked = button("Parked");
        parked->setMenu(new QMenu(parked));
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
        run({readOnly ? "tabs" : "desk"});
    }

private:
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
        parked->setEnabled(canEdit);
    }
    void error(const QString &message)
    {
        busy = false;
        notice->setText(message);
        notice->show();
        controls();
    }
    void run(const QStringList &args, const QString &select = {}, quint64 intent = 0)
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
        connect(proc, &QProcess::finished, this, [this, proc, args, select, intent, issued = visit, style = styleRevision](int code, QProcess::ExitStatus status) {
            proc->deleteLater();
            busy = false;
            const auto out = proc->readAllStandardOutput();
            const auto diagnostic = QString::fromUtf8(proc->readAllStandardError()).trimmed();
            if (code || status != QProcess::NormalExit) {
                error(diagnostic.isEmpty() ? "No confirmed result. Refresh before trying again." : diagnostic);
                return;
            }
            if (args[0] == "open" || args[0] == "split" || args[0] == "recover") {
                run({"tabs"}, args[0] == "recover" ? select : QString::fromUtf8(out.trimmed()), issued);
                return;
            }
            const auto data = QJsonDocument::fromJson(out).object();
            if (!data["layout"].toObject()["tabs"].isArray()) {
                error("Could not read the live tab layout. No job was retried.");
                return;
            }
            if (style == styleRevision && data["tabStyle"].isString())
                detailed = data["tabStyle"].toString() == "detailed_maps";
            present(data, intent == visit ? select : QString());
        });
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
    }
    void present(const QJsonObject &data, const QString &select)
    {
        const bool first = !ready;
        ready = true;
        const auto layout = data["layout"].toObject();
        const auto due = data["needsReview"].toArray();
        auto *menu = parked->menu();
        menu->clear();
        QSet<QString> activeIds;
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
                const QStringList args{"recover", id, tab["revision"].toString(), hold["operation"].toString()};
                auto *action = menu->addAction("Recover · " + id.left(8) + (due.contains(id) ? " · Needs review" : ""));
                connect(action, &QAction::triggered, this, [this, args, pane = paneId(tab["root"])] { run(args, pane); });
                continue;
            }
            if (tab.contains("end"))
                continue;
            activeIds.insert(id);
            auto *page = byId.value(id);
            if (!page) {
                page = new Page(pages, fence, readOnly, tab);
                byId.insert(id, page);
                page->bindButton(strip.add(id, page));
            }
            page->updateTree(tab, bindings, detailed);
            if (!select.isEmpty())
                page->select(select);
        }
        for (const auto &id : byId.keys()) {
            if (!activeIds.contains(id)) {
                auto *page = byId.take(id);
                strip.remove(page->button, page);
            }
        }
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
    QHash<QString, Page *> byId;
    QLabel *notice;
    QPushButton *create, *split, *parked, *reload;
    quint64 visit = 0, styleRevision = 0;
    bool detailed = false;
};
} // namespace

void openWorkspace(QStackedWidget *pages, QHBoxLayout *header, InputFence &fence,
                   bool readOnly, Strip strip)
{
    new Workspace(pages, header, fence, readOnly, std::move(strip));
}
