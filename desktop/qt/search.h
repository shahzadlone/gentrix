#pragma once

#include "output_anchor.h"
#include "review_log.h"
#include "tree_place.h"

#include <QHash>
#include <QIcon>
#include <QJsonObject>
#include <QStringList>
#include <functional>
#include <optional>

class QDialog;
class QLineEdit;
class QWidget;

// A private route identifies the original occupant, not a title or a slot.
struct Ticket {
    QString space, tab, task;
    QJsonObject target;
    QString revision;
    QString pane() const { return target["pane"].toString(); }
    bool operator==(const Ticket &) const = default;
};

Ticket locate(const QJsonObject &layout, const QString &pane);
bool destinationId(const QString &query);

// A bare full ID is exact. A typed prefix never falls back to display text.
struct DestinationAddress {
    QString field, value;
    static std::optional<DestinationAddress> parse(const QString &trimmed);
    bool matches(const QJsonObject &record) const;
    bool matchesId(QLatin1String kind, const QString &id) const;
    bool matchesProject(const QString &id) const;
};

// Frozen on opening Search, never sent to the coordinator.
struct WindowNames {
    struct Report {
        QJsonObject target;
        QString title, alias;
    };
    QHash<QString, QString> tabs;
    QHash<QString, Report> panes;

    const Report *report(const QJsonObject &target) const
    {
        const auto it = panes.constFind(target["pane"].toString());
        return it != panes.cend() && it->target == target ? &it.value() : nullptr;
    }
};

struct SearchFilter {
    enum Kind { All, Tasks, Empty, Processes, Tabs, SpaceOrBlocked, Recent, Branches, Viewers, Folders, Scratch };
    static bool privateFolders(int type) { return type == Folders || type == Scratch; }
    struct QueryRange {
        int anchor, caret;
        static QueryRange capture(const QLineEdit *query);
        void restore(QLineEdit *query) const;
    };
    struct Position {
        Ticket selected;
        TreePlace top;
        QueryRange range;
        QString branch, root;
        quint64 viewer = 0;
    };
    QString query, space, state;
    Kind kind = All;
    std::optional<Position> position;
    struct TabScope { QString id, space, revision; } tab;
    QString switchProject; // Temporary Switch task scope, never a regular Search visit.
    QStringList projects; // Ordered IDs carried by this visit, never names or paths.
    static bool includesProject(const QStringList &ids, const QJsonObject &record)
    {
        if (ids.isEmpty()) return true;
        const auto project = record["project"];
        return record["task"].isString() && (project.isNull() || project.isString()) && ids.contains(project.toString("unbound"));
    }
};

// Read-only sample. No lookup, process scan, jump or clipboard actions.
QWidget *practiceSearch(const QString &query, const QJsonArray &records, const Ticket &origin);
using PreviewMap = std::function<QIcon(const QJsonObject &, const QString &)>;
using ParkedPreview = std::function<bool(QDialog *, const Ticket &, const QJsonObject &, SearchFilter)>;
// The quick switcher has a fixed open-task scope and never publishes its
// query as the visit's regular Search filter.
enum class TaskSearch { Browse, Switch };
// A full Inbox visit holds only the filter and issuer metadata. Counted
// subsets and single-session lists are never interchangeable with it.
struct InboxReading {
    QJsonObject target, question;
    QString query;
    SearchFilter::QueryRange range;
    TreePlace top;
};
struct LinkedPreview {
    std::function<void(QWidget *, const QJsonObject &, std::optional<InboxReading>)> open;
    std::optional<InboxReading> returning;
    explicit operator bool() const { return bool(open); }
};
void searchTasks(QWidget *parent, const QJsonObject &instance, const QString &activeSpace, const SearchFilter &filter,
                 TaskSearch mode, const QList<Ticket> &recent, const LinkedPreview &questionLinks,
                 ReviewLog record,
                 WindowNames names, const QJsonObject &keys, std::function<void(QDialog *)> commands,
                 PreviewMap map, PreviewMap savedMap, ParkedPreview parked, std::function<void(Ticket, SearchFilter)> jump);
void searchLinkedTask(QWidget *parent, const QJsonObject &instance, const QJsonObject &link, WindowNames names,
                      const QJsonObject &keys, PreviewMap map, PreviewMap savedMap, std::function<void(Ticket)> jump);
void showTaskResources(QWidget *parent, const Ticket &ticket);
void showEvidence(QWidget *parent, const Ticket &ticket, const QString &reason, const OutputAnchor &anchor = {});
