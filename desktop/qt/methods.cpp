#include "palette.h"
#include "fetch.h"
#include "method_scope.h"

#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>

void discoverMethods(QWidget *parent, const QJsonObject &instance, const Ticket &ticket,
                     std::function<void(QJsonObject)> done)
{
    QStringList args{"describe", "--examples"};
    if (!ticket.task.isEmpty())
        args << "task:" + ticket.task << "--target" << QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact));
    else if (!ticket.space.isEmpty())
        args << "space:" + ticket.space;
    args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
    fetch(parent, args, [instance, ticket, done = std::move(done)](const QJsonObject &data) {
        const auto info = data["description"].toObject();
        const auto placement = data["scope"].toObject();
        if (info["instance"] != instance || info["version"] != 1 || !info["methods"].isArray() ||
            (!ticket.space.isEmpty() && placement["space"] != ticket.space) ||
            (!ticket.task.isEmpty() && (placement["task"] != ticket.task || placement["target"] != ticket.target ||
             placement["tab"] != ticket.tab || placement["tabRevision"] != ticket.revision)))
            return done({});
        done(data);
    });
}

namespace {
class Methods final : public QDialog {
public:
    Methods(QWidget *parent, const QJsonObject &instance, const Ticket &ticket)
        : QDialog(parent), instance(instance), ticket(ticket)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setWindowTitle("Show operation · Local");
        setObjectName("methodDialog");
        resize(760, 630);
        auto *layout = new QVBoxLayout(this);
        authority->setTextFormat(Qt::PlainText);
        authority->setWordWrap(true);
        authority->setObjectName("methodAuthority");
        layout->addWidget(authority);
        query->setObjectName("methodQuery");
        query->setClearButtonEnabled(true);
        query->setPlaceholderText("Filter negotiated methods or syntax");
        query->setAccessibleName(query->placeholderText());
        layout->addWidget(query);
        rows->setObjectName("methodRows");
        rows->setAccessibleName("Operations negotiated by this client");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Capability", "Storage", "Copyable example"});
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        rows->setUniformRowHeights(true);
        layout->addWidget(rows, 2);
        details->setReadOnly(true);
        details->setObjectName("methodDetails");
        details->setAccessibleName("Effect, result, command syntax and scope");
        details->setTabChangesFocus(true);
        layout->addWidget(details, 3);
        auto *note = new QLabel("Syntax: [optional], | alternatives. Copying shares identifiers, not control. "
                                "Inspect an uncertain operation by ID; never replay input or a signal.");
        note->setWordWrap(true);
        layout->addWidget(note);
        auto *bar = new QHBoxLayout;
        status->setObjectName("methodStatus");
        status->setWordWrap(true);
        bar->addWidget(status, 1);
        refresh->setObjectName("methodRefresh");
        copy->setObjectName("methodCopy");
        json->setObjectName("methodScope");
        for (auto *button : {refresh, json, copy}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        bar->addWidget(close);
        layout->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(query, &QLineEdit::textChanged, this, &Methods::filter);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Methods::select);
        connect(refresh, &QPushButton::clicked, this, &Methods::load);
        connect(copy, &QPushButton::clicked, this, [this] {
            QApplication::clipboard()->setText(command);
            status->setText("Example copied. Not run.");
        });
        connect(json, &QPushButton::clicked, this, [this] {
            QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(context).toJson(QJsonDocument::Compact)));
            status->setText("Scope copied. Not a request.");
        });
        open();
        query->setFocus();
        load();
    }

private:
    void load()
    {
        rows->clear();
        select();
        authority->setText("Checking the original keeper and layout…");
        refresh->setEnabled(false);
        query->setEnabled(false);
        discoverMethods(this, instance, ticket, [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto info = data["description"].toObject();
            if (data.isEmpty()) {
                authority->setText("Operation scope unavailable. The target or host may have changed, or discovery is unsupported. "
                                   "Close and refresh the desk before selecting a new scope.");
                return;
            }
            const auto limits = info["limits"].toObject();
            authority->setText(QString("Local · Protocol v1 · Control %1 bytes · Input %2 bytes · %3 outstanding\nKeeper %4 · Storage: %5")
                .arg(limits["control"].toInt()).arg(limits["input"].toInt()).arg(limits["outstanding"].toInt())
                .arg(instance["keeper"].toString(), info["storageFault"].toString("no fault reported")));
            context = {{"version", info["version"]}, {"instance", instance}, {"scope", data["scope"]}};
            examples = data["examples"].toObject();
            for (const auto &v : info["methods"].toArray()) {
                const auto method = v.toObject();
                const auto name = method["capability"].toString();
                auto *row = new QTreeWidgetItem(rows, {name, method["blocked"].toBool() ? "Blocked" : "Not blocked",
                    examples.contains(name) ? "Read or preview" : "Syntax only"});
                row->setData(0, Qt::UserRole, method);
            }
            query->setEnabled(true);
            query->setFocus();
            filter();
        });
    }

    void filter()
    {
        QTreeWidgetItem *first = nullptr;
        const auto term = query->text().trimmed();
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            row->setHidden(!row->text(0).contains(term, Qt::CaseInsensitive) &&
                !row->data(0, Qt::UserRole).toJsonObject()["usage"].toString().contains(term, Qt::CaseInsensitive));
            if (!first && !row->isHidden())
                first = row;
        }
        rows->setCurrentItem(first);
        if (first)
            rows->scrollToItem(first);
        select();
    }

    void select()
    {
        const auto *row = rows->currentItem();
        const bool selected = row && !row->isHidden();
        command.clear();
        status->clear();
        json->setEnabled(selected);
        copy->setEnabled(false);
        details->clear();
        if (!selected) {
            if (rows->topLevelItemCount())
                status->setText("No matching negotiated method.");
            return;
        }
        const auto method = row->data(0, Qt::UserRole).toJsonObject();
        const auto name = row->text(0);
        context["capability"] = name;
        const auto example = examples[name].toObject();
        const auto scope = context["scope"].toObject();
        QString text = method["effect"].toString() + "\nResult: " + method["result"].toString() +
            "\nSyntax: " + method["usage"].toString() + "\n";
        if (method["blocked"].toBool())
            text += "Blocked by the reported storage fault.\n";
        if (!example.isEmpty()) {
            command = example["command"].toString();
            text += "\n" + example["boundary"].toString() + "\n" + command + "\n";
            copy->setEnabled(!command.isEmpty());
        }
        text += "\nObserved context · Not a window or input grant\nBoot " + instance["boot"].toString();
        if (!scope.isEmpty()) {
            text += "\nSpace " + ticket.space + " · Layout revision " + scope["layoutRevision"].toString()
                + "\nTab " + ticket.tab + " · Revision " + ticket.revision + "\ntask:" + ticket.task
                + "\nPane " + ticket.pane() + " · Occupant " + ticket.target["occupant"].toString()
                + "\nRun " + ticket.target["run"].toString() + " · Attempt " + ticket.target["attempt"].toString();
        }
        details->setPlainText(text);
    }

    QJsonObject instance, context, examples;
    Ticket ticket;
    QString command;
    QLabel *authority = new QLabel, *status = new QLabel;
    QLineEdit *query = new QLineEdit;
    QTreeWidget *rows = new QTreeWidget;
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh"), *json = new QPushButton("Copy scope JSON"), *copy = new QPushButton("Copy example");
};
}

void showOperation(QWidget *parent, const QJsonObject &instance, const Ticket &ticket)
{
    new Methods(parent, instance, ticket);
}
