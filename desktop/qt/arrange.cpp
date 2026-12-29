#include "colors.h"
#include "arrange.h"
#include "keys.h"

#include <QAction>
#include <QButtonGroup>
#include <QComboBox>
#include <QDialog>
#include <QDir>
#include <QGridLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QMouseEvent>
#include <QPainter>
#include <QPushButton>
#include <QSpinBox>
#include <QSysInfo>
#include <QToolButton>
#include <QVBoxLayout>
#include <utility>

namespace {
// Only the private widget geometry changes. In particular no pointer move
// acquires a grant or sends a resize to a program.
class Seam final : public QSplitterHandle {
public:
    Seam(Qt::Orientation axis, QSplitter *split, QWidget *page, const std::function<void(QSplitter *)> &committed)
        : QSplitterHandle(axis, split), page(page), committed(committed)
    {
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
        connect(split, &QSplitter::splitterMoved, this, [this] { describe(); });
    }

private:
    bool horizontal() const { return orientation() == Qt::Horizontal; }
    int coordinate(QPoint p) const { return horizontal() ? p.x() : p.y(); }
    int extent() const
    {
        return horizontal() ? splitter()->width() - width() : splitter()->height() - height();
    }
    void describe()
    {
        const int total = extent();
        if (!isVisible() || total <= 0)
            return;
        const auto position = QString("%1% from %2").arg(qRound(100.0 * coordinate(pos()) / total))
            .arg(horizontal() ? "left" : "top");
        setAccessibleDescription(position + ". Arrows resize, Shift for fine steps, Home and End for limits, Enter to center. Escape returns to the pane.");
        setToolTip(accessibleName() + " · " + accessibleDescription());
    }
    void place(int value)
    {
        const int span = extent();
        if (span > 0) {
            const int margin = (span + 9) / 10;
            // QSplitter also enforces the minimum of each entire subtree.
            const int before = coordinate(pos());
            moveSplitter(qBound(margin, value, span - margin));
            if (!dragging && coordinate(pos()) != before)
                committed(splitter());
        }
    }
    void center() { place(extent() / 2); }
public:
    void step(int percent) { place(coordinate(pos()) + qRound(extent() * percent / 100.0)); }
private:
    void cancel()
    {
        if (!dragging)
            return;
        dragging = false;
        moveSplitter(start);
    }
    bool event(QEvent *event) override
    {
        switch (event->type()) {
        case QEvent::WindowDeactivate:
        case QEvent::FocusOut:
        case QEvent::UngrabMouse:
        case QEvent::TouchCancel:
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
        start = coordinate(pos());
        origin = coordinate(event->globalPosition().toPoint());
        dragging = true;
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
        if (!splitter()->rect().contains(mapTo(splitter(), event->position().toPoint()))) {
            cancel();
            return;
        }
        dragging = false;
        if (coordinate(pos()) != start)
            committed(splitter());
    }
    void mouseDoubleClickEvent(QMouseEvent *event) override
    {
        if (event->button() == Qt::LeftButton) {
            dragging = false;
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
        const auto role = hasFocus() ? QPalette::BrightText : underMouse() ? QPalette::Link : QPalette::Mid;
        painter.fillRect(horizontal() ? rect().adjusted(2, 0, -2, 0) : rect().adjusted(0, 2, 0, -2), palette().color(role));
    }
    QWidget *page;
    const std::function<void(QSplitter *)> &committed;
    int start = 0, origin = 0;
    bool dragging = false;
};

class Divider final : public QSplitter {
public:
    Divider(Qt::Orientation axis, QWidget *page, std::function<void(QSplitter *)> committed)
        : QSplitter(axis), page(page), committed(std::move(committed))
    {
        setAccessibleName(axis == Qt::Horizontal ? "Horizontal split" : "Vertical split");
        setChildrenCollapsible(false);
        setHandleWidth(8);
    }
private:
    QSplitterHandle *createHandle() override { return new Seam(orientation(), this, page, committed); }
    QWidget *page;
    const std::function<void(QSplitter *)> committed;
};
} // namespace

QSplitter *makeDivider(Qt::Orientation axis, QWidget *page, std::function<void(QSplitter *)> committed)
{
    return new Divider(axis, page, std::move(committed));
}

void moveDivider(QSplitter *branch, int percent)
{
    static_cast<Seam *>(branch->handle(1))->step(percent);
}

QDialog *chooseSplit(QWidget *parent, const QString &space, const QString &tab, const QString &pane,
                     const QString &project, const QString &best, std::function<QIcon(const QString &, int)> preview,
                     const QList<SplitSource> &existing, std::function<void(SplitPlan, SplitSource, bool)> commit,
                     const QString &selected, const KeyTable &keys)
{
    auto *dialog = new QDialog(parent->window());
    dialog->setAttribute(Qt::WA_WindowPropagation);
    QObject::connect(dialog, &QDialog::rejected, parent, [parent] { parent->setFocus(); });
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Split pane");
    dialog->setObjectName("splitPlacement");
    auto *box = new QVBoxLayout(dialog);
    box->setContentsMargins(18, 16, 18, 16);
    box->setSpacing(10);
    auto label = [box](const QString &text) {
        auto *line = new QLabel(text);
        line->setTextFormat(Qt::PlainText);
        line->setWordWrap(true);
        box->addWidget(line);
        return line;
    };
    auto *heading = label("Split · Local · " + QSysInfo::machineHostName() + " / " + space);
    heading->setStyleSheet("font-size: 17px; font-weight: 600");
    label("Tab " + tab + "\nPane " + pane)->setObjectName("splitTarget");
    auto *options = new QHBoxLayout;
    box->addLayout(options);
    auto *fit = new QPushButton("&Best fit · " + best);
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
    share->setAccessibleName("New pane share in this window");
    auto *name = new QLabel("New pane (+) &share");
    name->setBuddy(share);
    options->addWidget(name);
    options->addWidget(share);
    auto *grid = new QGridLayout;
    box->addLayout(grid);
    auto *group = new QButtonGroup(dialog);
    label("Local dock share · Minimum tile sizes may limit it.");
    QComboBox *content = nullptr;
    if (!existing.isEmpty()) {
        auto *row = new QHBoxLayout;
        box->addLayout(row);
        auto *name = new QLabel("&Open here");
        row->addWidget(name);
        content = new QComboBox;
        content->setAccessibleName("Open here");
        content->setObjectName("splitContent");
        content->setEnabled(false);
        content->setMinimumContentsLength(20);
        content->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        name->setBuddy(content);
        row->addWidget(content, 1);
        content->addItem("New host shell");
        for (const auto &source : existing) {
            content->addItem("Move pane " + source.pane.left(6) + " · " + source.label, source.pane);
            content->setItemData(content->count() - 1, "Tab " + source.tab + "\nPane " + source.pane, Qt::ToolTipRole);
        }
        deskStyle(content, "QComboBox { padding: 5px; background: palette(base); border: 1px solid palette(mid); }"
                           "QComboBox:focus { border-color: palette(link); }");
    }
    auto *choice = label("Select a side or Window to continue.");
    choice->setObjectName("splitChoice");
    auto *actions = new QHBoxLayout;
    box->addLayout(actions);
    QPushButton *folder = nullptr;
    if (project.isEmpty()) {
        folder = new QPushButton("Choose &folder…");
        folder->setObjectName("splitFolder");
        folder->setToolTip("Review the pane’s current directory or choose another host folder.");
        folder->setAutoDefault(false);
        folder->setEnabled(false);
        actions->addWidget(folder);
    }
    actions->addStretch();
    auto *cancel = new QPushButton("Cancel");
    cancel->setDefault(true);
    actions->addWidget(cancel);
    auto *open = new QPushButton("Open host shell");
    open->setAutoDefault(false);
    open->setEnabled(false);
    open->setObjectName("splitOpen");
    deskStyle(open, "QPushButton:enabled { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; } QPushButton:focus { border: 2px solid palette(window-text); }");
    actions->addWidget(open);
    int i = 0;
    const auto path = project.isEmpty() ? QDir::homePath() : "Project " + project;
    for (const auto &side : {QString("left"), QString("right"), QString("above"), QString("below"), QString("window")}) {
        const bool window = side == "window";
        auto *item = new QToolButton;
        item->setObjectName(side);
        item->setCheckable(true);
        item->setToolButtonStyle(window ? Qt::ToolButtonTextBesideIcon : Qt::ToolButtonTextUnderIcon);
        const auto action = "split." + (side == "above" ? QString("up") : side == "below" ? QString("down") : side);
        const auto mapping = keys.shortcut(action);
        item->setText(side.left(1).toUpper() + side.mid(1) + "  ·  " + (mapping.isEmpty() ? "Unbound" : mapping));
        item->setIconSize(window ? QSize(96, 52) : QSize(136, 74));
        if (window)
            item->setToolTip("Float the incoming pane here. Its shared tile docks " + best + ".");
        item->setIcon(preview(side, share->value()));
        if (side == best)
            QObject::connect(fit, &QPushButton::clicked, item, &QToolButton::click);
        deskStyle(item, R"(
            QToolButton { background: palette(button); border: 1px solid palette(mid); border-radius: 8px; padding: 7px; }
            QToolButton:hover { background: palette(midlight); }
            QToolButton:checked { color: palette(link); background: palette(alternate-base); border-color: palette(bright-text); }
            QToolButton:focus { border-color: palette(window-text); }
        )");
        item->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Minimum);
        group->addButton(item);
        grid->addWidget(item, i / 2, i % 2, 1, window ? 2 : 1);
        ++i;
        if (selected == side)
            item->setChecked(true);
    }
    const auto describe = [dialog, group, content, choice, open, folder, path, best] {
        auto *button = group->checkedButton();
        if (!button)
            return;
        const auto side = button->objectName();
        if (content)
            content->setEnabled(true);
        const bool moving = content && content->currentIndex() > 0;
        if (folder)
            folder->setEnabled(!moving);
        const auto where = side == "window" ? "Float here · Other windows and recovery: tile " + best : side;
        choice->setText(moving ? "Move · " + where + " · Same job and folder. No new shell." : "New pane · " + where + " · " + path);
        open->setText(moving ? "Review move…" : "Open host shell");
        open->setEnabled(true);
        if (dialog->isVisible())
            dialog->adjustSize();
    };
    QObject::connect(group, &QButtonGroup::buttonToggled, dialog, describe);
    if (content)
        QObject::connect(content, &QComboBox::currentIndexChanged, dialog, describe);
    describe();
    QObject::connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
    QObject::connect(share, &QSpinBox::valueChanged, parent, [group, preview = std::move(preview)](int percent) {
        for (auto *button : group->buttons())
            button->setIcon(preview(button->objectName(), percent));
    });
    const auto submit = [dialog, group, share, content, existing, pane, best, commit = std::move(commit)](bool chooseFolder) {
        const auto side = group->checkedButton()->objectName();
        const bool window = side == "window";
        const SplitPlan plan{pane, window ? best : side, share->value(), window};
        if (content && content->currentIndex() > 0) {
            commit(plan, existing.at(content->currentIndex() - 1), false);
        } else {
            dialog->accept();
            commit(plan, {}, chooseFolder);
        }
    };
    QObject::connect(open, &QPushButton::clicked, parent, [submit] { submit(false); });
    if (folder)
        QObject::connect(folder, &QPushButton::clicked, parent, [submit] { submit(true); });
    dialog->open();
    return dialog;
}
