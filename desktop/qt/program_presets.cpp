#include "program_presets.h"
#include "fetch.h"
#include "filtered_tree.h"
#include "local_field.h"
#include "quoted_literal.h"
#include "visible_choice.h"
#include "visible_message.h"

#include <QComboBox>
#include <QHeaderView>
#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QScrollArea>
#include <QSet>
#include <QShortcut>
#include <QSignalBlocker>
#include <QTextDocument>
#include <QVBoxLayout>

namespace {
const QStringList icons{"terminal", "agent", "build", "test", "editor", "server"};

QString stockLabel(QString key)
{
    key[0] = key.at(0).toUpper();
    return key;
}

bool identifier(const QJsonValue &value)
{
    static const QRegularExpression id("\\A[0-9a-f]{32}\\z");
    return id.match(value.toString()).hasMatch();
}

bool digest(const QJsonValue &value)
{
    static const QRegularExpression hash("\\Asha256:[0-9a-f]{64}\\z");
    return hash.match(value.toString()).hasMatch();
}

bool validName(const QString &name)
{
    return ProgramInput::safeText(name) && name.trimmed() == name && name.toUtf8().size() <= 96;
}

QString description(const QJsonObject &data, bool reviewed)
{
    const auto executable = ProgramInput::executableDetails(data, reviewed);
    if (executable.isEmpty() || !digest(data["version"])) return {};
    const auto preset = data["preset"].toObject();
    return "Name: " + quotedLiteral(preset["name"]) + " · Icon: " + stockLabel(preset["icon"].toString()) +
           "\nProgram: " + quotedLiteral(preset["program"]) + "\n" + executable +
           "\nVersion: " + data["version"].toString() + "\nLiteral arguments: " + quotedLiteral(preset["args"]);
}

QString stateLabel(const QJsonValue &state)
{
    if (state == "verified") return "Verified";
    if (state == "changed") return "Program or interpreter changed";
    if (state == "missing") return "Program or interpreter missing";
    if (state == "denied") return "Program or interpreter access denied";
    if (state == "unsupported") return "Unsupported program or interpreter";
    if (state == "unavailable") return "Program or interpreter unavailable";
    return {};
}

QString repair(const QJsonObject &data)
{
    const auto reason = data["refused"].toString();
    if (reason == "stale") return "Saved programs, the executable or an interpreter changed. Refresh the list and review again.";
    if (reason == "conflict") return "That name is already saved. Choose a different name.";
    if (reason == "invalid") return "Check the name and literal arguments. Program and interpreter paths must be absolute.";
    if (reason == "missing") return "Program, interpreter or file missing. Check the paths or refresh the list.";
    if (reason == "offline") return "Desktop keyring offline. Start or unlock it on this device, then try again.";
    if (reason == "denied") return "Access denied. Check file permissions and unlock the desktop keyring, then try again.";
    if (reason == "unsupported") return "Check the executable format and desktop keyring. Scripts need a complete #! line within 256 bytes and up to four interpreters without loops.";
    if (reason == "busy") return "Saved programs are busy. Wait for other changes to finish, then try again.";
    if (reason == "storage_blocked") return "Encrypted storage blocked. Check Data health and the original keyring before retrying.";
    if (reason == "exhausted") return "Saved program limit reached. Remove an entry or shorten the arguments.";
    return "Could not verify saved programs. Check the desktop client and keyring, then refresh.";
}

class SavedPrograms final : public QDialog {
public:
    SavedPrograms(QDialog *picker, ProgramDraft draft) : QDialog(picker), draft(std::move(draft))
    {
        setObjectName("savedPrograms");
        setWindowTitle("Saved programs · This device");
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        resize(qBound(380, picker->width(), 780), qBound(440, picker->height() + 60, 670));
        auto *box = new QVBoxLayout(this);
        auto *guide = new QLabel("Encrypted on this device · The desktop keyring may ask to unlock. Not in portable profiles. "
                                 "Saving does not start a program, save a folder or grant native access.");
        guide->setWordWrap(true);
        box->addWidget(guide);
        auto *top = new QHBoxLayout;
        top->addWidget(add);
        top->addWidget(refresh);
        top->addStretch();
        top->addWidget(closeButton);
        box->addLayout(top);
        rows->setObjectName("presetList");
        rows->setAccessibleName("Programs saved on this device");
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setSelectionMode(QAbstractItemView::SingleSelection);
        rows->setHeaderLabels({"Name", "Icon", "Arguments"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
        box->addWidget(rows, 2);
        setupEditor();
        box->addWidget(editor, 3);
        details->setObjectName("presetDetails");
        details->setAccessibleName("Saved program details and review");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        details->setMinimumHeight(details->fontMetrics().lineSpacing() * 4 + 16);
        box->addWidget(details, 2);
        status->setObjectName("presetStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *actions = new QHBoxLayout;
        actions->addWidget(edit);
        actions->addWidget(reviewRemoval);
        actions->addWidget(review);
        actions->addStretch();
        actions->addWidget(cancel);
        actions->addWidget(remove);
        actions->addWidget(save);
        if (this->draft) {
            use = new QPushButton("Use as draft");
            setupButton(use, "presetUse");
            actions->addWidget(use);
            choice.bind(use, status, [this] { inspect(true); });
        }
        box->addLayout(actions);
        setupButton(add, "presetNew");
        setupButton(refresh, "presetRefresh");
        setupButton(closeButton, "presetClose");
        setupButton(edit, "presetEdit");
        setupButton(reviewRemoval, "presetRemoveReview");
        setupButton(review, "presetReview");
        setupButton(save, "presetSave");
        setupButton(remove, "presetRemove");
        setupButton(cancel, "presetCancel");
        picker->installEventFilter(this);
        connect(rows, &QTreeWidget::currentItemChanged, this, &SavedPrograms::select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &SavedPrograms::select);
        activation.bind(refresh, [this] { load(); });
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), this, refresh, &QPushButton::click);
        reload->setAutoRepeat(false);
        activation.bind(closeButton, [this] { reject(); });
        activation.bind(add, [this] { beginEdit(true); });
        choice.bind(edit, status, [this] { beginEdit(false); });
        choice.bind(reviewRemoval, status, [this] { previewRemoval(); });
        activation.bind(review, [this] { previewSave(); });
        activation.bind(save, [this] { commit(); });
        choice.bind(remove, status, [this] { commit(); });
        activation.bind(cancel, [this] {
            restore();
            focusListSelection(rows);
        });
        browse();
        open();
        refresh->setFocus();
        load();
    }

private:
    enum class Mode { Browse, Create, Edit, Remove };

    void setupButton(QPushButton *button, const QString &id)
    {
        button->setObjectName(id);
        button->setAutoDefault(false);
        button->installEventFilter(this);
    }

    void setupEditor()
    {
        editor->setFrameShape(QFrame::NoFrame);
        editor->setWidgetResizable(true);
        auto *form = new QWidget;
        editor->setWidget(form);
        auto *box = new QVBoxLayout(form);
        box->setContentsMargins(0, 0, 0, 0);
        auto *identity = new QHBoxLayout;
        name->setObjectName("presetName");
        name->setAccessibleName("Saved program name");
        icon->setObjectName("presetIcon");
        icon->setAccessibleName("Stock icon");
        for (const auto &key : icons) icon->addItem(stockLabel(key), key);
        identity->addWidget(new QLabel("Name"));
        identity->addWidget(name, 1);
        identity->addWidget(new QLabel("Icon"));
        identity->addWidget(icon);
        box->addLayout(identity);
        box->addWidget(new QLabel("Executable · Absolute path"));
        path->setObjectName("presetPath");
        path->setAccessibleName("Absolute executable path");
        box->addWidget(path);
        auto *hint = new QLabel("Literal arguments · JSON array of up to 256 strings, e.g. [\"two words\", \"\"]. "
                                "Avoid secrets: other processes and terminal output may expose arguments when run.");
        hint->setWordWrap(true);
        box->addWidget(hint);
        arguments->setObjectName("presetArguments");
        arguments->setAccessibleName("Saved literal arguments as a JSON string array");
        arguments->setTabChangesFocus(true);
        arguments->setMinimumHeight(3 * arguments->fontMetrics().lineSpacing() + 16);
        box->addWidget(arguments, 1);
        for (auto *field : {name, path}) {
            field->installEventFilter(this);
            connect(field, &QLineEdit::textChanged, this, &SavedPrograms::edited);
        }
        arguments->installEventFilter(this);
        connect(arguments, &QPlainTextEdit::textChanged, this, &SavedPrograms::edited);
        connect(icon, &QComboBox::currentIndexChanged, this, &SavedPrograms::edited);
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == parentWidget()) {
            if (event->type() == QEvent::Hide && isVisible()) reject();
            return false;
        }
        if (event->type() == QEvent::InputMethod) edited();
        if (object == arguments && event->type() != QEvent::InputMethod && event->type() != QEvent::FocusOut &&
            event->type() != QEvent::Hide) return false;
        return activation.filter(object, event, qobject_cast<QPushButton *>(object));
    }

    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::Hide) stop();
        if ((event->type() == QEvent::WindowBlocked || event->type() == QEvent::WindowDeactivate) && !writing) {
            if (copying) {
                stop();
                updateActions();
                report("Draft not copied. Check the selection and choose Use as draft again.");
            } else if (mode == Mode::Remove) restore();
            else if (!approval.isEmpty()) edited();
        }
        return QDialog::event(event);
    }

    void report(const QString &text)
    {
        status->setText(text);
        announce(status, text);
    }

    void stop()
    {
        activation.cancel();
        delete reader;
        reader = nullptr;
        copying = false;
    }

    void updateActions()
    {
        const bool browsing = mode == Mode::Browse, removing = mode == Mode::Remove;
        const bool editing = !browsing && !removing;
        rows->setVisible(!editing);
        rows->setEnabled(!writing);
        editor->setVisible(editing);
        editor->setEnabled(!writing);
        for (auto *button : {add, refresh, closeButton, edit, reviewRemoval}) button->setVisible(browsing);
        add->setEnabled(!revision.isUndefined() && rows->topLevelItemCount() < 32 && !reader);
        edit->setEnabled(!sample.isEmpty() && !reader);
        reviewRemoval->setEnabled(!sample.isEmpty() && !reader);
        if (use) {
            use->setVisible(browsing);
            use->setEnabled(sample.value("state") == "verified" && !reader);
        }
        cancel->setVisible(!browsing);
        cancel->setEnabled(!writing);
        review->setVisible(editing);
        review->setEnabled(!reader);
        save->setVisible(editing);
        save->setEnabled(!reader && !approval.isEmpty());
        remove->setVisible(removing);
        remove->setEnabled(!reader && !approval.isEmpty());
    }

    void request(QStringList command, const QString &message, std::function<void(const QJsonObject &)> receive,
                 const QByteArray &input = {})
    {
        stop();
        reader = new QObject(this);
        updateActions();
        status->setText(message);
        command.prepend("programs");
        fetch(reader, command, [this, receive = std::move(receive)](const QJsonObject &data) {
            reader->deleteLater();
            reader = nullptr;
            copying = false;
            writing = false;
            activation.cancel();
            receive(data);
        }, input);
    }

    void browse()
    {
        stop();
        mode = Mode::Browse;
        approval = {};
        body.clear();
        raw.clear();
        name->resetQuery();
        path->resetQuery();
        arguments->setPlainText({});
        details->clear();
        details->setPlaceholderText("Select a saved program to check its file and see the literal arguments.");
        updateActions();
    }

    void load(const QString &savedId = {}, const QString &receipt = {})
    {
        entry = sample = {};
        revision = QJsonValue::Undefined;
        browse();
        rows->clear();
        request({"presets"}, receipt + "Reading encrypted programs on this device…", [this, savedId, receipt](const QJsonObject &data) {
            const auto entries = data["entries"].toArray();
            const auto rev = data["revision"];
            if (!data["entries"].isArray() || entries.size() > 32 || (!identifier(rev) && !(rev.isNull() && entries.isEmpty())))
                return report(receipt + repair(data));
            const QSignalBlocker block(rows);
            QSet<QString> ids;
            QTreeWidgetItem *match = nullptr;
            for (const auto &value : entries) {
                const auto item = value.toObject();
                const auto id = item["id"].toString(), label = item["name"].toString(), key = item["icon"].toString();
                const int count = item["argumentCount"].toInt(-1);
                if (!identifier(item["id"]) || ids.contains(id) || !validName(label) || !icons.contains(key) || count < 0 || count > 256) {
                    rows->clear();
                    return report(receipt + "Could not verify the saved program list. Refresh to try again.");
                }
                ids.insert(id);
                auto *row = new QTreeWidgetItem(rows, {visibleMessage(label), stockLabel(key), QString::number(count)});
                row->setData(0, Qt::UserRole, item);
                row->setData(0, Qt::AccessibleTextRole, row->text(0) + " · Icon: " + row->text(1) + " · Arguments: " + row->text(2));
                if (id == savedId) match = row;
            }
            revision = rev;
            rows->publishOrder();
            rows->setCurrentItem(match);
            updateActions();
            if (match) {
                rows->scrollToItem(match);
                select();
            } else if (!savedId.isEmpty()) report(receipt + "The list changed again. Select a program to inspect it.");
            else if (entries.isEmpty()) report(receipt + "No saved programs. Choose New to save one on this device.");
            else report(receipt + QString::number(entries.size()) + " of 32 saved · Select a program to check its version.");
        });
    }

    QString revisionArg() const { return revision.isNull() ? QStringLiteral("none") : revision.toString(); }
    QString selectedId() const { return entry.value("id").toString(); }

    QJsonObject selection() const
    {
        const auto *item = rows->currentItem();
        return item && item->isSelected() && !item->isHidden() ? item->data(0, Qt::UserRole).toJsonObject() : QJsonObject{};
    }

    void select()
    {
        activation.cancel();
        if (writing) return;
        const auto next = selection();
        if (next == entry) return;
        entry = next;
        sample = {};
        browse();
        if (entry.isEmpty()) return report("Select a program to check its version.");
        inspect(false);
    }

    bool matchesEntry(const QJsonObject &data) const
    {
        const auto preset = data["preset"].toObject();
        const auto args = preset["args"].toArray();
        return data["revision"] == revision && data["id"] == entry["id"] &&
               preset["name"] == entry["name"] && preset["icon"] == entry["icon"] &&
               ProgramInput::programPath(preset["program"].toString()) && preset["args"].isArray() &&
               args.size() == entry["argumentCount"].toInt() && ProgramInput::validArguments(args);
    }

    bool matchesSample(const QJsonObject &data) const
    {
        return entry == selection() && data["revision"] == revision && data["id"] == entry["id"] && data["preset"] == sample["preset"] &&
               data["executable"] == sample["executable"] && data["format"] == sample["format"] && data["version"] == sample["version"];
    }

    void restore()
    {
        browse();
        if (sample.isEmpty()) return report("Select a program to check its version.");
        display(description(sample, sample.value("state") == "verified"));
    }

    void display(const QString &summary)
    {
        updateActions();
        const auto state = sample.value("state");
        details->setPlainText(stateLabel(state) + " · Saved on this device\n" + summary);
        if (state != "verified")
            return report(stateLabel(state) + " · Cannot use as a draft. Edit and review the executable again or remove this entry.");
        report(use ? "Verified · Use as draft copies the path and arguments. Choose a folder and review before opening."
                   : "Verified · Choose New tab → Run program → Saved programs to use a draft.");
    }

    void inspect(bool asDraft)
    {
        request({"preset", revisionArg(), selectedId()}, asDraft ? "Rechecking the saved executable before copying…" : "Checking the saved executable…",
                [this, asDraft](const QJsonObject &data) {
            const bool verified = data["state"] == "verified";
            const bool matches = matchesEntry(data) && !stateLabel(data["state"]).isEmpty() &&
                (!asDraft || (matchesSample(data) && (!verified || data["interpreters"] == sample.value("interpreters"))));
            const auto summary = matches ? description(data, verified) : QString{};
            if (summary.isEmpty()) {
                sample = {};
                details->clear();
                updateActions();
                return report(repair(data));
            }
            sample = data;
            display(summary);
            if (!asDraft || !verified || QApplication::activeModalWidget() != this ||
                entry != selection() || !choice.review(status)) return;
            const auto preset = data["preset"].toObject();
            auto send = std::move(draft);
            if (acceptLayer(this, static_cast<QDialog *>(parentWidget())))
                send(preset["program"].toString(), preset["args"].toArray(), data["version"].toString());
        });
        copying = asDraft && reader;
    }

    void beginEdit(bool create)
    {
        const auto preset = create ? QJsonObject{} : sample.value("preset").toObject();
        name->setText(preset["name"].toString());
        icon->setCurrentIndex(create ? 0 : icon->findData(preset["icon"].toString()));
        path->setText(preset["program"].toString());
        arguments->setPlainText(ProgramInput::argumentText(preset["args"].toArray()));
        mode = create ? Mode::Create : Mode::Edit;
        details->setPlaceholderText("Review to check the executable and see exactly what will be saved.");
        edited();
        name->setFocus();
    }

    void edited()
    {
        if (writing || (mode != Mode::Create && mode != Mode::Edit)) return;
        stop();
        approval = {};
        body.clear();
        raw.clear();
        details->clear();
        updateActions();
        status->setText(mode == Mode::Create ? "New program · Review before saving on this device."
                                             : "Edit · Review checks the current file. Save will replace the stored version.");
    }

    bool unchanged(const QJsonObject &data) const
    {
        const auto preset = data["preset"].toObject();
        return name->text() == preset["name"].toString() && icon->currentData().toString() == preset["icon"].toString() &&
               path->text() == preset["program"].toString() && arguments->document()->toRawText() == raw;
    }

    void previewSave()
    {
        edited();
        if (!validName(name->text())) return report("Enter a name of 1–96 UTF-8 bytes without outer spaces, control or direction marks.");
        if (!icons.contains(icon->currentData().toString())) return report("Choose a stock icon.");
        if (!ProgramInput::programPath(path->text())) return report("Enter an absolute executable path up to 4095 UTF-8 bytes without control or direction marks.");
        if (arguments->document()->characterCount() > 32769) return report("Shorten the arguments. The request must fit in 32 KiB.");
        raw = arguments->document()->toRawText();
        QJsonArray args;
        const auto error = ProgramInput::parseArguments(raw, args);
        if (!error.isEmpty()) return report(error);
        const QJsonObject preset{{"name", name->text()}, {"icon", icon->currentData().toString()}, {"program", path->text()}, {"args", args}};
        body = QJsonDocument(preset).toJson(QJsonDocument::Compact);
        if (body.size() > 32768) return report("Shorten the arguments, name or path. The request must fit in 32 KiB.");
        QStringList command{"preset-review", revisionArg()};
        if (mode == Mode::Edit) command << selectedId();
        request(command, "Checking the executable without starting it…", [this, preset](const QJsonObject &data) {
            if (QApplication::activeModalWidget() != this) return edited();
            const bool matches = data["revision"] == revision && (mode == Mode::Create ? data["id"].isNull() : data["id"] == entry.value("id")) &&
                data["preset"] == preset && digest(data["review"]) && unchanged(data);
            const auto summary = matches ? description(data, true) : QString{};
            if (summary.isEmpty()) {
                updateActions();
                return report(repair(data));
            }
            approval = data;
            const auto title = mode == Mode::Create ? QStringLiteral("Save new program") :
                "Replace " + quotedLiteral(entry.value("name")) + (sample.value("version") == data["version"] ? "" : " · Executable version changed");
            details->setPlainText(title + "\n" + summary);
            updateActions();
            report("Review ready · Check the exact program and arguments. Save stores them encrypted on this device only.");
        }, body);
    }

    void previewRemoval()
    {
        request({"preset-remove-review", revisionArg(), selectedId()}, "Checking which saved program to remove…", [this](const QJsonObject &data) {
            const bool matches = matchesSample(data) && digest(data["review"]) && QApplication::activeModalWidget() == this;
            const auto summary = matches ? description(data, false) : QString{};
            if (summary.isEmpty()) {
                updateActions();
                return report(repair(data));
            }
            mode = Mode::Remove;
            approval = data;
            details->setPlainText("Remove from this device\n" + summary);
            updateActions();
            report("Review removal · Only the saved entry will be removed. Files, open tabs and existing drafts won’t change.");
            cancel->setFocus();
        });
    }

    void commit()
    {
        const bool removing = mode == Mode::Remove, creating = mode == Mode::Create;
        if (!creating && selection() != entry) return select();
        if (!removing && !unchanged(approval)) return edited();
        const auto id = selectedId(), proof = approval.value("review").toString();
        QStringList command;
        if (removing) command = {"preset-remove", revisionArg(), id, proof};
        else {
            command = {"preset-save", revisionArg(), proof};
            if (!creating) command << id;
        }
        writing = true;
        approval = {};
        request(command, removing ? "Removing the saved entry…" : "Saving encrypted program…", [this, removing, creating, id](const QJsonObject &data) {
            const auto savedId = data["id"].toString();
            if (identifier(data["revision"]) && data["revision"] != revision &&
                (removing ? data["removed"] == id : identifier(data["id"]) && (creating || savedId == id)))
                return load(removing ? QString{} : savedId, removing ? "Removed · " : "Saved · ");
            if (!data["refused"].isString()) {
                entry = sample = {};
                revision = QJsonValue::Undefined;
                browse();
                rows->clear();
                return report("Change not confirmed. Refresh and check saved programs before trying again.");
            }
            if (removing) restore();
            else edited();
            report(repair(data));
        }, body);
    }

    ProgramDraft draft;
    Mode mode = Mode::Browse;
    bool writing = false, copying = false;
    QObject *reader = nullptr;
    QJsonValue revision = QJsonValue::Undefined;
    QJsonObject entry, sample, approval;
    QString raw;
    QByteArray body;
    FilteredTree *rows = new FilteredTree;
    QScrollArea *editor = new QScrollArea;
    LocalField *name = new LocalField, *path = new LocalField;
    QComboBox *icon = new QComboBox;
    QPlainTextEdit *arguments = new QPlainTextEdit, *details = new QPlainTextEdit;
    QLabel *status = new QLabel;
    QPushButton *add = new QPushButton("New…"), *refresh = new QPushButton("Refresh"), *closeButton = new QPushButton("Close");
    QPushButton *edit = new QPushButton("Edit or repair…"), *reviewRemoval = new QPushButton("Review removal…");
    QPushButton *review = new QPushButton("Review"), *save = new QPushButton("Save"), *remove = new QPushButton("Remove");
    QPushButton *cancel = new QPushButton("Cancel"), *use = nullptr;
    FormActivation activation{this, review};
    VisibleChoice choice{rows, activation};
};
} // namespace

void showProgramPresets(QDialog *picker, ProgramDraft draft)
{
    new SavedPrograms(picker, std::move(draft));
}
