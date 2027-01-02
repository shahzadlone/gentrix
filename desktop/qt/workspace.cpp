#include "colors.h"
#include "workspace.h"
#include "activity.h"
#include "agent_rail.h"
#include "focus_desk.h"
#include "visible_message.h"
#include "announce.h"
#include "arrange.h"
#include "desk.h"
#include "divider_review.h"
#include "layout_watch.h"
#include "launch_progress.h"
#include "guide.h"
#include "health.h"
#include "keys.h"
#include "local_field.h"
#include "method_scope.h"
#include "palette.h"
#include "pane_float.h"
#include "pane_paths.h"
#include "pane_transfer.h"
#include "pane_tray.h"
#include "lifecycle.h"
#include "list_activation.h"
#include "park.h"
#include "power.h"
#include "pressure.h"
#include "profile.h"
#include "question_delivery.h"
#include "programs.h"
#include "projects.h"
#include "rail_width.h"
#include "rearrange.h"
#include "fetch.h"
#include "cold_layout.h"
#include "completed.h"
#include "recovery.h"
#include "resource_overview.h"
#include "saved_output.h"
#include "search.h"
#include "session_map.h"
#include "shelf.h"
#include "space_drafts.h"
#include "spaces.h"
#include "space_list.h"
#include "space_status.h"
#include "start_folder.h"
#include "folder_creation.h"
#include "tab_button.h"
#include "tab_selection.h"
#include "terminal.h"
#include "temporary.h"
#include "tool_picker.h"
#include "workspace_actions.h"
#include "window_projection.h"
#include "zoom_cue.h"

#include <QAction>
#include <QApplication>
#include <QClipboard>
#include <QComboBox>
#include <QDialog>
#include <QDialogButtonBox>
#include <QDir>
#include <QHBoxLayout>
#include <QDropEvent>
#include <QElapsedTimer>
#include <QMimeData>
#include <QUrl>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QMenu>
#include <QNativeGestureEvent>
#include <QPainter>
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QScopedValueRollback>
#include <QScrollArea>
#include <QSet>
#include <QShortcut>
#include <QSplitter>
#include <QStackedLayout>
#include <QStackedWidget>
#include <QSysInfo>
#include <QTimer>
#include <QToolButton>
#include <QUuid>
#include <QVBoxLayout>
#include <QWheelEvent>
#include <QWindow>
#include <optional>
#include <tuple>
#include <algorithm>
#include <array>
#include <utility>

namespace {

QString paneId(const QJsonValue &target)
{
    return target.toObject()["pane"].toString();
}

class WindowNameDialog final : public QDialog {
public:
    WindowNameDialog(QWidget *parent, const QString &address, const QString &task, const QJsonObject &occupant,
                     const QString &fixed, const QString &live = {}, std::optional<TabMark> mark = {})
        : QDialog(parent), originalMark(mark.value_or(TabMark::None)), initialLive(fixed.isEmpty() ? live : QString())
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        const bool alias = !mark.has_value();
        setWindowTitle(alias ? "Name pane in this window" : "Rename tab");
        auto *box = new QVBoxLayout(this);
        auto *target = new QLabel("Local · " + address);
        target->setTextFormat(Qt::PlainText);
        box->addWidget(target);
        field->setObjectName(alias ? "paneAlias" : "tabName");
        field->setAccessibleName(alias ? "Pane alias in this window" : "Fixed tab name in this window");
        field->setPlaceholderText(alias ? "No alias" : "Use pane alias or live title");
        field->setText(fixed.isEmpty() ? live : fixed);
        field->selectAll();
        box->addWidget(field);
        if (mark) addIconPicker(box);
        if (!task.isEmpty() && !occupant.isEmpty()) addNameChecks(box, task, occupant);
        auto *hint = new QLabel;
        hint->setWordWrap(true);
        hint->setMinimumWidth(360);
        hint->setMinimumHeight(2 * hint->fontMetrics().lineSpacing());
        box->addWidget(hint);
        box->addWidget(buttons);
        if (!fixed.isEmpty()) {
            auto *clear = buttons->addButton(alias ? "Clear pane alias" : "Clear tab name", QDialogButtonBox::ResetRole);
            clear->setObjectName("clearWindowName");
            clear->setAccessibleDescription(alias ? "Save to remove only this alias. Any fixed tab name stays unchanged." :
                "Save to follow the focused pane again. Its alias and the tab icon stay unchanged.");
            clear->setAutoDefault(false);
            clear->installEventFilter(this);
            connect(field, &QLineEdit::textChanged, clear, [clear](const QString &draft) { clear->setEnabled(!draft.isEmpty()); });
            activation.bind(clear, [this] {
                field->clear();
                field->setFocus();
            });
        }
        for (auto *button : {save, cancel}) {
            button->setAutoDefault(false);
            button->installEventFilter(this);
        }
        field->installEventFilter(this);
        const auto check = [this, hint, target, alias] {
            activation.cancel();
            const auto name = this->name();
            const bool valid = validName(name);
            save->setEnabled(valid);
            const QString message = !valid ? "Use up to 50 characters with a visible name and no control or direction marks." :
                alias && name.isEmpty() ? "No pane alias. Save to follow the program title unless the tab has a fixed name." :
                alias ? "Search and Projects can find this pane in this window only. A fixed tab name wins on the strip." :
                name.isEmpty() ? "Follow the focused pane’s alias or program title in this window." :
                                 "Fixed in this window only · Clear to follow the pane alias or live title.";
            if (hint->text() == message) return;
            hint->setText(message);
            field->setAccessibleDescription(target->text() + ". " + message);
            if (isVisible()) announce(field, message);
        };
        connect(field, &QLineEdit::textChanged, this, check);
        if (icons) connect(icons, &QComboBox::currentIndexChanged, this, check);
        if (useName) activation.bind(useName, [this, check] {
            // An explicit choice stays fixed even if it happens to match
            // the reported title while the icon is also being edited.
            initialLive.clear();
            field->setText(ideas->currentData().toString());
            check();
            field->setFocus();
            field->selectAll();
        });
        check();
        activation.bind(save, [this] { accept(); });
        activation.bind(cancel, [this] { reject(); });
    }

    TabMark icon() const { return icons->currentData().value<TabMark>(); }
    QString name() const
    {
        // Changing just the icon must not freeze a title, even if the
        // program changed it while this dialog was open.
        if (icons && icon() != originalMark && field->text() == initialLive) return {};
        return field->text().trimmed();
    }

private:
    void addNameChecks(QVBoxLayout *box, const QString &task, const QJsonObject &occupant)
    {
        auto *checks = new QHBoxLayout;
        auto *programs = new QPushButton("Check programs");
        auto *folder = new QPushButton("Check folder");
        programs->setObjectName("namePrograms");
        programs->setToolTip("Read foreground executable names, not command arguments or environment");
        folder->setObjectName("nameFolder");
        folder->setToolTip("Read private task folders. Suggest only the foreground group leader’s folder name.");
        for (auto *button : {programs, folder}) {
            button->setAutoDefault(false);
            checks->addWidget(button);
        }
        box->addLayout(checks);
        auto *row = new QHBoxLayout;
        ideas = new QComboBox;
        ideas->setObjectName("nameIdeas");
        ideas->setAccessibleName("Name suggestions at last check");
        ideas->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        ideas->setEnabled(false);
        connect(ideas, &QComboBox::currentIndexChanged, &activation, &FormActivation::cancel);
        useName = new QPushButton("Use name");
        useName->setObjectName("useName");
        useName->setAutoDefault(false);
        useName->setEnabled(false);
        row->addWidget(ideas, 1);
        row->addWidget(useName);
        box->addLayout(row);
        auto *status = new QLabel("Optional · Check this pane once. Use name fills the field without saving.");
        status->setObjectName("nameCheckStatus");
        status->setWordWrap(true);
        status->setMinimumHeight(2 * status->fontMetrics().lineSpacing());
        box->addWidget(status);
        const auto sample = [this, programs, folder, status, task, occupant](bool directory) {
            programs->setEnabled(false);
            folder->setEnabled(false);
            ideas->clear();
            ideas->setEnabled(false);
            useName->setEnabled(false);
            status->setText(directory ? "Checking private folders for this pane…" : "Checking this pane’s foreground group…");
            fetch(this, {"jobs", "task:" + task, directory ? "--folders" : "--foreground", "--target",
                         QString::fromUtf8(QJsonDocument(occupant).toJson(QJsonDocument::Compact))},
                  [this, programs, folder, status, task, occupant, directory](const QJsonObject &data) {
                if (!isVisible()) return;
                programs->setEnabled(true);
                folder->setEnabled(true);
                const auto message = directory ? folderName(data, task, occupant) : programNames(data, occupant);
                ideas->setEnabled(ideas->count() > 0);
                useName->setEnabled(ideas->isEnabled());
                status->setText(message);
                ideas->setAccessibleDescription(message);
                announce(status, message);
            });
        };
        activation.bind(programs, [sample] { sample(false); });
        activation.bind(folder, [sample] { sample(true); });
    }

    bool suggest(const QString &value, int pid)
    {
        if (pid <= 0 || value.isEmpty() || value != value.trimmed() || !validName(value)) return false;
        ideas->addItem("PID " + QString::number(pid) + " · " + value, value);
        return true;
    }

    QString folderName(const QJsonObject &data, const QString &task, const QJsonObject &occupant)
    {
        if (data["task"] != task || data["target"] != occupant) return "Could not verify folders for this task.";
        auto job = data["foreground"].toObject();
        if (job["state"] == "exited") return "Original program exited. No current folder suggested.";
        if (job["state"] == "same") job = data["leader"].toObject();
        const auto cwd = job["cwd"].toString();
        if (job["state"] != "observed" || !cwd.startsWith('/')) return "Foreground folder unavailable. No other folder substituted.";
        if (!suggest(cwd.section('/', -1), job["pid"].toInt())) return "No usable folder name. Enter a name manually.";
        return "Foreground group leader’s folder at check. The name won’t follow later changes.";
    }

    QString programNames(const QJsonObject &data, const QJsonObject &occupant)
    {
        const auto job = data["status"].toObject();
        if (job["target"] != occupant) return "Could not verify programs for this task.";
        if (!job["exit"].isNull()) return "Original program exited. No current program suggested.";
        const int group = job["foreground"].toInt();
        if (group <= 0) return "Foreground group unavailable.";
        bool partial = data["incomplete"].toBool(true);
        for (const auto &item : data["processes"].toArray()) {
            const auto process = item.toObject();
            if (process["group"].toInt() != group) continue; // Ancestors aren't foreground suggestions.
            auto value = process["executable"].toString();
            if (value.size() > 4 && value.endsWith(".exe", Qt::CaseInsensitive)) value.chop(4);
            if (!suggest(value, process["pid"].toInt())) partial = true;
        }
        if (!ideas->count()) return "No usable foreground names. Enter a name manually.";
        return partial ? "Incomplete check. Only observed, usable foreground names are listed." :
                         "Foreground executables at check. Interpreters may appear instead of scripts.";
    }

    void addIconPicker(QVBoxLayout *box)
    {
        icons = new QComboBox;
        auto *row = new QHBoxLayout;
        auto *label = new QLabel("Tab &icon");
        label->setBuddy(icons);
        row->addWidget(label);
        icons->setObjectName("tabIcon");
        icons->setAccessibleDescription("Shown beside the split map in this window only.");
        for (const auto shape : {TabMark::None, TabMark::Circle, TabMark::Diamond, TabMark::Square, TabMark::Triangle}) {
            QPixmap image(16, 16);
            image.fill(Qt::transparent);
            QPainter painter(&image);
            drawTabMark(painter, shape, {8, 8}, parentWidget()->palette().buttonText().color());
            painter.end();
            icons->addItem(QIcon(image), tabMarkName(shape), QVariant::fromValue(shape));
        }
        icons->setCurrentIndex(icons->findData(QVariant::fromValue(originalMark)));
        row->addWidget(icons, 1);
        box->addLayout(row);
    }

    static bool validName(QStringView name)
    {
        if (name.isEmpty()) return true;
        if (name.size() > 100 || !name.isValidUtf16()) return false;
        bool base = false;
        int count = 0;
        for (qsizetype i = 0; i < name.size(); ++i) {
            if (++count > 50) return false;
            char32_t c = name.at(i).unicode();
            if (QChar::isHighSurrogate(c)) c = QChar::surrogateToUcs4(c, name.at(++i).unicode());
            switch (QChar::category(c)) {
            case QChar::Other_Control:
            case QChar::Separator_Line:
            case QChar::Separator_Paragraph: return false;
            case QChar::Other_Format:
                if (c != 0x200c && c != 0x200d) return false;
                break;
            case QChar::Separator_Space:
            case QChar::Mark_NonSpacing:
            case QChar::Mark_SpacingCombining:
            case QChar::Mark_Enclosing: break;
            default: base = true;
            }
        }
        return base;
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (activation.filter(object, event, qobject_cast<QPushButton *>(object))) return true;
        return QDialog::eventFilter(object, event);
    }

    const TabMark originalMark;
    QString initialLive;
    QComboBox *ideas = nullptr;
    QPushButton *useName = nullptr;
    QLineEdit *field = new LocalField;
    QComboBox *icons = nullptr;
    QDialogButtonBox *buttons = new QDialogButtonBox(QDialogButtonBox::Save | QDialogButtonBox::Cancel);
    QPushButton *save = buttons->button(QDialogButtonBox::Save), *cancel = buttons->button(QDialogButtonBox::Cancel);
    FormActivation activation{this, save};
};

// Terminal widgets follow occupants. Private divider shares follow logical
// forks, even when both occupants and the physical split axis have changed.
class Page;

// The placement changes; the PTY view, history, selection, keyboard state
// and any existing grants stay with the same widget for its entire life.
struct PaneLink final : QObject {
    explicit PaneLink(const QJsonObject &target) : target(target) {}

    void collectName(WindowNames &names, bool includeReported) const
    {
        const auto title = includeReported ? leaf->focusProxy()->windowTitle() : QString{};
        if (!alias.isEmpty() || !title.isEmpty())
            names.panes.insert(leaf->objectName(), {target, title, alias});
    }

    const QJsonObject target;
    QString alias;
    Page *page = nullptr;
    QWidget *leaf = nullptr;
    QToolButton *grip = nullptr;
    QAction *lift = nullptr, *move = nullptr, *stop = nullptr, *remove = nullptr;
    FloatPlacement floating;
    bool minimized = false, offline = false;
};
using PaneLinks = QHash<QString, PaneLink *>;

// Local geometry can be approved without a request for focus or input.
struct Arrival {
    SplitPlan split;
    QString pane;
};

class Page final : public QWidget {
public:
    Page(QWidget *parent, const QString &windowId, InputFence &fence, bool readOnly, const QJsonObject &tab, bool claimRoot, bool cold,
         PaneLinks &moving, std::function<void(QStringList)> commit, std::function<void(QString, QString)> transfer)
        : QWidget(parent), id(tab["id"].toString()), windowId(windowId), fence(fence), readOnly(readOnly), moving(moving),
          commit(std::move(commit)), transfer(std::move(transfer))
    {
        setObjectName(id);
        canvas = new QWidget(this);
        box = new QVBoxLayout(canvas);
        box->setContentsMargins(0, 0, 0, 0);
        box->setSizeConstraint(QLayout::SetNoConstraint);
        current = paneId(tab["root"]);
        auto *root = add(tab["root"].toObject(), claimRoot, cold);
        box->addWidget(root);
        root->show();
        setFocusProxy(root);
        connect(qApp, &QApplication::focusChanged, this, [this](QWidget *before, QWidget *next) {
            for (auto *frame : std::as_const(floats))
                if (frame == before || frame->isAncestorOf(before))
                    frame->update();
            // Only a successful directional move below arms the return path.
            previousEdge.reset();
            if (rebuilding || !next || !isAncestorOf(next))
                return;
            for (auto it = leaves.cbegin(); it != leaves.cend(); ++it) {
                auto *frame = floats.value(it.value());
                if (frame ? frame == next || frame->isAncestorOf(next) : it.value()->isAncestorOf(next)) {
                    if (frame) {
                        frame->raise();
                        frame->update();
                    }
                    current = it.key();
                    setFocusProxy(it.value());
                    updateMap();
                    if (focused)
                        focused();
                    return;
                }
            }
        });
    }

    ~Page() override
    {
        // Closing a child popup during QWidget teardown can return focus
        // after this class's float and leaf maps have already gone away.
        disconnect(qApp, &QApplication::focusChanged, this, nullptr);
    }

    void bindButton(TabButton *tab)
    {
        button = tab;
        auto *name = new QAction("Rename tab…", button);
        name->setObjectName("renameTab");
        name->setShortcut(QKeySequence(Qt::Key_F2));
        name->setShortcutContext(Qt::WidgetShortcut);
        name->setAutoRepeat(false);
        button->addAction(name);
        connect(name, &QAction::triggered, this, &Page::renameTab);
        aliasPane = new QAction("Name pane in this window…", button);
        aliasPane->setObjectName("namePane");
        button->addAction(aliasPane);
        connect(aliasPane, &QAction::triggered, this, [this] {
            auto *link = links.value(current);
            const auto task = tasks.value(current);
            if (!link || task.isEmpty() || fence.composing || rebuilding || QApplication::activeModalWidget()) return;
            auto *dialog = new WindowNameDialog(button, "task:" + task + "\nPane " + current, task, link->target, link->alias);
            connect(dialog, &QDialog::accepted, link, [this, dialog, link, pane = current, task] {
                if (link->page != this || current != pane || tasks.value(pane) != task || rebuilding) return;
                link->alias = dialog->name();
                updateTitle();
            });
            dialog->open();
        });
        const auto visibility = [this](const QString &name, const QString &text, QKeySequence key, auto run) {
            auto *action = new QAction(text, button);
            action->setObjectName(name);
            action->setShortcut(key);
            action->setShortcutContext(Qt::WidgetShortcut);
            action->setAutoRepeat(false);
            button->addAction(action);
            connect(action, &QAction::triggered, this, run);
            return action;
        };
        if (!readOnly) {
            transferPane = visibility("transferPane", "Move pane to tab…", Qt::Key_T,
                                      [this] { transfer(current, {}); });
            auto *lock = visibility("lockPaneMoves", "Lock pane moves in this window", Qt::Key_L, [this, tab](bool checked) {
                if (tab != button || fence.composing || rebuilding || QApplication::activeModalWidget() || !tab->canEditInPlace()) {
                    tab->moveLock->setChecked(movesLocked);
                    return;
                }
                movesLocked = checked;
                for (auto *link : std::as_const(links))
                    if (link->grip) lockGrip(link->grip, checked);
                updateTitle();
                button->update();
                visibilityChanged();
            });
            tab->moveLock = lock;
            lock->setCheckable(true);
            lock->setChecked(movesLocked);
        }
        floatPane = visibility("toggleFloat", "Float active pane", Qt::Key_F,
                               [this] { toggleFloat(leaves.value(current)); });
        moveFloat = visibility("moveFloat", "Move or resize floating pane", Qt::SHIFT | Qt::Key_F, [this] {
            if (auto *frame = floats.value(leaves.value(current)); frame && !fence.composing) {
                button->click();
                frame->focusHandle();
            }
        });
        minimizeOne = visibility("minimizeActive", "Minimize active pane", Qt::Key_N,
                                 [this] { changeVisibility(leaves.value(current), true); });
        minimizeAll = visibility("minimizeAll", "Minimize all panes", Qt::SHIFT | Qt::Key_N,
                                 [this] { changeVisibility(nullptr, true); });
        restoreAll = visibility("restoreAll", "Restore minimized panes", Qt::Key_U,
                                [this] { changeVisibility(nullptr, false); });
        copy = new QAction("Copy task reference", button);
        copy->setShortcut(QKeySequence::Copy);
        copy->setShortcutContext(Qt::WidgetShortcut);
        button->addAction(copy);
        button->addAction("Copy tab ID", button, &TabButton::copyId);
        zoom = new QAction(button);
        zoom->setShortcut(QKeySequence(Qt::Key_Z));
        zoom->setShortcutContext(Qt::WidgetShortcut);
        zoom->setAutoRepeat(false);
        button->addAction(zoom);
        connect(zoom, &QAction::triggered, this, [this] {
            button->click();
            toggleZoom();
        });
        resizePair = new QAction("Resize beside active pane", button);
        resizePair->setShortcut(QKeySequence(Qt::Key_R));
        resizePair->setShortcutContext(Qt::WidgetShortcut);
        button->addAction(resizePair);
        connect(resizePair, &QAction::triggered, this, [this] {
            button->click();
            for (auto *node = leaves.value(current)->parentWidget(); node != this; node = node->parentWidget())
                if (auto *parent = qobject_cast<QSplitter *>(node); parent && parent->handle(1)->isVisible()) {
                    parent->handle(1)->setFocus();
                    break;
                }
        });
        sharePair = visibility("shareDivider", "Set divider share…", Qt::SHIFT | Qt::Key_R, [this] { reviewSizes(DividerMode::Share); });
        balance = visibility("balanceSplits", "Balance visible splits…", Qt::Key_B, [this] { reviewSizes(DividerMode::Balance); });
        const auto option = [this, tab, &visibility](const QString &name, const QString &label, QKeySequence key,
                                                     bool &enabled, const QString &tip) {
            auto *action = visibility(name, label, key, [this, tab, &enabled](bool checked) {
                if (tab != button || fence.composing || rebuilding || QApplication::activeModalWidget() || !tab->canEditInPlace()) {
                    static_cast<QAction *>(sender())->setChecked(enabled);
                    return;
                }
                enabled = checked;
                updateTitle();
            });
            action->setCheckable(true);
            action->setChecked(enabled);
            action->setToolTip(tip);
        };
        option("autoBalance", "Auto-balance untouched splits in this window", Qt::SHIFT | Qt::Key_B, autoBalance,
               "Adjust untouched rows and columns on the next split or removal in this tab. No change now.");
        option("pointerFocus", "Focus panes on hover in this window", Qt::SHIFT | Qt::Key_H, pointerFocus,
               "Rest the pointer over another terminal in this tab to move keyboard focus. Does not request input control.");
        emphasize = visibility("emphasizePane", "Emphasize active pane…", Qt::Key_E, [this] { reviewSizes(DividerMode::Emphasize); });
        undoSizes = visibility("undoSizes", "Undo divider sizes", Qt::CTRL | Qt::Key_Z, [this] {
            if (fence.composing || rebuilding || undoCut.sizes.isEmpty())
                return;
            if (!isVisible())
                button->click();
            if (!single()) {
                const auto restore = std::exchange(undoCut, {});
                editDividers("pane.undoSizes", restore.fits, [&] {
                    for (const auto &entry : restore.sizes) {
                        entry.split->restoreState(entry.state);
                        if (!entry.manual) manualShares.remove(entry.split->property("fork").toString());
                        if (!entry.docked.isEmpty()) savedSizes[entry.split] = entry.docked;
                    }
                });
                setFocus();
            }
        });
        rearrange = new QAction("Arrange existing panes…", button);
        rearrange->setObjectName("arrangePanes");
        rearrange->setShortcut(QKeySequence(Qt::Key_A));
        rearrange->setShortcutContext(Qt::WidgetShortcut);
        rearrange->setAutoRepeat(false);
        button->addAction(rearrange);
        connect(copy, &QAction::triggered, this, [this] {
            const auto task = tasks.value(current);
            if (!task.isEmpty())
                QApplication::clipboard()->setText("task:" + task);
        });
    }

    void reviewSizes(DividerMode mode, QSplitter *initial = nullptr)
    {
        if (fence.composing || rebuilding || single() || visibleTiles < 2 || QApplication::activeModalWidget())
            return;
        if (!isVisible())
            button->click();
        auto *leaf = leaves.value(current);
        if (single() || (mode == DividerMode::Emphasize && floats.contains(leaf)))
            return;
        DividerFits candidates;
        for (auto *pane : std::as_const(ordered)) {
            if (!floats.contains(pane)) {
                const auto grant = paneDividerGrant(pane);
                if (!grant.isEmpty()) candidates.insert(pane, grant);
            }
        }
        placement = reviewDividers(this, windowId, tree, box->itemAt(0)->widget(), leaf, mode, initial, std::move(candidates),
            [this, mode](const DividerSizes &proposed, const DividerFits &fits) {
                if (rebuilding || single() || fence.composing)
                    return;
                const auto action = mode == DividerMode::Share ? "pane.share" :
                                    mode == DividerMode::Balance ? "pane.equalize" : "pane.emphasize";
                editDividers(action, fits, [&] {
                    undoCut = {{}, fits, {}};
                    for (const auto &entry : proposed) {
                        auto *split = entry.split.data();
                        if (dividerFixed(split) || split->sizes() == entry.sizes) continue;
                        // Undo must restore the preferred weights, not the
                        // temporary pixels at a narrow window's minimum.
                        const auto fork = split->property("fork").toString();
                        undoCut.sizes.append({split, split->saveState(), savedSizes.value(split), manualShares.contains(fork)});
                        manualShares.insert(fork);
                        split->setSizes(entry.sizes);
                        if (!savedSizes.isEmpty()) savedSizes[split] = split->sizes();
                    }
                });
            });
    }

    void editDividers(const QString &action, const DividerFits &reviewed, auto edit)
    {
        // A parent's move can redistribute a nested pair even if no new
        // weights were assigned to it. Record visible pixels in replay order.
        DividerSizes original;
        const auto branches = tree["splits"].toArray();
        for (int i = 0; i < branches.size(); ++i) {
            auto *split = dividers.value(forkId(branches.at(i).toObject(), i));
            if (split->handle(1)->isVisible()) original.append({split, split->sizes()});
        }
        // An undo can restore local weights after a reader leaves Review
        // or acquires a new size grant. Neither expands the reviewed set.
        QHash<QWidget *, QSize> before;
        for (auto it = reviewed.cbegin(); it != reviewed.cend(); ++it)
            before.insert(it.key(), it.key()->size());
        previousEdge.reset();
        edit();
        updateMap();
        QJsonArray changes, candidates;
        for (const auto &entry : std::as_const(original)) {
            const auto after = entry.split->sizes();
            if (entry.sizes == after) continue;
            changes.append(QJsonObject{{"fork", entry.split->property("fork").toString()},
                {"axis", entry.split->orientation() == Qt::Horizontal ? "columns" : "rows"},
                {"before", QJsonArray{entry.sizes[0], entry.sizes[1]}}, {"after", QJsonArray{after[0], after[1]}}});
        }
        // A leaf can change at every level; submit only its final geometry.
        // An eligible fit is not proof of a resize or a program redraw.
        for (auto *pane : std::as_const(ordered)) {
            const auto prior = before.constFind(pane);
            if (prior == before.cend() || pane->size() == prior.value() || reviewed.value(pane) != paneDividerGrant(pane)) continue;
            candidates.append(pane->objectName());
            commitPaneDivider(pane);
        }
        undoCut.receipt = {{"action", action}, {"tabRevision", revision}, {"changes", changes}, {"fitCandidates", candidates}};
    }

    void renameTab()
    {
        if (fence.composing || rebuilding || !button)
            return;
        const auto *link = links.value(current);
        auto *dialog = new WindowNameDialog(button, "Tab " + id + "\nPane " + current, tasks.value(current),
                                             link ? link->target : QJsonObject{}, fixedName, reportedName(), mark);
        connect(dialog, &QDialog::accepted, this, [this, dialog] {
            mark = dialog->icon();
            fixedName = dialog->name();
            updateTitle();
        });
        dialog->open();
    }

    QString visitName(const Ticket &ticket) const
    {
        const auto *link = links.value(ticket.pane());
        if (!link || link->target != ticket.target) return {};
        return link->alias.isEmpty() ? fixedName : link->alias;
    }

    void collectNames(WindowNames &names, bool includeReported) const
    {
        if (!fixedName.isEmpty())
            names.tabs.insert(id, fixedName);
        for (const auto *link : links) link->collectName(names, includeReported);
    }

    QJsonValue placementSnapshot(const QJsonObject &target) const
    {
        auto *leaf = leaves.value(target["pane"].toString());
        if (!leaf || rebuilding) return QJsonValue::Null;
        const bool floating = floats.contains(leaf);
        auto controls = localPaneControls(leaf, target);
        // A live size channel can outlast the visible pair. Floating and
        // single-pane views receive no committed divider geometry.
        if ((floating || single() || visibleTiles < 2) && controls["dividerFit"] == "ready") {
            auto paused = controls.toObject();
            paused["dividerFit"] = "paused";
            controls = paused;
        }
        QJsonObject local{{"floating", floating}, {"minimized", tray && tray->contains(leaf)},
                          {"visible", leaf->isVisible()}, {"controls", controls}};
        if (leaf->isVisible()) {
            const auto point = leaf->mapTo(window(), QPoint());
            local["rect"] = QJsonObject{{"x", point.x()}, {"y", point.y()}, {"width", leaf->width()}, {"height", leaf->height()}};
        }
        return local;
    }

    QJsonValue dividerWeights(const QString &fork) const
    {
        auto *split = dividers.value(fork);
        // Hidden widgets can still be at Qt's provisional minimum. Never
        // present those values as the reader's chosen split proportions.
        if (!split || (!split->isVisible() && !savedSizes.contains(split))) return QJsonValue::Null;
        const auto sizes = logicalSizes(split);
        if (sizes.size() != 2 || sizes[0] <= 0 || sizes[1] <= 0) return QJsonValue::Null;
        return QJsonObject{{"anchor", sizes[0]}, {"incoming", sizes[1]}};
    }

    DockedProportions recoveryDividers() const
    {
        const auto branches = tree["splits"].toArray();
        if (!isVisible() || rebuilding || dividers.isEmpty() || QApplication::mouseButtons()) return {{}, branches};
        QJsonArray pairs;
        for (int i = 0; i < branches.size(); ++i) {
            const auto fork = forkId(branches[i].toObject(), i);
            const auto sizes = dividerWeights(fork).toObject();
            if (sizes.isEmpty()) return {{}, branches};
            const double incoming = sizes["incoming"].toDouble();
            const auto share = qBound(1, qRound(10000 * incoming / (incoming + sizes["anchor"].toDouble())), 9999);
            pairs.append(QJsonObject{{"fork", fork}, {"incoming", share}});
        }
        return {{{"tab", id}, {"revision", revision}, {"pairs", pairs}}, branches};
    }

    bool fixedDivider(const QString &fork) const
    {
        const auto *split = dividers.value(fork);
        return split && dividerFixed(split);
    }

    QJsonValue visibleDivider(const QString &fork) const
    {
        return ::visibleDivider(dividers.value(fork));
    }

    QJsonObject tabProjection() const
    {
        QJsonObject view{{"zoomed", explicitZoom}, {"compact", compact}, {"selectedPane", current}};
        if (movesLocked) view["paneMovesLocked"] = true;
        if (autoBalance) view["autoBalance"] = true;
        if (pointerFocus) view["pointerFocus"] = true;
        if (!undoCut.receipt.isEmpty()) view["lastDividerEdit"] = undoCut.receipt;
        return view;
    }

    QStringList members() const { return leaves.keys(); }
    // Both pages belong to the open tabs of the current space. A pinned
    // source may send a pane only if the tab will still have another one.
    bool canSendTo(const Page *receiver) const
    {
        return this != receiver && !movesLocked && !receiver->movesLocked && projectId == receiver->projectId &&
               button && (leaves.size() > 1 || !button->pinned);
    }
    void interrupt(const Ticket &ticket, const QJsonObject &program)
    {
        if (auto *leaf = leaves.value(ticket.pane()))
            interruptPane(leaf, ticket, program);
    }
    void enableArrangement(bool enabled, bool otherTabs)
    {
        const bool allowed = enabled && !collapsed();
        rearrange->setEnabled(allowed && !movesLocked && !dividers.isEmpty());
        const bool movable = allowed && !movesLocked && (!dividers.isEmpty() || (otherTabs && !button->pinned));
        if (transferPane)
            transferPane->setEnabled(movable);
        for (auto *link : std::as_const(links)) {
            if (link->grip) {
                link->grip->setEnabled(movable);
                link->move->setEnabled(movable);
                link->stop->setEnabled(allowed);
                link->remove->setEnabled(allowed && leaves.size() > 1);
            }
        }
    }

    void releasePane(const QString &pane, QWidget *waiting)
    {
        if (!departed) cancelDividerDrag(this);
        rebuilding = departed = true;
        forgetPane(pane);
        auto *link = links.take(pane);
        auto *leaf = leaves.take(pane);
        if (focusProxy() == leaf)
            setFocusProxy(nullptr);
        if (current == pane)
            explicitZoom = false;
        if (link->grip)
            placeGrip(link->grip, nullptr);
        link->page = nullptr;
        link->minimized = tray && tray->contains(leaf);
        if (link->minimized)
            tray->remove(leaf);
        if (auto *frame = floats.take(leaf)) {
            link->floating = frame->placement();
            frame->dock();
        }
        // Keep the old fork geometry intact until all outgoing leaves have
        // moved, even when the destination occurs first in the next cut.
        auto *vacated = new QWidget(this);
        if (auto *parent = qobject_cast<QSplitter *>(leaf->parentWidget()))
            parent->replaceWidget(parent->indexOf(leaf), vacated);
        else
            delete box->replaceWidget(leaf, vacated);
        leaf->setParent(waiting);
        leaf->hide();
        tasks.remove(pane);
        moving.insert(pane, link);
    }

    void review(const QString &initial, const QString &peer = {})
    {
        placement = reviewArrangement(this, tree, current, initial, peer, [this](const QJsonObject &tab, const QString &pane,
                                                                         const QSet<QString> &group) {
            return diagram(window()->palette(), tab, true, this, pane, {}, QSize(216, 128), 50, group);
        }, [this](const QJsonObject &after) { return arrangementFit(after); }, commit);
    }

    bool zoomed() const { return explicitZoom; }
    bool single() const { return isolated; }
    bool collapsed() const { return tray && tray->count() == leaves.size(); }

    SpaceStatus::View viewStatus() const
    {
        if (ordered.isEmpty()) return {QStringLiteral("All minimized")};
        auto *leaf = leaves.value(current);
        return {zoomed() ? QStringLiteral("Zoomed") : compact ? QStringLiteral("Compact") :
                floats.contains(leaf) ? QStringLiteral("Floating") : QStringLiteral("Tiled"),
                int(ordered.indexOf(leaf)) + 1, int(ordered.size())};
    }

    void setZoom(bool enabled)
    {
        if (enabled == explicitZoom || (enabled && !canZoom()))
            return;
        if (cue) cue->settle();
        explicitZoom = enabled;
        if (compact)
            positionFloats(leaves.value(current));
        else
            project(explicitZoom);
        updateMap();
    }

    // History and internal projections set the view directly. Only an
    // explicit gesture on a visible pane gets a transition.
    void toggleZoom()
    {
        auto *leaf = leaves.value(current);
        auto *surface = floats.contains(leaf) ? static_cast<QWidget *>(floats.value(leaf)) : leaf;
        if (compact || !surface || !surface->isVisible() || !isActiveWindow() || fence.composing)
            return setZoom(!zoomed());
        auto *scene = window()->findChild<DeskScene *>("deskScene");
        if (scene->effectiveMotion() == "Still") return setZoom(!zoomed());
        const auto bounds = [this, surface] {
            return QRect(surface->mapTo(canvas, QPoint()), surface->size()).intersected(canvas->rect());
        };
        const auto before = bounds();
        setZoom(!zoomed());
        const auto after = bounds();
        if (before == after || before.isEmpty() || after.isEmpty()) return;
        if (!cue) cue = new ZoomCue(canvas, scene);
        cue->reflect({before, after, scene->effectiveMotion() == "Subtle"});
    }

    void rememberSizes()
    {
        cancelDividerDrag(this);
        if (!savedSizes.isEmpty())
            return;
        fullSize = canvas->size();
        for (auto *split : std::as_const(dividers))
            savedSizes.insert(split, split->sizes());
    }

    PaneVisit reading(const Ticket &ticket) const
    {
        auto *leaf = leaves.value(ticket.pane());
        return leaf ? paneVisit(leaf, ticket.target) : PaneVisit{};
    }

    void restorePosition(const Ticket &ticket, const PaneVisit &position)
    {
        if (auto *leaf = leaves.value(ticket.pane()))
            restorePaneVisit(leaf, ticket.target, position);
    }

    bool partial() const { return !floats.isEmpty() || (tray && tray->count()); }
    bool canZoom() const { return ordered.size() > 1 || (!collapsed() && floats.contains(leaves.value(current))); }

    QWidget *seat(QWidget *pane) const
    {
        auto *frame = floats.value(pane);
        return frame ? frame->slot() : pane;
    }

    void positionFloats(QWidget *only)
    {
        for (auto it = floats.cbegin(); it != floats.cend(); ++it) {
            const bool show = only ? it.key() == only : !tray || !tray->contains(it.key());
            it.value()->project(show, only != nullptr, explicitZoom);
        }
    }

    void toggleFloat(QWidget *leaf)
    {
        if (!button || rebuilding || fence.composing || !isEnabled() || (tray && tray->contains(leaf)))
            return;
        if (!isVisible())
            button->click();
        if (placement)
            placement->reject();
        previousEdge.reset();
        rebuilding = true;
        rememberSizes();
        if (auto *existing = floats.take(leaf))
            existing->dock();
        else
            lift(leaf);
        current = leaf->objectName();
        finishProjection();
    }

    PaneFloat *lift(QWidget *leaf)
    {
        auto *frame = new PaneFloat(canvas, leaf, int(floats.size()), [this, leaf] { toggleFloat(leaf); }, [this, leaf] {
            if (!fence.composing) {
                leaf->setFocus();
                toggleZoom();
            }
        });
        floats.insert(leaf, frame);
        return frame;
    }

    bool showBranch(QWidget *node, bool editing)
    {
        bool show;
        if (auto *split = qobject_cast<QSplitter *>(node)) {
            const bool first = showBranch(split->widget(0), editing);
            const bool second = showBranch(split->widget(1), editing);
            show = first || second;
        } else {
            show = editing || (!node->property("dockFor").isValid() && (!tray || !tray->contains(node)));
        }
        node->setVisible(show);
        return show;
    }

    void project(bool enabled, bool rebuild = false, bool editing = false)
    {
        if (enabled == isolated && !rebuild)
            return;
        isolated = enabled;
        if (enabled) {
            rememberSizes();
            isolate(leaves.value(current));
            return;
        }
        showBranch(box->itemAt(0)->widget(), editing);
        if (!editing)
            positionFloats(nullptr);
        box->activate();
        // Restore parents before descendants. Hidden siblings must not get
        // zero shares written back to the full tree, even across a resize.
        for (auto *split : findChildren<QSplitter *>()) {
            split->refresh();
            if (!split->widget(0)->isHidden() && !split->widget(1)->isHidden() && savedSizes.contains(split))
                split->setSizes(savedSizes.value(split));
        }
        if (editing || (!partial() && !compact))
            savedSizes.clear();
    }

    // Track committed visits, not intermediate focus events while a stack
    // or split tree is being rebuilt. A hidden pane isn't a fallback slot.
    void rememberPane()
    {
        if (!collapsed() && current != visitedPane)
            previousPane = std::exchange(visitedPane, current);
    }

    QWidget *paneStep(const QString &command) const
    {
        if (rebuilding || ordered.size() < 2) return nullptr;
        if (command == "pane.last")
            return current == visitedPane ? leaves.value(previousPane) : nullptr;
        const auto count = ordered.size();
        const auto at = ordered.indexOf(leaves.value(current));
        return ordered[(at + (command == "pane.previous" ? -1 : 1) + count) % count];
    }

    bool focusStep(const QString &command, const QString &expected)
    {
        auto *destination = paneStep(command);
        if (!destination || destination->objectName() != expected) return false;
        previousEdge.reset();
        focusLeaf(destination);
        return true;
    }

    bool arrange(const QString &command)
    {
        const auto prior = std::exchange(previousEdge, std::nullopt);
        if (ordered.size() < 2)
            return false;
        const auto direction = command.section('.', 1);
        const bool horizontal = direction == "left" || direction == "right";
        const bool reverse = direction == "left" || direction == "up";
        auto *origin = leaves.value(current);
        if (command.startsWith("resize.")) {
            if (single())
                return false;
            for (auto *node = origin->parentWidget(); node != this; node = node->parentWidget()) {
                auto *branch = qobject_cast<QSplitter *>(node);
                if (!branch || !branch->handle(1)->isVisible()) continue;
                if (command == "resize.mode") return true;
                if (branch->orientation() != (horizontal ? Qt::Horizontal : Qt::Vertical)) continue;
                moveDivider(branch, reverse ? -5 : 5);
                return true;
            }
            return false;
        }
        const bool swapping = command.startsWith("swap.");
        if (swapping) {
            if (!rearrange->isEnabled() || single() || floats.contains(origin)) return false;
        } else if (!command.startsWith("pane.")) {
            return false;
        }
        const bool stackedArrow = compact && (horizontal || direction == "up" || direction == "down");
        if (direction == "last" || direction == "next" || direction == "previous" || stackedArrow) {
            auto *destination = paneStep(stackedArrow ? (reverse ? QStringLiteral("pane.previous") : QStringLiteral("pane.next")) : command);
            if (!destination) return false;
            focusLeaf(destination);
            return true;
        }
        if (!horizontal && direction != "up" && direction != "down")
            return false;
        // Restore the logical rectangles synchronously before choosing a
        // neighbor, then reapply zoom before the next paint.
        const bool restore = zoomed();
        project(false);
        const auto bounds = [this, horizontal](QWidget *leaf) {
            const auto p = leaf->mapTo(this, QPoint());
            return horizontal ? QRect(p, leaf->size()) : QRect(p.y(), p.x(), leaf->height(), leaf->width());
        };
        const auto from = bounds(origin);
        QWidget *winner = nullptr;
        std::tuple<int, bool, int, int> best;
        for (auto *other : std::as_const(leaves)) {
            if (other == origin || !other->isVisibleTo(this) || other->size().isEmpty() || (swapping && floats.contains(other)))
                continue;
            const auto to = bounds(other);
            const int distance = reverse ? from.left() - to.right() : to.left() - from.right();
            if (distance <= 0 || from.top() > to.bottom() || to.top() > from.bottom())
                continue;
            // Across a T junction the small pane we just left may not be
            // centered. Prefer it only across the same, still adjacent edge.
            const bool returning = prior && prior->source == other && prior->horizontal == horizontal &&
                                   prior->from == to && prior->to == from;
            const auto rank = std::tuple(distance, !returning, qAbs(from.center().y() - to.center().y()), to.top());
            if (!winner || rank < best) {
                best = rank;
                winner = other;
            }
        }
        if (swapping) {
            // Keep the highlight, writer and draft on the source until the
            // exact pair has been reviewed. No wrap or hidden fallback.
            if (!winner) return false;
            review("swap", winner->objectName());
            return true;
        }
        if (winner) {
            winner->setFocus();
            if (leaves.value(current) == winner)
                previousEdge = Edge{origin, horizontal, from, bounds(winner)};
        }
        if (restore)
            project(true);
        updateMap();
        return winner != nullptr;
    }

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

    void reconnectViews()
    {
        for (auto *leaf : std::as_const(leaves))
            reconnectPane(leaf);
    }

    void requestWriters()
    {
        for (auto *leaf : std::as_const(leaves))
            resumePane(leaf);
    }

    void setDetailed(bool enabled, bool recolor)
    {
        if (recolor || detailed != enabled) {
            detailed = enabled;
            updateMap();
        }
    }

    // Replay from the leaves: three adjacent columns take 1:2, then
    // 1:1. A stack of rows occupies one column, not one per row.
    using Shares = QHash<QString, std::pair<int, int>>;
    static Shares runShares(const QJsonArray &branches, const QString &anchor = {}, const QString &side = {})
    {
        QHash<QString, QSize> spans;
        Shares result;
        const auto horizontal = [](const QString &side) { return side == "left" || side == "right"; };
        if (!side.isEmpty()) spans.insert(anchor, horizontal(side) ? QSize(2, 1) : QSize(1, 2));
        for (int i = branches.size() - 1; i >= 0; --i) {
            const auto branch = branches.at(i).toObject();
            const auto from = branch["anchor"].toString();
            const auto a = spans.value(from, QSize(1, 1));
            const auto b = spans.value(paneId(branch["target"]), QSize(1, 1));
            const bool columns = horizontal(branch["side"].toString());
            const int first = columns ? a.width() : a.height();
            const int second = columns ? b.width() : b.height();
            result.insert(forkId(branch, i), {first, second});
            spans.insert(from, columns ? QSize(first + second, 1) : QSize(1, first + second));
        }
        return result;
    }

    Shares balanceChanges(const QJsonArray &before, const QJsonArray &after,
                          const QString &anchor = {}, const QString &side = {}) const
    {
        auto shares = runShares(after, anchor, side);
        const auto prior = runShares(before);
        for (auto it = shares.begin(); it != shares.end();) {
            if (manualShares.contains(it.key()) || fixedDivider(it.key()) || prior.value(it.key(), {1, 1}) == it.value())
                it = shares.erase(it);
            else ++it;
        }
        return shares;
    }

    void applyWeights(QSplitter *split, QList<int> weights, bool retain)
    {
        if (split->property("targetFirst").toBool()) weights.swapItemsAt(0, 1);
        // QSplitter clamps each preferred weight to the child's minimum
        // before distributing space. Scale both together to preserve ratios.
        int scale = 1;
        for (int i : {0, 1}) {
            const auto minimum = split->widget(i)->minimumSizeHint();
            const int span = split->orientation() == Qt::Horizontal ? minimum.width() : minimum.height();
            scale = qMax(scale, (span + weights[i] - 1) / weights[i]);
        }
        for (auto &weight : weights) weight *= scale;
        split->setSizes(weights);
        if (retain) savedSizes.insert(split, weights);
    }

    void updateTree(const QJsonObject &tab, const QHash<QString, QJsonObject> &bindings, bool detailedMaps,
                    bool claimAll, const QString &claimPane, const Arrival &arrival, bool cold, const QJsonArray &remembered)
    {
        const auto &plan = arrival.split;
        detailed = detailedMaps;
        if (cue && tab["revision"] != revision) cue->settle();
        if (tab["revision"] != revision) {
            // Roll back before reading weights, even when Qt will reuse
            // the splitter and the physical boundary hasn't changed.
            cancelDividerDrag(this);
            for (auto *link : std::as_const(links))
                if (link->grip) placeGrip(link->grip, &gripHost);
        }
        const auto old = tree["splits"].toArray();
        const auto branches = tab["splits"].toArray();
        const auto root = tab["root"].toObject();
        bool rewrite = departed || (!tree.isEmpty() && tree["root"] != tab["root"]) || old.size() > branches.size();
        for (int i = 0; !rewrite && i < old.size(); ++i) {
            if (old.at(i) == branches.at(i))
                continue;
            // The first transfer materializes the original ordinal fork
            // IDs. That alone does not replace a divider or its occupants.
            auto original = old.at(i).toObject();
            if (!original.contains("fork"))
                original["fork"] = forkId(original, i);
            rewrite = original != branches.at(i).toObject();
        }
        const bool changed = tree.isEmpty() || rewrite || old.size() != branches.size();
        if (changed) {
            undoCut = {};
            if (placement && placement->isVisible())
                placement->reject();
        }
        // A local placement belongs only to the exact incoming branch. A
        // delayed or superseded response renders the keeper's ordinary tree.
        const auto placed = [&plan, &arrival](const QJsonObject &branch) {
            return !plan.anchor.isEmpty() && branch["anchor"] == plan.anchor && branch["side"] == plan.side &&
                   paneId(branch["target"]) == arrival.pane;
        };
        const bool window = plan.floating && !rewrite && old.size() + 1 == branches.size() && placed(branches.last().toObject());
        // A split can arrive while a modal is closing or another window
        // owns input. Reparenting clears Qt's per-window focus chain even
        // then. Preserve this desk's control, not the application focus.
        QPointer<QWidget> prior = changed ? this->window()->focusWidget() : nullptr;
        if (prior && !isAncestorOf(prior)) prior.clear();
        if (prior) fence.keys->reparenting(prior);
        if (changed && (single() || partial() || !savedSizes.isEmpty())) {
            // Expand offscreen at the last full size before editing branches.
            rebuilding = true;
            canvas->resize(canvas->size().expandedTo(fullSize));
            project(false, true, true);
            // A committed split beside a floating target returns that target
            // to the tiles. Canceled previews and pure rewrites leave it up.
            for (int i = old.size(); !window && i < branches.size(); ++i) {
                const auto branch = branches.at(i).toObject();
                auto *leaf = leaves.value(branch["anchor"].toString());
                if (auto *frame = floats.take(leaf)) {
                    frame->dock();
                    leaf->show();
                }
            }
            if (leaves.contains(claimPane))
                explicitZoom = false;
        }

        projectId = bindings.value(root["run"].toString())["project"].toString();
        const auto ensure = [&](const QJsonObject &target) {
            const auto id = paneId(target);
            tasks.insert(id, bindings.value(target["run"].toString())["task"].toString());
            auto *leaf = leaves.value(id);
            auto *tile = leaf ? seat(leaf) : add(target, claimAll || id == claimPane, cold);
            // The removal control changes the tile minimum. Include it
            // before scaling a pair's preferred weights, not after: Qt
            // clamps each weight independently when restoring a drag.
            if (auto *remove = links.value(id)->remove)
                remove->setVisible(!branches.isEmpty());
            return tile;
        };
        auto *first = ensure(root);
        QHash<QString, QList<int>> shares;
        QSet<QString> fixed;
        rebuilding = rewrite || old.size() != branches.size();
        if (rebuilding)
            previousEdge.reset();
        if (rewrite) {
            for (auto it = dividers.cbegin(); it != dividers.cend(); ++it) {
                shares.insert(it.key(), logicalSizes(it.value()));
                if (dividerFixed(it.value())) fixed.insert(it.key());
            }
            auto *previous = box->itemAt(0)->widget();
            box->removeWidget(previous);
            for (auto *leaf : std::as_const(leaves))
                seat(leaf)->setParent(this);
            if (previous->parentWidget() == canvas)
                delete previous;
            dividers.clear();
            departed = false;
            box->insertWidget(0, first);
            first->show();
        }
        tree = tab;
        revision = tab["revision"].toString();
        for (int i = rewrite ? 0 : old.size(); i < branches.size(); ++i) {
            const auto branch = branches.at(i).toObject();
            const auto fork = forkId(branch, i);
            const auto side = branch["side"].toString();
            auto *leaf = seat(leaves.value(branch["anchor"].toString()));
            const bool horizontal = side == "left" || side == "right";
            auto *split = makeDivider(horizontal ? Qt::Horizontal : Qt::Vertical, this,
                [this](QSplitter *changed) {
                    if (rebuilding || single() || fence.composing)
                        return;
                    undoCut = {};
                    undoSizes->setEnabled(false);
                    manualShares.insert(changed->property("fork").toString());
                    if (!savedSizes.isEmpty())
                        savedSizes[changed] = changed->sizes();
                    for (auto *pane : std::as_const(leaves))
                        if (changed->isAncestorOf(pane) && pane->isVisibleTo(this))
                            commitPaneDivider(pane);
                }, [this](QSplitter *split) { reviewSizes(DividerMode::Share, split); }, [this] {
                    undoCut = {};
                    undoSizes->setEnabled(false);
                });
            if (auto *parent = qobject_cast<QSplitter *>(leaf->parentWidget()))
                parent->replaceWidget(parent->indexOf(leaf), split);
            else
                delete box->replaceWidget(leaf, split);
            split->addWidget(leaf);
            auto *added = ensure(branch["target"].toObject());
            split->insertWidget(targetFirst(side) ? 0 : 1, added);
            split->setProperty("targetFirst", targetFirst(side));
            split->setProperty("fork", fork);
            if (fixed.contains(fork)) setDividerFixed(split, true);
            dividers.insert(fork, split);
            connect(split, &QSplitter::splitterMoved, this, [this] { updateMap(); });
            added->show();
            leaf->show();
            split->show();
            auto weights = shares.take(fork);
            if (!remembered.isEmpty()) {
                const auto incoming = remembered.at(i).toObject()["incoming"].toInt();
                weights = {10000 - incoming, incoming};
                manualShares.insert(fork);
            }
            if (weights.isEmpty()) {
                if (auto it = displacedFork(fork); it != displaced.cend()) {
                    weights = it->second;
                    displaced.erase(it);
                }
            }
            if (!rewrite && placed(branch)) {
                weights = {100 - plan.percent, plan.percent};
                if (plan.shareEdited) manualShares.insert(fork);
                // Leave zoom before fit() can snapshot a just-inserted
                // splitter at its temporary, minimum-constrained geometry.
                explicitZoom = false;
                // Split explicitly seats the incoming pane here. A normal tab
                // transfer and every other window retain their private state.
                auto *link = links.value(arrival.pane);
                link->floating = {};
                link->minimized = false;
            } else if (weights.isEmpty() || !weights[0] || !weights[1])
                weights = {1, 1};
            applyWeights(split, std::move(weights), (rewrite && explicitZoom) || !remembered.isEmpty());
        }
        if (autoBalance && old.size() != branches.size() && remembered.isEmpty()) {
            // A projection edit only: no divider-fit request or PTY resize.
            const auto changes = balanceChanges(old, branches);
            for (auto it = changes.cbegin(); it != changes.cend(); ++it)
                applyWeights(dividers.value(it.key()), {it->first, it->second}, rewrite && explicitZoom);
        }
        // Place retires a fork, but a shared undo or redo can bring it back.
        // Consume returning forks first, so a full history never evicts one
        // that this very update needs. Never retain a splitter or a pane.
        for (auto it = shares.begin(); it != shares.end(); ++it) {
            if (displaced.size() == 16) {
                manualShares.remove(displaced.first().first);
                displaced.removeFirst();
            }
            displaced.append({it.key(), std::move(it.value())});
        }
        if (changed) {
            // A departure can leave only minimized panes. Keep a valid ticket
            // even when the tray, rather than a visible leaf, has focus.
            if (!leaves.contains(current))
                current = paneId(root);
            for (auto *link : std::as_const(links)) {
                if (std::exchange(link->minimized, false))
                    ensureTray()->add(link->leaf);
                if (link->floating.free.isValid()) {
                    rememberSizes();
                    lift(link->leaf)->restorePlacement(std::exchange(link->floating, {}));
                }
            }
            if (window) {
                // Measure the full tree before hiding the new seat. Otherwise
                // docking a first split can restore the divider at minimum size.
                box->activate();
                rememberSizes();
                lift(leaves.value(arrival.pane));
            }
            measureVisible();
            if (!canZoom())
                explicitZoom = false;
            canvas->resize(size().expandedTo(required).expandedTo(compact ? fullSize : QSize()));
            box->activate();
            if (partial()) {
                box->itemAt(0)->widget()->lower();
                rememberSizes();
            }
            // Replay the supplied weights after the whole tree exists. In
            // compact mode keep them until the first full-width projection.
            if (!remembered.isEmpty()) fullSize = canvas->size();
            fit(partial() || !remembered.isEmpty());
        }
        if (rebuilding && prior && prior->isVisibleTo(this))
            prior->setFocus();
        if (prior) fence.keys->reparenting(nullptr);
        rebuilding = false;
        updateMap();
    }

    void select(const QString &pane, bool preferTray = false)
    {
        if (auto *leaf = leaves.value(pane)) {
            // The last active pane identifies a minimized tab; it was not
            // necessarily visible. Don't hide newer splits or undo a restore.
            if (preferTray && tray && tray->contains(leaf)) {
                button->click();
                tray->setFocus();
                return;
            }
            if (pane != current)
                setZoom(false);
            button->click();
            if (tray && tray->contains(leaf))
                changeVisibility(leaf, false);
            else
                focusLeaf(leaf);
        }
    }

    static QSize mapSize(bool detailed) { return detailed ? QSize(64, 36) : QSize(36, 24); }

    // Replay the committed branch order, borrowing proportions from this
    // window when available. Off-space previews require no new PTY views.
    QIcon preview(const QString &side, int percent, bool floating) const
    {
        const auto colors = window()->palette();
        const auto dock = diagram(colors, tree, true, this, current, side, {}, percent);
        if (!floating)
            return dock;
        auto image = dock.pixmap(192, 104);
        QPainter painter(&image);
        const QRect frame(34, 14, 100, 64);
        painter.fillRect(frame, colors.window());
        painter.setPen(QPen(colors.windowText().color(), 2));
        painter.drawRect(frame);
        painter.drawLine(frame.topLeft() + QPoint(0, 12), frame.topRight() + QPoint(0, 12));
        const auto center = frame.center() + QPoint(0, 6);
        painter.drawLine(center - QPoint(8, 0), center + QPoint(8, 0));
        painter.drawLine(center - QPoint(0, 8), center + QPoint(0, 8));
        painter.end();
        return QIcon(image);
    }

    QString bestSplit() const
    {
        // Compare capacity in terminals rather than raw pixels. Use the
        // logical dock cell even when the focused pane is zoomed or floating.
        const auto cell = regions(tree, this, canvas->rect(), current, {}).value(current);
        const auto minimum = leaves.value(current)->minimumSizeHint().expandedTo(tileMinimum);
        return cell.width() / minimum.width() >= cell.height() / minimum.height() ? "right" : "below";
    }

    QList<QRectF> silhouette() const
    {
        return regions(tree, this, QRectF(0, 0, 1, 1), current, {}).values();
    }

    QList<std::pair<QString, QList<int>>>::const_iterator displacedFork(const QString &fork) const
    {
        return std::find_if(displaced.cbegin(), displaced.cend(),
                            [&fork](const auto &entry) { return entry.first == fork; });
    }

    static QHash<QString, QRectF> regions(const QJsonObject &tab, const Page *page, const QRectF &bounds,
                                         const QString &active, const QString &proposed, int percent = 50)
    {
        QHash<QString, QRectF> cells;
        cells.insert(paneId(tab["root"]), bounds);
        const auto divide = [&cells](const QString &anchor, const QString &id, const QString &side, double fraction) {
            const auto axis = side == "left" || side == "right" ? Qt::Horizontal : Qt::Vertical;
            auto [a, b] = splitCells(cells.value(anchor), axis, fraction);
            if (targetFirst(side)) std::swap(a, b);
            cells.insert(anchor, a);
            cells.insert(id, b);
        };
        const auto remembered = tab["savedDividers"].toArray();
        const auto branches = tab["splits"].toArray();
        const auto changes = page && page->autoBalance && !proposed.isEmpty()
            ? page->balanceChanges(branches, branches, active, proposed) : Shares{};
        for (int i = 0; i < branches.size(); ++i) {
            const auto branch = branches.at(i).toObject();
            const auto side = branch["side"].toString();
            double fraction = 0.5;
            if (page) {
                const auto fork = forkId(branch, i);
                QList<int> sizes;
                if (auto it = changes.constFind(fork); it != changes.cend())
                    sizes = {it->first, it->second};
                else if (auto *split = page->dividers.value(fork))
                    sizes = page->logicalSizes(split);
                else if (auto it = page->displacedFork(fork); it != page->displaced.cend())
                    sizes = it->second;
                if (sizes.size() == 2 && sizes.at(0) + sizes.at(1))
                    fraction = double(sizes.at(targetFirst(side) ? 1 : 0)) / (sizes.at(0) + sizes.at(1));
            } else if (!remembered.isEmpty()) {
                const double incoming = remembered.at(i).toObject()["incoming"].toInt() / 10000.0;
                fraction = targetFirst(side) ? incoming : 1.0 - incoming;
            }
            divide(branch["anchor"].toString(), paneId(branch["target"]), side, fraction);
        }
        // Only a drawing cell: no pane identity, reservation or PTY yet.
        if (!proposed.isEmpty())
            divide(active, {}, proposed, (targetFirst(proposed) ? percent : 100 - percent) / 100.0);
        return cells;
    }

    static QIcon diagram(const QPalette &colors, const QJsonObject &tab, bool detailed, const Page *page,
                         const QString &highlight = {}, const QString &proposed = {}, QSize size = {}, int percent = 50,
                         const QSet<QString> &group = {})
    {
        QPixmap map(size.isValid() ? size : !proposed.isEmpty() ? QSize(192, 104) :
                    highlight.isEmpty() ? mapSize(detailed) : QSize(144, 88));
        map.fill(Qt::transparent);
        QPainter painter(&map);
        auto active = !highlight.isEmpty() ? highlight : page ? page->current : paneId(tab["root"]);
        const auto cells = regions(tab, page, map.rect(), active, proposed, percent);
        // A cached page adopts a transfer only on re-entry. Mirror updateTree's
        // promotion here, but never substitute a sibling for an explicit target.
        if (page && highlight.isEmpty() && !cells.contains(active)) {
            active = paneId(tab["root"]);
            if (page->tray && page->tray->contains(page->leaves.value(active))) {
                QStringList order{active};
                for (const auto &value : tab["splits"].toArray()) {
                    const auto branch = value.toObject();
                    const auto index = order.indexOf(branch["anchor"].toString());
                    order.insert(index + !targetFirst(branch["side"].toString()), paneId(branch["target"]));
                }
                for (const auto &id : std::as_const(order)) {
                    if (page->tray->contains(page->leaves.value(id))) continue;
                    active = id;
                    break;
                }
            }
        }
        QRectF outline;
        painter.setPen(QPen(colors.base().color(), 1.5));
        for (auto it = cells.cbegin(); it != cells.cend(); ++it) {
            const auto rect = it.value();
            if (!group.isEmpty() && group.contains(it.key())) outline |= rect;
            if (rect.width() <= 2 || rect.height() <= 2)
                continue;
            const bool fresh = it.key().isEmpty();
            if (page && page->tray && highlight.isEmpty() && !fresh && page->tray->contains(page->leaves.value(it.key()))) {
                painter.save();
                painter.setPen(QPen(colors.light().color(), 1));
                painter.drawRect(rect.adjusted(1, 1, -1, -1));
                painter.drawLine(rect.bottomLeft() + QPointF(2, -3), rect.bottomRight() + QPointF(-2, -3));
                painter.restore();
                continue;
            }
            const bool selected = proposed.isEmpty() ? it.key() == active : fresh;
            painter.fillRect(rect.adjusted(1, 1, -1, -1), selected ? colors.link() : colors.shadow());
            if (fresh) {
                const auto center = rect.center();
                const auto r = qMin(8.0, qMin(rect.width(), rect.height()) / 3);
                painter.drawLine(center - QPointF(r, 0), center + QPointF(r, 0));
                painter.drawLine(center - QPointF(0, r), center + QPointF(0, r));
            } else if (page && page->floats.contains(page->leaves.value(it.key())) && rect.width() >= 9 && rect.height() >= 8) {
                painter.drawRect(rect.adjusted(3, 2, -2, -3));
            } else if (detailed && rect.width() >= 15 && rect.height() >= 12) {
                const auto center = rect.center();
                painter.drawLine(center + QPointF(-5, -3), center + QPointF(-2, 0));
                painter.drawLine(center + QPointF(-2, 0), center + QPointF(-5, 3));
                painter.drawLine(center + QPointF(0, 3), center + QPointF(5, 3));
            }
        }
        // A deep or highly uneven split can be smaller than the gutter.
        // Mark the selected cell last, without distorting the layout or
        // letting a neighboring fill cover the marker in hash order.
        if (proposed.isEmpty()) {
            const auto cell = cells.constFind(active);
            const bool preview = !highlight.isEmpty();
            const int limit = preview ? 6 : 4;
            if (cell != cells.cend() && (cell->width() < limit || cell->height() < limit) &&
                (preview || !page || !page->tray || !page->tray->contains(page->leaves.value(active)))) {
                const int radius = preview ? 5 : 2;
                painter.setPen(QPen(colors.base().color(), 1));
                painter.setBrush(colors.link());
                painter.drawEllipse(cell->center(), radius, radius);
                painter.setBrush(Qt::NoBrush);
            }
        }
        if (outline.width() > 4 && outline.height() > 4) {
            painter.setPen(QPen(colors.linkVisited().color(), 2));
            painter.drawRect(outline.adjusted(1, 1, -1, -1));
        }
        painter.end();
        return QIcon(map);
    }

    QString id, revision, current, projectId;
    bool movesLocked = false; // Survives tab button recreation on space changes and recovery.
    bool autoBalance = false;
    bool pointerFocus = false;

    QWidget *hoverTarget(QPoint point) const
    {
        if (!pointerFocus || rebuilding || single() || ordered.size() < 2 || !isActiveWindow()) return nullptr;
        auto *hit = window()->childAt(point);
        auto *screen = hit ? qobject_cast<QPlainTextEdit *>(hit->parentWidget()) : nullptr;
        if (!screen || screen->viewport() != hit || screen->hasFocus() || !screen->isEnabled()) return nullptr;
        auto *pane = screen->parentWidget();
        if (!pane || leaves.value(pane->objectName()) != pane || pane->focusProxy() != screen) return nullptr;
        auto *origin = leaves.value(current);
        return origin && canLeavePaneOnHover(origin) ? screen : nullptr;
    }
    std::function<void(const QIcon &)> mapChanged;
    std::function<void()> focused;
    std::function<void()> visibilityChanged;
    std::function<void(const QJsonObject &, QWidget *, PaneReview)> reviewRequested;
    QAction *stopAction() const { return links.value(current)->stop; }
    TabButton *button = nullptr;
    QPointer<QAction> rearrange, parkReview, selectTabs, parkOthers, transferPane;
    QPointer<QDialog> placement;
    struct PaneCommand {
        const char *id;
        QAction *action;
        const char *detail;
    };

    // Menu, settings shortcuts and Search use the same enabled state and
    // handlers. In particular, a read-only page has no transfer action.
    auto paneCommands() const
    {
        return std::array{
            PaneCommand{"pane.alias", aliasPane, "Name just this pane for Search and Projects. The shared task address and purpose stay unchanged."},
            PaneCommand{"pane.float", floatPane, "Toggle this pane between floating and tiled in this window."},
            PaneCommand{"pane.moveFloat", moveFloat, "Move with arrows, resize with Shift+arrows or press S to snap. Enter returns to the pane."},
            PaneCommand{"pane.zoom", zoom, "Zoom the active pane or restore its layout. On supported trackpads, spread or pinch over the focused terminal."},
            PaneCommand{"pane.minimize", minimizeOne, "Hide this pane in this window without stopping its job."},
            PaneCommand{"pane.minimizeAll", minimizeAll, "Hide all panes of this tab in this window. Jobs keep running."},
            PaneCommand{"pane.restoreAll", restoreAll, "Show the minimized panes of this tab in their previous positions."},
            PaneCommand{"pane.equalize", balance, "Review centering visible dividers in this window."},
            PaneCommand{"pane.emphasize", emphasize, "Preview enlarging this tile without hiding its neighbors."},
            PaneCommand{"pane.share", sharePair, "Preview a percentage from the left or top of a visible divider in this window."},
            PaneCommand{"pane.undoSizes", undoSizes, "Restore the sizes before the last divider review in this window."},
            PaneCommand{"pane.rotate", rearrange, movesLocked ? "Pane moves locked in this window. F6 then L to unlock." :
                        "Preview a change to this tab’s shared layout before applying it."},
            PaneCommand{"pane.close", leaves.size() > 1 ? links.value(current)->remove : nullptr,
                        "Review irreversibly removing this finished split in every window. Never signals a job."},
            PaneCommand{"pane.transfer", transferPane, movesLocked ? "Pane moves locked in this window. F6 then L to unlock." :
                        "Review moving the same job to another tab in this space for all windows."}
        };
    }

    QSize minimumSizeHint() const override { return {360, 200}; }

protected:
    void resizeEvent(QResizeEvent *) override
    {
        if (!rebuilding)
            fit();
    }

    void changeEvent(QEvent *event) override
    {
        QWidget::changeEvent(event);
        if (event->type() == QEvent::LayoutDirectionChange)
            for (auto *leaf : std::as_const(leaves))
                leaf->setLayoutDirection(layoutDirection());
    }

private:
    PaneTray *ensureTray()
    {
        if (!tray) {
            tray = new PaneTray(this, [this](QWidget *pane) { changeVisibility(pane, false); });
            tray->moved = [this] { fit(); };
        }
        return tray;
    }

    void forgetPane(const QString &pane)
    {
        if (pane == visitedPane) visitedPane.clear();
        if (visitedPane.isEmpty() || pane == previousPane) previousPane.clear();
    }

    void changeVisibility(QWidget *leaf, bool minimize)
    {
        if (!button || rebuilding || fence.composing || !isEnabled())
            return;
        ensureTray();
        if (leaf && tray->contains(leaf) == minimize)
            return;
        if (!isVisible())
            button->click();
        if (placement)
            placement->reject();
        previousEdge.reset();
        rebuilding = true;
        rememberSizes();
        if (minimize) {
            if (leaf == leaves.value(current) && ordered.size() > 1)
                current = ordered[(ordered.indexOf(leaf) + 1) % ordered.size()]->objectName();
            if (leaf) {
                forgetPane(leaf->objectName());
                tray->add(leaf);
            } else {
                visitedPane.clear();
                previousPane.clear();
                for (auto *pane : std::as_const(ordered))
                    tray->add(pane);
            }
        } else if (leaf) {
            tray->remove(leaf);
            current = leaf->objectName();
        } else {
            for (auto *pane : std::as_const(leaves))
                tray->remove(pane);
        }
        finishProjection();
    }

    void finishProjection()
    {
        undoCut = {};
        measureVisible();
        explicitZoom = false;
        fit(true);
        rebuilding = false;
        setFocus();
        updateMap();
        visibilityChanged();
    }

    void measureVisible()
    {
        ordered.clear();
        visibleTiles = 0;
        required = withFloats(measure(box->itemAt(0)->widget()));
        for (auto *link : std::as_const(links)) {
            const bool lifted = floats.contains(link->leaf);
            link->lift->setText(lifted ? "Dock this pane" : "Float this pane");
        }
        if (ordered.isEmpty()) {
            if (!empty) {
                empty = new QLabel("All panes minimized in this window. Minimizing doesn’t stop jobs.\nChoose a pane or press F6 then U to restore all.", canvas);
                empty->setWordWrap(true);
                empty->setAlignment(Qt::AlignCenter);
                empty->setObjectName("allMinimized");
                box->addWidget(empty);
            }
            empty->show();
            setFocusProxy(tray);
        } else {
            if (empty)
                empty->hide();
            if (!ordered.contains(leaves.value(current)))
                current = ordered.first()->objectName();
            setFocusProxy(leaves.value(current));
        }
    }

    static constexpr QSize tileMinimum{340, 156};

    QSize withFloats(QSize minimum) const
    {
        if (visibleTiles < ordered.size() && ordered.size() > 1)
            return minimum.expandedTo(QSize(680, 350));
        return minimum;
    }

    static QSize pairMinimum(QSize a, QSize b, bool horizontal)
    {
        if (a.isEmpty()) return b;
        if (b.isEmpty()) return a;
        if (horizontal)
            return {a.width() + b.width() + dividerWidth, qMax(a.height(), b.height())};
        return {qMax(a.width(), b.width()), a.height() + b.height() + dividerWidth};
    }

    bool stacks(QSize minimum, int reserved) const
    {
        return ordered.size() > 1 && (width() < minimum.width() || height() - reserved < minimum.height());
    }

    QString arrangementFit(const QJsonObject &after) const
    {
        // An arrangement changes neither membership nor this window's tray,
        // floating frames or zoom. Fold the verified replay backwards without
        // moving a widget or assuming the new shape fits the old dock cell.
        const QString prefix = explicitZoom ? "Zoom stays on · Restore: " : "Here: ";
        if (ordered.size() == 1) return prefix + "other panes stay minimized";
        QHash<QString, QSize> sizes;
        sizes.reserve(leaves.size());
        for (auto it = leaves.cbegin(); it != leaves.cend(); ++it) {
            auto *leaf = it.value();
            const bool out = floats.contains(leaf) || (tray && tray->contains(leaf));
            sizes.insert(it.key(), out ? QSize() : leaf->minimumSizeHint().expandedTo(tileMinimum));
        }
        const auto branches = after["splits"].toArray();
        for (int i = branches.size() - 1; i >= 0; --i) {
            const auto branch = branches.at(i).toObject();
            const auto anchor = branch["anchor"].toString(), side = branch["side"].toString();
            const auto other = sizes.take(paneId(branch["target"]));
            sizes[anchor] = pairMinimum(sizes.value(anchor), other, side == "left" || side == "right");
        }
        const auto minimum = withFloats(sizes.value(paneId(after["root"])));
        const int reserved = tray ? tray->stripHeight() : 0;
        const auto mode = stacks(minimum, reserved) ? "one pane at a time" : "layout fits";
        return prefix + QString("%1 · minimum %2 × %3 px").arg(mode).arg(minimum.width()).arg(minimum.height() + reserved);
    }

    QSize measure(QWidget *node)
    {
        auto *split = qobject_cast<QSplitter *>(node);
        if (!split) {
            const auto dock = node->property("dockFor");
            auto *leaf = dock.isValid() ? leaves.value(dock.toString()) : node;
            if (tray && tray->contains(leaf))
                return {};
            ordered.append(leaf);
            if (dock.isValid())
                return {};
            ++visibleTiles;
            return node->minimumSizeHint().expandedTo(tileMinimum);
        }
        const auto a = measure(split->widget(0)), b = measure(split->widget(1));
        return pairMinimum(a, b, split->orientation() == Qt::Horizontal);
    }

    void isolate(QWidget *child)
    {
        positionFloats(child);
        if (floats.contains(child)) {
            box->itemAt(0)->widget()->hide();
            return;
        }
        while (auto *parent = qobject_cast<QSplitter *>(child->parentWidget())) {
            parent->widget(1 - parent->indexOf(child))->hide();
            // The child hide posts a layout request. Retire the seam now,
            // before a narrow view can paint or route another pointer press.
            parent->refresh();
            child = parent;
        }
    }

    void focusLeaf(QWidget *leaf)
    {
        if (single()) {
            if (auto *frame = floats.value(leaf))
                frame->project(true, true, explicitZoom);
            else
                for (auto *node = leaf; node != canvas; node = node->parentWidget())
                    node->show();
        }
        leaf->setFocus();
        if (single())
            isolate(leaf);
    }

    void fit(bool reflow = false)
    {
        const int reserved = tray ? tray->stripHeight() : 0;
        const bool next = stacks(required, reserved);
        const bool transition = next != compact;
        compact = next;
        if (transition && isVisible()) fence.keys->orderChanged(KeyTable::OrderChange::Panes);
        if (transition && placement)
            placement->reject();
        if (compact && !single() && !reflow)
            project(true);
        if (compact && !pager) {
            pager = new QWidget(this);
            pager->setObjectName("panePager");
            auto *row = new QHBoxLayout(pager);
            row->setContentsMargins(0, 0, 0, 4);
            position = new QLabel;
            row->addWidget(position, 1);
            for (const auto &step : {QString("previous"), QString("next")}) {
                auto *button = new QToolButton;
                button->setObjectName("pane." + step);
                button->setText(step == "next" ? "Next pane" : "Previous pane");
                button->setFocusPolicy(Qt::TabFocus);
                deskStyle(button, "QToolButton { border: 1px solid palette(mid); border-radius: 4px; padding: 5px; }"
                                      "QToolButton:focus, QToolButton:hover { border-color: palette(link); }");
                row->addWidget(button);
                connect(button, &QToolButton::clicked, this, [this, step] {
                    if (!fence.composing)
                        arrange("pane." + step);
                });
            }
        }
        int top = 0;
        if (pager) {
            pager->setVisible(compact);
            if (compact) {
                top = pager->sizeHint().height();
                pager->setGeometry(0, 0, width(), top);
            }
        }
        if (tray)
            tray->position(top);
        canvas->setGeometry(0, top + (tray && tray->above() ? reserved : 0), width(), qMax(1, height() - top - reserved));
        if (reflow)
            project(false, true);
        const bool isolate = compact || explicitZoom;
        if (single() == isolate)
            positionFloats(isolate ? leaves.value(current) : nullptr);
        else
            project(isolate);
        if (transition)
            updateMap();
    }

    QList<int> logicalSizes(QSplitter *split) const
    {
        auto sizes = savedSizes.contains(split) ? savedSizes.value(split) : split->sizes();
        if (sizes.size() == 2 && split->property("targetFirst").toBool())
            sizes.swapItemsAt(0, 1);
        return sizes;
    }

    QWidget *add(const QJsonObject &target, bool claim, bool cold)
    {
        const auto pane = paneId(target);
        auto *link = moving.take(pane);
        if (!link) {
            link = new PaneLink(target);
            const bool defer = cold && (readOnly || !claim);
            const auto access = defer ? (readOnly ? Access::ColdObserve : Access::ColdRequest)
                                : readOnly ? Access::BoundObserve : claim ? Access::BoundWrite : Access::BoundRequest;
            const auto address = QJsonDocument(target).toJson(QJsonDocument::Compact);
            link->grip = readOnly ? nullptr : makeGrip(pane);
            if (link->grip) {
                link->remove = new QAction("Remove finished pane…", link);
                link->remove->setIconText("×");
                link->remove->setVisible(false);
                link->remove->setAutoRepeat(false);
            }
            auto *hide = new QAction("Minimize pane in this window", link);
            hide->setObjectName("minimizePane");
            auto *leaf = makePane(this, pane, access, fence, [link] {
                if (!link->page || !link->page->zoomed())
                    return false;
                link->page->toggleZoom();
                return true;
            }, link->grip, address, hide, link->remove);
            leaf->setObjectName(pane);
            link->setParent(leaf);
            link->leaf = leaf;
            watchPaneFailure(leaf, [link](bool failed) {
                link->offline = failed;
                if (auto *page = link->page; page && page->button && !page->rebuilding)
                    page->updateTitle();
            });
            connect(hide, &QAction::triggered, link, [link] { link->page->changeVisibility(link->leaf, true); });
            link->lift = new QAction(leaf->focusProxy());
            link->lift->setObjectName("floatFromPane");
            connect(link->lift, &QAction::triggered, link, [link] { link->page->toggleFloat(link->leaf); });
            if (link->grip) {
                link->stop = new QAction("Review Stop job…", leaf->focusProxy());
                link->stop->setObjectName("stopFromPane");
                const auto review = [link](PaneReview effect) {
                    auto *page = link->page;
                    if (page && link->leaf->isVisible() && !page->fence.composing && !page->rebuilding)
                        page->reviewRequested(page->tree, link->leaf, effect);
                };
                connect(link->stop, &QAction::triggered, link, [review] { review(PaneReview::Stop); });
                connect(link->remove, &QAction::triggered, link, [review] { review(PaneReview::Remove); });
                link->move = new QAction("Move pane to tab…", leaf->focusProxy());
                link->move->setObjectName("moveFromPane");
                connect(link->move, &QAction::triggered, link, [link, pane] { link->page->transfer(pane, {}); });
                connect(link->grip, &QToolButton::clicked, link, [link] {
                    auto *page = link->page;
                    if (!page || page->fence.composing)
                        return;
                    link->leaf->setFocus();
                    if (page->rearrange && page->rearrange->isEnabled())
                        page->review("place");
                    else if (link->move->isEnabled())
                        link->move->trigger();
                });
            }
            connect(leaf->focusProxy(), &QWidget::windowTitleChanged, link, [link, pane] {
                auto *page = link->page;
                if (page && page->button && pane == page->current && page->fixedName.isEmpty() && link->alias.isEmpty() && !page->titlePending) {
                    page->titlePending = true;
                    QTimer::singleShot(120, page, [page] {
                        page->titlePending = false;
                        if (page->button && !page->rebuilding)
                            page->updateTitle();
                    });
                }
            });
        }
        link->page = this;
        // Controls follow the desk, not the physical split coordinate system.
        link->leaf->setLayoutDirection(layoutDirection());
        if (link->grip) {
            placeGrip(link->grip, &gripHost);
            lockGrip(link->grip, movesLocked);
        }
        links.insert(pane, link);
        leaves.insert(pane, link->leaf);
        return link->leaf;
    }

    void updateMap()
    {
        if (!button)
            return;
        button->setIcon(diagram(button->window()->palette(), tree, detailed, this));
        button->setIconSize(mapSize(detailed));
        if (mapChanged)
            mapChanged(button->icon());
        updateTitle();
    }

    QString reportedName() const
    {
        auto *leaf = leaves.value(current);
        return leaf ? leaf->focusProxy()->windowTitle() : QString();
    }

    void updateTitle()
    {
        const auto *link = links.value(current);
        const auto alias = link ? link->alias : QString{};
        const bool live = fixedName.isEmpty() && alias.isEmpty();
        const auto name = live ? reportedName() : fixedName.isEmpty() ? alias : fixedName;
        QString state;
        if (detailed)
            state += leaves.size() == 1 ? QString(" · 1 pane") : QString(" · %1 panes").arg(leaves.size());
        if (floats.contains(leaves.value(current)))
            state += " · Floating";
        if (zoomed())
            state += " · Zoomed";
        if (movesLocked) state += " · Moves locked";
        if (tray && tray->count())
            state += QString(" · %1 minimized").arg(tray->count());
        QStringList offline;
        for (const auto *leaf : std::as_const(ordered)) {
            const auto *entry = links.value(leaf->objectName());
            if (entry && entry->offline) offline.append(leaf->objectName());
        }
        if (!offline.isEmpty()) state += QString(" · %1 offline").arg(offline.size());
        button->setTitle(name, live, state, mark, !offline.isEmpty(), zoomed());
        if (compact && position)
            position->setText(QString("Pane %1 of %2").arg(ordered.indexOf(leaves.value(current)) + 1).arg(ordered.size()));
        const auto task = tasks.value(current);
        copy->setEnabled(!task.isEmpty());
        aliasPane->setEnabled(!task.isEmpty());
        minimizeOne->setEnabled(!collapsed());
        minimizeAll->setEnabled(!collapsed());
        restoreAll->setEnabled(tray && tray->count());
        zoom->setEnabled(canZoom());
        zoom->setText(zoomed() ? "Restore split layout" : "Zoom active pane");
        const bool floating = floats.contains(leaves.value(current));
        floatPane->setEnabled(!collapsed());
        floatPane->setText(floating ? "Dock active pane" : "Float active pane");
        moveFloat->setEnabled(!collapsed() && floating && !single());
        resizePair->setEnabled(visibleTiles > 1 && !single() && !floating);
        balance->setEnabled(visibleTiles > 1 && !single());
        sharePair->setEnabled(balance->isEnabled());
        emphasize->setEnabled(balance->isEnabled() && !floating);
        undoSizes->setEnabled(!undoCut.sizes.isEmpty() && !single());
        auto tip = "Local · Tab " + id + "\nPane " + current + "\nF2 on tab to rename · J to preview panes" +
                         "\nN minimizes one pane · Shift+N minimizes all · U restores all" +
                         (movesLocked ? QString("\nPane moves locked in this window · L to unlock") :
                          !readOnly ? QString("\nT moves a pane to another tab · L locks pane moves here") : QString()) +
                         "\nF floats or docks · Shift+F moves a float" +
                         (task.isEmpty() ? QString() : "\ntask:" + task + "\nCtrl+C on tab to copy") +
                         (dividers.isEmpty() ? (floating ? QString("\nZ toggles zoom") : QString()) : zoomed() ? "\nZ on tab to restore" :
                          movesLocked ? "\nZ zooms · R resizes · B balances · E emphasizes · Ctrl+Z undoes sizes" :
                          "\nZ zooms · R resizes · A arranges · B balances · E emphasizes · Ctrl+Z undoes sizes");
        auto description = QString("%1 terminals · %2 minimized").arg(leaves.size()).arg(tray ? tray->count() : 0);
        if (movesLocked) description += " · Pane moves locked in this window · L to unlock";
        if (pointerFocus) {
            tip += "\nFocus panes on hover · Shift+H to turn off";
            description += " · Pointer focus on · Shift+H to turn off";
        }
        if (autoBalance) {
            tip += "\nAuto-balance untouched splits · Shift+B to turn off";
            description += " · Auto-balance on · Shift+B to turn off";
        }
        if (!collapsed())
            description += " · active pane " + current;
        if (!name.isEmpty())
            description += live ? " · Reported title" : fixedName.isEmpty() ? " · Pane alias" : " · Fixed name";
        if (!alias.isEmpty() && !fixedName.isEmpty()) description += " · Pane alias: " + alias;
        if (!offline.isEmpty()) {
            const auto warning = "Offline views · " + offline.join(", ") + " · Refresh to check the original terminals";
            tip += "\n" + warning;
            description += " · " + warning;
        }
        button->describe(tip, description);
    }

    const QString windowId;
    InputFence &fence;
    bool readOnly;
    PaneLinks &moving;
    PaneLinks links;
    std::function<void(QStringList)> commit;
    std::function<void(QString, QString)> transfer;
    bool departed = false;
    struct Edge {
        QWidget *source; // Owned by this page; rebuilding invalidates the edge.
        bool horizontal;
        QRect from, to;
    };
    std::optional<Edge> previousEdge;
    QString visitedPane, previousPane;
    QHash<QString, QWidget *> leaves;
    GripHost gripHost{this, revision, leaves, [this](const QString &source, const QString &target, const QString &side) {
        QStringList args{"arrange", id, revision};
        if (side.isEmpty()) args << "swap" << source << target;
        else args << "place" << source << side << target;
        commit(std::move(args));
    }, [this](QString source, QString tab) { transfer(std::move(source), std::move(tab)); }};
    QHash<QString, QSplitter *> dividers;
    QList<std::pair<QString, QList<int>>> displaced;
    QSet<QString> manualShares;
    QHash<QSplitter *, QList<int>> savedSizes;
    struct PriorDivider {
        QSplitter *split;
        QByteArray state;
        QList<int> docked;
        bool manual;
    };
    struct {
        QList<PriorDivider> sizes;
        DividerFits fits;
        QJsonObject receipt;
    } undoCut;
    QWidget *canvas, *pager = nullptr;
    ZoomCue *cue = nullptr;
    QVBoxLayout *box;
    QLabel *position = nullptr;
    QList<QWidget *> ordered;
    QSize required, fullSize;
    bool compact = false, explicitZoom = false, isolated = false;
    QHash<QWidget *, PaneFloat *> floats;
    int visibleTiles = 0;
    QAction *floatPane = nullptr, *moveFloat = nullptr;
    QAction *balance = nullptr, *emphasize = nullptr, *sharePair = nullptr, *undoSizes = nullptr;
    PaneTray *tray = nullptr;
    QLabel *empty = nullptr;
    QAction *minimizeOne = nullptr, *minimizeAll = nullptr, *restoreAll = nullptr;
    QString fixedName;
    TabMark mark = TabMark::None;
    bool titlePending = false;
    QJsonObject tree;
    QHash<QString, QString> tasks;
    QAction *copy = nullptr, *aliasPane = nullptr, *zoom = nullptr, *resizePair = nullptr;
    qsizetype outstanding = 0;
    bool failed = false;
    bool rebuilding = false;
    bool detailed = false;
};

// Layout commands use the installed sibling CLI asynchronously. The terminal
// stream stays on the native Rust bridge; no polling or shell interpolation.
struct Visit {
    Ticket ticket;
    SearchFilter filter;
    // Direct pane focus can enter the recent list without a departure
    // snapshot. In that case leave the live tab's zoom alone.
    std::optional<bool> zoomed;
    PaneVisit reading;
    bool tray = false;
    std::optional<ProjectReading> projects;
    std::optional<ActivityReading> programs;
    std::optional<InboxReading> inbox;
    std::optional<MapReading> map;
    std::optional<ShelfReading> shelf;
    AgentRail::Reading agents;
    FocusDesk::Reading focus;
};

enum class Direction { Jump, Back, Forward, Recent, Cycle, Pane, Recover };
struct Travel {
    Visit from, to;
    Direction direction;
    QString step;
};

struct LocalLaunch {
    QJsonObject result;
    SplitPlan split;
    bool independent = false;
    bool program = false;
    QString backgroundSpace;

    // A historical opened receipt survives later edits. Only the original
    // live seat may take input or retire this window's reminder.
    bool seated(const QJsonObject &layout, const Ticket &anchor, const QString &space) const
    {
        const auto target = result["target"].toObject();
        if (target["instance"] != layout["instance"]) return false;
        const auto tabs = layout["tabs"].toArray();
        if (independent && (tabs.size() != 1 || !layout["spaces"].toArray().isEmpty() || space != layout["space"]))
            return false;
        for (const auto &entry : tabs) {
            const auto tab = entry.toObject();
            if (tab.contains("end") || tab["hold"].isObject() || tab["space"].toString(layout["space"].toString()) != space)
                continue;
            const auto branches = tab["splits"].toArray();
            if (split.anchor.isEmpty()) {
                if (tab["root"] == target && tab["revision"] == "1" && branches.isEmpty()) return true;
            } else if (tab["id"] == anchor.tab && !branches.isEmpty() &&
                       tab["revision"] == QString::number(anchor.revision.toULongLong() + 1)) {
                const auto branch = branches.last().toObject();
                return branch["target"] == target && branch["anchor"] == split.anchor && branch["side"] == split.side &&
                       tabTarget(tab, QLatin1StringView("pane"), split.anchor) == anchor.target;
            }
        }
        return false;
    }
};

// Walk shared tab order, root then splits, independently of local pins,
// labels and the last pane focused in each tab. Keep only the neighbors
// and the requested first positions. The current pane still counts.
struct TaskOrder {
    QString previous, next;
    std::array<QString, 9> positions;

    const QString &destination(const QString &id, int position) const
    {
        if (position) return positions[position - 1];
        return id == "task.next" ? next : previous;
    }
};

TaskOrder taskOrder(const QJsonObject &layout, const QString &pane, int positions)
{
    if (pane.isEmpty()) return {};
    TaskOrder result;
    QString first, last;
    int count = 0;
    bool found = false;
    const auto visit = [&](const QString &id) {
        if (count < positions) result.positions[count++] = id;
        if (first.isEmpty()) first = id;
        if (id == pane) {
            found = true;
            result.previous = last;
        } else if (last == pane) {
            result.next = id;
        }
        last = id;
    };
    for (const auto &entry : layout["tabs"].toArray()) {
        const auto tab = entry.toObject();
        if (tab.contains("end") || tab["hold"].isObject()) continue;
        visit(paneId(tab["root"]));
        for (const auto &branch : tab["splits"].toArray())
            visit(paneId(branch.toObject()["target"]));
        if (count == positions && !result.previous.isEmpty() && !result.next.isEmpty()) return result;
    }
    if (!found) return {};
    if (first == last) return result;
    if (first == pane) result.previous = last;
    if (last == pane) result.next = first;
    return result;
}

// A child of the canvas, not a page: an empty stack must keep its null
// currentWidget(), including while parked terminals remain cached.
class SpaceLauncher final : public QScrollArea {
public:
    explicit SpaceLauncher(QStackedWidget *pages) : QScrollArea(pages), activation(pages->window())
    {
        setObjectName("spaceLauncher");
        setAccessibleName("Space launcher");
        setFocusPolicy(Qt::NoFocus);
        setFrameShape(QFrame::NoFrame);
        setWidgetResizable(true);
        // The scroll content must be free to fill the viewport. A maximum
        // on it instead of the panel makes Qt reserve both bars on wide desks.
        auto *canvas = new QWidget;
        auto *row = new QHBoxLayout(canvas);
        row->setContentsMargins(0, 0, 0, 0);
        panel->setMaximumWidth(panelWidth);
        row->addWidget(panel);
        box->setContentsMargins(inset, inset, inset, inset);
        box->setSpacing(8);
        box->addStretch();
        box->addWidget(fold, 0, Qt::AlignCenter);
        title->setObjectName("launcherTitle");
        hint->setObjectName("launcherHint");
        for (auto *label : {title, hint}) {
            label->setTextFormat(Qt::PlainText);
            label->setAlignment(Qt::AlignCenter);
            box->addWidget(label);
        }
        title->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
        hint->setWordWrap(true);
        box->addSpacing(8);
        box->addWidget(shell);
        box->addWidget(repair);
        box->addLayout(start);
        start->addWidget(folder, 1);
        start->addWidget(projects, 1);
        box->addWidget(scratch);
        box->addLayout(find);
        find->addWidget(search, 1);
        find->addWidget(parked, 1);
        box->addStretch();
        setWidget(canvas);
        canvas->setAutoFillBackground(false);
        viewport()->setAutoFillBackground(false);
        deskStyle(this, R"(
            QLabel#launcherTitle { font-size: 22px; font-weight: 600; }
            QLabel#launcherHint { color: palette(light); }
            QPushButton#launcherShell:enabled { background: palette(alternate-base); color: palette(link); font-weight: 600; }
            QPushButton#launcherShell:hover { background: palette(midlight); }
            QPushButton:focus { border: 2px solid palette(bright-text); }
        )");
    }

    void saved(const QJsonObject &checkpoint, bool folded, std::function<void(QJsonObject)> inspect)
    {
        fold->setVisible(!checkpoint.isEmpty());
        if (!checkpoint.isEmpty() && !cold) {
            cold = coldLayout(panel, checkpoint, [](const QJsonObject &tab) {
                return Page::regions(tab, nullptr, QRectF(0, 0, 1, 1), {}, {});
            }, std::move(inspect));
            box->insertWidget(2, cold);
        }
        if (cold) {
            // Keep the selected saved tab (including no selection) in place.
            const bool expanded = !folded && !checkpoint.isEmpty();
            cold->setVisible(expanded);
            panel->setMaximumWidth(expanded ? 660 : panelWidth);
            fold->setText(folded ? "Show saved layout" : "Dismiss layout notice");
            fold->setAccessibleName(fold->text());
        }
    }

    void display(const QString &space, const QString &message, bool writable, bool hostAllowed, bool hasHolds)
    {
        // The same widgets serve several empty spaces. Even returning to
        // the original one is a new visit, not a continuation of a press.
        activation.cancel();
        const auto name = visibleMessage(space);
        title->setAccessibleName(cold && !cold->isHidden() ? "Live · " + name : name);
        title->setToolTip(name.toHtmlEscaped());
        hint->setText(message);
        const bool canStart = writable && hostAllowed;
        repair->setVisible(writable && !hostAllowed);
        for (auto *button : {shell, folder, projects, scratch}) {
            button->setEnabled(canStart);
            button->setVisible(canStart);
        }
        parked->setVisible(hasHolds);
        setGeometry(parentWidget()->contentsRect());
        show();
        fit();
    }

    ButtonActivation activation;
    QPushButton *fold = action("launcherSaved", "Dismiss layout notice", "Show or hide the saved layout in this window only. Nothing is deleted or restarted.");
    QPushButton *repair = action("launcherSettings", "Open Settings…", "Review the profile and workspace defaults");
    QPushButton *shell = action("launcherShell", "Plain shell at Home", "Start a new Host shell in your home directory in this space");
    QPushButton *folder = action("launcherFolder", "Choose folder…", "Review a directory for a new Host shell in this space");
    QPushButton *projects = action("launcherProjects", "Projects…", "Review local projects and their roots");
    QPushButton *scratch = action("launcherScratch", "New scratch…", "Review a private folder on Host, then decide whether to start a shell in this space");
    QPushButton *search = action("launcherSearch", "Search", "Find tasks and spaces on this machine");
    QPushButton *parked = action("launcherParked", "Parked", "Review parked tabs across local spaces");

private:
    static QPushButton *action(const QString &name, const QString &text, const QString &detail)
    {
        auto *button = new QPushButton(text);
        button->setObjectName(name);
        button->setAccessibleName(text);
        button->setAccessibleDescription(detail);
        button->setToolTip(detail);
        button->setFocusPolicy(Qt::TabFocus);
        return button;
    }

    void resizeEvent(QResizeEvent *event) override
    {
        QScrollArea::resizeEvent(event);
        fit();
    }

    void fit()
    {
        // The panel can still be as wide as the old two-column minimum.
        const int width = qMin(viewport()->width(), panel->maximumWidth()) - 2 * inset;
        title->setText(title->fontMetrics().elidedText(title->accessibleName(), Qt::ElideRight, width));
        const auto direction = width < folder->sizeHint().width() + projects->sizeHint().width() + start->spacing()
            ? QBoxLayout::TopToBottom : QBoxLayout::LeftToRight;
        start->setDirection(direction);
        find->setDirection(direction);
    }

    static constexpr int inset = 12, panelWidth = 408;
    QWidget *panel = new QWidget, *cold = nullptr;
    QVBoxLayout *box = new QVBoxLayout(panel);
    QLabel *title = new QLabel, *hint = new QLabel;
    QHBoxLayout *start = new QHBoxLayout, *find = new QHBoxLayout;
};

// A row under the cursor may not be the active space. Keep the committed
// location above the list, even when its selection scrolls out of view.
class PlaceTrail final : public QLabel {
public:
    explicit PlaceTrail(const QString &machine) : host(machine)
    {
        setTextFormat(Qt::PlainText);
        setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
        setText("Local · " + host);
    }

    void showSpace(const QString &id, const QString &name)
    {
        if (space == id && label == name) return;
        space = id;
        label = name;
        setAccessibleName("Local · " + host + " / " + label);
        setAccessibleDescription("Active space · ID " + id);
        setToolTip("<qt>" + accessibleName().toHtmlEscaped() + "<br>" + accessibleDescription() + "</qt>");
        fit();
    }

private:
    void resizeEvent(QResizeEvent *event) override
    {
        QLabel::resizeEvent(event);
        fit();
    }

    void changeEvent(QEvent *event) override
    {
        QLabel::changeEvent(event);
        if (event->type() == QEvent::FontChange) fit();
    }

    void fit()
    {
        if (space.isEmpty()) return;
        const auto metrics = fontMetrics();
        const int room = contentsRect().width() - metrics.horizontalAdvance("Local ·  / ");
        const int reserve = qMin(room / 2, metrics.horizontalAdvance(label));
        const auto machine = metrics.elidedText(host, Qt::ElideMiddle, qMax(0, room - reserve));
        const auto destination = metrics.elidedText(label, Qt::ElideMiddle, qMax(0, room - metrics.horizontalAdvance(machine)));
        setText("Local · " + machine + " / " + destination);
    }

    const QString host;
    QString space, label;
};

class Workspace final : public QObject {
public:
    Workspace(QStackedWidget *pages, QHBoxLayout *header, WorkspaceBody *body, InputFence &fence,
              bool readOnly, Strip strip, const QString &directory, DeskStart start)
        : QObject(pages), pages(pages), body(body), fence(fence), readOnly(readOnly), strip(std::move(strip))
    {
        safeKeys = start == DeskStart::SafeMode || qEnvironmentVariable("GENTRIX_SAFE_KEYS") == "1";
        auto *layout = static_cast<QVBoxLayout *>(pages->parentWidget()->layout());
        auto *hint = pages->window()->findChild<QLabel *>("keyboardHelp");
        fence.keys = new KeyTable(this, hint, [this](const QString &command) { return dispatch(command); },
                                  this->strip.legends, [this] { return recentTasks(); });
        // Reuse the footer instead of resizing the PTYs twice per launch.
        const int position = layout->indexOf(hint);
        layout->removeWidget(hint);
        layout->insertLayout(position, footer);
        footer->addWidget(hint);
        pendingShell->setObjectName("launchPending");
        pendingShell->setTextFormat(Qt::PlainText);
        pendingShell->setWordWrap(true);
        deskStyle(pendingShell, "color: palette(link)");
        footer->addWidget(pendingShell);
        notice = new QLabel;
        notice->setObjectName("workspaceNotice");
        notice->setTextFormat(Qt::PlainText);
        notice->setWordWrap(true);
        notice->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        auto *status = new QHBoxLayout;
        status->addWidget(notice, 1);
        // Dismissing a checkpoint must never hide an unrelated warning or
        // an outstanding operation ID in the workspace status.
        coldNotice->setObjectName("coldNotice");
        coldNotice->setTextFormat(Qt::PlainText);
        coldNotice->setWordWrap(true);
        coldNotice->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        coldNotice->hide();
        layout->insertWidget(1, coldNotice);
        temporary = new QPushButton("Temporary shells…");
        temporary->setObjectName("temporaryShells");
        temporary->setFocusPolicy(Qt::TabFocus);
        temporary->hide();
        status->addWidget(temporary, 0, Qt::AlignRight);
        layout->insertLayout(1, status);
        connect(temporary, &QPushButton::clicked, this, [this] {
            if (ready && !busy && !this->fence.composing)
                reviewTemporary(temporary->window(), snapshot["layout"].toObject()["instance"].toObject(),
                                snapshot["storageFault"].toString(), this->readOnly);
        });
        profileWarning = new QLabel;
        profileWarning->setObjectName("workspaceProfileWarning");
        profileWarning->setTextFormat(Qt::PlainText);
        profileWarning->setWordWrap(true);
        deskStyle(profileWarning, "color: palette(link-visited)");
        profileWarning->hide();
        layout->insertWidget(2, profileWarning);
        restoreKeys = new QPushButton("Built-in shortcuts active · Restore profile shortcuts");
        restoreKeys->setObjectName("restoreProfileKeys");
        restoreKeys->setToolTip("Use the most recent valid profile shortcuts in this window. Nothing is written.");
        restoreKeys->setVisible(safeKeys);
        restoreKeys->setEnabled(false);
        layout->insertWidget(3, restoreKeys);
        if (!readOnly) {
            guide = new GuideBar(fence.keys, [pages](const QJsonObject &tab, const QString &active, const QString &side) {
                return Page::diagram(pages->window()->palette(), tab, true, nullptr, active, side, QSize(240, 112));
            }, [this] { return ready && !busy && !this->fence.composing; });
            layout->insertWidget(4, guide);
        }
        connect(restoreKeys, &QPushButton::clicked, this, [this] {
            if (!this->fence.composing) useBuiltins(false);
        });
        toggle = new QToolButton;
        toggle->setObjectName("toggleRail");
        toggle->setFocusPolicy(Qt::TabFocus);
        deskStyle(toggle, "QToolButton { padding: 5px; border: 1px solid palette(mid); border-radius: 5px; }"
                             "QToolButton:hover, QToolButton:focus { border-color: palette(link); }");
        header->insertWidget(0, toggle);
        body->navigation = rail = new WorkspaceRail;
        rail->setObjectName("workspaceRail");
        body->insertWidget(0, rail);
        auto *across = new QHBoxLayout(rail);
        across->setContentsMargins(0, 0, 0, 0);
        across->setSpacing(4);
        auto *column = new QVBoxLayout;
        across->addLayout(column, 1);
        across->addWidget(new RailWidth(rail));
        const auto machine = visibleMessage(QSysInfo::machineHostName());
        railPlace = new PlaceTrail(machine);
        railPlace->setObjectName("railPlace");
        column->addWidget(railPlace);
        auto *place = new QHBoxLayout;
        compactPlace = new PlaceTrail(machine);
        compactPlace->setObjectName("compactPlace");
        place->addWidget(compactPlace, 2);
        spaceStatus = new SpaceStatus;
        spaceStatus->hide();
        place->addWidget(spaceStatus, 1);
        pressure = new PressureNotice(!readOnly);
        auto *scene = pages->window()->findChild<DeskScene *>("deskScene");
        connect(pressure, &PressureNotice::changed, scene, [scene, feed = pressure] {
            scene->setMemoryPressure(feed->sharedPressure());
        });
        if (!readOnly) {
            pressure->reviewStop = [this](QWidget *parent, const QString &run, std::function<bool()> current) {
                if (busy || layoutOffline || storageBlocked || this->fence.composing) return false;
                const auto live = snapshot["layout"].toObject();
                if (pressure->report()["instance"] != live["instance"]) return false;
                for (const auto &value : live["tabs"].toArray()) {
                    const auto tab = value.toObject();
                    if (tab["hold"].isObject() || tab["end"].isString()) continue;
                    const auto target = tabTarget(tab, QLatin1StringView("run"), run);
                    if (target.isEmpty() || target["instance"] != live["instance"]) continue;
                    const auto space = tab["space"].toString(live["space"].toString());
                    const auto id = tab["id"].toString();
                    const auto pane = paneId(target);
                    if (pane.isEmpty() || !rows.contains(space)) return false;
                    auto *page = byId.value(id, cached.value(id));
                    auto *leaf = page ? page->findChild<QWidget *>(pane) : nullptr;
                    reviewPane(parent, leaf, tab, rows.value(space)->data(Qt::UserRole + 1).toString(),
                               PaneReview::Stop, pane, {}, reviewLog(), std::move(current));
                    return true;
                }
                return false;
            };
        }
        delivery = new QuestionDelivery(scene);
        place->addWidget(delivery);
        connect(delivery, &QToolButton::clicked, this, [this] {
            if (this->fence.composing || QApplication::activeModalWidget()) return;
            const auto layout = snapshot["layout"].toObject();
            const auto ticket = active() ? locate(layout, active()->current) : Ticket{};
            delivery->inspect(delivery->window(), layout["instance"].toObject(), linkedPreview([this, ticket] {
                return currentTarget(ticket.space, ticket);
            }));
        });
        place->addWidget(pressure);
        connect(pressure, &QToolButton::clicked, this, [this] {
            if (!this->fence.composing) pressure->inspect(this->pages->window());
        });
        layout->insertLayout(3, place);
        connect(toggle, &QToolButton::clicked, this, [this] {
            if (this->fence.composing)
                return;
            folded = !rail->isHidden();
            compact = false;
            updateNavigation();
        });
        search = new QPushButton("Search");
        search->setObjectName("searchTasks");
        search->setFocusPolicy(Qt::TabFocus);
        search->setToolTip("Preview and jump to a task · Ctrl+Shift+P");
        auto *browse = new QHBoxLayout;
        browse->addWidget(search);
        allTabs = new QPushButton("All tabs");
        allTabs->setObjectName("allTabs");
        allTabs->setFocusPolicy(Qt::TabFocus);
        browse->addWidget(allTabs);
        column->addLayout(browse);
        auto *find = new QShortcut(QKeySequence("Ctrl+Shift+P"), pages->window(), search, &QPushButton::click);
        find->setAutoRepeat(false);
        auto *history = new QHBoxLayout;
        back = new QPushButton("Back");
        back->setObjectName("navigateBack");
        forward = new QPushButton("Forward");
        forward->setObjectName("navigateForward");
        history->addWidget(back);
        history->addWidget(forward);
        column->addLayout(history);
        swipeIdle.setSingleShot(true);
        swipeIdle.setInterval(1200);
        connect(&swipeIdle, &QTimer::timeout, this, &Workspace::cancelSwipe);
        hover.wait.setSingleShot(true);
        hover.wait.setInterval(220);
        connect(&hover.wait, &QTimer::timeout, this, [this] {
            auto *page = active();
            if (page && page == hover.page && page->revision == hover.revision && hover.target &&
                hoverAllowed() && page->hoverTarget(hover.point) == hover.target)
                hover.target->setFocus(Qt::OtherFocusReason);
        });
        last = new QPushButton("Last task");
        last->setObjectName("lastTask");
        last->setToolTip("Return to the previous task in this window with its own search and saved reading position");
        column->addWidget(last);
        for (auto *button : {back, forward, last})
            historyPress.bind(button, [this, button] { followHistory(button); });
        interruptions->setObjectName("interruptedTasks");
        interruptions->setFocusPolicy(Qt::TabFocus);
        interruptions->setToolTip("Inspect all unavailable terminal owners across local spaces. No work is restarted.");
        deskStyle(interruptions, "color: palette(link-visited)");
        interruptions->hide();
        place->addWidget(interruptions);
        recovery = new QPushButton("Interrupted layout");
        recovery->setObjectName("interruptedLayout");
        deskStyle(recovery, "color: palette(link-visited)");
        recovery->hide();
        place->addWidget(recovery);
        const auto savedMap = savedPreview();
        earlier = new QPushButton("Earlier layouts…");
        earlier->setObjectName("earlierLayouts");
        earlier->setToolTip("Inspect saved placements from earlier keepers. No work is restarted.");
        earlier->hide();
        place->addWidget(earlier);
        connect(earlier, &QPushButton::clicked, this, [this, savedMap] {
            const auto owner = snapshot["layout"].toObject()["instance"].toObject();
            inspectEarlierLayouts(earlier->window(), owner, snapshot["earlierLayouts"].toObject(), savedMap, !this->readOnly);
        });
        connect(recovery, &QPushButton::clicked, this, [this] { reviewSaved({}); });
        connect(search, &QPushButton::clicked, this, [this] { browseDesk(filter); });
        connect(allTabs, &QPushButton::clicked, this, [this] {
            if (filter.kind == SearchFilter::Tabs) browseDesk(filter);
            else browseDesk({{}, {}, "Open", SearchFilter::Tabs});
        });
        list = new RailList(pages->window()->findChild<DeskScene *>("deskScene"));
        list->setObjectName("spaceList");
        list->setAccessibleName("Spaces");
        list->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        sections = new AgentRail(rail, list);
        connect(sections, &AgentRail::membership, delivery, &QuestionDelivery::groupPins);
        connect(sections, &AgentRail::orderChanged, this, [this] {
            this->fence.keys->orderChanged(KeyTable::OrderChange::Agents);
        });
        connect(delivery, &QuestionDelivery::sessions, sections, &AgentRail::observe);
        deskStyle(list, R"(
            QListWidget { border: none; outline: 0; }
            QListWidget::item { padding: rows(spaces) 3px; border-radius: 6px; }
            QListWidget::item:selected { background: palette(alternate-base); color: palette(link); }
            QListWidget::item:focus { border: 1px solid palette(link); }
        )");
        sections->open = [this](const QJsonObject &scope, AgentRail::Open action) {
            if (busy || !ready || interacting()) return;
            const auto layout = snapshot["layout"].toObject(), owner = layout["instance"].toObject();
            const auto ticket = active() ? locate(layout, active()->current) : Ticket{};
            const auto preview = linkedPreview([this, ticket, space = currentSpace] { return currentTarget(space, ticket); });
            auto *desk = this->pages->window();
            switch (action) {
            case AgentRail::Open::Focus:
                focusDesk->keep({GatherSession{scope, {{"Agents / Pinned in this window", {}}}, {}}});
                if (focusDesk->isHidden()) showFocus();
                return;
            case AgentRail::Open::Gather: return sections->gather(owner, preview, true);
            case AgentRail::Open::Inspect: return inspectGentsSession(desk, owner, scope, preview);
            case AgentRail::Open::Tasks: return showSessionTasks(desk, owner, scope, preview);
            case AgentRail::Open::Questions:
                return showCountedQuestions(desk, owner, preview, "pinned session " + visibleMessage(scope["sessionId"].toString()),
                                            sections->questions(scope));
            }
        };
        sections->leave = [this] {
            if (!focusDesk->isHidden()) focusDesk->enter();
            else if (auto *page = active()) page->setFocus();
            else if (launcher) launcher->setFocus();
        };
        column->addWidget(sections, 1);
        addSpace = new QPushButton("New space");
        addSpace->setObjectName("newSpace");
        addSpace->setVisible(!readOnly);
        column->addWidget(addSpace);
        move = new QPushButton("Move tab");
        move->setObjectName("moveTab");
        move->setVisible(!readOnly);
        column->addWidget(move);
        updateNavigation();
        auto *shortcut = new QShortcut(QKeySequence("Alt+N"), pages->window(), addSpace, &QPushButton::click);
        shortcut->setAutoRepeat(false);
        shortcut->setEnabled(!readOnly);
        auto *starts = new SpaceStarts(this);
        connect(addSpace, &QPushButton::clicked, this, [this, starts] {
            const auto owner = snapshot["layout"].toObject()["instance"].toObject();
            newSpace(list->window(), owner, starts, [this](const QString &space, const QJsonObject &allocation) {
                run({"tabs"}, paneId(allocation["target"]), visit, {}, false, space, {}, {allocation, {}});
            });
        });
        connect(move, &QPushButton::clicked, this, [this] {
            if (auto *page = active())
                reviewMove({page->id}, {});
        });
        list->setAccessibleDescription(list->accessibleDescription() + " Space opens actions. Ctrl+C copies the focused space ID.");
        list->copy = [](QListWidgetItem *row) {
            QApplication::clipboard()->setText(row->data(Qt::UserRole).toString());
        };
        list->actions = [this](QListWidgetItem *row, QPoint point) {
            if (QApplication::activeModalWidget() || QApplication::activePopupWidget() || !list->window()->isActiveWindow()) return;
            const auto layout = snapshot["layout"].toObject();
            const auto id = row->data(Qt::UserRole).toString();
            auto *menu = new QMenu(list);
            menu->setObjectName("spaceActions");
            menu->setAttribute(Qt::WA_DeleteOnClose);
            const auto name = row->data(RailList::DisplayName).toString();
            menu->setAccessibleName(name + " · Space actions");
            menu->addAction(menu->fontMetrics().elidedText(name, Qt::ElideMiddle, 245).replace('&', "&&"))->setEnabled(false);
            menu->addSeparator();
            branchActions(menu, layout, id, RailList::previewTab(row));
            auto *copy = menu->addAction("Copy space ID", this, [this, id] { list->copy(rows.value(id)); });
            copy->setObjectName("copySpaceId");
            copy->setToolTip("Copy this space’s full ID without opening it · Ctrl+C on a space row");
            if (!this->readOnly) {
                auto *rename = menu->addAction("Rename space…", this, [this, layout, id] { reviewRename(layout, id); });
                rename->setObjectName("renameSpace");
                rename->setEnabled(addSpace->isEnabled() && id != layout["space"].toString());
            }
            menu->popup(point);
        };
        if (!readOnly) {
            spaceDrop = new SpaceDrop(list, [this](const QString &tab, const QString &initial) {
                reviewMove({tab}, initial);
            });
        }
        list->changedDuringVisit = [this] {
            addNotice("Space layout changed. Check its map and choose again.");
        };
        connect(list, &QListWidget::itemActivated, this, &Workspace::enter);
        actions = new WorkspaceActions;
        header->addWidget(actions);
        projects = actions->add("Projects");
        projects->setObjectName("projects");
        connect(projects, &QPushButton::clicked, this, [this] { showProjects({}); });
        if (!readOnly) {
            projects->setAcceptDrops(true);
            rail->setAcceptDrops(true);
            projects->setToolTip("Browse local projects or drop one folder to review it. Nothing starts automatically.");
        }
        focusToggle = actions->add("Focus");
        focusToggle->setObjectName("focusToggle");
        focusToggle->setCheckable(true);
        focusToggle->setFocusPolicy(Qt::TabFocus);
        focusToggle->setToolTip("Show or leave this window’s read-only Gents links. No terminal or editing control.");
        focusDesk = new FocusDesk(pages->window());
        body->insertWidget(body->indexOf(pages), focusDesk, 1);
        this->strip.bindWorkspace(spaceDrop, focusDesk);
        sections->attachFocus(focusDesk);
        connect(focusToggle, &QPushButton::toggled, this, [this](bool open) {
            if (this->fence.composing || QApplication::activeModalWidget()) {
                actions->reflect(focusToggle, !focusDesk->isHidden());
                return;
            }
            if (open) showFocus();
            else leaveFocus();
        });
        connect(focusDesk, &FocusDesk::leave, this, [this] { leaveFocus(); });
        connect(focusDesk, &FocusDesk::projectsRequested, projects, &QPushButton::click);
        connect(focusDesk, &FocusDesk::countChanged, this, [this](int count) {
            actions->rename(focusToggle, count ? QString("Focus · %1").arg(count) : "Focus");
        });
        connect(sections, &AgentRail::membership, this, [this] { focusAvailability(); });
        focusDesk->gather = [this](bool pins) {
            if (busy || !ready || interacting()) return;
            const auto layout = snapshot["layout"].toObject(), owner = layout["instance"].toObject();
            const auto ticket = active() ? locate(layout, active()->current) : Ticket{};
            const auto preview = linkedPreview([this, ticket, space = currentSpace] { return currentTarget(space, ticket); });
            if (pins) sections->gather(owner, preview, false);
            else showGather(this->pages->window(), owner, focusDesk->links(), false, preview);
        };
        focusDesk->tasks = [this](const QJsonObject &scope) { sections->open(scope, AgentRail::Open::Tasks); };
        focusDesk->inspect = [this](const QJsonObject &scope) { sections->open(scope, AgentRail::Open::Inspect); };
        focusDesk->browse = [this] {
            if (busy || !ready || interacting()) return;
            const auto layout = snapshot["layout"].toObject();
            const auto ticket = active() ? locate(layout, active()->current) : Ticket{};
            showGents(this->pages->window(), layout["instance"].toObject(), {}, false, nullptr,
                linkedPreview([this, ticket, space = currentSpace] { return currentTarget(space, ticket); }));
        };
        focusDesk->preview = [this](const QJsonObject &link) {
            if (busy || !ready || interacting()) return;
            const auto ticket = active() ? locate(snapshot["layout"].toObject(), active()->current) : Ticket{};
            linkedPreview([this, ticket, space = currentSpace] {
                return !focusDesk->isHidden() && currentTarget(space, ticket);
            }).open(this->pages->window(), link, {});
        };
        files = actions->add("Files");
        files->setObjectName("files");
        files->setToolTip("Browse the active pane’s saved project without following links");
        changes = actions->add("Changes");
        changes->setObjectName("changes");
        changes->setToolTip("Follow the active pane’s saved project · Working files and staged changes");
        for (auto *button : {files, changes}) {
            button->setCheckable(true);
            button->setFocusPolicy(Qt::TabFocus);
            connect(button, &QPushButton::toggled, this, [this, body, button](bool open) {
                if (!panel) {
                    panel = new ProjectInspector(body, this->pages->window(), [this] { (files->isChecked() ? files : changes)->click(); },
                                                 [this] { files->click(); }, !this->readOnly);
                    body->inspector = panel;
                    connect(qApp, &QApplication::focusChanged, this, [this](QWidget *from, QWidget *to) {
                        if (!panel || !to) return;
                        if (from && from->window() == panel->window() && !panel->isAncestorOf(from) && panel->isAncestorOf(to))
                            inspectorOrigin = from;
                        if (narrow && sheetOpen && surface()->isAncestorOf(to)) {
                            // Never cover the active input surface. This is
                            // not an explicit close: preserve the live tree.
                            sheetOpen = false;
                            followInspector();
                        }
                    });
                }
                ++inspectorIntent;
                auto *focus = panel->window()->focusWidget();
                const bool inside = focus && panel->isAncestorOf(focus);
                if (open && !inside) inspectorOrigin = focus;
                const auto origin = inspectorOrigin;
                sheetOpen = open;
                inspectorViews.insert(currentSpace, open ? button : nullptr);
                followInspector();
                if (open) {
                    panel->setFocus();
                } else if (inside) {
                    // Hiding the panel may move focus via Qt's tab order. A
                    // vanished origin must not send the next key to a new PTY.
                    if (origin && origin->window() == panel->window() && origin->isVisible() && origin->isEnabled())
                        origin->setFocus();
                    else
                        toggle->setFocus();
                }
            });
        }
        create = actions->add("New tab", !readOnly);
        create->setObjectName("newTab");
        create->setToolTip("Choose a Host shell at Home, in a folder or in a project, or open a task view.");
        create->setFocusPolicy(Qt::TabFocus);
        split = actions->add("Split", !readOnly);
        split->setObjectName("splitPane");
        split->setToolTip("Preview a new or existing pane beside the current terminal");
        park = actions->add("Park tab", !readOnly);
        park->setObjectName("parkTab");
        connect(park, &QPushButton::clicked, this, [this] { reviewTab(active()); });
        parked = actions->add("Parked", false);
        parked->setObjectName("parkedShelf");
        motion = new ShelfMotion(pages->window(), pages, parked, pages->window()->findChild<QLabel *>("keyboardHelp"));
        connect(pages, &QStackedWidget::currentChanged, this, [this] {
            if (!presenting) {
                motion->settle();
                updateViewStatus();
            }
        });
        connect(parked, &QPushButton::clicked, this, [this] { reviewHolds(parked->window(), {}); });
        reload = actions->add("Refresh");
        reload->setObjectName("refreshDesk");
        if (!readOnly) {
            settings = actions->add("Settings");
            settings->setObjectName("profileSettings");
            settings->setToolTip("Profile, power, data health and redacted diagnostics · Ctrl+,");
            auto *shortcut = new QShortcut(QKeySequence("Ctrl+,"), pages->window(), settings, &QPushButton::click);
            shortcut->setAutoRepeat(false);
            connect(settings, &QPushButton::clicked, this, [this] {
                profile(settings->window(), {}, {});
            });
        } else {
            // Observers have no profile editor. Expose only the keeper snapshot.
            observePower = actions->add("Power…");
            observePower->setObjectName("observePower");
            observePower->setAccessibleDescription("Adjust this window’s rendering or inspect keeper sleep prevention · Read-only keeper");
            connect(observePower, &QPushButton::clicked, this, [this] {
                showPower(observePower->window(), snapshot["layout"].toObject()["instance"].toObject(), {}, true);
            });
        }
        operations = actions->add("Operations");
        operations->setObjectName("operations");
        operations->setToolTip("Inspect pending requests and look up lost replies without retrying");
        operations->setFocusPolicy(Qt::TabFocus);
        activity = actions->add("Activity");
        activity->setObjectName("openActivity");
        activity->setFocusPolicy(Qt::TabFocus);
        activity->setToolTip("Filter local program exits, open output and tab placement");
        auto inspect = [this](bool lost) {
            if (this->fence.composing || !ready || busy)
                return;
            const auto instance = snapshot["layout"].toObject()["instance"].toObject();
            DismissInterruptions dismiss;
            std::function<QWidget *(const Ticket &)> control;
            if (lost) {
                dismiss = [this, instance](const QStringList &runs) {
                    if (snapshot["layout"].toObject()["instance"] != instance) return;
                    for (const auto &run : runs)
                        dismissed.insert(run);
                    updateInterruptions();
                };
            } else if (!this->readOnly) {
                control = [this](const Ticket &ticket) -> QWidget * {
                    if (locate(snapshot["layout"].toObject(), ticket.pane()) != ticket)
                        return nullptr;
                    auto *page = byId.value(ticket.tab, cached.value(ticket.tab));
                    return page ? page->findChild<QWidget *>(ticket.pane()) : nullptr;
                };
            }
            std::optional<ActivityReading> returning;
            if (!lost && activityReading && active() &&
                locate(snapshot["layout"].toObject(), active()->current).target == activityReading->selected.target)
                returning = activityReading;
            openActivity(activity->window(), instance, this->fence.keys->listKeys("activity"), std::move(returning), [this](ActivityReading point) {
                Visit destination{point.selected, filter};
                destination.programs = std::move(point);
                travel(destination, Direction::Jump);
            }, std::move(control), [this](QDialog *dialog, const Ticket &target, const QJsonObject &tab) {
                return reviewOriginalHold(dialog, target, tab, filter);
            }, std::move(dismiss), activityCut);
        };
        connect(activity, &QPushButton::clicked, this, [inspect] { inspect(false); });
        connect(interruptions, &QPushButton::clicked, this, [inspect] { inspect(true); });
        auto *reminders = new QLabel;
        reminders->setObjectName("launchReminders");
        reminders->setWordWrap(true);
        reminders->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
        deskStyle(reminders, "color: palette(link-visited)");
        reminders->hide();
        place->addWidget(reminders);
        reviewReminders = new QToolButton;
        reviewReminders->setObjectName("reviewReminders");
        reviewReminders->setText("Review…");
        reviewReminders->setAccessibleName("Review saved launch reminders in Operations");
        reviewReminders->setFocusPolicy(Qt::TabFocus);
        reviewReminders->hide();
        deskStyle(reviewReminders, "QToolButton { padding: 4px; border: 1px solid palette(mid); border-radius: 5px; }"
                                  "QToolButton:hover, QToolButton:focus { border-color: palette(link); }");
        place->addWidget(reviewReminders);
        connect(reviewReminders, &QToolButton::clicked, operations, &QPushButton::click);
        auto refreshReminders = watchReminders(this, [this, reminders](int count, bool watched) {
            QString text;
            if (count < 0)
                text = "Private reminders unavailable";
            else if (count > 0)
                text = QString("%1 saved launch reminder%2").arg(count).arg(count == 1 ? "" : "s");
            if (!watched)
                text += (text.isEmpty() ? QString() : " · ") + "Reminder watch unavailable · Use Refresh";
            reminders->setText(text);
            reminders->setVisible(!text.isEmpty());
            reviewReminders->setVisible(count > 0);
        });
        connect(reload, &QPushButton::clicked, this, std::move(refreshReminders));
        connect(operations, &QPushButton::clicked, this, [this] {
            if (this->fence.composing) return;
            unconfirmedLayout.clear();
            launchWarning.clear();
            inspectOperations(operations->window(), snapshot["layout"].toObject()["instance"].toObject(),
                              storageBlocked, this->readOnly, recentLayout);
        });
        connect(create, &QPushButton::clicked, this, &Workspace::pickTool);
        reloadProfile = watchProfile(this, [this] {
            return busy || interacting() || this->fence.keys->pending();
        }, [this](const QJsonObject &data, const QString &error) {
            if (!data.isEmpty())
                applyDesktop(data, error.isEmpty());
            else
                allowHost(false);
            if (!error.isEmpty()) {
                profileWarning->setText(error);
                profileWarning->show();
            }
        });
        connect(reload, &QPushButton::clicked, this, [this] {
            reloadProfile();
            if (!ready)
                return run({"tabs", "--workspace-ui"});
            const auto instance = snapshot["layout"].toObject()["instance"].toObject();
            run({"reconnect", instance["boot"].toString(), keeper});
        });
        connect(split, &QPushButton::clicked, this, [this] { placement({}); });
        connect(pages, &QStackedWidget::currentChanged, this, [this] { controls(); });
        qApp->installEventFilter(this);
        notice->setText("Connecting to the local desk…");
        refresh.setSingleShot(true);
        connect(&refresh, &QTimer::timeout, this, &Workspace::reconcile);
        auto startup = readOnly ? QStringList{"tabs", "--workspace-ui"} :
            QStringList{"desk", "--workspace-ui", start == DeskStart::SafeMode ? "--no-launch" : "--remember"};
        if (startup.last() == "--remember") startup << "--announce";
        if (!readOnly && !directory.isEmpty())
            startup << "--cwd" << directory;
        run(startup);
    }

private:
    void useBuiltins(bool enabled)
    {
        const auto &table = enabled ? builtins : profileKeys;
        if (table.isEmpty()) return;
        safeKeys = enabled;
        fence.keys->install(table);
        launcherKeys();
        historyHelp();
        if (guide) guide->shortcutsChanged();
        restoreKeys->setVisible(enabled);
    }

    void profile(QWidget *parent, const QString &setting, const QString &action)
    {
        ProfileWindow window{safeKeys, {}, [this](QWidget *parent, const QJsonObject &report, bool proposed) {
            const auto *scene = pages->window()->findChild<DeskScene *>("deskScene");
            auto current = activeTabs;
            current["agents"] = sections->view();
            inspectPresentation(parent, *scene, activeLook, current, fence.keys->installedKeys(), safeKeys, report, proposed);
        }, {}};
        const auto layout = snapshot["layout"].toObject(), instance = layout["instance"].toObject();
        if (!instance.isEmpty()) {
            const auto ticket = active() && !active()->collapsed() ? locate(layout, active()->current) : Ticket{};
            window.power = [instance, ticket, observer = readOnly](QWidget *parent) {
                showPower(parent, instance, ticket, observer);
            };
        }
        if (!builtins.isEmpty() && !profileKeys.isEmpty())
            window.changeKeys = [this](bool enabled) { useBuiltins(enabled); };
        openProfile(parent, instance, [this](const QJsonObject &data) {
            const auto navigation = data["intent"].toObject()["navigation"].toObject();
            allowHost(data["warning"].toString().isEmpty() && data["intent"].toObject()["workspace"].toObject()["environment"] == "Host");
            applyPresentation(navigation["tabs"].toString(), navigation["tab_wheel"].toString(),
                              data["keyboard"].toObject(), data["intent"].toObject()["appearance"].toObject(), navigation);
            reloadProfile();
        }, setting, action, std::move(window), *guide);
    }

    KeyTable::TaskDeck recentTasks()
    {
        if (busy || interacting() || !active() || recent.size() < 2) return {};
        const auto layout = snapshot["layout"].toObject();
        QHash<QString, QJsonObject> open;
        for (const auto &value : layout["tabs"].toArray()) {
            const auto tab = value.toObject();
            if (!tab.contains("end") && !tab["hold"].isObject()) open.insert(tab["id"].toString(), tab);
        }
        KeyTable::TaskDeck deck;
        QList<int> indices;
        for (int i = 0; i < recent.size(); ++i) {
            const auto &ticket = recent.at(i).ticket;
            if (ticket.pane() == active()->current) continue;
            const auto tab = open.value(ticket.tab);
            if (tab["revision"] != ticket.revision || tab["space"].toString(layout["space"].toString()) != ticket.space ||
                tabTarget(tab, QLatin1StringView("pane"), ticket.pane()) != ticket.target) continue;
            const auto place = rows.value(ticket.space)->data(RailList::DisplayName).toString();
            const auto *page = byId.value(ticket.tab, cached.value(ticket.tab));
            const auto label = page ? page->visitName(ticket) : QString();
            deck.labels.append("Pane " + ticket.pane().left(8) + " · " + place + " · " +
                               (label.isEmpty() ? "Tab " + ticket.tab.left(8) : label));
            indices.append(i);
        }
        // Indices refer to this window's bounded visit list, not a strip
        // position. Only a committed trip may consume a return point.
        deck.visit = [this, indices = std::move(indices), offered = historyRevision, from = active()->current](int selection) {
            if (offered != historyRevision || busy || interacting() || !active() || active()->current != from) return false;
            travel(recent.at(indices.at(selection)), Direction::Cycle);
            return true;
        };
        return deck;
    }

    static QString boundProject(const QJsonObject &layout, const Ticket &ticket)
    {
        if (!ticket.task.isEmpty()) {
            for (const auto &value : layout["tasks"].toArray()) {
                const auto binding = value.toObject();
                if (binding["task"] == ticket.task && binding["run"] == ticket.target["run"])
                    return binding["project"].toString();
            }
        }
        return {};
    }

    void switchTask(const QString &project = {})
    {
        SearchFilter scope{{}, {}, "Open", SearchFilter::Tasks};
        scope.switchProject = project;
        auto &position = scope.position.emplace();
        if (const auto *previous = previousTask()) position.selected = previous->ticket;
        browseDesk(scope, TaskSearch::Switch);
    }

    void browseDesk(const SearchFilter &scope, TaskSearch mode = TaskSearch::Browse)
    {
        if (fence.composing || QApplication::activeModalWidget()) return;
        cancelTravel();
        QList<Ticket> tickets;
        tickets.reserve(recent.size());
        for (const auto &point : std::as_const(recent)) tickets.append(point.ticket);
        const auto layout = snapshot["layout"].toObject();
        LinkedPreview questionLinks;
        if (mode == TaskSearch::Switch) {
            const auto origin = active() ? locate(layout, active()->current) : Ticket{};
            questionLinks = linkedPreview([this, space = currentSpace, origin] { return currentTarget(space, origin); });
        }
        searchTasks(search->window(), layout["instance"].toObject(), currentSpace, scope, mode, tickets,
                    questionLinks, readOnly || storageBlocked ? ReviewLog{} : referenceLog(), windowNames(true), fence.keys->listKeys("search"),
                    [this](QDialog *dialog) { commands(dialog); }, previewMap(), savedPreview(),
                    [this](QDialog *dialog, const Ticket &target, const QJsonObject &tab, SearchFilter selection) {
            return reviewOriginalHold(dialog, target, tab, std::move(selection));
        }, [this, mode](Ticket ticket, SearchFilter selection) {
            if (mode == TaskSearch::Switch) {
                if (currentTarget(ticket.space, ticket)) return;
                // Reuse reading state only for the exact placement just
                // previewed. Never let the old visit redirect the jump.
                for (const auto &point : std::as_const(recent)) {
                    if (point.ticket != ticket) continue;
                    travel(point, Direction::Jump);
                    return;
                }
                selection = filter;
            }
            travel({std::move(ticket), std::move(selection)}, Direction::Jump);
        });
    }

    void previewTab(const QString &id)
    {
        if (busy || !byId.contains(id) || QApplication::mouseButtons()) return;
        browseDesk({"tab:" + id, currentSpace, "Open", SearchFilter::Tasks});
    }

    WindowNames windowNames(bool includeReported) const
    {
        WindowNames names;
        for (auto *page : std::as_const(byId)) page->collectNames(names, includeReported);
        for (auto *page : std::as_const(cached)) page->collectNames(names, includeReported);
        for (const auto *link : moving) link->collectName(names, includeReported);
        return names;
    }

    PreviewMap savedPreview() const
    {
        return [this](const QJsonObject &tab, const QString &pane) {
            return Page::diagram(pages->window()->palette(), tab, true, nullptr, pane, {}, QSize(200, 112));
        };
    }

    PreviewMap previewMap() const
    {
        return [this](const QJsonObject &tab, const QString &pane) {
            const auto id = tab["id"].toString();
            return Page::diagram(pages->window()->palette(), tab, true, byId.value(id, cached.value(id)), pane);
        };
    }

    void showProjects(const QJsonObject &adoption)
    {
        if (this->fence.composing || QApplication::activeModalWidget()) return;
        cancelTravel();
        const auto name = rows.value(currentSpace)->data(Qt::UserRole + 1).toString();
        const auto layout = snapshot["layout"].toObject();
        ProjectVisit route;
        route.adoption = adoption;
        if (active()) route.origin = locate(layout, active()->current);
        route.names = windowNames(false);
        route.map = previewMap();
        if (adoption.isEmpty() && projectReading && route.origin.target == projectReading->selected.target)
            route.returning = projectReading;
        route.jump = [this](ProjectReading point) {
            Visit destination{point.selected, filter};
            destination.projects = std::move(point);
            travel(destination, Direction::Jump);
        };
        const auto ticket = route.origin;
        route.linked = linkedPreview([this, space = currentSpace, ticket] { return currentTarget(space, ticket); });
        const auto access = this->readOnly || storageBlocked ? ProjectAccess::Observe :
                            hostAllowed ? ProjectAccess::Host : ProjectAccess::Catalog;
        openProjects(projects->window(), currentSpace, name, layout, std::move(route),
            access, referenceLog(), [this, space = currentSpace, layout, ticket](const QStringList &proposal, TabDelivery delivery) {
                if (currentLaunch(layout, space, ticket))
                    allocate(proposal, {}, {}, delivery);
                else {
                    notice->setText("The original desk changed. Review the project again. Nothing started.");
                    notice->show();
                }
            });
    }

    void reviewDrop(const QString &path)
    {
        delete std::exchange(folderRead, nullptr);
        const auto layout = snapshot["layout"].toObject(), owner = layout["instance"].toObject();
        const auto ticket = active() ? locate(layout, active()->current) : Ticket{};
        const auto space = currentSpace;
        folderRead = new QObject(this);
        fetch(folderRead, {"project-review", path, "--matches", space, "--instance", owner["boot"].toString(), owner["keeper"].toString()},
            [this, layout, space, ticket, path](const QJsonObject &data) {
                std::exchange(folderRead, nullptr)->deleteLater();
                const auto current = [this, layout, space, ticket] {
                    const auto now = snapshot["layout"].toObject();
                    return projects->isEnabled() && currentTarget(space, ticket) && !readOnly && !storageBlocked &&
                           now["instance"] == layout["instance"] && now["revision"] == layout["revision"];
                };
                if (interacting() || !current() || !pages->window()->isVisible()) return;
                auto folder = data["directory"].toObject();
                const auto offer = data["projectReview"].toObject();
                if (data["instance"] != layout["instance"] || data["layout"] != layout["revision"] || data["space"] != space ||
                    offer["source"] != path || folder["source"] != path || folder["cwd"] != offer["root"] || !folder["matches"].isArray()) {
                    notice->setText("Cannot review this drop. Check the local folder and current space. Nothing started or saved.");
                    notice->show();
                    return;
                }
                if (!hostAllowed || !create->isEnabled()) folder.remove("review");
                folder["space"] = space;
                folder["spaceName"] = data["spaceName"];
                folder["saved"] = offer["existing"].isString();
                chooseStartingFolder(pages->window(), folder, layout, [this, current, layout](const QString &pane) {
                    if (current()) travel({locate(layout, pane), filter}, Direction::Jump);
                }, [this, layout, space, ticket, path, folder] {
                    if (hostAllowed && currentLaunch(layout, space, ticket))
                        allocate({"--cwd", path, "--review", folder["review"].toString()});
                }, [this, current, offer] {
                    if (current()) showProjects(offer);
                });
            });
    }

    bool currentTarget(const QString &space, const Ticket &ticket) const
    {
        if (busy || fence.composing || currentSpace != space)
            return false;
        return active() ? locate(snapshot["layout"].toObject(), active()->current) == ticket : ticket.tab.isEmpty();
    }

    bool currentLaunch(const QJsonObject &layout, const QString &space, const Ticket &ticket) const
    {
        const auto now = snapshot["layout"].toObject();
        return create->isEnabled() && !QApplication::activeModalWidget() && currentTarget(space, ticket) &&
               now["instance"] == layout["instance"] && now["revision"] == layout["revision"];
    }

    void pickTool()
    {
        const auto layout = snapshot["layout"].toObject();
        const auto space = currentSpace;
        const auto ticket = active() ? locate(layout, active()->current) : Ticket{};
        if (!currentLaunch(layout, space, ticket)) return;
        const auto current = [this, layout, space, ticket] {
            if (currentLaunch(layout, space, ticket)) return true;
            notice->setText("The original desk changed. Choose a tool again. Nothing opened.");
            notice->show();
            return false;
        };
        auto terminals = terminalTools({}, !ticket.task.isEmpty(), [this, current] {
            if (current()) allocate({});
        }, [this, layout, space, ticket, current] {
            if (current()) chooseFolder(layout, space, ticket);
        });
        if (!ticket.tab.isEmpty()) {
            terminals.choices.append({"Background shell at Home", "Start one Host shell in your home directory. Keep this tab and input. Check Operations for the reminder.",
                                      "Open in background", [this, current] {
                if (current()) allocate({}, {}, {}, TabDelivery::Background);
            }});
        }
        terminals.choices.append({"New scratch…", "Create a private dated folder on Host without a project. Starting a shell needs a separate review.",
                                  "Review scratch…", [this, layout, space, ticket, current] {
            if (current()) createScratch(layout, space, ticket);
        }});
        terminals.choices.append({"Project shell…", "Choose a saved project or review a new root before opening a Host shell.",
                                  "Open Projects…", [this, current] { if (current()) projects->click(); }});
        const auto program = [this, layout, space, current, hasTab = !ticket.tab.isEmpty()](AgentChoices *agents) {
            if (!current()) return;
            chooseProgram(pages->window(), layout, space, hasTab, [this, current](QString operation, QString review, QByteArray body, TabDelivery delivery) {
                if (current()) allocate({"--program", operation, "--review", review}, {}, body, delivery);
            }, agents);
        };
        terminals.choices.append(programTool({}, [program] { program(nullptr); }));
        auto agents = agentTool([this, program] { program(&agentChoices); });
        ToolGroup places{"Places", "Organize the local workspace or inspect checkouts. Nothing starts on selection.", {}};
        places.choices.append({"New space…", "Review a new space on this machine. Enter it or create in the background.",
                               "Review space…", [this, current] {
            if (current() && addSpace->isEnabled()) addSpace->click();
        }});
        places.choices.append({"Projects and worktrees…", "Browse local checkouts. Choose Inspect folder → Worktrees for a Git project.",
                               "Open Projects…", [this, current] {
            if (current() && projects->isEnabled()) projects->click();
        }});
        ToolGroup views{"Task views", "Open a workspace view without creating a tab or starting a program.", {}};
        const auto view = [this, current, &views](QPushButton *button, const QString &description) {
            views.choices.append({button->text(), description, "Show view", [this, current, button] {
                if (!current() || !button->isEnabled()) return;
                if (button->isChecked()) panel->setFocus();
                else button->click();
            }});
        };
        view(files, "Show the Files panel for the pinned or active project. No new tab.");
        view(changes, "Show working files and staged changes in the project panel. No new tab.");
        view(activity, "Inspect local program exits and output. No new tab.");
        views.choices.append({"Available programs", "Check local executable paths and integration levels. Nothing starts.",
                              "Show programs", [this, current, owner = layout["instance"].toObject()] {
            if (current()) showPrograms(pages->window(), owner);
        }});
        views.choices.append({"Work · Gents sessions", "Inspect existing sessions and pending requests. No new tab or message.",
                              "Show Work", [this, layout, ticket, current] {
            if (current()) showGents(pages->window(), layout["instance"].toObject(), {}, !readOnly && !storageBlocked,
                                     &ticket, linkedPreview(current), referenceLog());
        }});
        chooseTool(pages->window(), "New tab", "Host · " + QSysInfo::machineHostName() + " / " +
                   rows.value(space)->data(Qt::UserRole + 1).toString(),
                   {std::move(terminals), std::move(places), std::move(agents), std::move(views)},
                   fence.keys->listKeys("palette"));
    }

    void createScratch(const QJsonObject &layout, const QString &space, const Ticket &ticket)
    {
        if (!currentLaunch(layout, space, ticket)) return;
        new FolderCreation(pages->window(), layout["instance"].toObject(), FolderCreation::Scratch,
                           [this, layout, space, ticket](const QString &folder, const QString &operation) {
            if (!currentLaunch(layout, space, ticket)) {
                addNotice("Scratch folder kept. The original desk changed. No shell started. Folder operation " + operation);
                return;
            }
            chooseFolder(layout, space, ticket, {folder, operation});
        });
    }

    void chooseFolder(const QJsonObject &layout, const QString &space, const Ticket &ticket, const ScratchFolder &scratch = {})
    {
        if (!currentLaunch(layout, space, ticket)) return;
        newTabInFolder(pages->window(), layout, space, ticket, scratch, [this, space, ticket, layout](QStringList proposal, TabDelivery delivery) {
            if (currentLaunch(layout, space, ticket))
                allocate(proposal, {}, {}, delivery);
            else {
                notice->setText("The original desk changed. Review the folder again. Nothing started.");
                notice->show();
            }
        });
    }

    LinkedPreview linkedPreview(const std::function<bool()> &current)
    {
        LinkedPreview preview;
        if (inboxReading && active() && locate(snapshot["layout"].toObject(), active()->current).target == inboxReading->target)
            preview.returning = inboxReading;
        preview.open = [this, current](QWidget *source, const QJsonObject &link, std::optional<InboxReading> point) {
            searchLinkedTask(source, snapshot["layout"].toObject()["instance"].toObject(), link, windowNames(true),
                fence.keys->listKeys("search"), previewMap(), savedPreview(),
                [this, current, source, point = std::move(point)](Ticket destination) mutable {
                    // Only unwind the dialogs that lead back to this desk.
                    // A new modal opened by a finished handler wins.
                    QPointer<QDialog> layer;
                    if (source != pages->window()) {
                        layer = qobject_cast<QDialog *>(source);
                        if (!layer) return;
                    }
                    while (layer) {
                        auto *parent = layer->parentWidget();
                        QPointer<QDialog> next(qobject_cast<QDialog *>(parent));
                        if ((!next && parent != pages->window()) || !acceptLayer(layer, next)) return;
                        layer = next;
                    }
                    if (QApplication::activeModalWidget()) return;
                    if (current()) {
                        Visit next{std::move(destination), filter};
                        if (point) point->target = next.ticket.target;
                        next.inbox = std::move(point);
                        travel(next, Direction::Jump);
                    } else {
                        notice->setText("The original desk changed. Check the linked task again.");
                        notice->show();
                    }
                });
        };
        return preview;
    }

    QJsonObject windowMap(const QString &revision) const
    {
        const auto layout = snapshot["layout"].toObject();
        if (!ready || layoutOffline || revision.isEmpty() || layout["revision"] != revision) return {};
        const auto home = layout["space"].toString();
        QJsonArray spaces{home}, tabs;
        for (const auto &value : layout["spaces"].toArray()) spaces.append(value.toObject()["id"]);
        QHash<QString, QString> tasks;
        for (const auto &v : layout["tasks"].toArray()) {
            const auto binding = v.toObject();
            tasks.insert(binding["run"].toString(), binding["task"].toString());
        }
        const auto windows = viewerWindows();
        for (const auto &value : layout["tabs"].toArray()) {
            const auto tab = value.toObject();
            if (tab.contains("end")) continue;
            const auto id = tab["id"].toString();
            const bool held = tab["hold"].isObject();
            const Page *page = byId.value(id, cached.value(id));
            // Never combine an old cached projection with a newer split tree.
            if (held || (page && page->revision != tab["revision"].toString())) page = nullptr;
            QJsonObject entry{{"id", id}, {"space", tab["space"].toString(home)}, {"revision", tab["revision"]},
                              {"parked", held}, {"view", page ? QJsonValue(page->tabProjection()) : QJsonValue::Null}};
            QJsonArray members;
            const auto branches = tab["splits"].toArray();
            const auto extents = splitExtents(branches);
            const auto append = [&](const QJsonObject &target, const QJsonObject &split) {
                const auto task = tasks.value(target["run"].toString());
                QJsonArray readers;
                for (const auto &reader : openViewers({{}, {}, task, target, {}}, windows.value(task)))
                    readers.append(QString::number(reader.number));
                QJsonObject member{{"task", task}, {"target", target}, {"viewers", readers},
                                   {"view", page ? page->placementSnapshot(target) : QJsonValue::Null}};
                if (!split.isEmpty()) {
                    member["anchor"] = split["anchor"];
                    member["side"] = split["side"];
                    const int index = members.size() - 1;
                    const auto fork = forkId(split, index);
                    const auto &extent = extents.at(index);
                    member["fork"] = fork;
                    member["anchorPanes"] = extent.anchor.count;
                    member["incomingPanes"] = extent.incoming.count;
                    member["weights"] = page ? page->dividerWeights(fork) : QJsonValue::Null;
                    member["visibleDivider"] = page ? page->visibleDivider(fork) : QJsonValue::Null;
                    if (page && page->fixedDivider(fork)) member["fixedDivider"] = true;
                }
                members.append(member);
            };
            append(tab["root"].toObject(), {});
            for (const auto &branch : branches) {
                const auto split = branch.toObject();
                append(split["target"].toObject(), split);
            }
            entry["panes"] = members;
            tabs.append(entry);
        }
        return {{"version", 1}, {"window", windowId}, {"instance", layout["instance"]}, {"layoutRevision", revision},
                {"readOnly", readOnly}, {"selectedSpace", currentSpace}, {"selectedTab", active() ? QJsonValue(active()->id) : QJsonValue::Null},
                {"spaces", spaces}, {"tabs", tabs}};
    }

    struct TaskReview {
        const char *id, *name, *title, *detail;
    };
    static constexpr TaskReview focusReview{"recovery.focus", "recoveryFocus", "Recovery focus…",
        "Remember this pane and optional reading position on this device. No terminal text is saved."};
    static constexpr TaskReview folderReview{"recovery.folder", "reviewRecoveryFolder", "Recovery folder…",
        "Inspect a saved folder or review the leader’s current directory. No new shell or file copy."};
    static constexpr TaskReview textReview{"recovery.text", "saveTerminalText", "Save terminal text…",
        "Preview the screen and recent history for a private encrypted snapshot. May include drafts and secrets."};

    void commands(QDialog *dialog)
    {
        QList<DeskCommand> items;
        const auto space = currentSpace;
        const auto layout = snapshot["layout"].toObject();
        const auto ticket = active() ? locate(layout, active()->current) : Ticket{};
        const auto current = [this, ticket, space] { return currentTarget(space, ticket); };
        const auto add = [&](QPushButton *button, const QString &id, const QString &detail,
                             bool bindable = false) {
            if (!button)
                return;
            items.append({id, button->text(), detail, fence.keys->shortcut(id), button->isEnabled(), bindable,
                          [this, current, button, offered = historyRevision] {
                if (!current()) return;
                // Both palette layers have accepted. The physical rail may
                // still be waiting for its window to regain activation.
                if (!historyButton(button)) button->click();
                else if (offered == historyRevision) followHistory(button);
            }});
        };
        add(activity, "activity", "Filter local program exits and open output. No input control is requested.");
        items.append({"completed", "Completed turns", "Inbox · Inspect reported terminal turn results across spaces. Opening a result marks it read on this device.",
                      {}, !layout.isEmpty(), false, [this, current, owner = layout["instance"].toObject()] {
            if (current()) showCompleted(pages->window(), owner);
        }});
        add(operations, "operations", "Review pending operations and saved reminders without retrying them.");
        items.append({"resources", "Compare task resources", "Sample process counts, CPU time, estimated memory and retention across this keeper’s tasks.",
                      {}, !layout.isEmpty(), false, [this, current, owner = layout["instance"].toObject()] {
            if (current())
                showResourceOverview(pages->window(), owner);
        }});
        items.append({"describe", "Show operation", "Inspect live capabilities and copy scoped read-only examples. No operation runs.",
                      {}, !layout.isEmpty(), false, [this, current, ticket, space, owner = layout["instance"].toObject()] {
            if (!current()) return;
            auto origin = ticket;
            origin.space = space;
            showOperation(pages->window(), owner, origin, fence.keys->listKeys("palette"),
                          {windowId, [self = QPointer(this), current, owner](const QString &revision) {
                if (!self || !current() || self->snapshot["layout"].toObject()["instance"] != owner) return QJsonObject{};
                return self->windowMap(revision);
            }});
        }});
        add(create, "tab.picker", "Choose a Host shell or show a task view. Opening the picker starts nothing.", true);
        add(allTabs, "tab.all", "Search tabs across local spaces and preview a matching pane before jumping.", true);
        items.append({"tab.folder", "New tab in folder", "Review the current pane’s working directory or choose another folder and optional memory limits for a Host shell.",
                      {}, create->isEnabled() && !readOnly, false, [this, layout, ticket, space] {
            chooseFolder(layout, space, ticket);
        }});
        const auto linked = linkedPreview(current);
        items.append({"map", "Import map", "Preview a Session Map or focus a saved local bookmark without starting a program.",
                      {}, !layout.isEmpty(), false, [this, current, ticket, space, linked, owner = layout["instance"].toObject()] {
            auto origin = ticket;
            origin.space = space;
            if (!current()) return;
            showSessionMap(pages->window(), owner, origin, !readOnly && !storageBlocked, mapFor(origin),
                [this, current](MapReading point) {
                    if (current()) {
                        Visit destination{point.destination, filter};
                        destination.map = std::move(point);
                        travel(destination, Direction::Jump);
                    } else {
                        notice->setText("The original desk changed. Review the bookmark again.");
                        notice->show();
                    }
                }, linked, referenceLog());
        }});
        items.append({"programs.available", "Available programs", "Check local executable paths and integration levels without starting a program.",
                      {}, !layout.isEmpty(), false, [this, current, owner = layout["instance"].toObject()] {
            if (current()) showPrograms(pages->window(), owner);
        }});
        items.append({"gents.read", "Gents sessions", "Work · Inspect an existing local session and its pending queue. No messages sent.",
                      {}, !layout.isEmpty(), false, [this, current, ticket, linked, owner = layout["instance"].toObject()] {
            if (current())
                showGents(pages->window(), owner, {}, !readOnly && !storageBlocked, &ticket, linked, referenceLog());
        }});
        items.append({"gents.gather", "Gather pinned sessions", "Compare all pins in this window across projects, including filtered pins. Read only. Pin sessions under Agents first.",
                      {}, !layout.isEmpty() && sections->hasPins(), false, [this, current, linked, owner = layout["instance"].toObject()] {
            if (current()) sections->gather(owner, linked, false);
        }});
        const auto agent = [&](const QString &id, const QString &title) {
            const auto pin = sections->destination(id);
            const auto detail = pin.isValid() ? pin.data().toString().replace('\n', " · ") + " · Focus only. Enter checks the session." :
                                                QString("No visible pin at this position. Check Agents and the Needs you filter.");
            items.append({id, title, detail, fence.keys->shortcut(id), pin.isValid(), true,
                          [this, current, id, pin, revision = sections->orderRevision()] {
                if (!current()) return;
                if (revision != sections->orderRevision() || !pin.isValid() || sections->destination(id) != pin) {
                    notice->setText("Agent order changed. Open Actions again to choose a pin.");
                    notice->show();
                    return;
                }
                focusAgent(pin);
            }});
        };
        agent("agent.next", "Next pinned agent");
        agent("agent.previous", "Previous pinned agent");
        for (int n = 1; n <= 9; ++n)
            agent(QString("agent.%1").arg(n), QString("Focus pinned agent %1").arg(n));
        items.append({"gents.inbox", "Question Inbox", "Work · Check open questions across all local Gents sessions. Metadata only.",
                      {}, !layout.isEmpty(), false, [this, current, linked, owner = layout["instance"].toObject()] {
            if (current())
                showGentsInbox(pages->window(), owner, linked);
        }});
        items.append({"attention.next", "Oldest active question", "Check local Gents metadata and select the first question not snoozed on this device. No private text opened.",
                      fence.keys->shortcut("attention.next"), !layout.isEmpty(), true, [this, current, linked, owner = layout["instance"].toObject()] {
            if (current()) showGentsInbox(pages->window(), owner, linked, InboxSelection::OldestActive);
        }});
        for (const auto &review : {focusReview, folderReview, textReview}) {
            const QPointer<QAction> action = active() ? active()->button->findChild<QAction *>(review.name) : nullptr;
            items.append({review.id, review.title, review.detail, {}, action && action->isEnabled() && !ticket.task.isEmpty(), false,
                          [current, action] { if (current() && action && action->isEnabled()) action->trigger(); }});
        }
        add(projects, "projects", "Review local projects and their roots without starting a program.");
        add(focusToggle, "focus", "Toggle this window’s read-only desk of existing Gents session links. No launch or control change.");
        add(files, "files.open", "Toggle Files for the pinned or active project. Read private text only by explicit selection.", true);
        add(changes, "review.open", "Toggle working files and staged changes for the pinned or active project.", true);
        add(settings, "settings.open", "Inspect the local profile, shortcuts and proposed changes.", true);
        if (guide)
            items.append({"guide", "Guided setup", "Resume or replay the local example. No commands, launches or profile changes.",
                          {}, true, false, [this, current] {
                if (current()) guide->openGuide(pages->window());
            }});
        items.append({"keyboard.help", "Shortcut help", "Filter the shortcuts active in this window or check a key without running it.",
                      fence.keys->shortcut("keyboard.help"), !fence.keys->installedKeys().isEmpty(), true, [this, current] {
            if (current()) openShortcutHelp(pages->window(), fence.keys->installedKeys(), safeKeys);
        }});
        items.append({"keyboard.recover", safeKeys ? "Restore profile shortcuts" : "Use built-in shortcuts",
                      "Switch terminal and list shortcuts for this window only. The saved profile is unchanged.",
                      {}, !(safeKeys ? profileKeys : builtins).isEmpty(), false, [this, current, enable = !safeKeys] {
            if (current()) useBuiltins(enable);
        }});
        add(addSpace, "space.new", "Choose a space name and review its startup before creation.");
        items.append({"space.rename", "Rename space", "Change the active space name for all windows. Home has a fixed name.",
                      {}, addSpace->isEnabled() && space != layout["space"].toString(), false, [this, layout, space, current] {
            if (current()) reviewRename(layout, space);
        }});
        add(move, "tab.move", "Choose a destination and review moving this tab on the same machine.");
        add(park, "tab.close", "Review the whole tab and choose a hold. This does not end the jobs.", true);
        if (hasHolds)
            add(parked, "parked", "Inspect parked tabs and review deadlines across local spaces.");
        add(last, "task.last", "Return to the preceding task in this window.", true);
        items.append({"task.switch", "Switch task", "Preview open tasks across local spaces. Keeps your regular Search filter.",
                      fence.keys->shortcut("task.switch"), search->isEnabled(), true, [this, current] {
            if (current()) switchTask();
        }});
        if (const auto project = boundProject(layout, ticket); !project.isEmpty()) {
            items.append({"project.switch", "Switch task in this project", "Open tasks across local spaces · Project " + project,
                          {}, search->isEnabled(), false, [this, current, project] {
                if (current()) switchTask(project);
            }});
        }
        const auto buttons = strip.ordered();
        const auto selectedTab = active() ? buttons.indexOf(active()->button) : -1;
        QHash<QString, QString> tabPanes;
        const auto offerPane = [&](const QString &id, const QString &title) {
            auto *leaf = active() && focusDesk->isHidden() ? active()->paneStep(id) : nullptr;
            const auto pane = leaf ? leaf->objectName() : QString{};
            tabPanes.insert(id, pane);
            const auto missing = id == "pane.last" ? "No previous pane available in this tab." : "No other unminimized pane in this tab.";
            const auto detail = leaf ? "Pane " + pane + " · This window only. Keep zoom and input ownership." : QString(missing);
            items.append({id, title, detail, fence.keys->shortcut(id), bool(leaf), true, [this, current, layout, id, pane] {
                if (current()) travel({locate(layout, pane), filter}, Direction::Pane, id);
            }});
        };
        offerPane("pane.last", "Last pane in this tab");
        offerPane("pane.next", "Next pane in this tab");
        offerPane("pane.previous", "Previous pane in this tab");
        const auto offerTab = [&](const QString &step, const QString &title) {
            const auto id = "tab." + step;
            auto *prior = step == "recent" ? recentTab() : nullptr;
            const int index = step == "recent" ? (prior ? buttons.indexOf(prior->button) : -1) :
                                                stripDestination(step, selectedTab, buttons.size());
            auto *button = buttons.value(index);
            const auto pane = button ? byId.value(button->id)->current : QString();
            tabPanes.insert(id, pane);
            const auto detail = !button ? (step == "recent" ? QString("No previous tab with the same selected pane in this space.") :
                                                               QString("No open tab at this position in this space.")) :
                (index == selectedTab ? QString("Already on this tab") : QString("This window · No input request")) +
                QString(" · Tab %1 of %2 · ").arg(index + 1).arg(buttons.size()) + button->fullTitle() + "\nPane " + pane;
            items.append({id, title, detail, fence.keys->shortcut(id), button && index != selectedTab, true,
                          [this, current, pane, step, cut = revision] {
                if (!current()) return;
                if (cut != revision || !atStripPosition(step, pane)) {
                    showTabChange();
                    return;
                }
                travel({locate(snapshot["layout"].toObject(), pane), filter}, Direction::Cycle, step);
            }});
        };
        offerTab("next", "Next tab");
        offerTab("previous", "Previous tab");
        offerTab("last", "Last tab in this space");
        offerTab("recent", "Last visited tab in this space");
        for (int i = 1; i <= 9; ++i)
            offerTab(QString::number(i), QString("Open tab at position %1").arg(i));
        const auto order = taskOrder(layout, ticket.pane(), 9);
        const auto offerTask = [&](const QString &id, const QString &title, const QString &pane) {
            const bool selected = !pane.isEmpty() && pane == ticket.pane();
            const auto detail = selected ? QString("Already on this task · Pane ") + pane :
                pane.isEmpty() ? (taskPosition(id) ? QString("No open task at this position from here.") :
                                                    QString("No other open task from this location.")) :
                "Across local spaces in shared layout order · Pane " + pane + " · No input request";
            items.append({id, title, detail, fence.keys->shortcut(id), !pane.isEmpty() && !selected, true,
                          [this, current, pane, cut = revision] {
                if (current() && cut == revision) visitTask(pane);
            }});
        };
        offerTask("task.next", "Next open task", order.next);
        offerTask("task.previous", "Previous open task", order.previous);
        for (int i = 0; i < int(order.positions.size()); ++i) {
            const auto number = QString::number(i + 1);
            offerTask("task." + number, "Open task at position " + number, order.positions[i]);
        }
        add(back, "navigation.back", "Return to the previous location in this window.", true);
        add(forward, "navigation.forward", "Revisit the next location in this window.", true);
        add(reload, "refresh", "Reconnect the original desk and refresh the local profile. No job is restarted.", true);
        items.append({"tab.panes", "Preview tab panes", "Search the open panes in this tab. Choose a pane to inspect before jumping.",
                      fence.keys->shortcut("tab.panes"), bool(active()), true, [this, current, id = ticket.tab] {
            if (current()) previewTab(id);
        }});
        items.append({"tab.rename", "Rename tab", "Edit this window’s label and icon. Clear the name to use the pane alias or program title.",
                      fence.keys->shortcut("tab.rename"), bool(active()), true, [this, current] {
            if (current() && active())
                active()->renameTab();
        }});
        if (active()) {
            if (auto *stop = active()->stopAction()) {
                items.append({"run.stop", stop->text(), "Review a request to stop just this job. Its pane stays open.",
                              {}, stop->isEnabled(), false, [current, stop = QPointer<QAction>(stop)] {
                    if (current() && stop && stop->isEnabled())
                        stop->trigger();
                }});
            }
            for (const auto &[id, action, detail] : active()->paneCommands()) {
                if (!action)
                    continue;
                items.append({id, action->text(), detail, fence.keys->shortcut(id),
                              action->isEnabled(), true, [current, action = QPointer<QAction>(action)] {
                    if (current() && action && action->isEnabled())
                        action->trigger();
                }});
            }
        }
        for (const auto &side : {QString("left"), QString("right"), QString("above"), QString("below"), QString("window")}) {
            const auto id = "split." + (side == "above" ? QString("up") : side == "below" ? QString("down") : side);
            const auto detail = !hostAllowed ? QString("Move an existing pane from another tab in this space and project. Host launches unavailable.") :
                                side == "window" ? QString("Preview a floating pane and its shared dock position. Nothing starts until confirmed.") :
                                "Preview a new or existing pane " + side + " of this pane. Nothing starts until confirmed.";
            items.append({id, "Split " + side, detail,
                          fence.keys->shortcut(id), split->isEnabled(), true, [this, current, side] {
                if (current() && split->isEnabled())
                    placement(side);
            }});
        }
        const auto best = split->isEnabled() ? active()->bestSplit() : QString();
        const auto fit = best.isEmpty() ? QString("No split available here.") :
            "Preview " + best + " based on room in this pane’s docked position. " +
                (hostAllowed ? "Nothing starts until confirmed." : "Move an existing pane only. Host launches unavailable.");
        items.append({"split.best", "Split best fit", fit, fence.keys->shortcut("split.best"), !best.isEmpty(), true,
                      [this, current, best] {
            if (current() && split->isEnabled() && !best.isEmpty()) placement(best);
        }});
        SettingsRoute route;
        if (settings)
            route = [this](QWidget *parent, const QString &key, const QString &action) { profile(parent, key, action); };
        const auto context = "Local · " + rows.value(space)->data(Qt::UserRole + 1).toString() +
            (ticket.tab.isEmpty() ? QString(" · No active pane") : "\nTab " + ticket.tab + " · Pane " + ticket.pane());
        // Pin history destinations when opening the palette. A later desk
        // refresh must not substitute another task while Explain is visible.
        const auto *previous = previousTask();
        auto explain = [layout, ticket, space, order, best, tabPanes = std::move(tabPanes), observer = readOnly, last = previous ? previous->ticket : Ticket{},
                        inspectorPin = panel ? panel->pinnedProject() : QString{}, host = hostAllowed,
                        back = past.isEmpty() ? Ticket{} : past.last().ticket,
                        forward = future.isEmpty() ? Ticket{} : future.last().ticket]
                       (QWidget *parent, const DeskCommand &command, bool setting) {
            auto target = ticket;
            target.space = space;
            QString project;
            if (!setting) {
                const auto &id = command.id;
                const Ticket *destination = id == "task.last" ? &last : id == "navigation.back" ? &back :
                                            id == "navigation.forward" ? &forward : nullptr;
                const int position = taskPosition(id);
                if (const auto it = tabPanes.constFind(id); it != tabPanes.cend()) {
                    target = command.available ? locate(layout, it.value()) : Ticket{};
                } else if (position || id == "task.next" || id == "task.previous") {
                    target = command.available ? locate(layout, order.destination(id, position)) : Ticket{};
                } else if (destination) {
                    target = *destination;
                    if (!target.task.isEmpty()) {
                        const auto now = locate(layout, target.pane());
                        if (now.target == target.target && now.task == target.task) {
                            target = now;
                        } else {
                            for (const auto &v : layout["closed"].toArray()) {
                                const auto removed = v.toObject();
                                if (removed["target"] != target.target)
                                    continue;
                                target.space = removed["space"].toString();
                                target.tab = removed["tab"].toString();
                                target.revision = removed["revision"].toString();
                                break;
                            }
                        }
                    }
                } else if (id.startsWith("split.") || id == "review.open" || id == "files.open" || id == "project.switch") {
                    project = boundProject(layout, target);
                }
            }
            // Pin the recommendation from Actions, even across a window resize.
            const auto incoming = command.id == "split.best" ? best :
                command.id.startsWith("split.") ? splitSide(command.id) : QString();
            explainCommand(parent, command, setting, {layout["instance"].toObject(), layout["revision"].toString(),
                                                       target, project, observer, inspectorPin, host, incoming});
        };
        openPalette(dialog, fence.keys->installedKeys(), context, std::move(items), recentCommands,
                    std::move(route), std::move(explain));
    }

    void allowHost(bool allowed)
    {
        if (hostAllowed != allowed) {
            hostAllowed = allowed;
            updateLauncher();
            if (ready)
                controls();
        }
    }

    void applyDesktop(const QJsonObject &data, bool verified = true)
    {
        allowHost(verified && !data["profileRejected"].toBool() && data["hostAllowed"].toBool());
        delivery->configure(data["questionDelivery"].toObject());
        applyPresentation(data["tabStyle"].toString(), data["tabWheel"].toString(), data["keyboard"].toObject(),
                          data["appearance"].toObject(), data["tabDisplay"].toObject());
    }

    void applyPresentation(const QString &style, const QString &wheel, const QJsonObject &keyboard,
                           const QJsonObject &appearance, const QJsonObject &display)
    {
        ++styleRevision;
        activeLook = appearance;
        const auto priorOrder = activeTabs["sort"].toString();
        activeTabs = resolvedTabs(style, wheel, display);
        sections->setView(activeTabs["agents"].toString());
        strip.setDisplay(activeTabs["tab_wheel"].toString(), activeTabs);
        spaceStatus->setOrder(activeTabs["status_order"].toArray());
        updateViewStatus();
        profileKeys = keyboard;
        restoreKeys->setEnabled(!profileKeys.isEmpty());
        if (!safeKeys) fence.keys->install(profileKeys);
        launcherKeys();
        historyHelp();
        if (guide) guide->shortcutsChanged();
        profileWarning->hide();
        const bool recolor = strip.applyAppearance(appearance);
        const bool next = style == "detailed_maps";
        const bool reordered = priorOrder != activeTabs["sort"].toString();
        if (recolor || next != detailed) {
            detailed = next;
            for (auto *page : std::as_const(byId))
                page->setDetailed(detailed, recolor);
        } else if (!reordered) return;
        updateRail(reordered);
    }

    void allocate(const QStringList &placement, const SplitPlan &plan = {}, const QByteArray &body = {},
                  TabDelivery delivery = TabDelivery::Enter)
    {
        const auto layout = snapshot["layout"].toObject();
        const auto owner = layout["instance"].toObject();
        run(QStringList{"allocate", "--announce", owner["boot"].toString(), owner["keeper"].toString(),
                        currentSpace, layout["revision"].toString()} + placement, {}, 0, {}, false, {}, {},
                        {{}, plan, false, !body.isEmpty(), delivery == TabDelivery::Background ? currentSpace : QString()}, {}, {}, body);
    }

    void placement(const QString &selected)
    {
        auto *page = active();
        if (!page || page->collapsed() || fence.composing)
            return;
        const auto layout = snapshot["layout"].toObject();
        const auto target = locate(layout, page->current);
        const auto project = page->projectId;
        QList<SplitSource> existing;
        for (const auto &value : layout["tabs"].toArray()) {
            const auto tab = value.toObject();
            const auto id = tab["id"].toString();
            const auto *source = byId.value(id);
            if (!source || !source->canSendTo(page)) continue;
            const auto branches = tab["splits"].toArray();
            const auto label = source->button->fullTitle();
            existing.append({id, paneId(tab["root"]), label});
            for (const auto &branch : branches)
                existing.append({id, paneId(branch.toObject()["target"]), label});
        }
        const auto best = page->bestSplit();
        page->placement = chooseSplit(page, rows.value(currentSpace)->data(Qt::UserRole + 1).toString(),
                    target, hostAllowed, project, best,
                    [page, best](const QString &side, int percent) {
                        return page->preview(side == "window" ? best : side, percent, side == "window");
                    }, existing,
                    [this, page, layout, target, project](const SplitPlan &plan, const SplitSource &source, SplitTool tool) {
            if (!source.tab.isEmpty()) {
                reviewTransfer(source.tab, source.pane, page->id, plan);
                return;
            }
            const auto current = [this, page = QPointer<Page>(page), layout, target] {
                const auto now = snapshot["layout"].toObject();
                if (page && page == active() && hostAllowed && split->isEnabled() && !fence.composing &&
                    currentSpace == target.space && page->id == target.tab && page->revision == target.revision &&
                    now["instance"] == layout["instance"] && now["revision"] == layout["revision"] &&
                    locate(now, page->current) == target)
                    return true;
                notice->setText("The original desk changed. Review the split again. Nothing started.");
                notice->show();
                return false;
            };
            if (!current())
                return;
            if (tool == SplitTool::Shell) {
                allocate({plan.anchor, plan.side, target.revision}, plan);
            } else if (tool == SplitTool::Folder) {
                page->placement = newPaneInFolder(page, layout, target, plan, project, [this, current, plan](QStringList proposal, TabDelivery delivery) {
                    if (current()) allocate(proposal, plan, {}, delivery);
                });
            } else {
                const ProgramSplit destination{{{"tab", target.tab}, {"anchor", target.target}, {"side", plan.side}, {"expected", target.revision}},
                                               project, plan.percent, plan.floating};
                page->placement = chooseProgram(pages->window(), layout, target.space, false,
                    [this, current, plan](QString operation, QString review, QByteArray body, TabDelivery delivery) {
                        if (current() && delivery == TabDelivery::Enter)
                            allocate({"--program", operation, "--review", review}, plan, body);
                    }, tool == SplitTool::Agent ? &agentChoices : nullptr, destination);
                connect(page->placement, &QDialog::rejected, page, [page] { page->setFocus(); });
            }
        }, selected == "best" ? best : selected, *fence.keys, page->autoBalance);
    }

    void reviewTransfer(const QString &id, const QString &pane, const QString &destination, const SplitPlan &plan = {})
    {
        auto *page = byId.value(id);
        auto *receiver = byId.value(destination);
        if (!page || !page->transferPane || page->movesLocked || fence.composing || busy || readOnly || storageBlocked ||
            !page->members().contains(pane) || (!destination.isEmpty() && (!receiver || !page->canSendTo(receiver))))
            return;
        QPointer<QDialog> stage;
        if (!plan.anchor.isEmpty()) {
            if (receiver != active() || receiver->current != plan.anchor || !receiver->placement ||
                (page->button->pinned && page->members().size() == 1))
                return;
            stage = receiver->placement;
        } else if (!page->transferPane->isEnabled()) {
            return;
        }
        const auto layout = snapshot["layout"].toObject();
        QList<TransferTab> destinations;
        for (const auto &value : layout["tabs"].toArray()) {
            const auto *other = byId.value(value.toObject()["id"].toString());
            if (other && page->canSendTo(other))
                destinations.append({other->id, other->button->fullTitle()});
        }
        auto *review = reviewPaneTransfer(stage ? stage.data() : page->window(), layout,
            id, pane, destination, destinations, [this, destination, pane, plan](const QJsonObject &tab, const QString &focus) {
                if (!plan.anchor.isEmpty() && tab["id"] == destination && focus == pane)
                    return byId.value(destination)->preview(plan.side, plan.percent, plan.floating);
                return Page::diagram(pages->window()->palette(), tab, true, byId.value(tab["id"].toString()),
                                     focus, {}, QSize(188, 100));
            }, [this, stage, plan, id](const PaneTransfer &change) {
                if (busy || readOnly || storageBlocked || fence.composing || (!plan.anchor.isEmpty() && !stage))
                    return;
                if (stage && !acceptLayer(stage)) return;
                const auto *source = byId.value(id);
                const auto *dest = byId.value(change.after["destination"].toObject()["id"].toString());
                if (!source || source->movesLocked || (change.request["destination"].toObject().contains("beside") &&
                    (!dest || !source->canSendTo(dest)))) return;
                run(change.args, change.request["pane"].toString(), visit, {}, false, {}, {}, {{}, plan}, change);
            }, plan);
        if (stage)
            connect(stage, &QDialog::rejected, review, &QDialog::reject);
    }

    void reviewLayout(Page *page)
    {
        if (!page || !page->rearrange->isEnabled() || fence.composing)
            return;
        page->button->click();
        page->review("rotate");
    }

    void commitArrangement(const QStringList &args)
    {
        if (busy || storageBlocked || readOnly || fence.composing || !active() ||
            active()->movesLocked || active()->id != args[1] || active()->revision != args[2])
            return;
        run(args);
    }

    void updateNavigation()
    {
        const bool hidden = folded || compact;
        if (hidden && rail->isAncestorOf(QApplication::focusWidget()))
            toggle->setFocus();
        rail->setVisible(!hidden);
        compactPlace->setVisible(hidden);
        toggle->setText(hidden != rail->isRightToLeft() ? "›" : "‹");
        const QString name = hidden ? "Show workspace navigation" : "Hide workspace navigation";
        toggle->setAccessibleName(name);
        toggle->setToolTip(name + " · F6 then S");
    }

    void focusAgent(const QPersistentModelIndex &pin)
    {
        if (rail->isHidden()) {
            folded = compact = false;
            updateNavigation();
        }
        sections->reveal(pin);
    }

    bool dispatch(const QString &command)
    {
        auto *focus = QApplication::focusWidget();
        if (!focus || interacting()) return false;
        const bool fromTerminal = active() && active()->isAncestorOf(focus);
        if (command.startsWith("agent.")) {
            const auto pin = sections->destination(command);
            if (!pin.isValid()) return false;
            focusAgent(pin);
            return true;
        }
        if (command == "files.open" || command == "review.open") {
            auto *button = command == "files.open" ? files : changes;
            if (!button->isEnabled()) return false;
            if (fromTerminal) {
                button->click();
            } else if (panel && panel->isAncestorOf(focus)) {
                // Switching pages can destroy the key receiver. A return to
                // that same widget before delivery is a different visit.
                QTimer::singleShot(0, focus, [this, focus, button, intent = inspectorIntent, issued = visit] {
                    if (intent == inspectorIntent && issued == visit && focus->hasFocus() && !interacting())
                        button->click();
                });
            } else return false;
            return true;
        }
        if (command == "tab.picker" || command == "tab.all") {
            auto *button = command == "tab.picker" ? create : allTabs;
            if (!button->isEnabled()) return false;
            button->click();
            return true;
        }
        if (!fromTerminal) return false;
        if (command == "keyboard.help") {
            openShortcutHelp(pages->window(), fence.keys->installedKeys(), safeKeys);
            return true;
        }
        if (command == "task.switch") {
            if (!search->isEnabled()) return false;
            switchTask();
            return true;
        }
        const int position = taskPosition(command);
        if (position || command == "task.next" || command == "task.previous") {
            if (busy) return false;
            const auto order = taskOrder(snapshot["layout"].toObject(), active()->current, position);
            const auto &pane = order.destination(command, position);
            return !pane.isEmpty() && (pane == active()->current || visitTask(pane));
        }
        if (command == "attention.next") {
            const auto layout = snapshot["layout"].toObject();
            if (busy || layout.isEmpty()) return false;
            const auto ticket = locate(layout, active()->current);
            if (ticket.task.isEmpty()) return false;
            showGentsInbox(pages->window(), layout["instance"].toObject(), linkedPreview([this, ticket] {
                return currentTarget(ticket.space, ticket);
            }), InboxSelection::OldestActive);
            return true;
        }
        if (command.startsWith("split.") && split->isEnabled()) {
            placement(splitSide(command));
            return true;
        }
        if (command.startsWith("pane.")) {
            for (const auto &item : active()->paneCommands()) {
                if (command != QLatin1String(item.id))
                    continue;
                if (!item.action || !item.action->isEnabled())
                    return false;
                item.action->trigger();
                return true;
            }
        }
        if (command == "tab.panes") {
            previewTab(active()->id);
            return true;
        }
        if (command == "tab.rename") {
            active()->renameTab();
            return true;
        }
        if (command == "tab.new") {
            if (!create->isEnabled()) return false;
            allocate({});
            return true;
        }
        if (command == "tab.close") {
            if (!park->isEnabled()) return false;
            park->click();
            return true;
        }
        if (command == "tab.recent") {
            auto *page = recentTab();
            return !busy && page && visitTask(page->current, "recent");
        }
        if (command.startsWith("tab."))
            return strip.navigate(command.mid(4));
        if (command == "sidebar.toggle") {
            toggle->click();
            return true;
        }
        auto *button = command == "palette" ? search : command == "settings.open" ? settings :
                       command == "refresh" ? reload :
                       command == "navigation.back" ? back : command == "navigation.forward" ? forward :
                       command == "task.last" ? last : nullptr;
        if (!button)
            return active()->arrange(command);
        if (!button->isEnabled())
            return false;
        // An explicit shortcut doesn't require an expanded rail.
        if (historyButton(button) && !button->isVisible()) followHistory(button);
        else button->click();
        return true;
    }

    bool historyButton(QPushButton *button) const { return button == back || button == forward || button == last; }

    void followHistory(QPushButton *button)
    {
        if (!button->isEnabled() || fence.composing || QApplication::activeModalWidget() || QApplication::activePopupWidget()) return;
        if (button == back) travel(past.last(), Direction::Back);
        else if (button == forward) travel(future.last(), Direction::Forward);
        else if (const auto *previous = previousTask()) travel(*previous, Direction::Recent);
    }

    void historyChanged()
    {
        ++historyRevision;
        historyPress.cancel();
        cancelSwipe();
    }

    bool interacting(bool membershipOnly = false) const
    {
        // Keep drop destinations current and revoke a divider capture or
        // held launcher before release if its layout was superseded.
        const auto held = QApplication::mouseButtons();
        const bool passive = membershipOnly && held == Qt::LeftButton &&
                             (strip.pointing() || list->pointing() || dividerCaptured(active()) || snapshot.contains("interrupted"));
        return fence.composing || QApplication::activeModalWidget() || QApplication::activePopupWidget() ||
               (held && !passive);
    }

    void reconcile()
    {
        if (busy || interacting(true)) {
            refresh.start(100);
            return;
        }
        run({"tabs"}, {}, 0, {}, true);
    }

    void invalidateCounts()
    {
        countsCurrent = false;
        shelfClock.stop();
        spaceStatus->setCounts(std::nullopt);
        parked->setText("Parked · Check holds");
        parked->setAccessibleName(parked->text());
        parked->setToolTip("Refresh to check parked tabs and deadlines.");
        actions->shelf(parked, hasHolds);
    }

    void pauseUpdates()
    {
        layoutOffline = true;
        invalidateCounts();
        followInspector();
        notice->setText("Live layout updates paused. Refresh to reconnect. No jobs were restarted.");
        notice->show();
    }

    void watch()
    {
        watcher.arm(keeper, revision, snapshot["unavailable"].toArray().size(), [this, armed = revision](bool changed) {
            if (!changed)
                pauseUpdates();
            else if (armed != revision)
                watch(); // An explicit refresh already advanced; compare the new cut.
            else {
                // A dialog can defer reconciliation indefinitely. Don't keep
                // advancing deadlines from a known superseded layout behind it.
                if (interacting(true) || busy) invalidateCounts();
                refresh.start(20);
            }
        });
    }
    void historyHelp()
    {
        const auto shortcut = fence.keys->shortcut("tab.all");
        QString tabsHelp = "Find tabs across local spaces";
        if (!shortcut.isEmpty()) tabsHelp += " · " + shortcut;
        allTabs->setToolTip(tabsHelp);
        allTabs->setAccessibleDescription(tabsHelp);
        for (auto *button : {back, forward}) {
            const auto keys = fence.keys->shortcut(button == back ? "navigation.back" : "navigation.forward");
            const bool right = (button == back) != rail->isRightToLeft();
            QString help = button == back ? "Previous location" : "Next location";
            if (!keys.isEmpty()) help += " · " + keys;
            help += right ? " · Swipe right over Back or Forward" : " · Swipe left over Back or Forward";
            button->setAccessibleDescription(help);
            button->setToolTip(help);
        }
    }

    void cancelSwipe()
    {
        swipeIdle.stop();
        if (armed) armed->setDown(false);
        armed = nullptr;
    }

    // Only phased pixel scrolls starting over the history controls own this
    // gesture. A tab strip, editor or terminal keeps its own horizontal scroll.
    bool historyWheel(QWheelEvent *wheel)
    {
        const auto phase = wheel->phase();
        if (phase == Qt::NoScrollPhase || wheel->modifiers() || wheel->buttons()) {
            cancelSwipe();
            return false;
        }
        if (phase == Qt::ScrollBegin) {
            cancelSwipe();
            if (busy || interacting() || fence.keys->pending() || !rail->isVisible() ||
                !rail->isActiveWindow() || back->isDown() || forward->isDown()) return false;
            swipeDevice = wheel->pointingDevice();
            travelX = driftY = 0;
            swipeIdle.start();
        }
        // The tail of a settled gesture isn't new input: in particular it
        // must not supersede the in-flight location check in eventFilter.
        wheel->accept();
        if (!swipeIdle.isActive()) return true;
        if (swipeDevice != wheel->pointingDevice() || busy || interacting() || fence.keys->pending()) {
            cancelSwipe();
            return true;
        }
        if (phase == Qt::ScrollEnd) {
            auto *target = armed.data();
            cancelSwipe();
            if (target && target->isEnabled()) target->click();
            return true;
        }
        if (phase == Qt::ScrollMomentum) return true;
        swipeIdle.start();
        const auto pixels = wheel->pixelDelta();
        travelX += rail->isRightToLeft() ? -qreal(pixels.x()) : qreal(pixels.x());
        driftY += qAbs(qreal(pixels.y()));
        if (driftY > 32) {
            cancelSwipe();
            return true;
        }
        auto *next = travelX >= 80 ? back : travelX <= -80 ? forward : nullptr;
        if (next && !next->isEnabled()) next = nullptr;
        if (next != armed) {
            if (armed) armed->setDown(false);
            armed = next;
            if (armed) armed->setDown(true);
        }
        return true;
    }

    struct {
        QTimer wait;
        QElapsedTimer typing;
        QPointer<Page> page;
        QPointer<QWidget> target;
        QString revision;
        QPoint point;
    } hover;

    bool hoverAllowed() const
    {
        return ready && (!busy || (browsingAllowed && !awaitingPlacement)) && !navigationRead && !folderRead &&
               !interacting() && (!pinch || pinch->idle.hasExpired(1200)) && !swipeIdle.isActive() && !fence.keys->pending() &&
               !QApplication::keyboardModifiers() && (!hover.typing.isValid() || hover.typing.hasExpired(500));
    }

    // Observe the window event before Qt routes it to a widget. Enabling
    // terminal mouse tracking just for hover would interfere with TUIs.
    void pointerMoved(QMouseEvent *move)
    {
        auto *page = active();
        if (!page || !page->pointerFocus || move->buttons() || move->modifiers() ||
            move->source() != Qt::MouseEventNotSynthesized || !hoverAllowed()) {
            hover.wait.stop();
            return;
        }
        hover.point = move->position().toPoint();
        auto *next = page->hoverTarget(hover.point);
        if (!next) return hover.wait.stop();
        if (hover.wait.isActive() && hover.target == next && hover.page == page && hover.revision == page->revision) return;
        hover.page = page;
        hover.target = next;
        hover.revision = page->revision;
        hover.wait.start();
    }

    struct Pinch {
        QPointer<Page> page;
        QPointer<QPlainTextEdit> screen;
        const QPointingDevice *device;
        QString revision;
        bool zoomed;
        qreal scale = 1;
        QElapsedTimer idle;
    };
    std::optional<Pinch> pinch;

    bool pinchZoom(QWidget *target, QNativeGestureEvent *gesture)
    {
        const auto kind = gesture->gestureType();
        if (kind == Qt::BeginNativeGesture) pinch.reset();
        auto *page = active();
        auto *screen = qobject_cast<QPlainTextEdit *>(QApplication::focusWidget());
        if (!page || !screen || screen->viewport() != target || !page->focusProxy() ||
            page->focusProxy()->focusProxy() != screen || !screen->isVisible() || !page->isActiveWindow() ||
            !page->canZoom() || !ready || (busy && (!browsingAllowed || awaitingPlacement)) || navigationRead ||
            folderRead || interacting() || fence.keys->pending() || swipeIdle.isActive() ||
            gesture->modifiers() || gesture->fingerCount() > 2 ||
            !target->rect().contains(gesture->position().toPoint())) {
            pinch.reset();
            return false;
        }
        if (kind == Qt::BeginNativeGesture) {
            pinch = Pinch{page, screen, gesture->pointingDevice(), page->revision, page->zoomed()};
        } else if (!pinch || pinch->page != page || pinch->screen != screen || pinch->revision != page->revision ||
                   pinch->device != gesture->pointingDevice() || pinch->zoomed != page->zoomed() || pinch->idle.hasExpired(1200)) {
            pinch.reset();
            return false;
        }
        gesture->accept();
        pinch->idle.start();
        // Qt reports incremental magnification, sometimes interleaved with
        // rotation. Decide once on release so reversing the gesture cancels.
        if (kind == Qt::ZoomNativeGesture) {
            pinch->scale *= 1 + gesture->value();
            if (!qIsFinite(pinch->scale) || pinch->scale <= 0) pinch.reset();
        } else if (kind == Qt::EndNativeGesture) {
            const bool change = pinch->zoomed ? pinch->scale <= 1 / 1.2 : pinch->scale >= 1.2;
            pinch.reset();
            if (change) page->toggleZoom();
        }
        return true;
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        const auto type = event->type();
        if (type == QEvent::MouseMove && object == pages->window()->windowHandle())
            pointerMoved(static_cast<QMouseEvent *>(event));
        if (type == QEvent::KeyPress || type == QEvent::KeyRelease || type == QEvent::InputMethod) {
            if (object->isWidgetType() && static_cast<QWidget *>(object)->window() == pages->window()) {
                hover.wait.stop();
                hover.typing.start();
            }
        } else if (hover.wait.isActive() && (type == QEvent::MouseButtonPress || type == QEvent::MouseButtonDblClick ||
                   type == QEvent::Wheel || type == QEvent::NativeGesture || type == QEvent::TouchBegin ||
                   type == QEvent::WindowDeactivate || type == QEvent::FocusOut ||
                   (type == QEvent::Leave && object == pages->window()->windowHandle()) ||
                   ((type == QEvent::Hide || type == QEvent::Move || type == QEvent::Resize) &&
                    (object == hover.target || object == hover.page || object == pages->window())))) hover.wait.stop();
        if (type == QEvent::NativeGesture && object->isWidgetType())
            return pinchZoom(static_cast<QWidget *>(object), static_cast<QNativeGestureEvent *>(event));
        if (pinch && (type == QEvent::MouseButtonPress || type == QEvent::MouseButtonDblClick || type == QEvent::Wheel ||
                      type == QEvent::KeyPress || type == QEvent::InputMethod || type == QEvent::TouchCancel ||
                      (type == QEvent::FocusOut && object == pinch->screen) ||
                      (type == QEvent::WindowDeactivate && object == pages->window()) ||
                      ((type == QEvent::Hide || type == QEvent::Resize || type == QEvent::Move) &&
                       pinch->screen && object == pinch->screen->viewport()))) pinch.reset();
        if (type == QEvent::MouseButtonPress || type == QEvent::MouseButtonDblClick ||
            type == QEvent::InputMethod || type == QEvent::Wheel || type == QEvent::TouchBegin ||
            (type == QEvent::KeyPress && !static_cast<QKeyEvent *>(event)->isAutoRepeat()) ||
            (type == QEvent::LayoutDirectionChange && object == rail)) historyPress.cancel();
        if (event->type() == QEvent::Wheel && (object == back || object == forward) &&
            historyWheel(static_cast<QWheelEvent *>(event))) return true;
        if (swipeIdle.isActive()) {
            const auto type = event->type();
            if (travelX && (type == QEvent::ShortcutOverride || type == QEvent::KeyPress) &&
                static_cast<QKeyEvent *>(event)->key() == Qt::Key_Escape && object == QApplication::focusWidget() &&
                QApplication::focusWidget()->window() == rail->window() && !interacting()) {
                if (type == QEvent::KeyPress) cancelSwipe();
                event->accept();
                return true;
            }
            if (type == QEvent::TouchCancel || type == QEvent::WindowDeactivate || type == QEvent::FocusOut ||
                type == QEvent::MouseButtonPress || type == QEvent::KeyPress || type == QEvent::InputMethod ||
                type == QEvent::Wheel || type == QEvent::TouchBegin || (type == QEvent::Hide && object == rail) ||
                (type == QEvent::LayoutDirectionChange && object == rail)) cancelSwipe();
        }
        if (pendingSpeech.source && ((type == QEvent::WindowActivate && qobject_cast<QWidget *>(object) &&
                                     static_cast<QWidget *>(object)->isWindow()) ||
                                    (type == QEvent::Hide && (object == pendingSpeech.source || object == pages->window())))) {
            const auto speech = std::exchange(pendingSpeech, {});
            if (type == QEvent::WindowActivate && object == pages->window() &&
                speech.intent == visit && !QApplication::activeModalWidget())
                announce(speech.source, speech.summary);
        }
        // A dismissed picker may deliver its old deactivation after the
        // launch starts. Fence an actual switch away, not that teardown.
        if (busy && awaitingPlacement && (type == QEvent::Hide || type == QEvent::WindowActivate)) {
            const auto *other = qobject_cast<QWidget *>(object);
            if (type == QEvent::Hide ? object == pages->window() :
                other && other->isWindow() && other->isVisible() && other != pages->window() &&
                !pages->window()->isAncestorOf(other))
                ++visit;
        }
        if (folderRead || navigationRead) {
            const auto cancelRead = [this] {
                delete std::exchange(folderRead, nullptr);
                cancelTravel();
            };
            if (object == pages->window() && (type == QEvent::WindowDeactivate || type == QEvent::Hide)) {
                cancelRead();
            } else if (type == QEvent::MouseButtonPress || type == QEvent::KeyPress || type == QEvent::InputMethod ||
                       type == QEvent::TouchBegin || type == QEvent::Wheel) {
                auto *widget = qobject_cast<QWidget *>(object);
                if (widget && widget->window() == pages->window()) cancelRead();
            }
        }
        if ((object == projects || object == rail) && (type == QEvent::DragEnter || type == QEvent::DragMove || type == QEvent::Drop)) {
            auto *drop = static_cast<QDropEvent *>(event);
            drop->ignore();
            if (readOnly || busy || !ready || storageBlocked || fence.composing || !projects->isEnabled() ||
                QApplication::activeModalWidget() || QApplication::activePopupWidget() || !drop->possibleActions().testFlag(Qt::CopyAction)) return true;
            const auto urls = drop->mimeData()->urls();
            if (urls.size() != 1) return true;
            const auto &url = urls.front();
            if (!url.isValid() || !url.isLocalFile() || !url.authority().isEmpty() || url.hasQuery() || url.hasFragment()) return true;
            const auto path = url.toLocalFile();
            // Never reinterpret lossy URL decoding as a different on-disk name.
            if (!path.startsWith('/') || path.contains(QChar::Null) || path.toUtf8().size() >= 4096 || QUrl::fromLocalFile(path) != url) return true;
            drop->setDropAction(Qt::CopyAction);
            drop->accept();
            if (type == QEvent::Drop) reviewDrop(path);
            return true;
        }
        if (event->type() == QEvent::LayoutDirectionChange && object == rail) {
            historyHelp();
            updateNavigation();
        }
        if (event->type() == QEvent::Resize && object == pages && launcher && !launcher->isHidden())
            launcher->setGeometry(pages->contentsRect());
        if (panel && narrow && (object == pages || object == focusDesk) &&
            (event->type() == QEvent::Resize || event->type() == QEvent::Move || event->type() == QEvent::LayoutDirectionChange) &&
            object == surface())
            panel->fitSheet(surface()->geometry());
        if ((type == QEvent::Resize || type == QEvent::LayoutRequest) && object == pages->window()) {
            // Side tabs also consume space. Measure only the non-folding
            // contents, so docking or hiding a panel cannot flip the decision.
            const auto margins = pages->window()->layout()->contentsMargins();
            const int width = pages->window()->width();
            const int room = width - margins.left() - margins.right() - body->minimumSize().width();
            const bool fold = width < 740 || room < WorkspaceRail::minimum + body->spacing();
            const bool next = fold || room < WorkspaceRail::minimum + RailWidth::inspectorMinimum + 2 * body->spacing();
            const bool changed = fold != railNarrow;
            if (changed) railNarrow = compact = fold;
            if (next != narrow) {
                narrow = next;
                if (panel) {
                    sheetOpen = !narrow || (!panel->isHidden() && !surface()->isAncestorOf(pages->window()->focusWidget()));
                    panel->place(narrow, surface()->geometry());
                    followInspector();
                }
            }
            if (changed) updateNavigation();
        }
        if (event->type() == QEvent::MouseButtonPress || event->type() == QEvent::TouchBegin ||
            event->type() == QEvent::WindowDeactivate) {
            auto *widget = qobject_cast<QWidget *>(object);
            if (widget && widget->window() == pages->window()) {
                ++inspectorIntent;
                fence.keys->cancel();
            }
        }
        if (event->type() == QEvent::ShortcutOverride || event->type() == QEvent::KeyPress ||
            event->type() == QEvent::KeyRelease || event->type() == QEvent::FocusOut ||
            event->type() == QEvent::Hide || event->type() == QEvent::InputMethod) {
            auto *widget = qobject_cast<QWidget *>(object);
            // A live page owns all its input, including literal mode and
            // output review. The empty launcher is not a terminal page.
            if (widget && widget->window() == pages->window() && (byId.isEmpty() || !pages->isAncestorOf(widget))) {
                const bool inspector = panel && panel->isAncestorOf(widget);
                if (inspector && event->type() != QEvent::KeyRelease && event->type() != QEvent::ShortcutOverride)
                    ++inspectorIntent;
                const auto scope = inspector ? KeyTable::Scope::Inspector : KeyTable::Scope::Desk;
                if ((event->type() == QEvent::FocusOut || event->type() == QEvent::Hide || !interacting()) &&
                    fence.keys->chromeEvent(widget, event, scope)) return true;
            }
        }
        // Menu dismissal and reparenting the anchor both emit focus changes.
        // Fence a late selection by a newer gesture, not by those callbacks.
        if (event->type() == QEvent::MouseButtonPress || event->type() == QEvent::KeyPress ||
            event->type() == QEvent::InputMethod || event->type() == QEvent::TouchBegin ||
            event->type() == QEvent::Wheel) {
            auto *widget = qobject_cast<QWidget *>(object);
            if (widget && widget->window() == pages->window()) {
                if (busy)
                    ++visit;
                if (event->type() == QEvent::Wheel) ++inspectorIntent;
                list->settle();
                if (widget != parked)
                    motion->dismiss();
            }
        }
        return false;
    }
    Page *active() const { return static_cast<Page *>(pages->currentWidget()); }

    void updateViewStatus()
    {
        if (spaceStatus->tracksView())
            spaceStatus->setView(active() ? active()->viewStatus() : SpaceStatus::View{});
    }
    const Visit *previousTask() const
    {
        for (const auto &point : recent)
            if (!active() || point.ticket.pane() != active()->current)
                return &point;
        return nullptr;
    }

    Page *recentTab() const
    {
        const auto pair = tabVisits.constFind(currentSpace);
        if (!active() || pair == tabVisits.cend() || pair->here.tab != active()->id) return nullptr;
        auto *page = byId.value(pair->prior.tab);
        return page && !page->collapsed() && page->current == pair->prior.pane ? page : nullptr;
    }

    void remember()
    {
        followInspector();
        if (presenting || !active()) return;
        active()->rememberPane();
        // Tab visits are per space. Neither split focus within the same tab
        // nor eviction from the global task history should discard the pair.
        auto &pair = tabVisits[currentSpace];
        if (pair.here.tab != active()->id) pair.prior = std::move(pair.here);
        pair.here = {active()->id, active()->current};
        if (!recent.isEmpty() && recent.first().ticket.pane() == active()->current)
            return;
        const auto ticket = locate(snapshot["layout"].toObject(), active()->current);
        if (ticket.task.isEmpty())
            return;
        actions->revoke();
        historyChanged();
        recent.removeIf([&](const Visit &other) { return other.ticket.task == ticket.task; });
        Visit point{ticket, filter};
        if (projectReading && projectReading->selected.target == ticket.target) point.projects = projectReading;
        if (activityReading && activityReading->selected.target == ticket.target) point.programs = activityReading;
        if (inboxReading && inboxReading->target == ticket.target) point.inbox = inboxReading;
        point.map = mapFor(ticket);
        point.shelf = shelfFor(ticket);
        recent.prepend(std::move(point));
        if (recent.size() > 64)
            recent.removeLast();
        last->setEnabled(!busy && previousTask());
    }

    void launcherKeys()
    {
        fence.keys->setLauncher(ready && byId.isEmpty(), !readOnly && !storageBlocked, hostAllowed);
    }

    void reviewSaved(const QJsonObject &target)
    {
        if (prior.isEmpty() || fence.composing || QApplication::activeModalWidget()) return;
        if (!target.isEmpty() && (busy || !snapshot.contains("interrupted") || !byId.isEmpty())) return;
        RecoveryLaunch launch;
        if (!storageBlocked && snapshot.contains("interrupted"))
            launch.instance = snapshot["layout"].toObject()["instance"].toObject();
        if (!readOnly && !busy && !launch.instance.isEmpty()) {
            launch.start = [this](QStringList command) {
                if (busy || storageBlocked || !snapshot.contains("interrupted")) {
                    notice->setText("Desk changed. No shell requested. Refresh to inspect it.");
                    notice->show();
                    return;
                }
                run(std::move(command));
            };
        }
        inspectRecovery(recovery->window(), prior, savedPreview(), std::move(launch), target);
    }

    void updateLauncher()
    {
        launcherKeys();
        const bool saved = ready && byId.isEmpty() && snapshot.contains("interrupted");
        coldNotice->setVisible(saved && !savedFolded && !storageBlocked);
        if (!ready || !byId.isEmpty()) {
            if (launcher)
                launcher->hide();
            return;
        }
        if (!launcher) {
            launcher = new SpaceLauncher(pages);
            const auto bind = [this](QPushButton *button, auto invoke) {
                launcher->activation.bind(button, [this, invoke] {
                    if (!busy && !fence.composing && !QApplication::activePopupWidget() && byId.isEmpty())
                        invoke();
                });
            };
            if (settings)
                bind(launcher->repair, [this] { settings->click(); });
            bind(launcher->fold, [this] {
                savedFolded = !savedFolded;
                updateLauncher();
                launcher->fold->setFocus();
                launcher->ensureWidgetVisible(launcher->fold);
            });
            bind(launcher->shell, [this] { if (create->isEnabled()) allocate({}); });
            bind(launcher->folder, [this] { chooseFolder(snapshot["layout"].toObject(), currentSpace, {}); });
            bind(launcher->scratch, [this] { createScratch(snapshot["layout"].toObject(), currentSpace, {}); });
            bind(launcher->projects, [this] { projects->click(); });
            bind(launcher->search, [this] { search->click(); });
            bind(launcher->parked, [this] { parked->click(); });
        }
        QString hint = "No open tabs";
        if (parkedHere) hint += QString(" · %1 parked here").arg(parkedHere);
        if (readOnly)
            hint += " · Read-only window";
        else if (!storageBlocked)
            hint += hostAllowed ? " · New shells run on Host" :
                "\nHost launches unavailable. Check the profile and the terminal default in Workspace.";
        if (snapshot["temporaryCount"].toInt() > 0)
            hint += "\nReview unsaved work in Temporary shells.";
        launcher->saved(saved ? prior : QJsonObject{}, savedFolded, [this](const QJsonObject &target) {
            reviewSaved(target);
        });
        launcher->display(rows.value(currentSpace)->data(Qt::UserRole + 1).toString(), hint,
                          !readOnly && !storageBlocked, hostAllowed, hasHolds);
    }

    QWidget *surface() const
    {
        if (!focusDesk->isHidden()) return focusDesk;
        return pages;
    }

    void followInspector()
    {
        if (!panel || presenting) return;
        // A workspace is bound to one keeper. A null choice is an explicit
        // close, not an invitation to copy a pinned panel from another space.
        if (!inspectorViews.contains(currentSpace)) {
            inspectorViews.insert(currentSpace, panel->pinnedProject().isEmpty() ? nullptr : inspectorChoice);
        }
        auto *choice = inspectorViews.value(currentSpace);
        const bool show = choice && (!narrow || sheetOpen);
        for (auto *button : {files, changes}) {
            actions->reflect(button, show && button == choice);
            button->setEnabled(button->isChecked() || projects->isEnabled());
        }
        auto *previous = std::exchange(inspectorChoice, choice);
        if (!show) {
            panel->hide();
            if (previous && previous != choice) panel->clear();
            return;
        }
        const auto layout = snapshot["layout"].toObject();
        const auto owner = ready && !storageBlocked && !layoutOffline ? layout["instance"].toObject() : QJsonObject{};
        const auto ticket = active() ? locate(layout, active()->current) : Ticket{};
        const auto id = !owner.isEmpty() && ticket.space == currentSpace ? boundProject(layout, ticket) : QString();
        const auto *row = rows.value(currentSpace);
        panel->follow(owner, id, row ? row->data(Qt::UserRole + 1).toString() : currentSpace, choice == files);
        // Space changes already placed focus on their destination. Never
        // simulate a header click or take focus on an automatic restore.
        panel->place(narrow, surface()->geometry());
        if (panel->isHidden()) panel->show();
    }

    void focusAvailability()
    {
        focusDesk->available(snapshot["layout"].toObject()["instance"].toObject(),
                             sections->hasPins() && ready && !busy, projects->isEnabled());
    }

    void showFocus()
    {
        cancelTravel();
        fence.keys->cancel();
        actions->reflect(focusToggle, true);
        if (focusDesk->isHidden()) {
            focusDesk->setHome(active() ? locate(snapshot["layout"].toObject(), active()->current) : Ticket{});
            pages->hide();
        }
        focusDesk->enter();
        controls();
    }

    void leaveFocus(bool restore = true)
    {
        if (focusDesk->isHidden()) return;
        actions->reflect(focusToggle, false);
        focusDesk->leaveView();
        pages->show();
        controls();
        if (!restore) return;
        // Never direct the next key to a replacement in the old slot.
        if (active() && locate(snapshot["layout"].toObject(), active()->current) == focusDesk->home()) active()->setFocus();
        else if (!active() && launcher) launcher->setFocus();
        else toggle->setFocus();
    }

    void controls()
    {
        actions->revoke();
        if (busy) {
            historyPress.cancel();
            cancelSwipe();
        }
        if (launcher)
            launcher->setEnabled(!busy);
        reload->setEnabled(!busy);
        const bool canEdit = ready && !busy && !readOnly && !storageBlocked;
        projects->setEnabled(ready && !busy && !storageBlocked);
        focusToggle->setEnabled(!focusDesk->isHidden() || (ready && !busy));
        focusAvailability();
        if (!panel || presenting) {
            files->setEnabled(files->isChecked() || projects->isEnabled());
            changes->setEnabled(changes->isChecked() || projects->isEnabled());
        } else followInspector();
        operations->setEnabled(ready && !busy);
        if (observePower) observePower->setEnabled(ready && !busy);
        reviewReminders->setEnabled(operations->isEnabled());
        activity->setEnabled(ready && !busy);
        interruptions->setEnabled(ready && !busy);
        temporary->setEnabled(ready && !busy);
        create->setEnabled(canEdit && hostAllowed);
        list->setEnabled(ready && (!busy || browsingAllowed));
        search->setEnabled(ready && (!busy || navigationRead));
        allTabs->setEnabled(ready && (!busy || navigationRead));
        back->setEnabled(ready && !busy && !past.isEmpty());
        last->setEnabled(ready && !busy && previousTask());
        forward->setEnabled(ready && !busy && !future.isEmpty());
        addSpace->setEnabled(canEdit);
        const bool home = canEdit && focusDesk->isHidden() && active();
        move->setEnabled(home && list->count() > 1);
        if (spaceDrop)
            spaceDrop->setSource(move->isEnabled() ? currentSpace : QString());
        const auto *receiver = active();
        split->setEnabled(home && !receiver->collapsed() && (hostAllowed ||
            std::any_of(byId.cbegin(), byId.cend(), [receiver](Page *source) { return source->canSendTo(receiver); })));
        const bool pinned = active() && active()->button && active()->button->pinned;
        park->setEnabled(home && !pinned);
        park->setToolTip(pinned ? "Unpin this tab before parking it · F6 then P" :
                                  "Review all terminals before parking this tab");
        parked->setEnabled(ready && !busy && hasHolds);
        const auto eligible = std::count_if(byId.cbegin(), byId.cend(), [](Page *page) {
            return page->button && !page->button->pinned;
        });
        QHash<QString, int> destinations;
        if (canEdit && byId.size() > 1)
            for (const auto *page : std::as_const(byId))
                if (!page->movesLocked) ++destinations[page->projectId];
        for (auto *page : std::as_const(byId)) {
            if (page->rearrange)
                page->enableArrangement(canEdit, destinations.value(page->projectId) > 1);
            if (page->button) {
                page->button->pin->setEnabled(!releasing.contains(page));
                if (page->button->moveLock) page->button->moveLock->setEnabled(!busy);
            }
            if (page->parkReview)
                page->parkReview->setEnabled(canEdit && !page->button->pinned);
            if (page->selectTabs)
                page->selectTabs->setEnabled(canEdit && byId.size() > 1);
            if (page->parkOthers)
                page->parkOthers->setEnabled(canEdit && eligible > (page->button->pinned ? 0 : 1));
        }
    }

    struct BranchPreview {
        QString space, tab, cut, project;
        QJsonObject owner, root;

        QString observation(const QJsonObject &reply) const
        {
            const auto unavailable = QStringLiteral("Branch unavailable");
            if (reply["instance"] != owner || reply["revision"] != cut || reply["space"] != space || reply["tab"] != tab ||
                reply["state"] != "open" || reply["eligible"].toInt() != 1 || reply["limited"].toBool(true)) return unavailable;
            const auto matches = reply["results"].toArray();
            if (matches.isEmpty()) {
                if (reply["detached"].toInt() == 1) return "Last: detached HEAD";
                if (reply["plain"].toInt() == 1) return "Last: no repository";
                return unavailable;
            }
            const auto match = matches.first().toObject();
            const auto branch = match["branch"].toString();
            if (matches.size() != 1 || match["project"] != project || branch.isEmpty()) return unavailable;
            for (const auto &task : match["tasks"].toArray()) {
                const auto member = task.toObject();
                if (member["tab"] == tab && member["space"] == space && member["target"] == root &&
                    !member["parked"].toBool(true) && !member["ended"].toBool(true))
                    return "Last: " + visibleMessage(branch);
            }
            return unavailable;
        }
    };

    void clearBranch(const QString &space)
    {
        if (checkingSpace == space) {
            delete std::exchange(branchRead, nullptr);
            checkingSpace.clear();
        }
        branchHints.remove(space);
    }

    void branchActions(QMenu *menu, const QJsonObject &layout, const QString &space, const QString &tab)
    {
        // Only the pictured tab, never the first project elsewhere in this space.
        QJsonObject root;
        if (!tab.isEmpty()) {
            for (const auto &value : layout["tabs"].toArray()) {
                const auto entry = value.toObject();
                if (entry["id"] == tab) {
                    root = entry["root"].toObject();
                    break;
                }
            }
        }
        QString project;
        if (!root.isEmpty()) {
            for (const auto &value : layout["tasks"].toArray()) {
                const auto binding = value.toObject();
                if (binding["run"] == root["run"]) {
                    project = binding["project"].toString();
                    break;
                }
            }
        }
        const BranchPreview preview{space, tab, layout["revision"].toString(), project, layout["instance"].toObject(), root};
        auto *check = menu->addAction(project.isEmpty() ? "No project in preview" :
            branchHints.contains(space) ? "Recheck preview branch" : "Check preview branch", this, [this, preview] {
            const auto now = snapshot["layout"].toObject();
            if (now["instance"] != preview.owner || now["revision"] != preview.cut ||
                RailList::previewTab(rows.value(preview.space)) != preview.tab)
                return addNotice("Space preview changed. Check the pictured tab again.");
            if (branchRead) return;
            checkingSpace = preview.space;
            branchRead = new QObject(this);
            branchHints[preview.space] = "Checking branch…";
            updateRail();
            fetch(branchRead, {"search-branches", "--space", preview.space, "--tab", preview.tab, "--state", "open", "--layout", preview.cut,
                               "--instance", preview.owner["boot"].toString(), preview.owner["keeper"].toString()},
                  [this, preview](const QJsonObject &reply) {
                std::exchange(branchRead, nullptr)->deleteLater();
                checkingSpace.clear();
                branchHints[preview.space] = preview.observation(reply);
                updateRail();
            });
        });
        check->setObjectName("checkSpaceBranch");
        check->setEnabled(!project.isEmpty() && !branchRead && !layoutOffline);
        check->setToolTip("Read local HEAD for the pictured tab’s saved project without running Git or entering this space.");
        menu->setToolTipsVisible(true);
        if (branchHints.contains(space)) {
            auto *clear = menu->addAction(checkingSpace == space ? "Cancel branch check" : "Clear branch hint", this, [this, space] {
                clearBranch(space);
                updateRail();
            });
            clear->setObjectName("clearSpaceBranch");
        }
    }

    void orderSpaces(const QJsonObject &layout, bool preferenceChanged)
    {
        // Visits include launchers, unlike task history. Keep tracking them
        // in other views so switching to Recent never fabricates a visit.
        const bool entered = !spaceVisit || lastEntered.value(currentSpace) != spaceVisit;
        if (entered) lastEntered[currentSpace] = ++spaceVisit;
        const auto mode = activeTabs["sort"].toString();
        const auto spaces = layout["spaces"].toArray();
        const auto renames = layout["renames"].toString();
        const bool renamed = renames != railRenames;
        if (!preferenceChanged && !renamed && spaces.size() + 1 == list->count() && !(entered && mode == "recent")) return;
        if (renamed && spaceDrop) spaceDrop->cancel();
        railRenames = renames;

        struct Place {
            QListWidgetItem *item;
            QString name;
            quint64 visit;
        };
        QList<Place> order;
        order.reserve(spaces.size() + 1);
        auto append = [&](const QString &id, const QString &name) {
            auto *&row = rows[id];
            if (!row) {
                row = new QListWidgetItem(list);
                row->setData(Qt::UserRole, id);
            }
            row->setData(Qt::UserRole + 1, name);
            row->setData(RailList::DisplayName, visibleMessage(name));
            order.append({row, name, lastEntered.value(id)});
        };
        append(layout["space"].toString(), "Home");
        for (const auto &value : spaces) {
            const auto space = value.toObject();
            append(space["id"].toString(), space["name"].toString());
        }
        if (mode == "name")
            std::stable_sort(order.begin(), order.end(), [](const Place &a, const Place &b) {
                return a.name.compare(b.name, Qt::CaseInsensitive) < 0;
            });
        else if (mode == "recent")
            std::stable_sort(order.begin(), order.end(), [](const Place &a, const Place &b) { return a.visit > b.visit; });

        // Move existing indexes, never rebuild the selection or transfer a
        // held activation or a pending tab drop to the new row at that point.
        bool moved = false;
        for (int i = 0; i < order.size(); ++i) {
            if (list->item(i) == order.at(i).item) continue;
            if (!moved) {
                list->revoke();
                if (spaceDrop) spaceDrop->cancel();
                moved = true;
            }
            list->model()->moveRow({}, list->row(order.at(i).item), {}, i);
        }
        if (moved && list->currentItem()) list->scrollToItem(list->currentItem());
    }

    void updateRail(bool preferenceChanged = false)
    {
        if (!ready)
            return;
        const auto layout = snapshot["layout"].toObject();
        const auto home = layout["space"].toString();
        struct Occupancy {
            int open = 0, parked = 0;
            QJsonObject preview;
        };
        QHash<QString, Occupancy> counts;
        for (const auto &value : layout["tabs"].toArray()) {
            const auto tab = value.toObject();
            if (tab.contains("end")) continue;
            const auto owner = tab["space"].toString(home);
            auto &space = counts[owner];
            if (tab["hold"].isObject()) {
                ++space.parked;
                continue;
            }
            if (++space.open == 1 || tab["id"].toString() == lastTab.value(owner))
                space.preview = tab;
        }
        list->setIconSize(Page::mapSize(detailed));
        orderSpaces(layout, preferenceChanged);
        for (int position = 0; position < list->count(); ++position) {
            auto *row = list->item(position);
            const auto id = row->data(Qt::UserRole).toString();
            const auto name = row->data(RailList::DisplayName).toString();
            const auto space = counts.value(id);
            const auto summary = QString("%1 open · %2 parked").arg(space.open).arg(space.parked);
            auto label = space.open ? QString::number(space.open) : QString();
            if (space.parked) {
                if (space.open) label += " + ";
                label += QString::number(space.parked) + " parked";
            } else if (!space.open) label = "Empty";
            const auto &tab = space.preview;
            const auto tabId = tab["id"].toString();
            if (branchHints.contains(id) && RailList::previewTab(row) != tabId) clearBranch(id);
            const auto hint = branchHints.value(id);
            const auto detail = hint.isEmpty() ? QString() : "\nPreview branch · " + hint;
            if (!hint.isEmpty()) label += "\n" + hint;
            list->preview(row, name + " · " + label, tabId, tab["revision"].toString());
            row->setToolTip(("Local · " + name + " · " + summary + "\nSpace " + id + detail).toHtmlEscaped());
            row->setData(Qt::AccessibleDescriptionRole, QString("%1Space %2 of %3 · Local · %4 · ID %5")
                .arg(id == currentSpace ? "Active · " : "").arg(position + 1).arg(list->count()).arg(summary, id) + detail);
            if (space.open) {
                const auto *page = byId.value(tabId, cached.value(tabId));
                row->setIcon(page && page->button ? page->button->icon() : Page::diagram(pages->window()->palette(), tab, detailed, page));
            } else row->setIcon({});
            if (id == currentSpace) {
                list->reflect(row);
                railPlace->showSpace(id, name);
                compactPlace->showSpace(id, name);
            }
        }
    }

    ReviewMap reviewMap(const QJsonObject &tab, const Page *page) const
    {
        return {pages->window()->findChild<DeskScene *>("deskScene"),
                Page::regions(tab, page, QRectF(0, 0, 1, 1), {}, {})};
    }

    ReviewLog reviewLog()
    {
        return [this](const QString &operation, const QString &action) { rememberLayout(operation, action); };
    }

    ReviewLog referenceLog()
    {
        // Task references and issuer edits do not resolve a layout warning.
        return [this](const QString &operation, const QString &action) { rememberRequest(operation, action); };
    }

    void rememberLayout(const QString &operation, const QString &action)
    {
        unconfirmedLayout.clear();
        rememberRequest(operation, action);
    }

    void rememberRequest(const QString &operation, const QString &action)
    {
        if (recentLayout.size() == 16) recentLayout.removeLast();
        recentLayout.prepend({operation, action});
    }

    void reviewRename(const QJsonObject &layout, const QString &space)
    {
        if (!addSpace->isEnabled() || fence.composing || QApplication::activeModalWidget() ||
            space == layout["space"].toString()) return;
        const auto now = snapshot["layout"].toObject();
        if (now["instance"] != layout["instance"] || now["revision"] != layout["revision"]) {
            addNotice("Space layout changed. Choose the space again.");
            return;
        }
        renameSpace(list->window(), layout, space,
                    [this](const QString &op) { rememberRequest(op, "Rename space"); },
                    [this] { refresh.start(0); });
    }

    void reviewMove(const QStringList &ids, const QString &initial)
    {
        if (!move->isEnabled() || ids.isEmpty() || fence.composing)
            return;
        for (const auto &id : ids)
            if (!byId.contains(id))
                return;
        const auto owner = snapshot["layout"].toObject()["instance"].toObject();
        auto moved = ids;
        const auto current = moved.indexOf(active()->id);
        if (current > 0) moved.move(current, 0);
        moveTabs(list->window(), snapshot["layout"].toObject(), ids, initial,
                 [this](const QString &op) { rememberLayout(op, "Move"); },
                 [this, owner, moved](const QString &destination) {
            run({"tabs", "--instance", owner["boot"].toString(), owner["keeper"].toString()},
                {}, visit, {}, false, destination, {}, {}, {}, moved);
        });
    }

    // A receipt proves a historical edit. Only follow if every member is
    // still the exact reviewed tab, one revision later, in the chosen space.
    bool movedHere(const QStringList &ids, const QString &destination, const QJsonObject &live) const
    {
        const auto before = snapshot["layout"].toObject();
        if (live["instance"] != before["instance"] || live["space"] != before["space"]) return false;
        QSet<QString> missing(ids.cbegin(), ids.cend());
        QHash<QString, QJsonObject> prior;
        for (const auto &entry : before["tabs"].toArray()) {
            const auto tab = entry.toObject();
            const auto id = tab["id"].toString();
            if (missing.contains(id)) prior.insert(id, tab);
        }
        for (const auto &entry : live["tabs"].toArray()) {
            const auto tab = entry.toObject();
            const auto id = tab["id"].toString();
            if (!missing.remove(id)) continue;
            const auto old = prior.value(id);
            if (old.isEmpty() || tab.contains("end") || tab["hold"].isObject() ||
                tab["space"].toString(live["space"].toString()) != destination ||
                tab["revision"].toString().toULongLong() != old["revision"].toString().toULongLong() + 1 ||
                tab["root"] != old["root"] || tab["splits"] != old["splits"]) return false;
        }
        return missing.isEmpty();
    }

    void enter(QListWidgetItem *item)
    {
        if ((busy && !browsingAllowed) || !item)
            return;
        leaveFocus(false);
        const auto id = item->data(Qt::UserRole).toString();
        if (id != currentSpace) {
            // The rail commits synchronously, even while a previous history
            // lookup is in flight. Its reply cannot consume this new branch.
            ++visit;
            recordDeparture(here(), Direction::Jump);
            projectReading.reset();
            activityReading.reset();
            inboxReading.reset();
            mapReading.reset();
            shelfReading.reset();
            currentSpace = id;
            present(snapshot, {}, {}, true);
        } else if (active()) {
            active()->setFocus();
        }
    }

    std::optional<MapReading> mapFor(const Ticket &ticket) const
    {
        if (mapReading && mapReading->destination.target == ticket.target && mapReading->destination.task == ticket.task &&
            mapReading->destination.space == ticket.space) return mapReading;
        return {};
    }

    std::optional<ShelfReading> shelfFor(const Ticket &ticket) const
    {
        if (!shelfReading) return {};
        const auto &dest = shelfReading->destination;
        // Recover changes the tab revision, not the destination identity.
        if (dest.target != ticket.target || dest.task != ticket.task || dest.tab != ticket.tab || dest.space != ticket.space)
            return {};
        return shelfReading;
    }

    void restoreFilters(const Visit &point)
    {
        filter = point.filter;
        projectReading = point.projects;
        activityReading = point.programs;
        inboxReading = point.inbox;
        mapReading = point.map;
        shelfReading = point.shelf;
    }

    Visit here() const
    {
        Visit origin;
        origin.filter = filter;
        origin.agents = sections->reading();
        origin.focus = focusDesk->reading();
        if (auto *page = active()) {
            origin.ticket = locate(snapshot["layout"].toObject(), page->current);
            if (projectReading && origin.ticket.target == projectReading->selected.target)
                origin.projects = projectReading;
            if (activityReading && origin.ticket.target == activityReading->selected.target)
                origin.programs = activityReading;
            if (inboxReading && origin.ticket.target == inboxReading->target) origin.inbox = inboxReading;
            origin.map = mapFor(origin.ticket);
            origin.shelf = shelfFor(origin.ticket);
            origin.tray = page->collapsed();
            if (!origin.tray) {
                origin.zoomed = page->zoomed();
                origin.reading = page->reading(origin.ticket);
            }
        } else {
            origin.ticket.space = currentSpace;
        }
        return origin;
    }

    void recordDeparture(Visit origin, Direction direction)
    {
        historyChanged();
        // Only a committed departure can update the MRU return point.
        // A preview or a cancelled lookup must not consume an older visit.
        if (!origin.ticket.task.isEmpty() && !recent.isEmpty() && recent.first().ticket.target == origin.ticket.target)
            recent.first() = origin;
        if (direction != Direction::Back && direction != Direction::Forward)
            future.clear();
        auto &stack = direction == Direction::Back ? future : past;
        if (stack.size() == 64)
            stack.removeFirst();
        stack.append(std::move(origin));
    }

    void cancelTravel()
    {
        // Only a read-only visit can be superseded. Never interrupt an
        // operation, its receipt lookup or its post-commit layout check.
        auto *reader = std::exchange(navigationRead, nullptr);
        if (!reader) return;
        ++visit;
        reader->kill();
        busy = browsingAllowed = false;
        controls();
    }

    bool visitTask(const QString &pane, const QString &step = {})
    {
        const auto dest = locate(snapshot["layout"].toObject(), pane);
        if (dest.task.isEmpty()) return false;
        travel({dest, filter}, Direction::Cycle, step);
        return true;
    }

    bool atStripPosition(const QString &step, const QString &pane) const
    {
        if (!active()) return false;
        if (step == "recent") {
            auto *page = recentTab();
            return page && page->current == pane;
        }
        const auto buttons = strip.ordered();
        const auto index = stripDestination(step, buttons.indexOf(active()->button), buttons.size());
        return index >= 0 && byId.value(buttons.at(index)->id)->current == pane;
    }

    void showTabChange()
    {
        notice->setText("Tab order or selected pane changed. Choose again in the updated strip.");
        notice->show();
    }

    void travel(const Visit &dest, Direction direction, const QString &step = {})
    {
        // Review and history are never writer requests. Obtain a fresh cut
        // before either selecting the pane or consuming a history entry.
        run({"tabs"}, {}, visit, {}, false, {}, Travel{here(), dest, direction, step});
    }

    void arrive(const Travel &route, bool changed)
    {
        const auto &ticket = route.to.ticket;
        const auto layout = snapshot["layout"].toObject();
        // Cycling is a choice by position. Even an edit elsewhere can
        // change wraparound. Don't follow a moved target or open evidence.
        const auto found = ticket.tab.isEmpty() ? ticket : locate(layout, ticket.pane());
        const bool byStrip = route.direction == Direction::Cycle && !route.step.isEmpty();
        if (route.direction == Direction::Cycle && (changed || found != ticket ||
            (byStrip && !atStripPosition(route.step, ticket.pane())))) {
            present(snapshot, {}, {}, false);
            if (byStrip) return showTabChange();
            notice->setText("Task order changed. Choose again in the updated layout.");
            notice->show();
            return;
        }
        QString unavailable;
        if (!ticket.tab.isEmpty()) {
            if (found.task != ticket.task || found.target != ticket.target) {
                unavailable = "The original task is no longer in this layout.";
                for (const auto &entry : layout["closed"].toArray())
                    if (entry.toObject()["target"] == ticket.target) {
                        unavailable = "The original pane was removed. No other pane was selected.";
                        break;
                    }
            } else if (route.direction == Direction::Jump && found != ticket)
                unavailable = "The preview changed. Search again to review its new location.";
            else {
                for (const auto &v : layout["tabs"].toArray()) {
                    const auto tab = v.toObject();
                    if (tab["id"].toString() != found.tab)
                        continue;
                    if (tab.contains("end"))
                        unavailable = "The original tab has ended.";
                    else if (tab["hold"].isObject())
                        unavailable = "The original tab is parked. Recover it before returning.";
                    break;
                }
            }
        }
        // An owner can disappear without a layout revision. Keep positions
        // stable, but visit evidence instead of seating the disconnected pane.
        QJsonObject loss;
        if (unavailable.isEmpty() && !ticket.tab.isEmpty()) {
            for (const auto &value : snapshot["unavailable"].toArray()) {
                const auto program = value.toObject();
                if (program["target"] != ticket.target) continue;
                loss = program;
                break;
            }
        }
        if (route.direction == Direction::Pane && loss.isEmpty()) {
            // Keep projection, reading positions and Back/Forward intact.
            present(snapshot, {}, {}, false);
            if (!unavailable.isEmpty() || found != ticket || !currentTarget(ticket.space, route.from.ticket) ||
                !active() || !active()->focusStep(route.step, ticket.pane())) {
                // A persistent banner would resize the split we just kept.
                fence.keys->message("Pane choice changed · Check the tab and choose again");
            }
            return;
        }
        if (ticket.tab.isEmpty()) {
            // Never redirect an empty-space preview or return point into a
            // task created while the chooser was open.
            bool exists = layout["space"].toString() == ticket.space;
            for (const auto &v : layout["spaces"].toArray())
                exists |= v.toObject()["id"].toString() == ticket.space;
            for (const auto &v : layout["tabs"].toArray()) {
                const auto tab = v.toObject();
                if (!tab.contains("end") && tab["space"].toString(layout["space"].toString()) == ticket.space &&
                    (!tab["hold"].isObject() || route.direction == Direction::Jump))
                    unavailable = "The space is no longer empty. Search again to preview its tasks.";
            }
            if (!exists)
                unavailable = "The original space is no longer available.";
        }
        historyChanged();
        if (route.direction == Direction::Back)
            past.removeLast();
        if (route.direction == Direction::Forward)
            future.removeLast();
        if (!unavailable.isEmpty() || !loss.isEmpty()) {
            present(snapshot, {}, {}, false);
            if (ticket.tab.isEmpty()) {
                notice->setText(unavailable);
                notice->show();
            } else {
                if (!loss.isEmpty()) inspectOwnerLoss(search->window(), found, loss);
                else showEvidence(search->window(), ticket, unavailable, route.to.reading.held);
                if (route.direction == Direction::Recent)
                    recent.removeIf([&](const Visit &point) { return point.ticket == ticket; });
                last->setEnabled(previousTask());
            }
            return;
        }
        leaveFocus(false);
        if (found != route.from.ticket)
            recordDeparture(route.from, route.direction);
        restoreFilters(route.to);
        currentSpace = found.space;
        if (!found.tab.isEmpty())
            lastTab[currentSpace] = found.tab;
        {
            // QStackedWidget can focus a root on the way to the selected
            // split. Record only the destination, not those intermediate hops.
            QScopedValueRollback guard(presenting, true);
            present(snapshot, {}, {}, true);
            if (auto *page = byId.value(found.tab)) {
                page->select(found.pane(), route.to.tray);
                if (route.to.zoomed.has_value()) {
                    page->setZoom(*route.to.zoomed);
                    page->restorePosition(found, route.to.reading);
                }
            }
            sections->restore(route.to.agents);
            focusDesk->restore(route.to.focus);
        }
        remember();
        last->setEnabled(previousTask());
    }

    bool reviewOriginalHold(QDialog *dialog, const Ticket &target, const QJsonObject &tab, SearchFilter selection)
    {
        // Search and Activity may have read a newer layout while this desk
        // deferred reconciliation behind the modal. Never borrow its twin.
        const auto layout = snapshot["layout"].toObject();
        if (busy || locate(layout, target.pane()) != target || !layout["tabs"].toArray().contains(tab)) return false;
        reviewHolds(dialog, {target, std::move(selection)});
        return true;
    }

    void reviewHolds(QWidget *parent, const Visit &reviewed)
    {
        const auto layout = snapshot["layout"].toObject();
        const auto home = layout["space"].toString();
        const auto access = readOnly ? ShelfAccess::Observe : storageBlocked ? ShelfAccess::StorageBlocked : ShelfAccess::Edit;
        const auto origin = active() ? locate(layout, active()->current) : Ticket{};
        const auto linked = linkedPreview([this, space = currentSpace, origin] { return currentTarget(space, origin); });
        showShelf(parent, layout, currentSpace, access, reviewed.ticket, windowNames(false), linked, [this](const QJsonObject &tab, const QString &pane) {
            const auto *page = cached.value(tab["id"].toString());
            return Page::diagram(pages->window()->palette(), tab, true, page, pane, {}, QSize(180, 104));
        }, reviewed.ticket.tab.isEmpty() ? shelfFor(origin) : std::nullopt,
        [this, home, reviewed](const QJsonObject &tab, QString pane, ShelfReading reading) {
            const auto id = tab["id"].toString();
            const auto *prior = cached.value(id);
            const bool tray = pane.isEmpty() && prior && prior->collapsed();
            if (pane.isEmpty()) pane = prior ? prior->current : paneId(tab["root"]);
            const auto layout = snapshot["layout"].toObject();
            const auto target = locate(layout, pane);
            if (target.tab != id || !layout["tabs"].toArray().contains(tab) ||
                (!reviewed.ticket.tab.isEmpty() && target != reviewed.ticket))
                return error("Parked pane changed. Refresh the desk and review the hold again.");
            Travel route{here(), reviewed, Direction::Recover};
            if (reviewed.ticket.tab.isEmpty()) {
                reading.destination = target;
                route.to.ticket = target;
                route.to.filter = filter;
                route.to.shelf = std::move(reading);
                // The tray has an occupant for history but doesn't request a visible pane.
                if (tray) pane.clear();
            }
            const auto hold = tab["hold"].toObject()["operation"].toString();
            run({"recover", id, tab["revision"].toString(), hold}, pane, visit, {}, false, tab["space"].toString(home), route);
        }, [this, home](const QJsonObject &tab) {
            const auto *row = rows.value(tab["space"].toString(home));
            reviewEnd(parked->window(), tab, row->data(Qt::UserRole + 1).toString(),
                      reviewMap(tab, cached.value(tab["id"].toString())), reviewLog());
        });
    }

    void reviewTab(Page *page)
    {
        if (page)
            reviewTabs({page->id});
    }

    void reviewTabs(const QStringList &ids)
    {
        if (ids.isEmpty() || !ready || busy || readOnly || storageBlocked || fence.composing ||
            QApplication::activeModalWidget())
            return;
        const auto layout = snapshot["layout"].toObject();
        ParkScope scope{layout["instance"].toObject(), currentSpace, layout["revision"].toString(),
                        byId.size() == ids.size(), {}};
        for (const auto &id : ids) {
            const auto *page = byId.value(id);
            if (!page || !page->button || page->button->pinned)
                return;
            scope.tabs.append({page->id, page->revision, page->members()});
        }
        // The origin can be outside the selection. Do not switch to a tab
        // to release its writers, or release the origin on its behalf.
        reviewPark(list->window(), std::move(scope), [this, origin = QPointer<Page>(active())]
                   (const ParkScope &reviewed, const QString &duration) {
            if (busy || !origin || origin != active())
                return;
            parkTabs(reviewed, duration);
        });
    }

    void parkTabs(const ParkScope &scope, const QString &duration)
    {
        const auto layout = snapshot["layout"].toObject();
        if (storageBlocked || currentSpace != scope.source || layout["instance"] != scope.instance ||
            (scope.tabs.size() > 1 && layout["revision"] != scope.layout))
            return error("Layout changed or storage blocked. Refresh and review again.");
        for (const auto &tab : scope.tabs) {
            const auto *page = byId.value(tab.id);
            if (!page || page->button->pinned || page->revision != tab.revision || !page->canDrain())
                return error("Tab changed or control unavailable. Release size control and check each terminal before parking.");
        }
        // Arm every fence before the first release: an already-drained
        // terminal may complete synchronously. Never submit a partial set.
        busy = true;
        for (const auto &tab : scope.tabs)
            releasing.insert(byId.value(tab.id));
        draining = releasing.size();
        releaseFailed = false;
        controls();
        notice->setText("Confirming input delivery and releasing the reviewed writers…");
        notice->show();
        const auto done = [this, command = scope.command(duration)](bool confirmed) {
            releaseFailed |= !confirmed;
            if (--draining)
                return;
            busy = false;
            if (releaseFailed)
                return error("Writer release not confirmed. No park sent. Inspect each terminal before resuming.");
            run(command);
        };
        for (const auto &tab : scope.tabs)
            byId.value(tab.id)->releaseWriters(done);
    }

    void finishRelease()
    {
        for (auto *page : std::as_const(releasing))
            page->setEnabled(true);
        releasing.clear();
    }
    void error(QString message)
    {
        busy = browsingAllowed = false;
        if (!releasing.isEmpty()) {
            finishRelease();
            message += "\nRefresh to check the tabs. Use Resume input for released terminals.";
        }
        if (!launchWarning.isEmpty() && !message.contains(launchWarning))
            message += "\n" + launchWarning;
        notice->setText(message);
        notice->show();
        controls();
    }
    // Native focus can return after a fast result. Retain only the current
    // outcome until this desk or a different window becomes active.
    void speakPlacement(QWidget *source, const QString &summary)
    {
        pendingSpeech = {};
        if (!QAccessible::isActive() || !source->isVisible() || QApplication::activeModalWidget()) return;
        if (QApplication::activeWindow() == pages->window())
            announce(source, summary);
        else if (!QApplication::activeWindow())
            pendingSpeech = {source, summary, visit};
    }

    void showLaunch(const QString &text)
    {
        pendingShell->setText(text);
        // The full operation remains available to deliberate inspection.
        // Speak the outcome, not the ID or each transient lookup stage.
        footer->setCurrentWidget(pendingShell);
    }

    void inspectLaunch(const QString &operation, const QJsonObject &owner, const QString &diagnostic, const LocalLaunch &launch)
    {
        // Even a verified receipt after a lost reply isn't delivery. Look up
        // the original operation once, without a retry or a writer request.
        busy = true;
        const bool independent = launch.independent;
        const QString subject = independent ? "Independent shell" : launch.program ? "Program" : "Shell";
        showLaunch("Checking " + subject.toLower() + " on the original keeper · " + operation);
        const QStringList guard{"--instance", owner["boot"].toString(), owner["keeper"].toString()};
        fetch(this, QStringList{"inspect", operation} + guard,
              [this, owner, operation, guard, diagnostic, subject, independent](const QJsonObject &receipt) {
            footer->setCurrentIndex(0);
            const auto opened = receipt["opened"].toObject();
            auto &warning = independent ? unconfirmedLayout : launchWarning;
            if (receipt.size() != 1 || !launchTarget(opened, owner)) {
                warning = subject + " not confirmed. Check Operations for " + operation + ". No retry sent.";
                error(warning + (diagnostic.isEmpty() ? QString() : "\n" + diagnostic));
                speakPlacement(notice, subject + " not confirmed. Check Operations. No retry sent.");
                return;
            }
            busy = false;
            warning = subject + " recorded · Pane " + paneId(opened) + " · Input not requested. Check Operations for " + operation;
            speakPlacement(pages, subject + " recorded. Input not requested. Check Operations.");
            QStringList args{"tabs"};
            if (!ready) args << "--workspace-ui";
            run(args + guard, {}, 0, {}, true);
        });
    }

    void run(QStringList args, const QString &select = {}, quint64 intent = 0,
             const HoldReceipt &receipt = {}, bool automatic = false, const QString &destination = {},
             const std::optional<Travel> &route = {}, const LocalLaunch &launch = {},
             const std::optional<PaneTransfer> &transfer = {}, const QStringList &moved = {}, const QByteArray &body = {})
    {
        if (busy)
            return;
        busy = true;
        // Background reads reconcile against the space selected at delivery.
        // Disabling the rail mid-read would move focus to an unrelated action.
        const bool navigation = route && route->direction != Direction::Recover;
        const bool initial = args.first() == "desk" && args.value(2) == "--remember";
        const bool allocating = args.first() == "allocate";
        browsingAllowed = automatic || navigation || allocating || !launch.result.isEmpty();
        awaitingPlacement = initial || allocating || !launch.result.isEmpty() || args.first() == "recovery-shell" || transfer;
        auto *proc = new QProcess(this);
        if (navigation) navigationRead = proc;
        controls();
        const auto owner = snapshot["layout"].toObject()["instance"].toObject();
        if (ready && args.first() == "tabs" && !args.contains("--instance"))
            args << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
        const auto [operation, action] = LayoutRequest::address(args, owner);
        if (!operation.isEmpty())
            rememberLayout(operation, action);
        else if (args.first() == "recovery-shell") {
            rememberLayout(args[3], "Independent shell");
            showLaunch("Independent shell pending · Operation " + args[3] + " · Not yet confirmed");
        } else if (!launch.result.isEmpty()) {
            const auto id = launch.result["operation"].toString();
            const QString subject = launch.program ? "Program" : "Shell";
            if (!launch.independent)
                launchWarning = subject + " recorded · Pane " + paneId(launch.result["target"]) +
                                " · Placement not confirmed. Check Operations for " + id;
            showLaunch("Checking " + subject.toLower() + " placement · Operation " + id);
        }
        if (initial || allocating) {
            const QString kind = initial ? "initial" : launch.split.anchor.isEmpty() ? "tab" : "split";
            connect(proc, &QProcess::readyReadStandardError, this, [this, proc, kind, owner, space = currentSpace] {
                launchErrors += proc->readAllStandardError();
                if (progress.read(launchErrors, kind, owner, space)) {
                    if (!ready) passiveStartup = true;
                    showLaunch(progress.description());
                }
            });
        }
        if (initial || allocating || !operation.isEmpty() || args.first() == "recovery-shell" ||
            (args.first() == "tabs" && args.contains("--instance")))
            QTimer::singleShot(8000, proc, &QProcess::kill);
        proc->setWorkingDirectory(QDir::homePath());
        connect(proc, &QProcess::errorOccurred, this, [this, proc, navigation](QProcess::ProcessError e) {
            if (e != QProcess::FailedToStart) return;
            proc->deleteLater();
            if (navigation && proc != navigationRead) return;
            navigationRead = nullptr;
            footer->setCurrentIndex(0);
            error("Could not start the adjacent gentrix client: " + proc->errorString());
        });
        connect(proc, &QProcess::finished, this, [this, proc, args, select, intent, operation, receipt, automatic, destination,
                issued = visit, style = styleRevision, route, navigation, launch, transfer, moved, initial, allocating](int code, QProcess::ExitStatus status) {
            proc->deleteLater();
            // Superseded reads can finish after a newer operation starts.
            // They own neither the busy flag nor the new history stacks.
            if (navigation && proc != navigationRead) return;
            navigationRead = nullptr;
            busy = browsingAllowed = false;
            if (navigation && (intent != visit || interacting())) {
                controls();
                return;
            }
            const auto out = proc->readAllStandardOutput();
            const auto pending = std::exchange(progress, {});
            footer->setCurrentIndex(0);
            launchErrors += proc->readAllStandardError();
            const auto diagnostic = QString::fromUtf8(launchErrors).trimmed();
            launchErrors.clear();
            const bool success = !code && status == QProcess::NormalExit;
            if (initial && (!success || issued != visit)) passiveStartup = true;
            // A program review already names its operation. A different or
            // missing announcement cannot grant focus to a returned pane.
            if (allocating && launch.program && pending.operation != args.value(7)) {
                if (success || status != QProcess::NormalExit || !pending.operation.isEmpty())
                    return inspectLaunch(args[7], snapshot["layout"].toObject()["instance"].toObject(), diagnostic, launch);
                return error("Program launch not confirmed. Check the original file, folder, space and Operations before reviewing again.\n" + diagnostic);
            }
            if (!pending.operation.isEmpty() && !success)
                return inspectLaunch(pending.operation, pending.instance, diagnostic, launch);
            if (!operation.isEmpty()) {
                const auto before = snapshot["layout"].toObject();
                const auto instance = (transfer ? transfer->request : before)["instance"].toObject();
                const QStringList guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()};
                const auto reconcile = [this, guard, args, operation, before, select, issued, destination, route, launch, transfer]
                                       (const QJsonObject &result) {
                    HoldReceipt accepted;
                    const bool arranging = args.first() == "arrange";
                    if (arranging) {
                        if (!LayoutRequest::arrangementAccepted(args, before["instance"].toObject(), result)) return false;
                    } else if (transfer) {
                        if (!transfer->accepted(result["transferred_pane"].toObject())) return false;
                    } else {
                        accepted = HoldReceipt::read(args, operation, result, before);
                        if (accepted.operation.isEmpty()) return false;
                    }
                    busy = false;
                    if (transfer) {
                        notice->setText("Pane move recorded. Checking current placement · Operation " + operation);
                        notice->show();
                    }
                    // A historical arrangement never supplies a live tree or
                    // a focus target. Refresh passively, even after Undo.
                    run(QStringList{"tabs"} + guard, select, issued, accepted, arranging, destination, route, launch, transfer);
                    return true;
                };
                if (!code && status == QProcess::NormalExit && reconcile(QJsonDocument::fromJson(out).object()))
                    return;
                // A missing reply can follow a successful commit. Look up the
                // original reservation once; never send a second layout edit.
                busy = true;
                notice->setText("Checking operation " + operation + " on the original keeper…");
                notice->show();
                const QString subject = transfer ? "Move" : args.first() == "arrange" ? "Arrangement" : "Result";
                fetch(this, QStringList{"inspect", operation} + guard, [this, operation, reconcile, diagnostic, subject](const QJsonObject &data) {
                    if (reconcile(data)) return;
                    unconfirmedLayout = subject + " not confirmed. Check Operations for " + operation + ". No retry sent.";
                    error(unconfirmedLayout + (diagnostic.isEmpty() ? QString() : "\n" + diagnostic));
                });
                return;
            }
            if (args.first() == "recovery-shell") {
                const auto reply = !code && status == QProcess::NormalExit ? QJsonDocument::fromJson(out).object() : QJsonObject{};
                const auto owner = snapshot["layout"].toObject()["instance"].toObject();
                const auto target = reply["target"].toObject();
                if (reply["operation"] != args[3] || !launchTarget(target, owner))
                    return inspectLaunch(args[3], owner, diagnostic, {{}, {}, true});
                unconfirmedLayout = "Independent shell recorded · Input not requested. Check Operations for " + args[3];
                return run(QStringList{"tabs"} + args.last(3), paneId(target), issued, {}, false, {}, {}, {reply, {}, true});
            }
            if (code || status != QProcess::NormalExit) {
                if (args.first() == "tabs" && QJsonDocument::fromJson(out).object()["refused"] == "stale")
                    layoutOffline = true;
                if (layoutOffline || automatic) invalidateCounts();
                if (!launch.result.isEmpty())
                    return error(launch.independent ? unconfirmedLayout : launchWarning);
                if (transfer)
                    return error("Pane move recorded. Current layout unavailable. Check Operations for " +
                                 transfer->request["operation"].toString());
                if (!receipt.operation.isEmpty())
                    return error("Operation " + receipt.operation + " recorded. Current layout unavailable. Refresh to inspect it.");
                error(diagnostic.isEmpty() ? "No confirmed result. Refresh before trying again." : diagnostic);
                return;
            }
            const auto data = QJsonDocument::fromJson(out).object();
            const auto layout = data["layout"].toObject();
            if (allocating || (initial && data.contains("allocation"))) {
                const auto request = allocating ? data : data["allocation"].toObject();
                const auto owner = (allocating ? snapshot["layout"].toObject() : layout)["instance"].toObject();
                if (!pending.matches(request, allocating ? args[4] : layout["space"].toString(), owner)) {
                    if (!pending.operation.isEmpty()) return inspectLaunch(pending.operation, pending.instance, diagnostic, launch);
                    passiveStartup = !ready;
                    return error("Allocation not confirmed. Check Operations before repeating the request.");
                }
                if (allocating)
                    return run({"tabs"}, paneId(data["target"]), issued, {}, false, {}, {},
                               {data, launch.split, false, launch.program, launch.backgroundSpace});
            }
            if (!layout["tabs"].isArray()) {
                if (!pending.operation.isEmpty()) return inspectLaunch(pending.operation, pending.instance, diagnostic, launch);
                return error(launch.independent ? unconfirmedLayout : !launch.result.isEmpty() ? launchWarning :
                             QString("Could not read the live tab layout. No job was retried."));
            }
            const auto peer = layout["instance"].toObject()["keeper"].toString();
            bool ok = false;
            const auto next = layout["revision"].toString().toULongLong(&ok);
            if (!ok || peer.isEmpty() || (ready && (peer != keeper || next < revision))) {
                layoutOffline = true;
                invalidateCounts();
                error("Local keeper changed or layout is stale. Reopen this window to inspect the new desk.");
                return;
            }
            if ((automatic || transfer || !moved.isEmpty()) && interacting(automatic && !transfer)) {
                controls();
                refresh.start(100);
                return;
            }
            const bool changed = next != revision;
            if (changed) {
                fence.keys->orderChanged(KeyTable::OrderChange::Layout);
                list->settle();
                if (receipt.operation.isEmpty()) motion->settle();
            }
            layoutOffline = false;
            countsCurrent = true;
            keeper = peer;
            revision = next;
            // Recovery is independent of the file watcher. A newer profile
            // can win the startup race but cannot turn off safe keys.
            if (builtins.isEmpty() && data["builtinKeyboard"].isObject()) {
                builtins = data["builtinKeyboard"].toObject();
                if (safeKeys) useBuiltins(true);
            }
            // Only bootstrap from a layout response. A later layout snapshot
            // must not overwrite a newer settings apply or a failed reload.
            if (!ready && style == styleRevision && data.contains("profileRejected")) {
                if (data["tabStyle"].isString())
                    applyDesktop(data);
                if (data["profileRejected"].toBool()) {
                    profileWarning->setText(data["tabStyle"].isString()
                        ? "Profile rejected · Using the last approved presentation."
                        : "Profile unavailable · No profile shortcuts loaded.");
                    profileWarning->show();
                    reloadProfile();
                }
            }
            finishRelease();
            refresh.stop();
            earlier->setVisible(data["earlierLayouts"].isObject());
            // Keep the dated evidence in this window even if new live work
            // subsequently advances the checkpoint. Never merge the two trees.
            if (prior.isEmpty() && data["interrupted"].isObject()) {
                prior = data["interrupted"].toObject();
                if (data.contains("recoveryFocus"))
                    prior["recoveryFocus"] = data["recoveryFocus"];
                if (!SavedObservations(prior).interrupted(prior["layout"].toObject())) {
                    recovery->setText("Saved layout");
                    recovery->setStyleSheet({});
                }
                recovery->setToolTip(savedThrough(prior));
                recovery->show();
                const auto origin = prior["layout"].toObject()["instance"].toObject();
                coldNotice->setText(savedThrough(prior) + " · " + recovery->text() + " · " +
                                    bootComparison(origin, layout["instance"].toObject()) + " · No jobs restarted.");
            }
            const bool lifecycle = !receipt.operation.isEmpty();
            const bool matches = lifecycle && receipt.matches(snapshot["layout"].toObject(), layout);
            const bool follow = intent == visit && (!lifecycle || (matches && !interacting())) &&
                                (!transfer || transfer->matches(layout)) &&
                                (moved.isEmpty() || movedHere(moved, destination, layout));
            const auto anchor = matches && receipt.recovering ? motion->anchor() : QRect();
            QList<QRectF> cells;
            if (matches && follow && !receipt.recovering && receipt.versions.size() == 1 &&
                active() && active()->id == receipt.tab())
                cells = active()->silhouette();
            const auto anchorSeat = launch.split.anchor.isEmpty() ? Ticket{} : locate(snapshot["layout"].toObject(), launch.split.anchor);
            if (!branchHints.isEmpty() && (snapshot["layout"].toObject()["revision"] != layout["revision"] ||
                                            snapshot["layout"].toObject()["instance"] != layout["instance"])) {
                if (branchRead) clearBranch(checkingSpace);
                branchHints.clear();
            }
            snapshot = data;
            if (!ready || args[0] == "reconnect")
                pressure->follow(layout["instance"].toObject());
            if (navigation) {
                arrive(*route, changed);
                watch();
                return;
            }
            // The keeper can recover a tab even after the user has moved on.
            // Only a verified, still-wanted arrival changes private history.
            if (route && follow && receipt.recovering) {
                const auto &origin = route->from;
                if (!origin.ticket.tab.isEmpty() || origin.ticket.space != destination)
                    recordDeparture(origin, Direction::Recover);
                else {
                    historyChanged();
                    future.clear(); // The recovery itself filled the empty origin.
                }
                restoreFilters(route->to);
                if (filter.state == "Parked") filter.state = "Open";
            }
            const bool startup = args[0] == "desk" && data.contains("allocation");
            const auto request = startup ? data["allocation"].toObject() : launch.result;
            const auto pane = startup ? paneId(request["target"]) : select;
            const auto space = startup ? layout["space"].toString() : destination.isEmpty() ? currentSpace : destination;
            const bool background = !launch.backgroundSpace.isEmpty();
            const bool appended = background && launch.seated(layout, anchorSeat, launch.backgroundSpace);
            const bool reflect = !background && !request.isEmpty() && intent == visit && !interacting() &&
                (startup ? LocalLaunch{request, {}} : launch).seated(layout, anchorSeat, space);
            if (launch.independent && reflect) unconfirmedLayout.clear();
            if (!request.isEmpty() && !launch.independent) {
                if (reflect) launchWarning.clear();
                else if (appended) launchWarning = "Background tab added · Input not requested. Check Operations for " + request["operation"].toString();
                else launchWarning = (launch.program ? "Program recorded · Pane " : "Shell recorded · Pane ") + pane + " · Input not requested. Check Operations for " +
                                     request["operation"].toString();
            }
            const bool entering = !destination.isEmpty() && follow && (request.isEmpty() || reflect);
            if (entering) {
                currentSpace = destination;
                if (!moved.isEmpty()) lastTab[destination] = moved.first();
            }
            if (!moved.isEmpty() && !follow) {
                notice->setText("Move recorded. Check current tab placement in the desk and the receipt in Operations.");
                notice->show();
            }
            const auto placed = (request.isEmpty() ? follow : reflect) ? pane : QString();
            const bool stay = transfer && !transfer->follow;
            const bool pause = stay && follow && active() && active()->current == pane;
            // A disappearing source tab can promote a neighboring page.
            // Neither that page nor its new root inherits the next key.
            if (pause) pages->setFocus();
            const auto chosen = stay ? QString() : placed;
            present(snapshot, chosen, follow && receipt.recovering ? receipt.tab() : QString(), entering, {launch.split, placed});
            if (pause) pages->setFocus();
            if (guide && args[0] == "desk" && active() && active()->isVisible() && !storageBlocked &&
                !data.contains("interrupted") && !data.contains("recoveryFocus") && !data["directory"].isObject() &&
                !interacting() && (startup ? reflect && active()->current == pane : follow))
                guide->offer(data["guide"].toObject());
            if (args[0] == "desk" && data["directory"].isObject() && issued == visit && !interacting()) {
                const auto folder = data["directory"].toObject();
                chooseStartingFolder(pages->window(), folder, layout, [this, layout](const QString &pane) {
                    travel({locate(layout, pane), filter}, Direction::Jump);
                }, [this, folder] {
                    if (create->isEnabled())
                        allocate({"--cwd", folder["source"].toString(), "--review", folder["review"].toString()});
                });
            }
            if (transfer) {
                const QString message = !follow ? "Pane move recorded. Check its current location" :
                    pause ? "Pane moved · Input paused here. Select a pane or press F6" :
                    stay ? "Pane moved · Focus unchanged" : "Pane moved";
                addNotice(message + " · Operation " + transfer->request["operation"].toString());
                speakPlacement(notice, message);
            }
            if (lifecycle && follow) {
                pages->window()->layout()->activate();
                if (receipt.recovering && active() && active()->id == receipt.tab())
                    cells = active()->silhouette();
                motion->reflect(receipt, anchor, cells);
            } else if (lifecycle) {
                motion->settle();
                if (!matches) {
                    notice->setText("Operation " + receipt.operation + " recorded. Layout changed again. Check current tabs.");
                    notice->show();
                }
            }
            // A reply alone is not delivery. A newer gesture, another space
            // or a different occupant must leave the original reminder intact.
            const bool delivered = reflect && active() && active()->current == pane && active()->isVisible();
            if (!request.isEmpty() && !startup) {
                const QString summary = appended ? "Background tab added. Input not requested." :
                    !delivered ? (launch.program ? "Program recorded. Check Operations." : "Shell recorded. Check Operations.") :
                    launch.independent ? "Independent shell placed." : !destination.isEmpty() ? "New space shell placed." :
                    launch.split.anchor.isEmpty() ? "New tab placed." : "New split placed.";
                speakPlacement(pages, summary);
            }
            if (delivered) {
                const auto owner = layout["instance"].toObject();
                const auto operation = request["operation"].toString();
                fetch(this, {"reminders", "dismiss", operation, owner["boot"].toString(), owner["keeper"].toString()},
                      [this, operation](const QJsonObject &answer) {
                    if (answer["dismissed"].toString() != operation)
                        operations->setToolTip("Reminder cleanup not confirmed. Check Operations.");
                });
            }
            if (args[0] == "reconnect") {
                for (auto *page : std::as_const(byId))
                    page->reconnectViews();
                for (auto *page : std::as_const(cached))
                    page->reconnectViews();
            }
            watch();
        });
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
        if (!body.isEmpty()) {
            proc->write(body);
            proc->closeWriteChannel();
        }
    }
    void present(const QJsonObject &data, const QString &select, const QString &recovered, bool entering,
                 const Arrival &arrival = {})
    {
        const bool first = !ready;
        render(data, select, recovered, entering, arrival);
        if (first || entering || !select.isEmpty())
            remember();
        controls();
    }

    // A cut may contain several moves in either direction. Detach all
    // departures first, then let visible destinations take the exact views.
    // Off-space and held destinations defer adoption without dropping grants.
    bool reconcileMembership(const QJsonObject &layout)
    {
        if ((!layout.contains("retired") && !layout.contains("closed")) || membership == revision)
            return false;
        membership = revision;
        bool interrupted = false;
        QHash<QString, QString> owners;
        for (const auto &value : layout["tabs"].toArray()) {
            const auto tab = value.toObject();
            if (tab.contains("end"))
                continue;
            const auto id = tab["id"].toString();
            owners.insert(paneId(tab["root"]), id);
            for (const auto &entry : tab["splits"].toArray())
                owners.insert(paneId(entry.toObject()["target"]), id);
        }
        const auto detach = [this, &owners, &interrupted](Page *page) {
            for (const auto &pane : page->members()) {
                if (owners.value(pane) == page->id)
                    continue;
                // The next character cannot go to a promoted sibling or a tab
                // mnemonic. The stack itself has no editing or letter actions.
                if (page == active() && page->current == pane && page->isAncestorOf(QApplication::focusWidget())) {
                    pages->setFocus();
                    interrupted = true;
                }
                page->releasePane(pane, pages);
            }
        };
        for (auto *page : std::as_const(byId))
            detach(page);
        for (auto *page : std::as_const(cached))
            detach(page);
        for (auto it = moving.begin(); it != moving.end();) {
            if (owners.contains(it.key())) {
                ++it;
            } else {
                delete it.value()->leaf;
                it = moving.erase(it);
            }
        }
        return interrupted;
    }

    void render(const QJsonObject &data, const QString &select, const QString &recovered, bool entering,
                const Arrival &arrival)
    {
        QScopedValueRollback guard(presenting, true);
        const bool first = !ready;
        ready = true;
        const auto layout = data["layout"].toObject();
        // Device-local focus is a lookup, not a launch result. Never pass it
        // as claimPane or acquire a writer just because the bookmark matched.
        const auto focus = first ? data["recoveryFocus"].toObject() : QJsonObject{};
        Ticket restored;
        if (focus["state"] == "open" && !data.contains("interrupted") && !interacting() && select.isEmpty()) {
            const auto exact = focus["target"].toObject();
            const auto candidate = locate(layout, paneId(exact));
            if (!candidate.task.isEmpty() && candidate.task == focus["task"].toString() && candidate.target == exact)
                restored = candidate;
        }
        if (first)
            currentSpace = restored.space.isEmpty() ? layout["space"].toString() : restored.space;
        const bool interrupted = reconcileMembership(layout);
        const auto preferred = lastTab.value(currentSpace);
        int held = 0, localHolds = 0, localPanes = 0;
        // A warm writer uses two of 64 streams. Leave room for layout,
        // pressure, rescue and inspection. Count other spaces too: their
        // cached pages must not lose grants on a space change.
        constexpr int warmPanes = 30;
        int population = 0;
        const auto tabs = layout["tabs"].toArray();
        for (const auto &value : tabs) {
            const auto tab = value.toObject();
            if (!tab.contains("end"))
                population += 1 + tab["splits"].toArray().size();
            if (population > warmPanes) break;
        }
        const bool cold = population > warmPanes;
        const bool initialInput = first && !passiveStartup && !data.contains("directory") && focus.isEmpty();
        QList<quint64> deadlines, localDeadlines;
        QSet<QString> activeIds, retainedIds;
        QHash<QString, QJsonObject> bindings;
        for (const auto &v : layout["tasks"].toArray()) {
            const auto binding = v.toObject();
            bindings.insert(binding["run"].toString(), binding);
        }
        for (const auto &v : tabs) {
            const auto tab = v.toObject();
            const auto id = tab["id"].toString();
            if (tab.contains("end"))
                continue;
            const bool here = tab["space"].toString(layout["space"].toString()) == currentSpace;
            if (tab["hold"].isObject()) {
                ++held;
                const auto deadline = tab["hold"].toObject()["deadlineMs"];
                if (deadline.isString()) {
                    const auto time = deadline.toString().toULongLong();
                    deadlines.append(time);
                    if (here) localDeadlines.append(time);
                }
                if (here)
                    ++localHolds;
                retainedIds.insert(id);
                continue;
            }
            if (!here) {
                retainedIds.insert(id);
                continue;
            }
            activeIds.insert(id);
            localPanes += 1 + tab["splits"].toArray().size();
            // Matching a supplied folder is a preview, not a writer request.
            const bool claimAll = (initialInput && !cold) || id == recovered;
            const bool claimRoot = claimAll || (initialInput && byId.isEmpty()) || paneId(tab["root"]) == select;
            auto *page = byId.value(id);
            if (!page) {
                page = cached.take(id);
                if (!page)
                    page = new Page(pages, windowId, fence, readOnly, tab, claimRoot, cold, moving,
                                    [this](const QStringList &args) { commitArrangement(args); },
                                    [this, id](const QString &pane, const QString &dest) { reviewTransfer(id, pane, dest); });
                byId.insert(id, page);
                page->focused = [this] { remember(); };
                page->visibilityChanged = [this] { controls(); };
                page->reviewRequested = [this](const QJsonObject &tab, QWidget *leaf, PaneReview effect) {
                    if (busy || readOnly || storageBlocked || !active() || active()->id != tab["id"].toString() ||
                        active()->revision != tab["revision"].toString() || QApplication::activeModalWidget())
                        return;
                    reviewPane(leaf->window(), leaf, tab, rows.value(currentSpace)->data(Qt::UserRole + 1).toString(),
                               effect, leaf->objectName(), effect == PaneReview::Remove ? reviewMap(tab, active()) : ReviewMap{},
                               reviewLog());
                };
                page->bindButton(strip.add(id, page));
                connect(page->button->pin, &QAction::triggered, this, &Workspace::controls);
                auto *preview = new QAction("Preview tab panes…", page->button);
                preview->setObjectName("previewTabPanes");
                page->button->previewPanes = preview;
                page->button->addAction(preview);
                connect(preview, &QAction::triggered, page, [this, id, space = currentSpace] {
                    if (space == currentSpace) previewTab(id);
                });
                if (!readOnly) {
                    auto taskAction = [this, page](const TaskReview &choice, auto review) {
                        auto *action = new QAction(choice.title, page->button);
                        action->setObjectName(choice.name);
                        page->button->addAction(action);
                        connect(action, &QAction::triggered, page, [this, page, review] {
                            if (busy || fence.composing || QApplication::activeModalWidget())
                                return;
                            const auto candidate = locate(snapshot["layout"].toObject(), page->current);
                            if (candidate.tab == page->id && !candidate.task.isEmpty())
                                review(pages->window(), candidate);
                        });
                    };
                    taskAction(focusReview, [page](QWidget *owner, const Ticket &ticket) {
                        reviewRecoveryFocus(owner, ticket, page->reading(ticket).held, page->recoveryDividers());
                    });
                    taskAction(folderReview, [this](QWidget *owner, const Ticket &ticket) {
                        inspectRecoveryFolder(owner, ticket.target["instance"].toObject(), ticket, referenceLog());
                    });
                    taskAction(textReview, [](QWidget *owner, const Ticket &ticket) {
                        reviewOutputSave(owner, ticket.task, ticket.target);
                    });
                    auto *select = new QAction("Select tabs…", page->button);
                    select->setObjectName("selectTabs");
                    select->setShortcut(QKeySequence(Qt::SHIFT | Qt::Key_M));
                    select->setShortcutContext(Qt::WidgetShortcut);
                    select->setAutoRepeat(false);
                    page->button->addAction(select);
                    page->selectTabs = select;
                    connect(select, &QAction::triggered, page, [this, page] {
                        if (!fence.composing && !QApplication::mouseButtons())
                            new TabSelection(list->window(), strip.ordered(), page->button, move->isEnabled(),
                                             [this](const QStringList &ids) { reviewMove(ids, {}); },
                                             [this](const QStringList &ids) { reviewTabs(ids); });
                    });
                    auto *others = new QAction("Park other unpinned tabs…", page->button);
                    others->setObjectName("parkOtherTabs");
                    page->button->addAction(others);
                    page->parkOthers = others;
                    connect(others, &QAction::triggered, page, [this, page] {
                        QStringList ids;
                        for (auto *tab : strip.ordered())
                            if (tab != page->button && !tab->pinned)
                                ids.append(tab->id);
                        reviewTabs(ids);
                    });
                    auto *action = new QAction("Park whole tab…", page->button);
                    action->setObjectName("reviewTabPark");
                    page->button->addAction(action);
                    page->parkReview = action;
                    connect(action, &QAction::triggered, page, [this, page] { reviewTab(page); });
                }
                connect(page->rearrange, &QAction::triggered, this, [this, page] { reviewLayout(page); });
                page->mapChanged = [this, id, page](const QIcon &icon) {
                    if (!presenting && active() == page) updateViewStatus();
                    if (lastTab.value(currentSpace) == id)
                        if (auto *row = rows.value(currentSpace))
                            row->setIcon(icon);
                };
                connect(page->button, &QPushButton::clicked, page, [this, id, page] {
                    if (!focusDesk->isHidden()) {
                        leaveFocus(false);
                        page->setFocus();
                    }
                    lastTab[currentSpace] = id;
                    if (auto *row = rows.value(currentSpace)) {
                        if (RailList::previewTab(row) != id && branchHints.contains(currentSpace)) {
                            clearBranch(currentSpace);
                            updateRail();
                        } else {
                            list->preview(row, row->text(), id, page->revision);
                            row->setIcon(page->button->icon());
                        }
                    }
                });
            }
            const bool revised = !page->revision.isEmpty() && tab["revision"] != page->revision;
            if (revised && page == active()) fence.keys->orderChanged(KeyTable::OrderChange::Panes);
            const auto remembered = id == restored.tab ? focus["dividers"].toObject()["pairs"].toArray() : QJsonArray{};
            page->updateTree(tab, bindings, detailed, claimAll, select, arrival, cold, remembered);
            if (revised) strip.revised(page->button);
            if (id == recovered) {
                page->requestWriters();
                // Inserting the page into an empty stack can transiently
                // focus its root. Restore the split chosen before insertion;
                // an all-minimized tab keeps its tray unless Search named a pane.
                if (select.isEmpty())
                    page->button->click();
                else
                    page->select(select);
            } else if (id == restored.tab) {
                page->select(restored.pane());
            } else if (!select.isEmpty()) {
                page->select(select);
            }
        }
        for (const auto &id : byId.keys()) {
            if (!activeIds.contains(id)) {
                auto *page = byId.take(id);
                strip.remove(std::exchange(page->button, nullptr), page);
                if (retainedIds.contains(id))
                    cached.insert(id, page);
                else
                    delete page;
            }
        }
        for (const auto &id : cached.keys())
            if (!retainedIds.contains(id))
                delete cached.take(id);
        bool savedOwnerLost = focus["ownerUnavailable"].toBool();
        interruptedRuns.clear();
        for (const auto &value : data["unavailable"].toArray()) {
            const auto program = value.toObject(), target = program["target"].toObject();
            const auto ticket = locate(layout, paneId(target));
            if (ticket.task.isEmpty() || ticket.target != target || !program["ownerLoss"].isObject()) continue;
            if (!activeIds.contains(ticket.tab) && !retainedIds.contains(ticket.tab)) continue;
            if (ticket == restored) savedOwnerLost = true;
            if (interruptedWork(program)) interruptedRuns.insert(target["run"].toString());
            if (auto *page = byId.value(ticket.tab, cached.value(ticket.tab)))
                page->interrupt(ticket, program);
        }
        if (!savedOwnerLost && !restored.task.isEmpty()) {
            if (auto *page = byId.value(restored.tab))
                page->restorePosition(restored, {OutputAnchor::fromJson(focus["position"].toObject())});
        }
        updateInterruptions();
        if (entering && select.isEmpty() && byId.contains(preferred))
            byId[preferred]->button->click();
        if (((first && (!passiveStartup || !select.isEmpty())) || entering) && active())
            active()->setFocus();
        if (active())
            lastTab[currentSpace] = active()->id;
        updateRail();
        hasHolds = held > 0;
        parkedHere = localHolds;
        if (countsCurrent) {
            std::sort(localDeadlines.begin(), localDeadlines.end());
            shelfClock.watch(std::move(deadlines), [this, held, localHolds, localPanes, times = std::move(localDeadlines)]
                             (std::optional<ShelfClock::Reading> reading) {
                QString text = localHolds ? QString("Parked · %1").arg(localHolds) : QString("All parked · %1").arg(held);
                if (!reading)
                    text += " · Check time";
                else if (reading->due)
                    text = QString("All parked · %1 · %2 due").arg(held).arg(reading->due);
                parked->setText(text);
                parked->setAccessibleName(text);
                parked->setToolTip("Review holds across local spaces. A deadline never ends a program.");
                actions->shelf(parked, hasHolds);
                std::optional<int> due;
                if (reading) due = int(std::upper_bound(times.cbegin(), times.cend(), reading->now) - times.cbegin());
                spaceStatus->setCounts(SpaceStatus::Counts{int(byId.size()), localPanes, localHolds, int(times.size()), due});
            });
        }
        const auto fault = data["storageFault"].toString();
        storageBlocked = !fault.isEmpty();
        updateViewStatus();
        const auto count = data["temporaryCount"];
        temporary->setVisible(count.toInt() > 0 || (storageBlocked && !readOnly && count.isDouble()));
        updateLauncher();
        const bool skipped = first && data["initialBlocked"].toBool() && !data.contains("interrupted");
        notice->setVisible(storageBlocked || skipped);
        if (storageBlocked) {
            notice->setText(QString("Private storage blocked (%1) · No saved launches. %2 After repair restart the node, not the keeper.")
                                .arg(fault, storageAdvice(data["storageStage"].toString())));
        } else if (skipped) {
            QString advice = "Review Settings → Workspace.";
            if (data["initialShell"].isObject()) {
                const auto issue = hostShellIssue(data["initialShell"].toObject());
                advice = (issue.size() > 180 ? issue.left(179) + "…" : issue) +
                         "\nRepair the program before opening a shell, or relaunch Gentrix with a valid SHELL.";
            } else if (data["initialHomeUnavailable"].toBool()) {
                advice = "Relaunch Gentrix with a valid HOME directory.";
            }
            notice->setText("First shell skipped · Nothing started. " + advice);
        } else if (!focus.isEmpty() && !data.contains("interrupted")) {
            const auto state = focus["state"].toString();
            const auto progress = focus["outputSinceSave"];
            const auto observation = progress.toObject();
            QString message = !restored.task.isEmpty() ? "Saved focus · Viewing only." :
                state == "parked" ? "Saved focus is parked. Use Parked to review it. No input requested." :
                state == "removed" || state == "ended" ? "Saved focus was removed or ended. Check Activity for retained output." :
                "Saved focus unavailable. No input requested. Review it in Settings → Data health.";
            if (savedOwnerLost) message += " Owner unavailable.";
            if (!restored.task.isEmpty()) {
                if (focus["dividers"].isObject()) message += " Saved divider proportions applied.";
                if (focus["dividers"].isNull()) message += " Tab changed; saved proportions skipped.";
                if (progress.isNull()) message += " Output since save unknown.";
                if (observation["newBytes"].isString())
                    message += " PTY output since save: " + observation["newBytes"].toString() + " bytes.";
                if (savedOwnerLost) message += " See Recovery details. Nothing restarted.";
                else if (observation["eof"].toBool()) message += " Output closed.";
                else if (focus["position"].isObject()) message += " Request input to type (Esc if in Review).";
                else message += " Request input to type.";
            }
            notice->setText(message);
            notice->show();
        } else if (!byId.isEmpty() && interrupted && select.isEmpty() && !entering) {
            notice->setText("The focused pane left this tab. Input paused here. Select a pane or press F6 to choose a tab.");
            notice->show();
        }
        // A membership broadcast can arrive just after a lost reply. It
        // cannot settle the request, nor should it erase the lookup ID.
        if (!unconfirmedLayout.isEmpty())
            addNotice(unconfirmedLayout);
        if (!launchWarning.isEmpty())
            addNotice(launchWarning);
    }
    void addNotice(const QString &message)
    {
        notice->setText(notice->isHidden() ? message : notice->text() + "\n" + message);
        notice->show();
    }
    QWidget *rail;
    QToolButton *toggle;
    PlaceTrail *railPlace, *compactPlace;
    SpaceStatus *spaceStatus;
    PressureNotice *pressure;
    QuestionDelivery *delivery;
    QToolButton *reviewReminders;
    WorkspaceActions *actions;
    QPushButton *focusToggle;
    FocusDesk *focusDesk;
    ShelfMotion *motion;
    ShelfClock shelfClock;
    bool folded = false, compact = false, railNarrow = false, narrow = false;
    // Acknowledge only the exact immutable runs shown in this window. New
    // losses while the dialog is open must not be dismissed with the old cut.
    void updateInterruptions()
    {
        qsizetype unseen = 0;
        for (const auto &run : std::as_const(interruptedRuns))
            unseen += !dismissed.contains(run);
        if (unseen)
            interruptions->setText(QString("Recovery · %1 new").arg(unseen));
        interruptions->setVisible(unseen > 0);
    }
    QSet<QString> interruptedRuns, dismissed;
    ActivityCut activityCut;
    QPushButton *interruptions = new QPushButton;
    QPushButton *search, *allTabs, *back, *forward, *last, *recovery, *earlier, *activity, *temporary;
    bool safeKeys;
    QJsonObject builtins, profileKeys;
    QJsonObject activeLook, activeTabs = resolvedTabs("mini_maps", {}, {});
    AgentRail *sections;
    QPushButton *restoreKeys;
    GuideBar *guide = nullptr;
    QStringList recentCommands;
    AgentChoices agentChoices;
    QList<Visit> recent;
    bool presenting = false;
    QJsonObject prior;
    QList<Visit> past, future;
    std::optional<ProjectReading> projectReading;
    std::optional<ActivityReading> activityReading;
    std::optional<InboxReading> inboxReading;
    std::optional<MapReading> mapReading;
    std::optional<ShelfReading> shelfReading;
    QList<LayoutRequest> recentLayout;
    QString unconfirmedLayout;
    QStackedLayout *footer = new QStackedLayout;
    QLabel *pendingShell = new QLabel;
    LaunchProgress progress;
    QByteArray launchErrors;
    QString launchWarning;
    struct {
        QWidget *source = nullptr; // Desk-owned pages or notice.
        QString summary;
        quint64 intent = 0;
    } pendingSpeech;
    bool passiveStartup = false, awaitingPlacement = false;
    QTimer swipeIdle;
    QPointer<QPushButton> armed;
    const QPointingDevice *swipeDevice = nullptr;
    qreal travelX = 0, driftY = 0;
    SearchFilter filter;
    bool browsingAllowed = false;
    QProcess *navigationRead = nullptr;
    QObject *folderRead = nullptr;
    RailList *list;
    SpaceDrop *spaceDrop = nullptr;
    QPushButton *addSpace, *move;
    const QString windowId = QUuid::createUuid().toString(QUuid::Id128);
    QJsonObject snapshot;
    QString currentSpace;
    QHash<QString, QString> lastTab;
    struct TabVisits {
        struct Place { QString tab, pane; } here, prior;
    };
    QHash<QString, TabVisits> tabVisits;
    QString railRenames;
    QHash<QString, QString> branchHints;
    QString checkingSpace;
    QObject *branchRead = nullptr;
    QHash<QString, quint64> lastEntered;
    quint64 spaceVisit = 0;
    QHash<QString, QListWidgetItem *> rows;
    QStackedWidget *pages;
    WorkspaceBody *const body;
    ButtonActivation historyPress{pages->window()};
    quint64 historyRevision = 0;
    InputFence &fence;
    bool readOnly, busy = false, ready = false, storageBlocked = false, layoutOffline = false;
    Strip strip;
    QHash<QString, Page *> byId, cached;
    PaneLinks moving;
    quint64 membership = 0;
    QSet<Page *> releasing;
    qsizetype draining = 0;
    bool releaseFailed = false;
    QLabel *notice, *profileWarning, *coldNotice = new QLabel;
    bool savedFolded = false;
    SpaceLauncher *launcher = nullptr;
    bool hostAllowed = false;
    std::function<void()> reloadProfile;
    QPointer<ProjectInspector> panel;
    QPushButton *inspectorChoice = nullptr;
    bool sheetOpen = false;
    QPointer<QWidget> inspectorOrigin;
    quint64 inspectorIntent = 0;
    QHash<QString, QPushButton *> inspectorViews;
    QPushButton *files, *changes;
    QPushButton *projects, *create, *split, *park, *parked, *reload, *operations, *settings = nullptr, *observePower = nullptr;
    quint64 visit = 0, styleRevision = 0;
    QString keeper;
    quint64 revision = 0;
    LayoutWatch watcher;
    QTimer refresh;
    bool detailed = false, hasHolds = false, countsCurrent = false;
    int parkedHere = 0;
};
} // namespace

QSize WorkspaceBody::minimumSize() const
{
    auto size = QHBoxLayout::minimumSize();
    for (auto *panel : {navigation, inspector}) {
        if (!panel) continue;
        const int index = indexOf(panel);
        if (index < 0) continue;
        auto *item = itemAt(index);
        if (!item->isEmpty()) size.rwidth() -= item->minimumSize().width() + spacing();
    }
    return size;
}

void openWorkspace(QStackedWidget *pages, QHBoxLayout *header, WorkspaceBody *body, InputFence &fence,
                   bool readOnly, Strip strip, const QString &directory, DeskStart start)
{
    new Workspace(pages, header, body, fence, readOnly, std::move(strip), directory, start);
}
