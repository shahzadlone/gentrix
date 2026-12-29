#include "colors.h"
#include "recovery.h"

#include <QApplication>
#include <QClipboard>
#include <QDateTime>
#include <QDialog>
#include <QHash>
#include <QJsonArray>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <utility>

QString savedThrough(const QJsonObject &checkpoint)
{
    bool ok = false;
    const auto ms = checkpoint["savedUnixMs"].toString().toLongLong(&ok);
    const auto date = QDateTime::fromMSecsSinceEpoch(ms).toUTC().toString(Qt::ISODateWithMs);
    return (ok && !date.isEmpty() ? "Saved through " + date : QString("Save time unavailable"))
        + (checkpoint["fallback"].toBool() ? " · Fallback: newer generation incomplete" : "");
}

namespace {

// These rows have no live Page, terminal view, client or operation channel.
struct Evidence final : QTreeWidgetItem {
    using QTreeWidgetItem::QTreeWidgetItem;
    QJsonObject tab;
    QString pane, task, detail, boundary;

    void identify(const QJsonObject &target, const QJsonObject &binding)
    {
        pane = target["pane"].toString();
        task = binding["task"].toString();
        detail += "\nPane: " + pane + " · Occupant " + target["occupant"].toString()
            + "\nRun: " + target["run"].toString() + "\nAttempt: " + target["attempt"].toString()
            + (task.isEmpty() ? "\nTask: not recorded" : "\ntask:" + task);
        if (binding.contains("project"))
            detail += "\nProject reference: " + binding["project"].toString();
    }
};

class Recovery final : public QDialog {
public:
    Recovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map)
        : QDialog(parent), map(std::move(map))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("recoveryDialog");
        setWindowTitle("Interrupted layout · Local · Read only");
        resize(890, 590);
        deskStyle(this, R"(
            QTreeWidget { background: palette(base); border: 1px solid palette(mid); padding: 5px; }
            QTreeWidget:focus { border-color: palette(bright-text); }
            QTreeWidget::item { padding: 5px; }
            QTreeWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }
            QLabel#recoveryTime { color: palette(link-visited); font-weight: 600; }
            QLabel#recoveryFacts { color: palette(light); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *time = new QLabel(savedThrough(checkpoint) + " · Generation " + checkpoint["serial"].toString());
        time->setObjectName("recoveryTime");
        time->setWordWrap(true);
        box->addWidget(time);
        auto *boundary = new QLabel("Different keeper · No jobs restarted. Only removed panes have recorded exit results. "
                                    "Check external actions with their issuer before repeating them.");
        boundary->setWordWrap(true);
        box->addWidget(boundary);
        auto *body = new QHBoxLayout;
        rows->setObjectName("recoveryTree");
        rows->setAccessibleName("Saved spaces, tabs, panes and removal records");
        rows->setHeaderHidden(true);
        rows->setUniformRowHeights(true);
        body->addWidget(rows, 2);
        auto *card = new QVBoxLayout;
        diagram->setObjectName("recoveryMap");
        diagram->setAlignment(Qt::AlignCenter);
        diagram->setMinimumHeight(112);
        diagram->setAccessibleName("Saved split structure, not window sizes");
        card->addWidget(diagram);
        preview->setObjectName("recoveryDetails");
        preview->setAccessibleName("Saved identity and placement");
        preview->setReadOnly(true);
        card->addWidget(preview, 1);
        body->addLayout(card, 3);
        box->addLayout(body, 1);
        const auto layout = checkpoint["layout"].toObject();
        const auto instance = layout["instance"].toObject();
        auto *facts = new QLabel("Original keeper: " + instance["keeper"].toString() + " · Boot: " + instance["boot"].toString()
            + "\nScreen, history, focus and drafts: not recorded. Files, backups, conversations and external receipts: unverified.");
        facts->setObjectName("recoveryFacts");
        facts->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        facts->setWordWrap(true);
        box->addWidget(facts);
        auto *actions = new QHBoxLayout;
        actions->addWidget(new QLabel("Read only · No input or size control"));
        actions->addStretch();
        copy->setObjectName("copySavedTask");
        copy->setAutoDefault(false);
        actions->addWidget(copy);
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(copy, &QPushButton::clicked, this, [this] {
            const auto *item = static_cast<Evidence *>(rows->currentItem());
            if (item && !item->task.isEmpty())
                QApplication::clipboard()->setText("task:" + item->task);
        });
        populate(layout);
        connect(rows, &QTreeWidget::currentItemChanged, this, [this](QTreeWidgetItem *current) {
            const auto *item = static_cast<Evidence *>(current);
            if (!item)
                return;
            copy->setEnabled(!item->task.isEmpty());
            preview->setPlainText(item->detail);
            if (!item->boundary.isEmpty())
                diagram->setText(item->boundary);
            else if (item->tab.isEmpty())
                diagram->setText(item->childCount() ? "Choose a tab to see its splits" : "Empty space at save time");
            else
                diagram->setPixmap(this->map(item->tab, item->pane).pixmap(200, 112));
        });
        rows->expandAll();
        auto *initial = rows->topLevelItem(0);
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            if (auto *tab = rows->topLevelItem(i)->child(0); tab && tab->childCount()) {
                initial = tab->child(0);
                break;
            }
        }
        rows->setCurrentItem(initial);
        rows->setFocus();
        open();
    }

private:
    void populate(const QJsonObject &layout)
    {
        QHash<QString, Evidence *> spaces;
        auto addSpace = [&](const QString &id, const QString &name) {
            auto *row = new Evidence(rows, {name});
            row->detail = name + "\nSpace: " + id + "\nLayout revision: " + layout["revision"].toString();
            spaces.insert(id, row);
        };
        const auto home = layout["space"].toString();
        addSpace(home, "Home");
        for (const auto &v : layout["spaces"].toArray()) {
            const auto space = v.toObject();
            addSpace(space["id"].toString(), space["name"].toString());
        }
        QHash<QString, QJsonObject> bindings;
        for (const auto &v : layout["tasks"].toArray()) {
            const auto entry = v.toObject();
            bindings.insert(entry["run"].toString(), entry);
        }
        for (const auto &v : layout["tabs"].toArray()) {
            const auto tab = v.toObject();
            const auto id = tab["id"].toString();
            auto *space = spaces.value(tab["space"].toString(home));
            const auto hold = tab["hold"].toObject();
            const QString state = tab.contains("end") ? "End recorded" : !hold.isEmpty() ? "Parked" : "Open";
            auto *group = new Evidence(space, {"Tab " + id.left(8) + " · " + state});
            group->tab = tab;
            group->detail = space->detail + "\nTab: " + id + " · Revision " + tab["revision"].toString()
                + "\nAt save time: " + state;
            if (!hold.isEmpty()) {
                const auto duration = hold["seconds"];
                group->detail += duration.isDouble() ? QString(" · %1 seconds").arg(duration.toInt()) : " · Unlimited";
                group->detail += "\nOriginal hold: " + hold["operation"].toString();
            }
            if (tab.contains("end"))
                group->detail += "\nEnd operation: " + tab["end"].toString() + " (not proof of exit)";
            auto addPane = [&](const QJsonObject &target, const QString &position) {
                auto *item = new Evidence(group, {"Pane " + target["pane"].toString().left(8) + " · " + position});
                item->tab = tab;
                item->detail = group->detail + "\nLeader exit and final output: unknown.";
                item->identify(target, bindings.value(target["run"].toString()));
                return item;
            };
            addPane(tab["root"].toObject(), "Root");
            for (const auto &branch : tab["splits"].toArray()) {
                const auto split = branch.toObject();
                auto *item = addPane(split["target"].toObject(), split["side"].toString());
                item->detail += "\nSplit: " + split["side"].toString() + " · Anchor: " + split["anchor"].toString();
            }
        }
        // These are historical placements, not children of the current tab.
        // The source may have moved spaces or disappeared into another tab.
        const auto closed = layout["closed"].toArray();
        if (!closed.isEmpty()) {
            auto *group = new Evidence(rows, {QString("Removed panes · %1").arg(closed.size())});
            group->boundary = "Outside the saved split tree";
            group->detail = "These panes were removed after leader exit and output drain. "
                            "Their text was not saved. An exit result does not verify files or external actions.";
            for (const auto &v : closed) {
                const auto record = v.toObject();
                const auto target = record["target"].toObject();
                auto *item = new Evidence(group, {"Pane " + target["pane"].toString().left(8) + " · Removed"});
                item->boundary = "Removed · No saved screen";
                item->detail = QString("Recorded leader exit: %1 · Output drained before removal").arg(record["exit"].toInt())
                    + "\nRemoval operation: " + record["operation"].toString()
                    + "\nOriginal space: " + spaces.value(record["space"].toString())->text(0) + " · " + record["space"].toString()
                    + "\nTab at removal: " + record["tab"].toString() + " · Revision " + record["revision"].toString();
                item->identify(target, bindings.value(target["run"].toString()));
            }
        }
        const auto retired = layout["retired"].toArray();
        if (!retired.isEmpty()) {
            auto *group = new Evidence(rows, {QString("Retired tabs · %1").arg(retired.size())});
            group->boundary = "No remaining split tree";
            group->detail = "The last pane moved to another tab. Retiring a tab is not evidence that any job exited.";
            for (const auto &v : retired) {
                const auto record = v.toObject();
                auto *item = new Evidence(group, {"Tab " + record["tab"].toString().left(8) + " · Retired"});
                item->boundary = group->boundary;
                item->detail = group->detail + "\nTab: " + record["tab"].toString() + " · Final revision " + record["revision"].toString();
            }
        }
    }

    PreviewMap map;
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *diagram = new QLabel;
    QPushButton *copy = new QPushButton("Copy task reference");
};
} // namespace

void inspectRecovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map)
{
    new Recovery(parent, checkpoint, std::move(map));
}
