#include "session_map.h"
#include "announce.h"
#include "colors.h"
#include "fetch.h"
#include "visible_choice.h"
#include "map_browser.h"
#include "palette.h"

#include <QDialog>
#include <QFileDialog>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QShortcut>
#include <QTextDocument>
#include <QVBoxLayout>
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
    const auto gents = binding[binding.contains("request") ? "request" : "gents"].toObject();
    if (!gents.isEmpty()) {
        const auto key = gents["entry"].toObject();
        const auto scope = (key.isEmpty() ? gents : key)["scope"].toObject();
        const auto request = key.isEmpty() ? QString() : "Request: " + key["requestId"].toString() +
            " · Created " + key["createdAt"].toString() + "\nDocument: " + key["documentId"].toString() + "\n";
        return request + "Gents session: " + scope["sessionId"].toString() + " · Created " + scope["createdAt"].toString() +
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

class SessionMap final : public QDialog {
public:
    SessionMap(QWidget *parent, const QJsonObject &owner, const Ticket &current, bool writable,
               std::optional<MapReading> returning, std::function<void(MapReading)> jump,
               const LinkedPreview &linked, const ReviewLog &record)
        : QDialog(parent), instance(owner), guard{"--instance", owner["boot"].toString(), owner["keeper"].toString()},
          current(current), writable(writable), jump(std::move(jump)), linked(linked), record(record)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("mapDialog");
        setWindowTitle("Search · Import map");
        // A focused list can have no current row after a refresh.
        deskStyle(this, R"(
            QTreeView, QLineEdit { border: 1px solid palette(mid); background: palette(base); color: palette(text);
                                   selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QLineEdit { padding: 5px; }
            QTreeView:focus, QLineEdit:focus { border-color: palette(bright-text); }
        )");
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
        scope->setPlaceholderText("Paste private Gents session scope or physical request JSON");
        scope->setMaximumHeight(64);
        choose->setToolTip("Inspect a session without copying or replacing a pasted scope. Review before saving.");
        paste->addWidget(choose);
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
        connect(refresh, &QPushButton::clicked, this, [this] { load({}, {}, true); });
        refresh->setToolTip("Refresh the library · F5 in the list or filter");
        auto *reload = new QShortcut(QKeySequence(Qt::Key_F5), rows, refresh, &QPushButton::click);
        reload->setContext(Qt::WidgetWithChildrenShortcut);
        reload->setAutoRepeat(false);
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
        rows->selected = [this](bool reloaded) { select(reloaded); };
        inspectDelay.setSingleShot(true);
        connect(&inspectDelay, &QTimer::timeout, this, &SessionMap::readBookmark);
        activation.bind(preview, [this] { previewFile(); });
        choice.bind(terminal, rows->hint, [this] { review(false, QJsonDocument(this->current.target).toJson(QJsonDocument::Compact)); });
        choice.bind(gents, rows->hint, [this] { review(true, scope->toPlainText().toUtf8()); });
        choice.bind(choose, rows->hint, [this] {
            chooseGentsForMap(this, instance, entry["name"].toString() + " · " + id(),
                [this, before = generation](const QJsonObject &selected) {
                    if (generation != before || !choose->isEnabled()) {
                        status->setText("Entry changed. Choose a session again.");
                        return;
                    }
                    review(true, QJsonDocument(selected).toJson(QJsonDocument::Compact));
                });
        });
        choice.bind(forget, rows->hint, [this] {
            confirm("Forget bookmark", "Remove only this device’s bookmark. The map entry, pane and session stay intact.",
                    routeText(entry) + "\n\nForget this destination\n" + destinationText(binding), {"map", "forget", id(), revision});
        });
        connect(rows->view()->verticalScrollBar(), &QScrollBar::valueChanged, this, [this] { revealedFrom.reset(); });
        activation.bind(focus, [this] {
            auto top = revealedFrom ? *revealedFrom : TreePlace::capture(rows->view());
            if (!choice.review(rows->hint)) {
                revealedFrom = std::move(top);
                return;
            }
            resolve(std::move(top));
        });
        choice.bind(inspect, rows->hint, [this] { resolve({}); });
        open();
        load({}, {}, false, std::move(returning));
    }

private:
    QString id() const { return entry["id"].toString(); }

    void reject() override
    {
        if (!writing)
            QDialog::reject();
    }

    bool event(QEvent *event) override
    {
        // A peer can open and close before the checked destination arrives.
        // A completed write still needs its receipt; a visit can be cancelled.
        if (event->type() == QEvent::WindowBlocked && busy && !writing) ++generation;
        return QDialog::event(event);
    }

    void changed()
    {
        activation.cancel();
        ++generation;
        controls();
    }

    void controls()
    {
        const bool local = !busy && !revision.isEmpty() && entry.value("kind") == "local" &&
            (!bindings.contains(id()) || !binding.isEmpty());
        const bool live = local && !instance.isEmpty();
        // The previous snapshot remains navigable during an explicit refresh.
        // No bookmark action is live until we have a fresh revision.
        rows->setEnabled(!busy || refreshing);
        path->setEnabled(!busy);
        browse->setEnabled(!busy);
        preview->setEnabled(!busy && !path->text().isEmpty() && !path->text().contains(QChar::Null));
        refresh->setEnabled(!busy);
        close->setEnabled(!writing);
        terminal->setEnabled(live && !current.task.isEmpty() && !current.pane().isEmpty());
        scope->setEnabled(live && !current.space.isEmpty());
        choose->setEnabled(scope->isEnabled());
        gents->setEnabled(scope->isEnabled() && !scope->document()->isEmpty());
        forget->setEnabled(local && !binding.isEmpty());
        focus->setEnabled(live && binding.contains("terminal"));
        inspect->setText(binding.contains("request") ? "Check request" : "Inspect Gents");
        inspect->setEnabled(live && (binding.contains("gents") || binding.contains("request")));
    }

    void failed(const QJsonObject &data, const QString &repair)
    {
        const auto refusal = data["refused"].toString();
        if (refusal.contains("stale", Qt::CaseInsensitive) || refusal.startsWith("Session map changed"))
            revision.clear();
        status->setText((refusal.isEmpty() ? QString() : refusal + " · ") + repair);
        controls();
    }

    void request(const QStringList &args, const QString &message, std::function<void(const QJsonObject &)> done,
                 const QByteArray &input = {})
    {
        activation.cancel();
        busy = true;
        controls();
        status->setText(message);
        const bool targeted = !writing && args[1] != "list" && args[1] != "inspect";
        fetch(this, args, [this, targeted, before = generation, done = std::move(done)](const QJsonObject &data) {
            if (!isVisible())
                return;
            busy = false;
            refreshing = false;
            writing = false;
            controls();
            if (targeted && (before != generation || QApplication::activeModalWidget() != this))
                status->setText("Review interrupted. Check the selected entry and try again.");
            else
                done(data);
        }, input);
    }

    void lostSelection(const QString &receipt = {})
    {
        const QString lost = "Previous entry unavailable or hidden. Choose an entry to continue.";
        status->setText(receipt + lost);
        announce(status, lost);
    }

    void resume(const QJsonObject &data, const MapReading &point)
    {
        // Verify the private association before publishing even a temporary
        // selection. A list revision alone would reject unrelated additions.
        const auto key = point.entry["id"].toString();
        const auto show = [this, data, point](const QJsonObject &check) {
            const auto saved = check["binding"].toObject();
            const auto pane = saved["terminal"].toObject();
            const auto &dest = point.destination;
            const bool same = check["revision"] == revision && check["entry"] == point.entry &&
                pane["target"] == dest.target && pane["task"] == dest.task && pane["space"] == dest.space &&
                pane["project"].toString() == point.project;
            rows->restore(data, point, same, QApplication::activeModalWidget() == this);
            if (entry.isEmpty()) return lostSelection();
            inspectDelay.stop();
            describe(saved);
            status->setText("Returned to the bookmark. Focus terminal checks availability again.");
        };
        if (bindings.value(key) != "terminal") return show({});
        request({"map", "inspect", key, revision}, "Checking the saved bookmark…", show);
    }

    void load(const QString &receipt = {}, const QString &selection = {}, bool preserve = false,
              std::optional<MapReading> returning = {})
    {
        const auto selected = selection.isEmpty() ? id() : selection;
        ++visit;
        inspectDelay.stop();
        revision.clear();
        binding = {};
        details->clear();
        if (!preserve) scope->clear();
        refreshing = preserve;
        request({"map", "list"}, preserve ? "Refreshing · Showing the previous list…" : "Reading this device’s map…",
                [this, selected, receipt, preserve, returning = std::move(returning)](const QJsonObject &data) {
            if (!data["entries"].isArray() || !data["bindings"].isObject())
                return failed(data, receipt + "Library unavailable. Check private storage and refresh.");
            revision = data["revision"].toString();
            bindings = data["bindings"].toObject();
            if (returning) return resume(data, *returning);
            // Follow the latest choice, not the row that owned F5 at dispatch.
            const bool hadSelection = preserve ? !entry.isEmpty() : !selected.isEmpty();
            if (preserve) rows->refresh(data);
            else rows->load(data, selected);
            if (hadSelection && entry.isEmpty()) {
                lostSelection(receipt);
            } else {
                status->setText(receipt + (rows->empty() ? "No entries yet. Choose a file to preview."
                    : "Bookmarks are not checked for availability until you ask."));
            }
            if (preserve || QApplication::activeModalWidget() != this) return;
            if (!rows->empty())
                rows->setFocus();
            else
                path->setFocus();
        });
    }

    void select(bool reloaded)
    {
        activation.cancel();
        revealedFrom.reset();
        const auto next = rows->entry();
        if (!reloaded && next == entry) return;
        ++visit;
        inspectDelay.stop();
        if (!refreshing) status->clear();
        if (entry != next) scope->clear();
        entry = next;
        binding = {};
        changed();
        details->setPlainText(entry.isEmpty() ? QString() : rows->state() + "\n" + routeText(entry));
        if (!revision.isEmpty() && bindings.contains(id()))
            inspectDelay.start(100);
    }

    void readBookmark()
    {
        // Cursor navigation only reads private map data, never a provider or pane.
        fetch(this, {"map", "inspect", id(), revision}, [this, key = id(), rev = revision, shown = visit](const QJsonObject &data) {
            if (shown != visit || key != id() || rev != revision)
                return;
            const auto value = data["binding"].toObject();
            if (data["revision"] != rev || data["entry"] != entry || !value[bindings[key].toString()].isObject())
                return failed(data, "Private bookmark unavailable. Refresh before using this entry.");
            describe(value);
        });
    }

    void describe(const QJsonObject &value)
    {
        binding = value;
        details->setPlainText(destinationText(binding) + "\n\n" + routeText(entry));
        controls();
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

    void review(bool native, const QByteArray &input)
    {
        QJsonObject expected;
        if (native) {
            if (input.size() <= 8192) expected = QJsonDocument::fromJson(input).object();
            if (expected.isEmpty() || input.contains('\0')) {
                status->setText("Use a complete Gents scope or request object, up to 8192 bytes.");
                return;
            }
        }
        const bool physical = expected.contains("scope");
        const QString kind = physical ? "request" : native ? "gents" : "terminal";
        QStringList args{"map", "review", id(), revision, kind, native ? current.space : current.task, "--stdin"};
        request(args + guard, physical ? "Checking the exact Gents request…" :
                native ? "Checking the exact Gents session…" : "Checking the current pane…",
                [this, args, native, physical, kind, expected, input](const QJsonObject &data) mutable {
            const auto token = data["review"].toString();
            const auto proposed = data["binding"].toObject(), destination = proposed[kind].toObject();
            const bool matches = proposed.size() == 1 && destination["space"] == current.space &&
                (native ? destination[physical ? "entry" : "scope"] == expected
                        : destination["task"] == current.task && destination["target"] == current.target);
            if (!matches || token.size() != 64 || data["entry"] != entry ||
                (binding.isEmpty() ? !data["previous"].isNull() : data["previous"] != binding))
                return failed(data, "Cannot verify this match. Refresh and choose the exact pane, session or request again.");
            args[1] = "bind";
            args << token;
            confirm(binding.isEmpty() ? "Save bookmark" : "Replace bookmark",
                    "Store this exact match on this device only. Saving does not focus a pane or continue a conversation.",
                    routeText(entry) + "\n\nProposed destination\n" + destinationText(proposed) +
                        "\n\nPrevious destination\n" + destinationText(binding), args + guard, {}, input);
        }, input);
    }

    void confirm(const QString &title, const QString &summary, const QString &text, const QStringList &command,
                 const QJsonObject &candidate = {}, const QByteArray &input = {})
    {
        class Review final : public QDialog {
        public:
            using QDialog::QDialog;
            ButtonActivation approval{this};
        };
        const bool importing = !candidate.isEmpty();
        auto *dialog = new Review(this);
        dialog->setObjectName("mapReview");
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setWindowTitle(importing ? "Review Session Map import" : title);
        dialog->resize(importing ? 900 : 680, importing ? 550 : 370);
        auto *box = new QVBoxLayout(dialog);
        box->addWidget(note(summary));
        auto *proof = plain("mapProof", "Review details");
        proof->setPlainText(text);
        MapBrowser *candidateRows = nullptr;
        if (importing) {
            candidateRows = new MapBrowser("mapCandidate", "Candidate entries and proposed changes");
            box->addWidget(candidateRows, 3);
        }
        box->addWidget(proof, 2);
        auto *bar = new QHBoxLayout;
        bar->addStretch();
        auto *cancel = button("mapCancel", "Cancel");
        auto *approve = button(importing ? "mapImport" : "mapConfirm", title);
        const auto added = candidate["added"].toArray();
        if (candidateRows) {
            candidateRows->selected = [dialog, candidateRows, proof, text, approve, any = !added.isEmpty()](bool) {
                dialog->approval.cancel();
                const auto entry = candidateRows->entry();
                const bool filtered = candidateRows->filtered();
                const auto warning = filtered ? QString("Clear the filter to import. Import applies to all additions.\n") : QString();
                proof->setPlainText(warning + text + (entry.isEmpty() ? QString() :
                    "\n\n" + candidateRows->state() + ": " + routeText(entry)));
                approve->setEnabled(any && !filtered);
            };
            candidateRows->load(candidate);
        }
        bar->addWidget(cancel);
        bar->addWidget(approve);
        box->addLayout(bar);
        connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
        connect(dialog, &QDialog::finished, this, [this] { status->setText("Review closed. No changes made."); });
        dialog->approval.bind(approve, [this, dialog, before = generation, command, importing, added, input] {
            if (!acceptLayer(dialog, this) || before != generation) return;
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
            }, input);
        });
        status->setText("Review before saving.");
        dialog->open();
        cancel->setFocus();
    }

    void resolve(TreePlace top)
    {
        request(QStringList{"map", "resolve", id(), revision} + guard, "Verifying this exact bookmark…",
                [this, top = std::move(top)](const QJsonObject &data) mutable {
            if (binding.contains("request")) {
                const auto destination = binding["request"].toObject();
                if (data["request"] == destination && showGentsBookmark(this, instance, destination["entry"].toObject(),
                        data["status"].toObject(), destinationText(binding) + "\n\n" + routeText(entry))) {
                    status->setText("Exact Gents request verified. No message opened.");
                    return;
                }
            } else if (binding.contains("gents")) {
                const auto result = data["gents"].toObject();
                const auto sessions = result["sessions"].toArray();
                if (result["exact"].toBool() && sessions.size() == 1 &&
                    sessions.first().toObject()["scope"] == binding["gents"].toObject()["scope"]) {
                    status->setText("Exact Gents session verified. No conversation started.");
                    return showGents(this, instance, result, writable, nullptr, linked, record);
                }
            } else {
                const auto pane = binding["terminal"].toObject(), location = data["location"].toObject();
                Ticket ticket{location["space"].toString(), location["tab"].toString(), location["task"].toString(),
                              location["target"].toObject(), location["tabRevision"].toString()};
                if (!ticket.tab.isEmpty() && !ticket.revision.isEmpty() && !ticket.pane().isEmpty() &&
                    pane["task"] == ticket.task && pane["space"] == ticket.space && pane["target"] == ticket.target) {
                    const auto checked = generation;
                    auto point = rows->reading(std::move(ticket), pane["project"].toString(), std::move(top));
                    if (acceptLayer(this) && checked == generation) jump(std::move(point));
                    return;
                }
            }
            failed(data, "Unresolved. Bookmark kept. Check the original pane or Gents runtime, refresh, or review a replacement.");
        });
    }

    const QJsonObject instance;
    const QStringList guard;
    const Ticket current;
    const bool writable;
    std::function<void(MapReading)> jump;
    const LinkedPreview linked;
    const ReviewLog record;
    QString revision;
    QJsonObject bindings, entry, binding;
    QTimer inspectDelay;
    ButtonActivation activation{this};
    quint64 generation = 0, visit = 0;
    bool busy = false, writing = false, refreshing = false;
    QLineEdit *path = new QLineEdit;
    MapBrowser *rows = new MapBrowser("mapTree", "Session Map library on this device");
    VisibleChoice choice{rows->view(), activation};
    std::optional<TreePlace> revealedFrom;
    QPlainTextEdit *details = plain("mapDetails", "Portable entry and private bookmark");
    QPlainTextEdit *scope = plain("mapScope", "Private Gents session scope or request JSON");
    QLabel *status = note();
    QPushButton *browse = button("mapBrowse", "Browse…"), *preview = button("mapPreview", "Preview file…");
    QPushButton *terminal = button("mapTerminal", "Review current pane…"), *gents = button("mapGents", "Review Gents…");
    QPushButton *choose = button("mapChooseGents", "Choose Gents session…");
    QPushButton *focus = button("mapFocus", "Focus terminal"), *inspect = button("mapInspect", "Inspect Gents");
    QPushButton *forget = button("mapForget", "Forget bookmark…"), *refresh = button("mapRefresh", "Refresh");
    QPushButton *close = button("mapClose", "Close");
};
} // namespace

void showSessionMap(QWidget *parent, const QJsonObject &instance, const Ticket &current, bool writable,
                    std::optional<MapReading> returning, std::function<void(MapReading)> jump,
                    const LinkedPreview &linked, const ReviewLog &record)
{
    new SessionMap(parent, instance, current, writable, std::move(returning), std::move(jump), linked, record);
}
