#include "colors.h"
#include "arrange.h"
#include "keys.h"
#include "layout_preview.h"
#include "search.h"
#include "scene.h"
#include "tool_picker.h"

#include <QAccessibleWidget>
#include <QApplication>
#include <QAction>
#include <QButtonGroup>
#include <QDialog>
#include <QDir>
#include <QGridLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMouseEvent>
#include <QPainter>
#include <QPushButton>
#include <QSpinBox>
#include <QSysInfo>
#include <QToolButton>
#include <QVBoxLayout>
#include <utility>

namespace {
class SplitDialog final : public QDialog {
public:
    using QDialog::QDialog;
    ButtonActivation activation{this};
    quint64 intent = 0;
    bool shareEdited = false;

    void changed()
    {
        activation.cancel();
        ++intent;
    }
};

// A wrapped destination can take another line after the dialog is shown.
// Shrink the miniature, never the native caption or its shortcut.
class SplitEdge final : public QToolButton {
public:
    SplitEdge()
    {
        setToolButtonStyle(Qt::ToolButtonTextUnderIcon);
        setIconSize(full);
        setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Preferred);
    }

    QSize sizeHint() const override
    {
        // The preferred size must not fall with the current icon size.
        auto size = QToolButton::sizeHint();
        size.setWidth(qMax(size.width(), full.width() + 16));
        size.rheight() += full.height() - iconSize().height();
        return size;
    }

    QSize minimumSizeHint() const override { return sizeHint() - QSize(0, full.height() - minimumPreview); }

protected:
    void resizeEvent(QResizeEvent *event) override
    {
        QToolButton::resizeEvent(event);
        const auto room = full.height() - qMax(0, sizeHint().height() - height());
        const auto fitted = full.scaled(full.width(), qMax(minimumPreview, room), Qt::KeepAspectRatio);
        if (fitted != iconSize()) setIconSize(fitted);
    }

private:
    static constexpr QSize full{136, 74};
    static constexpr int minimumPreview = 32;
};

class SplitContent final : public QPushButton {
public:
    SplitContent() : QPushButton("&Open here…")
    {
        setObjectName("splitContent");
        setAutoDefault(false);
        setEnabled(false);
        setToolTip("Choose what to put here. Review the placement before opening.");
    }

    SplitSource source;
    SplitTool tool = SplitTool::Shell;
};

// Only the private widget geometry changes. In particular no pointer move
// acquires a grant or sends a resize to a program.
class Seam final : public QSplitterHandle {
public:
    Seam(Qt::Orientation axis, QSplitter *split, QWidget *page, const std::function<void(QSplitter *)> &committed)
        : QSplitterHandle(axis, split), page(page), committed(committed)
    {
        QAccessible::registerAccessibleInterface(new Accessible(this));
        auto *scene = page->window()->findChild<DeskScene *>("deskScene", Qt::FindDirectChildrenOnly);
        const auto surface = [this, scene] {
            flush = scene->panelFinish() == "Flush";
            update();
        };
        connect(scene, &DeskScene::finishChanged, this, surface);
        surface();
        setFocusPolicy(Qt::StrongFocus);
        setAccessibleName(horizontal() ? "Column divider" : "Row divider");
        setContextMenuPolicy(Qt::ActionsContextMenu);
        auto action = [this](const QString &title, int delta) {
            auto *item = new QAction(title, this);
            addAction(item);
            connect(item, &QAction::triggered, this, [this, delta] {
                if (delta)
                    step(delta);
                else
                    center();
            });
        };
        action(horizontal() ? "Move left" : "Move up", -3);
        action("Center pair", 0);
        action(horizontal() ? "Move right" : "Move down", 3);
        split->installEventFilter(this);
    }

private:
    class Accessible final : public QAccessibleWidget, public QAccessibleValueInterface {
    public:
        explicit Accessible(Seam *seam) : QAccessibleWidget(seam, QAccessible::Splitter), seam(seam) {}
        void *interface_cast(QAccessible::InterfaceType type) override
        {
            if (type == QAccessible::ValueInterface) return static_cast<QAccessibleValueInterface *>(this);
            return QAccessibleWidget::interface_cast(type);
        }
        QAccessible::State state() const override
        {
            auto result = QAccessibleWidget::state();
            result.readOnly = dividerFixed(seam->splitter());
            result.pressed = seam->dragging;
            return result;
        }
        QVariant currentValue() const override { return seam->position(); }
        QVariant minimumValue() const override { return seam->range().first; }
        QVariant maximumValue() const override { return seam->range().second; }
        QVariant minimumStepSize() const override { return 1; }
        void setCurrentValue(const QVariant &value) override
        {
            bool ok;
            const int pixels = value.toInt(&ok);
            if (ok && seam->isEnabled() && seam->isVisible() && !seam->dragging && !QApplication::activeModalWidget())
                seam->place(pixels);
        }
    private:
        Seam *seam;
    };

    bool horizontal() const { return orientation() == Qt::Horizontal; }
    int coordinate(QPoint p) const { return horizontal() ? p.x() : p.y(); }
    int position() const { return coordinate(pos()); }
    int extent() const
    {
        return horizontal() ? splitter()->width() - width() : splitter()->height() - height();
    }
    // Splitter order and handle positions are physical, including in RTL.
    std::pair<int, int> range() const
    {
        const int span = extent();
        if (!isVisible() || span < 2 || splitter()->count() != 2 || dividerFixed(splitter())) return {position(), position()};
        int first, last;
        splitter()->getRange(1, &first, &last);
        if (last < first) return {position(), position()};
        const int margin = (span + 9) / 10;
        return {qBound(first, margin, last), qBound(first, span - margin, last)};
    }
    void describe()
    {
        const int total = extent();
        if (!isVisible() || total <= 0)
            return;
        const int pixels = position();
        const auto location = QString("%1% from %2 (%3 pixels)").arg(qRound(100.0 * pixels / total))
            .arg(horizontal() ? "left" : "top").arg(pixels);
        setAccessibleDescription(location + (dividerFixed(splitter())
            ? ". Fixed share in this window. L releases the share. Escape returns to the pane."
            : ". Arrows resize, Shift for fine steps, Home and End for limits, Enter to center. L fixes the share. Escape returns to the pane."));
        setToolTip(accessibleName() + " · " + accessibleDescription());
        if (announced != pixels) {
            announced = pixels;
            QAccessibleValueChangeEvent change(this, pixels);
            QAccessible::updateAccessibility(&change);
        }
    }
    void place(int value)
    {
        const auto [low, high] = range();
        const int before = position();
        const int next = qBound(low, value, high);
        if (next == before) return;
        if (dragging && original.isEmpty()) original = splitter()->saveState();
        moveSplitter(next);
        if (!dragging && position() != before) committed(splitter());
    }
    void center() { place(extent() / 2); }
public:
    static Seam *captured(const QWidget *owner)
    {
        // FocusOut ends the gesture. Never take another window's capture.
        auto *seam = dynamic_cast<Seam *>(QApplication::focusWidget());
        return seam && seam->dragging && seam->page == owner ? seam : nullptr;
    }
    void step(int percent) { place(position() + qRound(extent() * percent / 100.0)); }
    void protect(bool fixed)
    {
        cancel();
        for (auto *action : actions()) {
            if (action->isCheckable()) action->setChecked(fixed);
            else action->setEnabled(!fixed);
        }
        setCursor(fixed ? Qt::ArrowCursor : horizontal() ? Qt::SplitHCursor : Qt::SplitVCursor);
        describe();
        update();
        QAccessible::State fields;
        fields.readOnly = true;
        QAccessibleStateChangeEvent change(this, fields);
        QAccessible::updateAccessibility(&change);
    }
    void cancel()
    {
        if (!dragging)
            return;
        setDragging(false);
        // A constrained pair's visible sizes are not its preferred weights.
        // Restoring only the old pixel boundary would silently commit them.
        if (!original.isEmpty()) {
            splitter()->restoreState(std::exchange(original, QByteArray()));
            // restoreState doesn't notify the tab and space maps.
            emit splitter()->splitterMoved(position(), 1);
        }
    }
private:
    void setDragging(bool active)
    {
        dragging = active;
        if (active) page->installEventFilter(this);
        else page->removeEventFilter(this);
        update();
        QAccessible::State fields;
        fields.pressed = true;
        QAccessibleStateChangeEvent change(this, fields);
        QAccessible::updateAccessibility(&change);
    }
    bool eventFilter(QObject *, QEvent *event) override
    {
        if (dragging && (event->type() == QEvent::Resize || event->type() == QEvent::LayoutDirectionChange))
            cancel();
        return false;
    }
    bool event(QEvent *event) override
    {
        switch (event->type()) {
        case QEvent::WindowDeactivate:
        case QEvent::FocusOut:
        case QEvent::UngrabMouse:
        case QEvent::TouchCancel:
        case QEvent::EnabledChange:
        case QEvent::LayoutDirectionChange:
        case QEvent::Hide:
            cancel();
            break;
        case QEvent::Show:
        case QEvent::FocusIn:
        case QEvent::Move:
        case QEvent::Resize:
            describe();
            break;
        default: break;
        }
        return QSplitterHandle::event(event);
    }
    void mousePressEvent(QMouseEvent *event) override
    {
        if (event->button() != Qt::LeftButton)
            return;
        setFocus(Qt::MouseFocusReason);
        if (!hasFocus() || dividerFixed(splitter())) return;
        start = position();
        origin = coordinate(event->globalPosition().toPoint());
        setDragging(true);
    }
    void mouseMoveEvent(QMouseEvent *event) override
    {
        if (dragging)
            place(start + coordinate(event->globalPosition().toPoint()) - origin);
    }
    void mouseReleaseEvent(QMouseEvent *event) override
    {
        if (event->button() != Qt::LeftButton || !dragging)
            return;
        if (position() == start || !splitter()->rect().contains(mapTo(splitter(), event->position().toPoint()))) {
            cancel();
            return;
        }
        setDragging(false);
        original.clear();
        committed(splitter());
    }
    void mouseDoubleClickEvent(QMouseEvent *event) override
    {
        if (event->button() == Qt::LeftButton) {
            cancel();
            center();
        }
    }
    void keyPressEvent(QKeyEvent *key) override
    {
        if (key->key() == Qt::Key_Escape) {
            cancel();
            page->setFocus();
            return;
        }
        if (dragging)
            return;
        const int delta = key->modifiers().testFlag(Qt::ShiftModifier) ? 1 : 3;
        const int k = key->key();
        if (k == (horizontal() ? Qt::Key_Left : Qt::Key_Up))
            step(-delta);
        else if (k == (horizontal() ? Qt::Key_Right : Qt::Key_Down))
            step(delta);
        else if (k == Qt::Key_Home)
            place(0);
        else if (k == Qt::Key_End)
            place(extent());
        else if (k == Qt::Key_Enter || k == Qt::Key_Return)
            center();
        else
            QSplitterHandle::keyPressEvent(key);
    }
    void paintEvent(QPaintEvent *) override
    {
        QPainter painter(this);
        if (dragging) {
            painter.fillRect(rect(), palette().highlight());
            painter.fillRect(horizontal() ? rect().adjusted(3, 0, -3, 0) : rect().adjusted(0, 3, 0, -3),
                             palette().highlightedText());
            return;
        }
        const auto role = hasFocus() ? QPalette::BrightText : underMouse() ? QPalette::Link : QPalette::Mid;
        // Join the panels visually without reducing the drag or focus target.
        if (flush) painter.fillRect(rect(), palette().base());
        const int inset = flush && role == QPalette::Mid ? 3 : 2;
        painter.fillRect(horizontal() ? rect().adjusted(inset, 0, -inset, 0) : rect().adjusted(0, inset, 0, -inset),
                         palette().color(role));
        if (dividerFixed(splitter())) {
            // Crossbars stay visible even with flush panel borders.
            const auto mid = rect().center();
            for (int offset : {-3, 3})
                painter.fillRect(horizontal() ? QRect(0, mid.y() + offset, width(), 2) : QRect(mid.x() + offset, 0, 2, height()),
                                 palette().text());
        }
    }
    QWidget *page;
    const std::function<void(QSplitter *)> &committed;
    QByteArray original;
    int start = 0, origin = 0, announced = -1;
    bool dragging = false, flush = false;
};

class Divider final : public QSplitter {
public:
    Divider(Qt::Orientation axis, QWidget *page, std::function<void(QSplitter *)> committed,
            std::function<void(QSplitter *)> review, std::function<void()> protectionChanged)
        : QSplitter(axis), page(page), committed(std::move(committed)), review(std::move(review)),
          protectionChanged(std::move(protectionChanged))
    {
        // Left and right in the shared tree, maps and placement reviews
        // name physical sides, not the reading order of this window.
        setLayoutDirection(Qt::LeftToRight);
        setAccessibleName(axis == Qt::Horizontal ? "Horizontal split" : "Vertical split");
        setChildrenCollapsible(false);
        setHandleWidth(dividerWidth);
    }
private:
    QSplitterHandle *createHandle() override
    {
        // A swap can make the previously hidden first handle the active seam.
        auto *seam = new Seam(orientation(), this, page, committed);
        auto *share = new QAction("Set divider share…", seam);
        share->setObjectName("setDividerShare");
        seam->addAction(share);
        connect(share, &QAction::triggered, seam, [this, seam] {
            if (seam->isVisible()) review(this);
        });
        auto *fixed = new QAction("Fix share in this window", seam);
        fixed->setObjectName("fixDivider");
        fixed->setCheckable(true);
        fixed->setShortcut(Qt::Key_L);
        fixed->setShortcutContext(Qt::WidgetShortcut);
        fixed->setAutoRepeat(false);
        seam->addAction(fixed);
        connect(fixed, &QAction::triggered, seam, [this, seam, fixed](bool checked) {
            if (!seam->isVisible() || QApplication::activeModalWidget()) {
                fixed->setChecked(dividerFixed(this));
                return;
            }
            setDividerFixed(this, checked);
            protectionChanged();
        });
        return seam;
    }
    QWidget *page;
    const std::function<void(QSplitter *)> committed, review;
    const std::function<void()> protectionChanged;
};
} // namespace

QSplitter *makeDivider(Qt::Orientation axis, QWidget *page, std::function<void(QSplitter *)> committed,
                       std::function<void(QSplitter *)> review, std::function<void()> protectionChanged)
{
    return new Divider(axis, page, std::move(committed), std::move(review), std::move(protectionChanged));
}

bool dividerFixed(const QSplitter *split)
{
    return split->property("fixedShare").toBool();
}

void setDividerFixed(QSplitter *split, bool fixed)
{
    split->setProperty("fixedShare", fixed);
    for (int i = 0; i < split->count(); ++i)
        static_cast<Seam *>(split->handle(i))->protect(fixed);
}

bool dividerCaptured(const QWidget *page)
{
    return Seam::captured(page) != nullptr;
}

void cancelDividerDrag(const QWidget *page)
{
    if (auto *seam = Seam::captured(page)) seam->cancel();
}

void moveDivider(QSplitter *branch, int percent)
{
    static_cast<Seam *>(branch->handle(1))->step(percent);
}

QString splitSide(const QString &action)
{
    const auto side = action.mid(6);
    return side == "up" ? "above" : side == "down" ? "below" : side;
}

QDialog *chooseSplit(QWidget *parent, const QString &space, const Ticket &target,
                     bool hostAllowed, const QString &project, const QString &best, std::function<QIcon(const QString &, int)> preview,
                     const QList<SplitSource> &existing, std::function<void(SplitPlan, SplitSource, SplitTool)> commit,
                     const QString &selected, const KeyTable &keys, bool autoBalance)
{
    const auto pane = target.pane();
    auto *dialog = new SplitDialog(parent->window());
    dialog->setAttribute(Qt::WA_WindowPropagation);
    QObject::connect(dialog, &QDialog::rejected, parent, [parent] { parent->setFocus(); });
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Split pane");
    dialog->setObjectName("splitPlacement");
    auto *box = new QVBoxLayout(dialog);
    box->setContentsMargins(18, 12, 18, 12);
    box->setSpacing(7);
    auto label = [box](const QString &text) {
        auto *line = new QLabel(text);
        line->setTextFormat(Qt::PlainText);
        line->setWordWrap(true);
        box->addWidget(line);
        return line;
    };
    auto *heading = label("Split · Local · " + QSysInfo::machineHostName() + " / " + space);
    heading->setStyleSheet("font-size: 17px; font-weight: 600");
    label("Tab " + target.tab + " · Revision " + target.revision + "\nPane " + pane)->setObjectName("splitTarget");
    if (autoBalance)
        label("Auto-balance on · Untouched rows or columns adjust here. Editing the share keeps this pair’s ratio.")
            ->setObjectName("splitBalance");
    auto *options = new QHBoxLayout;
    box->addLayout(options);
    const auto fitKey = keys.shortcut("split.best");
    auto *fit = new QPushButton("&Best fit · " + best + (fitKey.isEmpty() ? QString() : " · " + fitKey));
    fit->setObjectName("splitBest");
    fit->setToolTip("Choose the side with more room for two terminals. Review before opening.");
    fit->setAutoDefault(false);
    options->addWidget(fit);
    options->addStretch();
    auto *share = new QSpinBox;
    share->setObjectName("splitShare");
    share->setRange(10, 90);
    share->setSuffix("%");
    share->setValue(50);
    share->setMinimumWidth(80);
    share->setAccessibleName(hostAllowed ? "New pane share in this window" : "Moved pane share in this window");
    auto *name = new QLabel(hostAllowed ? "New pane (+) &share" : "Moved pane (+) &share");
    name->setBuddy(share);
    options->addWidget(name);
    options->addWidget(share);
    auto *grid = new QGridLayout;
    box->addLayout(grid);
    auto *group = new QButtonGroup(dialog);
    auto *handoff = new QHBoxLayout;
    box->addLayout(handoff);
    const QString dockNote = "Copy: dock side and IDs only. Minimum pane sizes may limit the local share.";
    const QString restrictedNote = "Existing panes only · Host launches unavailable.";
    auto *boundary = new QLabel(hostAllowed ? dockNote : restrictedNote);
    boundary->setWordWrap(true);
    handoff->addWidget(boundary, 1);
    auto *copy = new LayoutPreview(dialog->activation);
    copy->setVisible(hostAllowed);
    handoff->addWidget(copy);
    auto *content = new SplitContent;
    auto *choice = label("Select a side or Window to continue.");
    choice->setObjectName("splitChoice");
    auto *actions = new QHBoxLayout;
    box->addLayout(actions);
    actions->addWidget(content);
    actions->addStretch();
    auto *cancel = new QPushButton("Cancel");
    cancel->setDefault(true);
    actions->addWidget(cancel);
    auto *open = new QPushButton(hostAllowed ? "Open host shell" : "Review move…");
    open->setAutoDefault(false);
    open->setEnabled(false);
    open->setObjectName("splitOpen");
    deskStyle(open, "QPushButton:enabled { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; } QPushButton:focus { border: 2px solid palette(window-text); }");
    actions->addWidget(open);
    int i = 0;
    const auto path = project.isEmpty() ? QDir::homePath() : "Project " + project;
    for (const auto &side : {QString("left"), QString("right"), QString("above"), QString("below"), QString("window")}) {
        const bool window = side == "window";
        auto *item = window ? new QToolButton : new SplitEdge;
        item->setObjectName(side);
        item->setCheckable(true);
        const auto action = "split." + (side == "above" ? QString("up") : side == "below" ? QString("down") : side);
        const auto mapping = keys.shortcut(action);
        item->setText(side.left(1).toUpper() + side.mid(1) + "  ·  " + (mapping.isEmpty() ? "Unbound" : mapping));
        if (window) {
            item->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
            item->setIconSize(QSize(96, 52));
            item->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Minimum);
            item->setToolTip("Float the incoming pane here. Its shared tile docks " + best + ".");
        }
        item->setIcon(preview(side, share->value()));
        if (side == best)
            QObject::connect(fit, &QPushButton::clicked, item, &QToolButton::click);
        deskStyle(item, R"(
            QToolButton { background: palette(button); border: 1px solid palette(mid); border-radius: 8px; padding: 7px; }
            QToolButton:hover { background: palette(midlight); }
            QToolButton:checked { color: palette(link); background: palette(alternate-base); border-color: palette(bright-text); }
            QToolButton:focus { border-color: palette(window-text); }
        )");
        group->addButton(item);
        grid->addWidget(item, i / 2, i % 2, 1, window ? 2 : 1);
        ++i;
        if (selected == side)
            item->setChecked(true);
    }
    const auto describe = [dialog, group, content, choice, open, path, best, project, copy, boundary, dockNote, restrictedNote, target, hostAllowed] {
        dialog->changed();
        copy->reset();
        auto *button = group->checkedButton();
        if (!button) return;
        const auto side = button->objectName();
        content->setEnabled(true);
        const bool moving = !content->source.tab.isEmpty();
        const bool launch = hostAllowed && !moving;
        copy->setVisible(launch);
        boundary->setText(moving ? "Copy the transfer request in Review move." : launch ? dockNote : restrictedNote);
        if (launch) {
            copy->verified(LayoutPreview::single(target.target["instance"].toObject(), target.tab, target.revision, "pane.split",
                {{"kind", "split"}, {"anchor", target.pane()}, {"side", side == "window" ? best : side}}));
        }
        const auto where = side == "window" ? "Float here · Other windows and recovery: tile " + best : side;
        if (launch) {
            auto pending = path;
            switch (content->tool) {
            case SplitTool::Shell:
                open->setText("Open host shell");
                break;
            case SplitTool::Folder:
                pending = project.isEmpty() ? QString("Folder pending review") : path + " · Limits pending review";
                open->setText(project.isEmpty() ? "Review folder…" : "Review limits…");
                break;
            case SplitTool::Program:
            case SplitTool::Agent: {
                const bool agent = content->tool == SplitTool::Agent;
                pending = agent ? "Agent command pending review" : "Program pending review";
                if (!project.isEmpty()) pending += " · " + path;
                open->setText(agent ? "Choose agent…" : "Choose program…");
                break;
            }
            }
            choice->setText("New pane · " + where + " · " + pending);
        } else {
            choice->setText(moving ? "Move pane " + content->source.pane + " · " + where + " · Same job and folder. No new shell." :
                                     "Choose a pane in Open here → Existing tab · " + where);
            open->setText("Review move…");
        }
        open->setEnabled(moving || launch);
        if (dialog->isVisible()) dialog->adjustSize();
    };
    QObject::connect(group, &QButtonGroup::buttonToggled, dialog, describe);
    const auto edited = [dialog] {
        dialog->shareEdited = true;
        dialog->changed();
    };
    QObject::connect(share, &QSpinBox::valueChanged, dialog, edited);
    QObject::connect(share->findChild<QLineEdit *>(), &QLineEdit::textEdited, dialog, edited);
    dialog->activation.bind(content,
                     [dialog, parent, space, pane, project, group, share, content, existing, describe, hostAllowed, keys = keys.listKeys("palette")] {
        const auto side = group->checkedButton()->objectName();
        const auto percent = share->value();
        const auto select = [content, describe, dialog, offered = dialog->intent](SplitTool tool, const SplitSource &source = {}) {
            if (offered != dialog->intent) return;
            content->source = source;
            content->tool = tool;
            describe();
        };
        QList<ToolGroup> groups;
        if (hostAllowed) {
            auto terminal = terminalTools(project, true, [select] { select(SplitTool::Shell); }, [select] { select(SplitTool::Folder); });
            terminal.choices.append(programTool(project, [select] { select(SplitTool::Program); }));
            groups.append(std::move(terminal));
        }
        if (!existing.isEmpty()) {
            ToolGroup peers{"Existing tab", "Reuse a running job from another tab in this space and project. No new shell.", {}};
            for (const auto &source : existing) {
                peers.choices.append({"Move pane " + source.pane.left(6) + " · " + source.label,
                                      "Tab " + source.tab + "\nPane " + source.pane, {}, [source, select] { select(SplitTool::Shell, source); }});
            }
            groups.append(std::move(peers));
        }
        if (hostAllowed) groups.append(agentTool([select] { select(SplitTool::Agent); }));
        chooseTool(parent->window(), "Open here", space + " · " + side + " · " + QString::number(percent) +
                   "%\nBeside pane " + pane, std::move(groups), keys, dialog);
    });
    describe();
    QObject::connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
    QObject::connect(share, &QSpinBox::valueChanged, parent, [group, preview = std::move(preview)](int percent) {
        for (auto *button : group->buttons())
            button->setIcon(preview(button->objectName(), percent));
    });
    dialog->activation.bind(open, [dialog, group, share, content, pane, best, commit = std::move(commit)] {
        const auto side = group->checkedButton()->objectName();
        const bool window = side == "window";
        const SplitPlan plan{pane, window ? best : side, share->value(), window, dialog->shareEdited};
        const auto tool = content->tool;
        if (!content->source.tab.isEmpty())
            commit(plan, content->source, tool);
        else if (acceptLayer(dialog))
            commit(plan, {}, tool);
    });
    dialog->open();
    return dialog;
}
