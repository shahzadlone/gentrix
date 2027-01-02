#include "programs.h"
#include "fetch.h"
#include "filtered_tree.h"
#include "local_field.h"
#include "palette.h"
#include "program_presets.h"
#include "quoted_literal.h"
#include "visible_choice.h"
#include "visible_message.h"

#include <QClipboard>
#include <QDateTime>
#include <QHeaderView>
#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QScrollArea>
#include <QShortcut>
#include <QSignalBlocker>
#include <QTextDocument>
#include <QVBoxLayout>

namespace ProgramInput {
bool safeText(const QString &value)
{
    static const QRegularExpression controls("[\\p{Cc}\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]");
    return !value.isEmpty() && value.isValidUtf16() && !value.contains(controls);
}

bool programPath(const QString &path)
{
    return path.startsWith('/') && safeText(path) && path.toUtf8().size() <= 4095;
}

bool validArguments(const QJsonArray &args)
{
    if (args.size() > 256) return false;
    for (const auto &arg : args) {
        const auto text = arg.toString();
        if (!arg.isString() || (!text.isEmpty() && !safeText(text))) return false;
    }
    return true;
}

QString parseArguments(const QString &raw, QJsonArray &args)
{
    // toPlainText normalizes non-breaking spaces, changing literal arguments.
    auto text = raw;
    text.replace(QChar::ParagraphSeparator, '\n');
    // Qt accepts unknown escapes by discarding the backslash.
    for (qsizetype i = 0; i < text.size(); ++i) {
        if (text.at(i) != '\\') continue;
        if (++i == text.size() || !QStringLiteral("\"\\/bfnrtu").contains(text.at(i)))
            return "Invalid JSON escape. Use two backslashes for a literal backslash.";
    }
    const auto json = QJsonDocument::fromJson(text.toUtf8());
    args = json.array();
    if (!text.isValidUtf16() || !json.isArray() || args.size() > 256)
        return "Use a JSON array of up to 256 strings, or [] for no arguments.";
    if (!validArguments(args))
        return "Use only strings without control or direction marks. Empty strings are allowed.";
    return {};
}

QString argumentText(const QJsonArray &args)
{
    return QString::fromUtf8(QJsonDocument(args).toJson(QJsonDocument::Compact));
}

QString executableDetails(const QJsonObject &data, bool reviewed)
{
    const auto executable = data["executable"].toString();
    const bool script = data["format"] == "script";
    if (!programPath(executable) || (!script && data["format"] != "native")) return {};
    auto text = "Resolved executable: " + quotedLiteral(executable) + (script ? " · Script" : " · Native executable");
    // Removal and unverified entries describe stored evidence, not a live chain.
    if (!script || !reviewed) return data.contains("interpreters") ? QString{} : text;

    const auto chain = data["interpreters"].toArray();
    if (chain.isEmpty() || chain.size() > 4) return {};
    bool env = false;
    int number = 0;
    for (const auto &value : chain) {
        const auto step = value.toObject();
        const auto program = step["program"].toString(), resolved = step["executable"].toString();
        const auto argument = step["argument"];
        if (step.size() != 3 || !program.startsWith('/') || program.contains(' ') || !safeText(program) ||
            !programPath(resolved)) return {};
        // The 256-byte line includes #!, one optional separator and a newline.
        auto bytes = 3 + program.toUtf8().size();
        if (!argument.isNull()) {
            auto arg = argument.toString();
            bytes += 1 + arg.toUtf8().size();
            // Only internal tabs are allowed here. Quote the original single argument below.
            arg.replace('\t', ' ');
            if (!safeText(arg) || arg.startsWith(' ') || arg.endsWith(' ')) return {};
        }
        if (bytes > 256) return {};
        text += "\nInterpreter " + QString::number(++number) + ": " + quotedLiteral(program) + " → " +
                quotedLiteral(resolved) + " · Argument: " + (argument.isNull() ? "none" : quotedLiteral(argument));
        env |= program == "/usr/bin/env" || program == "/bin/env" || resolved == "/usr/bin/env" || resolved == "/bin/env";
    }
    text += "\nEach script runs as /dev/fd/N. Lookup relative to the script path may fail.";
    if (env) text += "\nOnly env itself is pinned, not the command it starts.";
    text += "\nWrappers can interpret arguments and start unreviewed programs.";
    return text;
}
} // namespace ProgramInput

namespace {
using ProgramInput::programPath;
using ProgramInput::safeText;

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

struct Destination {
    QString space, revision;
    bool hasTab = false;
    StartProgram start;
    AgentChoices *agents = nullptr;
    ProgramSplit split;

    bool isSplit() const { return !split.placement.isEmpty(); }

    QString splitDetails() const
    {
        const auto &placement = split.placement;
        auto text = split.floating ? QStringLiteral("Float here · Dock seat: ") : QString{};
        text += "Split " + visibleMessage(placement["side"].toString()) + " · New pane " +
                QString::number(split.percent) + "% · Tab " + quotedLiteral(placement["tab"]) +
                " · Anchor " + quotedLiteral(placement["anchor"].toObject()["pane"]);
        if (!split.project.isEmpty()) text += "\nProject " + quotedLiteral(split.project) + " · Uses the project root";
        return text;
    }
};

class ProgramTab final : public QDialog {
public:
    ProgramTab(QDialog *picker, const QJsonObject &instance, const Destination &destination, const QString &path,
               const QJsonArray &args, const QString &expectedVersion)
        : QDialog(picker), instance(instance), destination(destination), path(path), expectedVersion(expectedVersion)
    {
        setObjectName("programTab");
        setWindowTitle(destination.isSplit() ? "Run program · New split" : "Run program · New tab");
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        resize(qBound(340, picker->width(), 740), qBound(400, picker->height() + 60, 650));
        auto *outer = new QVBoxLayout(this);
        auto *scroll = new QScrollArea;
        scroll->setFrameShape(QFrame::NoFrame);
        scroll->setWidgetResizable(true);
        auto *form = new QWidget;
        scroll->setWidget(form);
        outer->addWidget(scroll, 1);
        auto *box = new QVBoxLayout(form);
        const auto label = [box](const QString &text) {
            auto *line = new QLabel(text);
            line->setTextFormat(Qt::PlainText);
            line->setWordWrap(true);
            box->addWidget(line);
        };
        if (destination.isSplit())
            label(destination.splitDetails() + "\nOpen split starts the program immediately in a new Host terminal. "
                  "The anchor stays open. No fallback shell.");
        label(QString(destination.isSplit() ? "Host · New terminal pane" : "Host · New terminal tab") +
              " · Uses the keeper’s environment, not a shell profile. "
              "Terminal only, not a native session. Account, model, cost and privileges are unknown.");
        if (!expectedVersion.isEmpty())
            label("Independent draft · Changes here won’t update the saved program. The program and any interpreters must still match.");
        auto *program = new QLineEdit(quotedLiteral(path));
        program->setReadOnly(true);
        program->setAccessibleName("Selected program · Quoted path");
        program->setCursorPosition(0);
        box->addWidget(program);
        if (destination.split.project.isEmpty()) {
            label("Working folder · Absolute path");
            folder = new LocalField;
            folder->setObjectName("programFolder");
            folder->setAccessibleName("Absolute working folder");
            folder->setText(QDir::homePath());
            box->addWidget(folder);
            folder->installEventFilter(this);
            connect(folder, &QLineEdit::textChanged, this, &ProgramTab::invalidate);
        }
        label("Literal arguments · JSON array of up to 256 strings, e.g. [\"two words\", \"\"]. "
              "Gentrix does not expand arguments. Programs can interpret them. "
              "Avoid secrets: other processes or terminal output may expose them.");
        arguments->setObjectName("programArguments");
        arguments->setAccessibleName("Literal arguments as a JSON string array");
        arguments->setPlainText(ProgramInput::argumentText(args));
        arguments->setTabChangesFocus(true);
        arguments->setMinimumHeight(3 * arguments->fontMetrics().lineSpacing() + 16);
        box->addWidget(arguments, 1);
        details->setObjectName("programDetails");
        details->setAccessibleName("Reviewed Host program, arguments, folder and destination");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setMinimumHeight(7 * details->fontMetrics().lineSpacing() + 24);
        box->addWidget(details, 2);
        status->setObjectName("programTabStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        outer->addWidget(status);
        auto *background = destination.hasTab && !destination.isSplit() ? new BackgroundTab(activation) : nullptr;
        if (background) outer->addWidget(background);
        auto *buttons = new QHBoxLayout;
        auto *cancel = new QPushButton("Cancel");
        cancel->setObjectName("programCancel");
        review->setObjectName("programReview");
        create->setObjectName("programOpen");
        if (destination.isSplit()) create->setText("Open split");
        buttons->addWidget(review);
        buttons->addStretch();
        buttons->addWidget(cancel);
        buttons->addWidget(create);
        outer->addLayout(buttons);
        for (auto *button : {review, cancel, create}) {
            button->setAutoDefault(false);
            button->installEventFilter(this);
        }
        picker->installEventFilter(this);
        arguments->installEventFilter(this);
        connect(arguments, &QPlainTextEdit::textChanged, this, &ProgramTab::invalidate);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(review, [this, scroll] {
            inspect();
            scroll->ensureWidgetVisible(details);
        });
        activation.bind(create, [this, picker, background] {
            if (body.isEmpty() || !picker->isVisible() || !unchanged()) return invalidate();
            const auto delivery = background ? background->delivery() : TabDelivery::Enter;
            auto start = this->destination.start;
            auto input = std::move(body);
            auto id = std::move(operation), token = std::move(proof);
            if (acceptLayer(this, picker) && acceptLayer(picker))
                start(std::move(id), std::move(token), std::move(input), delivery);
        });
        invalidate();
        open();
        if (folder) folder->setFocus();
        else arguments->setFocus();
    }

private:
    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::WindowBlocked || event->type() == QEvent::Hide ||
            event->type() == QEvent::WindowDeactivate)
            invalidate();
        return QDialog::event(event);
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == parentWidget()) {
            if (event->type() == QEvent::Hide && isVisible()) reject();
            return false;
        }
        if (event->type() == QEvent::InputMethod) invalidate();
        // Return in the array editor inserts a newline; only the folder
        // and focused buttons use the form's press-release handling.
        if (object == arguments && event->type() != QEvent::InputMethod && event->type() != QEvent::FocusOut &&
            event->type() != QEvent::Hide) return false;
        return activation.filter(object, event, qobject_cast<QPushButton *>(object));
    }

    void invalidate()
    {
        activation.cancel();
        delete request;
        request = nullptr;
        body.clear();
        create->setEnabled(false);
        review->setEnabled(true);
        details->clear();
        status->setText("Review the exact program and folder before opening. Nothing started.");
    }

    void report(const QString &message)
    {
        status->setText(message);
        announce(status, message);
    }

    bool unchanged() const
    {
        return (!folder || folder->text() == directory) && arguments->document()->toRawText() == raw;
    }

    void inspect()
    {
        invalidate();
        if (folder) {
            directory = folder->text();
            if (!programPath(directory))
                return report("Enter an absolute working folder up to 4095 UTF-8 bytes without control or direction marks.");
        }
        if (arguments->document()->characterCount() > 32769)
            return report("Shorten the arguments. The request must fit in 32 KiB.");
        raw = arguments->document()->toRawText();
        QJsonArray args;
        const auto error = ProgramInput::parseArguments(raw, args);
        if (!error.isEmpty()) return report(error);
        QJsonObject source{{"program", path}, {"args", args}};
        if (destination.isSplit()) source.insert("placement", destination.split.placement);
        if (folder) source.insert("cwd", directory);
        else source.insert("project", destination.split.project);
        if (!expectedVersion.isEmpty()) source.insert("expectedVersion", expectedVersion);
        const auto input = QJsonDocument(source).toJson(QJsonDocument::Compact);
        if (input.size() > 32768) return report("Shorten the arguments or paths. The request must fit in 32 KiB.");
        review->setEnabled(false);
        status->setText("Checking the program, folder and destination without starting anything…");
        request = new QObject(this);
        fetch(request, {"program-review", destination.space, destination.revision, "--stdin", "--instance",
                        instance["boot"].toString(), instance["keeper"].toString()},
              [this, source, input](const QJsonObject &data) {
            request->deleteLater();
            request = nullptr;
            review->setEnabled(true);
            if (!unchanged() || QApplication::activeModalWidget() != this) return invalidate();
            static const QRegularExpression id("\\A[0-9a-f]{32}\\z"), token("\\Asha256:[0-9a-f]{64}\\z");
            const auto executable = ProgramInput::executableDetails(data, true);
            const auto cwd = data["cwd"].toString(), name = data["spaceName"].toString();
            operation = data["operation"].toString();
            proof = data["review"].toString();
            if (!id.match(operation).hasMatch() || !token.match(proof).hasMatch() || data["instance"] != instance ||
                data["space"] != destination.space || data["layout"] != destination.revision || data["source"] != source ||
                !safeText(name) || executable.isEmpty() || !programPath(cwd)) {
                if (data["refused"] == "unsupported")
                    return report((destination.isSplit() ? QString("Check program.split support on this host and the executable format. ") :
                                                          QString("Review failed. Check the executable format. ")) +
                                  "Scripts need a complete #! line within 256 bytes and up to four interpreters without loops. Nothing started.");
                if (data["refused"] == "invalid")
                    return report("Review failed. Check the folder and arguments. Each #! line needs an absolute interpreter path. Nothing started.");
                if (data["refused"] == "missing")
                    return report("Review failed. Check for a missing program, interpreter or working folder. Nothing started.");
                if (destination.isSplit())
                    return report("Review failed. Check the program, interpreters and working folder, then reopen Split to refresh the destination. "
                                  "If a saved program changed, review it in Saved programs and make a new draft. Nothing started.");
                return report(expectedVersion.isEmpty()
                    ? "Review failed. Check the program, interpreters and folder, or reopen New tab to refresh the destination. Nothing started."
                    : "Review failed. Check the folder and destination. If the program or an interpreter changed, review it in Saved programs and make a new draft. Nothing started.");
            }
            const auto target = destination.isSplit() ? destination.splitDetails() + "\nSpace: " : QStringLiteral("New tab in ");
            details->setPlainText("Host · " + target + quotedLiteral(name) + " · Space " + destination.space +
                "\nProgram: " + quotedLiteral(path) + "\n" + executable +
                (expectedVersion.isEmpty() ? QString{} : "\nSaved version: " + expectedVersion) +
                (folder ? "\nWorking folder: " + quotedLiteral(directory) : QString{}) +
                "\nResolved folder: " + quotedLiteral(cwd) +
                "\nLiteral arguments: " + quotedLiteral(source["args"]));
            body = input;
            create->setEnabled(true);
            report(destination.isSplit()
                ? "Review ready · Open split rechecks the program, folder and destination, then starts the program immediately."
                : "Review ready · Check the details. Open new tab rechecks the program, folder and destination.");
        }, input);
    }

    const QJsonObject instance;
    const Destination destination;
    const QString path, expectedVersion;
    LocalField *folder = nullptr;
    QPlainTextEdit *arguments = new QPlainTextEdit;
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QPushButton *review = new QPushButton("Review");
    QPushButton *create = new QPushButton("Open new tab");
    FormActivation activation{this, review};
    QObject *request = nullptr;
    QString directory, raw, operation, proof;
    QByteArray body;
};

class Programs final : public QDialog {
public:
    Programs(QWidget *parent, const QJsonObject &owner, Destination destination = {})
        : QDialog(parent), instance(owner), destination(std::move(destination))
    {
        setObjectName("availablePrograms");
        setWindowTitle(agents() ? "Start agent · Host terminal" : "Available programs");
        if (this->destination.isSplit()) setWindowTitle(windowTitle() + " · New split");
        if (agents() && agents()->owner == instance) {
            order = agents()->recent;
            recentCount = order.size();
        }
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        resize(qBound(320, parent->width() - 32, 780), qBound(380, parent->height() - 32, 590));
        auto *box = new QVBoxLayout(this);
        auto *guide = new QLabel("Terminal · Checks local files without running them. Your shell and keeper may use a different PATH.\n"
                                 "Reports status · Only observed from a running task in Activity → Program reports.\n"
                                 "Native session · Requires a separate adapter check. Sign-in, billing and consent are unknown.");
        guide->setWordWrap(true);
        box->addWidget(guide);
        if (agents()) {
            auto *hint = new QLabel("Recent choices in this window are checked again. Press 1–9 in the list to preview; Use program opens an editable draft.");
            hint->setWordWrap(true);
            box->addWidget(hint);
        }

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
        if (agents()) {
            rows->setHeaderLabels({"Agent command", "Terminal", "Integration", "Key"});
            rows->header()->setSectionResizeMode(3, QHeaderView::ResizeToContents);
            rows->setAccessibleName("Agent commands on this device");
        }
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
        auto *saved = new QPushButton("Saved programs…");
        saved->setObjectName("programPresets");
        saved->setToolTip("Manage encrypted programs on this device. The desktop keyring may ask to unlock.");
        activation.bind(saved, [this] {
            ProgramDraft draft;
            if (use) draft = [this](const QString &path, const QJsonArray &args, const QString &version) {
                openTab(path, args, version);
            };
            showProgramPresets(this, std::move(draft));
        });
        auto *bottom = new QHBoxLayout;
        bottom->addWidget(saved);
        bottom->addStretch();
        bottom->addWidget(close);
        if (this->destination.start) {
            use = new QPushButton("Use program…");
            use->setObjectName("useProgram");
            use->setAutoDefault(false);
            use->installEventFilter(this);
            choice.bind(use, status, [this] {
                const auto program = selected();
                if (agents() && !custom) {
                    if (agents()->owner != instance) *agents() = {instance, {}};
                    const AgentChoices::Item item{program["command"].toString(), program["name"].toString()};
                    auto &recent = agents()->recent;
                    recent.removeOne(item);
                    recent.prepend(item);
                    if (recent.size() > 3) recent.removeLast();
                }
                openTab(program["path"].toString(), {}, {});
            });
            bottom->addWidget(use);
        }
        box->addLayout(bottom);
        for (auto *button : {check, refresh, copy, adapter, saved, close}) {
            button->setAutoDefault(false);
            button->installEventFilter(this);
        }
        command->installEventFilter(this);
        rows->installEventFilter(this);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        const auto changeSelection = [this] {
            if (tab) tab->reject();
            select();
        };
        connect(rows, &QTreeWidget::currentItemChanged, this, changeSelection);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, changeSelection);
        connect(command, &QLineEdit::textChanged, this, [this] {
            activation.cancel();
            if (tab) tab->reject();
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
            if (agents() && !activation.composing() && previewDigit(event, rows, activation, status,
                [this](int slot) { return rows->topLevelItem(slot); })) return true;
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

    void openTab(const QString &path, const QJsonArray &args, const QString &version)
    {
        if (tab || !programPath(path) || QApplication::activeModalWidget() != this ||
            instance["boot"].toString().isEmpty() || instance["keeper"].toString().isEmpty()) return;
        tab = new ProgramTab(this, instance, destination, path, args, version);
        connect(tab, &QDialog::finished, this, [this] { tab = nullptr; });
    }

    AgentChoices *agents() const { return destination.agents; }

    void previewKey(QTreeWidgetItem *row, int index) const
    {
        if (!agents() || index >= 9) return;
        const auto key = QString::number(index + 1);
        row->setText(3, key);
        const bool recent = !custom && index < recentCount;
        row->setData(0, Qt::AccessibleDescriptionRole, "Preview with " + key +
                     (recent ? " · Recent choice, not proof of launch" : QString()));
        if (recent) row->setText(0, row->text(0) + " · Recent");
    }

    // The list retains only the built-in identity for a slot. A failed or
    // superseded lookup must leave no addressable file from an earlier check.
    void pendingRows(const QString &state)
    {
        if (!agents() || custom) return;
        const QSignalBlocker block(rows);
        rows->clear();
        for (int i = 0; i < order.size(); ++i) {
            auto *row = new QTreeWidgetItem(rows, {visibleMessage(order[i].name), state});
            previewKey(row, i);
            integration(row, "Not checked");
        }
        rows->setEnabled(false);
        rows->publishOrder();
    }

    bool arrange(QJsonArray &programs)
    {
        if (!agents() || custom) return true;
        // Fill recent slots first, then executables before other results.
        // A refresh after that may change status or path, never the numbers.
        QList<AgentChoices::Item> next = order;
        QHash<QString, QJsonObject> byCommand;
        for (const auto &value : std::as_const(programs)) {
            const auto program = value.toObject();
            const auto command = program["command"].toString();
            if (availability(program).isEmpty() || command.contains('/') || byCommand.contains(command)) return false;
            byCommand.insert(command, program);
        }
        for (bool ready : {true, false}) {
            for (const auto &value : std::as_const(programs)) {
                const auto program = value.toObject();
                if (program["path"].isString() != ready) continue;
                const AgentChoices::Item item{program["command"].toString(), program["name"].toString()};
                if (!next.contains(item)) next.append(item);
            }
        }
        if (next.size() != programs.size()) return false;
        QJsonArray sorted;
        for (const auto &item : std::as_const(next)) {
            const auto row = byCommand.value(item.command);
            if (row["name"] != item.name) return false;
            sorted.append(row);
        }
        order = std::move(next);
        programs = std::move(sorted);
        return true;
    }

    void reset()
    {
        activation.cancel();
        if (tab) tab->reject();
        if (use) use->setEnabled(false);
        delete request;
        request = nullptr;
        const QSignalBlocker block(rows);
        rows->clear();
        rows->setEnabled(true);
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
        pendingRows("Checking…");
        request = new QObject(this);
        fetch(request, args, [this, name](const QJsonObject &data) {
            request->deleteLater();
            request = nullptr;
            auto programs = data["programs"].toArray();
            const auto skipped = data["skipped"].toInt(-1);
            if (data["source"] != "client" || !data["pathAvailable"].isBool() || skipped < 0 || programs.isEmpty() ||
                (custom && programs.size() != 1) || !arrange(programs)) {
                pendingRows("Could not check");
                return report("Could not check local programs. Check the desktop client and try again.");
            }
            const QSignalBlocker block(rows);
            rows->clear();
            rows->setEnabled(true);
            for (const auto &value : std::as_const(programs)) {
                const auto program = value.toObject();
                const auto state = availability(program);
                if (state.isEmpty() || (custom && (program["command"] != name || program["name"] != name))) {
                    rows->clear();
                    return report("Could not verify the program results. Check again.");
                }
                auto label = state;
                if (agents() && state == "Missing") label = "Not found";
                if (agents() && state == "Unavailable") label = "Could not check";
                auto *item = new QTreeWidgetItem(rows, {visibleMessage(program["name"].toString()), label});
                previewKey(item, rows->topLevelItemCount() - 1);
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
        if (use) use->setEnabled(pinned && programPath(path));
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
    const Destination destination;
    QList<AgentChoices::Item> order;
    qsizetype recentCount = 0;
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
    QPushButton *use = nullptr;
    QPointer<ProgramTab> tab;
    FormActivation activation{this, check};
    VisibleChoice choice{rows, activation};
};
} // namespace

void showPrograms(QWidget *parent, const QJsonObject &instance)
{
    new Programs(parent, instance);
}

QDialog *chooseProgram(QWidget *parent, const QJsonObject &layout, const QString &space, bool hasTab,
                       StartProgram start, AgentChoices *agents, const ProgramSplit &split)
{
    return new Programs(parent, layout["instance"].toObject(),
                        {space, layout["revision"].toString(), hasTab, std::move(start), agents, split});
}
