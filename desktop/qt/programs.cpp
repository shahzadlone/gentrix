#include "programs.h"
#include "fetch.h"
#include "filtered_tree.h"
#include "local_field.h"
#include "palette.h"
#include "visible_choice.h"
#include "visible_message.h"

#include <QClipboard>
#include <QDateTime>
#include <QHeaderView>
#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QShortcut>
#include <QSignalBlocker>
#include <QVBoxLayout>

namespace {
bool safeText(const QString &value)
{
    static const QRegularExpression controls("[\\p{Cc}\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]");
    return !value.isEmpty() && value.isValidUtf16() && !value.contains(controls);
}

QString availability(const QJsonObject &program)
{
    const auto state = program["status"].toString(), command = program["command"].toString();
    const auto path = program["path"];
    if (!safeText(command) || !safeText(program["name"].toString()) || program["alternatives"].toInt(-1) < 0)
        return {};
    if (state == "executable") {
        const auto file = path.toString();
        if (!file.startsWith('/') || !safeText(file) || (command.startsWith('/') ? file != command : !file.endsWith('/' + command)))
            return {};
        return "Executable";
    }
    if (!path.isNull()) return {};
    if (state == "notExecutable") return "Not executable";
    if (state == "missing") return "Missing";
    if (state == "unavailable") return "Unavailable";
    return {};
}

void integration(QTreeWidgetItem *item, const QString &label)
{
    item->setText(2, label);
    item->setData(0, Qt::AccessibleTextRole, item->text(0) + " · Terminal: " + item->text(1) + " · Integration: " + label);
}

class Programs final : public QDialog {
public:
    Programs(QWidget *parent, const QJsonObject &owner) : QDialog(parent), instance(owner)
    {
        setObjectName("availablePrograms");
        setWindowTitle("Available programs");
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        resize(qBound(320, parent->width() - 32, 780), qBound(380, parent->height() - 32, 590));
        auto *box = new QVBoxLayout(this);
        auto *guide = new QLabel("Terminal · Checks local files without running them. Your shell and keeper may use a different PATH.\n"
                                 "Reports status · Only observed from a running task in Activity → Program reports.\n"
                                 "Native session · Requires a separate adapter check. Sign-in, billing and consent are unknown.");
        guide->setWordWrap(true);
        box->addWidget(guide);

        command->setObjectName("programCommand");
        command->setAccessibleName("Exact command name or absolute executable path");
        command->setPlaceholderText("Command name or absolute path · no arguments");
        command->setClearButtonEnabled(true);
        check->setObjectName("programCheck");
        check->setToolTip("Check one literal name or path, including spaces. Nothing is run.");
        auto *refresh = new QPushButton("Refresh");
        refresh->setObjectName("programRefresh");
        refresh->setToolTip("F5 · Check all built-in names again, not the adapter");
        auto *query = new QHBoxLayout;
        query->addWidget(command, 1);
        query->addWidget(check);
        query->addWidget(refresh);
        box->addLayout(query);

        rows->setObjectName("programList");
        rows->setAccessibleName("Local programs and integration");
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setSelectionMode(QAbstractItemView::SingleSelection);
        rows->setHeaderLabels({"Program", "Terminal", "Integration"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
        box->addWidget(rows, 3);
        status->setObjectName("programStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        detail->setObjectName("programDetail");
        detail->setAccessibleName("Selected program, source and adapter evidence");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setPlaceholderText("Select a program to see its path and alternatives. A name does not verify its identity.");
        box->addWidget(detail, 2);

        copy->setObjectName("programCopy");
        copy->setToolTip("Copy the exact client path, not a shell command or adapter path");
        adapter->setObjectName("programAdapter");
        adapter->setToolTip("Check the original node’s Gents installation without running Gents or reading sessions");
        auto *close = new QPushButton("Close");
        auto *actions = new QHBoxLayout;
        actions->addWidget(copy);
        actions->addWidget(adapter);
        actions->addStretch();
        box->addLayout(actions);
        if (width() < 440) box->addWidget(close, 0, Qt::AlignRight);
        else actions->addWidget(close);
        for (auto *button : {check, refresh, copy, adapter, close}) {
            button->setAutoDefault(false);
            button->installEventFilter(this);
        }
        command->installEventFilter(this);
        rows->installEventFilter(this);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QTreeWidget::currentItemChanged, this, &Programs::select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Programs::select);
        connect(command, &QLineEdit::textChanged, this, [this] {
            activation.cancel();
            if (custom) {
                reset();
                status->setText("Command changed. Check again or refresh all programs.");
            } else rows->clearSelection();
        });
        activation.bind(check, [this] { load(true); });
        activation.bind(refresh, [this] { load(false); });
        choice.bind(copy, status, [this] {
            const auto path = selected()["path"].toString();
            if (path.isEmpty()) return;
            QApplication::clipboard()->setText(path);
            report("Path copied · Client path only, not a shell command.");
        });
        choice.bind(adapter, status, [this] { checkAdapter(); });
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        open();
        command->setFocus();
        load(false);
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == rows) {
            if (event->type() == QEvent::KeyPress && static_cast<QKeyEvent *>(event)->matches(QKeySequence::Copy)) {
                if (!static_cast<QKeyEvent *>(event)->isAutoRepeat()) copy->click();
                return true;
            }
            return false;
        }
        return activation.filter(object, event, qobject_cast<QPushButton *>(object));
    }

    void report(const QString &message)
    {
        status->setText(message);
        announce(status, message);
    }

    void reset()
    {
        activation.cancel();
        delete request;
        request = nullptr;
        const QSignalBlocker block(rows);
        rows->clear();
        detail->clear();
        copy->setEnabled(false);
        adapter->setEnabled(false);
    }

    void load(bool single)
    {
        reset();
        custom = single;
        QStringList args{"programs"};
        QByteArray input;
        const auto name = single ? command->text() : QString{};
        if (single) {
            if (!safeText(name) || name == "." || name == ".." || (name.contains('/') && !name.startsWith('/')) ||
                name.toUtf8().size() > 4095) {
                report("Enter one command name or absolute path, up to 4095 UTF-8 bytes, without control or direction marks.");
                return;
            }
            args << "--stdin";
            input = QJsonDocument(QJsonObject{{"command", name}}).toJson(QJsonDocument::Compact);
        }
        status->setText("Checking local files without running programs…");
        request = new QObject(this);
        fetch(request, args, [this, name](const QJsonObject &data) {
            request->deleteLater();
            request = nullptr;
            const auto programs = data["programs"].toArray();
            const auto skipped = data["skipped"].toInt(-1);
            if (data["source"] != "client" || !data["pathAvailable"].isBool() || skipped < 0 || programs.isEmpty() ||
                (custom && programs.size() != 1))
                return report("Could not check local programs. Check the desktop client and try again.");
            const QSignalBlocker block(rows);
            for (const auto &value : programs) {
                const auto program = value.toObject();
                const auto state = availability(program);
                if (state.isEmpty() || (custom && (program["command"] != name || program["name"] != name))) {
                    rows->clear();
                    return report("Could not verify the program results. Check again.");
                }
                auto *item = new QTreeWidgetItem(rows, {visibleMessage(program["name"].toString()), state});
                item->setData(0, Qt::UserRole, program);
                integration(item, gents(program) ? "Adapter not checked" : "Terminal only");
            }
            summary = name.startsWith('/') ? "Client PATH not used · Exact path" :
                data["pathAvailable"].toBool() ? "Client PATH · Skipped entries: " + QString::number(skipped) : "Client PATH unavailable";
            rows->publishOrder();
            rows->setCurrentItem(custom ? rows->topLevelItem(0) : nullptr);
            select();
            announce(status, summary + " · " + (custom ? rows->currentItem()->text(1) : QString::number(programs.size()) + " programs checked"));
        }, input);
    }

    QJsonObject selected() const
    {
        const auto *item = rows->currentItem();
        return item && item->isSelected() ? item->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
    }

    bool gents(const QJsonObject &program) const
    {
        return !custom && program["command"] == "gents" && program["name"] == "Gents";
    }

    void select()
    {
        activation.cancel();
        // An adapter check belongs to this selection, even on a round trip back to Gents.
        delete request;
        request = nullptr;
        status->setText(summary);
        const auto program = selected();
        const auto path = program["path"].toString(), name = program["command"].toString();
        copy->setEnabled(!path.isEmpty());
        const bool pinned = !instance["boot"].toString().isEmpty() && !instance["keeper"].toString().isEmpty();
        adapter->setEnabled(gents(program) && pinned);
        if (program.isEmpty()) return detail->clear();
        auto text = "Command: " + visibleMessage(name) + " · Terminal: " + rows->currentItem()->text(1) +
            "\nSource: " + (name.startsWith('/') ? QString("Exact client path") : QString("Client PATH · absolute folders only")) +
            " · Alternatives: " + QString::number(program["alternatives"].toInt()) +
            "\nPath: " + (path.isEmpty() ? QString("No executable path to copy") : visibleMessage(path));
        if (gents(program)) {
            const auto evidence = rows->currentItem()->data(0, Qt::UserRole + 1).toString();
            text += "\nNative session: ";
            if (!evidence.isEmpty()) text += evidence;
            else if (pinned) text += "not checked · Check the node’s Gents adapter separately.";
            else text += "not checked · Reconnect to the original node.";
        } else text += "\nNative session: no adapter inferred from a command or path.";
        detail->setPlainText(text);
    }

    void checkAdapter()
    {
        auto *item = rows->currentItem();
        item->setData(0, Qt::UserRole + 1, QVariant{});
        integration(item, "Adapter not checked");
        select();
        adapter->setEnabled(false);
        status->setText("Checking the original node’s Gents adapter without running Gents…");
        request = new QObject(this);
        fetch(request, {"gents", "adapter", "--instance", instance["boot"].toString(), instance["keeper"].toString()},
              [this, item](const QJsonObject &data) {
            request->deleteLater();
            request = nullptr;
            const auto sample = data["adapter"].toObject();
            const auto observed = sample["observedUnixMs"].toString().toLongLong();
            const auto access = sample["executeAccess"];
            QStringList methods;
            for (const auto &value : data["negotiated"].toArray()) methods << value.toString();
            if (data["instance"] != instance || !methods.contains("gents.adapter") || observed <= 0 ||
                sample["build"].toString().isEmpty() || sample["installation"].toString().isEmpty() ||
                !sample["queueEditsEnabled"].isBool() || (!access.isBool() && !access.isNull())) {
                const auto repair = gentsRepair(data["refused"].toString());
                integration(item, "Adapter unavailable");
                item->setData(0, Qt::UserRole + 1, "adapter unavailable · " + repair);
                select();
                return report("Adapter unavailable · " + repair);
            }
            const auto when = QDateTime::fromMSecsSinceEpoch(observed).toUTC().toString(Qt::ISODateWithMs);
            const auto permission = access.isNull() ? "unknown" : access.toBool() ? "allowed" : "denied";
            const auto support = [&methods](const QString &method) {
                return methods.contains(method) ? "supported" : "not negotiated";
            };
            integration(item, "Adapter verified");
            item->setData(0, Qt::UserRole + 1, visibleMessage("adapter verified on the original node · " + when +
                "\n" + sample["build"].toString() + " · Execution access: " + permission +
                "\nNode executable: " + sample["executable"].toString("Path unavailable") +
                "\nHistory: " + support("gents.requests") + " · Manual continuation: " + support("gents.continuation") +
                "\nQueue edits: " + (sample["queueEditsEnabled"].toBool() ? "separate review required" : "off by policy") +
                "\nUnsupported: automatic resume, approval and chat. A manual continuation is not a resume grant."
                "\nNegotiated operations · Not grants or proof of runtime availability\n" + methods.join(" · ")));
            select();
            report("Adapter checked · Runtime and sign-in not checked. No sessions read.");
        });
    }

    const QJsonObject instance;
    QObject *request = nullptr;
    bool custom = false;
    QString summary;
    LocalField *command = new LocalField;
    QPushButton *check = new QPushButton("Check");
    FilteredTree *rows = new FilteredTree;
    QLabel *status = new QLabel;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QPushButton *copy = new QPushButton("Copy path");
    QPushButton *adapter = new QPushButton("Check Gents adapter");
    FormActivation activation{this, check};
    VisibleChoice choice{rows, activation};
};
} // namespace

void showPrograms(QWidget *parent, const QJsonObject &instance)
{
    new Programs(parent, instance);
}
