#include "palette.h"
#include "fetch.h"
#include "method_scope.h"
#include "visible_choice.h"
#include "tree_place.h"

#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QShortcut>
#include <QSignalBlocker>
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
    Methods(QWidget *parent, const QJsonObject &instance, const Ticket &ticket, const QJsonObject &keys)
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
        rows->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        layout->addWidget(rows, 2);
        installListKeys(query, rows, keys, ListEntry::FirstIfEmpty);
        layout->addWidget(hint);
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
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        layout->addWidget(status);
        refresh->setObjectName("methodRefresh");
        copy->setObjectName("methodCopy");
        json->setObjectName("methodScope");
        request->setObjectName("methodRequest");
        request->setToolTip("Copy a pinned JSON read or preview for gentrix observe. Does not run it.");
        for (auto *button : {refresh, json, request, copy}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        auto *close = new QPushButton("Close");
        close->setAutoDefault(false);
        bar->addWidget(close);
        layout->addLayout(bar);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(query, &QLineEdit::textChanged, this, [this] { filter(); });
        connect(rows, &QTreeWidget::currentItemChanged, this, &Methods::select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Methods::select);
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        activation.bind(refresh, [this] { load(); });
        activation.bind(copy, [this] {
            if (!readyToCopy()) return;
            QApplication::clipboard()->setText(command);
            copied("Example copied. Not run.");
        });
        activation.bind(request, [this] {
            if (!readyToCopy()) return;
            QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(read).toJson(QJsonDocument::Compact)));
            copied("Request copied. Not run.");
        });
        activation.bind(json, [this] {
            if (!readyToCopy()) return;
            QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(context).toJson(QJsonDocument::Compact)));
            copied("Scope copied. Not a request.");
        });
        open();
        query->setFocus();
        load();
    }

private:
    bool readyToCopy()
    {
        // A previous clipboard receipt must not look like a new copy
        // while asking the reader to confirm the revealed selection.
        status->setText(scopeHint);
        return choice.review(hint);
    }

    void copied(const QString &receipt)
    {
        hint->clear();
        status->setText(scopeHint.isEmpty() ? receipt : scopeHint + " · " + receipt);
    }

    void load()
    {
        const auto place = TreePlace::capture(rows);
        const auto previous = context.value("capability").toString();
        const bool initial = context.isEmpty();
        rows->clear();
        select();
        authority->setText("Checking the original keeper and layout…");
        refresh->setEnabled(false);
        discoverMethods(this, instance, ticket, [this, place, previous, initial, term = query->text()](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto info = data["description"].toObject();
            const auto scope = data["scope"].toObject();
            if (data.isEmpty() || (ticket.task.isEmpty() && !ticket.space.isEmpty() && !scope["empty"].toBool())) {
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
                row->setData(0, Qt::UserRole, name);
                row->setData(0, Qt::UserRole + 1, method);
                row->setData(0, Qt::AccessibleDescriptionRole, row->text(1) + " · " + row->text(2) + " · " + method["effect"].toString());
            }
            // Typing during discovery is a new search. Otherwise restore the
            // reading anchor independently of the chosen command and focus.
            if (initial || term != query->text()) filter();
            else {
                filter(false, previous);
                place.restore(rows);
            }
        });
    }

    void filter(bool chooseFirst = true, const QString &previous = {})
    {
        QSignalBlocker block(rows);
        QTreeWidgetItem *match = nullptr;
        const auto term = query->text().trimmed();
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            row->setHidden(!row->text(0).contains(term, Qt::CaseInsensitive) &&
                !row->data(0, Qt::UserRole + 1).toJsonObject()["usage"].toString().contains(term, Qt::CaseInsensitive));
            if (!match && !row->isHidden() && (chooseFirst || row->text(0) == previous))
                match = row;
        }
        rows->setCurrentItem(match);
        if (match) rows->scrollToItem(match);
        select();
        if (!match && chooseFirst && rows->topLevelItemCount()) status->setText("No matching negotiated method.");
    }

    void select()
    {
        activation.cancel();
        hint->clear();
        const auto *row = rows->currentItem();
        const bool selected = row && row->isSelected() && !row->isHidden();
        query->setAccessibleDescription(selected ? row->text(0) + " · " + row->text(2) + " · Down to review" :
            rows->topLevelItemCount() ? "No method selected" : QString());
        command.clear();
        scopeHint.clear();
        read = {};
        request->setEnabled(false);
        status->clear();
        json->setEnabled(selected);
        copy->setEnabled(false);
        details->clear();
        if (!selected) {
            context.remove("capability");
            if (rows->topLevelItemCount()) status->setText("Select a visible method to inspect it.");
            return;
        }
        const auto method = row->data(0, Qt::UserRole + 1).toJsonObject();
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
            const auto proposal = example["request"].toObject();
            const auto pin = proposal["scope"].toObject();
            const auto task = pin["task"].toObject(), space = pin["space"].toObject();
            const bool local = pin["host"] == instance;
            const auto tab = pin["tab"].toObject();
            const auto preview = proposal["preview"].toObject();
            const bool original = !ticket.tab.isEmpty() && tab["id"] == ticket.tab && tab["instance"] == instance &&
                (!proposal.contains("preview") || (preview["revision"] == ticket.revision && !preview["kind"].toString().isEmpty()));
            const bool focused = !ticket.task.isEmpty() && task["id"] == ticket.task && task["target"] == ticket.target;
            const bool placed = !ticket.space.isEmpty() && space["id"] == ticket.space && space["instance"] == instance &&
                                space["layoutRevision"] == scope["layoutRevision"];
            if (!method["blocked"].toBool() && proposal["version"] == 1 && proposal["capability"] == name &&
                pin.size() == 1 && (local || focused || placed || original)) {
                read = proposal;
                request->setEnabled(true);
                const auto destination = local ? "Whole host" : focused ? "Exact task" : original ? "Original tab · Does not follow a pane move" : "Space at this revision";
                scopeHint = preview.isEmpty() ? QString("JSON request · gentrix observe · ") + destination :
                    "Preview only · gentrix observe · Original tab at revision " + ticket.revision;
                status->setText(scopeHint);
            }
        }
        text += "\nObserved context · Not a window or input grant\nBoot " + instance["boot"].toString();
        if (!ticket.space.isEmpty())
            text += "\nSpace " + ticket.space + " · Layout revision " + scope["layoutRevision"].toString();
        if (!ticket.space.isEmpty() && ticket.task.isEmpty()) {
            text += "\nNo open tabs in this space.";
            if (!example.isEmpty() && name != "space.list")
                text += " This example is host-wide, not limited to this space.";
        }
        if (!ticket.task.isEmpty()) {
            text += "\nTab " + ticket.tab + " · Revision " + ticket.revision + "\ntask:" + ticket.task
                + "\nPane " + ticket.pane() + " · Occupant " + ticket.target["occupant"].toString()
                + "\nRun " + ticket.target["run"].toString() + " · Attempt " + ticket.target["attempt"].toString();
        }
        details->setPlainText(text);
    }

    ButtonActivation activation{this};
    QJsonObject instance, context, examples, read;
    Ticket ticket;
    QString command, scopeHint;
    QLabel *authority = new QLabel, *status = new QLabel;
    QLineEdit *query = new QLineEdit;
    QTreeWidget *rows = new QTreeWidget;
    VisibleChoice choice{rows, activation};
    QLabel *hint = choiceHint(rows);
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh"), *json = new QPushButton("Copy scope JSON"), *copy = new QPushButton("Copy example");
    QPushButton *request = new QPushButton("Copy request");
};
}

void showOperation(QWidget *parent, const QJsonObject &instance, const Ticket &ticket, const QJsonObject &keys)
{
    new Methods(parent, instance, ticket, keys);
}
