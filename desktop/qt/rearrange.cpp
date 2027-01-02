#include "colors.h"
#include "layout_preview.h"
#include "pane_paths.h"
#include "rearrange.h"

#include <QComboBox>
#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QGridLayout>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QProcess>
#include <QPushButton>
#include <QRegularExpression>
#include <QSet>
#include <QSignalBlocker>
#include <QTimer>
#include <QVBoxLayout>
#include <utility>

// Undo each split in reverse replay order. Its two children are complete
// here, even when unrelated subtrees were interleaved in the original list.
QList<SplitExtent> splitExtents(const QJsonArray &branches)
{
    QList<SplitExtent> extents(branches.size());
    QHash<QString, SplitChild> children;
    for (int i = branches.size() - 1; i >= 0; --i) {
        const auto branch = branches.at(i).toObject();
        const auto anchor = branch["anchor"].toString(), other = branch["target"].toObject()["pane"].toString();
        auto &pair = extents[i];
        pair = {children.value(anchor), children.take(other)};
        children.insert(anchor, {pair.anchor.count + pair.incoming.count, i});
    }
    return extents;
}

namespace {

QLabel *note(const QString &text)
{
    auto *label = new QLabel(text);
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    return label;
}

class ArrangementDialog final : public QDialog {
public:
    ArrangementDialog(QWidget *parent, const QJsonObject &tab, const QString &pane, const QString &initial,
                      const QString &peer, const ArrangementMap &diagram, std::function<QString(const QJsonObject &)> fit,
                      std::function<void(QStringList)> apply)
        : QDialog(parent), tab(tab), pane(pane), diagram(diagram), fit(std::move(fit))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("arrangeDialog");
        setWindowTitle("Rearrange panes");
        connect(this, &QDialog::finished, parent, [parent] { parent->setFocus(); });
        deskStyle(this, R"(
            QComboBox { background: palette(base); border: 1px solid palette(mid); padding: 5px;
                selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QComboBox:focus { border-color: palette(bright-text); }
            QPushButton#arrangeApply:enabled { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; }
            QPushButton:focus { border: 2px solid white; }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(18, 12, 18, 12);
        box->setSpacing(8);
        box->addWidget(note(QString("Tab %1 · Revision %2").arg(tab["id"].toString(), tab["revision"].toString())));
        box->addWidget(note("Highlighted pane · " + pane));

        auto *fields = new QGridLayout;
        box->addLayout(fields);
        const auto field = [fields](int row, const QString &name, const QString &title, QComboBox *control) {
            auto *label = new QLabel(title);
            label->setBuddy(control);
            control->setObjectName(name);
            control->setAccessibleName(QString(title).remove('&'));
            fields->addWidget(label, row, 0);
            fields->addWidget(control, row, 1);
            return label;
        };
        field(0, "arrangeChoice", "&Action", choice);
        choice->addItem("Rotate tab clockwise", "rotate");
        choice->addItem("Swap with target pane", "swap");
        choice->addItem("Place next to target pane", "place");
        sideLabel = field(1, "arrangeSide", "&Side", side);
        side->addItem("Left of target", "left");
        side->addItem("Right of target", "right");
        side->addItem("Above target", "above");
        side->addItem("Below target", "below");
        targetLabel = field(2, "arrangeTarget", "&Target pane", target);
        groupLabel = field(2, "arrangeGroup", "Target &group", group);
        groupLabel->hide();
        group->hide();
        fields->setColumnStretch(1, 1);
        targetMap->setFixedSize(54, 32);
        targetMap->setAccessibleName("Target pane location before the change");
        fields->addWidget(targetMap, 2, 2);
        const auto add = [this](const QJsonObject &member) {
            const auto id = member["pane"].toString();
            members.insert(id, member);
            if (id != this->pane)
                target->addItem(id, id);
        };
        add(tab["root"].toObject());
        for (const auto &value : tab["splits"].toArray())
            add(value.toObject()["target"].toObject());
        collectGroups();
        if (group->count()) choice->addItem("Place beside a split group", "group");
        choice->addItem("Undo shared arrangement", "undo");
        choice->addItem("Redo shared arrangement", "redo");
        choice->setCurrentIndex(choice->findData(initial));
        if (!peer.isEmpty()) target->setCurrentIndex(target->findData(peer));

        auto *maps = new QGridLayout;
        box->addLayout(maps);
        const auto drawing = [maps](int column, const QString &name, const QString &caption, QLabel *map) {
            map->setObjectName(name);
            map->setAccessibleName(caption + " rearrangement");
            map->setFixedSize(216, 128);
            maps->addWidget(new QLabel(caption), 0, column, Qt::AlignCenter);
            maps->addWidget(map, 1, column, Qt::AlignCenter);
        };
        drawing(0, "arrangeBefore", "Before", before);
        drawing(1, "arrangePreview", "After", preview);
        before->setPixmap(diagram(tab, pane, {}).pixmap(before->size()));
        forecast->setObjectName("arrangeFit");
        forecast->setMinimumHeight(forecast->fontMetrics().height());
        forecast->setAlignment(Qt::AlignCenter);
        box->addWidget(forecast);
        status->setObjectName("arrangeStatus");
        // Allow the three-line history receipt without shrinking the maps
        // when a shorter progress message is replaced asynchronously.
        status->setMinimumHeight(3 * status->fontMetrics().lineSpacing() + 4);
        box->addWidget(status);
        auto *buttons = new QHBoxLayout;
        box->addLayout(buttons);
        buttons->addWidget(copy);
        buttons->addWidget(paths);
        buttons->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setObjectName("arrangeCancel");
        cancel->setDefault(true);
        buttons->addWidget(cancel);
        confirm->setObjectName("arrangeApply");
        confirm->setAutoDefault(false);
        confirm->setEnabled(false);
        buttons->addWidget(confirm);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(confirm, [this, apply = std::move(apply)] {
            auto args = std::move(reviewed);
            if (acceptLayer(this)) apply(std::move(args));
        });
        for (auto *control : {choice, side, target, group})
            connect(control, &QComboBox::currentIndexChanged, this, &ArrangementDialog::review);
        parent->installEventFilter(this);
        cancel->setFocus();
        open();
        review();
    }

private:
    bool eventFilter(QObject *watched, QEvent *event) override
    {
        // The proposal can cross the one-pane threshold even when the
        // current tree still fits. Never apply a review of the old canvas.
        if (watched == parentWidget() && event->type() == QEvent::Resize && isVisible()) {
            activation.cancel();
            reject();
        }
        return QDialog::eventFilter(watched, event);
    }

    void collectGroups()
    {
        QString source = pane;
        const auto branches = tab["splits"].toArray();
        if (branches.size() < 2) return;
        const auto extents = splitExtents(branches);
        for (int i = branches.size() - 1; i >= 0; --i) {
            const auto branch = branches.at(i).toObject();
            const auto anchor = branch["anchor"].toString(), other = branch["target"].toObject()["pane"].toString();
            const auto &[a, b] = extents.at(i);
            if (source == anchor || source == other) {
                const bool incoming = source == other;
                if ((incoming ? b : a).count == 1) {
                    adjacentGroup = (incoming ? a : b).root;
                    const int edge = side->findData(branch["side"].toString());
                    // Side choices are paired left/right and above/below.
                    adjacentSide = incoming ? edge : (edge ^ 1);
                }
                source = anchor;
                continue;
            }
            const auto id = forkId(branch, i);
            group->addItem(QString("Divider %1 · %2 panes").arg(id).arg(a.count + b.count), id);
            group->setItemData(group->count() - 1, i, Qt::UserRole + 1);
        }
    }

    void showGroup(bool grouped)
    {
        const int index = grouped ? group->currentData(Qt::UserRole + 1).toInt() : -1;
        if (index == selectedGroup) return;
        if (grouped && selectedGroup < 0 && index == adjacentGroup && side->currentIndex() == adjacentSide) {
            const QSignalBlocker block(side);
            side->setCurrentIndex(adjacentSide ^ 1);
        }
        selectedGroup = index;
        groupLabel->setVisible(grouped);
        group->setVisible(grouped);
        targetLabel->setVisible(!grouped);
        target->setVisible(!grouped);
        targetMap->setVisible(!grouped);
        outlined.clear();
        if (grouped) {
            const auto branches = tab["splits"].toArray();
            const auto anchor = branches.at(index).toObject()["anchor"].toString();
            outlined.insert(anchor);
            QStringList ids{anchor};
            for (int i = index; i < branches.size(); ++i) {
                const auto branch = branches.at(i).toObject();
                if (!outlined.contains(branch["anchor"].toString())) continue;
                ids.append(branch["target"].toObject()["pane"].toString());
                outlined.insert(ids.last());
            }
            const auto description = group->currentText() + ". Panes: " + ids.join(", ");
            group->setAccessibleDescription(description);
            group->setToolTip(description);
        }
        before->setPixmap(diagram(tab, pane, outlined).pixmap(before->size()));
    }

    // Only the adjacent client computes the transformation. Require a replayable
    // tree containing exactly the same occupants at the next tab revision.
    bool matches(const QJsonObject &after) const
    {
        const auto next = tab["revision"].toString().toULongLong() + 1;
        if (!next || after.size() != tab.size() || after["id"] != tab["id"] || after["space"] != tab["space"] ||
            after["hold"] != tab["hold"] || after["end"] != tab["end"] ||
            after["revision"].toString() != QString::number(next))
            return false;
        QSet<QString> seen;
        QSet<quint64> forks;
        const auto visit = [this, &seen](const QJsonObject &member) {
            const auto id = member["pane"].toString();
            if (id.isEmpty() || seen.contains(id) || members.value(id) != member)
                return false;
            seen.insert(id);
            return true;
        };
        if (!visit(after["root"].toObject()))
            return false;
        for (const auto &value : after["splits"].toArray()) {
            const auto branch = value.toObject();
            const auto fork = branch["fork"].toString().toULongLong();
            if (branch.size() != 4 || !seen.contains(branch["anchor"].toString()) ||
                side->findData(branch["side"].toString()) < 0 || fork < 2 || fork > next ||
                branch["fork"].toString() != QString::number(fork) || forks.contains(fork) ||
                !visit(branch["target"].toObject()))
                return false;
            forks.insert(fork);
        }
        return seen.size() == members.size();
    }

    void review()
    {
        activation.cancel();
        copy->reset();
        paths->reset();
        confirm->setEnabled(false);
        reviewed.clear();
        preview->clear();
        forecast->clear();
        if (auto *old = std::exchange(active, nullptr))
            old->kill();
        const auto action = choice->currentData().toString();
        const bool history = action == "undo" || action == "redo";
        const bool grouped = action == "group";
        const bool targeted = action == "swap" || action == "place";
        showGroup(grouped);
        target->setEnabled(targeted);
        const bool placing = grouped || action == "place";
        sideLabel->setVisible(placing);
        side->setVisible(placing);
        side->setEnabled(placing);
        targetMap->clear();
        if (!target->count() || !members.contains(pane)) {
            status->setText("Select a tab with at least two panes.");
            return;
        }
        if (targeted && target->currentIndex() < 0) {
            status->setText("The selected neighbor is unavailable. Choose a target pane.");
            return;
        }
        QJsonObject fields{{"kind", action}};
        QStringList args{"arrange", tab["id"].toString(), tab["revision"].toString(), action};
        if (grouped) {
            if (selectedGroup == adjacentGroup && side->currentIndex() == adjacentSide) {
                status->setText("This pane is already on that side of the outlined group. Choose another side.");
                return;
            }
            fields["kind"] = "placeGroup";
            fields["pane"] = pane;
            fields["fork"] = group->currentData().toString();
            fields["side"] = side->currentData().toString();
            args << pane << fields["side"].toString() << fields["fork"].toString();
        } else if (targeted) {
            const auto other = target->currentData().toString();
            targetMap->setPixmap(diagram(tab, other, {}).pixmap(targetMap->size()));
            args << pane;
            if (action == "place") {
                fields["pane"] = pane;
                fields["anchor"] = other;
                fields["side"] = side->currentData().toString();
                args << fields["side"].toString();
            } else {
                fields["first"] = pane;
                fields["second"] = other;
            }
            args << other;
        }
        const auto method = grouped ? "pane.arrange_group" : history ? "pane.arrange_history" : "pane.arrange";
        const auto read = LayoutPreview::observation(tab, method, fields);
        const auto instance = tab["root"].toObject()["instance"].toObject();
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        status->setText(history ? "Checking shared arrangement history…" : "Checking layout…");
        // Application ownership lets cancellation reap the process asynchronously.
        // Only the current reader can publish a preview and its exact command.
        auto *proc = new QProcess(QCoreApplication::instance());
        active = proc;
        proc->setWorkingDirectory(QDir::homePath());
        diagnostic.clear();
        connect(proc, &QProcess::readyReadStandardError, this, [this, proc] {
            if (active == proc) {
                diagnostic += proc->readAllStandardError();
                if (diagnostic.size() > 4096)
                    proc->kill();
            }
        });
        connect(this, &QObject::destroyed, proc, &QProcess::kill);
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, proc](QProcess::ProcessError) {
            if (active == proc) {
                active = nullptr;
                status->setText("Preview unavailable. Refresh the tab and try again.");
            }
        });
        constexpr int limit = 512 * 1024;
        connect(proc, &QProcess::readyReadStandardOutput, proc, [proc] {
            if (proc->bytesAvailable() > limit)
                proc->kill();
        });
        connect(proc, &QProcess::finished, this, [this, proc, args, history, read](int code, QProcess::ExitStatus result) mutable {
            if (active != proc)
                return;
            active = nullptr;
            const auto &action = args.at(3);
            if (code || result != QProcess::NormalExit || proc->bytesAvailable() > limit || diagnostic.size() > 4096) {
                const auto reason = diagnostic.trimmed();
                if (history && reason == "gentrix: Missing")
                    status->setText("No shared arrangement to " + action + " in this tab.");
                else if (history && reason == "gentrix: Unsupported")
                    status->setText("Shared arrangement history is unavailable with this keeper.");
                else if (action == "group" && reason == "gentrix: Unsupported")
                    status->setText("Group placement is unavailable with this keeper.");
                else if (reason == "gentrix: Stale")
                    status->setText("The tab changed. Refresh and review again.");
                else if (reason == "gentrix: Conflict")
                    status->setText("This tab is parked. Recover it before rearranging.");
                else if (reason == "gentrix: StorageBlocked")
                    status->setText("Storage is blocked. Arrangements are unavailable.");
                else
                    status->setText("Preview unavailable. Refresh the tab and try again.");
                return;
            }
            const auto data = QJsonDocument::fromJson(proc->readAllStandardOutput()).object();
            const auto after = data["after"].toObject();
            if (data["before"].toObject() != tab || !matches(after)) {
                status->setText("Tab changed or preview incomplete. Refresh the tab and review again.");
                return;
            }
            if (history) {
                static const QRegularExpression operation("\\A(?!0{32})[0-9a-f]{32}\\z");
                const auto source = data["source"].toString();
                const int undo = data["undoDepth"].toInt(-1), redo = data["redoDepth"].toInt(-1);
                if (data["direction"] != action || !operation.match(source).hasMatch() ||
                    undo < 0 || redo < 0 || undo > 16 || redo > 16 - undo || !(action == "undo" ? undo : redo)) {
                    status->setText("Cannot verify the shared arrangement. Refresh and review again.");
                    return;
                }
                status->setText(QString("Shared history now · Undo: %1 · Redo: %2\nOriginal operation: %3\n"
                                        "The layout changes in all windows. Divider proportions stay local.")
                                    .arg(undo).arg(redo).arg(source));
                args.insert(4, source);
            } else if (action == "group") {
                status->setText("The highlighted pane moves beside the outlined group in all windows. The panes inside stay together.");
            } else {
                status->setText("Apply changes this tab’s layout in all windows.\nNo programs will start or stop.");
            }
            preview->setPixmap(diagram(after, pane, outlined).pixmap(preview->size()));
            forecast->setText(fit(after));
            copy->verified(read);
            paths->verified(tab, after);
            reviewed = std::move(args);
            confirm->setEnabled(true);
        });
        QTimer::singleShot(10000, proc, &QProcess::kill);
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", {"observe"});
        proc->write(read);
        proc->closeWriteChannel();
    }

    const QJsonObject tab;
    const QString pane;
    const ArrangementMap diagram;
    const std::function<QString(const QJsonObject &)> fit;
    QLabel *forecast = new QLabel;
    QHash<QString, QJsonObject> members;
    QComboBox *choice = new QComboBox, *side = new QComboBox, *target = new QComboBox;
    QComboBox *group = new QComboBox;
    QLabel *sideLabel, *targetLabel, *groupLabel;
    QSet<QString> outlined;
    int selectedGroup = -1, adjacentGroup = -1, adjacentSide = -1;
    QLabel *targetMap = new QLabel, *before = new QLabel, *preview = new QLabel, *status = note({});
    QPushButton *confirm = new QPushButton("Apply");
    ButtonActivation activation{this};
    LayoutPreview *copy = new LayoutPreview(activation);
    PanePaths *paths = new PanePaths(this, activation, pane);
    QProcess *active = nullptr;
    QByteArray diagnostic;
    QStringList reviewed;
};

} // namespace

QDialog *reviewArrangement(QWidget *parent, const QJsonObject &tab, const QString &pane, const QString &initial,
                           const QString &peer, const ArrangementMap &diagram, std::function<QString(const QJsonObject &)> fit,
                           std::function<void(QStringList)> apply)
{
    return new ArrangementDialog(parent, tab, pane, initial, peer, diagram, std::move(fit), std::move(apply));
}
