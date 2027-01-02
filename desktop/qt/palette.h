#pragma once

#include "review_log.h"
#include "search.h"

#include <QJsonArray>
#include <QJsonObject>
#include <QSet>
#include <QStringList>
#include <functional>

class QWidget;
class QDialog;

// Local evidence, sampled on demand. No lookup by focus or window title.
struct OperationWindow {
    QString id;
    std::function<QJsonObject(const QString &layoutRevision)> sample;
};
void showOperation(QWidget *parent, const QJsonObject &instance, const Ticket &ticket, const QJsonObject &keys,
                   OperationWindow window);
void showGents(QWidget *parent, const QJsonObject &instance, const QJsonObject &verified = {}, bool writable = false,
               const Ticket *origin = nullptr, const LinkedPreview &preview = {}, const ReviewLog &record = {});
void inspectGentsSession(QWidget *parent, const QJsonObject &instance, const QJsonObject &scope, const LinkedPreview &preview);
void showSessionTasks(QWidget *parent, const QJsonObject &instance, const QJsonObject &scope, const LinkedPreview &preview);
void chooseGentsForMap(QDialog *parent, const QJsonObject &instance, const QString &entry,
                       std::function<void(const QJsonObject &)> selected);
bool showGentsBookmark(QWidget *parent, const QJsonObject &instance, const QJsonObject &entry,
                       const QJsonObject &sample, const QString &description);
QString gentsRepair(const QString &issue);
void inspectGentsLink(QWidget *parent, const QJsonObject &instance, const QString &task, const QJsonObject &target,
                      std::function<void(const QString &)> report = {});
enum class InboxSelection { None, OldestActive };
void showGentsInbox(QWidget *parent, const QJsonObject &instance, const LinkedPreview &preview,
                    InboxSelection selection = InboxSelection::None);
class QComboBox;
struct GatherOrigin {
    QString path;
    QJsonObject link; // Only the original task and its physical target; empty for a pin.
};
struct GatherSession {
    QJsonObject scope;
    QList<GatherOrigin> origins;
    QSet<QString> questions;
    QString description() const;
    void fillPaths(QComboBox *path) const;
};
void showGather(QWidget *parent, const QJsonObject &instance, QList<GatherSession> sessions, bool counted,
                const LinkedPreview &preview);
struct SessionSample {
    struct Observation { QString state, agent, requests; };
    QHash<QJsonValue, Observation> listed;
    QJsonArray sessions; // Issuer order, shared with the response during the observation.
    QString when, error;
    bool verified = false;
    Observation session(const QJsonObject &scope) const;
};
void readGentsSessions(QObject *reader, const QJsonObject &instance, std::function<void(const SessionSample &)> done);
struct QuestionCounts {
    QHash<QString, QSet<QString>> byTask;
    QString status;
    bool verified = false;
};
void checkTaskQuestions(QObject *owner, const QJsonObject &instance, const QString &revision,
                        std::function<void(QuestionCounts)> done);
void showCountedQuestions(QWidget *parent, const QJsonObject &instance, const LinkedPreview &preview,
                          const QString &source, const QSet<QString> &keys);

// 1-based, like the command names. Zero means this isn't a position.
inline int taskPosition(const QString &id)
{
    return id.size() == 6 && id.startsWith("task.") && id.back() >= '1' && id.back() <= '9'
        ? id.back().digitValue() : 0;
}

struct DeskCommand {
    QString id, title, detail, shortcut;
    bool available, bindable;
    std::function<void()> open;
};

using SettingsRoute = std::function<void(QWidget *, const QString &setting, const QString &action)>;
using ExplainRoute = std::function<void(QWidget *, const DeskCommand &, bool setting)>;
void openPalette(QDialog *search, const QJsonObject &keyboard, const QString &context, QList<DeskCommand> commands,
                 QStringList &recent, SettingsRoute settings, ExplainRoute explain);
