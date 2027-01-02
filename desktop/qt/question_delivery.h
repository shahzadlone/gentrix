#pragma once

#include "search.h"

#include <QSet>
#include <QTime>
#include <QTimer>
#include <QToolButton>
#include <QVariantAnimation>

class DeskScene;

struct SessionQuestions {
    QSet<QString> keys;
    int oldest = 0; // One-based position in the active Inbox, zero if absent.
    bool operator==(const SessionQuestions &) const = default;
};

struct DeliverySample {
    static QString sourceFor(const QJsonObject &scope);
    static DeliverySample parse(const QJsonObject &data, const QJsonObject &owner, bool grouped, const QString &expected);

    QString source;
    QSet<QString> active;
    QHash<QString, SessionQuestions> matches;
    int snoozed = 0;
    bool verified = false, replaced = false;
};

// Only revision and optional session fingerprints accompany counts. A badge is a
// sample, never a source of routes or authority to read a question.
class QuestionDelivery final : public QToolButton {
    Q_OBJECT
public:
    explicit QuestionDelivery(DeskScene *scene);
    void configure(const QJsonObject &profile);
    void inspect(QWidget *parent, const QJsonObject &instance, const LinkedPreview &preview);
    static bool quietAt(QTime now, QTime from, QTime until);
    void groupPins(bool present) { groupedPins = present; }

signals:
    void changed();
    void sessions(const QHash<QString, SessionQuestions> &matches, bool known, bool following);

private:
    void paintEvent(QPaintEvent *event) override;
    void enterEvent(QEnterEvent *event) override;
    void leaveEvent(QEvent *event) override;
    void updateExpiry();
    void dismiss();
    void hideEvent(QHideEvent *event) override;
    void settle();
    void check();
    void stop();
    void receive(const QJsonObject &data, bool grouped);
    void publish();
    void cancelSummary();
    void render();
    bool muted() const;

    DeskScene *scene;
    QVariantAnimation pulse{this};
    QJsonObject owner, policy;
    QString source, status;
    QSet<QString> active, pending, shown;
    QTimer next, group, expire{this};
    int remaining = 0;
    bool hovered = false, inspecting = false;
    QObject *reader = nullptr;
    bool verified = false, paused = false, due = false;
    bool groupedPins = false;
};
