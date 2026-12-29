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
        changes->setHeaderLabels({"Divider", "Now", "After"});
        changes->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        changes->header()->setStretchLastSection(false);
        for (int i : {1, 2})
            changes->header()->setSectionResizeMode(i, QHeaderView::ResizeToContents);
        draw(root, before.rect(), after.rect(), root->size(), {});
        preview(0, "Now", before);
        preview(1, "After", after);
        const auto count = changes->topLevelItemCount();
        if (count) {
            changes->setFixedHeight(changes->header()->sizeHint().height() + changes->sizeHintForRow(0) * qMin(count, 5) + 6);
            box->addWidget(changes);
        } else {
            changes->hide();
        }
        auto *note = new QLabel(count ? "This window only. Terminals set to fit on divider moves will resize. Undo sizes with F6, then Ctrl+Z." :
                                         "No visible divider needs to change.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *actions = new QHBoxLayout;
        box->addLayout(actions);
        actions->addStretch();
        auto *cancel = new QPushButton(count ? "Cancel" : "Close");
        cancel->setDefault(true);
        actions->addWidget(cancel);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        if (count) {
            auto *apply = new QPushButton(action);
            apply->setObjectName("dividerApply");
            apply->setAutoDefault(false);
            deskStyle(apply, "QPushButton { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; } QPushButton:focus { border: 2px solid palette(window-text); }");
            actions->addWidget(apply);
            connect(apply, &QPushButton::clicked, this, &QDialog::accept);
        }
        cancel->setFocus();
        root->installEventFilter(this);
    }

    DividerSizes original, proposed;

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        // The review describes a particular set of visible boundaries.
        if (isVisible() && (event->type() == QEvent::Resize || event->type() == QEvent::Hide))
            reject();
        return QDialog::eventFilter(object, event);
    }

    void draw(QWidget *node, QRectF now, QRectF next, QSize room, const QString &path)
    {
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
        const auto minimum = [&](int index) {
            auto *child = split->widget(index);
            return extent(child->minimumSizeHint().expandedTo(child->minimumSize()));
        };
        const int first = qBound(minimum(0), qRound(span * target), span - minimum(1));
        original.append({split, sizes});
        proposed.append({split, {first, span - first}});
        if (qAbs(qint64(first) * total - qint64(span) * sizes[0]) * 2 > total) {
            const auto caption = path + (columns ? "Left / Right" : "Top / Bottom");
            new QTreeWidgetItem(changes, {caption, ratio(sizes[0], total), ratio(first, span)});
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
