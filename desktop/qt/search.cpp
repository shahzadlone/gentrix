#include "announce.h"
#include "boot_clock.h"
#include "colors.h"
#include "search.h"

#include "address_review.h"
#include "filtered_tree.h"
#include "viewer_picker.h"
#include "fetch.h"
#include "find.h"
#include "output_search.h"
#include "palette.h"
#include "pane_paths.h"
#include "preview_find.h"
#include "reader_rectangle.h"
#include "recovery.h"
#include "saved_output.h"
#include "scan_tabs.h"
#include "search_projects.h"
#include "scratch_promotion.h"
#include "keys.h"
#include "leader_result.h"
#include "local_field.h"
#include "visible_choice.h"
#include "memory_strip.h"
#include "visible_message.h"
#include "quoted_literal.h"
#include <QApplication>
#include <QClipboard>
#include <QComboBox>
#include <QDialog>
#include <QFontDatabase>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMenu>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRegularExpression>
#include <QResizeEvent>
#include <QShortcut>
#include <QSignalBlocker>
#include <QScrollBar>
#include <QSet>
#include <QTextBlock>
#include <QSysInfo>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <optional>
#include <tuple>
#include <utility>

std::optional<DestinationAddress> DestinationAddress::parse(const QString &trimmed)
{
    const auto colon = trimmed.indexOf(':');
    if (colon >= 0) {
        const auto field = trimmed.left(colon).toLower();
        if (field == "task" || field == "pane" || field == "run" || field == "tab" || field == "space" || field == "project")
            return DestinationAddress{field, trimmed.mid(colon + 1).trimmed()};
    } else if (destinationId(trimmed)) {
        return DestinationAddress{{}, trimmed};
    }
    return std::nullopt;
}

bool DestinationAddress::matchesId(QLatin1String kind, const QString &id) const
{
    return field.isEmpty() ? !id.compare(value, Qt::CaseInsensitive) :
           field == kind && !id.isEmpty() && id.startsWith(value, Qt::CaseInsensitive);
}

bool DestinationAddress::matchesProject(const QString &id) const
{
    return matchesId(QLatin1String("project"), id);
}

bool DestinationAddress::matches(const QJsonObject &record) const
{
    if (!field.isEmpty()) {
        const auto id = (field == "run" || field == "pane" ? record["target"].toObject().value(field) : record.value(field)).toString();
        return !id.isEmpty() && id.startsWith(value, Qt::CaseInsensitive);
    }
    const auto target = record["target"].toObject();
    const auto exact = [this](const QJsonValue &id) { return !id.toString().compare(value, Qt::CaseInsensitive); };
    return exact(record["task"]) || exact(target["pane"]) || exact(target["run"]) || exact(record["tab"]) ||
           exact(record["space"]) || exact(record["project"]);
}

SearchFilter::QueryRange SearchFilter::QueryRange::capture(const QLineEdit *query)
{
    const int caret = query->cursorPosition();
    if (!query->hasSelectedText()) return {caret, caret};
    const int start = query->selectionStart();
    return {caret == start ? query->selectionEnd() : start, caret};
}

void SearchFilter::QueryRange::restore(QLineEdit *query) const
{
    if (anchor == caret) query->setCursorPosition(caret);
    else query->setSelection(anchor, caret - anchor);
}

namespace {

// Keep raw paths only with the explicit sample. Rows and their accessible
// descriptions identify the matching roles; render paths only in the preview.
struct FolderSample {
    QJsonObject data;
    enum Role { Starting = 1, Original = 2, Foreground = 4 };
    int roles = 0;

    int match(const QString &query, QStringList &names)
    {
        roles = 0;
        int best = 4;
        const auto consider = [&](Role role, const QString &name, const QString &path) {
            if (path.isEmpty()) return;
            const auto at = path.indexOf(query);
            if (at < 0) return;
            roles |= role;
            names << name;
            best = qMin(best, query.isEmpty() ? 0 : at ? 3 : query.size() == path.size() ? 1 : 2);
        };
        consider(Starting, "Starting", data["starting"].toString());
        consider(Original, "Original", data["leader"].toObject()["cwd"].toString());
        consider(Foreground, "Foreground", data["foreground"].toObject()["cwd"].toString());
        return best;
    }

    QString preview() const
    {
        QString text;
        if (roles & Starting) text += "\nStarting folder: " + quotedLiteral(data["starting"]);
        if (data.contains("operation"))
            text += "\nScratch · " + data["operation"].toString() + " · At launch, not a current folder check";
        const auto process = [&](const QString &label, const QJsonObject &row) {
            text += "\n" + label + " · PID " + QString::number(row["pid"].toInteger()) + ": " + quotedLiteral(row["cwd"]);
        };
        if (roles & Original) process("Original process", data["leader"].toObject());
        if (roles & Foreground) process("Foreground group leader", data["foreground"].toObject());
        return text;
    }
};

// Not a project ID. A missing root name still belongs to its saved project.
constexpr auto unboundProject = "unbound";

// Sorting must not use the previous query's ordering to break a tie.
class Destination final : public QTreeWidgetItem {
public:
    Destination(QTreeWidget *tree, const QJsonObject &record, const QList<Ticket> &recent, const WindowNames &names,
                const QString &machine, const QString &route = {})
        : QTreeWidgetItem(tree), record(record), route(route), ordinal(tree->topLevelItemCount() - 1)
    {
        const auto target = record["target"].toObject();
        const auto task = record["task"].toString();
        const auto tab = record["tab"].toString();
        const auto pane = target["pane"].toString();
        const auto space = record["spaceName"].toString();
        const bool empty = task.isEmpty();
        setData(0, Qt::UserRole, empty ? "space:" + record["space"].toString() : task);
        const auto purpose = empty ? QString() : record["purpose"].toString("Terminal");
        placement = empty ? "Empty" : record["ended"].toBool() ? "Ended" : record["parked"].toBool() ? "Parked" : "Open";
        setText(0, empty ? "Space" : purpose);
        setText(1, space);
        setText(2, tab.left(10));
        setText(3, paneColumn());
        setText(4, placement + ownerNotice());
        ids.append(record["space"].toString());
        if (!empty)
            ids.append(QStringList{task, tab, pane, target["run"].toString(), record["project"].toString()});
        fields = {purpose, space, record["root"].toString(), "Local", machine};
        fixed = names.tabs.value(tab);
        if (const auto *report = names.report(target)) {
            reported = report->title;
            alias = report->alias;
            if (!alias.isEmpty()) fields.append(alias);
        }
        if (!fixed.isEmpty()) fields.append(fixed);
        if (!reported.isEmpty()) fields.append(reported);
        setText(5, windowName());
        // Placement may change. Never hand a visit to another occupant.
        for (const auto &visit : recent) {
            if (visit.task == task && visit.target == target) {
                visited = true;
                break;
            }
            ++recency;
        }
    }

    void setProcesses(const QJsonObject &group)
    {
        programs.clear();
        foreground.clear();
        processPreview.clear();
        setText(6, {});
        if (group.isEmpty() || group["target"] != record["target"])
            return;
        const auto front = group["foreground"];
        for (const auto &value : group["processes"].toArray()) {
            const auto p = value.toObject();
            const auto name = p["executable"].toString();
            const auto id = p["pid"].toInt();
            const auto label = (name.isEmpty() ? QString("Unknown") : name) + " · PID " + QString::number(id);
            if (front.isDouble() && p["group"] == front)
                foreground.append(label);
            programs.append(Program{uint(id), name, label});
        }
    }

    QString windowName() const
    {
        if (!alias.isEmpty()) return "Pane · " + alias + (fixed.isEmpty() ? QString() : " · Tab · " + fixed);
        if (!fixed.isEmpty()) return "Tab · " + fixed;
        return reported.isEmpty() ? QString() : "App · " + reported;
    }

    QString ownerNotice() const
    {
        return record["ownerUnavailable"].toBool() ? QString(" · Owner unavailable") : QString();
    }

    QString paneColumn() const
    {
        const auto id = record["target"].toObject()["pane"].toString().left(10);
        return route.isEmpty() ? id : route + " · " + id;
    }

    QString address() const
    {
        const auto task = "task:" + record["task"].toString() + " · Pane " + record["target"].toObject()["pane"].toString() + ownerNotice();
        return route.isEmpty() ? task : "Docked: " + route + " · " + task;
    }

    QString position() const
    {
        return QString("Result %1 of %2").arg(number).arg(total);
    }

    // Built on demand: filtering, sorting and grouping can each change the
    // visible rank. A tab header never identifies its first child as chosen.
    QVariant data(int column, int role) const override
    {
        if (column == 9 && role == Qt::DisplayRole && number > 0 && number <= 9) return number;
        if (role != Qt::AccessibleDescriptionRole || column != 0)
            return QTreeWidgetItem::data(column, role);
        if (!number || isHidden()) return {};
        auto info = position() + " · Local · " + text(1) + " · " + text(4) + " · Space " + record["space"].toString();
        if (record["task"].isString()) {
            info += " · Tab " + record["tab"].toString();
            if (members.isEmpty()) {
                info += " · " + address();
                if (activeQuestions >= 0) info += QString(" · Active Gents questions at check: %1").arg(activeQuestions);
                if (!alias.isEmpty()) info += " · Pane alias: " + alias;
                if (!treeWidget()->isColumnHidden(6) && !text(6).isEmpty())
                    info += " · Process at check: " + text(6);
                if (!treeWidget()->isColumnHidden(7)) {
                    if (folders.roles) info += " · Matched folders: " + text(7);
                    else if (inclusion.isString()) info += " · Project HEAD at check: " + text(7);
                    else if (inclusion.isObject()) info += " · Reported block · Unverified";
                    else if (inclusion.isNull()) info += " · In selected space · Reports not checked";
                    else if (!readers.isEmpty()) info += " · Read-only viewers: " + text(7);
                }
            } else info += QString(" · Matching panes: %1").arg(members.size());
        }
        return info;
    }

    int number = 0, total = 0;
    int activeQuestions = -1;

    QString paneLabel() const
    {
        return paneColumn() + " · " + fields.first() + (alias.isEmpty() ? QString() : " · " + alias) +
               (reported.isEmpty() ? QString() : " · " + reported) + ownerNotice();
    }

    // Project only the matching occupants. The header is never a new
    // authority: every preview and action still uses an original pane row.
    void showTab()
    {
        setData(0, Qt::UserRole, "tab:" + record["tab"].toString());
        const auto title = alias.isEmpty() ? reported : alias;
        setText(0, !fixed.isEmpty() ? fixed : members.size() == 1 && !title.isEmpty() ? title : fields.first());
        setText(3, QString::number(members.size()));
        setText(5, fields[2].isEmpty() ? record["project"].toString() : fields[2]);
        int lost = 0;
        for (const auto *other : std::as_const(members)) {
            if (other->record["project"] != record["project"]) setText(5, "Multiple projects");
            if (fixed.isEmpty() && other->fields.first() != fields.first()) setText(0, "Terminal");
            lost += other->record["ownerUnavailable"].toBool();
        }
        if (lost) setText(4, placement + QString(" · %1 unavailable").arg(lost));
    }

    enum class MatchBy { Text, Names, Purpose, Viewer };

    bool inProject(const QString &id) const
    {
        return id.isEmpty() || (id == unboundProject ? record["project"].isNull() : record["project"] == id);
    }

    void filter(const SearchFilter &scope, MatchBy by, const QStringList &words, const std::optional<DestinationAddress> &address)
    {
        constexpr int missing = 6;
        score = missing;
        viewer = 0;
        const auto task = record["task"].toString();
        if (!members.isEmpty()) {
            members.clear();
            setData(0, Qt::UserRole, task);
            setText(0, fields.first());
            setText(3, paneColumn());
            setText(4, placement + ownerNotice());
            setText(5, windowName());
        }
        grouping = scope.kind == SearchFilter::Tabs;
        attentionRank = activeQuestions > 0 ? 0 : scope.kind == SearchFilter::Tasks && inclusion.isObject() ? 1 : 2;
        const bool outside = scope.kind == SearchFilter::SpaceOrBlocked;
        if ((outside ? inclusion.isUndefined() : !scope.space.isEmpty() && record["space"] != scope.space) ||
            !inProject(scope.switchProject) || !SearchFilter::includesProject(scope.projects, record) ||
            (scope.kind == SearchFilter::Branches && !inclusion.isString()) ||
            (!scope.state.isEmpty() && placement != scope.state) ||
            (scope.kind == SearchFilter::Empty && !task.isEmpty()) ||
            (scope.kind == SearchFilter::Recent && !visited) ||
            (scope.kind == SearchFilter::Viewers && readers.isEmpty()) ||
            ((scope.kind == SearchFilter::Tasks || grouping) && task.isEmpty())) {
            setHidden(true);
            return;
        }
        const auto &query = scope.query;
        if (scope.kind == SearchFilter::Scratch) {
            if (!folders.data.isEmpty()) {
                const auto &path = folders.data["starting"].toString();
                const auto at = path.indexOf(query);
                if (at >= 0) score = query.isEmpty() ? 0 : at ? 3 : query.size() == path.size() ? 1 : 2;
                else if (fields[4].contains(query, Qt::CaseInsensitive) || fields[0].contains(query, Qt::CaseInsensitive) ||
                         fixed.contains(query, Qt::CaseInsensitive) || record["task"].toString().startsWith(query, Qt::CaseInsensitive))
                    score = 4;
                folders.roles = FolderSample::Starting;
                setText(7, "Scratch · " + fields[4]);
            }
        } else if (scope.kind == SearchFilter::Folders) {
            QStringList roles;
            if (!folders.data.isEmpty()) {
                const auto rank = folders.match(query, roles);
                if (folders.roles) score = rank;
            }
            setText(7, roles.join(", "));
        } else if (scope.kind == SearchFilter::Processes) {
            matchProcesses(query);
        } else if (by == MatchBy::Viewer) {
            for (const auto &reader : std::as_const(readers)) {
                if (query != QString::number(reader.number)) continue;
                viewer = reader.number;
                score = 0;
                break;
            }
        } else if (address) {
            if (address->matches(record)) score = 0;
        } else if (by == MatchBy::Purpose) {
            if (!query.isEmpty() && record["purpose"] == query) score = 0;
        } else if (scope.kind == SearchFilter::Branches) {
            const auto branch = inclusion.toString();
            const auto at = branch.indexOf(query, 0, Qt::CaseInsensitive);
            if (at >= 0) score = query.isEmpty() ? 0 : at ? 3 : branch.size() == query.size() ? 1 : 2;
        } else if (query.isEmpty())
            score = 0;
        else if (!fields[0].compare(query, Qt::CaseInsensitive) || !fixed.compare(query, Qt::CaseInsensitive) ||
                 !alias.compare(query, Qt::CaseInsensitive))
            score = 1;
        else if (!fields[1].compare(query, Qt::CaseInsensitive) || !fields[2].compare(query, Qt::CaseInsensitive) ||
                 !reported.compare(query, Qt::CaseInsensitive))
            score = 2;
        else {
            for (const auto *list : {&fields, &ids}) {
                if (list == &ids && by == MatchBy::Names) break;
                for (const auto &field : *list) {
                    const auto at = field.indexOf(query, 0, Qt::CaseInsensitive);
                    if (at >= 0)
                        score = qMin(score, at == 0 ? 3 : 4);
                }
            }
            // Never pool fields across siblings, even in All tabs. A word
            // has to occur intact in a name or path, not in pieces of IDs.
            if (score == missing && words.size() >= 2 && words.size() <= 32) {
                score = 5;
                for (const auto &word : words) {
                    bool found = false;
                    for (const auto &field : std::as_const(fields)) {
                        if (field.contains(word, Qt::CaseInsensitive)) {
                            found = true;
                            break;
                        }
                    }
                    if (!found) { score = missing; break; }
                }
            }
        }
        setHidden(score == missing);
    }

    bool operator<(const QTreeWidgetItem &item) const override
    {
        const auto &other = static_cast<const Destination &>(item);
        if (grouping)
            return std::tie(score, fields[1], fields[2], recency, ordinal) <
                   std::tie(other.score, other.fields[1], other.fields[2], other.recency, other.ordinal);
        return std::tie(score, attentionRank, recency, ordinal) < std::tie(other.score, other.attentionRank, other.recency, other.ordinal);
    }

    bool inPlacement(const QString &space, const QString &state, const QString &tab) const
    {
        return (space.isEmpty() || record["space"] == space) && (state.isEmpty() || placement == state) &&
               (tab.isEmpty() || record["tab"] == tab);
    }

    const QJsonObject record;
    const QString route;
    QString fixed, reported, alias, processPreview;
    FolderSample folders;
    // Undefined: excluded. Null: included by space. Object: blocked claim. String: branch hint.
    QJsonValue inclusion{QJsonValue::Undefined};
    QList<Destination *> members;
    QList<OpenViewer> readers;
    quint64 viewer = 0;

private:
    struct Program {
        uint pid;
        QString name, label;
    };
    QList<Program> programs;
    QStringList foreground;

    void matchProcesses(const QString &query)
    {
        const auto pid = query.toUInt();
        QStringList matches;
        for (const auto &[id, name, label] : std::as_const(programs)) {
            const auto at = name.indexOf(query, 0, Qt::CaseInsensitive);
            const int rank = query.isEmpty() || id == pid ? 0 :
                at < 0 ? 5 : at > 0 ? 3 : name.size() == query.size() ? 1 : 2;
            if (rank == 5)
                continue;
            if (rank < score)
                matches.prepend(label);
            else
                matches.append(label);
            score = qMin(score, rank);
        }
        if (matches.isEmpty())
            return;
        setText(6, matches.first());
        processPreview = "\nForeground: " + (foreground.isEmpty() ? QString("Not observed") : foreground.join(", ")) +
                         "\nMatched: " + matches.join(", ");
    }

    QStringList ids, fields;
    QString placement;
    int ordinal, recency = 0, score = 0, attentionRank = 2;
    bool grouping = false, visited = false;
};

class Destinations final : public FilteredTree {
public:
    Destinations()
    {
        setObjectName("searchResults");
        setAccessibleName("Task destinations");
        setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
        setHeaderLabels({"Purpose", "Space", "Tab", "Pane", "State", "Window name", "Process", "Included for"});
        setRootIsDecorated(false);
        setUniformRowHeights(true);
        header()->setSectionResizeMode(QHeaderView::Stretch);
        setColumnHidden(6, true);
        setColumnHidden(7, true);
    }

    QString apply(SearchFilter scope, const Ticket *origin = nullptr, QString ambiguity = {})
    {
        using MatchBy = Destination::MatchBy;
        auto by = MatchBy::Text;
        std::optional<DestinationAddress> address;
        QStringList words;
        const bool literal = scope.kind == SearchFilter::Processes || SearchFilter::privateFolders(scope.kind);
        if (!literal) {
            if (scope.kind == SearchFilter::Viewers && scope.query.startsWith("viewer:", Qt::CaseInsensitive)) {
                by = MatchBy::Viewer;
                scope.query = scope.query.mid(7).trimmed();
            } else if (scope.query.startsWith("label:", Qt::CaseInsensitive)) {
                by = MatchBy::Purpose;
                scope.query.remove(0, 6);
            } else if (scope.query.startsWith("name:", Qt::CaseInsensitive)) {
                by = MatchBy::Names;
                scope.query.remove(0, 5);
            } else {
                address = DestinationAddress::parse(scope.query);
            }
            if (!address && by != MatchBy::Purpose && by != MatchBy::Viewer) words = scope.query.simplified().split(' ', Qt::SkipEmptyParts);
        }
        const QSignalBlocker blocker(this);
        Destination *match = nullptr;
        const bool checkNames = !scope.query.isEmpty() && !address && by != MatchBy::Purpose && by != MatchBy::Viewer &&
                                !literal && scope.kind != SearchFilter::Branches;
        int matches = 0, named = 0;
        for (int i = 0; i < topLevelItemCount(); ++i) {
            auto *entry = static_cast<Destination *>(topLevelItem(i));
            entry->number = 0;
            entry->filter(scope, by, words, address);
            if (entry->isHidden()) continue;
            ++matches;
            if (checkNames && (!entry->alias.compare(scope.query, Qt::CaseInsensitive) ||
                               !entry->fixed.compare(scope.query, Qt::CaseInsensitive))) ++named;
            const auto &r = entry->record;
            if (origin && r["space"] == origin->space && r["tab"].toString() == origin->tab &&
                r["task"].toString() == origin->task && r["target"].toObject() == origin->target)
                match = entry;
        }
        // A single tab row can hide several matching destinations. Never
        // take its first child as an implicit choice for a shared address.
        if (ambiguity.isEmpty() && address && matches > 1)
            ambiguity = QString("This address matches %1 destinations here. Select a result or narrow the search.").arg(matches);
        if (named > 1)
            ambiguity = QString("This window name matches %1 destinations here. Select a result or enter a task ID.").arg(named);
        sortItems(0, Qt::AscendingOrder);
        if (scope.kind == SearchFilter::Tabs) {
            QHash<QString, Destination *> groups;
            for (int i = 0; i < topLevelItemCount(); ++i) {
                auto *entry = static_cast<Destination *>(topLevelItem(i));
                if (entry->isHidden()) continue;
                auto *&head = groups[entry->record["tab"].toString()];
                if (!head) head = entry;
                else {
                    entry->setHidden(true);
                    --matches;
                }
                head->members.append(entry);
                if (match == entry) match = head;
            }
            for (auto *head : std::as_const(groups)) head->showTab();
        }
        for (int i = 0, number = 0; number < matches && i < topLevelItemCount(); ++i) {
            auto *entry = static_cast<Destination *>(topLevelItem(i));
            if (entry->isHidden()) continue;
            entry->number = ++number;
            entry->total = matches;
        }
        publishOrder();
        // Neither a branch nor a folder uniquely identifies a task.
        auto *first = topLevelItem(0);
        const bool shared = scope.kind == SearchFilter::Branches || SearchFilter::privateFolders(scope.kind);
        const bool chooseFirst = ambiguity.isEmpty() && (!shared || matches < 2);
        setCurrentItem(origin ? match : chooseFirst && first && !first->isHidden() ? first : nullptr, 0,
                       QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        return ambiguity;
    }
};

QString targetJson(const Ticket &ticket)
{
    return QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact));
}

// Keep private paths out of the resource sample, search preview and announcements.
class TaskFolders final : public QDialog {
public:
    TaskFolders(QWidget *parent, const Ticket &ticket) : QDialog(parent), ticket(ticket)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("taskFolders");
        setWindowTitle("Task folders · Read only");
        resize(760, 390);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QLabel("Local · " + QSysInfo::machineHostName() + " · task:" + ticket.task +
                                 "\nPane: " + ticket.pane() + " · Run: " + ticket.target["run"].toString());
        scope->setObjectName("folderScope");
        scope->setTextFormat(Qt::PlainText);
        scope->setWordWrap(true);
        scope->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(scope);
        paths->setObjectName("taskFolderPaths");
        paths->setAccessibleName("Private task folders, read only");
        paths->setReadOnly(true);
        paths->setTabChangesFocus(true);
        paths->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        box->addWidget(paths, 1);
        auto *note = new QLabel("The starting folder is not a current location. Process folders can change after this check. "
                                "Other members of a pipeline may use different folders.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *actions = new QHBoxLayout;
        actions->addStretch();
        refresh->setObjectName("refreshFolders");
        refresh->setAutoDefault(false);
        actions->addWidget(refresh);
        auto *close = new QPushButton("Close");
        close->setDefault(true);
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(this, &QDialog::finished, paths, &QPlainTextEdit::clear);
        activation.bind(refresh, [this] { read(); });
        open();
        close->setFocus();
        read();
    }

private:
    static QString observation(const QJsonObject &process, bool foreground)
    {
        const auto state = process["state"];
        if (state == "exited") return foreground ? "Unavailable · Original process exited" : "Exited";
        if (foreground && state == "same") return "Same as original process";
        const auto pid = process["pid"].toInteger();
        if (state != "observed" || pid <= 0 || !process["cwd"].toString().startsWith('/'))
            return "Folder unavailable";
        return "PID " + QString::number(pid) + " · Observed\n" + quotedLiteral(process["cwd"]);
    }

    void read()
    {
        refresh->setEnabled(false);
        paths->setPlainText("Checking folders for the original task…");
        fetch(this, {"jobs", "task:" + ticket.task, "--folders", "--target", targetJson(ticket)},
              [this](const QJsonObject &data) {
            if (!isVisible()) return;
            refresh->setEnabled(true);
            if (data["task"] != ticket.task || data["target"] != ticket.target || !data["starting"].toString().startsWith('/')) {
                paths->setPlainText("No verified folders. The task changed, the desk is offline or this keeper lacks folder reporting.");
                return;
            }
            paths->setPlainText("Starting folder · Requested at launch\n" + quotedLiteral(data["starting"]) +
                                "\n\nOriginal process · " + observation(data["leader"].toObject(), false) +
                                "\n\nForeground group leader · " + observation(data["foreground"].toObject(), true));
        });
    }

    const Ticket ticket;
    QPlainTextEdit *paths = new QPlainTextEdit;
    QPushButton *refresh = new QPushButton("Refresh");
    ButtonActivation activation{this};
};

// Each refresh is an explicit, one-shot observation of this exact occupant.
class Resources final : public QDialog {
public:
    Resources(QWidget *parent, Ticket ticket) : QDialog(parent), ticket(std::move(ticket))
    {
        setObjectName("taskResources");
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Resources · Local · " + QSysInfo::machineHostName());
        resize(840, 580);
        auto *box = new QVBoxLayout(this);
        auto *scope = new QLabel("task:" + this->ticket.task + "\nPane: " + this->ticket.pane() +
                                 " · Run: " + this->ticket.target["run"].toString());
        scope->setObjectName("resourceScope");
        scope->setWordWrap(true);
        scope->setTextFormat(Qt::PlainText);
        scope->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(scope);
        box->addWidget(memory);
        summary->setObjectName("resourceSummary");
        summary->setWordWrap(true);
        box->addWidget(summary);
        retention->setObjectName("resourceRetention");
        retention->setWordWrap(true);
        retention->setTextFormat(Qt::PlainText);
        box->addWidget(retention);
        auto *cache = new QHBoxLayout;
        releaseNote->setObjectName("releaseNote");
        releaseNote->setWordWrap(true);
        cache->addWidget(releaseNote, 1);
        release->setObjectName("releaseViewport");
        release->setAutoDefault(false);
        cache->addWidget(release);
        box->addLayout(cache);
        rows->setObjectName("resourceRows");
        rows->setAccessibleName("Observed processes on this machine");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Program", "PID", "Parent", "Group", "State", "CPU time", "RSS (est.)"});
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        box->addWidget(rows, 1);
        auto *note = new QLabel("CPU time is cumulative per process, not load. Resident memory includes shared pages. "
                                "The walk can miss short-lived or detached processes.");
        note->setWordWrap(true);
        box->addWidget(note);
        auto *footer = new QHBoxLayout;
        age->setObjectName("sampleAge");
        footer->addWidget(age, 1);
        auto *folders = new QPushButton("Inspect folders…");
        folders->setObjectName("inspectTaskFolders");
        folders->setToolTip("Read this task’s private starting folder and observed process folders on this machine.");
        folders->setAutoDefault(false);
        footer->addWidget(folders);
        activation.bind(folders, [this, folders] {
            auto *review = new TaskFolders(this, this->ticket);
            connect(review, &QDialog::finished, folders, [folders] {
                if (folders->isVisible() && folders->isEnabled()) folders->setFocus();
            });
        });
        refresh->setObjectName("refreshResources");
        refresh->setAutoDefault(false);
        footer->addWidget(refresh);
        auto *close = new QPushButton("Close");
        footer->addWidget(close);
        box->addLayout(footer);
        connect(close, &QPushButton::clicked, this, &QDialog::accept);
        connect(refresh, &QPushButton::clicked, this, &Resources::read);
        activation.bind(release, [this] { releaseCache(); });
        connect(&timer, &QTimer::timeout, this, &Resources::updateAge);
        open();
        read();
    }

private:
    void releaseCache()
    {
        release->setEnabled(false);
        refresh->setEnabled(false);
        releaseNote->setText("Releasing the sampled viewport cache…");
        fetch(this, {"release-cache", "task:" + ticket.task, cachedFrame, evictions, "--target", targetJson(ticket)},
              [this](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto pin = data["pin"].toObject();
            if (pin["target"] == ticket.target && pin["cachedFrame"] == cachedFrame && pin["evictions"] == evictions &&
                data["encodedBytes"].toInt() == encodedBytes) {
                releaseNote->setText(QString("Released %1 encoded bytes from the keeper cache. A viewer can rebuild it. Refresh to inspect again.")
                                     .arg(encodedBytes));
            } else if (data["refused"] == "stale") {
                releaseNote->setText("The task or cache changed. Nothing released by this request. Refresh to inspect again.");
            } else if (data["refused"].isString()) {
                releaseNote->setText("Release refused. Refresh to inspect the original task.");
            } else {
                releaseNote->setText("Release not confirmed. Refresh to inspect the cache; the request was not repeated.");
            }
        });
    }

    void sampleReceived()
    {
        if (--pending == 0) {
            refresh->setEnabled(true);
            release->setEnabled(!cachedFrame.isEmpty());
        }
    }

    void read()
    {
        activation.cancel();
        refresh->setEnabled(false);
        release->setEnabled(false);
        release->hide();
        releaseNote->clear();
        cachedFrame.clear();
        timer.stop();
        age->clear();
        rows->clear();
        summary->setText("Sampling the original task…");
        const auto pin = targetJson(ticket);
        retention->setText("Reading terminal retention…");
        pending = 3;
        memory->reset();
        const auto instance = ticket.target["instance"].toObject();
        fetch(this, {"memory", "task:" + ticket.task, "--target", pin, "--instance", instance["boot"].toString(),
                     instance["keeper"].toString()}, [this](const QJsonObject &data) {
            memory->display(data);
            sampleReceived();
        });
        fetch(this, {"retention", "task:" + ticket.task, "--actions", "--target", pin}, [this](const QJsonObject &data) {
            if (data["target"] != ticket.target || !data["frame"].isString() || !data["historyRows"].isDouble()) {
                retention->setText("Terminal retention unavailable for this task or keeper.");
                sampleReceived();
                return;
            }
            QString text = "Terminal frame " + data["frame"].toString() + " · Parsed " + data["parsed"].toString() + " bytes";
            text += data["alternate"].toBool() ? " · Alternate screen · Primary scrollback hidden" :
                    QString(" · %1 retained rows").arg(data["historyRows"].toInt());
            if (data["historyGap"].toBool())
                text += " · Earlier history lost";
            if (data["replyGap"].toBool())
                text += " · Reply gap";
            encodedBytes = data["encodedBytes"].toInt();
            evictions = data["evictions"].toString();
            if (data["cachedFrame"].isString()) {
                text += QString("\nViewport cache at sample: %1 encoded bytes at frame %2").arg(encodedBytes).arg(data["cachedFrame"].toString());
                if (data["releaseSupported"].toBool() && encodedBytes > 0 && !evictions.isEmpty()) {
                    cachedFrame = data["cachedFrame"].toString();
                    release->show();
                    releaseNote->setText("Only cached rows and images. Viewers may repaint. The job, history and input are unchanged.");
                }
            } else {
                text += "\nViewport cache: empty at sample";
            }
            text += QString(" · Released after %1 s idle · Evictions: %2")
                        .arg(data["coldAfterMs"].toInt() / 1000).arg(data["evictions"].toString());
            retention->setText(text);
            sampleReceived();
        });
        fetch(this, {"jobs", "task:" + ticket.task, "--resources", "--target", pin},
              [this](const QJsonObject &data) {
            sampleReceived();
            const auto status = data["status"].toObject();
            const auto sample = data["sample"].toObject();
            const auto hz = sample["ticksPerSecond"].toInt(), page = sample["pageBytes"].toInt();
            bool startOk, endOk;
            const auto start = sample["startMs"].toString().toULongLong(&startOk);
            end = sample["endMs"].toString().toULongLong(&endOk);
            if (status["target"] != ticket.target || !startOk || !endOk || end < start ||
                hz <= 0 || page <= 0 || !data["processes"].isArray() || !data["incomplete"].isBool()) {
                summary->setText("No verified sample. The task changed, the desk is offline or this keeper lacks resource reporting.");
                return;
            }
            for (const auto &value : data["processes"].toArray()) {
                const auto p = value.toObject(), usage = p["usage"].toObject();
                bool userOk, systemOk, rssOk;
                const auto user = usage["userTicks"].toString().toULongLong(&userOk);
                const auto system = usage["systemTicks"].toString().toULongLong(&systemOk);
                const auto rss = usage["residentPages"].toString().toULongLong(&rssOk);
                const QString cpu = userOk && systemOk
                    ? QString::number((double(user) + system) / hz, 'f', 2) + " s" : "—";
                const QString memory = rssOk ? QString::number(double(rss) * page / 1048576, 'f', 1) + " MiB" : "—";
                auto *row = new QTreeWidgetItem(rows, {p["executable"].toString("Unavailable"),
                    QString::number(p["pid"].toInt()), QString::number(p["parent"].toInt()),
                    QString::number(p["group"].toInt()), p["state"].toString(), cpu, memory});
                row->setToolTip(0, "Started at boot tick " + p["startedTicks"].toString());
            }
            QString text = QString("Leader PID %1").arg(status["pid"].toInt());
            if (!status["exit"].isNull())
                text += " · " + shortLeaderResult(status["exit"]) +
                    (status["eof"].toBool() ? " · Output drained" : " · Output still open");
            else if (status["foreground"].isDouble())
                text += QString(" · Foreground group %1").arg(status["foreground"].toInt());
            text += QString(" · %1 observed").arg(rows->topLevelItemCount());
            if (data["incomplete"].toBool())
                text += " · Incomplete observation";
            summary->setText(text);
            duration = end - start;
            updateAge();
            timer.start(1000);
        });
    }

    void updateAge()
    {
        const auto seconds = bootAgeSeconds(end);
        age->setText(seconds
            ? QString("Sampled %1 s ago · %2 ms walk").arg(*seconds).arg(duration)
            : "Sample age unavailable");
    }

    const Ticket ticket;
    MemoryStrip *memory = new MemoryStrip(ticket.target["instance"].toObject(), ticket.target);
    QTreeWidget *rows = new QTreeWidget;
    QLabel *summary = new QLabel;
    QLabel *retention = new QLabel;
    QLabel *releaseNote = new QLabel;
    QPushButton *release = new QPushButton("Release viewport cache");
    ButtonActivation activation{this};
    QString cachedFrame, evictions;
    int encodedBytes = 0;
    int pending = 0;
    QLabel *age = new QLabel;
    QPushButton *refresh = new QPushButton("Refresh");
    QTimer timer;
    quint64 end = 0, duration = 0;
};

class Search final : public QDialog {
public:
    Search(QWidget *parent, const QJsonObject &instance, const QString &activeSpace, const SearchFilter &filter,
           TaskSearch mode, const QList<Ticket> &recent, const LinkedPreview &questionLinks, ReviewLog record, WindowNames names,
           const QJsonObject &keys, std::function<void(QDialog *)> commands, PreviewMap map, PreviewMap savedMap,
           ParkedPreview parked, std::function<void(Ticket, SearchFilter)> jump, const QJsonObject &linked = {})
        : QDialog(parent), switching(mode == TaskSearch::Switch), owner(instance), map(std::move(map)), savedMap(std::move(savedMap)), linked(linked)
    {
        setObjectName("taskSearch");
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Search · Local · " + machine);
        resize(850, 530);
        deskStyle(this, R"(
            QLineEdit, QTreeWidget { background: palette(base); border: 1px solid palette(mid); padding: 6px; }
            QLineEdit:focus, QTreeWidget:focus { border-color: palette(bright-text); }
            rows(tasks)
            QHeaderView::section { border: none; background: palette(button); padding: 5px; }
        )");
        auto *box = new QVBoxLayout(this);
        query->setObjectName("searchQuery");
        query->setAccessibleName("Search local tasks and spaces");
        query->setText(filter.query);
        returning = filter.position;
        if (!returning) query->selectAll();
        auto *top = new QHBoxLayout;
        top->addWidget(query, 1);
        refresh->setObjectName("searchRefresh");
        refresh->setAutoDefault(false);
        refresh->setToolTip("Refresh local tasks and spaces · F5 in the query or results. Does not read processes or output.");
        top->addWidget(refresh);
        output->setObjectName("searchOutput");
        output->setAutoDefault(false);
        output->setEnabled(false);
        output->setToolTip("Choose the tabs to scan for screen text, marked commands or output, or linked Gents prompts. The search above never reads their text.");
        top->addWidget(output);
        activation.bind(output, [this, keys, jump] {
            if (lookup) describe();
            const auto previous = returnPoint();
            searchOutput(this, snapshot, previous, keys, [this, previous, jump](Ticket ticket) {
                if (acceptLayer(this)) jump(ticket, previous);
            });
        });
        palette->setObjectName("searchActions");
        palette->setAutoDefault(false);
        top->addWidget(palette);
        box->addLayout(top);
        activation.bind(palette, [this, commands = std::move(commands)] {
            if (lookup) describe();
            commands(this);
        });
        auto *filters = new QHBoxLayout;
        kind->setObjectName("searchKind");
        kind->setAccessibleName("Destination type");
        kind->addItems({"All destinations", "Tasks", "Empty spaces", "Processes", "All tabs", "Space or blocked elsewhere", "Recent tasks", "Branches", "Open viewers", "Folders", "Scratch"});
        kind->setCurrentIndex(filter.kind);
        space->setObjectName("searchSpace");
        space->setAccessibleName("Space");
        space->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        space->addItem("All spaces");
        state->setObjectName("searchState");
        state->setAccessibleName("Tab state");
        state->addItem("All states");
        for (const auto &label : {"Open", "Parked", "Ended", "Empty"})
            state->addItem(label, label);
        if (!filter.state.isEmpty())
            state->setCurrentIndex(state->findData(filter.state));
        connect(kind, &QComboBox::currentIndexChanged, this, [this, activeSpace, wasFolders = checkingFolders()]() mutable {
            const QSignalBlocker initializing(space);
            if (wasFolders) {
                const QSignalBlocker editing(query);
                query->resetQuery();
                blurredRange.reset();
            }
            wasFolders = checkingFolders();
            space->setItemText(0, checkingBlocks() ? "Choose a space" : "All spaces");
            if (checkingBlocks() && !space->currentIndex())
                space->setCurrentIndex(qMax(0, space->findData(activeSpace)));
            listTabs();
            discardSample();
        });
        connect(space, &QComboBox::currentIndexChanged, this, [this] {
            if (tabSample()) listTabs();
            if (needsSample() || switching) discardSample();
        });
        connect(state, &QComboBox::currentIndexChanged, this, [this] {
            if (tabSample()) {
                listTabs();
                discardSample();
            }
        });
        for (auto *choice : {kind, space, state}) {
            filters->addWidget(choice, 1);
            choice->setEnabled(false);
            connect(choice, &QComboBox::currentIndexChanged, this, &Search::filterRows);
        }
        if (switching) {
            project = new QComboBox;
            project->setObjectName("switchProject");
            project->setAccessibleName("Project for this switch");
            project->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
            project->setEnabled(false);
            project->addItem(filter.switchProject.isEmpty() ? QString("All projects") : "Project " + filter.switchProject.left(10),
                             filter.switchProject);
            filters->addWidget(project, 1);
            connect(project, &QComboBox::currentIndexChanged, this, [this] {
                discardSample();
                filterRows();
            });
        } else if (linked.isEmpty()) {
            selectedProjects = filter.projects;
            projectScope = new QPushButton;
            projectScope->setObjectName("searchProjects");
            projectScope->setAutoDefault(false);
            projectScope->setEnabled(false);
            projectScope->setToolTip("Choose one or more project IDs or No project. Checked projects also limit private reads.");
            scopeLabel();
            filters->addWidget(projectScope);
            activation.bind(projectScope, [this, keys] {
                const auto range = queryRange();
                auto *picker = new SearchProjects(this, snapshot["results"].toArray(), selectedProjects, keys, [this](QStringList ids) {
                    if (ids == selectedProjects) return;
                    // Keep the precise choice only if it still matches. A
                    // narrowed list cannot donate a different task to Jump.
                    returning = position();
                    selectedProjects = std::move(ids);
                    scopeLabel();
                    sampleTab->reset();
                    listTabs();
                    discardSample();
                    allowOutput();
                    projectRows();
                });
                connect(refresh, &QPushButton::clicked, picker, &QDialog::reject);
                connect(picker, &QDialog::finished, this, [this, range] {
                    if (QApplication::activeModalWidget() != this) return;
                    query->setFocus();
                    range.restore(query);
                });
            });
            reveal = new QPushButton("Reveal task…");
            reveal->setObjectName("searchRevealTask");
            reveal->setAutoDefault(false);
            reveal->hide();
            filters->addWidget(reveal);
            activation.bind(reveal, [this, names, keys, jump] {
                if (exception.isEmpty()) return;
                const auto previous = returnPoint();
                const auto link = exception;
                searchLinkedTask(this, owner, link, names, keys, this->map, this->savedMap, [this, previous, link, jump](Ticket ticket) {
                    if (exception == link && ticket.task == link["task"] && ticket.target == link["target"].toObject() && acceptLayer(this))
                        jump(ticket, previous);
                });
            });
        }
        sample->setObjectName("searchSample");
        sample->setAutoDefault(false);
        sample->hide();
        filters->addWidget(sample);
        activation.bind(sample, [this] { readSample(); });
        explain->setObjectName("searchExplain");
        explain->setToolTip("Explain a label or typed ID prefix across all spaces and states, including removed panes · F1");
        explain->setAutoDefault(false);
        explain->hide();
        filters->addWidget(explain);
        if (!switching && linked.isEmpty()) {
            auto *shortcut = new QShortcut(QKeySequence(Qt::Key_F1), this, explain, &QPushButton::click);
            shortcut->setAutoRepeat(false);
        }
        activation.bind(explain, [this, keys] {
            if (lookup) describe();
            auto *review = new AddressReview(this, owner, revision, selector, keys, [this](const QString &address) {
                // One projection, never intermediate selections for the
                // previous text on a wider scope.
                {
                    const QSignalBlocker a(kind), b(space), c(state), d(query);
                    kind->setCurrentIndex(SearchFilter::All);
                    space->setCurrentIndex(0);
                    state->setCurrentIndex(0);
                    query->setText(address);
                }
                if (!selectedProjects.isEmpty()) {
                    selectedProjects.clear();
                    scopeLabel();
                    sampleTab->pin = {};
                    sampleTab->reset();
                }
                blurredRange.reset();
                filterRows();
                query->setFocus();
                query->selectAll();
            });
            connect(query, &QLineEdit::textChanged, review, &QDialog::reject);
            for (auto *box : {kind, space, state})
                connect(box, &QComboBox::currentIndexChanged, review, &QDialog::reject);
            connect(refresh, &QPushButton::clicked, review, &QDialog::reject);
        });
        box->addLayout(filters);
        sampleTab->setObjectName("searchSampleTab");
        sampleTab->pin = filter.tab;
        sampleTab->hide();
        box->addWidget(sampleTab);
        connect(sampleTab, &QComboBox::currentIndexChanged, this, [this] {
            sampleTab->choose();
            lockPlacement();
            discardSample();
            allowOutput();
            filterRows();
        });
        sampleCoverage->setObjectName("sampleCoverage");
        sampleCoverage->setWordWrap(true);
        sampleCoverage->hide();
        box->addWidget(sampleCoverage);
        if (switching) {
            rows->setColumnCount(10);
            rows->headerItem()->setText(9, "Key");
            rows->headerItem()->setToolTip(9, "With focus in the results, press 1–9 to preview a task. Enter switches.");
            rows->header()->setSectionResizeMode(9, QHeaderView::ResizeToContents);
            rows->header()->moveSection(9, 0);
            offerQuestions(box, filters, questionLinks);
        }
        hasNames = !names.tabs.isEmpty() || !names.panes.isEmpty();
        rows->setColumnHidden(5, !hasNames);
        box->addWidget(rows, 1);
        pane->setObjectName("matchingPanes");
        pane->setAccessibleName("Matching panes in this tab");
        pane->setPlaceholderText("Choose a matching pane");
        pane->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        pane->hide();
        box->addWidget(pane);
        connect(pane, &QComboBox::currentIndexChanged, this, &Search::describe);
        auto *panel = new QHBoxLayout;
        preview->setObjectName("searchPreview");
        preview->setAccessibleName("Destination preview");
        preview->setReadOnly(true);
        preview->setMaximumHeight(160);
        preview->setPlainText("Looking up local tasks…");
        diagram->setObjectName("searchMap");
        diagram->setAlignment(Qt::AlignCenter);
        diagram->hide();
        panel->addWidget(diagram);
        panel->addWidget(preview, 1);
        history->setObjectName("searchHistory");
        history->setAutoDefault(false);
        history->hide();
        activation.bind(history, [this] { inspectHistory(); });
        box->addLayout(panel);
        box->addWidget(viewers);
        auto *actions = new QHBoxLayout;
        guide->setObjectName("searchGuide");
        guide->setWordWrap(true);
        actions->addWidget(guide, 1);
        resources->setObjectName("searchResources");
        resources->setAutoDefault(false);
        resources->setEnabled(false);
        choice.bind(resources, guide, [this] { showTaskResources(this, current); });
        actions->addWidget(resources);
        recovery->setObjectName("searchRecovery");
        recovery->setAutoDefault(false);
        recovery->hide();
        actions->addWidget(recovery);
        choice.bind(recovery, guide, [this] { inspectOwnerLoss(this, current); });
        copy->setObjectName("searchCopy");
        copy->setAutoDefault(false);
        copy->setEnabled(false);
        auto *menu = new QMenu(copy);
        copy->setMenu(menu);
        connect(rows->verticalScrollBar(), &QScrollBar::valueChanged, this, [this, menu] {
            revealedFrom.reset();
            addressOffered = false;
            menu->hide();
        });
        connect(menu, &QMenu::aboutToShow, this, [this] {
            activation.cancel();
            addressOffered = copy->isEnabled() && !activation.composing() && QApplication::activeModalWidget() == this;
        });
        auto address = [this, menu](const QString &text, auto value) {
            auto *action = menu->addAction(text);
            connect(action, &QAction::triggered, this, [this, value] {
                if (std::exchange(addressOffered, false) && copy->isEnabled() && QApplication::activeModalWidget() == this &&
                    choice.review(guide))
                    QApplication::clipboard()->setText(value(current));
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
        promote->setObjectName("promoteScratch");
        promote->setAutoDefault(false);
        promote->setEnabled(bool(record));
        promote->hide();
        actions->addWidget(promote);
        choice.bind(promote, guide, [this, record = std::move(record)] {
            const auto *entry = tasks.value(current.task);
            if (!checkingScratch() || !entry || entry->folders.data.isEmpty()) return;
            const auto data = entry->folders.data;
            auto *layer = new ScratchPromotionDialog(this, current, data["operation"].toString(), data["starting"].toString(), record,
                [this] { refresh->click(); });
            connect(layer, &QDialog::finished, this, [this] {
                if (QApplication::activeModalWidget() == this) query->setFocus();
            });
        });
        auto *cancel = new QPushButton(linked["outsideProjects"].toBool() ? "Return to search" : "Cancel");
        cancel->setAutoDefault(false);
        actions->addWidget(cancel);
        observer->setObjectName("searchObserver");
        observer->setToolTip("View the selected task in a separate read-only window");
        observer->setAutoDefault(false);
        observer->setEnabled(false);
        actions->addWidget(observer);
        choice.bind(observer, guide, [this] {
            const auto destination = current;
            if (acceptLayer(this)) openObserver(destination);
        });
        hold->setObjectName("searchParked");
        hold->setAutoDefault(false);
        hold->hide();
        actions->addWidget(hold);
        activation.bind(hold, [this, parked = std::move(parked)] {
            if (!reviewDeparture()) return;
            if (!parked(this, current, tabs.value(current.tab), returnPoint())) {
                query->setFocus();
                hold->setEnabled(false);
                preview->appendPlainText("The desk changed. Close Search and refresh before reviewing this hold.");
            }
        });
        go->setObjectName("searchJump");
        go->setAutoDefault(false);
        go->setEnabled(false);
        actions->addWidget(go);
        actions->addWidget(history);
        box->addLayout(actions);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        installListKeys(query, rows, keys, ListEntry::FirstIfEmpty);
        query->installEventFilter(this);
        rows->installEventFilter(this);
        connect(query, &QLineEdit::textChanged, this, [this] {
            blurredRange.reset();
            filterRows();
        });
        connect(rows, &QTreeWidget::currentItemChanged, this, &Search::selectRow);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Search::selectRow);
        if (switching) {
            setWindowTitle("Switch task · Local · " + machine);
            query->setAccessibleName("Filter open tasks across local spaces");
            for (auto *button : {palette, output}) button->hide();
            for (auto *choice : {kind, state}) choice->hide();
        } else if (!linked.isEmpty()) {
            setWindowTitle("Search · Linked task");
            query->setReadOnly(true);
            query->setAccessibleName("Linked task address, read only");
            for (auto *button : {palette, output, observer}) button->hide();
            for (auto *choice : {kind, space, state}) choice->hide();
        }
        activation.bind(go, [this, jump = std::move(jump)] {
            if (!reviewDeparture()) return;
            const auto dest = current;
            const auto selected = returnPoint();
            auto *previous = this->linked.isEmpty() ? nullptr : qobject_cast<QDialog *>(parentWidget());
            if (acceptLayer(this, previous)) jump(dest, selected);
        });
        for (auto *choice : {kind, state})
            connect(choice, &QComboBox::currentIndexChanged, this, &Search::allowOutput);
        // Names and recency are window-local observations frozen at open.
        // Only the keeper's inventory is replaced by an explicit refresh.
        auto load = [this, recent, names = std::move(names), selectedSpace = filter.space]() mutable {
            if (activation.composing()) return;
            if (loaded) {
                selectedSpace = space->currentData().toString();
                if (this->linked.isEmpty() && !returning) returning = position();
            }
            loadInventory(recent, names, selectedSpace);
        };
        connect(refresh, &QPushButton::clicked, this, load);
        query->setFocus();
        open();
        // Opening a dialog can select the whole initial field. Restore
        // synchronously after that, never from a delayed inventory reply.
        if (returning) returning->range.restore(query);
        load();
    }

private:
    void offerQuestions(QVBoxLayout *box, QHBoxLayout *filters, const LinkedPreview &links)
    {
        rows->headerItem()->setText(8, "Questions");
        rows->setColumnHidden(8, true);
        questions = new QPushButton("Check all Gents");
        questions->setObjectName("switchQuestions");
        questions->setToolTip("Check active questions across all local Gents sessions, before filters. No question text or read marks.");
        questions->setAccessibleDescription(questions->toolTip());
        questions->setAutoDefault(false);
        filters->addWidget(questions);
        auto *details = new QHBoxLayout;
        questionState = new QLabel;
        questionState->setObjectName("switchQuestionState");
        questionState->setTextFormat(Qt::PlainText);
        questionState->setWordWrap(true);
        details->addWidget(questionState, 1);
        inspectQuestions = new QPushButton("Linked questions…");
        inspectQuestions->setObjectName("switchLinkedQuestions");
        inspectQuestions->setAutoDefault(false);
        inspectQuestions->setToolTip("Recheck just the question revisions counted for the selected task");
        details->addWidget(inspectQuestions);
        box->addLayout(details);
        activation.bind(questions, [this] { checkQuestions(); });
        choice.bind(inspectQuestions, guide, [this, links] {
            showCountedQuestions(this, owner, links, "task:" + current.task, questionKeys.value(current.task));
        });
    }

    void checkQuestions()
    {
        questions->setEnabled(false);
        inspectQuestions->setEnabled(false);
        questionState->setText(questionKeys.isEmpty() ? "Checking all local Gents sessions and saved links…" :
                                                      "Checking all local Gents sessions · Previous counts still shown…");
        questionState->show();
        questionRead = new QObject(this);
        checkTaskQuestions(questionRead, owner, revision, [this](QuestionCounts report) {
            std::exchange(questionRead, nullptr)->deleteLater();
            questions->setEnabled(true);
            questionState->setText(report.status);
            // No list index survives a change of rank. Preserve the exact
            // selection made during the read, including an empty selection.
            returning = position();
            questionKeys = std::move(report.byTask);
            for (auto it = tasks.cbegin(); it != tasks.cend(); ++it) {
                auto *entry = it.value();
                entry->activeQuestions = report.verified ? int(questionKeys.value(it.key()).size()) : -1;
                entry->setText(8, report.verified ? QString::number(entry->activeQuestions) : QString());
            }
            rows->setColumnHidden(8, !report.verified);
            inspectQuestions->setVisible(report.verified);
            projectRows();
            if (isActiveWindow() && QApplication::activeModalWidget() == this) announce(questionState, report.status);
        });
    }

    void scopeLabel()
    {
        projectScope->setText(selectedProjects.isEmpty() ? QString("All projects…") :
                              selectedProjects.size() == 1 && selectedProjects.first() == unboundProject ? QString("No project…") :
                              QString("Projects · %1…").arg(selectedProjects.size()));
        projectScope->setAccessibleDescription(selectedProjects.isEmpty() ? "All project bindings, unbound tasks and empty spaces" :
                                             "Checked: " + selectedProjects.join(", "));
    }

    void allowOutput()
    {
        // Output search accepts a space or tab, not an arbitrary set of tasks.
        // Never silently widen the user's intended read scope.
        output->setEnabled(loaded && (!tabSample() || sampleTab->currentIndex() >= 0) && !checkingBlocks() &&
                           !checkingBranches() && !checkingFolders() && !viewing() && kind->currentIndex() != SearchFilter::Recent &&
                           kind->currentIndex() != SearchFilter::Empty && state->currentData() != "Empty");
    }

    void loadInventory(const QList<Ticket> &recent, const WindowNames &names, const QString &selectedSpace)
    {
        loaded = false;
        ambiguity.clear();
        if (projectScope) projectScope->setEnabled(false);
        if (explain->hasFocus()) query->setFocus();
        explain->hide();
        selector.clear();
        if (refresh->hasFocus() || sample->hasFocus() || output->hasFocus() ||
            kind->hasFocus() || space->hasFocus() || state->hasFocus() || sampleTab->hasFocus() ||
            (project && project->hasFocus())) query->setFocus();
        if (switching) {
            if (questions->hasFocus() || inspectQuestions->hasFocus()) query->setFocus();
            project->setEnabled(false);
            delete std::exchange(questionRead, nullptr);
            questionKeys.clear();
            questions->setEnabled(false);
            questionState->hide();
            inspectQuestions->hide();
            rows->setColumnHidden(8, true);
        }
        sampleTab->setEnabled(false);
        sampleTab->reset();
        refresh->setEnabled(false);
        for (auto *choice : {kind, space, state}) choice->setEnabled(false);
        allowOutput();
        discardSample();
        {
            const QSignalBlocker block(rows);
            rows->clear();
            tasks.clear();
            tabs.clear();
            snapshot = {};
        }
        selectRow();
        preview->setPlainText("Looking up local tasks…");
        guide->setText("Checking the original desk…");
        // Stop showing a stale diagram, historical match or address while
        // waiting. There is only one in-flight inventory per dialog.
        fetch(this, {"search", "--instance", owner["boot"].toString(), owner["keeper"].toString()},
              [this, recent, names, selectedSpace](const QJsonObject &data) {
            refresh->setEnabled(true);
            const auto layout = data["layout"].toObject();
            if (layout["instance"] != owner || !data["results"].isArray()) {
                preview->setPlainText("Local desk unavailable or replaced. No task was opened.");
                guide->setText("Refresh to check the original desk again.");
                return;
            }
            revision = layout["revision"].toString();
            {
                const QSignalBlocker initializing(space);
                space->clear();
                space->addItem(checkingBlocks() ? "Choose a space" : "All spaces");
                space->addItem("Home", layout["space"].toString());
                for (const auto &v : layout["spaces"].toArray()) {
                    const auto place = v.toObject();
                    space->addItem(place["name"].toString(), place["id"].toString());
                }
                if (!selectedSpace.isEmpty()) {
                    if (space->findData(selectedSpace) == -1) space->addItem("Unavailable space", selectedSpace);
                    space->setCurrentIndex(space->findData(selectedSpace));
                }
            }
            QHash<QString, QString> routes;
            for (const auto &v : layout["tabs"].toArray()) {
                const auto tab = v.toObject();
                tabs.insert(tab["id"].toString(), tab);
                indexDockedRoutes(tab, routes);
            }
            const auto selectedProject = project ? project->currentData().toString() : QString();
            const QSignalBlocker initializing(project);
            QSet<QString> offered;
            if (project) {
                project->clear();
                project->addItem("All projects");
                project->addItem("No project", unboundProject);
            }
            // A saved link follows the occupant across moves, never a new
            // target at the same task address. Don't populate unrelated rows.
            for (const auto &v : data["results"].toArray()) {
                const auto record = v.toObject();
                if (switching && (record["parked"].toBool() || record["ended"].toBool())) continue;
                if (project && record["project"].isString()) {
                    const auto id = record["project"].toString();
                    if (!offered.contains(id)) {
                        offered.insert(id);
                        const auto root = visibleMessage(record["root"].toString("Root unavailable"));
                        const auto name = root == "/" ? root : root.section('/', -1);
                        project->addItem(id.left(10) + " · " + name, id);
                        project->setItemData(project->count() - 1, root + " · " + id, Qt::AccessibleDescriptionRole);
                    }
                }
                if (!this->linked.isEmpty()) {
                    if (record["task"] != this->linked["task"]) continue;
                    if (record["target"] != this->linked["target"]) {
                        preview->setPlainText("The original occupant no longer matches. No replacement selected.");
                        guide->setText("Refresh to check this link again or Escape to return.");
                        return;
                    }
                }
                auto *entry = new Destination(rows, record, recent, names, machine,
                                              routes.value(record["target"].toObject()["pane"].toString()));
                tasks.insert(entry->record["task"].toString(), entry);
            }
            if (project) {
                if (!selectedProject.isEmpty()) {
                    if (project->findData(selectedProject) < 0)
                        project->addItem(selectedProject.left(10) + " · No open tasks", selectedProject);
                    project->setCurrentIndex(project->findData(selectedProject));
                }
                project->setEnabled(true);
                questions->setEnabled(true);
            }
            if (!switching && this->linked.isEmpty()) {
                for (const auto &v : data["emptySpaces"].toArray())
                    new Destination(rows, v.toObject(), recent, names, machine);
            }
            snapshot = data;
            loaded = true;
            kind->setEnabled(true);
            if (projectScope) projectScope->setEnabled(true);
            listTabs();
            discardSample();
            allowOutput();
            projectRows();
        });
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object != query && object != rows) return false;
        // A click on Jump or Down into results can clear the line edit's
        // selection before the visit is accepted. Keep its direction too.
        if (object == query) {
            if (event->type() == QEvent::FocusOut) blurredRange = queryRange();
            if (event->type() == QEvent::FocusIn) blurredRange.reset();
        }
        auto *submit = viewing() ? viewers->showButton() : nullptr;
        if (activation.filter(object, event, submit)) {
            // A return ticket can deliberately put the reading anchor far
            // from the selected row. Reveal it without committing that key.
            if (event->type() == QEvent::KeyPress && !static_cast<QKeyEvent *>(event)->isAutoRepeat() &&
                (submit ? submit : go)->isEnabled())
                reviewDeparture();
            return true;
        }
        if (activation.composing() || event->type() != QEvent::KeyPress) return false;
        const auto *key = static_cast<QKeyEvent *>(event);
        if (layoutCommit(*key)) return false;
        if (switching && object == rows && !(key->modifiers() & ~Qt::KeypadModifier) &&
            key->key() >= Qt::Key_1 && key->key() <= Qt::Key_9) {
            // Preview on the initial press only. Neither a later reorder nor
            // an auto-repeat can reinterpret the number as a new choice.
            if (key->isAutoRepeat()) return true;
            activation.cancel();
            const int number = key->key() - Qt::Key_0;
            auto *entry = static_cast<Destination *>(rows->topLevelItem(number - 1));
            if (entry && !entry->isHidden() && entry->number == number) {
                rows->setCurrentItem(entry, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
                rows->scrollToItem(entry);
            } else {
                rows->setCurrentItem(nullptr, 0, QItemSelectionModel::Clear);
                guide->setText(QString("No result at position %1 · Choose a task").arg(number));
                announce(guide, guide->text());
            }
            return true;
        }
        if (key->key() == Qt::Key_F5 && !key->modifiers()) {
            if (!key->isAutoRepeat()) refresh->click();
            return true;
        }
        if (object == query && key->text() == ">" && !(key->modifiers() & ~Qt::ShiftModifier)
            && (query->text().isEmpty() || query->selectedText() == query->text())
            && kind->currentIndex() == SearchFilter::All) {
            if (!key->isAutoRepeat())
                palette->click();
            return true;
        }
        if (object == rows && key->matches(QKeySequence::Copy)) {
            if (!key->isAutoRepeat() && copy->isEnabled() && taskAddress->isEnabled() &&
                QApplication::activeModalWidget() == this && !QApplication::activePopupWidget() && choice.review(guide))
                QApplication::clipboard()->setText("task:" + current.task);
            return true;
        }
        return false;
    }

    SearchFilter scope() const
    {
        SearchFilter result{query->text(), space->currentData().toString(), state->currentData().toString(),
                            SearchFilter::Kind(kind->currentIndex())};
        if (project) result.switchProject = project->currentData().toString();
        result.projects = selectedProjects;
        return result;
    }

    SearchFilter::QueryRange queryRange() const
    {
        return blurredRange ? *blurredRange : SearchFilter::QueryRange::capture(query);
    }

    SearchFilter::Position position() const
    {
        const auto *item = checkingBranches() ? tasks.value(current.task) : nullptr;
        return {current, TreePlace::capture(rows), queryRange(), item ? item->inclusion.toString() : QString(),
                item ? item->record["root"].toString() : QString(), viewing() ? viewers->number() : 0};
    }

    bool reviewDeparture()
    {
        // A forced reveal is not a change of reading interest. A later
        // manual scroll or a new selection supersedes this anchor.
        const auto reading = TreePlace::capture(rows);
        if (choice.review(guide)) return true;
        activation.cancel();
        revealedFrom = reading;
        return false;
    }

    SearchFilter returnPoint() const
    {
        auto point = scope();
        if (tabSample()) point.tab = sampleTab->pin;
        if (checkingFolders()) {
            // Keep the scope but never carry a private path or selection into a visit.
            point.query.clear();
            return point;
        }
        point.position = position();
        if (revealedFrom) point.position->top = *revealedFrom;
        return point;
    }

    bool viewing() const { return kind->currentIndex() == SearchFilter::Viewers; }
    bool checkingBlocks() const { return kind->currentIndex() == SearchFilter::SpaceOrBlocked; }
    bool checkingBranches() const { return kind->currentIndex() == SearchFilter::Branches; }
    bool checkingProcesses() const { return kind->currentIndex() == SearchFilter::Processes; }
    bool checkingScratch() const { return kind->currentIndex() == SearchFilter::Scratch; }
    bool checkingFolders() const { return SearchFilter::privateFolders(kind->currentIndex()); }
    bool tabSample() const { return checkingProcesses() || checkingBranches() || checkingFolders(); }
    bool needsSample() const { return tabSample() || checkingBlocks(); }

    void lockPlacement()
    {
        const bool adjustable = loaded && (!tabSample() || sampleTab->currentIndex() == 0);
        space->setEnabled(adjustable);
        state->setEnabled(adjustable);
    }

    void listTabs()
    {
        sampleTab->setVisible(tabSample());
        if (tabSample()) {
            if (!sampleTab->count()) sampleTab->load(snapshot, selectedProjects);
            sampleTab->list(space->currentData().toString(), state->currentData().toString(), checkingProcesses());
            sampleTab->setEnabled(loaded);
        }
        lockPlacement();
    }

    void discardSample()
    {
        delete sampleLookup;
        sampleLookup = nullptr;
        if (sampled) {
            for (auto *entry : std::as_const(tasks)) {
                entry->inclusion = QJsonValue::Undefined;
                entry->readers.clear();
                entry->setProcesses({});
                entry->folders = {};
                entry->setText(7, {});
            }
            sampled = false;
        }
        // Freeze membership until Refresh or a scope change. In particular,
        // closing a reader cannot promote the next window under a held key.
        if (loaded && viewing()) {
            const auto windows = viewerWindows();
            for (auto it = windows.cbegin(); it != windows.cend(); ++it) {
                auto *entry = tasks.value(it.key());
                if (!entry || !SearchFilter::includesProject(selectedProjects, entry->record)) continue;
                entry->readers = openViewers({{}, {}, it.key(), entry->record["target"].toObject(), {}}, it.value());
                if (entry->readers.isEmpty()) continue;
                QStringList numbers;
                for (const auto &view : std::as_const(entry->readers)) numbers.append(QString::number(view.number));
                entry->setText(7, numbers.join(", "));
            }
            sampled = true;
        }
        if (loaded && tabSample() && sampleTab->currentIndex() < 0) {
            sample->setEnabled(false);
            sample->setText(checkingScratch() ? "Read scratch" : checkingFolders() ? "Read folders" : checkingBranches() ? "Check branches" : "Read processes");
            sampleCoverage->setText("Tab changed or unavailable. Select a tab again or choose All tabs in scope. Nothing read.");
            return;
        }
        if (checkingFolders()) {
            const bool eligible = state->currentData() != "Empty";
            sample->setEnabled(loaded && eligible);
            sample->setText(checkingScratch() ? "Read scratch" : "Read folders");
            sampleCoverage->setText(!eligible ? "Empty spaces have no task folders. Choose Open, Parked, Ended or All states." :
                checkingScratch() ? "Read private scratch starting folders for tasks without a project. No process or disk check." :
                "Read private starting and process folders in scope. Text filters after the read.");
            return;
        }
        if (checkingProcesses()) {
            const auto filter = state->currentData().toString();
            const bool live = filter.isEmpty() || filter == "Open" || filter == "Parked";
            sample->setEnabled(loaded && live);
            sample->setText("Read processes");
            sampleCoverage->setText(live ? "Choose Read processes to check names and PIDs in scope. Text filters matches after the read." :
                "Ended tabs and empty spaces have no process list. Choose Open, Parked or All states.");
            return;
        }
        if (checkingBranches()) {
            const bool eligible = state->currentData() != "Empty";
            sample->setEnabled(loaded && eligible);
            sample->setText("Check branches");
            sampleCoverage->setText(eligible ? "Check local HEAD and worktree metadata in scope without running Git." :
                "Empty spaces have no task branches. Choose Open, Parked, Ended or All states.");
            return;
        }
        sample->setEnabled(loaded && (switching || (checkingBlocks() && space->currentIndex() > 0)));
        sample->setText("Check reports");
        sampleCoverage->setText(switching ? "Check open tasks in scope for reported blocks. Counts only · Text filters after the check." :
            "Choose a space and check for programs reporting blocked elsewhere. Counts only · No report text or approvals.");
    }

    bool applyBranches(const QJsonObject &data)
    {
        const auto here = space->currentData().toString(), filter = state->currentData().toString();
        const int eligible = data["eligible"].toInt(-1), named = data["named"].toInt(-1);
        const int detached = data["detached"].toInt(-1), plain = data["plain"].toInt(-1), unavailable = data["unavailable"].toInt(-1);
        const auto checked = qint64(named) + detached + plain + unavailable;
        if (data["instance"] != owner || data["revision"] != revision || !data["results"].isArray() || !data["limited"].isBool()
            || (filter.isEmpty() ? !data["state"].isNull() : data["state"] != filter.toLower())
            || (here.isEmpty() ? !data["space"].isNull() : data["space"] != here) || named < 0 || detached < 0 || plain < 0
            || unavailable < 0 || checked > eligible || data["limited"].toBool() != (checked < eligible)
            || named != data["results"].toArray().size()) return false;
        QHash<QString, int> expected;
        for (const auto *entry : std::as_const(tasks)) {
            const auto &row = entry->record;
            if (row["project"].isString() && SearchFilter::includesProject(selectedProjects, row) &&
                entry->inPlacement(here, filter, sampleTab->pin.id)) ++expected[row["project"].toString()];
        }
        if (eligible != expected.size()) return false;
        QHash<Destination *, QString> matches;
        for (const auto &v : data["results"].toArray()) {
            const auto project = v.toObject();
            const auto id = project["project"].toString(), branch = project["branch"].toString();
            const auto members = project["tasks"].toArray();
            if (branch.isEmpty() || members.isEmpty() || expected.take(id) != members.size() || !project["root"].isString()) return false;
            for (const auto &member : members) {
                const auto row = member.toObject();
                auto *entry = tasks.value(row["task"].toString());
                if (!entry || matches.contains(entry) || entry->record["project"] != id || entry->record["root"] != project["root"] ||
                    !entry->inPlacement(here, filter, sampleTab->pin.id)) return false;
                for (const auto *key : {"target", "space", "tab", "parked", "ended"})
                    if (entry->record[key] != row[key]) return false;
                matches.insert(entry, branch);
            }
        }
        for (auto it = matches.cbegin(); it != matches.cend(); ++it) {
            it.key()->inclusion = it.value();
            it.key()->setText(7, visibleMessage(it.value()));
        }
        auto message = QString("%1/%2 projects checked · %3 on a branch · %4 detached · %5 without .git · %6 unavailable")
            .arg(checked).arg(eligible).arg(named).arg(detached).arg(plain).arg(unavailable);
        if (checked < eligible) message += " · Scan limit reached";
        sampleCoverage->setText(message + " · Local HEAD only, not a live feed.");
        return true;
    }

    bool applyBlocks(const QJsonObject &data)
    {
        const auto here = space->currentData().toString();
        const int eligible = data["eligible"].toInt(-1), scanned = data["scanned"].toInt(-1);
        const int lost = data["evicted"].toInt(-1), unavailable = data["unavailable"].toInt(-1);
        const bool limited = data["limited"].toBool();
        const auto binding = project ? project->currentData().toString() : QString();
        if (switching && (data["state"] != "open" || (binding.isEmpty() ? !data["project"].isUndefined() : data["project"] != binding)))
            return false;
        if (data["instance"] != owner || data["revision"] != revision || !data["results"].isArray() ||
            (here.isEmpty() ? !data["space"].isNull() : data["space"] != here) ||
            !data["limited"].isBool() || eligible < 0 || eligible > tasks.size() || scanned < 0 || scanned > eligible ||
            lost < 0 || lost > scanned || unavailable < 0 || unavailable > eligible - scanned ||
            limited != (unavailable < eligible - scanned)) return false;
        // Check the entire union against the inventory before exposing any
        // row. No fall-through to a neighbouring split, name or task ID.
        QHash<Destination *, QJsonValue> matches;
        const auto inScope = [&](const Destination *entry) {
            return switching ? (here.isEmpty() || entry->record["space"] == here) && entry->inProject(binding) :
                               SearchFilter::includesProject(selectedProjects, entry->record);
        };
        int local = 0, reported = 0, evictions = 0;
        for (const auto &value : data["results"].toArray()) {
            const auto result = value.toObject();
            auto *entry = tasks.value(result["task"].toString());
            if (!entry || !inScope(entry) || matches.contains(entry) || entry->record["target"] != result["target"] ||
                entry->record["tab"] != result["tab"] || entry->record["space"] != result["space"]) return false;
            const auto claim = result["blocked"];
            if (!switching && result["space"] == here) {
                if (!claim.isNull()) return false;
                ++local;
            } else {
                const auto block = claim.toObject();
                const int count = block["count"].toInt();
                if (entry->record["ended"].toBool() || count < 1 || count > 64 || block["newestAgeMs"].toInteger(-1) < 0 ||
                    !block["evicted"].isBool() || block["frame"].toString().isEmpty()) return false;
                ++reported;
                if (block["evicted"].toBool()) ++evictions;
            }
            matches.insert(entry, claim);
        }
        int expected = 0;
        for (const auto *entry : std::as_const(tasks)) {
            if (!inScope(entry)) continue;
            if (!switching && entry->record["space"] == here) --local;
            else if (!entry->record["ended"].toBool()) ++expected;
        }
        if (local || expected != eligible || reported > scanned || evictions > lost) return false;
        for (auto it = matches.cbegin(); it != matches.cend(); ++it) {
            it.key()->inclusion = it.value();
            it.key()->setText(7, it.value().isNull() ? "In space" : "Reported block");
        }
        QString coverage = (switching ? QString("Open in scope: ") : QString("Elsewhere before filters: ")) +
            QString("%1 reporting blocked · %2/%3 checked").arg(reported).arg(scanned).arg(eligible);
        if (unavailable) coverage += QString(" · %1 unavailable").arg(unavailable);
        if (lost) coverage += QString(" · %1 with lost records").arg(lost);
        if (limited) coverage += " · Scan limit reached";
        sampleCoverage->setText(coverage + " · Unverified snapshot, not approval requests.");
        return true;
    }

    bool applyFolders(const QJsonObject &data)
    {
        const auto here = space->currentData().toString(), filter = state->currentData().toString();
        const int eligible = data["eligible"].toInt(-1), scanned = data["scanned"].toInt(-1);
        const int unavailable = data["unavailable"].toInt(-1);
        const auto results = data["results"].toArray();
        if (data["instance"] != owner || data["revision"] != revision || !data["results"].isArray() ||
            (here.isEmpty() ? !data["space"].isNull() : data["space"] != here) ||
            (filter.isEmpty() ? !data["state"].isNull() : data["state"] != filter.toLower()) ||
            !data["limited"].isBool() || data["limited"].toBool() != (scanned < eligible) || scanned > eligible ||
            unavailable < 0 || unavailable > scanned) return false;
        if (checkingScratch()) {
            if (data["scratch"] != true || !data["host"].isString() || unavailable || results.size() > scanned) return false;
        } else if (data.contains("scratch") || scanned != results.size()) return false;
        QSet<Destination *> expected;
        for (auto *entry : std::as_const(tasks))
            if (SearchFilter::includesProject(selectedProjects, entry->record) && entry->inPlacement(here, filter, sampleTab->pin.id) &&
                (!checkingScratch() || entry->inProject(unboundProject)))
                expected.insert(entry);
        if (expected.size() != eligible) return false;
        for (const auto &value : results) {
            const auto group = value.toObject();
            auto *entry = tasks.value(group["task"].toString());
            if (!expected.remove(entry) || !group["starting"].toString().startsWith('/')) return false;
            for (const auto *key : {"target", "space", "tab", "parked", "ended"})
                if (group[key] != entry->record[key]) return false;
            if (checkingScratch()) {
                static const QRegularExpression id("\\A(?!0{32})[0-9a-f]{32}\\z");
                if (!id.match(group["operation"].toString()).hasMatch() || group.contains("leader") || group.contains("foreground")) return false;
                continue;
            }
            if (group.contains("operation")) return false;
            for (const auto *key : {"leader", "foreground"}) {
                const auto process = group[key].toObject();
                if (process["state"] == "observed") {
                    if (process["pid"].toInteger() <= 0 || !process["cwd"].toString().startsWith('/')) return false;
                } else if (process.contains("cwd")) return false;
            }
        }
        for (const auto &value : results) {
            const auto group = value.toObject();
            tasks.value(group["task"].toString())->folders.data = group;
        }
        QString message = QString("Tasks checked: %1/%2").arg(scanned).arg(eligible);
        if (checkingScratch()) message = QString("Unbound tasks checked: %1/%2 · %3 scratch").arg(scanned).arg(eligible).arg(results.size());
        if (unavailable) message += QString(" · %1 with unavailable folders").arg(unavailable);
        if (scanned < eligible) message += " · Scan limit reached";
        sampleCoverage->setText(message + " · Jump opens the task, not the folder.");
        return true;
    }

    bool applyProcesses(const QJsonObject &data)
    {
        const auto here = space->currentData().toString(), filter = state->currentData().toString();
        const int eligible = data["eligible"].toInt(-1), scanned = data["scanned"].toInt(-1);
        const int observed = data["observed"].toInt(-1), unavailable = data["unavailable"].toArray().size();
        if (data["instance"] != owner || data["revision"] != revision || !data["results"].isArray() ||
            (here.isEmpty() ? !data["space"].isNull() : data["space"] != here) ||
            (filter.isEmpty() ? !data["state"].isNull() : data["state"] != filter.toLower()) ||
            !data["limited"].isBool() || !data["incomplete"].isBool() || observed < 0 || eligible < 0 ||
            scanned < 0 || scanned > eligible || unavailable > eligible - scanned ||
            (!data["limited"].toBool() && unavailable != eligible - scanned)) return false;
        QSet<const Destination *> expected;
        for (const auto *entry : std::as_const(tasks)) {
            if (!entry->record["ended"].toBool() && SearchFilter::includesProject(selectedProjects, entry->record) &&
                entry->inPlacement(here, filter, sampleTab->pin.id))
                expected.insert(entry);
        }
        if (eligible != expected.size()) return false;
        for (const auto &task : data["unavailable"].toArray())
            if (!expected.remove(tasks.value(task.toString()))) return false;
        const auto results = data["results"].toArray();
        if (results.size() > scanned) return false;
        for (const auto &value : results) {
            const auto group = value.toObject();
            const auto *entry = tasks.value(group["task"].toString());
            if (!expected.remove(entry) || !group["processes"].isArray()) return false;
            for (const auto *key : {"target", "space", "tab", "parked"})
                if (group[key] != entry->record[key]) return false;
        }
        for (const auto &value : results) {
            const auto group = value.toObject();
            tasks.value(group["task"].toString())->setProcesses(group);
        }
        QString message = QString("Tasks checked: %1/%2 · Processes observed: %3").arg(scanned).arg(eligible).arg(observed);
        if (unavailable) message += QString(" · %1 unavailable").arg(unavailable);
        if (data["limited"].toBool()) message += " · Scan limit reached";
        else if (data["incomplete"].toBool()) message += " · Incomplete observation";
        sampleCoverage->setText(message + " · Jump opens the task, not the sampled PID.");
        return true;
    }

    void readSample()
    {
        if (sampled || switching) returning = position();
        discardSample();
        sample->setEnabled(false);
        const auto here = space->currentData().toString();
        QStringList request;
        if (tabSample()) {
            sampleCoverage->setText(checkingFolders() ? "Reading private folders in scope…" :
                                    checkingBranches() ? "Checking local branch names…" : "Reading local process names and PIDs in scope…");
            request << (checkingFolders() ? "search-folders" : checkingBranches() ? "search-branches" : "processes");
            if (checkingScratch()) request << "--scratch";
            if (!here.isEmpty()) request << "--space" << here;
            if (!sampleTab->pin.id.isEmpty()) request << "--tab" << sampleTab->pin.id;
            if (state->currentIndex()) request << "--state" << state->currentData().toString().toLower();
        } else {
            if (switching) {
                sampleCoverage->setText("Checking open tasks for reported blocks in scope…");
                request << "search-blocked" << "--open";
                const auto binding = project->currentData().toString();
                if (!binding.isEmpty()) request << "--project" << binding;
                if (!here.isEmpty()) request << "--space" << here;
            } else {
                sampleCoverage->setText("Checking program report counts outside the selected space…");
                request << "search-blocked" << here;
            }
        }
        if (!selectedProjects.isEmpty()) request << "--projects" << selectedProjects.join(',');
        request << "--layout" << revision << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
        projectRows();
        sampleLookup = new QObject(this);
        fetch(sampleLookup, request, [this](const QJsonObject &data) {
            sampleLookup->deleteLater();
            sampleLookup = nullptr;
            sample->setEnabled(true);
            const bool scopeMatches = selectedProjects.isEmpty() ? !data.contains("projects") :
                data["projects"] == QJsonArray::fromStringList(selectedProjects);
            const bool ok = scopeMatches && ((switching || checkingBlocks()) ? applyBlocks(data) : data["tab"].toString() == sampleTab->pin.id &&
                (checkingFolders() ? applyFolders(data) : checkingProcesses() ? applyProcesses(data) : applyBranches(data)));
            if (!ok) {
                sampleCoverage->setText(checkingFolders() ? (data["refused"] == "unsupported" ? "This keeper cannot report task folders." :
                    "No verified folder list. Refresh the desk list, then read folders again.") :
                    checkingProcesses() ? "No verified process list. Refresh the desk list, then read processes again." :
                    checkingBranches() ? "No verified sample. Refresh the desk list, then check branches again." :
                    data["refused"] == "unsupported" ? "This keeper cannot check counts without report text." :
                    "No verified sample. Refresh the desk list, then check reports again.");
            }
            // Announce coverage, never the query, a process name or an ID.
            // A lost selection after rechecking still gets the final word.
            if (isActiveWindow() && QApplication::activeModalWidget() == this)
                announce(sampleCoverage, sampleCoverage->text());
            if (!ok) return;
            // Unlike an exclusive sample filter, Switch task stays usable
            // during the check. Preserve the latest choice, even no choice.
            if (switching) returning = position();
            sampled = true;
            sample->setText(checkingScratch() ? "Refresh scratch" : checkingFolders() ? "Refresh folders" : checkingProcesses() ? "Refresh processes" :
                            checkingBranches() ? "Recheck branches" : "Recheck reports");
            projectRows();
        });
    }

    void filterRows()
    {
        // An edit wins even if the user types back to the old query while
        // a lookup is in flight. A new visit cannot reclaim that choice.
        returning.reset();
        if (loaded) projectRows();
    }

    void projectRows()
    {
        auto selection = scope();
        const bool processes = selection.kind == SearchFilter::Processes;
        const auto trimmed = selection.query.trimmed();
        const bool purpose = !processes && !checkingFolders() && trimmed.startsWith("label:", Qt::CaseInsensitive);
        if (purpose) {
            // Keep the exact payload, including any trailing whitespace.
            selection.query.remove(0, selection.query.indexOf(':') - 5);
        } else if (!checkingFolders()) selection.query = trimmed;
        selector.clear();
        if (!switching && linked.isEmpty() && !needsSample()) {
            if (purpose) {
                const auto label = QStringView(selection.query).sliced(6);
                if (!label.isEmpty() && label.size() <= 256 && label == label.trimmed() &&
                    std::none_of(label.cbegin(), label.cend(), [](QChar c) { return c.category() == QChar::Other_Control; })) {
                    const auto bytes = label.toUtf8();
                    if (bytes.size() <= 256) selector = "label:" + bytes;
                }
            } else {
                static const QRegularExpression typed("^(task|pane|run|tab|space|project):\\s*([0-9a-f]{1,32})$",
                                                      QRegularExpression::CaseInsensitiveOption);
                const auto match = typed.match(trimmed);
                if (match.hasMatch()) selector = match.captured(1).toLower().toLatin1() + ':' + match.captured(2).toLatin1();
            }
        }
        if (selector.isEmpty() && explain->hasFocus()) query->setFocus();
        explain->setVisible(!selector.isEmpty());
        const bool grouped = selection.kind == SearchFilter::Tabs;
        rows->headerItem()->setText(0, grouped ? "Name" : "Purpose");
        rows->headerItem()->setText(3, grouped ? "Matching panes" : "Pane");
        rows->headerItem()->setText(5, grouped ? "Project" : "Window name");
        rows->setColumnHidden(5, needsSample() || (!grouped && !hasNames));
        rows->setColumnHidden(6, !processes);
        rows->headerItem()->setText(7, switching ? "At check" : viewing() ? "Viewers" : checkingFolders() ? "Matched folders" :
                                   checkingBranches() ? "Branch" : "Included for");
        rows->setColumnHidden(7, switching ? !sampled : !checkingFolders() && !checkingBranches() && !checkingBlocks() && !viewing());
        rows->setAccessibleName(viewing() ? "Tasks with read-only viewers in this app" : grouped ? "Tabs across spaces" : selection.kind == SearchFilter::Recent ?
                                "Recent tasks in this window" : "Task destinations");
        query->setInputMethodHints(checkingFolders() ? Qt::ImhSensitiveData | Qt::ImhNoPredictiveText : Qt::ImhNone);
        query->setToolTip(checkingScratch() ? QString("Match the starting path literally, or the host, name or task ID. Choose Read scratch first.") :
                          checkingFolders() ? QString("Match a literal path substring. Case and spaces count. No paths are read until you choose Read folders.") :
                          processes ? QString("Match an executable or PID, not a task address.") :
                          (checkingBranches() ? QString("Match a branch name · name: for an ID-shaped branch") :
                           QString("Match words in any order · label: exact purpose · name: names and paths only")) +
                          "\nID prefixes: task:  pane:  run:  tab:  space:  project:");
        query->setPlaceholderText(viewing() ? "viewer:number, task address or name" : checkingBranches() ? "Branch name or task address" :
                                  checkingScratch() ? "Scratch path, host, name or task ID" :
                                  checkingFolders() ? "Part of a folder path · case sensitive" :
                                  processes ? "Executable name or exact PID" : grouped ? "Tab, pane, space, project path or ID" :
                                  "Purpose, tab, title, machine, space, project path or ID");
        sample->setVisible(switching || needsSample());
        sampleCoverage->setVisible(switching || needsSample());
        const bool restore = returning && (!needsSample() || sampled);
        // A space filter, a tab group or a removed pane can hide a second
        // match. Count before filtering, never against the displayed rows.
        ambiguity.clear();
        if (purpose) {
            const auto label = selection.query.mid(6);
            for (const auto *entry : std::as_const(tasks)) {
                if (entry->record["purpose"] != label) continue;
                const auto count = entry->record["purposeMatches"].toInt();
                if (count > 1)
                    ambiguity = QString("Ambiguous purpose · %1 matches across the desk, including filtered or removed panes. "
                                        "Select a result or enter a task ID.").arg(count);
                else if (!count)
                    ambiguity = "Purpose count unavailable. Select a result or enter a task ID.";
                break;
            }
        } else if (const auto colon = selection.query.indexOf(':'); !processes && !checkingFolders() && colon >= 0) {
            const auto field = selection.query.left(colon).toLower();
            const auto prefix = QStringView(selection.query).sliced(colon + 1).trimmed();
            if (prefix.size() < 32 && (field == "task" || field == "pane" || field == "run")) {
                const auto layout = snapshot["layout"].toObject();
                const auto matchesId = [&](const QJsonObject &record) {
                    return record[field].toString().startsWith(prefix, Qt::CaseInsensitive);
                };
                int matches = 0;
                if (field == "pane") {
                    for (const auto *row : std::as_const(tasks)) matches += matchesId(row->record["target"].toObject());
                    for (const auto &closed : layout["closed"].toArray()) matches += matchesId(closed.toObject()["target"].toObject());
                } else {
                    for (const auto &binding : layout["tasks"].toArray()) matches += matchesId(binding.toObject());
                }
                if (matches > 1)
                    ambiguity = QString("Ambiguous %1 prefix · %2 matches across the desk, including filtered or removed panes. "
                                        "Type more digits or select a result.").arg(field).arg(matches);
            }
        }
        ambiguity = rows->apply(std::move(selection), restore ? &returning->selected : nullptr, std::move(ambiguity));
        if (restore && checkingBranches() && rows->currentItem()) {
            const auto *entry = static_cast<Destination *>(rows->currentItem());
            if (entry->inclusion != returning->branch || entry->record["root"] != returning->root) {
                const QSignalBlocker block(rows);
                rows->setCurrentItem(nullptr);
            }
        }
        selectRow();
        if (restore) {
            returning->top.restore(rows);
            if (!returning->selected.space.isEmpty() && !rows->currentItem()) {
                const bool alternatives = rows->topLevelItem(0) && !rows->topLevelItem(0)->isHidden();
                if (alternatives) preview->setPlainText("Previous destination no longer matches. Press Down or select a result to preview it.");
                guide->setText("Previous destination unavailable · No replacement selected.");
                if (QApplication::activeModalWidget() == this) announce(guide, guide->text());
            }
            returning.reset();
        }
    }

    // Historical results never enter the live list, the Enter gesture or
    // Back/Forward. Only an explicit second action opens a returned cut.
    void missingTask()
    {
        if (needsSample()) return;
        static const QRegularExpression address("^(task|pane|run):\\s*([0-9a-f]{32})$");
        const auto match = address.match(query->text().trimmed().toLower());
        if (!match.hasMatch()) return;
        const auto field = match.captured(1), id = match.captured(2);
        if (id == QString(32, '0')) {
            preview->setPlainText("Invalid " + field + " address.");
            return;
        }
        if (!selectedProjects.isEmpty()) {
            for (const auto *entry : std::as_const(tasks)) {
                const auto &record = entry->record;
                if ((field == "task" ? record["task"] : record["target"].toObject()[field]) != id ||
                    SearchFilter::includesProject(selectedProjects, record)) continue;
                exception = {{"task", record["task"]}, {"target", record["target"]}, {"outsideProjects", true}};
                preview->setPlainText("This task is outside the checked projects. Reveal task opens just this address without changing your filters.");
                reveal->show();
                return;
            }
        }
        if (!selectedProjects.isEmpty() || kind->currentIndex() == SearchFilter::Empty || kind->currentIndex() == SearchFilter::Recent || viewing() ||
            space->currentIndex() || state->currentIndex()) {
            preview->setPlainText("No result in this scope. Clear the filters to check the exact " + field + " address.");
            return;
        }
        // A cleared selection (for example after a move) is not an absent
        // task. Never offer a historical replacement for a visible result.
        if (field == "task" ? tasks.contains(id) : std::any_of(tasks.cbegin(), tasks.cend(), [&](const auto *row) {
                return row->record["target"].toObject()[field] == id;
            })) return;
        history->setEnabled(true);
        history->show();
        const auto layout = snapshot["layout"].toObject();
        const auto bindings = layout["tasks"].toArray();
        QString task, run;
        if (field == "task") {
            task = id;
            for (const auto &binding : bindings)
                if (binding.toObject()["task"] == id) {
                    run = binding.toObject()["run"].toString();
                    break;
                }
        }
        for (const auto &entry : layout["closed"].toArray()) {
            const auto pane = entry.toObject();
            const auto target = pane["target"].toObject();
            if (field == "task" ? target["run"] != run : target[field] != id) continue;
            if (!linked.isEmpty() && target != linked["target"]) continue;
            if (task.isEmpty()) {
                for (const auto &binding : bindings)
                    if (binding.toObject()["run"] == target["run"]) {
                        task = binding.toObject()["task"].toString();
                        break;
                    }
                if (task.isEmpty()) {
                    history->hide();
                    preview->setPlainText("Pane removed · Original task identity unavailable.");
                    return;
                }
            }
            removed = {pane["space"].toString(), pane["tab"].toString(), task, target, pane["revision"].toString()};
            preview->setPlainText("Pane removed · " + removed.pane() + "\ntask:" + task + "\nrun:" + target["run"].toString() +
                                  "\nOutput drained · No other pane selected.");
            history->setText("Read retained output…");
            return;
        }
        historyAddress = field + ":" + id;
        preview->setPlainText("Not in this layout. Check interrupted and earlier layouts for this " + field + " address. No output will be read.");
        history->setText("Find saved " + field);
    }

    void inspectHistory()
    {
        if (activation.composing()) return;
        query->setFocus();
        if (!removed.task.isEmpty()) {
            showEvidence(this, removed, "Pane removed · Original task only");
            return;
        }
        if (!saved.isEmpty()) {
            inspectRecovery(this, saved, savedMap, {owner, {}});
            return;
        }
        history->setEnabled(false);
        preview->setPlainText("Checking saved layouts for " + historyAddress + "…");
        lookup = new QObject(this);
        fetch(lookup, {"recovery-find", historyAddress, "--instance", owner["boot"].toString(), owner["keeper"].toString()},
              [this, address = historyAddress](const QJsonObject &data) {
            lookup->deleteLater();
            lookup = nullptr;
            if (!isVisible()) return;
            history->setEnabled(true);
            auto cut = data["checkpoint"].toObject();
            const auto match = data["match"].toObject();
            const auto target = match["target"].toObject();
            const auto original = target["instance"].toObject();
            const auto field = address.section(':', 0, 0);
            const auto id = field == "task" ? match["task"].toString() : target[field].toString();
            if (data["instance"] != owner || !data["readOnly"].toBool() || !data["earlier"].isBool() ||
                id != address.section(':', 1) || original.isEmpty() || original == owner || cut["layout"].toObject()["instance"] != original ||
                !cut["serial"].isString() || match["serial"] != cut["serial"]) {
                const auto reason = data["refused"].toString();
                preview->setPlainText(reason == "missing" ? "No match in the available saved layouts. Older records may have expired." :
                    reason == "ambiguous" ? "More than one saved layout matches this address. No layout selected." :
                    reason == "unsupported" ? "This host or saved layout cannot look up this address. No layout selected." :
                    reason == "stale" ? "The layout changed. Refresh to check again." :
                    "Saved layouts could not be checked. The host or storage may be unavailable.");
                return;
            }
            if (!linked.isEmpty() && match["target"] != linked["target"]) {
                preview->setPlainText("The saved occupant does not match this link. No layout selected.");
                return;
            }
            cut["earlier"] = data["earlier"];
            cut["historyFallback"] = data["historyFallback"];
            cut["searchMatch"] = match;
            saved = cut;
            history->setText("Inspect saved layout…");
            preview->setPlainText(savedThrough(cut) + " · Read only\nOriginal keeper: " + original["keeper"].toString()
                + "\nPane: " + target["pane"].toString() + "\ntask:" + match["task"].toString() + "\nrun:" + target["run"].toString());
        });
    }

    void selectRow()
    {
        const QSignalBlocker filling(pane);
        pane->clear();
        const auto *item = static_cast<Destination *>(rows->currentItem());
        if (item && item->isSelected() && !item->isHidden() && item->members.size() > 1) {
            for (const auto *entry : item->members) {
                pane->addItem("Pane · " + entry->paneLabel(), entry->record["task"].toString());
                pane->setItemData(pane->count() - 1, entry->address(), Qt::AccessibleDescriptionRole);
            }
            if (returning) pane->setCurrentIndex(pane->findData(returning->selected.task));
            else pane->setCurrentIndex(ambiguity.isEmpty() ? 0 : -1);
        }
        if (!pane->count() && pane->hasFocus()) query->setFocus();
        pane->setVisible(pane->count() > 1);
        describe();
    }

    void describe()
    {
        activation.cancel();
        // Qt can deliver triggered after hiding the menu. A later preview,
        // even for the same pane, needs a new offer.
        revealedFrom.reset();
        addressOffered = false;
        copy->menu()->hide();
        delete lookup;
        lookup = nullptr;
        saved = {};
        removed = {};
        exception = {};
        if (reveal) reveal->hide();
        historyAddress.clear();
        if (history->hasFocus() || hold->hasFocus() || recovery->hasFocus() || promote->hasFocus() || go->hasFocus() || copy->hasFocus() || resources->hasFocus() ||
            observer->hasFocus() || viewers->isAncestorOf(QApplication::focusWidget()))
            query->setFocus();
        if (switching) {
            if (inspectQuestions->hasFocus()) query->setFocus();
            inspectQuestions->setEnabled(false);
        }
        viewers->offer({});
        history->hide();
        recovery->hide();
        hold->hide();
        promote->hide();
        go->setEnabled(false);
        copy->setEnabled(false);
        resources->setEnabled(false);
        observer->setEnabled(false);
        auto *item = rows->currentItem();
        const bool choosePane = pane->count() && pane->currentIndex() < 0;
        const bool selected = item && !item->isHidden() && item->isSelected() && !choosePane;
        const bool chosen = selected || choosePane;
        go->setText(selected && !static_cast<Destination *>(item)->record["task"].isString() ? "Open launcher" : "Jump");
        query->setAccessibleDescription(chosen ? static_cast<Destination *>(item)->position() + " · Down to review" :
            !loaded ? QString("No destination available") : ambiguity.isEmpty() ? QString("No destination selected") :
            "No destination selected · " + ambiguity);
        pane->setAccessibleDescription(choosePane ? "No matching pane selected" : !pane->count() ? QString() :
            QString("Pane %1 of %2 · ").arg(pane->currentIndex() + 1).arg(pane->count()) +
                pane->currentData(Qt::AccessibleDescriptionRole).toString());
        if (!selected) {
            current = {};
            preview->setPlainText(choosePane ? "This tab has several matching tasks. Choose a matching pane to preview it."
                : item && !item->isHidden() ? "Select a destination to preview it."
                : kind->currentIndex() == SearchFilter::Processes ? "No process selected."
                : checkingBlocks() && !sampled ? "No report sample. Previous results are not reused."
                : checkingBranches() && !sampled ? "No branch sample. Previous results are not reused."
                : checkingFolders() && !sampled ? "No folder sample. Previous results are not reused."
                : checkingFolders() && rows->topLevelItem(0) && !rows->topLevelItem(0)->isHidden() ?
                    "Select a task to preview its folders. Press Down to browse."
                : checkingFolders() ? "No matching folders in the sample. Check coverage above."
                : !ambiguity.isEmpty() ? ambiguity
                : checkingBranches() && rows->topLevelItem(0) && !rows->topLevelItem(0)->isHidden() ?
                    "Select a task to preview its branch and project. Press Down to browse."
                : checkingBranches() ? "No matching branch in the checked projects."
                : switching ? (rows->topLevelItem(0) && !rows->topLevelItem(0)->isHidden() ?
                    "Press Down or select an open task to preview it." : "No matching open tasks.")
                : rows->topLevelItem(0) && !rows->topLevelItem(0)->isHidden() ? "Press Down or select a destination to preview it."
                : viewing() ? "No matching read-only viewers in this app. Refresh to check again."
                : kind->currentIndex() == SearchFilter::Recent ? "No matching recent tasks in this window."
                : kind->currentIndex() == SearchFilter::Tabs ? "No matching local tabs." : "No matching local tasks or spaces.");
            diagram->hide();
            diagram->clear();
            if (!item && loaded && !switching && (!rows->topLevelItem(0) || rows->topLevelItem(0)->isHidden())) missingTask();
        }
        const bool historical = !history->isHidden();
        if (historical && rows->hasFocus()) query->setFocus();
        rows->setVisible(!historical);
        for (auto *action : {resources, copy, go}) action->setVisible(!historical);
        observer->setVisible(!historical && linked.isEmpty() && !viewing());
        guide->setText(linked["outsideProjects"].toBool() ? "Outside checked projects · Escape returns to your filtered Search" :
                       !linked.isEmpty() ? "Exact linked task · Escape returns to linked tasks" :
                       switching ? "Down to browse · 1–9 in results to preview · Release Enter to switch · Esc cancels" :
                       historical ? "No live destination · Read only · Escape returns to the workspace" :
                       viewing() ? "Enter shows the selected viewer · Jump goes to the task · F5 checks windows again" :
                       kind->currentIndex() == SearchFilter::Recent ? "Visited in this window · Down to browse · Release Enter to jump" :
                       "Down to browse · Release Enter to jump · No launch or input request");
        preview->setMaximumHeight(historical ? QWIDGETSIZE_MAX : 160);
        if (!selected) return;
        const auto *entry = static_cast<Destination *>(item);
        if (pane->count()) entry = tasks.value(pane->currentData().toString());
        const auto &r = entry->record;
        current = {r["space"].toString(), r["tab"].toString(), r["task"].toString(), r["target"].toObject(), {}};
        if (switching) inspectQuestions->setEnabled(!questionRead && entry->activeQuestions > 0);
        taskAddress->setEnabled(!current.task.isEmpty());
        resources->setEnabled(!current.task.isEmpty() && !current.pane().isEmpty());
        paneId->setEnabled(!current.pane().isEmpty());
        exactTarget->setEnabled(!current.pane().isEmpty());
        tabId->setEnabled(!current.tab.isEmpty());
        copy->setEnabled(!current.space.isEmpty());
        if (current.tab.isEmpty()) {
            diagram->hide();
            diagram->clear();
            preview->setPlainText("Local · " + machine + " / " + item->text(1) +
                                  "\nSpace: " + current.space + "\nEmpty space · No open or parked tabs. Opens the launcher without starting a job.");
            go->setEnabled(!current.space.isEmpty());
            return;
        }
        const auto tab = tabs.value(current.tab);
        current.revision = tab["revision"].toString();
        const auto icon = map(tab, current.pane());
        diagram->setPixmap(icon.pixmap(144, 88));
        diagram->show();
        QString text = "Local · " + machine + " / " + item->text(1) + " / " + r["purpose"].toString("Terminal");
        if (checkingFolders()) text += entry->folders.preview();
        text += "\nTab: " + current.tab;
        if (!entry->route.isEmpty()) text += "\nDocked: " + entry->route;
        text += "\nPane: " + current.pane() + "\ntask:" + current.task;
        if (kind->currentIndex() == SearchFilter::Processes)
            text += entry->processPreview;
        if (entry->activeQuestions > 0)
            text += QString("\nActive Gents questions at check: %1 · Saved links, not proof of a running agent.").arg(entry->activeQuestions);
        if (checkingBranches())
            text += "\nProject HEAD at check: " + entry->text(7) + " · Jump focuses the task, not a checkout.";
        if (checkingBlocks() || (switching && entry->inclusion.isObject())) {
            const auto claim = entry->inclusion.toObject();
            text += entry->inclusion.isNull() ? "\nIn selected space · Reports not checked." :
                QString("\nUnverified · Blocked reports: %1 · Newest %2 ms old at check · Frame %3%4")
                    .arg(claim["count"].toInt()).arg(claim["newestAgeMs"].toInteger()).arg(claim["frame"].toString(),
                         claim["evicted"].toBool() ? " · Older records lost" : "");
        }
        if (!entry->fixed.isEmpty())
            text += "\nTab name in this window: " + entry->fixed;
        if (!entry->alias.isEmpty())
            text += "\nPane alias in this window: " + entry->alias;
        if (!entry->reported.isEmpty())
            text += "\nLast reported by this pane when Search opened: " + entry->reported;
        if (r["project"].isString())
            text += "\nProject: " + r["root"].toString("Root unavailable") + " · " + r["project"].toString();
        if (r["ownerUnavailable"].toBool()) {
            resources->setEnabled(false);
            resources->hide();
            observer->hide();
            recovery->show();
            guide->setText("Owner unavailable · Recovery details checks this run without leaving Search.");
            text.prepend("Terminal owner unavailable. Live output and control cannot be verified.\n");
        } else if (r["ended"].toBool())
            text += "\nThis tab ended. No job will be restarted.";
        else if (r["parked"].toBool()) {
            text += "\nRecover this tab from Parked before jumping. Recovery applies to every pane.";
            if (linked.isEmpty() && tab["hold"].isObject()) {
                observer->hide();
                hold->setEnabled(true);
                hold->show();
                guide->setText("Review the whole hold · No automatic recovery");
            }
        }
        else {
            go->setEnabled(!tab.isEmpty() && !current.task.isEmpty() && !current.pane().isEmpty());
            promote->setVisible(promote->isEnabled() && checkingScratch() && go->isEnabled() && entry->folders.data.contains("operation"));
            observer->setEnabled(go->isEnabled());
            if (!viewing() && go->isEnabled() && linked.isEmpty()) viewers->offer(current);
        }
        if (viewing()) {
            if (entry->viewer) {
                for (const auto &reader : entry->readers)
                    if (reader.number == entry->viewer) {
                        viewers->offerSnapshot({reader});
                        break;
                    }
            } else viewers->offerSnapshot(entry->readers, returning ? returning->viewer : 0);
            if (!viewers->showButton()->isEnabled())
                guide->setText("Choose an open viewer · Enter shows its window · F5 checks windows again");
        }
        preview->setPlainText(text);
    }

    QComboBox *kind = new QComboBox, *space = new QComboBox, *state = new QComboBox;
    QComboBox *project = nullptr;
    QStringList selectedProjects;
    QPushButton *projectScope = nullptr, *reveal = nullptr;
    QJsonObject exception;
    QPushButton *questions = nullptr, *inspectQuestions = nullptr;
    QLabel *questionState = nullptr;
    QObject *questionRead = nullptr;
    QHash<QString, QSet<QString>> questionKeys;
    QComboBox *pane = new QComboBox;
    QPushButton *refresh = new QPushButton("Refresh");
    QPushButton *output = new QPushButton("Find in output…");
    QPushButton *sample = new QPushButton("Check reports");
    ScanTabs *sampleTab = new ScanTabs;
    QPushButton *explain = new QPushButton("Explain address…");
    QByteArray selector;
    QLabel *sampleCoverage = new QLabel;
    QObject *sampleLookup = nullptr;
    bool sampled = false;
    QString ambiguity;
    bool hasNames = false;
    std::optional<TreePlace> revealedFrom;
    std::optional<SearchFilter::QueryRange> blurredRange;
    std::optional<SearchFilter::Position> returning;
    const bool switching;
    const QString machine = QSysInfo::machineHostName();
    const QJsonObject owner;
    QString revision;
    QHash<QString, Destination *> tasks;
    QJsonObject snapshot;
    LocalField *query = new LocalField;
    Destinations *rows = new Destinations;
    QPlainTextEdit *preview = new QPlainTextEdit;
    QLabel *diagram = new QLabel;
    QLabel *guide = new QLabel("Looking up local tasks…");
    QPushButton *palette = new QPushButton("> Actions and settings");
    QPushButton *observer = new QPushButton("View in new window");
    QPushButton *go = new QPushButton("Jump");
    QPushButton *copy = new QPushButton("Copy address");
    QPushButton *resources = new QPushButton("Resources");
    QPushButton *recovery = new QPushButton("Recovery details…");
    QPushButton *promote = new QPushButton("Promote…");
    QAction *taskAddress, *paneId, *exactTarget, *tabId;
    bool addressOffered = false;
    ListActivation activation{this, rows, go};
    VisibleChoice choice{rows, activation};
    ViewerPicker *viewers = new ViewerPicker(this, choice, guide);
    QHash<QString, QJsonObject> tabs;
    Ticket current;
    PreviewMap map, savedMap;
    const QJsonObject linked;
    QPushButton *history = new QPushButton;
    QPushButton *hold = new QPushButton("Review in Parked…");
    QObject *lookup = nullptr;
    QJsonObject saved;
    QString historyAddress;
    Ticket removed;
    bool loaded = false;
};
} // namespace

Ticket locate(const QJsonObject &layout, const QString &pane)
{
    for (const auto &value : layout["tabs"].toArray()) {
        const auto tab = value.toObject();
        const auto target = tabTarget(tab, QLatin1StringView("pane"), pane);
        if (target.isEmpty())
            continue;
        for (const auto &v : layout["tasks"].toArray()) {
            const auto binding = v.toObject();
            if (binding["run"] == target["run"])
                return {tab["space"].toString(layout["space"].toString()), tab["id"].toString(),
                        binding["task"].toString(), target, tab["revision"].toString()};
        }
    }
    return {};
}

bool destinationId(const QString &query)
{
    static const QRegularExpression id("\\A[0-9a-fA-F]{32}\\z");
    return query.size() == 32 && id.match(query).hasMatch();
}

void showTaskResources(QWidget *parent, const Ticket &ticket)
{
    new Resources(parent, ticket);
}

QWidget *practiceSearch(const QString &query, const QJsonArray &records, const Ticket &origin)
{
    auto *panel = new QWidget;
    auto *box = new QVBoxLayout(panel);
    box->setContentsMargins(0, 0, 0, 0);
    auto *field = new QLineEdit(query);
    field->setAccessibleName("Sample search");
    field->setReadOnly(true);
    field->setFocusPolicy(Qt::NoFocus);
    box->addWidget(field);
    auto *rows = new Destinations;
    rows->setFocusPolicy(Qt::NoFocus);
    rows->setAttribute(Qt::WA_TransparentForMouseEvents);
    rows->setMinimumHeight(120);
    for (int col : {1, 4, 5})
        rows->setColumnHidden(col, true);
    for (const auto &record : records)
        new Destination(rows, record.toObject(), {}, {}, {});
    rows->apply({query, {}, {}, SearchFilter::Tasks}, &origin);
    box->addWidget(rows);
    return panel;
}

void searchTasks(QWidget *parent, const QJsonObject &instance, const QString &activeSpace, const SearchFilter &filter,
                 TaskSearch mode, const QList<Ticket> &recent, const LinkedPreview &questionLinks,
                 ReviewLog record,
                 WindowNames names, const QJsonObject &keys, std::function<void(QDialog *)> commands,
                 PreviewMap map, PreviewMap savedMap, ParkedPreview parked, std::function<void(Ticket, SearchFilter)> jump)
{
    new Search(parent, instance, activeSpace, filter, mode, recent, questionLinks, std::move(record), std::move(names), keys, std::move(commands), std::move(map), std::move(savedMap),
               std::move(parked), std::move(jump));
}

void searchLinkedTask(QWidget *parent, const QJsonObject &instance, const QJsonObject &link, WindowNames names,
                      const QJsonObject &keys, PreviewMap map, PreviewMap savedMap, std::function<void(Ticket)> jump)
{
    const SearchFilter filter{"task:" + link["task"].toString(), {}, {}, SearchFilter::Tasks};
    new Search(parent, instance, {}, filter, TaskSearch::Browse, {}, {}, {}, std::move(names), keys, {}, std::move(map), std::move(savedMap), {},
               [jump = std::move(jump)](Ticket ticket, const SearchFilter &) { jump(std::move(ticket)); }, link);
}

QJsonObject OutputAnchor::json() const
{
    if (frame.isEmpty()) return {};
    QJsonObject result{{"frame", frame}, {"start", QJsonArray{start.x(), start.y()}}, {"end", QJsonArray{end.x(), end.y()}},
                       {"top", top}, {"left", left}};
    if (rectangle) result["rectangle"] = true;
    return result;
}

OutputAnchor OutputAnchor::fromJson(const QJsonObject &position)
{
    // The local recovery reader validates both row bounds and offset order.
    const auto point = [&](const char *key) {
        const auto pair = position[key].toArray();
        return QPoint(pair.at(0).toInt(), pair.at(1).toInt());
    };
    if (position.isEmpty()) return {};
    return {position["frame"].toString(), point("start"), point("end"), position["top"].toInt(), position["left"].toInt(),
            position["rectangle"].toBool()};
}

QString restoreOutputAnchor(QPlainTextEdit *view, const OutputAnchor &anchor, int base, bool passive)
{
    const auto offset = [view, base](QPoint point) {
        const auto block = view->document()->findBlockByNumber(point.y() - base);
        return block.isValid() && point.x() >= 0 && point.x() < block.length() ? block.position() + point.x() : -1;
    };
    // Without verified cell boundaries locate the first row only. A mapped
    // reader converts its rectangle to display offsets before calling here.
    const int begin = offset(anchor.rectangle ? QPoint(0, anchor.firstRow()) : anchor.start);
    const int finish = anchor.rectangle ? begin : offset(anchor.end);
    if (begin < 0)
        return "Saved column unavailable";
    QTextCursor cursor(view->document());
    cursor.setPosition(begin);
    if (finish >= begin)
        cursor.setPosition(finish, QTextCursor::KeepAnchor);
    view->setTextCursor(cursor);
    view->verticalScrollBar()->setValue(anchor.top - base);
    view->horizontalScrollBar()->setValue(anchor.left);
    // An automatic return preserves the viewport even if its selection is
    // off-screen. A history response must never pull focus from another pane.
    if (!passive) {
        if (!view->viewport()->rect().intersects(view->cursorRect()))
            view->centerCursor();
        view->setFocus();
    }
    if (anchor.rectangle)
        return anchor.lastRow() - base >= view->blockCount() ? "Saved row only · Rectangle extends beyond this view"
                                                             : "Saved row only · Rectangle cell boundaries unavailable";
    return finish < begin ? "Saved start only · Selection extends beyond this view" :
           finish == begin ? "Saved position" : "Saved selection";
}

namespace {
class RetainedRows final : public QPlainTextEdit {
    void resizeEvent(QResizeEvent *event) override
    {
        // Preserve a visible match when the dialog narrows or its labels
        // reflow. Don't pull the reader back after a deliberate scroll.
        const bool visible = textCursor().hasSelection() && QRect(QPoint(), event->oldSize()).intersects(cursorRect());
        QPlainTextEdit::resizeEvent(event);
        if (visible && !viewport()->rect().intersects(cursorRect()))
            centerCursor();
    }
};

// Keep a single verified screen and at most one page on either side of a
// fetch. Never silently rebase history onto a newer frame of a parked job.
class Evidence final : public QDialog {
public:
    Evidence(QWidget *parent, const Ticket &ticket, const QString &reason, const OutputAnchor &anchor)
        : QDialog(parent), task("task:" + ticket.task),
          target(QString::fromUtf8(QJsonDocument(ticket.target).toJson(QJsonDocument::Compact))), anchor(anchor)
    {
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("routeEvidence");
        setWindowTitle("Retained output · Read only");
        resize(780, 535);
        auto *box = new QVBoxLayout(this);
        auto *origin = new QLabel(reason + "\nLocal · " + task + " · Pane " + ticket.pane());
        details->setObjectName("evidenceDetails");
        position->setObjectName("evidencePosition");
        for (auto *label : {origin, details, position}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        saved->setObjectName("evidenceSaved");
        saved->setAutoDefault(false);
        saved->hide();
        auto *returnBar = new QHBoxLayout;
        returnBar->addWidget(saved);
        if (anchor.rectangle) {
            rectangle.emplace(text, position, activation, search);
            returnBar->addWidget(rectangle->button());
        }
        returnBar->addStretch();
        box->addLayout(returnBar);
        activation.bind(saved, [this] { restore(); });
        text->setObjectName("retainedOutput");
        text->setAccessibleName("Retained terminal rows, read only");
        find->setObjectName("evidenceFind");
        find->setAutoDefault(false);
        find->setToolTip("Find in the displayed page only · Ctrl+F");
        box->addWidget(search);
        connect(find, &QPushButton::clicked, this, [this] { activation.cancel(); });
        text->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        text->setReadOnly(true);
        text->setTabChangesFocus(true);
        text->setLineWrapMode(QPlainTextEdit::NoWrap);
        box->addWidget(text, 1);
        auto *actions = new QHBoxLayout;
        older->setObjectName("evidenceEarlier");
        newer->setObjectName("evidenceLater");
        screen->setObjectName("evidenceScreen");
        for (auto *button : {older, newer, screen, find}) {
            actions->addWidget(button);
            button->setAutoDefault(false);
            button->setEnabled(false);
        }
        actions->addStretch();
        auto *clips = new QPushButton("Saved text…");
        clips->setObjectName("evidenceOutput");
        clips->setToolTip("Check separate local snapshots of this exact run. The keyring may prompt for access.");
        auto *link = new QPushButton("Linked history…");
        link->setObjectName("linkedHistory");
        link->setToolTip("Look up the saved Gents request for this task without connecting to Gents.");
        auto *folder = new QPushButton("Recovery folder…");
        folder->setObjectName("inspectRecoveryFolder");
        folder->setToolTip("Read the saved folder for this task without checking or opening the path.");
        auto *references = new QHBoxLayout;
        for (auto *button : {clips, link, folder}) {
            button->setAutoDefault(false);
            references->addWidget(button);
        }
        references->addStretch();
        box->addLayout(references);
        activation.bind(clips, [this, ticket] {
            inspectSavedOutput(this, ticket.task, ticket.target, this->anchor);
        });
        activation.bind(link, [this, ticket] {
            inspectGentsLink(this, ticket.target["instance"].toObject(), ticket.task, ticket.target);
        });
        activation.bind(folder, [this, ticket] {
            inspectRecoveryFolder(this, ticket.target["instance"].toObject(), ticket);
        });
        auto *close = new QPushButton("Close");
        actions->addWidget(close);
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        for (auto *control : QList<QWidget *>{this, older, newer, screen, find, clips, link, folder, saved, close})
            control->installEventFilter(search);
        activation.bind(older, [this] { page(qMax(0, first - 64), first); });
        activation.bind(newer, [this] { page(end, qMin(end + 64, retained)); });
        activation.bind(screen, [this] { showScreen(); });
        open();
        QStringList args{"evidence", task, "--target", target};
        if (rectangle) args << "--cells";
        fetch(this, args, [this, ticket](const QJsonObject &result) {
            if (result["task"] != ticket.task || result["target"] != ticket.target || !result["text"].isString() ||
                !result["frame"].isString()) {
                details->setText("Gap · No verified output is available for this occupant. No job was started.");
                return;
            }
            frame = result["frame"].toString();
            snapshot = FindBar::displayText(result["text"].toString());
            if (rectangle && frame == this->anchor.frame) cells = result["cells"].toObject();
            QString facts = "Frame " + frame + (result["finished"].toBool() ? " · Final" : " · Snapshot");
            if (result["exit"].isDouble())
                facts += " · " + shortLeaderResult(result["exit"]);
            if (result["eof"].isBool())
                facts += result["eof"].toBool() ? " · Output drained" : " · Output open";
            if (result["closed"].isString())
                facts += "\nPane removed · Operation " + result["closed"].toString();
            retained = result["retained"].toInt(-1);
            gap = result["historyGap"].toBool();
            if (retained < 0 || !result["historyGap"].isBool()) {
                retained = 0;
                facts += "\nGap · Earlier rows could not be verified at this frame.";
            } else if (gap) {
                facts += "\nGap · Earlier output was discarded.";
            }
            const auto &held = this->anchor;
            if (!held.frame.isEmpty()) {
                if (held.frame != frame)
                    facts += "\nSaved position expired · Output changed since frame " + held.frame + ". No selection restored.";
                else if (held.firstRow() < -retained)
                    facts += "\nSaved position unavailable · Its history could not be verified.";
                else
                    saved->show();
            }
            details->setText(facts);
            if (saved->isHidden())
                showScreen();
            else
                restore();
        });
    }

private:
    void restore()
    {
        if (anchor.firstRow() >= 0) {
            showScreen();
            highlight(0);
            return;
        }
        // Load one bounded page. Prefer the old viewport, moving the page
        // down only when necessary to include the end of the selection.
        const int row = retained + anchor.firstRow();
        const int through = qMin(retained, retained + anchor.lastRow() + 1);
        const int start = qBound(0, qMax(retained + anchor.top, through - 64), qMin(row, qMax(0, retained - 64)));
        page(start, qMin(start + 64, retained), true);
    }

    void highlight(int base)
    {
        const auto prefix = position->text() + " · ";
        if (rectangle) {
            rectangle->prepare(anchor, base, cells, mappedRows);
            mappedRows = {};
            position->setText(prefix + rectangle->reveal(anchor, base, prefix));
        } else {
            position->setText(prefix + restoreOutputAnchor(text, anchor, base));
        }
    }

    void showScreen()
    {
        if (rectangle) rectangle->clear();
        mappedRows = {};
        first = end = retained;
        search->reset();
        text->setPlainText(snapshot);
        find->setEnabled(!text->document()->isEmpty());
        position->setText(QString("Read only · Screen · %1 prior rows retained").arg(retained));
        older->setEnabled(retained > 0 && !expired);
        newer->setEnabled(false);
        screen->setEnabled(false);
    }

    void page(int start, int stop, bool restoring = false)
    {
        if (rectangle) rectangle->clear();
        mappedRows = {};
        restoringPosition = restoring;
        search->reset();
        find->setEnabled(false);
        saved->setEnabled(false);
        older->setEnabled(false);
        newer->setEnabled(false);
        screen->setEnabled(false);
        pending.clear();
        position->setText("Reading retained rows…");
        read(start, stop);
    }

    void read(int start, int stop)
    {
        const int offset = start + pending.size();
        QStringList args{"history", task, frame, QString::number(offset), QString::number(stop - offset), "--target", target};
        const bool mapped = restoringPosition && !cells.isEmpty();
        if (mapped) args << "--cells";
        fetch(this, args, [this, start, stop, offset, mapped](const QJsonObject &data) {
            const auto page = data["history"].toObject();
            const auto rows = page["rows"].toArray();
            if (page["frame"] != frame || page["retained"].toInt(-1) != retained || page["gap"] != gap ||
                page["start"].toInt(-1) != offset || rows.isEmpty() || rows.size() > stop - offset)
                return lost();
            for (const auto &value : rows) {
                const auto row = value.toObject().value("text");
                if (!row.isString())
                    return lost();
                pending.append(row.toString());
                if (mapped) mappedRows.append(value);
            }
            // A page may reach the keeper byte limit before the row limit.
            if (start + pending.size() < stop)
                return read(start, stop);
            first = start;
            end = stop;
            const bool mixed = restoringPosition && end == retained && anchor.lastRow() >= 0;
            if (mixed)
                pending.append(snapshot);
            text->setPlainText(FindBar::displayText(pending.join('\n')));
            find->setEnabled(!text->document()->isEmpty());
            pending.clear();
            position->setText(QString("Read only · Retained rows %1–%2 of %3").arg(first + 1).arg(end).arg(retained) +
                              (mixed ? " + screen" : ""));
            saved->setEnabled(true);
            if (restoringPosition)
                highlight(first - retained);
            older->setEnabled(first > 0);
            newer->setEnabled(end < retained);
            screen->setEnabled(true);
        });
    }

    void lost()
    {
        pending.clear();
        expired = true;
        if (anchor.firstRow() < 0)
            saved->hide();
        else
            saved->setEnabled(true);
        details->setText(details->text() + "\nGap · History changed or became unavailable. Showing the original screen only.");
        showScreen();
    }

    const QString task, target;
    const OutputAnchor anchor;
    bool restoringPosition = false;
    QPushButton *saved = new QPushButton("Saved position");
    QString snapshot, frame;
    QStringList pending;
    int first = 0, end = 0, retained = 0;
    bool gap = false, expired = false;
    QLabel *details = new QLabel("Looking up the original task…"), *position = new QLabel;
    RetainedRows *text = new RetainedRows;
    ButtonActivation activation{this};
    QPushButton *find = new QPushButton("Find…");
    PreviewFind *search = new PreviewFind(text, find);
    std::optional<ReaderRectangle> rectangle;
    QJsonObject cells;
    QJsonArray mappedRows;
    QPushButton *older = new QPushButton("Earlier rows"), *newer = new QPushButton("Later rows"),
                *screen = new QPushButton("Screen");
};
} // namespace

void showEvidence(QWidget *parent, const Ticket &ticket, const QString &reason, const OutputAnchor &anchor)
{
    new Evidence(parent, ticket, reason, anchor);
}
