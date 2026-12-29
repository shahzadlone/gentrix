#pragma once

#include "gentrix.h"
#include "pattern.h"
#include <QFutureWatcher>
#include <QTimer>
#include <QWidget>

class QComboBox;
class QLabel;
class QLineEdit;
class QPlainTextEdit;
class HistoryRead;
class QToolButton;

struct FindQuery {
    QString text;
    int casing = 0;
    bool regex = false;
};

// One bar per held cut. The live stream keeps advancing underneath it.
class FindBar final : public QWidget {
    Q_OBJECT
public:
    FindBar(QPlainTextEdit *screen, GxView *view, uint64_t frame, bool alternate);
    ~FindBar() override;
    void open(const FindQuery &lastQuery);
    void cancelPattern();
    bool loading() const { return reader != nullptr; }
    bool cancelled() const { return interrupted; }
    QString coverage() const { return description; }
    void dismiss();
    void step(bool backwards);
    bool extended() const { return historyRows != 0; }
    static QString displayText(QString text);

signals:
    void ready();
    void queryChanged(const FindQuery &query);

private:
    bool eventFilter(QObject *object, QEvent *event) override;
    void readHistory(const QJsonArray &rows, const QString &coverage);
    void index(const QString &description);
    void search();
    void match();
    void publish(int total, const QString &error = {});
    void select();
    QTimer debounce;
    QFutureWatcher<PatternResult> *worker = nullptr;
    QList<PatternResult::Range> ranges;
    Qt::CaseSensitivity sensitivity = Qt::CaseInsensitive;
    QComboBox *casing;
    QToolButton *regex;
    QPlainTextEdit *screen;
    QLineEdit *query;
    QToolButton *next, *previous;
    QLabel *count, *scope;
    HistoryRead *reader = nullptr;
    QString description, text;
    QList<int> seams;
    int historyRows = 0, hits = 0, current = 0, offset = -1;
    bool composing = false, interrupted = false;
};
