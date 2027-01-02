#include "divider_review.h"
#include "arrange.h"
#include "colors.h"
#include "announce.h"
#include "fetch.h"
#include "list_activation.h"
#include "lifecycle.h"
#include "scene.h"
#include "terminal.h"

#include <QClipboard>
#include <QComboBox>
#include <QDialog>
#include <QEvent>
#include <QGridLayout>
#include <QHeaderView>
#include <QLabel>
#include <QLineEdit>
#include <QPainter>
#include <QPushButton>
#include <QSet>
#include <QSignalBlocker>
#include <QSpinBox>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <utility>
#include <variant>

static std::pair<int, int> dividerMinimums(const QSplitter *split)
{
    const auto minimum = [split](int index) {
        auto *child = split->widget(index);
        const auto size = child->minimumSizeHint().expandedTo(child->minimumSize());
        return split->orientation() == Qt::Horizontal ? size.width() : size.height();
    };
    return {minimum(0), minimum(1)};
}

QJsonValue visibleDivider(const QSplitter *split)
{
    // A hidden branch can have both a saved weight and a nonzero Qt
    // geometry. Neither is evidence of a currently usable divider.
    if (!split || !split->handle(1)->isVisible()) return QJsonValue::Null;
    const auto [first, second] = dividerMinimums(split);
    const bool columns = split->orientation() == Qt::Horizontal;
    const auto span = [split, columns](int index, int minimum) {
        const auto *branch = split->widget(index);
        return QJsonObject{{"pixels", columns ? branch->width() : branch->height()}, {"minimum", minimum}};
    };
    return QJsonObject{{columns ? "left" : "top", span(0, first)}, {columns ? "right" : "bottom", span(1, second)}};
}

namespace {
QString ratio(int first, int span)
{
    const int percent = qRound(100.0 * first / span);
    return QString("%1% / %2%").arg(percent).arg(100 - percent);
}

class DividerMap final : public QWidget {
public:
    DividerMap(const DividerShape &shape, double endpoint) : shape(shape), phase(endpoint)
    {
        setFixedSize(208, 112);
    }

    void showPhase(double value, bool fade)
    {
        phase = value;
        subtle = fade;
        update();
    }

private:
    void paintEvent(QPaintEvent *) override
    {
        QPainter painter(this);
        painter.fillRect(rect(), palette().base());
        shape.paint(painter, palette(), phase, subtle);
    }
    const DividerShape &shape;
    double phase;
    bool subtle = false;
};

struct TabEdit {
    const QString &windowId;
    const QJsonObject &tab;
    DividerFits candidates;
    std::function<void(const DividerSizes &, const DividerFits &)> commit;
};
using FocusEdit = std::function<void(const DividerSizes &)>;

class Review final : public QDialog {
public:
    Review(QWidget *page, QWidget *root, QWidget *active, DividerMode mode, QSplitter *initial,
           std::variant<TabEdit, FocusEdit> edit)
        : QDialog(page->window()), root(root), active(active), mode(mode),
          links(std::holds_alternative<FocusEdit>(edit)),
          candidates(links ? DividerFits{} : std::move(std::get<TabEdit>(edit).candidates))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        const bool custom = mode == DividerMode::Share;
        const bool emphasize = mode == DividerMode::Emphasize;
        setWindowTitle(custom ? "Set divider share" : emphasize ? "Emphasize pane" : "Balance splits");
        setObjectName("dividerReview");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(18, 16, 18, 16);
        box->setSpacing(10);
        auto *title = new QLabel(windowTitle() + (links ? QString(" · Focus") : " · Tab " + page->objectName().left(6)));
        title->setStyleSheet("font-size: 17px; font-weight: 600");
        box->addWidget(title);
        auto *detail = new QLabel(custom ? QString("Choose the left or top share of a visible pair. The line marks the selected divider.") :
            emphasize ? "Give pane " + active->objectName().left(6) + " at least two thirds of each pair on its path, where space allows." :
            QString("Center each visible divider where space allows. Floating and minimized panes stay in place."));
        detail->setWordWrap(true);
        box->addWidget(detail);
        if (custom) {
            auto *controls = new QHBoxLayout;
            selector = new QComboBox;
            selector->setObjectName("dividerTarget");
            selector->setAccessibleName("Visible divider and path");
            selector->setMinimumContentsLength(18);
            selector->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
            controls->addWidget(selector, 1);
            side = new QLabel;
            share = new QSpinBox;
            share->setObjectName("dividerShare");
            share->setRange(10, 90);
            share->setSuffix("%");
            share->setMinimumWidth(84);
            side->setBuddy(share);
            controls->addWidget(side);
            controls->addWidget(share);
            box->addLayout(controls);
        }
        auto *maps = new QGridLayout;
        box->addLayout(maps);
        beforeMap->setObjectName("dividerNow");
        afterMap->setObjectName("dividerAfter");
        beforeMap->setAccessibleName("Now · Visible tiles");
        afterMap->setAccessibleName("After · Visible tiles");
        maps->addWidget(new QLabel("Now"), 0, 0, Qt::AlignCenter);
        afterTitle->setAlignment(Qt::AlignCenter);
        maps->addWidget(afterTitle, 0, 1);
        maps->addWidget(beforeMap, 1, 0, Qt::AlignCenter);
        maps->addWidget(afterMap, 1, 1, Qt::AlignCenter);
        scene = page->window()->findChild<DeskScene *>("deskScene");
        clock.setObjectName("dividerTransition");
        connect(scene, &DeskScene::motionChanged, this, &Review::settle);
        connect(&clock, &QVariantAnimation::valueChanged, this, [this](const QVariant &value) {
            afterMap->showPhase(value.toDouble(), scene->effectiveMotion() == "Subtle");
        });
        connect(&clock, &QVariantAnimation::finished, this, &Review::settle);
        changes->setObjectName("dividerChanges");
        changes->setRootIsDecorated(false);
        changes->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        changes->setSelectionMode(QAbstractItemView::NoSelection);
        changes->setHeaderLabels({"Divider", "Now", "After", "Minimum size"});
        changes->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        changes->header()->setStretchLastSection(false);
        for (int i : {1, 2, 3}) changes->header()->setSectionResizeMode(i, QHeaderView::ResizeToContents);
        box->addWidget(changes);
        if (!this->candidates.isEmpty()) {
            impact = new QTreeWidget;
            impact->setObjectName("dividerImpact");
            impact->setAccessibleName("Panes that may resize for everyone");
            impact->setHeaderLabels({"May resize for everyone · Pane", "Now (px)", "After (px)"});
            impact->setRootIsDecorated(false);
            impact->setSelectionMode(QAbstractItemView::NoSelection);
            impact->header()->setStretchLastSection(false);
            impact->header()->setSectionResizeMode(0, QHeaderView::Stretch);
            for (int i : {1, 2}) impact->header()->setSectionResizeMode(i, QHeaderView::ResizeToContents);
            box->addWidget(impact);
        }
        note->setObjectName("dividerStatus");
        note->setWordWrap(true);
        note->setMinimumHeight(2 * note->fontMetrics().lineSpacing() + 4);
        box->addWidget(note);
        auto *actions = new QHBoxLayout;
        box->addLayout(actions);
        if (custom && !links) {
            const auto &projection = std::get<TabEdit>(edit);
            const auto &tab = projection.tab;
            auto *paste = new QPushButton("Paste proposal");
            paste->setObjectName("dividerPaste");
            paste->setAutoDefault(false);
            paste->setToolTip("Preview the compact JSON from gentrix window-share. This never applies a change.");
            actions->addWidget(paste);
            activation.bind(paste, [this, windowId = projection.windowId, id = tab["id"], revision = tab["revision"],
                                    instance = tab["root"].toObject()["instance"].toObject()] {
                loadProposal(windowId, id, revision, instance);
            });
        }
        replay->setObjectName("dividerReplay");
        replay->setAutoDefault(false);
        replay->setAccessibleDescription("Replay the proposed change in the After map only. No panes or terminals resize.");
        replay->setToolTip(replay->accessibleDescription());
        actions->addWidget(replay);
        activation.bind(replay, [this] {
            if (!valid()) return;
            clock.stop();
            afterTitle->setText("Replaying…");
            DividerShape::play(clock, scene->effectiveMotion() == "Subtle");
            afterMap->showPhase(0., scene->effectiveMotion() == "Subtle");
        });
        actions->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setAutoDefault(!custom);
        cancel->setDefault(!custom);
        actions->addWidget(cancel);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        apply = new QPushButton(custom ? "Apply share" : emphasize ? "Emphasize" : "Balance");
        apply->setObjectName("dividerApply");
        apply->setAutoDefault(false);
        deskStyle(apply, "QPushButton:enabled { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; } QPushButton:focus { border: 2px solid palette(window-text); }");
        actions->addWidget(apply);
        if (auto *tab = std::get_if<TabEdit>(&edit)) bindTab(page, *tab);
        else activation.bind(apply, [this, owner = QPointer(page), commit = std::move(std::get<FocusEdit>(edit))] {
            if (valid() && acceptLayer(this) && owner && owner->isVisible() && valid()) commit(proposed);
        });
        capture(root, {}, initial);
        if (custom) {
            selector->setCurrentIndex(selected);
            choose(selected);
            connect(selector, &QComboBox::currentIndexChanged, this, [this](int index) { choose(index); });
            connect(share, &QSpinBox::valueChanged, this, [this] { previewSizes(); });
            connect(share->findChild<QLineEdit *>(), &QLineEdit::textChanged, this, [this] {
                activation.cancel();
                cancelCheck();
                settle();
                apply->setEnabled(changed && share->hasAcceptableInput() && !stale && !rejectedProposal);
            });
            if (share->isEnabled()) {
                share->setFocus();
                share->selectAll();
            } else selector->setFocus();
        } else {
            previewSizes();
            if (!changed) {
                delete std::exchange(apply, nullptr);
                cancel->setText("Close");
            }
            cancel->setFocus();
        }
        if (limited || custom || impact) resize(610, sizeHint().height());
    }

private:
    void bindTab(QWidget *page, TabEdit &edit)
    {
        const auto &tab = edit.tab;
        // The workspace holds layout delivery while a modal is open. An
        // unchanged local splitter is not proof that the tab still exists.
        activation.bind(apply, [this, owner = QPointer(page), target = tab["root"].toObject(),
                                id = tab["id"].toString(), revision = tab["revision"].toString(), commit = std::move(edit.commit)] {
            if (checking || !valid()) return;
            checking = new QObject(this);
            settle();
            apply->setEnabled(false);
            note->setText("Checking the original tab and pane before moving dividers…");
            const auto instance = target["instance"].toObject();
            fetch(checking, {"address", target["pane"].toString(), "--target",
                             QString::fromUtf8(QJsonDocument(target).toJson(QJsonDocument::Compact)), "--instance",
                             instance["boot"].toString(), instance["keeper"].toString()},
                  [this, owner, id, revision, target, commit](const QJsonObject &place) {
                std::exchange(checking, nullptr)->deleteLater();
                if (!owner || !isVisible() || QApplication::activeModalWidget() != this || !valid()) return;
                if (place["target"] != target || place["tab"] != id || place["tabRevision"] != revision ||
                    place["parked"] != false || place["ended"] != false || place.contains("closed")) {
                    stale = true;
                    settle();
                    note->setText("Original tab changed or unavailable. Close and review again. No divider was moved.");
                    announce(note, note->text());
                    return;
                }
                // A close handler can open a different review synchronously.
                if (acceptLayer(this) && owner && owner->isVisible() && valid()) commit(proposed, fits);
            });
        });
    }

    static QWidget *visibleChild(QSplitter *split)
    {
        return split->widget(split->widget(0)->isHidden() ? 1 : 0);
    }

    // Freeze the physical order and constraints once. Changing the percentage
    // must never silently adopt a new minimum or another divider.
    void capture(QWidget *node, const QString &path, QSplitter *initial)
    {
        node->installEventFilter(this);
        if (candidates.contains(node)) connect(node, &QObject::destroyed, this, &QDialog::reject);
        auto *split = qobject_cast<QSplitter *>(node);
        if (!split) return;
        if (!split->handle(1)->isVisible()) return capture(visibleChild(split), path, initial);
        const bool columns = split->orientation() == Qt::Horizontal;
        const bool fixed = dividerFixed(split);
        const auto caption = path + (columns ? "Left / Right" : "Top / Bottom") + (fixed ? " · Fixed" : "");
        if (fixed) protectedPairs.insert(original.size());
        if (selector) {
            if (initial ? initial == split : split->isAncestorOf(active)) selected = original.size();
            const auto fork = links ? QString::number(original.size() + 1) : split->property("fork").toString();
            selector->addItem("Divider " + fork + " · " + caption, fork);
        }
        original.append({split, split->sizes()});
        limits.append(dividerMinimums(split));
        captions.append(caption);
        capture(split->widget(0), path + (columns ? "Left › " : "Top › "), initial);
        capture(split->widget(1), path + (columns ? "Right › " : "Bottom › "), initial);
    }

    void settle()
    {
        clock.stop();
        afterTitle->setText("After");
        afterMap->showPhase(1., false);
        replay->setEnabled(changed && !checking && !stale && !rejectedProposal &&
                           (!share || share->hasAcceptableInput()) && scene->effectiveMotion() != "Still");
    }

    bool valid()
    {
        if (stale) return false;
        for (qsizetype i = 0; i < original.size(); ++i) {
            const auto &entry = original[i];
            if (!entry.split || entry.split->count() != 2 || !entry.split->handle(1)->isVisible() ||
                entry.split->sizes() != entry.sizes || dividerMinimums(entry.split) != limits[i] ||
                dividerFixed(entry.split) != protectedPairs.contains(i)) {
                stale = true;
                settle();
                note->setText("Pane sizes changed. Close and review again. No divider was moved.");
                apply->setEnabled(false);
                return false;
            }
        }
        for (auto it = fits.cbegin(); it != fits.cend(); ++it) {
            if (paneDividerGrant(it.key()) != it.value()) {
                stale = true;
                settle();
                note->setText("Automatic fitting changed. Close and review again. No divider was moved.");
                apply->setEnabled(false);
                announce(note, note->text());
                return false;
            }
        }
        return true;
    }

    void choose(int index, int percent = 0)
    {
        selected = index;
        const auto &entry = original.at(index);
        const auto label = entry.split->orientation() == Qt::Horizontal ? QString("Left share") : QString("Top share");
        side->setText(label);
        share->setAccessibleName(label);
        selector->setToolTip(selector->currentText());
        const QSignalBlocker block(share);
        const bool fixed = protectedPairs.contains(index);
        const int current = qRound(100.0 * entry.sizes[0] / (entry.sizes[0] + entry.sizes[1]));
        share->setEnabled(!fixed);
        share->setRange(fixed ? current : 10, fixed ? current : 90);
        share->setValue(percent ? percent : current);
        previewSizes();
    }

    void loadProposal(const QString &windowId, const QJsonValue &id, const QJsonValue &revision, const QJsonObject &instance)
    {
        cancelCheck();
        rejectedProposal = true;
        settle();
        apply->setEnabled(false);
        QPointer<Review> self(this);
        const auto input = QApplication::clipboard()->text();
        if (!self || !isVisible() || QApplication::activeModalWidget() != this || !valid()) return;
        const auto bytes = input.size() <= 1024 ? input.toUtf8().trimmed() : QByteArray();
        const auto plan = QJsonDocument::fromJson(bytes).object();
        const auto index = selector->findData(plan["fork"].toString());
        const int percent = plan["percent"].toInt();
        if (index >= 0 && !protectedPairs.contains(index) && percent >= 10 && percent <= 90) {
            const auto *split = original[index].split.data();
            const QJsonObject expected{{"version", 1}, {"action", "pane.share"}, {"window", windowId}, {"instance", instance},
                {"tab", id}, {"tabRevision", revision}, {"fork", split->property("fork").toString()},
                {"side", split->orientation() == Qt::Horizontal ? "left" : "top"}, {"percent", percent},
                {"visibleDivider", visibleDivider(split)}};
            // QJsonDocument by itself would accept duplicate fields. Require
            // the CLI's exact compact representation, including both floors.
            if (QJsonDocument(expected).toJson(QJsonDocument::Compact) == bytes) {
                const QSignalBlocker block(selector), quiet(share);
                selector->setCurrentIndex(index);
                choose(index, percent);
                note->setText("Proposal loaded. " + note->text());
                announce(note, note->text());
                return;
            }
        }
        note->setText("Proposal invalid or stale. Copy fresh window JSON and use gentrix window-share. Nothing applied.");
        announce(note, note->text());
    }

    void cancelCheck()
    {
        if (!checking) return;
        delete std::exchange(checking, nullptr);
        note->setText("Check canceled. Review the proposed sizes again. No divider was moved.");
        apply->setEnabled(changed && !stale && (!share || share->hasAcceptableInput()));
    }

    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate || event->type() == QEvent::Hide) {
            cancelCheck();
            settle();
        }
        return QDialog::event(event);
    }

    void previewSizes()
    {
        activation.cancel();
        cancelCheck();
        if (!valid()) return;
        rejectedProposal = false;
        changed = limited = false;
        changes->clear();
        if (impact) impact->clear();
        fits.clear();
        proposed.clear();
        shape.tiles.clear();
        draw(root, beforeMap->rect(), afterMap->rect(), root->size());
        beforeMap->update();
        settle();
        changes->setColumnHidden(3, !limited);
        const int count = changes->topLevelItemCount();
        changes->setVisible(count > 0);
        if (count) changes->setFixedHeight(changes->header()->sizeHint().height() + changes->sizeHintForRow(0) * qMin(count, 5) + 6);
        if (impact) {
            impact->setVisible(changed && !fits.isEmpty());
            if (!fits.isEmpty()) impact->setFixedHeight(impact->header()->sizeHint().height() +
                impact->sizeHintForRow(0) * qMin(impact->topLevelItemCount(), 3) + 6);
        }
        if (!changed) note->setText(limited ? "Already at the limit. No divider will move." : "No visible divider needs to change.");
        else if (links) note->setText("Focus only. Original tasks, terminal sizes and input control stay unchanged.");
        else if (fits.isEmpty()) note->setText("This window only. No terminal resize. Undo sizes with F6, then Ctrl+Z.");
        else note->setText("Listed terminals fit automatically and may redraw for everyone. Undo can resize only these terminals under the same size grants.");
        if (limited) note->setText(note->text() + " Enlarge the window for more room.");
        if (selector && protectedPairs.contains(selected))
            note->setText("Fixed in this window. Focus this divider and press L to release its share, or choose another divider.");
        else if (!protectedPairs.isEmpty())
            note->setText(note->text() + " Fixed shares stay protected. Their pixels can change with a parent.");
        apply->setEnabled(changed);
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (isVisible() && (event->type() == QEvent::Resize || event->type() == QEvent::Hide)) reject();
        return QDialog::eventFilter(object, event);
    }

    void draw(QWidget *node, QRectF now, QRectF next, QSize room)
    {
        auto *split = qobject_cast<QSplitter *>(node);
        if (!split) {
            if (impact && node->size() != room && candidates.contains(node)) {
                fits.insert(node, candidates.value(node));
                const auto pixels = [](QSize s) { return QString("%1 × %2").arg(s.width()).arg(s.height()); };
                auto *item = new QTreeWidgetItem(impact, {node->objectName(), pixels(node->size()), pixels(room)});
                item->setToolTip(0, node->objectName());
            }
            shape.tiles.append({now, next, node == active});
            return;
        }
        if (!split->handle(1)->isVisible()) return draw(visibleChild(split), now, next, room);
        const auto index = proposed.size();
        const bool chosen = selector && index == selected;
        const bool columns = split->orientation() == Qt::Horizontal;
        const auto &sizes = original.at(index).sizes;
        const int total = sizes[0] + sizes[1];
        const int span = (columns ? room.width() : room.height()) - split->handleWidth();
        const double prior = double(sizes[0]) / total;
        double target = prior;
        const bool fixed = protectedPairs.contains(index);
        if (!fixed && chosen) target = share->value() / 100.0;
        else if (!fixed && mode == DividerMode::Balance && qAbs(sizes[0] - sizes[1]) > 1) target = 0.5;
        else if (!fixed && mode == DividerMode::Emphasize && split->isAncestorOf(active)) {
            auto *first = split->widget(0);
            target = first == active || first->isAncestorOf(active) ? qMax(prior, 2.0 / 3) : qMin(prior, 1.0 / 3);
        }
        const auto [low, high] = limits.at(index);
        const int requested = qRound(span * target);
        const int first = qBound(low, requested, span - high);
        proposed.append({split, {first, span - first}});
        const bool moved = qAbs(qint64(first) * total - qint64(span) * sizes[0]) * 2 > total;
        changed |= moved && !fixed;
        if (chosen || moved || requested != first || (fixed && !selector)) {
            QString limit;
            if (requested != first) {
                limited = true;
                const bool leading = requested < first;
                const auto side = columns ? (leading ? "Left" : "Right") : (leading ? "Top" : "Bottom");
                limit = QString("%1 · %2 px").arg(side).arg(leading ? low : high);
            }
            const auto result = ratio(first, span);
            new QTreeWidgetItem(changes, {captions[index], ratio(sizes[0], total), result, limit});
            if (chosen) share->setAccessibleDescription(selector->currentText() + " · After: " + result +
                (limit.isEmpty() ? QString() : " · Minimum: " + limit));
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
            draw(split->widget(i), part(now, prior, i), part(next, double(first) / span, i), child);
        }
        if (chosen) {
            const auto mark = [columns](const QRectF &rect) {
                return QLineF(columns ? rect.topRight() : rect.bottomLeft(), rect.bottomRight());
            };
            shape.beforeLine = mark(part(now, prior, 0));
            shape.afterLine = mark(part(next, double(first) / span, 0));
        }
    }

    QWidget *root, *active;
    DividerMode mode;
    const bool links;
    DividerSizes original, proposed;
    QSet<qsizetype> protectedPairs;
    const DividerFits candidates;
    DividerFits fits;
    QTreeWidget *impact = nullptr;
    QList<std::pair<int, int>> limits;
    QStringList captions;
    int selected = 0;
    bool changed = false, limited = false, stale = false, rejectedProposal = false;
    QComboBox *selector = nullptr;
    QSpinBox *share = nullptr;
    QLabel *side = nullptr, *note = new QLabel, *afterTitle = new QLabel("After");
    QPushButton *apply = nullptr, *replay = new QPushButton("Replay change");
    DeskScene *scene;
    DividerShape shape;
    DividerMap *beforeMap = new DividerMap(shape, 0.), *afterMap = new DividerMap(shape, 1.);
    QVariantAnimation clock{this};
    QTreeWidget *changes = new QTreeWidget(this);
    ButtonActivation activation{this};
    QObject *checking = nullptr;
};
} // namespace

QDialog *reviewFocusShare(QWidget *desk, QWidget *root, QWidget *active, QSplitter *initial, FocusEdit apply)
{
    auto *dialog = new Review(desk, root, active, DividerMode::Share, initial, std::move(apply));
    dialog->open();
    return dialog;
}

QDialog *reviewDividers(QWidget *page, const QString &windowId, const QJsonObject &tab, QWidget *root, QWidget *active,
                         DividerMode mode, QSplitter *initial,
                         DividerFits candidates, std::function<void(const DividerSizes &, const DividerFits &)> apply)
{
    auto *dialog = new Review(page, root, active, mode, initial, TabEdit{windowId, tab, std::move(candidates), std::move(apply)});
    QObject::connect(dialog, &QDialog::finished, page, [page] {
        if (!QApplication::activeModalWidget() && page->isVisible()) page->setFocus();
    });
    dialog->open();
    return dialog;
}
