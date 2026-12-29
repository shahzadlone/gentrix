#include "recovery.h"
#include "fetch.h"

#include <QApplication>
#include <QClipboard>
#include <QHash>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRegularExpression>
#include <QSysInfo>
#include <QVBoxLayout>
#include <utility>

namespace {
QString receipt(const QJsonObject &data, const QJsonObject &instance)
{
    const auto refusal = data["refused"].toString();
    if (refusal == "storage_blocked")
        return "Private storage blocked. Repair storage and restart the node, not the keeper.";
    if (refusal == "missing")
        return "No reservation found here. This does not prove the action never happened.";
    if (refusal == "stale")
        return "Stale request or different keeper. The current desk cannot confirm the original effect.";
    if (refusal == "busy" || refusal == "unknown" || data.isEmpty())
        return "No confirmed result. Keep the operation ID and check the original desk. Do not submit it again.";
    if (!refusal.isEmpty())
        return "Refused: " + refusal + ". No retry was sent.";
    if (data["adopted"].isObject())
        return "Project adoption recorded.\nProject: " + data["adopted"].toObject()["id"].toString();
    const auto opened = data["opened"].toObject();
    const auto changed = data["changed"].toObject();
    const auto created = data["created_space"].toObject();
    if (opened["instance"] == instance)
        return "Launch recorded. Check the live desk for current status.\nPane: " + opened["pane"].toString() +
               "\nRun: " + opened["run"].toString() + "\nAttempt: " + opened["attempt"].toString();
    if (created["instance"] == instance)
        return "Space creation recorded.\nSpace: " + created["space"].toString() + "\nLayout revision: " + created["revision"].toString();
    if (changed["instance"] == instance) {
        QString result = "Tab change recorded.\nTab: " + changed["tab"].toString() + "\nRevision: " + changed["revision"].toString();
        if (changed["hold"].isObject())
            result += "\nHold: " + changed["hold"].toObject()["operation"].toString();
        if (changed["destination"].isString())
            result += "\nDestination: " + changed["destination"].toString();
        if (changed.contains("stops")) {
            result += "\nEnd outcomes at review time, not proof of exit:";
            for (const auto &member : changed["stops"].toArray()) {
                const auto stop = member.toObject();
                result += "\n" + stop["pane"].toString() + " · " + stop["state"].toString();
            }
        }
        return result;
    }
    return "No verified receipt for this keeper. Nothing retried.";
}

class Operations final : public QDialog {
public:
    Operations(QWidget *parent, QJsonObject instance) : QDialog(parent), instance(std::move(instance))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("operationsDialog");
        setWindowTitle("Operations · Local · " + QSysInfo::machineHostName());
        resize(720, 480);
        setStyleSheet(R"(
            QListWidget, QLineEdit { background: #0b0b0b; border: 1px solid #393939; padding: 6px;
                selection-background-color: #216539; selection-color: white; }
            QListWidget::item { padding: 5px; }
            QLineEdit:focus, QListWidget:focus { border-color: #39e265; }
            QPushButton#inspectOperation:enabled { background: #10271a; color: #39e265; }
        )");
        auto *box = new QVBoxLayout(this);
        auto *title = new QHBoxLayout;
        summary->setObjectName("operationSummary");
        summary->setWordWrap(true);
        title->addWidget(summary, 1);
        reload->setAutoDefault(false);
        reload->setObjectName("refreshOperations");
        title->addWidget(reload);
        box->addLayout(title);
        rows->setObjectName("pendingOperations");
        rows->setAccessibleName("Reservations without published receipts, oldest first");
        box->addWidget(rows, 1);
        auto *note = new QLabel("Pending does not prove a job started or failed. Inspect can record an existing result. "
                               "It never launches a job, takes control or changes tabs.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *line = new QHBoxLayout;
        id->setObjectName("operationId");
        id->setAccessibleName("Operation ID");
        id->setPlaceholderText("Select a reservation or enter an operation ID");
        line->addWidget(id, 1);
        copy->setObjectName("copyOperation");
        inspect->setObjectName("inspectOperation");
        for (auto *button : {copy, inspect}) {
            line->addWidget(button);
            button->setAutoDefault(false);
        }
        box->addLayout(line);
        details->setObjectName("operationDetails");
        details->setAccessibleName("Authority and receipt");
        details->setReadOnly(true);
        box->addWidget(details, 2);
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        box->addWidget(close, 0, Qt::AlignRight);
        connect(close, &QPushButton::clicked, this, &QDialog::accept);
        connect(reload, &QPushButton::clicked, this, &Operations::load);
        connect(rows, &QListWidget::currentTextChanged, this, [this] {
            if (const auto *row = rows->currentItem())
                id->setText(row->data(Qt::UserRole).toString());
        });
        connect(id, &QLineEdit::textChanged, this, &Operations::describe);
        connect(id, &QLineEdit::textEdited, rows, [this] { rows->setCurrentRow(-1); });
        connect(copy, &QPushButton::clicked, this, [this] { QApplication::clipboard()->setText(id->text()); });
        connect(inspect, &QPushButton::clicked, this, &Operations::lookup);
        open();
        load();
    }

private:
    QStringList guard() const
    {
        return {"--instance", instance["boot"].toString(), instance["keeper"].toString()};
    }

    void busy(bool value)
    {
        reload->setEnabled(!value);
        id->setEnabled(!value);
        rows->setEnabled(!value);
        describe();
    }

    void load()
    {
        busy(true);
        summary->setText("Reading reservations…");
        fetch(this, QStringList{"pending"} + guard(), [this](const QJsonObject &data) {
            if (!data["pending"].isArray()) {
                summary->setText("Refresh unavailable. Check the node, keeper and private storage. Previous entries may be stale.");
            } else {
                rows->clear();
                owners.clear();
                const auto items = data["pending"].toArray();
                for (const auto &value : items) {
                    const auto entry = value.toObject();
                    const auto owner = entry["instance"].toObject();
                    const auto operation = entry["operation"].toString();
                    owners.insert(operation, owner);
                    auto *row = new QListWidgetItem(operation + (owner == instance ? "   ·   Current keeper" :
                                                                   "   ·   Earlier keeper"), rows);
                    row->setData(Qt::UserRole, operation);
                    if (id->text() == operation)
                        rows->setCurrentItem(row);
                }
                summary->setText(items.isEmpty() ? QString("No pending reservations. You can still look up a lost reply.") :
                    QString("Pending at last refresh: %1 · Oldest first").arg(items.size()));
                if (id->text().isEmpty() && !items.isEmpty())
                    rows->setCurrentRow(0);
            }
            busy(false);
            if (rows->currentItem())
                rows->setFocus();
            else
                id->setFocus();
        });
    }

    void describe()
    {
        const auto operation = id->text();
        static const QRegularExpression pattern("\\A[0-9a-f]{32}\\z");
        const bool valid = pattern.match(operation).hasMatch() && operation != QString(32, '0');
        const auto owner = owners.value(operation, instance);
        inspect->setEnabled(valid && owner == instance && id->isEnabled());
        copy->setEnabled(valid);
        authority = "Keeper: " + owner["keeper"].toString() + "\nBoot: " + owner["boot"].toString() + "\n\n";
        details->setPlainText(authority + (owner != instance ? "Earlier keeper. This desk cannot reconcile that operation. Do not replay it." :
            !valid ? "Use the full 32-character lowercase, nonzero hexadecimal ID." :
            owners.contains(operation) ? "No published receipt at last refresh. The request may still be running." :
            "Inspect the exact operation on this desk. A missing entry is not a result."));
    }

    void lookup()
    {
        busy(true);
        details->setPlainText(authority + "Checking the original operation…");
        fetch(this, QStringList{"inspect", id->text()} + guard(), [this](const QJsonObject &data) {
            busy(false);
            details->setPlainText(authority + receipt(data, instance));
        });
    }

    const QJsonObject instance;
    QHash<QString, QJsonObject> owners;
    QString authority;
    QListWidget *rows = new QListWidget;
    QLineEdit *id = new QLineEdit;
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *summary = new QLabel;
    QPushButton *reload = new QPushButton("Refresh list");
    QPushButton *inspect = new QPushButton("Inspect receipt");
    QPushButton *copy = new QPushButton("Copy ID");
};
} // namespace

void inspectOperations(QWidget *parent, const QJsonObject &instance)
{
    new Operations(parent, instance);
}
