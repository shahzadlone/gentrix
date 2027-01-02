#include "pane_transfer.h"
#include "colors.h"
#include "fetch.h"
#include "layout_preview.h"
#include "pane_paths.h"

#include <QComboBox>
#include <QDialog>
#include <QGridLayout>
#include <QJsonArray>
#include <QLabel>
#include <QPushButton>
#include <QSignalBlocker>
#include <QVBoxLayout>
#include <utility>

namespace {
QJsonObject version(const QJsonObject &tab)
{
    return {{"tab", tab["id"]}, {"revision", tab["revision"]}};
}

QString next(const QJsonValue &revision, int steps = 1)
{
    return QString::number(revision.toString().toULongLong() + steps);
}

QJsonObject findTab(const QJsonObject &layout, const QString &id)
{
    for (const auto &entry : layout["tabs"].toArray())
        if (entry.toObject()["id"] == id)
            return entry.toObject();
    return {};
}

using Members = QHash<QString, QJsonObject>;
Members members(const QJsonObject &tab)
{
    if (tab.isEmpty())
        return {};
    const auto root = tab["root"].toObject();
    Members seen{{root["pane"].toString(), root}};
    for (const auto &item : tab["splits"].toArray()) {
        const auto branch = item.toObject();
        const auto target = branch["target"].toObject();
        const auto id = target["pane"].toString();
        if (id.isEmpty() || seen.contains(id) || !seen.contains(branch["anchor"].toString()))
            return {};
        seen.insert(id, target);
    }
    return seen;
}

class MoveDialog final : public QDialog {
public:
    MoveDialog(QWidget *parent, const QJsonObject &layout, const QString &sourceId, const QString &moving,
               const QString &initial, const QHash<QString, QString> &tabs, PreviewMap diagram,
               std::function<void(PaneTransfer)> apply, const SplitPlan &split)
        : QDialog(parent), layout(layout), source(findTab(layout, sourceId)), pane(moving), diagram(std::move(diagram)), split(split)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Move pane to tab");
        auto *origin = parent->focusWidget();
        if (origin)
            connect(this, &QDialog::rejected, origin, [origin] { origin->setFocus(); });
        setObjectName("transferDialog");
        deskStyle(this, R"(
            QComboBox { padding: 5px; background: palette(base); border: 1px solid palette(mid); }
            QComboBox:focus, QPushButton:focus { border: 1px solid palette(link); }
            QPushButton#moveApply:enabled { color: palette(highlighted-text); background: palette(highlight); font-weight: 600; }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(18, 16, 18, 16);
        box->setSpacing(10);
        auto *heading = new QLabel("Move pane " + pane + "\nFrom tab " + sourceId);
        heading->setTextFormat(Qt::PlainText);
        heading->setTextInteractionFlags(Qt::TextSelectableByMouse);
        box->addWidget(heading);
        auto *grid = new QGridLayout;
        box->addLayout(grid);
        const auto field = [grid](int row, const QString &label, const QString &name, QComboBox *combo) {
            auto *caption = new QLabel(label);
            caption->setBuddy(combo);
            combo->setObjectName(name);
            combo->setAccessibleName(QString(label).remove('&'));
            grid->addWidget(caption, row, 0);
            grid->addWidget(combo, row, 1);
        };
        field(0, "&Destination", "moveDestination", destination);
        field(1, "&Beside pane", "moveAnchor", anchor);
        field(2, "&Position", "moveSide", side);
        grid->setColumnStretch(1, 1);
        const bool staged = !split.anchor.isEmpty();
        if (!staged && !source["splits"].toArray().isEmpty())
            destination->addItem("New tab in this space", QString());
        destination->setMinimumContentsLength(24);
        destination->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        for (const auto &tab : transferPeers(layout, sourceId, tabs)) {
            const auto id = tab["id"].toString();
            if (!staged || id == initial)
                destination->addItem(tabs.value(id), id);
        }
        destination->setEnabled(!staged);
        if (!initial.isEmpty())
            destination->setCurrentIndex(destination->findData(initial));
        side->addItem("Left", "left");
        side->addItem("Right", "right");
        side->addItem("Above", "above");
        side->addItem("Below", "below");
        side->setCurrentIndex(staged ? side->findData(split.side) : 1);
        auto *maps = new QGridLayout;
        box->addLayout(maps);
        const auto column = [maps](int col, const QString &title, QLabel *image) {
            maps->addWidget(new QLabel(title), 0, col, Qt::AlignCenter);
            image->setAccessibleName(title);
            image->setFixedSize(188, 100);
            image->setAlignment(Qt::AlignCenter);
            maps->addWidget(image, 1, col, Qt::AlignCenter);
        };
        column(0, "Source after move", left);
        column(1, "Destination after move", right);
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        status->setObjectName("moveStatus");
        status->setMinimumHeight(64);
        box->addWidget(status);
        auto *buttons = new QHBoxLayout;
        box->addLayout(buttons);
        buttons->addWidget(copy);
        buttons->addWidget(paths);
        buttons->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setDefault(true);
        buttons->addWidget(cancel);
        stay->setObjectName("moveOnly");
        stay->setToolTip("Do not follow the moved pane. If it had focus, choose where to type next.");
        confirm->setObjectName("moveApply");
        confirm->setToolTip("Focus this pane after confirming its new location. Never take input from another viewer.");
        const auto submit = [this, apply = std::move(apply)](bool follow) {
            auto change = std::move(approved);
            change.follow = follow;
            auto *stage = this->split.anchor.isEmpty() ? nullptr : qobject_cast<QDialog *>(parentWidget());
            if (acceptLayer(this, stage)) apply(std::move(change));
        };
        for (auto *action : {stay, confirm}) {
            action->setAutoDefault(false);
            action->setAccessibleDescription(action->toolTip());
            buttons->addWidget(action);
            activation.bind(action, [submit, follow = action == confirm] { submit(follow); });
        }
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(destination, &QComboBox::currentIndexChanged, this, &MoveDialog::choose);
        for (auto *combo : {anchor, side})
            connect(combo, &QComboBox::currentIndexChanged, this, &MoveDialog::review);
        delay.setSingleShot(true);
        connect(&delay, &QTimer::timeout, this, &MoveDialog::preview);
        cancel->setFocus();
        open();
        choose();
    }

private:
    void choose()
    {
        const QSignalBlocker block(anchor);
        anchor->clear();
        target = findTab(layout, destination->currentData().toString());
        if (!target.isEmpty()) {
            const auto add = [this](const QJsonObject &member) {
                const auto id = member["pane"].toString();
                anchor->addItem(diagram(target, id), id, id);
            };
            add(target["root"].toObject());
            for (const auto &item : target["splits"].toArray())
                add(item.toObject()["target"].toObject());
        }
        const bool staged = !split.anchor.isEmpty();
        if (staged)
            anchor->setCurrentIndex(anchor->findData(split.anchor));
        anchor->setEnabled(!staged && !target.isEmpty());
        side->setEnabled(!staged && !target.isEmpty());
        review();
    }

    void review()
    {
        activation.cancel();
        copy->reset();
        paths->reset();
        ++generation;
        delay.stop();
        approved = {};
        stay->setEnabled(false);
        confirm->setEnabled(false);
        left->clear();
        right->clear();
        if (destination->currentIndex() < 0 || (!split.anchor.isEmpty() && (anchor->currentIndex() < 0 || side->currentIndex() < 0))) {
            status->setText("Choose another open tab in the same space and project. Only a split can move to a new tab.");
            return;
        }
        status->setText("Checking both layouts…");
        delay.start(60);
    }

    void preview()
    {
        QJsonObject fields{{"kind", target.isEmpty() ? "newTab" : "beside"}, {"pane", pane}};
        if (!target.isEmpty()) {
            fields["destination"] = version(target);
            fields["anchor"] = anchor->currentData().toString();
            fields["side"] = side->currentData().toString();
        }
        const auto read = LayoutPreview::observation(source, "pane.transfer", fields);
        fetch(this, {"observe"}, [this, ticket = generation, read](const QJsonObject &result) {
            if (ticket != generation)
                return;
            if (!verify(result)) {
                status->setText("Could not verify this move. Check storage, keeper support and both tab revisions. No change sent.");
                return;
            }
            const auto src = approved.after["source"].toObject(), dest = approved.after["destination"].toObject();
            if (src.isEmpty())
                left->setText("Empty tab removed");
            else
                left->setPixmap(diagram(src, {}).pixmap(left->size()));
            right->setPixmap(diagram(dest, pane).pixmap(right->size()));
            QString text = "Local · " + result["spaceName"].toString() + " · To tab " + dest["id"].toString();
            if (result["project"].isObject())
                text += "\nProject: " + result["project"].toObject()["root"].toString();
            if (src.isEmpty())
                text += "\nThis is the last pane. Its empty source tab will be removed.";
            if (split.floating)
                text += QString("\nFloat here · Shared tile %1 · Dock at %2% in this window.").arg(split.side).arg(split.percent);
            else if (!split.anchor.isEmpty())
                text += QString("\nTile %1 at %2% in this window, subject to minimum sizes.").arg(split.side).arg(split.percent);
            text += "\nSame job, folder and input owner. No restart. All windows see the new layout.";
            text += "\nMove only keeps focus here. If the focused pane moves, choose where to type next.";
            status->setText(text);
            copy->verified(read);
            paths->verified(source, src, target, dest);
            stay->setEnabled(true);
            confirm->setEnabled(true);
            // The verified destination and retirement warning can wrap over
            // several lines. Don't squeeze them into the preflight label.
            adjustSize();
        }, read);
    }

    bool verify(const QJsonObject &result)
    {
        const auto before = result["before"].toObject(), after = result["after"].toObject();
        const auto request = result["request"].toObject(), owner = layout["instance"].toObject();
        const auto src = after["source"].toObject(), dest = after["destination"].toObject();
        const auto destId = dest["id"].toString();
        const auto where = request["destination"].toObject();
        const auto op = request["operation"].toString();
        auto remaining = members(source), receiving = members(target);
        const auto moving = remaining.take(pane);
        const bool retire = remaining.isEmpty();
        if (moving.isEmpty() || request["instance"] != owner || request["layout"] != layout["revision"] ||
            op.size() != 32 || request["source"] != version(source) || request["pane"] != pane ||
            request["retire"] != retire || before["source"] != source || before["destination"].toObject() != target ||
            destId.size() != 32 || dest["space"] != source["space"] || src.isEmpty() != retire ||
            (!retire && (src["id"] != source["id"] || src["space"] != source["space"] || src["revision"] != next(source["revision"]))) ||
            src["hold"].isObject() || dest["hold"].isObject() || src.contains("end") || dest.contains("end"))
            return false;
        receiving.insert(pane, moving);
        if (members(src) != remaining || members(dest) != receiving)
            return false;
        QStringList args{"move-pane", owner["boot"].toString(), owner["keeper"].toString(), layout["revision"].toString(),
                         source["id"].toString(), source["revision"].toString(), pane, retire ? "retire" : "keep"};
        if (target.isEmpty()) {
            if (retire || where["new"].toObject()["tab"] != destId || !findTab(layout, destId).isEmpty() || dest["revision"] != "1")
                return false;
            args << "new" << destId;
        } else {
            const auto beside = where["beside"].toObject();
            const auto branches = dest["splits"].toArray();
            if (branches.isEmpty())
                return false;
            const auto added = branches.last().toObject();
            if (destId != target["id"] || dest["revision"] != next(target["revision"]) || beside["tab"] != version(target) ||
                beside["anchor"] != anchor->currentData().toString() || beside["side"] != side->currentData().toString() ||
                added["target"] != moving || added["anchor"] != beside["anchor"] || added["side"] != beside["side"])
                return false;
            args << "beside" << destId << target["revision"].toString() << beside["anchor"].toString() << beside["side"].toString();
        }
        args << "--operation" << op;
        approved = {request, after, args};
        return true;
    }

    const QJsonObject layout, source;
    const QString pane;
    PreviewMap diagram;
    SplitPlan split;
    QJsonObject target;
    QComboBox *destination = new QComboBox, *anchor = new QComboBox, *side = new QComboBox;
    QLabel *left = new QLabel, *right = new QLabel, *status = new QLabel;
    QPushButton *stay = new QPushButton("Move only"), *confirm = new QPushButton("Move and follow");
    ButtonActivation activation{this};
    LayoutPreview *copy = new LayoutPreview(activation);
    PanePaths *paths = new PanePaths(this, activation, pane);
    PaneTransfer approved;
    QTimer delay;
    quint64 generation = 0;
};
} // namespace

bool PaneTransfer::accepted(const QJsonObject &receipt) const
{
    auto source = request["source"].toObject();
    source["revision"] = next(source["revision"]);
    return receipt["request"] == request && receipt["layout"] == next(request["layout"], 2) &&
           receipt["source"] == source && receipt["destination"] == version(after["destination"].toObject());
}

bool PaneTransfer::matches(const QJsonObject &layout) const
{
    const auto source = request["source"].toObject()["tab"].toString();
    const auto dest = after["destination"].toObject();
    return layout["instance"] == request["instance"] && layout["revision"] == next(request["layout"], 2) &&
           findTab(layout, source) == after["source"].toObject() && findTab(layout, dest["id"].toString()) == dest;
}

QList<QJsonObject> transferPeers(const QJsonObject &layout, const QString &id, const QHash<QString, QString> &names)
{
    const auto fixed = findTab(layout, id);
    QHash<QString, QString> projects;
    for (const auto &value : layout["tasks"].toArray()) {
        const auto task = value.toObject();
        projects.insert(task["run"].toString(), task["project"].toString());
    }
    const auto project = projects.value(fixed["root"].toObject()["run"].toString());
    QList<QJsonObject> peers;
    for (const auto &value : layout["tabs"].toArray()) {
        const auto tab = value.toObject();
        const auto other = tab["id"].toString();
        if (other != id && names.contains(other) && tab["space"] == fixed["space"] &&
            projects.value(tab["root"].toObject()["run"].toString()) == project)
            peers.append(tab);
    }
    return peers;
}

QDialog *reviewPaneTransfer(QWidget *parent, const QJsonObject &layout, const QString &source, const QString &pane,
                            const QString &destination, const QHash<QString, QString> &tabs, PreviewMap diagram,
                            std::function<void(PaneTransfer)> apply, const SplitPlan &split)
{
    return new MoveDialog(parent, layout, source, pane, destination, tabs, std::move(diagram), std::move(apply), split);
}
