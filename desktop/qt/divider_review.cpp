#include "divider_review.h"
#include "colors.h"

#include <QDialog>
#include <QEvent>
#include <QGridLayout>
#include <QHeaderView>
#include <QLabel>
#include <QPainter>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <utility>

namespace {
QString ratio(int first, int span)
{
    const int percent = qRound(100.0 * first / span);
    return QString("%1% / %2%").arg(percent).arg(100 - percent);
}

class Review final : public QDialog {
public:
    Review(QWidget *page, QWidget *root, QWidget *active, bool emphasize)
        : QDialog(page->window()), active(active), emphasize(emphasize)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle(emphasize ? "Emphasize pane" : "Balance splits");
        setObjectName("dividerReview");
        const auto action = emphasize ? QString("Emphasize") : QString("Balance");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(18, 16, 18, 16);
        box->setSpacing(10);
        auto *title = new QLabel(windowTitle() + " · Tab " + page->objectName().left(6));
        title->setStyleSheet("font-size: 17px; font-weight: 600");
        box->addWidget(title);
        auto *detail = new QLabel(emphasize ? "Give pane " + active->objectName().left(6) +
            " at least two thirds of each pair on its path, where space allows." :
            QString("Center each visible divider where space allows. Floating and minimized panes stay in place."));
        detail->setWordWrap(true);
        box->addWidget(detail);
        auto *maps = new QGridLayout;
        box->addLayout(maps);
        const auto preview = [this, maps](int column, const QString &name, const QPixmap &image) {
            auto *label = new QLabel;
            label->setAccessibleName(name + " · Visible tiles");
            label->setPixmap(image);
            maps->addWidget(new QLabel(name), 0, column, Qt::AlignCenter);
            maps->addWidget(label, 1, column, Qt::AlignCenter);
        };
        before.fill(palette().base().color());
        after.fill(palette().base().color());
        changes->setObjectName("dividerChanges");
        changes->setRootIsDecorated(false);
        changes->setSelectionMode(QAbstractItemView::NoSelection);
        changes->setHeaderLabels({"Divider", "Now", "After", "Minimum size"});
        changes->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        changes->header()->setStretchLastSection(false);
        for (int i : {1, 2, 3})
            changes->header()->setSectionResizeMode(i, QHeaderView::ResizeToContents);
        draw(root, before.rect(), after.rect(), root->size(), {});
        changes->setColumnHidden(3, !limited);
        preview(0, "Now", before);
        preview(1, "After", after);
        const auto count = changes->topLevelItemCount();
        if (count) {
            changes->setFixedHeight(changes->header()->sizeHint().height() + changes->sizeHintForRow(0) * qMin(count, 5) + 6);
            box->addWidget(changes);
        } else {
            changes->hide();
        }
        note = new QLabel(changed ? "This window only. Terminals set to fit on divider moves will resize. Undo sizes with F6, then Ctrl+Z." :
                                   limited ? "Already at the limit. No divider will move." : "No visible divider needs to change.");
        note->setObjectName("dividerStatus");
        if (limited) note->setText(note->text() + " Enlarge the window for more room.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *actions = new QHBoxLayout;
        box->addLayout(actions);
        actions->addStretch();
        auto *cancel = new QPushButton(changed ? "Cancel" : "Close");
        cancel->setDefault(true);
        actions->addWidget(cancel);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        if (changed) {
            apply = new QPushButton(action);
            apply->setObjectName("dividerApply");
            apply->setAutoDefault(false);
            deskStyle(apply, "QPushButton { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; } QPushButton:focus { border: 2px solid palette(window-text); }");
            actions->addWidget(apply);
            connect(apply, &QPushButton::clicked, this, &QDialog::accept);
        }
        if (limited) resize(610, sizeHint().height());
        cancel->setFocus();
    }

    DividerSizes original, proposed;

private:
    static std::pair<int, int> minimums(QSplitter *split)
    {
        const auto minimum = [split](int index) {
            auto *child = split->widget(index);
            const auto size = child->minimumSizeHint().expandedTo(child->minimumSize());
            return split->orientation() == Qt::Horizontal ? size.width() : size.height();
        };
        return {minimum(0), minimum(1)};
    }

    void accept() override
    {
        if (!apply || !apply->isEnabled()) return;
        // A new font or a terminal control can raise a minimum even if no
        // visible boundary has moved yet. Never silently clamp on approval.
        for (qsizetype i = 0; i < original.size(); ++i) {
            const auto &entry = original[i];
            if (entry.split->sizes() != entry.sizes || minimums(entry.split) != limits[i]) {
                note->setText("Pane sizes changed. Close and review again. No divider was moved.");
                apply->setEnabled(false);
                return;
            }
        }
        QDialog::accept();
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        // The review describes a particular set of visible boundaries.
        if (isVisible() && (event->type() == QEvent::Resize || event->type() == QEvent::Hide))
            reject();
        return QDialog::eventFilter(object, event);
    }

    void draw(QWidget *node, QRectF now, QRectF next, QSize room, const QString &path)
    {
        node->installEventFilter(this);
        auto *split = qobject_cast<QSplitter *>(node);
        if (!split) {
            const auto color = node == active ? palette().link() : palette().shadow();
            QPainter(&before).fillRect(now.adjusted(1, 1, -1, -1), color);
            QPainter(&after).fillRect(next.adjusted(1, 1, -1, -1), color);
            return;
        }
        if (!split->handle(1)->isVisible()) {
            draw(split->widget(split->widget(0)->isHidden() ? 1 : 0), now, next, room, path);
            return;
        }
        const bool columns = split->orientation() == Qt::Horizontal;
        const auto extent = [columns](QSize size) { return columns ? size.width() : size.height(); };
        const auto sizes = split->sizes();
        const int total = sizes[0] + sizes[1];
        const int span = extent(room) - split->handleWidth();
        const double prior = double(sizes[0]) / total;
        double target = qAbs(sizes[0] - sizes[1]) <= 1 ? prior : 0.5;
        if (emphasize) {
            target = prior;
            if (split->isAncestorOf(active)) {
                auto *first = split->widget(0);
                target = first == active || first->isAncestorOf(active) ? qMax(prior, 2.0 / 3) : qMin(prior, 1.0 / 3);
            }
        }
        const auto [low, high] = limits.emplaceBack(minimums(split));
        const int requested = qRound(span * target);
        const int first = qBound(low, requested, span - high);
        original.append({split, sizes});
        proposed.append({split, {first, span - first}});
        const bool moved = qAbs(qint64(first) * total - qint64(span) * sizes[0]) * 2 > total;
        changed |= moved;
        if (moved || requested != first) {
            const auto caption = path + (columns ? "Left / Right" : "Top / Bottom");
            QString limit;
            if (requested != first) {
                limited = true;
                const bool leading = requested < first;
                const auto side = columns ? (leading ? "Left" : "Right") : (leading ? "Top" : "Bottom");
                limit = QString("%1 · %2 px").arg(side).arg(leading ? low : high);
            }
            new QTreeWidgetItem(changes, {caption, ratio(sizes[0], total), ratio(first, span), limit});
        }
        const auto part = [columns](QRectF rect, double fraction, int index) {
            if (columns) {
                const auto x = rect.left() + rect.width() * fraction;
                index ? rect.setLeft(x) : rect.setRight(x);
            } else {
                const auto y = rect.top() + rect.height() * fraction;
                index ? rect.setTop(y) : rect.setBottom(y);
            }
            return rect;
        };
        for (int i : {0, 1}) {
            const int length = i ? span - first : first;
            const auto child = columns ? QSize(length, room.height()) : QSize(room.width(), length);
            const auto name = columns ? (i ? "Right" : "Left") : (i ? "Bottom" : "Top");
            draw(split->widget(i), part(now, prior, i), part(next, double(first) / span, i), child, path + name + " › ");
        }
    }

    QWidget *active;
    bool emphasize;
    bool changed = false, limited = false;
    QList<std::pair<int, int>> limits;
    QLabel *note;
    QPushButton *apply = nullptr;
    QPixmap before{208, 112}, after{208, 112};
    QTreeWidget *changes = new QTreeWidget(this);
};
} // namespace

QDialog *reviewDividers(QWidget *page, QWidget *root, QWidget *active, bool emphasize,
                         std::function<void(const DividerSizes &, const DividerSizes &)> apply)
{
    auto *dialog = new Review(page, root, active, emphasize);
    QObject::connect(dialog, &QDialog::accepted, page, [dialog, apply = std::move(apply)] {
        apply(dialog->original, dialog->proposed);
    });
    QObject::connect(dialog, &QDialog::finished, page, [page] { page->setFocus(); });
    dialog->open();
    return dialog;
}
