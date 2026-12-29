#pragma once

#include "gentrix.h"
#include <QWidget>

class QLabel;
class QLineEdit;
class QPlainTextEdit;
class QSocketNotifier;
class QToolButton;

// One bar per held cut. The live stream keeps advancing underneath it.
class FindBar final : public QWidget {
    Q_OBJECT
public:
    FindBar(QPlainTextEdit *screen, GxView *view, uint64_t frame, bool alternate);
    ~FindBar() override;
    void open(const QString &lastQuery);
    bool loading() const { return fd >= 0; }
    bool cancelled() const { return interrupted; }
    QString coverage() const { return description; }
    void dismiss();
    void step(bool backwards);
    bool extended() const { return historyRows != 0; }
    static QString displayText(QString text);

signals:
    void ready();
    void queryChanged(const QString &text);

private:
    bool eventFilter(QObject *object, QEvent *event) override;
    void stop();
    void readHistory();
    void index(const QString &description);
    void search();
    void select();
    QPlainTextEdit *screen;
    QLineEdit *query;
    QToolButton *next, *previous;
    QLabel *count, *scope;
    QSocketNotifier *notifier = nullptr;
    QByteArray pending;
    QString description, text;
    QList<int> seams;
    int fd = -1, historyRows = 0, hits = 0, current = 0, offset = -1;
    bool composing = false, interrupted = false;
};
