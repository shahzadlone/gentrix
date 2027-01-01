#pragma once

#include "search.h"

#include <QSet>
#include <QTime>
#include <QTimer>
#include <QToolButton>

struct SessionQuestions {
    QSet<QString> keys;
    int oldest = 0; // One-based position in the active Inbox, zero if absent.
    bool operator==(const SessionQuestions &) const = default;
};

// Only revision and optional session fingerprints accompany counts. A badge is a
// sample, never a source of routes or authority to read a question.
class QuestionDelivery final : public QToolButton {
    Q_OBJECT
public:
    QuestionDelivery();
    void configure(const QJsonObject &profile);
    void inspect(QWidget *parent, const QJsonObject &instance, const LinkedPreview &preview);
    static bool quietAt(QTime now, QTime from, QTime until);
    void groupPins(bool present) { groupedPins = present; }

signals:
    void changed();
    void sessions(const QHash<QString, SessionQuestions> &matches, bool known, bool following);

private:
    void check();
    void stop();
    void receive(const QJsonObject &data, bool grouped);
    void publish();
    void cancelSummary();
    void render();
    bool muted() const;

    QJsonObject owner, policy;
    QString source, status;
    QSet<QString> active, pending, shown;
    QTimer next, group, expire;
    QObject *reader = nullptr;
    bool verified = false, paused = false, due = false;
    bool groupedPins = false;
};
