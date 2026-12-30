#include "profile.h"
#include "guide.h"
#include "fetch.h"

#include <QApplication>
#include <QClipboard>
#include <QComboBox>
#include <QDateTime>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QMessageBox>
#include <QPushButton>
#include <QSysInfo>
#include <QTabWidget>
#include <QTreeWidget>
#include <QVBoxLayout>

namespace {
QLabel *note(const QString &text = {})
{
    auto *label = new QLabel;
    label->setWordWrap(true);
    label->setTextFormat(Qt::PlainText);
    label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    label->setText(text);
    return label;
}

QPushButton *action(const QString &name, const QString &text)
{
    auto *button = new QPushButton(text);
    button->setObjectName(name);
    button->setAutoDefault(false);
    return button;
}

QTreeWidget *table(const QString &name, const QStringList &columns, QWidget *parent = nullptr)
{
    auto *tree = new QTreeWidget(parent);
    tree->setObjectName(name);
    tree->setRootIsDecorated(false);
    tree->setHeaderLabels(columns);
    tree->setUniformRowHeights(true);
    tree->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    tree->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
    return tree;
}

QTreeWidget *routeTable(QWidget *parent = nullptr)
{
    return table("setupRoutes", {"Route", "Workspace match", "Place", "Slot", "Tool", "Saved project ID"}, parent);
}

void addRoutes(QTreeWidget *routes, const QJsonArray &entries)
{
    for (const auto &v : entries) {
        const auto row = v.toObject(), r = row["route"].toObject();
        new QTreeWidgetItem(routes, {r["id"].toString(), row["state"].toString(), r["place"].toString(),
            r["workspace"].toString(), r["entry"].toString(), row["project"].toString()});
    }
}

QString stamp(const QJsonObject &report)
{
    return QDateTime::fromMSecsSinceEpoch(report["observedUnixMs"].toInteger()).toUTC().toString(Qt::ISODateWithMs)
        + " · " + report["fingerprint"].toString();
}

class Setups final : public QDialog {
public:
    Setups(QWidget *parent, const QJsonObject &instance)
        : QDialog(parent), instance(instance), guard{"--instance", instance["boot"].toString(), instance["keeper"].toString()}
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("setupDialog");
        setWindowTitle("Settings · Compare setups");
        resize(890, 560);
        auto *box = new QVBoxLayout(this);
        auto *tabs = new QTabWidget;
        tabs->setObjectName("setupPages");
        box->addWidget(tabs, 1);
        auto *reports = new QWidget;
        auto *compare = new QVBoxLayout(reports);
        tabs->addTab(reports, "Compare reports");
        compare->addWidget(note("Compare this device with a copied report or paste two reports. These are dated, unverified observations. "
                                "A matching fingerprint means the reported portable settings match, not that a destination is reachable."));
        auto *bar = new QHBoxLayout;
        bar->addWidget(useLocal);
        bar->addWidget(pasteA);
        bar->addWidget(pasteB);
        bar->addStretch();
        compare->addLayout(bar);
        summary->setObjectName("setupComparison");
        compare->addWidget(summary);
        diff->setAccessibleName("Reported workspace matches by route ID");
        compare->addWidget(diff, 1);
        compare->addWidget(note("Available refers only to a matching project directory. A report cannot authorize a launch, bind a route, "
                                "change a profile or install a tool. Equal route IDs may refer to different targets in different profiles."));
        auto *device = new QWidget;
        auto *local = new QVBoxLayout(device);
        tabs->addTab(device, "This device");
        local->addWidget(note("Local · " + QSysInfo::machineHostName() + " · Saved profile, not the Settings draft. "
                              "Only a route with place = local can use a project here. Add directories in Projects first."));
        local->addWidget(identity);
        routes->setAccessibleName("Private local workspace matches");
        local->addWidget(routes, 1);
        auto *controls = new QHBoxLayout;
        projects->setObjectName("setupProject");
        projects->setAccessibleName("Adopted project directory");
        projects->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        controls->addWidget(projects, 1);
        controls->addWidget(bind);
        controls->addWidget(remove);
        local->addLayout(controls);
        local->addWidget(note("Report preview · Includes the profile fingerprint, time, default shell choice, layout support, route IDs "
                              "and directory status. Check for private names before copying. No paths, project IDs or binding records."));
        preview->setReadOnly(true);
        preview->setTabChangesFocus(true);
        preview->setObjectName("setupPreview");
        preview->setAccessibleName("Local report to copy");
        preview->setMaximumHeight(100);
        local->addWidget(preview);
        local->addWidget(copy, 0, Qt::AlignRight);
        auto *footer = new QHBoxLayout;
        status->setObjectName("setupStatus");
        footer->addWidget(status, 1);
        footer->addWidget(refresh);
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        footer->addWidget(close);
        box->addLayout(footer);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(refresh, &QPushButton::clicked, this, [this] { load(); });
        connect(routes, &QTreeWidget::currentItemChanged, this, &Setups::selection);
        connect(projects, &QComboBox::currentIndexChanged, this, &Setups::selection);
        connect(bind, &QPushButton::clicked, this, &Setups::review);
        connect(remove, &QPushButton::clicked, this, [this] {
            const auto *row = routes->currentItem();
            const auto id = row->text(0);
            confirm("Forget workspace match", "Route: " + id + "\nProject: " + row->text(5)
                    + "\nOnly this device’s match will be removed. The profile, jobs and directory will not change.",
                    {"route", "forget", id, revision}, id, {});
        });
        connect(copy, &QPushButton::clicked, this, [this] {
            QApplication::clipboard()->setText(preview->toPlainText());
            status->setText("Local report copied. Nothing sent.");
        });
        connect(pasteA, &QPushButton::clicked, this, [this] { paste(true); });
        connect(pasteB, &QPushButton::clicked, this, [this] { paste(false); });
        connect(useLocal, &QPushButton::clicked, this, [this] { localA = true; display(); });
        open();
        load();
    }

private:
    void selection()
    {
        const auto *item = routes->currentItem();
        bind->setEnabled(!busy && item && item->text(2) == "local" && !projects->currentData().toString().isEmpty());
        remove->setEnabled(!busy && item && !item->text(5).isEmpty() && !revision.isEmpty());
    }

    void pending(bool value)
    {
        busy = value;
        for (auto *button : {pasteA, pasteB, refresh, copy, useLocal})
            button->setEnabled(!busy);
        refresh->setEnabled(!busy && !instance.isEmpty());
        copy->setEnabled(!busy && !report.isEmpty());
        useLocal->setEnabled(copy->isEnabled() && !localA);
        routes->setEnabled(!busy);
        projects->setEnabled(!busy && projects->count() > 1);
        selection();
    }

    void load(const QString &message = {})
    {
        pending(true);
        routes->clear();
        projects->clear();
        projects->addItem("Select a project…");
        preview->clear();
        report = {};
        identity->clear();
        revision.clear();
        if (localA)
            display();
        status->setText("Checking the saved profile and this device…");
        if (instance.isEmpty())
            return unavailable();
        fetch(this, QStringList{"route", "details"} + guard, [this, message](const QJsonObject &data) {
            if (data["instance"] != instance || !data["report"].isObject() || !data["routes"].isArray())
                return unavailable();
            revision = data["revision"].toString();
            report = data["report"].toObject();
            preview->setPlainText(QString::fromUtf8(QJsonDocument(report).toJson(QJsonDocument::Compact)));
            identity->setText(stamp(report));
            for (const auto &v : data["projects"].toArray()) {
                const auto p = v.toObject();
                projects->addItem(p["root"].toString(), p["id"].toString());
            }
            addRoutes(routes, data["routes"].toArray());
            const auto removed = data["removed"].toObject();
            for (auto it = removed.begin(); it != removed.end(); ++it)
                new QTreeWidgetItem(routes, {it.key(), "removed route", {}, {}, {}, it.value().toString()});
            if (routes->topLevelItemCount())
                routes->setCurrentItem(routes->topLevelItem(0));
            status->setText(message.isEmpty() ? "Local observation refreshed." : message);
            display();
            pending(false);
        });
    }

    void unavailable()
    {
        identity->setText("Local profile, project catalog or private matches unavailable. Nothing is assumed empty.");
        status->setText("Local lookup unavailable. You can still paste two reports.");
        pending(false);
    }

    void paste(bool first)
    {
        const auto input = QApplication::clipboard()->text();
        if (input.isEmpty() || input.size() > ProfileDraft::maxBytes) {
            status->setText("Expected a device report up to 256 KiB. Comparison unchanged.");
            return;
        }
        pending(true);
        const auto other = first ? right : (localA ? report : left);
        const auto prior = other.isEmpty() ? input : QString::fromUtf8(QJsonDocument(other).toJson(QJsonDocument::Compact));
        const auto pair = QJsonArray{first ? input : prior, first ? prior : input};
        fetch(this, {"config", "compare-setups"}, [this, first](const QJsonObject &result) {
            if (!result["sameIntent"].isBool()) {
                status->setText("Invalid or unsupported report. Comparison unchanged.");
            } else {
                if (first) {
                    localA = false;
                    left = result["left"].toObject();
                } else {
                    right = result["right"].toObject();
                }
                status->setText("Pasted observation only. No local settings changed.");
                display();
            }
            pending(false);
        }, QJsonDocument(pair).toJson(QJsonDocument::Compact));
    }

    void display()
    {
        const auto a = localA ? report : left;
        const bool both = !a.isEmpty() && !right.isEmpty();
        const auto verdict = !both ? "Paste the missing report to compare." : a["fingerprint"] == right["fingerprint"]
            ? "Same portable fingerprint" : "Different portable fingerprints · Review the profiles separately.";
        summary->setText(QString(verdict) + (localA ? "\nA · This device · " : "\nA · Pasted · ")
            + (a.isEmpty() ? "Unavailable" : stamp(a)) + "\nB · Pasted · " + (right.isEmpty() ? "Not supplied" : stamp(right)));
        diff->clear();
        const auto flag = [](const QJsonObject &sample, const char *key) -> QString {
            return sample.isEmpty() ? "—" : sample[key].toBool() ? "Yes" : "No";
        };
        new QTreeWidgetItem(diff, {"Host / Plain shell default", flag(a, "hostShellDefault"), flag(right, "hostShellDefault")});
        new QTreeWidgetItem(diff, {"Route layout launch supported", flag(a, "layoutLaunch"), flag(right, "layoutLaunch")});
        QMap<QString, QTreeWidgetItem *> items;
        const auto fill = [&](const QJsonObject &sample, int column) {
            for (const auto &v : sample["workspaces"].toArray()) {
                const auto w = v.toObject();
                const auto id = w["id"].toString();
                auto *&row = items[id];
                if (!row)
                    row = new QTreeWidgetItem(diff, {"Workspace · " + id, a.isEmpty() ? "—" : "Not listed", right.isEmpty() ? "—" : "Not listed"});
                row->setText(column, w["state"].toString());
            }
        };
        fill(a, 1);
        fill(right, 2);
        useLocal->setEnabled(!busy && !localA && !report.isEmpty());
    }

    void review()
    {
        const auto id = routes->currentItem()->text(0), project = projects->currentData().toString();
        const auto root = projects->currentText();
        pending(true);
        fetch(this, QStringList{"route", "review", id, project} + guard, [this, id, project, root](const QJsonObject &plan) {
            pending(false);
            const auto route = plan["route"].toObject();
            if (plan["instance"] != instance || plan["fingerprint"] != report["fingerprint"] || route["id"] != id ||
                route["place"] != "local" || plan["project"] != project || plan["root"] != root || plan["review"].toString().size() != 64) {
                status->setText("Cannot verify this project and profile. Refresh before reviewing again.");
                return;
            }
            confirm("Bind on this device", "Route: " + id + " · local / " + route["workspace"].toString() + " / " + route["entry"].toString()
                + "\nLayout: " + route["layout"].toString() + " · Environment: " + plan["environment"].toString()
                + "\nPrevious project: " + plan["previous"].toString("None") + "\nSelected project: " + project + "\nFolder: " + root
                + "\n\n" + plan["effect"].toString(), QStringList{"route", "bind", id, project, plan["review"].toString()} + guard, id, project);
        });
    }

    void confirm(const QString &title, const QString &text, const QStringList &command, const QString &id, const QString &project)
    {
        auto *box = new QMessageBox(QMessageBox::Question, title, {}, QMessageBox::Cancel, this);
        box->setAttribute(Qt::WA_DeleteOnClose);
        box->setTextFormat(Qt::PlainText);
        box->setText(text);
        auto *ok = box->addButton(title, QMessageBox::AcceptRole);
        ok->setObjectName("setupConfirm");
        box->setDefaultButton(QMessageBox::Cancel);
        connect(box, &QMessageBox::finished, this, [this, box, ok, command, id, project] {
            if (box->clickedButton() != ok)
                return;
            pending(true);
            fetch(this, command, [this, id, project](const QJsonObject &result) {
                const bool confirmed = result["id"] == id && result["revision"].isString() &&
                    (project.isEmpty() ? result["project"].isNull() : result["project"] == project);
                load(confirmed ? "Private match updated. No program started." : "Change not confirmed. Check the refreshed matches.");
            });
        });
        box->open();
    }

    QJsonObject instance, report, left, right;
    QStringList guard;
    QString revision;
    bool busy = false, localA = true;
    QLabel *identity = note(), *summary = note(), *status = note();
    QTreeWidget *routes = routeTable();
    QTreeWidget *diff = table("setupDiff", {"Reported capability or route", "A", "B"});
    QPlainTextEdit *preview = new QPlainTextEdit;
    QComboBox *projects = new QComboBox;
    QPushButton *refresh = action("setupRefresh", "Refresh this device");
    QPushButton *copy = action("setupCopy", "Copy local report");
    QPushButton *useLocal = action("setupLocal", "Use this device as A");
    QPushButton *pasteA = action("setupPasteA", "Paste report A");
    QPushButton *pasteB = action("setupPasteB", "Paste report B");
    QPushButton *bind = action("setupBind", "Review match…");
    QPushButton *remove = action("setupRemove", "Forget match…");
};
}

QWidget *practiceRoutes(QWidget *page, const QJsonArray &entries)
{
    auto *routes = routeTable(page);
    routes->setAccessibleName("Example workspace matches, no connections");
    routes->setFocusPolicy(Qt::NoFocus);
    routes->setAttribute(Qt::WA_TransparentForMouseEvents);
    routes->setMinimumHeight(105);
    for (int column : {4, 5}) routes->setColumnHidden(column, true);
    addRoutes(routes, entries);
    for (int i = 0; i < routes->topLevelItemCount(); ++i) {
        auto *row = routes->topLevelItem(i);
        if (row->text(0) == "runner") routes->setCurrentItem(row);
    }
    return routes;
}

void compareSetups(QWidget *parent, const QJsonObject &instance)
{
    new Setups(parent, instance);
}
