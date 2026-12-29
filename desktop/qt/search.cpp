#include "search.h"

#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QSysInfo>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>

namespace {

// Both operations are read-only. Cancelling the window must never wait for a
// client or let a late answer act on a replacement window.
void fetch(QDialog *dialog, const QStringList &args, std::function<void(QJsonObject)> done)
{
    auto *client = new QProcess(QCoreApplication::instance());
    client->setWorkingDirectory(QDir::homePath());
    client->setStandardInputFile(QProcess::nullDevice());
    client->setStandardErrorFile(QProcess::nullDevice());
    QObject::connect(dialog, &QObject::destroyed, client, &QProcess::kill);
    QObject::connect(client, &QProcess::readyReadStandardOutput, client, [client] {
        if (client->bytesAvailable() > 2 * 1024 * 1024)
            client->kill();
    });
    QObject::connect(client, &QProcess::finished, client, &QObject::deleteLater);
    QObject::connect(client, &QProcess::finished, dialog, [client, done](int code, QProcess::ExitStatus state) {
        done(!code && state == QProcess::NormalExit
            ? QJsonDocument::fromJson(client->readAllStandardOutput()).object() : QJsonObject());
    });
    QObject::connect(client, &QProcess::errorOccurred, dialog, [client, done](QProcess::ProcessError error) {
        if (error == QProcess::FailedToStart) {
            client->deleteLater();
            done({});
        }
    });
    QTimer::singleShot(8000, client, &QProcess::kill);
    client->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
}

class Search final : public QDialog {
public:
    Search(QWidget *parent, const QString &keeper, const QString &filter, PreviewMap map,
           std::function<void(Ticket, QString)> jump) : QDialog(parent), map(std::move(map))
    {
        setObjectName("taskSearch");
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Search · Local · " + QSysInfo::machineHostName());
        resize(850, 530);
        setStyleSheet(R"(
            QLineEdit, QTreeWidget { background: #0b0b0b; border: 1px solid #393939; padding: 6px; }
            QLineEdit:focus, QTreeWidget:focus { border-color: #39e265; }
            QTreeWidget::item { padding: 5px; }
            QTreeWidget::item:selected { background: #216539; color: white; }
            QHeaderView::section { border: none; background: #1c1c1c; padding: 5px; }
        )");
        auto *box = new QVBoxLayout(this);
        query->setObjectName("searchQuery");
        query->setAccessibleName("Search local tasks");
        query->setPlaceholderText("Purpose, space, project path, task or pane ID");
        query->setText(filter);
        query->selectAll();
        box->addWidget(query);
        rows->setObjectName("searchResults");
        rows->setAccessibleName("Task destinations");
        rows->setHeaderLabels({"Purpose", "Space", "Tab", "Pane", "State"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->header()->setSectionResizeMode(QHeaderView::Stretch);
        box->addWidget(rows, 1);
        auto *panel = new QHBoxLayout;
        preview->setObjectName("searchPreview");
        preview->setAccessibleName("Destination preview");
        preview->setReadOnly(true);
        preview->setMaximumHeight(160);
        preview->setPlainText("Looking up local tasks…");
        diagram->setObjectName("searchMap");
        panel->addWidget(diagram);
        panel->addWidget(preview, 1);
        box->addLayout(panel);
        auto *actions = new QHBoxLayout;
        actions->addWidget(new QLabel("Preview only · Jump never starts a job or requests input."));
        actions->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setDefault(true);
        actions->addWidget(cancel);
        go->setObjectName("searchJump");
        go->setAutoDefault(false);
        go->setEnabled(false);
        actions->addWidget(go);
        box->addLayout(actions);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(query, &QLineEdit::textChanged, this, &Search::filterRows);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Search::describe);
        connect(go, &QPushButton::clicked, this, [this, jump = std::move(jump)] {
            const auto dest = current;
            const auto text = query->text();
            accept();
            jump(dest, text);
        });
        query->setFocus();
        open();
        fetch(this, {"search"}, [this, keeper](const QJsonObject &data) {
            const auto layout = data["layout"].toObject();
            if (layout["instance"].toObject()["keeper"].toString() != keeper || !data["results"].isArray()) {
                preview->setPlainText("Local desk unavailable or replaced. No task was opened.");
                return;
            }
            for (const auto &v : layout["tabs"].toArray()) {
                const auto tab = v.toObject();
                tabs.insert(tab["id"].toString(), tab);
            }
            for (const auto &v : data["results"].toArray()) {
                const auto r = v.toObject();
                const auto target = r["target"].toObject();
                const auto pane = target["pane"].toString();
                const auto id = r["tab"].toString();
                const auto space = r["spaceName"].toString();
                const auto purpose = r["purpose"].toString("Terminal");
                const QString state = r["ended"].toBool() ? "Ended" : r["parked"].toBool() ? "Parked" : "Open";
                auto *row = new QTreeWidgetItem(rows, {purpose, space, id.left(10), pane.left(10), state});
                row->setData(0, Qt::UserRole, r);
                row->setData(0, Qt::UserRole + 1, QStringList{"Local", QSysInfo::machineHostName(), purpose,
                    space, r["space"].toString(), id, pane, target["run"].toString(), r["root"].toString(),
                    r["project"].toString(), "task:" + r["task"].toString()}.join('\n'));
            }
            loaded = true;
            filterRows();
        });
    }

private:
    void filterRows()
    {
        if (!loaded)
            return;
        QTreeWidgetItem *first = nullptr;
        const auto text = query->text().trimmed();
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            row->setHidden(!row->data(0, Qt::UserRole + 1).toString().contains(text, Qt::CaseInsensitive));
            if (!first && !row->isHidden())
                first = row;
        }
        auto *selected = rows->currentItem();
        if (!selected || selected->isHidden())
            rows->setCurrentItem(first);
        describe();
    }

    void describe()
    {
        go->setEnabled(false);
        auto *item = rows->currentItem();
        if (!item || item->isHidden()) {
            preview->setPlainText("No matching local tasks.");
            diagram->clear();
            return;
        }
        const auto r = item->data(0, Qt::UserRole).toJsonObject();
        current = {r["space"].toString(), r["tab"].toString(), r["task"].toString(), r["target"].toObject(), {}};
        const auto tab = tabs.value(current.tab);
        current.revision = tab["revision"].toString();
        const auto icon = map(tab, current.pane());
        diagram->setPixmap(icon.pixmap(144, 88));
        QString text = "Local · " + QSysInfo::machineHostName() + " / " + item->text(1) + " / " + item->text(0)
            + "\nTab: " + current.tab + "\nPane: " + current.pane() + "\ntask:" + current.task;
        if (r["project"].isString())
            text += "\nProject: " + r["root"].toString("Root unavailable") + " · " + r["project"].toString();
        if (r["ended"].toBool())
            text += "\nThis tab ended. No job will be restarted.";
        else if (r["parked"].toBool())
            text += "\nRecover this tab from Parked in its space before jumping.";
        else
            go->setEnabled(!tab.isEmpty() && !current.task.isEmpty() && !current.pane().isEmpty());
        preview->setPlainText(text);
    }

    QLineEdit *query = new QLineEdit;
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *diagram = new QLabel;
    QPushButton *go = new QPushButton("Jump");
    QHash<QString, QJsonObject> tabs;
    Ticket current;
    PreviewMap map;
    bool loaded = false;
};
} // namespace

void searchTasks(QWidget *parent, const QString &keeper, const QString &filter,
                 PreviewMap map, std::function<void(Ticket, QString)> jump)
{
    new Search(parent, keeper, filter, std::move(map), std::move(jump));
}

void showEvidence(QWidget *parent, const Ticket &ticket, const QString &reason)
{
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setObjectName("routeEvidence");
    dialog->setWindowTitle("Destination unavailable");
    dialog->resize(700, 385);
    auto *box = new QVBoxLayout(dialog);
    auto *message = new QLabel(reason + "\nLocal · task:" + ticket.task + "\nNo job was started. Read-only terminal evidence:");
    message->setTextFormat(Qt::PlainText);
    message->setWordWrap(true);
    box->addWidget(message);
    auto *text = new QPlainTextEdit;
    text->setObjectName("retainedOutput");
    text->setReadOnly(true);
    text->setPlainText("Looking up the original task…");
    box->addWidget(text);
    auto *close = new QPushButton("Close");
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    box->addWidget(close);
    dialog->open();
    fetch(dialog, {"evidence", "task:" + ticket.task}, [text, ticket](const QJsonObject &result) {
        if (result["task"].toString() != ticket.task || result["target"].toObject() != ticket.target || !result["text"].isString()) {
            text->setPlainText("Gap · No verified output is available for this occupant.");
            return;
        }
        text->setPlainText("Frame " + result["frame"].toString() + " · " + (result["finished"].toBool() ? "Final" : "Snapshot")
            + "\n" + result["text"].toString());
    });
}
