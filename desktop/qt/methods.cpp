#include "palette.h"
#include "filtered_tree.h"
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
#include "local_field.h"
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
QString mapSummary(const QJsonObject &data, int &current)
{
    QString text;
    const auto tabs = data["tabs"].toArray();
    for (const auto &space : data["spaces"].toArray()) {
        if (space == data["selectedSpace"]) current = text.size();
        text += "Space " + space.toString() + (space == data["selectedSpace"] ? " · selected\n" : "\n");
        bool empty = true;
        for (const auto &v : tabs) {
            const auto tab = v.toObject();
            if (tab["space"] != space) continue;
            empty = false;
            const bool selected = tab["id"] == data["selectedTab"];
            if (selected) current = text.size();
            text += "  Tab " + tab["id"].toString() + " · rev " + tab["revision"].toString();
            if (selected) text += " · selected";
            const auto page = tab["view"].toObject();
            if (tab["parked"].toBool()) text += " · parked";
            else if (page.isEmpty()) text += " · no current view";
            if (page["zoomed"].toBool()) text += " · zoomed";
            if (page["compact"].toBool()) text += " · compact";
            if (page["paneMovesLocked"].toBool()) text += " · Pane moves locked in this window";
            text += '\n';
            const auto edit = page["lastDividerEdit"].toObject();
            if (!edit.isEmpty()) {
                text += "    Last divider edit here · " + edit["action"].toString() + " · tab rev " + edit["tabRevision"].toString() + '\n';
                for (const auto &value : edit["changes"].toArray()) {
                    const auto change = value.toObject();
                    const auto before = change["before"].toArray(), after = change["after"].toArray();
                    text += QString("      Divider %1 · %2 · %3 / %4 → %5 / %6 px\n")
                        .arg(change["fork"].toString(), change["axis"] == "columns" ? "Left / Right" : "Top / Bottom")
                        .arg(before.at(0).toInt()).arg(before.at(1).toInt()).arg(after.at(0).toInt()).arg(after.at(1).toInt());
                }
                if (edit["changes"].toArray().isEmpty()) text += "      No visible pixels changed\n";
                const auto fits = edit["fitCandidates"].toArray();
                if (fits.isEmpty()) text += "      No automatic fits\n";
                else {
                    text += "      Automatic fit candidates · not resize receipts\n";
                    for (const auto &id : fits) text += "        Pane " + id.toString() + '\n';
                }
            }
            for (const auto &member : tab["panes"].toArray()) {
                const auto pane = member.toObject(), view = pane["view"].toObject();
                const auto id = pane["target"].toObject()["pane"].toString();
                const bool here = selected && id == page["selectedPane"].toString();
                if (here) current = text.size();
                text += "    Pane " + id + (here ? " · current pane\n" : "\n");
                if (pane.contains("anchor")) {
                    const int incoming = pane["incomingPanes"].toInt();
                    text += QString("      Divider %1 · %2 panes · %3 on incoming side\n")
                                .arg(pane["fork"].toString()).arg(incoming + pane["anchorPanes"].toInt()).arg(incoming);
                    text += "      " + pane["side"].toString() + " of " + pane["anchor"].toString();
                    if (pane["fixedDivider"].toBool()) text += " · Fixed share in this window";
                    const auto weights = pane["weights"].toObject();
                    if (!weights.isEmpty()) {
                        const auto incoming = weights["incoming"].toInt();
                        const int share = qRound(100.0 * incoming / (weights["anchor"].toInt() + incoming));
                        text += QString(" · %1% on this side when docked").arg(share);
                    }
                    text += '\n';
                    const auto visible = pane["visibleDivider"].toObject();
                    if (!visible.isEmpty()) {
                        const auto span = [&visible](const QString &side) {
                            const auto branch = visible[side].toObject();
                            return QString("%1 %2 px (min %3)").arg(side).arg(branch["pixels"].toInt()).arg(branch["minimum"].toInt());
                        };
                        const bool columns = visible.contains("left");
                        text += "      Now · " + span(columns ? "left" : "top") + " · " + span(columns ? "right" : "bottom") + '\n';
                    }
                }
                text += "      task:" + pane["task"].toString() + '\n';
                if (!view.isEmpty()) {
                    QStringList state{view["floating"].toBool() ? "Floating" : "Tiled"};
                    if (view["minimized"].toBool()) state << "minimized";
                    if (view["visible"].toBool()) {
                        const auto box = view["rect"].toObject();
                        state << QString("%1 × %2 at %3, %4").arg(box["width"].toInt()).arg(box["height"].toInt())
                                                              .arg(box["x"].toInt()).arg(box["y"].toInt());
                    } else state << "hidden";
                    const auto controls = view["controls"].toObject();
                    if (controls.isEmpty()) state << "controls unknown";
                    else {
                        state << (controls["writerHere"].toBool() ? "writer here" : "no local writer");
                        if (controls["sizeChannelHere"].toBool()) state << "size here: " + controls["sizeActivity"].toString();
                        if (controls["dividerFit"] != "off") state << "divider fitting " + controls["dividerFit"].toString();
                        if (controls["review"].toBool()) state << "Review";
                        if (controls["keyboardFocus"].toBool()) state << "keyboard focus";
                    }
                    text += "      " + state.join(" · ") + '\n';
                    if (!controls.isEmpty()) {
                        const auto grid = [](const QJsonObject &size) {
                            return QString("%1 × %2").arg(size["cols"].toInt()).arg(size["rows"].toInt());
                        };
                        const auto shown = controls["displayedGrid"].toObject(), received = controls["receivedGrid"].toObject();
                        text += "      Displayed grid " + grid(shown);
                        if (shown != received) text += " · Last received " + grid(received);
                        text += '\n';
                    }
                }
                for (const auto &reader : pane["viewers"].toArray())
                    text += "      Read-only viewer " + reader.toString() + " in this app\n";
            }
        }
        if (empty) text += "  Empty\n";
        text += '\n';
    }
    return text;
}

class WindowMap final : public QDialog {
public:
    WindowMap(QWidget *parent, const OperationWindow &desk, const QJsonObject &data) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("operationWindowMap");
        setWindowTitle("Inspect this window · Local");
        resize(720, 530);
        auto *box = new QVBoxLayout(this);
        const auto id = desk.id;
        const auto rev = data["layoutRevision"].toString();
        auto *title = new QLabel("Window " + id + " · Layout " + rev + (data["readOnly"].toBool() ? " · Read-only" : ""));
        title->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        title->setWordWrap(true);
        box->addWidget(title);
        auto *note = new QLabel("Local snapshot · Visible rectangles are relative to this window in logical pixels. "
                                "Selection is not keyboard focus. A writer in this window does not grant anyone else input.");
        note->setWordWrap(true);
        box->addWidget(note);
        int current = 0;
        auto *summary = new QPlainTextEdit(mapSummary(data, current));
        summary->setReadOnly(true);
        summary->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        summary->setTabChangesFocus(true);
        summary->setObjectName("windowTree");
        summary->setAccessibleName("Spaces, tabs, panes and controls in this window at inspection");
        box->addWidget(summary, 1);
        status->setText("JSON includes all listed IDs, exact run targets, placement and local controls. No terminal text, paths or grants.");
        status->setWordWrap(true);
        status->setObjectName("windowReceipt");
        box->addWidget(status);
        auto *buttons = new QHBoxLayout;
        box->addLayout(buttons);
        auto *locate = new QPushButton("Current place");
        locate->setObjectName("windowCurrent");
        locate->setToolTip("Return to the current pane or empty space in this snapshot without switching tabs");
        auto *copyId = new QPushButton("Copy window ID");
        copyId->setObjectName("copyWindowId");
        auto *copyMap = new QPushButton("Copy window JSON");
        copyMap->setObjectName("copyWindowMap");
        auto *close = new QPushButton("Close");
        for (auto *button : {locate, copyId, copyMap, close}) {
            button->setAutoDefault(false);
            buttons->addWidget(button);
        }
        buttons->insertStretch(3, 1);
        const auto returnToPlace = [summary, current] {
            auto cursor = summary->textCursor();
            cursor.setPosition(current);
            summary->setTextCursor(cursor);
            summary->setFocus();
            summary->centerCursor();
        };
        activation.bind(locate, returnToPlace);
        activation.bind(copyId, [this, id] {
            delete std::exchange(check, nullptr);
            QApplication::clipboard()->setText(id);
            report("Window ID copied. This ID expires when the window closes.");
        });
        connect(QApplication::clipboard(), &QClipboard::dataChanged, this, &WindowMap::cancelCopy);
        activation.bind(copyMap, [this, desk, data, rev, copyMap] {
            if (check) return;
            check = new QObject(this);
            const auto owner = data["instance"].toObject();
            const auto space = data["selectedSpace"].toString();
            status->setText("Checking the original window and keeper…");
            // Workspace defers refresh while a modal is open. A matching
            // cached window alone cannot rule out another client's edit.
            fetch(check, {"spaces", "--explain", space, "--layout", rev, "--instance",
                          owner["boot"].toString(), owner["keeper"].toString()},
                  [this, desk, data, rev, space, owner, copyMap](const QJsonObject &live) {
                if (QApplication::activeModalWidget() != this || !isVisible()) return cancelCopy();
                std::exchange(check, nullptr)->deleteLater();
                if (live["instance"] != owner || live["space"] != space || live["revision"] != rev || desk.sample(rev) != data) {
                    copyMap->setEnabled(false);
                    return report("Window changed or unavailable. Nothing copied. Close and refresh Show operation before inspecting again.");
                }
                QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(data).toJson(QJsonDocument::Compact)));
                report("Window snapshot copied. Not a request or a grant.");
            });
        });
        // A duplicate press cannot become a new copy when the first
        // lookup completes between press and release.
        connect(copyMap, &QPushButton::pressed, this, [this] { if (check) activation.cancel(); });
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        open();
        returnToPlace();
    }
private:
    void report(const QString &text)
    {
        status->setText(text);
        if (isActiveWindow() && QApplication::activeModalWidget() == this) announce(status, text);
    }

    void cancelCopy()
    {
        if (!check) return;
        delete std::exchange(check, nullptr);
        report("Window copy canceled. Nothing copied.");
    }

    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate || event->type() == QEvent::Hide)
            cancelCopy();
        return QDialog::event(event);
    }
    QLabel *status = new QLabel;
    QObject *check = nullptr;
    ButtonActivation activation{this};
};

class Methods final : public QDialog {
public:
    Methods(QWidget *parent, const QJsonObject &instance, const Ticket &ticket, const QJsonObject &keys, OperationWindow source)
        : QDialog(parent), instance(instance), ticket(ticket), desk(std::move(source))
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
        auto *header = new QHBoxLayout;
        header->addWidget(authority, 1);
        inspect->setObjectName("methodWindow");
        inspect->setAutoDefault(false);
        inspect->setAccessibleName("Inspect this window’s layout and local controls");
        inspect->setToolTip("Review this window’s spaces, split tree, visible geometry and local controls. No attachment or new writer.");
        header->addWidget(inspect);
        layout->addLayout(header);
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
        activation.bind(inspect, [this] {
            const auto data = desk.sample(context["scope"].toObject()["layoutRevision"].toString());
            if (data.isEmpty()) {
                inspect->setEnabled(false);
                status->setText("Window scope changed or unavailable. Refresh before inspecting it again.");
                announce(status, status->text());
                return;
            }
            new WindowMap(this, desk, data);
        });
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
        inspect->setEnabled(false);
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
            if (scope["ownerUnavailable"].toBool())
                authority->setText(authority->text() + "\nTerminal owner unavailable · No exit inferred. Live terminal reads may fail.");
            context = {{"version", info["version"]}, {"instance", instance}, {"window", desk.id}, {"scope", data["scope"]}};
            inspect->setEnabled(scope["layoutRevision"].isString());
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
        rows->publishOrder();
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
            const bool saved = name == "layout.folder" || name == "gents.link";
            const auto tab = pin["tab"].toObject();
            const auto preview = proposal["preview"].toObject();
            const bool original = !ticket.tab.isEmpty() && tab["id"] == ticket.tab && tab["instance"] == instance &&
                (!proposal.contains("preview") || (preview["revision"] == ticket.revision && !preview["kind"].toString().isEmpty()));
            const bool focused = !ticket.task.isEmpty() && task["id"] == ticket.task && task["target"] == ticket.target;
            const bool placed = !ticket.space.isEmpty() && space["id"] == ticket.space && space["instance"] == instance &&
                                space["layoutRevision"] == scope["layoutRevision"];
            if (!method["blocked"].toBool() && proposal["version"] == 1 && proposal["capability"] == name &&
                pin.size() == 1 && (saved ? exactReference(proposal, name, instance, ticket.task, ticket.target)
                                          : local || focused || placed || original)) {
                read = proposal;
                request->setEnabled(true);
                const auto destination = saved ? "Saved reference · No live check" : local ? "Whole host" : focused ? "Exact task" :
                    original ? "Original tab · Does not follow a pane move" : "Space at this revision";
                scopeHint = preview.isEmpty() ? QString("JSON request · gentrix observe · ") + destination :
                    "Preview only · gentrix observe · Original tab at revision " + ticket.revision;
                status->setText(scopeHint);
            }
        }
        text += "\nObserved context · Not a window or input grant\nWindow " + desk.id + "\nBoot " + instance["boot"].toString();
        if (!ticket.space.isEmpty())
            text += "\nSpace " + ticket.space + " · Layout revision " + scope["layoutRevision"].toString();
        if (!ticket.space.isEmpty() && ticket.task.isEmpty()) {
            text += "\nNo open tabs in this space.";
            if (!example.isEmpty() && !read["scope"].toObject().contains("space"))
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
    OperationWindow desk;
    QPushButton *inspect = new QPushButton("Window…");
    QString command, scopeHint;
    QLabel *authority = new QLabel, *status = new QLabel;
    QLineEdit *query = new LocalField;
    FilteredTree *rows = new FilteredTree;
    VisibleChoice choice{rows, activation};
    QLabel *hint = choiceHint(rows);
    QPlainTextEdit *details = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh"), *json = new QPushButton("Copy scope JSON"), *copy = new QPushButton("Copy example");
    QPushButton *request = new QPushButton("Copy request");
};
}

void showOperation(QWidget *parent, const QJsonObject &instance, const Ticket &ticket, const QJsonObject &keys,
                   OperationWindow window)
{
    new Methods(parent, instance, ticket, keys, std::move(window));
}
