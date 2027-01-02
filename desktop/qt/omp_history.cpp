#include "omp_history.h"
#include "announce.h"
#include "fetch.h"
#include "list_activation.h"
#include "local_field.h"
#include "quoted_literal.h"
#include "visible_message.h"

#include <QComboBox>
#include <QFileDialog>
#include <QPlainTextEdit>
#include <QSignalBlocker>
#include <QStackedWidget>
#include <QVBoxLayout>

namespace {
QPushButton *button(const QString &name, const QString &label)
{
    auto *action = new QPushButton(label);
    action->setObjectName(name);
    action->setAutoDefault(false);
    return action;
}

QPlainTextEdit *reader(const QString &name, const QString &label)
{
    auto *field = new QPlainTextEdit;
    field->setObjectName(name);
    field->setAccessibleName(label);
    field->setReadOnly(true);
    field->setTabChangesFocus(true);
    field->setAcceptDrops(false);
    return field;
}

QString branchLabel(const QJsonObject &head)
{
    return "Leaf " + head["leaf"].toString() + " · " + head["at"].toString() + " · " +
        QString::number(head["entries"].toInt()) + " entries";
}

QString describe(const QJsonObject &source, const QJsonObject &head, const QString &cut = {})
{
    QString text = "UUID " + source["session"].toString() + " · Started " + source["started"].toString() +
        "\nPath: " + quotedLiteral(source["path"]) + "\nWorking directory: " + quotedLiteral(source["cwd"]);
    if (!head.isEmpty()) text += "\n" + branchLabel(head);
    if (!cut.isEmpty())
        text += "\nBranch cut: " + cut + "\nFile identity: " + source["identity"].toString() + "\nVersion: " + source["version"].toString();
    return text;
}

QString describeLink(const QJsonValue &value)
{
    if (value.isNull()) return "None";
    const auto link = value.toObject();
    return describe(link["source"].toObject(), link["head"].toObject(), link["cut"].toString());
}

QString refusal(const QString &reason)
{
    if (reason == "stale") return "The file, saved reference or task changed.";
    if (reason == "missing") return "The file, branch or reference is missing.";
    if (reason == "unsupported") return "Unsupported history. Choose OMP v3 JSONL.";
    if (reason == "invalid") return "Invalid path, history or branch.";
    if (reason == "denied") return "Access denied. Check file ownership, permissions and links, or keyring access.";
    if (reason == "exhausted") return "History exceeds the local reader’s limits.";
    if (reason == "storage_blocked") return "Private storage unavailable. Check the login keyring and local storage.";
    if (reason == "offline") return "The local service is offline.";
    if (reason == "busy") return "Local service busy. Try again later.";
    return "No verified reply received.";
}

class OmpHistory final : public QDialog {
public:
    explicit OmpHistory(QWidget *parent, const QJsonObject &owner = {}, const QJsonObject &selection = {})
        : QDialog(parent), instance(owner), scope(selection)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("ompHistory");
        setWindowTitle("OMP history · Local · Read only");
        resize(790, 625);
        auto *box = new QVBoxLayout(this);
        auto *title = new QLabel((scope.isEmpty() ? QString("Saved OMP references · This device only") : address()) +
            "\nUnverified local history, not proof of authorship or approval. Nothing runs, resumes or sends input.");
        title->setTextFormat(Qt::PlainText);
        title->setWordWrap(true);
        box->addWidget(title);

        auto *file = new QHBoxLayout;
        path->setObjectName("ompPath");
        path->setAccessibleName("Absolute path to an OMP v3 JSONL file");
        path->setPlaceholderText("Absolute path to one local OMP v3 .jsonl file");
        path->setClearButtonEnabled(true);
        path->installEventFilter(this);
        file->addWidget(path, 1);
        browse->setToolTip("Choose a local history file. Use Ctrl+H to show hidden folders in the file picker.");
        file->addWidget(browse);
        file->addWidget(scan);
        box->addLayout(file);
        auto *navigation = new QHBoxLayout;
        branch->setObjectName("ompBranch");
        branch->setAccessibleName("OMP branch by exact leaf and timestamp");
        branch->setPlaceholderText("Choose a branch by leaf");
        branch->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        navigation->addWidget(branch, 1);
        for (auto *action : {read, earlier, later}) navigation->addWidget(action);
        box->addLayout(navigation);
        if (scope.isEmpty()) {
            setWindowTitle("OMP references · Local · History is read only");
            library = new QComboBox;
            library->setObjectName("ompReferences");
            library->setAccessibleName("Saved OMP reference by task, leaf and time");
            library->setPlaceholderText("Choose a saved reference");
            library->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
            navigation->insertWidget(0, library, 1);
            lookup->setText("Reload references");
            connect(library, &QComboBox::currentIndexChanged, this, [this] {
                invalidate();
                const auto entry = library->currentData().toJsonObject();
                scope = entry["scope"].toObject();
                saved = entry["link"];
                clearSource();
                showState("Reference selected. Check the file to read this branch, or review unlinking without opening it.");
            });
        }
        metadata->setMaximumHeight((library ? 6 : 5) * metadata->fontMetrics().lineSpacing() + 18);
        box->addWidget(metadata);
        auto *notice = new QLabel("Only inline user and assistant text. Tools, commands, hidden reasoning, attachments and other non-message content are omitted.");
        notice->setWordWrap(true);
        box->addWidget(notice);
        auto *interruption = new QHBoxLayout;
        gapNotice->setObjectName("ompGap");
        gapNotice->setWordWrap(true);
        interruption->addWidget(gapNotice, 1);
        interruption->addWidget(prefix);
        box->addLayout(interruption);
        pages->addWidget(text);
        pages->addWidget(review);
        box->addWidget(pages, 1);
        auto *privacy = new QLabel("Saved references are private to this device. Lookup, checks and changes may prompt for the login keyring.");
        privacy->setWordWrap(true);
        box->addWidget(privacy);
        auto *references = new QHBoxLayout;
        for (auto *action : {lookup, check, save, unlink}) references->addWidget(action);
        box->addLayout(references);
        auto *actions = new QHBoxLayout;
        status->setObjectName("ompStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        actions->addWidget(status, 1);
        for (auto *action : {cancel, apply, closeButton}) actions->addWidget(action);
        box->addLayout(actions);

        connect(path, &QLineEdit::textChanged, this, [this] {
            invalidate();
            clearSource();
            showState("Scan this file to choose a branch.");
        });
        connect(branch, &QComboBox::currentIndexChanged, this, [this] {
            invalidate();
            clearPage();
            showMetadata();
            showState("Read the selected branch to inspect it before saving a reference.");
        });
        activation.bind(browse, [this] {
            invalidate();
            showState("Choose a file, then scan it. No folder is searched for sessions.");
            auto *picker = new QFileDialog(this, "Choose an OMP history file", QDir::homePath(), "OMP history (*.jsonl)");
            picker->setAttribute(Qt::WA_DeleteOnClose);
            picker->setFileMode(QFileDialog::ExistingFile);
            picker->setOption(QFileDialog::ReadOnly);
            picker->setOption(QFileDialog::DontResolveSymlinks);
            picker->setSupportedSchemes({"file"});
            picker->setFilter(picker->filter() | QDir::Hidden);
            connect(picker, &QFileDialog::fileSelected, path, &QLineEdit::setText);
            picker->open();
        });
        activation.bind(scan, [this] { scanFile(); });
        activation.bind(read, [this] { readPage({}); });
        activation.bind(earlier, [this] { readPage(previous); });
        activation.bind(later, [this] { readPage(cursors.at(cursors.size() - 2)); });
        activation.bind(lookup, [this] { if (library) loadReferences(); else lookupReference(); });
        activation.bind(check, [this] { checkReference(); });
        activation.bind(prefix, [this] { readPage({}); });
        activation.bind(save, [this] { reviewChange(false); });
        activation.bind(unlink, [this] { reviewChange(true); });
        activation.bind(cancel, [this] { cancelChange(); });
        activation.bind(apply, [this] { applyChange(); });
        activation.bind(closeButton, [this] { QDialog::reject(); });
        showMetadata();
        if (library) {
            path->hide();
            for (auto *action : {browse, scan, read, save}) action->hide();
            branch->hide();
            open();
            loadReferences();
        } else {
            showState("Choose a file or look up this run’s saved reference. Neither has been read.");
            path->setFocus();
            open();
        }
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        return object == path && activation.filter(object, event);
    }

    bool event(QEvent *event) override
    {
        if ((event->type() == QEvent::WindowBlocked || event->type() == QEvent::Hide) && !writing && (pending || !proposal.isEmpty()))
            cancelChange();
        return QDialog::event(event);
    }

    void reject() override
    {
        if (writing) return;
        if (!proposal.isEmpty()) cancelChange();
        else QDialog::reject();
    }

    void invalidate()
    {
        activation.cancel();
        delete std::exchange(pending, nullptr);
        proposal = {};
        review->clear();
    }

    void cancelChange()
    {
        invalidate();
        showState("Cancelled. No reference changed.");
    }

    // Appending to the same file changes its version but not the saved cut.
    bool matchesSaved(const QJsonObject &link) const
    {
        if (!saved.isObject() || link.isEmpty()) return false;
        auto expected = saved.toObject();
        auto original = expected["source"].toObject();
        original.insert("version", link["source"]["version"]);
        expected.insert("source", original);
        return link == expected;
    }

    void showState(const QString &message)
    {
        activation.cancel();
        const bool ready = !pending;
        const bool reviewing = !proposal.isEmpty();
        if (library) library->setEnabled(!writing && library->count() > 0);
        path->setEnabled(!library && !writing);
        browse->setEnabled(!library && ready);
        scan->setEnabled(!library && ready && !path->text().isEmpty());
        branch->setEnabled(!library && !writing && branch->count() > 0);
        read->setEnabled(!library && ready && branch->currentIndex() >= 0);
        earlier->setEnabled(ready && !previous.isEmpty());
        later->setEnabled(ready && cursors.size() > 1);
        lookup->setEnabled(ready);
        check->setEnabled(ready && saved.isObject());
        gapNotice->setVisible(gap);
        if (gap) gapNotice->setText(tailBytes
            ? "Incomplete history · Excluded " + QString::number(tailBytes) + " bytes of the final record. Later work is unknown."
            : QStringLiteral("Incomplete final record. The saved branch still matches. Later work is unknown."));
        prefix->setVisible(gap && !tailBytes && !reviewing);
        prefix->setEnabled(gap && !tailBytes && ready && !reviewing);
        save->setText(saved.isObject() ? "Review replacement…" : "Review save…");
        save->setEnabled(!library && !gap && ready && !saved.isUndefined() && !candidate.isEmpty() && !matchesSaved(candidate));
        unlink->setEnabled(ready && saved.isObject());
        pages->setCurrentWidget(reviewing ? review : text);
        apply->setVisible(reviewing);
        apply->setEnabled(reviewing && ready);
        cancel->setVisible(!writing && (pending || reviewing));
        closeButton->setEnabled(!writing);
        status->setText(message);
        announce(status, message);
    }

    void clearPage()
    {
        gap = false;
        tailBytes = 0;
        previous.clear();
        cursors.clear();
        candidate = {};
        text->clear();
    }

    void clearSource()
    {
        const QSignalBlocker block(branch);
        branch->clear();
        source = {};
        clearPage();
        showMetadata();
    }

    QJsonObject head() const { return branch->currentData(Qt::UserRole + 1).toJsonObject(); }

    QString address() const
    {
        return "task:" + scope["task"].toString() + " · Run " + scope["target"]["run"].toString();
    }

    void showMetadata(bool savedFirst = false)
    {
        QString selected, pin;
        if (!source.isEmpty()) selected = "Selected file · " + describe(source, head());
        if (saved.isObject() && !matchesSaved(candidate)) pin = "Saved reference · " + describeLink(saved);
        if (!selected.isEmpty() && !pin.isEmpty()) {
            if (savedFirst) selected.swap(pin);
            selected += "\n\n";
        }
        metadata->setPlainText((library && !scope.isEmpty() ? address() + '\n' : QString()) + selected + pin);
        metadata->setVisible(!selected.isEmpty() || !pin.isEmpty());
    }

    // One cancellable owner spans one CLI read. A different path, branch or
    // review retires it even when the user subsequently returns to the same ID.
    template<class Receive>
    void request(const QString &verb, const QJsonObject &body, const QString &message, Receive receive, const QString &token = {})
    {
        QStringList args{"omp", verb};
        if (!token.isEmpty()) args << token;
        if (verb == "link-review" || verb == "link")
            args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        invalidate();
        writing = !token.isEmpty();
        pending = new QObject(this);
        showState(message);
        fetch(pending, args, [this, verb, receive](const QJsonObject &result) {
            std::exchange(pending, nullptr)->deleteLater();
            const bool dispatched = std::exchange(writing, false);
            if (!dispatched && (!isVisible() || QApplication::activeModalWidget() != this)) return cancelChange();
            if (!result.isEmpty() && !result.contains("refused") && receive(result)) return;
            QString message = refusal(result["refused"].toString());
            if (verb == "check" || verb == "read" || verb == "read-prefix") {
                clearSource();
                if (verb == "check" && result["refused"] == "gap") {
                    gap = true;
                    showState("Nothing opened. Read only the saved branch or recheck after the file is complete.");
                    return;
                }
                if (verb == "read-prefix") {
                    showState((result["refused"] == "conflict" ? QString("No incomplete final record found.") : message) +
                              " Check the saved branch again.");
                    return;
                }
                if (library) message += " Reload references to check for changes. Unlinking does not require the file.";
                else message += saved.isObject() ? " Scan a verified file to review a replacement, or unlink the reference."
                                                 : " Scan the file again and choose a branch.";
            } else if (library) {
                clearLibrary();
                message += dispatched ? " Reload references to verify the outcome." : " Reload references to try again.";
            } else if (verb != "scan") {
                if (gap) clearSource();
                saved = QJsonValue::Undefined;
                showMetadata();
                message += dispatched ? " Look up the saved reference to verify the outcome." : " Look up the saved reference again.";
            }
            showState(message);
        }, body.isEmpty() ? QByteArray() : QJsonDocument(body).toJson(QJsonDocument::Compact));
    }

    void addHead(const QJsonObject &entry, const QString &note)
    {
        branch->addItem(branchLabel(entry) + note, entry["leaf"].toString());
        branch->setItemData(branch->count() - 1, entry, Qt::UserRole + 1);
    }

    void scanFile()
    {
        clearSource();
        request("scan", {{"path", path->text()}}, "Scanning one local file…", [this](const QJsonObject &result) {
            const auto file = result["source"].toObject();
            if (file["path"] != path->text() || !result["heads"].isArray()) return false;
            source = file;
            const QSignalBlocker block(branch);
            for (const auto &value : result["heads"].toArray()) {
                const auto entry = value.toObject();
                addHead(entry, entry["leaf"] == result["active"] ? " · Active in file" : "");
            }
            branch->setCurrentIndex(-1);
            showMetadata();
            showState(branch->count() ? "Choose a leaf. Reading a branch does not change the active leaf." : "No branches in this history.");
            if (branch->count()) branch->setFocus();
            return true;
        });
    }

    void readPage(const QString &before, const QString &expectedCut = {})
    {
        QJsonObject body = gap ? referenceRequest() : QJsonObject{{"source", source}, {"leaf", branch->currentData().toString()}};
        if (gap && !source.isEmpty()) body.insert("version", source["version"]);
        if (!before.isEmpty()) body.insert("before", before);
        const auto cut = expectedCut.isEmpty() ? candidate.value("cut").toString() : expectedCut;
        request(gap ? "read-prefix" : "read", body, "Reading the selected branch…", [this, before, cut](const QJsonObject &result) {
            if (gap) {
                const auto skipped = result["tailBytes"].toInt();
                const QJsonObject link{{"source", result["source"]}, {"head", result["head"]}, {"cut", result["cut"]}};
                if (result["scope"] != scope || result["revision"] != revision || !matchesSaved(link) ||
                    skipped <= 0 || (tailBytes && tailBytes != skipped)) return false;
                if (!tailBytes) selectSaved(link);
                tailBytes = skipped;
            }
            if (result["source"] != source || result["head"] != head() || result["cut"].toString().isEmpty() ||
                (!cut.isEmpty() && result["cut"] != cut) || !result["items"].isArray()) return false;
            candidate = {{"source", source}, {"head", head()}, {"cut", result["cut"]}};
            if (before.isEmpty()) cursors.clear();
            if (!cursors.isEmpty() && before != previous) cursors.removeLast();
            else cursors.append(before);
            previous = result["earlier"].toString();
            QString page;
            for (const auto &value : result["items"].toArray()) {
                const auto item = value.toObject();
                const auto kind = item["kind"].toString();
                if (!page.isEmpty()) page += "\n\n";
                page += kind + " · " + item["at"].toString() + " · " + item["id"].toString();
                if (item["omitted"].toBool())
                    page += item["text"].toString().isEmpty() ? " · Content omitted" : " · Some content omitted";
                if (kind == "user" || kind == "assistant") {
                    page += '\n';
                    appendVisible(page, item["text"].toString());
                }
            }
            text->setPlainText(page);
            showMetadata();
            showState("Oldest first · " + QString(previous.isEmpty() ? "Start of branch" : "Earlier entries available") +
                (cursors.size() > 1 ? " · Later entries available" : " · Through selected leaf") +
                (saved.isUndefined() ? " · Look up the saved reference before saving." : ""));
            text->setFocus();
            return true;
        });
    }

    void clearLibrary()
    {
        const QSignalBlocker block(library);
        library->clear();
        scope = {};
        revision = saved = QJsonValue::Undefined;
        clearSource();
    }

    void loadReferences()
    {
        clearLibrary();
        request("references", {}, "Reading private references, not history files…", [this](const QJsonObject &result) {
            if (!result["entries"].isArray()) return false;
            const auto entries = result["entries"].toArray();
            revision = result["revision"];
            if (!revision.isString() && !(revision.isNull() && entries.isEmpty())) return false;
            const QSignalBlocker block(library);
            for (const auto &value : entries) {
                const auto entry = value.toObject();
                const auto task = entry["scope"]["task"].toString();
                if (task.isEmpty() || !entry["link"].isObject()) return false;
                library->addItem("task:" + task + " · " + branchLabel(entry["link"]["head"].toObject()), entry);
            }
            library->setCurrentIndex(-1);
            showState(entries.isEmpty() ? "No saved OMP references on this device." : "Choose a reference. No history file has been checked.");
            if (!entries.isEmpty()) library->setFocus();
            return true;
        });
    }

    void lookupReference()
    {
        if (gap) clearSource();
        saved = QJsonValue::Undefined;
        showMetadata();
        request("linked", scope, "Looking up this run’s private reference…", [this](const QJsonObject &result) {
            if (result["scope"] != scope || (!result["link"].isNull() && !result["link"].isObject()) ||
                (!result["revision"].isString() && !result["revision"].isNull())) return false;
            saved = result["link"];
            revision = result["revision"];
            showMetadata(true);
            showState(saved.isNull() ? "No saved reference for this run." : "Saved reference found. The file has not been checked by this lookup.");
            return true;
        });
    }

    QJsonObject referenceRequest() const { return {{"scope", scope}, {"revision", revision}}; }

    void selectSaved(const QJsonObject &link)
    {
        source = link["source"].toObject();
        const QSignalBlocker block(branch);
        addHead(link["head"].toObject(), " · Saved");
        branch->setCurrentIndex(0);
    }

    void checkReference()
    {
        clearSource();
        const QSignalBlocker block(path);
        path->setText(saved["source"]["path"].toString());
        request("check", referenceRequest(), "Checking the saved file and branch…", [this](const QJsonObject &result) {
            const auto link = result["link"].toObject();
            if (result["scope"] != scope || result["revision"] != revision || !matchesSaved(link)) return false;
            selectSaved(link);
            showMetadata();
            readPage({}, link["cut"].toString());
            return true;
        });
    }

    QJsonObject changeRequest(bool remove) const
    {
        auto body = referenceRequest();
        if (!remove) {
            body.insert("source", source);
            body.insert("leaf", branch->currentData().toString());
        }
        return body;
    }

    void reviewChange(bool remove)
    {
        request(remove ? "unlink-review" : "link-review", changeRequest(remove), "Preparing an exact reference review…",
                [this, remove](const QJsonObject &result) {
            if (result["scope"] != scope || result["revision"] != revision || result["previous"] != saved ||
                (remove ? !result["link"].isNull() : result["link"] != candidate) || result["review"].toString().isEmpty()) return false;
            proposal = result;
            const QString action = remove ? "Remove reference" : saved.isObject() ? "Replace reference" : "Save reference";
            apply->setText(action);
            review->setPlainText(action + " · task:" + scope["task"].toString() + "\nTarget: " + quotedLiteral(scope["target"]) +
                "\nOnly an encrypted local reference changes. No messages copied, history edited or session resumed.\n\nPrevious reference\n" +
                describeLink(saved) + "\n\nProposed reference\n" + describeLink(result["link"]));
            showState("Check the task, file and leaf before confirming. Cancel to keep the current reference.");
            review->setFocus();
            return true;
        });
    }

    void applyChange()
    {
        const auto proposed = proposal.value("link");
        const bool remove = proposed.isNull();
        const auto token = proposal["review"].toString();
        request(remove ? "unlink" : "link", changeRequest(remove), "Changing the reviewed reference…",
                [this, proposed](const QJsonObject &result) {
            if (result["scope"] != scope || result["revision"].toString().isEmpty() || result["revision"] == revision ||
                result["link"] != proposed) return false;
            if (library) {
                clearLibrary();
                showState("Reference removed. The history file is unchanged. Reload references to see the remaining list.");
            } else {
                if (gap) clearSource();
                saved = result["link"];
                revision = result["revision"];
                showMetadata(true);
                showState(saved.isNull() ? "Reference removed. The history file is unchanged." : "Reference saved for this run. No messages copied.");
            }
            return true;
        }, token);
    }

    const QJsonObject instance;
    QJsonObject scope, source, candidate, proposal;
    QComboBox *library = nullptr;
    QJsonValue saved{QJsonValue::Undefined}, revision;
    QStringList cursors;
    QString previous;
    QObject *pending = nullptr;
    bool writing = false;
    bool gap = false;
    int tailBytes = 0;
    QLabel *gapNotice = new QLabel;
    QPushButton *prefix = button("ompPrefix", "Read saved branch only");
    LocalField *path = new LocalField;
    QPushButton *browse = button("ompBrowse", "Browse…"), *scan = button("ompScan", "Scan");
    QComboBox *branch = new QComboBox;
    QPushButton *read = button("ompRead", "Read branch"), *earlier = button("ompEarlier", "Earlier"), *later = button("ompLater", "Later");
    QPlainTextEdit *metadata = reader("ompSource", "History file, session and branch details");
    QStackedWidget *pages = new QStackedWidget;
    QPlainTextEdit *text = reader("ompText", "Unverified history, oldest first on this page");
    QPlainTextEdit *review = reader("ompReview", "Reference change for this exact task and target");
    QPushButton *lookup = button("ompLookup", "Look up saved reference"), *check = button("ompOpen", "Check && open saved branch");
    QPushButton *save = button("ompSave", "Review save…"), *unlink = button("ompUnlink", "Review unlink…");
    QLabel *status = new QLabel;
    QPushButton *apply = button("ompApply", "Save reference"), *cancel = button("ompCancel", "Cancel"), *closeButton = button("ompClose", "Close");
    FormActivation activation{this, scan};
};
} // namespace

QPushButton *ompHistoryButton(const QString &name)
{
    auto *action = button(name, "OMP history…");
    action->setToolTip("Read a local OMP history file or explicitly look up this run’s private reference. No session is resumed.");
    action->setAccessibleDescription(action->toolTip());
    return action;
}

void inspectOmpHistory(QWidget *parent, const QJsonObject &instance, const QString &task, const QJsonObject &target)
{
    new OmpHistory(parent, instance, {{"task", task}, {"target", target}});
}

void manageOmpReferences(QWidget *parent)
{
    new OmpHistory(parent);
}
