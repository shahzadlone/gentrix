#pragma once

#include "colors.h"
#include "host_shell.h"
#include "list_activation.h"
#include "tab_delivery.h"
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonObject>
#include <QLabel>
#include <QPushButton>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <functional>
#include <utility>

struct Ticket;
struct SplitPlan;
QDialog *newPaneInFolder(QWidget *parent, const QJsonObject &layout, const Ticket &origin, const SplitPlan &plan,
                         const QString &project, StartTab start);
void newProjectTab(QDialog *catalog, const QJsonObject &layout, const QString &space, const QString &project,
                   const QString &root, TabDelivery delivery, StartTab start);
struct ScratchFolder {
    QString path, operation;
};
void newTabInFolder(QWidget *parent, const QJsonObject &layout, const QString &space, const Ticket &origin,
                    const ScratchFolder &scratch, StartTab start);

// Only the CLI compares directory identities. The picker receives matching
// targets, not a list of other processes' working directories.
inline void chooseStartingFolder(QWidget *parent, const QJsonObject &folder, const QJsonObject &layout,
                                 std::function<void(QString)> view, std::function<void()> launch,
                                 std::function<void()> adopt = {})
{
    auto *dialog = new QDialog(parent);
    dialog->setWindowTitle(adopt ? "Dropped folder" : "Open starting folder");
    dialog->setObjectName("startingFolder");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setAttribute(Qt::WA_WindowPropagation);
    auto *box = new QVBoxLayout(dialog);
    box->setContentsMargins(18, 16, 18, 16);
    box->setSpacing(10);
    const auto label = [box](const QString &text) {
        auto *line = new QLabel(text);
        line->setTextFormat(Qt::PlainText);
        line->setWordWrap(true);
        box->addWidget(line);
        return line;
    };
    auto *title = label((adopt ? "Dropped folder · Local · " : "Starting folder · Local · ") + QSysInfo::machineHostName());
    title->setStyleSheet("font-size: 17px; font-weight: 600");
    const auto root = folder["cwd"].toString(), source = folder["source"].toString();
    auto *path = label(source == root ? quotedLiteral(root) : quotedLiteral(source) + "\nResolves to " + quotedLiteral(root));
    path->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    path->setObjectName("folderPath");
    auto *matches = new QTreeWidget(dialog);
    matches->setObjectName("folderMatches");
    matches->setAccessibleName("Panes whose original process was observed in this folder");
    matches->setRootIsDecorated(false);
    matches->setHeaderLabels({"Space", "Tab", "Pane", "State"});
    matches->header()->setSectionResizeMode(QHeaderView::Stretch);
    QHash<QString, QJsonObject> observed;
    for (const auto &entry : folder["matches"].toArray())
        observed.insert(entry.toObject()["pane"].toString(), entry.toObject());
    const auto home = layout["space"].toString();
    QHash<QString, QString> spaces{{home, "Home"}};
    for (const auto &entry : layout["spaces"].toArray()) {
        const auto space = entry.toObject();
        spaces.insert(space["id"].toString(), space["name"].toString());
    }
    for (const auto &entry : layout["tabs"].toArray()) {
        const auto tab = entry.toObject();
        if (tab.contains("end"))
            continue;
        const auto add = [&](const QJsonObject &target) {
            const auto pane = target["pane"].toString();
            if (observed.value(pane) != target)
                return;
            const auto id = tab["id"].toString(), space = tab["space"].toString(home);
            const bool held = tab["hold"].isObject();
            auto *row = new QTreeWidgetItem(matches, {spaces.value(space), id.left(8), pane.left(8), held ? "Parked" : "Open"});
            row->setData(0, Qt::UserRole, pane);
            row->setData(1, Qt::UserRole, "Space " + space + "\nTab " + id + "\nPane " + pane);
            row->setData(2, Qt::UserRole, held);
        };
        add(tab["root"].toObject());
        for (const auto &branch : tab["splits"].toArray())
            add(branch.toObject()["target"].toObject());
    }
    const bool found = matches->topLevelItemCount() > 0;
    QString info = found ? "Last observed matches · View checks the same pane without taking input. The process may change folders." :
                           "No matching process was observed. No new shell has been started.";
    if (const int missing = folder["unknown"].toInt())
        info += QString(" Could not check %1 process(es).").arg(missing);
    label(info);
    matches->setVisible(found);
    box->addWidget(matches);
    auto *selection = label({});
    selection->setObjectName("folderSelection");
    selection->setVisible(found);
    const auto mode = hostShellMode(folder);
    const bool allowed = !mode.isEmpty() && folder["review"].toString().size() == 64;
    if (allowed) {
        const auto destination = adopt ? quotedLiteral(folder["spaceName"]) + " · " + folder["space"].toString() : QString("Home space");
        label("New shell · Host / " + destination + " · " + quotedLiteral(folder["program"]) +
              "\n" + mode + "\nStarts in the folder above. Does not adopt a project or run project setup.");
    } else if (mode.isEmpty()) {
        label(hostShellIssue(folder) + "\nNo substitute shell will be started.");
    } else {
        label("New shell unavailable. Check storage, recovery and the Host setting before starting another shell.");
    }
    auto *actions = new ButtonActivation(dialog);
    actions->setParent(dialog);
    if (adopt) label(folder["saved"].toBool() ? "Already saved on this device. Show the project without starting anything." :
                                               "Review as project opens a separate save decision. No setup or shell.");
    auto *buttons = new QHBoxLayout;
    box->addLayout(buttons);
    buttons->addStretch();
    auto *cancel = new QPushButton("Cancel");
    cancel->setDefault(true);
    buttons->addWidget(cancel);
    auto *jump = new QPushButton("&View pane");
    jump->setObjectName("viewFolderMatch");
    jump->setAutoDefault(false);
    jump->setEnabled(false);
    jump->setVisible(found);
    buttons->addWidget(jump);
    if (adopt) {
        auto *project = new QPushButton(folder["saved"].toBool() ? "Show &project…" : "Review as &project…");
        project->setObjectName("reviewFolderProject");
        project->setAutoDefault(false);
        buttons->addWidget(project);
        actions->bind(project, [dialog, adopt = std::move(adopt)] {
            if (acceptLayer(dialog)) adopt();
        });
    }
    auto *start = new QPushButton("&New host shell");
    start->setObjectName("openFolderShell");
    start->setAutoDefault(false);
    start->setEnabled(allowed);
    buttons->addWidget(start);
    deskStyle(dialog, "QTreeWidget { background: palette(base); border: 1px solid palette(mid); }"
                      "QTreeWidget:focus, QPushButton:focus { border: 1px solid palette(bright-text); }");
    QObject::connect(matches, &QTreeWidget::currentItemChanged, dialog, [actions, selection, jump](QTreeWidgetItem *row) {
        actions->cancel();
        const bool held = row && row->data(2, Qt::UserRole).toBool();
        selection->setText(row ? row->data(1, Qt::UserRole).toString() +
                           (held ? "\nRecover this tab from Parked before viewing." : "") : QString());
        jump->setEnabled(row && !held);
    });
    QObject::connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
    actions->bind(jump, [dialog, matches, view = std::move(view)] {
        const auto pane = matches->currentItem()->data(0, Qt::UserRole).toString();
        if (acceptLayer(dialog)) view(pane);
    });
    actions->bind(start, [dialog, launch = std::move(launch)] {
        if (acceptLayer(dialog)) launch();
    });
    if (found)
        matches->setCurrentItem(matches->topLevelItem(0));
    cancel->setFocus();
    dialog->resize(folder.contains("spaceName") ? 680 : 510, found ? 510 : 310);
    dialog->open();
}
