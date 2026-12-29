#include "session_map.h"
#include "fetch.h"
#include "palette.h"

#include <QDialog>
#include <QFileDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QSet>
#include <QTextDocument>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <algorithm>
#include <utility>

namespace {
QLabel *note(const QString &text = {})
{
    auto *label = new QLabel;
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    label->setText(text);
    return label;
}

QPushButton *button(const QString &name, const QString &text)
{
    auto *result = new QPushButton(text);
    result->setObjectName(name);
    result->setAutoDefault(false);
    return result;
}

QPlainTextEdit *plain(const QString &name, const QString &description)
{
    auto *edit = new QPlainTextEdit;
    edit->setObjectName(name);
    edit->setAccessibleName(description);
    edit->setTabChangesFocus(true);
    edit->setReadOnly(true);
    return edit;
}

QString json(const QJsonObject &value)
{
    return QString::fromUtf8(QJsonDocument(value).toJson(QJsonDocument::Compact));
}

QString routeText(const QJsonObject &entry)
{
    QStringList lines{entry["name"].toString() + " · " + entry["kind"].toString() + " · Entry " + entry["id"].toString()};
    if (entry.contains("parent"))
        lines << "Parent: " + entry["parent"].toString();
    if (entry.contains("bay_id"))
        lines << "Bay project: " + entry["bay_id"].toString();
    if (entry.contains("repo"))
        lines << "Repository: " + entry["repo"].toString() << "Recipe SHA-256: " + entry["recipe_sha256"].toString();
    return lines.join('\n');
}

QString destinationText(const QJsonObject &binding)
{
    if (binding.isEmpty())
        return "None";
    const auto gents = binding["gents"].toObject();
    if (!gents.isEmpty()) {
        const auto scope = gents["scope"].toObject();
        return "Gents session: " + scope["sessionId"].toString() + " · Created " + scope["createdAt"].toString() +
            "\nWorkspace: " + gents["space"].toString() + "\nAgent: " + scope["agentDid"].toString() +
            "\nRequester: " + scope["requesterDid"].toString() + "\nNode: " + scope["nodeDid"].toString() +
            "\nInstallation: " + scope["installation"].toString();
    }
    const auto pane = binding["terminal"].toObject(), target = pane["target"].toObject();
    const auto instance = target["instance"].toObject();
    return "Terminal: " + target["pane"].toString() + " · Occupant " + target["occupant"].toString() +
        "\nWorkspace: " + pane["space"].toString() + " · Project: " + pane["project"].toString("not linked") +
        "\nTask: " + pane["task"].toString() + " · Run: " + target["run"].toString() +
        "\nAttempt: " + target["attempt"].toString() + "\nKeeper: " + instance["keeper"].toString() +
        " · Boot: " + instance["boot"].toString();
}

QTreeWidget *tree(const QString &name, const QString &description)
{
    auto *result = new QTreeWidget;
    result->setObjectName(name);
    result->setAccessibleName(description);
    result->setHeaderLabels({"Name", "Kind", "State", "Entry ID", "Parent ID", "Order", "Bay ID", "Repository", "Recipe SHA-256"});
    result->setUniformRowHeights(true);
    result->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
    result->setEditTriggers(QAbstractItemView::NoEditTriggers);
    result->header()->setStretchLastSection(false);
    result->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    // Keep long URLs, pins and the exact parent in the selectable details.
    for (const int column : {4, 7, 8})
        result->setColumnHidden(column, true);
    result->header()->setSectionResizeMode(0, QHeaderView::Stretch);
    result->setIndentation(16);
    return result;
}

void fill(QTreeWidget *rows, const QJsonObject &data, const QString &selection = {})
{
    const bool preview = data.contains("added");
    const auto bindings = data["bindings"].toObject();
    QSet<QString> additions;
    for (const auto &value : data["added"].toArray())
        additions.insert(value.toString());

    // Index the whole validated candidate first: a child can precede its group.
    struct Row { QTreeWidgetItem *item; int rank; };
    QList<Row> ordered;
    QHash<QString, QTreeWidgetItem *> byId;
    for (const auto &value : data["entries"].toArray()) {
        const auto entry = value.toObject();
        const auto id = entry["id"].toString(), kind = entry["kind"].toString();
        const auto bookmark = bindings[id].toString();
        const int order = entry["order"].toInt();
        const QString state = preview ? (additions.contains(id) ? "Add" : "Unchanged") : kind == "group" ? "Group"
            : bookmark == "terminal" ? "Terminal bookmark" : bookmark == "gents" ? "Gents bookmark"
            : kind == "local" ? "Unresolved · no bookmark" : "Unresolved · reference only";
        auto *item = new QTreeWidgetItem(QStringList{entry["name"].toString(), kind, state, id, entry["parent"].toString(),
            order ? QString::number(order) : QString(), entry["bay_id"].toString(), entry["repo"].toString(), entry["recipe_sha256"].toString()});
        item->setData(0, Qt::UserRole, entry);
        ordered.append(Row{item, order ? order : 65536});
        byId.insert(id, item);
    }
    std::stable_sort(ordered.begin(), ordered.end(), [](const Row &a, const Row &b) {
        return a.rank == b.rank ? a.item->text(0) < b.item->text(0) : a.rank < b.rank;
    });
    for (const auto &row : std::as_const(ordered))
        byId.value(row.item->text(4), rows->invisibleRootItem())->addChild(row.item);
    rows->expandAll();
    if (!ordered.isEmpty())
        rows->setCurrentItem(byId.value(selection, rows->topLevelItem(0)));
}

class SessionMap final : public QDialog {
public:
    SessionMap(QWidget *parent, const QJsonObject &owner, const Ticket &current, bool writable, std::function<void(Ticket)> jump)
        : QDialog(parent), instance(owner), guard{"--instance", owner["boot"].toString(), owner["keeper"].toString()},
          current(current), writable(writable), jump(std::move(jump))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("mapDialog");
        setWindowTitle("Search · Import map");
        resize(920, 620);
        auto *box = new QVBoxLayout(this);
        box->addWidget(note("Session Map v1 · Preview a local file before adding entries to this device. No launches, downloads or approvals. "
                            "The original file stays unchanged."));
        auto *source = new QHBoxLayout;
        path->setObjectName("mapPath");
        path->setAccessibleName("Session Map file path");
        path->setPlaceholderText("Map file · relative paths start at " + QDir::homePath());
        path->setClearButtonEnabled(true);
        source->addWidget(path, 1);
        source->addWidget(browse);
        source->addWidget(preview);
        box->addLayout(source);
        box->addWidget(rows, 1);
        box->addWidget(details, 1);
        box->addWidget(note("Only local entries support bookmarks. Focus never starts a program. Gents checks the exact session without resuming it."));
        auto *actions = new QHBoxLayout;
        actions->addWidget(terminal);
        actions->addWidget(forget);
        actions->addStretch();
        actions->addWidget(focus);
        actions->addWidget(inspect);
        box->addLayout(actions);
        auto *paste = new QHBoxLayout;
        scope->setReadOnly(false);
        scope->setPlaceholderText("Paste private scope JSON from Work → Gents sessions → Copy scope JSON");
        scope->setMaximumHeight(64);
        paste->addWidget(scope, 1);
        paste->addWidget(gents);
        box->addLayout(paste);
        auto *footer = new QHBoxLayout;
        status->setObjectName("mapStatus");
        footer->addWidget(status, 1);
        footer->addWidget(refresh);
        footer->addWidget(close);
        box->addLayout(footer);

        connect(close, &QPushButton::clicked, this, &SessionMap::reject);
        connect(refresh, &QPushButton::clicked, this, [this] { load(); });
        connect(browse, &QPushButton::clicked, this, [this] {
            auto *picker = new QFileDialog(this, "Choose a Session Map", QDir::homePath(), "JSON files (*.json);;All files (*)");
            picker->setAttribute(Qt::WA_DeleteOnClose);
            picker->setFileMode(QFileDialog::ExistingFile);
            picker->setSupportedSchemes({"file"});
            picker->setOption(QFileDialog::ReadOnly);
            picker->setOption(QFileDialog::DontResolveSymlinks);
            connect(picker, &QFileDialog::fileSelected, path, &QLineEdit::setText);
            picker->open();
        });
        connect(path, &QLineEdit::textChanged, this, &SessionMap::changed);
        connect(scope, &QPlainTextEdit::textChanged, this, &SessionMap::changed);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &SessionMap::select);
        inspectDelay.setSingleShot(true);
        connect(&inspectDelay, &QTimer::timeout, this, &SessionMap::readBookmark);
        connect(preview, &QPushButton::clicked, this, &SessionMap::previewFile);
        connect(terminal, &QPushButton::clicked, this, [this] { review(false); });
        connect(gents, &QPushButton::clicked, this, [this] { review(true); });
        connect(forget, &QPushButton::clicked, this, [this] {
            confirm("Forget bookmark", "Remove only this device’s bookmark. The map entry, pane and session stay intact.",
                    routeText(entry) + "\n\nForget this destination\n" + destinationText(binding), {"map", "forget", id(), revision});
        });
        connect(focus, &QPushButton::clicked, this, &SessionMap::resolve);
        connect(inspect, &QPushButton::clicked, this, &SessionMap::resolve);
        open();
        load();
    }

private:
    QString id() const { return entry["id"].toString(); }

    void reject() override
    {
        if (!writing)
            QDialog::reject();
    }

    void changed()
    {
        ++generation;
        controls();
    }

    void controls()
    {
        const bool local = !busy && !revision.isEmpty() && entry["kind"] == "local" &&
            (!bindings.contains(id()) || !binding.isEmpty());
        const bool live = local && !instance.isEmpty();
        rows->setEnabled(!busy);
        path->setEnabled(!busy);
        browse->setEnabled(!busy);
        preview->setEnabled(!busy && !path->text().isEmpty() && !path->text().contains(QChar::Null));
        refresh->setEnabled(!busy);
        close->setEnabled(!writing);
        terminal->setEnabled(live && !current.task.isEmpty() && !current.pane().isEmpty());
        scope->setEnabled(live && !current.space.isEmpty());
        gents->setEnabled(scope->isEnabled() && !scope->document()->isEmpty());
        forget->setEnabled(local && !binding.isEmpty());
        focus->setEnabled(live && binding.contains("terminal"));
        inspect->setEnabled(live && binding.contains("gents"));
    }

    void failed(const QJsonObject &data, const QString &repair)
    {
        const auto refusal = data["refused"].toString();
        if (refusal.contains("stale", Qt::CaseInsensitive) || refusal.startsWith("Session map changed"))
            revision.clear();
        status->setText((refusal.isEmpty() ? QString() : refusal + " · ") + repair);
        controls();
    }

    void request(const QStringList &args, const QString &message, std::function<void(const QJsonObject &)> done)
    {
        busy = true;
        controls();
        status->setText(message);
        const bool targeted = !writing && args[1] != "list";
        fetch(this, args, [this, targeted, before = generation, done = std::move(done)](const QJsonObject &data) {
            if (!isVisible())
                return;
            busy = false;
            writing = false;
            controls();
            if (targeted && before != generation)
                status->setText("Selection changed. Review the intended target again.");
            else
                done(data);
        });
    }

    void load(const QString &receipt = {}, const QString &selection = {})
    {
        const auto selected = selection.isEmpty() ? id() : selection;
        revision.clear();
        rows->clear();
        select();
        request({"map", "list"}, "Reading this device’s map…", [this, selected, receipt](const QJsonObject &data) {
            if (!data["entries"].isArray() || !data["bindings"].isObject())
                return failed(data, receipt + "Library unavailable. Check private storage and refresh.");
            revision = data["revision"].toString();
            bindings = data["bindings"].toObject();
            fill(rows, data, selected);
            status->setText(receipt + (rows->topLevelItemCount() ? "Bookmarks are not checked for availability until you ask."
                                                                 : "No entries yet. Choose a file to preview."));
            if (rows->topLevelItemCount())
                rows->setFocus();
            else
                path->setFocus();
        });
    }

    void select()
    {
        inspectDelay.stop();
        status->clear();
        auto *item = rows->currentItem();
        entry = item && item->isSelected() ? item->data(0, Qt::UserRole).toJsonObject() : QJsonObject();
        binding = {};
        scope->clear();
        changed();
        details->setPlainText(entry.isEmpty() ? QString() : item->text(2) + "\n" + routeText(entry));
        if (!revision.isEmpty() && bindings.contains(id()))
            inspectDelay.start(100);
    }

    void readBookmark()
    {
        // Cursor navigation only reads private map data, never a provider or pane.
        fetch(this, {"map", "inspect", id(), revision}, [this, key = id(), rev = revision](const QJsonObject &data) {
            if (key != id() || rev != revision)
                return;
            const auto value = data["binding"].toObject();
            if (data["revision"] != rev || data["entry"] != entry || !value[bindings[key].toString()].isObject())
                return failed(data, "Private bookmark unavailable. Refresh before using this entry.");
            binding = value;
            details->setPlainText(destinationText(binding) + "\n\n" + routeText(entry));
            controls();
        });
    }

    void previewFile()
    {
        const auto file = path->text().startsWith('/') ? path->text() : QDir::homePath() + '/' + path->text();
        request({"map", "preview", file}, "Checking the candidate and library…", [this, file](const QJsonObject &data) {
            const auto token = data["review"].toString();
            if (token.size() != 64 || !data["entries"].isArray() || !data["added"].isArray())
                return failed(data, "Cannot preview. Check the v1 file and conflicting IDs, then refresh and preview again.");
            const auto count = data["added"].toArray().size();
            confirm("Import additions", QString("%1 to add · %2 unchanged. Review every row. No private bookmarks or permissions are imported.")
                    .arg(count).arg(data["entries"].toArray().size() - count), "Source: " + file,
                    {"map", "import", file, token}, data);
        });
    }

    void review(bool session)
    {
        QStringList args{"map", "review", id(), revision};
        QJsonObject expected;
        if (session) {
            const auto input = scope->toPlainText();
            expected = QJsonDocument::fromJson(input.toUtf8()).object();
            if (expected.isEmpty() || input.contains(QChar::Null)) {
                status->setText("Paste the complete private scope object from Gents sessions.");
                return;
            }
            args << "gents" << current.space << input;
        } else {
            args << "terminal" << current.task << json(current.target);
        }
        request(args + guard, session ? "Checking the exact Gents session…" : "Checking the current pane…",
                [this, args, session, expected](const QJsonObject &data) mutable {
            const auto token = data["review"].toString();
            const auto proposed = data["binding"].toObject(), pane = proposed["terminal"].toObject();
            const auto conversation = proposed["gents"].toObject();
            const bool matches = session ? conversation["space"] == current.space && conversation["scope"] == expected
                : pane["task"] == current.task && pane["target"] == current.target && pane["space"] == current.space;
            if (!matches || token.size() != 64 || data["entry"] != entry ||
                (binding.isEmpty() ? !data["previous"].isNull() : data["previous"] != binding))
                return failed(data, "Cannot verify this match. Refresh and review the exact pane or copy a fresh Gents scope.");
            args[1] = "bind";
            args << token;
            confirm(binding.isEmpty() ? "Save bookmark" : "Replace bookmark",
                    "Store this exact match on this device only. Saving does not focus a pane or continue a conversation.",
                    routeText(entry) + "\n\nProposed destination\n" + destinationText(proposed) +
                        "\n\nPrevious destination\n" + destinationText(binding), args + guard);
        });
    }

    void confirm(const QString &title, const QString &summary, const QString &text, const QStringList &command,
                 const QJsonObject &candidate = {})
    {
        const bool importing = !candidate.isEmpty();
        auto *dialog = new QDialog(this);
        dialog->setObjectName("mapReview");
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setWindowTitle(importing ? "Review Session Map import" : title);
        dialog->resize(importing ? 900 : 680, importing ? 550 : 370);
        auto *box = new QVBoxLayout(dialog);
        box->addWidget(note(summary));
        auto *proof = plain("mapProof", "Review details");
        proof->setPlainText(text);
        if (importing) {
            auto *candidateRows = tree("mapCandidate", "Candidate entries and proposed changes");
            box->addWidget(candidateRows, 3);
            connect(candidateRows, &QTreeWidget::currentItemChanged, proof, [proof, text](QTreeWidgetItem *item) {
                if (item)
                    proof->setPlainText(text + "\n\n" + item->text(2) + ": " + routeText(item->data(0, Qt::UserRole).toJsonObject()));
            });
            fill(candidateRows, candidate);
        }
        box->addWidget(proof, 2);
        auto *bar = new QHBoxLayout;
        bar->addStretch();
        auto *cancel = button("mapCancel", "Cancel");
        auto *approve = button(importing ? "mapImport" : "mapConfirm", title);
        const auto added = candidate["added"].toArray();
        approve->setEnabled(!importing || !added.isEmpty());
        bar->addWidget(cancel);
        bar->addWidget(approve);
        box->addLayout(bar);
        connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
        connect(approve, &QPushButton::clicked, dialog, &QDialog::accept);
        connect(dialog, &QDialog::finished, this, [this, before = generation, command, importing, added](int result) {
            if (result != QDialog::Accepted || before != generation) {
                status->setText("Review closed. No changes made.");
                return;
            }
            writing = true;
            request(command, "Saving on this device…", [this, importing, added](const QJsonObject &data) {
                if (data["revision"].toString().size() != 32 || (importing && data["added"] != added)) {
                    revision.clear();
                    return failed(data, "Change not confirmed. Refresh and review again before retrying.");
                }
                if (importing)
                    load("Imported " + QString::number(added.size()) + " entries. ", added.first().toString());
                else
                    load("Private bookmark updated. ");
            });
        });
        status->setText("Review before saving.");
        dialog->open();
        cancel->setFocus();
    }

    void resolve()
    {
        request(QStringList{"map", "resolve", id(), revision} + guard, "Verifying this exact bookmark…", [this](const QJsonObject &data) {
            if (binding.contains("gents")) {
                const auto result = data["gents"].toObject();
                const auto sessions = result["sessions"].toArray();
                if (sessions.size() == 1 && sessions.first().toObject()["scope"] == binding["gents"].toObject()["scope"]) {
                    status->setText("Exact Gents session verified. No conversation started.");
                    return showGents(this, instance, result, writable);
                }
            } else {
                const auto pane = binding["terminal"].toObject(), location = data["location"].toObject();
                Ticket ticket{location["space"].toString(), location["tab"].toString(), location["task"].toString(),
                              location["target"].toObject(), location["tabRevision"].toString()};
                if (!ticket.tab.isEmpty() && !ticket.revision.isEmpty() && !ticket.pane().isEmpty() &&
                    pane["task"] == ticket.task && pane["space"] == ticket.space && pane["target"] == ticket.target) {
                    auto visit = std::move(jump);
                    accept();
                    return visit(std::move(ticket));
                }
            }
            failed(data, "Unresolved. Bookmark kept. Check the original pane or Gents runtime, refresh, or review a replacement.");
        });
    }

    const QJsonObject instance;
    const QStringList guard;
    const Ticket current;
    const bool writable;
    std::function<void(Ticket)> jump;
    QString revision;
    QJsonObject bindings, entry, binding;
    QTimer inspectDelay;
    quint64 generation = 0;
    bool busy = false, writing = false;
    QLineEdit *path = new QLineEdit;
    QTreeWidget *rows = tree("mapTree", "Session Map library on this device");
    QPlainTextEdit *details = plain("mapDetails", "Portable entry and private bookmark");
    QPlainTextEdit *scope = plain("mapScope", "Private Gents session scope JSON");
    QLabel *status = note();
    QPushButton *browse = button("mapBrowse", "Browse…"), *preview = button("mapPreview", "Preview file…");
    QPushButton *terminal = button("mapTerminal", "Review current pane…"), *gents = button("mapGents", "Review Gents…");
    QPushButton *focus = button("mapFocus", "Focus terminal"), *inspect = button("mapInspect", "Inspect Gents");
    QPushButton *forget = button("mapForget", "Forget bookmark…"), *refresh = button("mapRefresh", "Refresh");
    QPushButton *close = button("mapClose", "Close");
};
} // namespace

void showSessionMap(QWidget *parent, const QJsonObject &instance, const Ticket &current, bool writable,
                    std::function<void(Ticket)> jump)
{
    new SessionMap(parent, instance, current, writable, std::move(jump));
}
