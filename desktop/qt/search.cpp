#include "search.h"

#include "fetch.h"
#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMenu>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <tuple>

namespace {

// Sorting must not use the previous query's ordering to break a tie.
class Destination final : public QTreeWidgetItem {
public:
    Destination(QTreeWidget *tree, const QJsonObject &record, const QStringList &recent, const WindowNames &names)
        : QTreeWidgetItem(tree), record(record), ordinal(tree->topLevelItemCount() - 1)
    {
        const auto target = record["target"].toObject();
        const auto task = record["task"].toString();
        const auto tab = record["tab"].toString();
        const auto pane = target["pane"].toString();
        const auto space = record["spaceName"].toString();
        const bool empty = task.isEmpty();
        const auto purpose = empty ? QString() : record["purpose"].toString("Terminal");
        const auto state = empty ? "Empty" : record["ended"].toBool() ? "Ended" :
                           record["parked"].toBool() ? "Parked" : "Open";
        setText(0, empty ? "Space" : purpose);
        setText(1, space);
        setText(2, tab.left(10));
        setText(3, pane.left(10));
        setText(4, state);
        ids.append(record["space"].toString());
        if (!empty)
            ids.append(QStringList{task, "task:" + task, tab, pane, target["run"].toString(), record["project"].toString()});
        fields = {purpose, space, record["root"].toString(), "Local", QSysInfo::machineHostName()};
        fixed = names.tabs.value(tab);
        const auto report = names.panes.constFind(pane);
        if (report != names.panes.cend() && report->target == target)
            reported = report->title;
        if (!fixed.isEmpty()) {
            fields.append(fixed);
            setText(5, "Tab · " + fixed);
        }
        if (!reported.isEmpty()) {
            fields.append(reported);
            if (fixed.isEmpty())
                setText(5, "App · " + reported);
        }
        const int index = recent.indexOf(task);
        recency = index < 0 ? recent.size() : index;
    }

    void filter(const QString &query)
    {
        score = 5;
        if (query.isEmpty() || ids.contains(query, Qt::CaseInsensitive))
            score = 0;
        else if (!fields[0].compare(query, Qt::CaseInsensitive) || !fixed.compare(query, Qt::CaseInsensitive))
            score = 1;
        else if (!fields[1].compare(query, Qt::CaseInsensitive) || !fields[2].compare(query, Qt::CaseInsensitive) ||
                 !reported.compare(query, Qt::CaseInsensitive))
            score = 2;
        else {
            for (const auto *list : {&fields, &ids}) {
                for (const auto &field : *list) {
                    const auto at = field.indexOf(query, 0, Qt::CaseInsensitive);
                    if (at >= 0)
                        score = qMin(score, at == 0 ? 3 : 4);
                }
            }
        }
        setHidden(score == 5);
    }

    bool operator<(const QTreeWidgetItem &item) const override
    {
        const auto &other = static_cast<const Destination &>(item);
        return std::tie(score, recency, ordinal) < std::tie(other.score, other.recency, other.ordinal);
    }

    const QJsonObject record;
    QString fixed, reported;

private:
    QStringList ids, fields;
    int ordinal, recency, score = 0;
};

class Search final : public QDialog {
public:
    Search(QWidget *parent, const QString &keeper, const QString &filter, const QStringList &recent, WindowNames names,
           PreviewMap map,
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
        query->setAccessibleName("Search local tasks and spaces");
        query->setPlaceholderText("Purpose, tab name, reported title, space, project path or ID");
        query->setText(filter);
        query->selectAll();
        box->addWidget(query);
        rows->setObjectName("searchResults");
        rows->setAccessibleName("Task destinations");
        rows->setHeaderLabels({"Purpose", "Space", "Tab", "Pane", "State", "Window name"});
        rows->setColumnHidden(5, names.tabs.isEmpty() && names.panes.isEmpty());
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
        auto *guide = new QLabel("Down to browse · Enter to jump · No launch or input request");
        guide->setWordWrap(true);
        actions->addWidget(guide, 1);
        copy->setObjectName("searchCopy");
        copy->setAutoDefault(false);
        copy->setEnabled(false);
        auto *menu = new QMenu(copy);
        copy->setMenu(menu);
        auto address = [this, menu](const QString &text, auto value) {
            auto *action = menu->addAction(text);
            connect(action, &QAction::triggered, this, [this, value] {
                const auto text = value(current);
                if (copy->isEnabled() && !text.isEmpty())
                    QApplication::clipboard()->setText(text);
            });
            return action;
        };
        taskAddress = address("Task address", [](const Ticket &t) { return "task:" + t.task; });
        paneId = address("Pane ID", [](const Ticket &t) { return t.pane(); });
        exactTarget = address("Exact target (JSON)", [](const Ticket &t) {
            return QString::fromUtf8(QJsonDocument(t.target).toJson(QJsonDocument::Compact));
        });
        tabId = address("Tab ID", [](const Ticket &t) { return t.tab; });
        address("Space ID", [](const Ticket &t) { return t.space; });
        actions->addWidget(copy);
        auto *cancel = new QPushButton("Cancel");
        cancel->setAutoDefault(false);
        actions->addWidget(cancel);
        go->setObjectName("searchJump");
        go->setAutoDefault(false);
        go->setEnabled(false);
        actions->addWidget(go);
        box->addLayout(actions);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        query->installEventFilter(this);
        rows->installEventFilter(this);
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
        fetch(this, {"search"}, [this, keeper, recent, names = std::move(names)](const QJsonObject &data) {
            const auto layout = data["layout"].toObject();
            if (layout["instance"].toObject()["keeper"].toString() != keeper || !data["results"].isArray()) {
                preview->setPlainText("Local desk unavailable or replaced. No task was opened.");
                return;
            }
            for (const auto &v : layout["tabs"].toArray()) {
                const auto tab = v.toObject();
                tabs.insert(tab["id"].toString(), tab);
            }
            for (const auto &v : data["results"].toArray())
                new Destination(rows, v.toObject(), recent, names);
            for (const auto &v : data["emptySpaces"].toArray())
                new Destination(rows, v.toObject(), recent, names);
            loaded = true;
            filterRows();
        });
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == query && event->type() == QEvent::InputMethod)
            composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        if (object == query && event->type() == QEvent::FocusOut)
            composing = false;
        if (event->type() != QEvent::KeyPress)
            return false;
        const auto *key = static_cast<QKeyEvent *>(event);
        if (composing)
            return false;
        if (object == rows && key->matches(QKeySequence::Copy)) {
            if (!key->isAutoRepeat() && copy->isEnabled() && taskAddress->isEnabled())
                taskAddress->trigger();
            return true;
        }
        if (key->modifiers() & ~Qt::KeypadModifier)
            return false;
        if (key->key() == Qt::Key_Return || key->key() == Qt::Key_Enter) {
            if (!key->isAutoRepeat() && go->isEnabled())
                go->click();
            return true;
        }
        if (object == query && key->key() == Qt::Key_Down && rows->currentItem()) {
            rows->setFocus();
            return true;
        }
        if (object == rows && key->key() == Qt::Key_Up && rows->currentItem() == rows->topLevelItem(0)) {
            query->setFocus();
            return true;
        }
        return false;
    }

    void filterRows()
    {
        if (!loaded)
            return;
        const auto text = query->text().trimmed();
        const QSignalBlocker blocker(rows);
        for (int i = 0; i < rows->topLevelItemCount(); ++i)
            static_cast<Destination *>(rows->topLevelItem(i))->filter(text);
        rows->sortItems(0, Qt::AscendingOrder);
        auto *first = rows->topLevelItem(0);
        rows->setCurrentItem(first && !first->isHidden() ? first : nullptr);
        describe();
    }

    void describe()
    {
        go->setEnabled(false);
        copy->setEnabled(false);
        auto *item = rows->currentItem();
        if (!item || item->isHidden()) {
            preview->setPlainText("No matching local tasks or spaces.");
            diagram->clear();
            return;
        }
        const auto *entry = static_cast<Destination *>(item);
        const auto &r = entry->record;
        current = {r["space"].toString(), r["tab"].toString(), r["task"].toString(), r["target"].toObject(), {}};
        taskAddress->setEnabled(!current.task.isEmpty());
        paneId->setEnabled(!current.pane().isEmpty());
        exactTarget->setEnabled(!current.pane().isEmpty());
        tabId->setEnabled(!current.tab.isEmpty());
        copy->setEnabled(!current.space.isEmpty());
        if (current.tab.isEmpty()) {
            diagram->clear();
            preview->setPlainText("Local · " + QSysInfo::machineHostName() + " / " + item->text(1) +
                                  "\nSpace: " + current.space + "\nEmpty space · No open or parked tabs.");
            go->setEnabled(!current.space.isEmpty());
            return;
        }
        const auto tab = tabs.value(current.tab);
        current.revision = tab["revision"].toString();
        const auto icon = map(tab, current.pane());
        diagram->setPixmap(icon.pixmap(144, 88));
        QString text = "Local · " + QSysInfo::machineHostName() + " / " + item->text(1) + " / " + item->text(0)
            + "\nTab: " + current.tab + "\nPane: " + current.pane() + "\ntask:" + current.task;
        if (!entry->fixed.isEmpty())
            text += "\nTab name in this window: " + entry->fixed;
        if (!entry->reported.isEmpty())
            text += "\nLast reported by this pane when Search opened: " + entry->reported;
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
    QPushButton *copy = new QPushButton("Copy address");
    QAction *taskAddress, *paneId, *exactTarget, *tabId;
    bool composing = false;
    QHash<QString, QJsonObject> tabs;
    Ticket current;
    PreviewMap map;
    bool loaded = false;
};
} // namespace

void searchTasks(QWidget *parent, const QString &keeper, const QString &filter, const QStringList &recent,
                 WindowNames names, PreviewMap map, std::function<void(Ticket, QString)> jump)
{
    new Search(parent, keeper, filter, recent, std::move(names), std::move(map), std::move(jump));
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
