#include "output_search.h"
#include "announce.h"
#include "colors.h"
#include "fetch.h"
#include "keys.h"
#include "local_field.h"
#include "palette.h"
#include "recovery.h"
#include "visible_choice.h"
#include "scan_tabs.h"

#include <QApplication>
#include <QCheckBox>
#include <QComboBox>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QSet>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <algorithm>
#include <utility>

namespace {
class Match final : public QTreeWidgetItem {
public:
    Match(QTreeWidget *parent, const QJsonObject &record, const QJsonObject &hit, const QString &field, int start, int end)
        : QTreeWidgetItem(parent), ticket{hit["space"].toString(), hit["tab"].toString(), hit["task"].toString(),
                                         hit["target"].toObject(), hit["tabRevision"].toString()},
          field(field), rangeStart(start), rangeEnd(end),
          interrupted(record["ownerUnavailable"].toBool() || hit["ownerUnavailable"].toBool()),
          active(!interrupted && hit["state"] == "open")
    {
        const auto point = [](const QJsonObject &p) { return QPoint(p["column"].toInt(), p["row"].toInt()); };
        anchor.frame = hit["frame"].toString();
        pin = hit["pin"].toObject();
        if (field.isEmpty()) {
            anchor.start = point(hit["start"].toObject());
            anchor.end = point(hit["end"].toObject());
            anchor.top = anchor.start.y() - 3;
        }
        setText(0, record["purpose"].toString("Terminal"));
        setText(1, record["spaceName"].toString());
        const QString state = hit["state"] == "open" ? "Open" : hit["state"] == "ended" ? "Ended" : "Parked";
        setText(2, interrupted ? state + " · Owner unavailable" : state);
        setText(3, !pin.isEmpty() ? "Linked prompt" : !field.isEmpty() ? "Last " + field : anchor.start.y() < 0 ? QString("History %1").arg(anchor.start.y()) :
            QString(hit["alternate"].toBool() ? "Alternate %1" : "Screen %1").arg(anchor.start.y() + 1));
        setText(4, ticket.task.left(10));
        setText(5, scanProject(record));
        setToolTip(5, text(5));
    }

    QVariant data(int column, int role) const override
    {
        if (column != 0 || role != Qt::AccessibleDescriptionRole || !treeWidget())
            return QTreeWidgetItem::data(column, role);
        // Equal purposes need exact addresses on the result cell, not in the
        // scan announcement. Neither surface includes the matched text.
        auto description = QString("Result %1 of %2 · Local · ").arg(treeWidget()->indexFromItem(this).row() + 1)
            .arg(treeWidget()->topLevelItemCount()) + text(1) + " · " + text(2) + " · " + text(3);
        if (pin.isEmpty()) description += " · Frame " + anchor.frame;
        description += " · Space " + ticket.space + " · Tab " + ticket.tab + " · task:" + ticket.task + " · Pane " + ticket.pane();
        description += " · Project: " + text(5);
        if (!active) description += " · Read only";
        return description;
    }

    Ticket ticket;
    OutputAnchor anchor;
    QJsonObject pin;
    QString field;
    int rangeStart, rangeEnd;
    bool interrupted, active;
};

// Offsets into verified text, never screen coordinates. No fallback to a
// terminal, newer prompt or another physical document when a cut is gone.
void readPrivateMatch(QDialog *parent, const Match &hit, const QString &literal, const QJsonObject &instance)
{
    const auto pin = hit.pin;
    const auto field = hit.field;
    const bool prompt = field == "prompt";
    const auto task = hit.ticket.task;
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setAttribute(Qt::WA_WindowPropagation);
    dialog->setObjectName(field + "Match");
    dialog->setWindowTitle(prompt ? "Linked Gents prompt · Private input" : "Last marked " + field + " · Private display text");
    dialog->resize(720, 320);
    auto *box = new QVBoxLayout(dialog);
    const auto frame = hit.anchor.frame;
    const auto target = hit.ticket.target;
    const int start = hit.rangeStart, end = hit.rangeEnd;
    box->addWidget(new QLabel("task:" + task + (prompt ? QString(" · Saved request") : " · Frame " + frame)));
    auto *status = new QLabel(prompt ? "Checking the original linked prompt…" : "Checking the original " + field + "…");
    status->setObjectName(field + "Status");
    status->setWordWrap(true);
    box->addWidget(status);
    auto *text = new QPlainTextEdit;
    text->setObjectName(field + "Text");
    text->setAccessibleName(prompt ? "Verified input for the linked request" : "Displayed " + field + " at the matching frame");
    text->setAcceptDrops(false);
    text->setReadOnly(true);
    box->addWidget(text, 1);
    auto *close = new QPushButton("Back to matches");
    close->setAutoDefault(false);
    box->addWidget(close, 0, Qt::AlignRight);
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    dialog->open();
    text->setFocus();
    QStringList args = prompt ? QStringList{"gents", "linked-prompt", "task:" + task} : QStringList{field + "-at", hit.ticket.pane(), frame};
    args << "--target" << QString::fromUtf8(QJsonDocument(target).toJson(QJsonDocument::Compact))
         << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
    fetch(dialog, args, [=](const QJsonObject &data) {
        if (!dialog->isVisible()) return;
        const auto raw = data[field].toString();
        const bool verified = prompt ? data["pin"] == pin && data["task"] == task : data["frame"] == frame;
        if (!verified || data["target"] != target || end > raw.size() || QStringView(raw).sliced(start, end - start) != literal) {
            const auto issue = data["refused"].toString();
            if (prompt) status->setText(issue == "stale" ? "This prompt no longer matches. Scan again." : gentsRepair(issue));
            else status->setText(issue == "gap" ? "The frame changed. Scan again to check the current " + field + "." :
                "Original marked " + field + " unavailable. No other text was opened.");
            return;
        }
        QString display;
        const QStringView body(raw);
        appendVisible(display, body.left(start));
        const int begin = display.size();
        appendVisible(display, body.sliced(start, end - start));
        const int finish = display.size();
        appendVisible(display, body.sliced(end));
        text->setPlainText(display);
        auto cursor = text->textCursor();
        cursor.setPosition(begin);
        cursor.setPosition(finish, QTextCursor::KeepAnchor);
        text->setTextCursor(cursor);
        text->centerCursor();
        status->setText(prompt ? "Stored Gents input · Not proof of delivery. No read mark changed." :
            "Terminal-reported boundaries · Soft wraps joined · Not proof of execution. No input sent.");
    }, prompt ? QJsonDocument(pin).toJson(QJsonDocument::Compact) : QByteArray());
}

class OutputSearch final : public QDialog {
public:
    OutputSearch(QWidget *parent, const QJsonObject &snapshot, const SearchFilter &scope,
                 const QJsonObject &keys, std::function<void(Ticket)> jump) : QDialog(parent), projects(scope.projects)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("outputSearch");
        setWindowTitle("Find in terminal output · Local");
        resize(800, 480);
        deskStyle(this, "rows(tasks)");
        const auto layout = snapshot["layout"].toObject();
        instance = layout["instance"].toObject();
        revision = layout["revision"].toString();
        for (const auto &v : snapshot["results"].toArray()) {
            const auto entry = v.toObject();
            if (SearchFilter::includesProject(projects, entry)) tasks.insert(entry["task"].toString(), entry);
        }
        for (const auto &v : layout["tabs"].toArray()) {
            const auto tab = v.toObject();
            const auto id = tab["id"].toString();
            revisions.insert(id, tab["revision"].toString());
        }
        auto *box = new QVBoxLayout(this);
        source->setObjectName("outputSource");
        source->setAccessibleName("Private text to scan");
        source->addItem("Screen output");
        source->addItem("Last marked command", "command");
        source->addItem("Last marked output", "output");
        source->addItem("Linked Gents prompts", "prompt");
        privacy->setWordWrap(true);
        box->addWidget(privacy);
        auto *projectBar = new QHBoxLayout;
        auto *bindings = new QLineEdit(projects.isEmpty() ? QStringLiteral("All projects") : projects.join(", "));
        bindings->setObjectName("outputProjects");
        bindings->setAccessibleName("Projects to scan, change in Search");
        bindings->setReadOnly(true);
        bindings->setCursorPosition(0);
        projectBar->addWidget(new QLabel(projects.isEmpty() ? QStringLiteral("Projects:") : QString("Projects (%1):").arg(projects.size())));
        projectBar->addWidget(bindings, 1);
        projectBar->addWidget(new QLabel("Change in Search"));
        box->addLayout(projectBar);
        auto *scopeBar = new QHBoxLayout;
        space->setObjectName("outputSpace");
        space->setAccessibleName("Space to scan");
        space->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        space->addItem("All spaces");
        space->addItem("Home", layout["space"].toString());
        for (const auto &v : layout["spaces"].toArray())
            space->addItem(v.toObject()["name"].toString(), v.toObject()["id"].toString());
        state->setObjectName("outputState");
        state->setAccessibleName("Tab state to scan");
        state->addItems({"All states", "Open", "Parked", "Ended"});
        if (!scope.space.isEmpty()) {
            if (space->findData(scope.space) < 0) space->addItem("Unavailable space", scope.space);
            space->setCurrentIndex(space->findData(scope.space));
        }
        state->setCurrentIndex(qMax(0, state->findText(scope.state)));
        recent->setObjectName("outputRecent");
        scopeBar->addWidget(source);
        scopeBar->addWidget(space, 1);
        scopeBar->addWidget(state, 1);
        scopeBar->addWidget(recent);
        box->addLayout(scopeBar);
        tabFilter->setObjectName("outputTab");
        box->addWidget(tabFilter);
        tabFilter->pin = scope.tab;
        tabFilter->load(snapshot, projects);
        tabFilter->list(scope.space, scope.state);
        space->setEnabled(tabFilter->currentIndex() == 0);
        state->setEnabled(tabFilter->currentIndex() == 0);
        auto *bar = new QHBoxLayout;
        query->setObjectName("outputQuery");
        query->setAccessibleName("Case-sensitive terminal text");
        query->setPlaceholderText("Exact text · case sensitive · spaces count");
        query->setInputMethodHints(Qt::ImhSensitiveData | Qt::ImhNoPredictiveText);
        scan->setObjectName("outputScan");
        scan->setAutoDefault(false);
        bar->addWidget(query, 1);
        bar->addWidget(scan);
        box->addLayout(bar);
        status->setObjectName("outputCoverage");
        status->setWordWrap(true);
        box->addWidget(status);
        rows->setObjectName("outputMatches");
        rows->setAccessibleName("Terminal matches without text");
        rows->setRootIsDecorated(false);
        rows->setHeaderLabels({"Purpose", "Space", "State", "First row", "Task", "Project"});
        rows->header()->setSectionResizeMode(QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        installListKeys(query, rows, keys, ListEntry::FirstIfEmpty);
        query->installEventFilter(this);
        rows->installEventFilter(this);
        details->setObjectName("outputMatchDetails");
        details->setMinimumHeight(2 * details->fontMetrics().lineSpacing());
        details->setWordWrap(true);
        details->setTextFormat(Qt::PlainText);
        details->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(details);
        auto *actions = new QHBoxLayout;
        auto *hint = choiceHint(rows);
        hint->setWordWrap(true);
        actions->addWidget(hint, 1);
        read->setObjectName("outputRead");
        go->setObjectName("outputJump");
        recovery->setObjectName("outputRecovery");
        auto *close = new QPushButton("Back to Search");
        for (auto *button : {read, go, recovery, close}) {
            button->setAutoDefault(false);
            actions->addWidget(button);
        }
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QTreeWidget::currentItemChanged, this, &OutputSearch::select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &OutputSearch::select);
        connect(query, &QLineEdit::textChanged, this, &OutputSearch::invalidate);
        const auto scopeChanged = [this] {
            tabFilter->list(space->currentData().toString(), state->currentIndex() ? state->currentText() : QString());
            invalidate();
        };
        connect(space, &QComboBox::currentIndexChanged, this, scopeChanged);
        connect(state, &QComboBox::currentIndexChanged, this, scopeChanged);
        connect(tabFilter, &QComboBox::currentIndexChanged, this, [this](int index) {
            // Changing a broader filter must not silently drop a tab pin.
            tabFilter->choose();
            space->setEnabled(index == 0);
            state->setEnabled(index == 0);
            invalidate();
        });
        connect(recent, &QCheckBox::toggled, this, &OutputSearch::invalidate);
        connect(source, &QComboBox::currentIndexChanged, this, &OutputSearch::invalidate);
        activation.bind(scan, [this] { start(); });
        choice.bind(read, hint, [this] {
            const auto *m = current();
            if (!m->field.isEmpty()) readPrivateMatch(this, *m, query->text(), instance);
            else showEvidence(this, m->ticket, "Output match · Frame " + m->anchor.frame + " · No job started.", m->anchor);
        });
        choice.bind(recovery, hint, [this] { inspectOwnerLoss(this, current()->ticket); });
        choice.bind(go, hint, [this, jump = std::move(jump)] {
            const auto ticket = current()->ticket;
            if (acceptLayer(this, qobject_cast<QDialog *>(parentWidget()))) jump(ticket);
        });
        invalidate();
        open();
        query->setFocus();
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        return activation.filter(object, event, object == query ? scan : nullptr);
    }

    Match *current() const
    {
        auto *m = static_cast<Match *>(rows->currentItem());
        return m && m->isSelected() && !m->isHidden() ? m : nullptr;
    }

    void select()
    {
        activation.cancel();
        const auto *m = current();
        const bool lost = m && m->interrupted;
        if ((!m && read->hasFocus()) || ((!m || !m->active) && go->hasFocus()) || (!lost && recovery->hasFocus()))
            query->setFocus();
        read->setEnabled(m);
        go->setEnabled(m && m->active);
        go->setVisible(!lost);
        recovery->setVisible(lost);
        recovery->setEnabled(lost);
        if (!m) {
            if (prompts() && rows->topLevelItemCount()) details->setText("Press Down to choose a task. No prompt selected.");
            else details->clear();
            return;
        }
        details->setText("task:" + m->ticket.task + (prompts() ? QString(" · Linked request") : " · Frame " + m->anchor.frame) +
            " · Project: " + m->text(5) + "\nPane: " + m->ticket.pane() + (lost ? QString(" · Owner unavailable. Read only. Nothing restarted.") :
                !m->active ? QString(" · Read only. No recovery or restart.") : prompts() ?
                QString(" · Jump focuses the terminal, not the conversation.") : QString(" · Jump opens the current task, not the old frame.")));
    }

    QString field() const { return source->currentData().toString(); }
    bool prompts() const { return field() == "prompt"; }

    void invalidate()
    {
        delete pending;
        pending = nullptr;
        recent->setVisible(field().isEmpty());
        setWindowTitle(prompts() ? "Find in linked Gents prompts · Local" : "Find in terminal output · Local");
        rows->setAccessibleName(prompts() ? "Linked task matches without text" : "Terminal matches without text");
        query->setAccessibleName(prompts() ? "Case-sensitive Gents prompt text" : "Case-sensitive terminal text");
        scan->setText(prompts() ? "Scan prompts" : "Scan");
        rows->headerItem()->setText(3, field().isEmpty() ? "First row" : "Source");
        privacy->setText(prompts() ?
            "Scan prompts reads private input from Gents for saved task links in this scope only. Up to 8 distinct requests. "
            "The query stays local. No terminal output, replies or read marks." : !field().isEmpty() ?
            "Scan checks only the last complete " + field() + " marked by each terminal (OSC 133). No screen fallback. "
            "The query stays local. Reading a match reveals that private " + field() + "." :
            "Scan reads the selected terminals’ current screens, not files or saved snapshots. "
            "One match per task. The query stays local. Reading a match may reveal private output.");
        if (rows->hasFocus() || details->hasFocus() || scan->hasFocus()) query->setFocus();
        rows->clear();
        select();
        scan->setEnabled(tabFilter->currentIndex() >= 0 && !query->text().isEmpty());
        status->setText(tabFilter->currentIndex() < 0 ? "Tab changed or unavailable. Choose a scope before scanning." :
                        "Choose Scan or release Enter in the query. No automatic searches.");
    }

    void reportScan(const QString &message)
    {
        status->setText(message);
        if (isActiveWindow() && QApplication::activeModalWidget() == this) announce(status, message);
    }

    void start()
    {
        const auto literal = query->text();
        const auto input = literal.toUtf8();
        if (input.size() > 4096 || std::any_of(literal.cbegin(), literal.cend(), [](QChar c) { return c.category() == QChar::Other_Control; })) {
            reportScan("Use up to 4096 UTF-8 bytes without control characters.");
            return;
        }
        invalidate();
        pending = new QObject(this);
        scan->setEnabled(false);
        const auto kind = field();
        status->setText(prompts() ? "Checking linked prompts…" : kind.isEmpty() ? "Checking the selected screens…" : "Checking marked " + kind + "…");
        QStringList args = prompts() ? QStringList{"gents", "search-linked"} : QStringList{"search-output"};
        args << "--layout" << revision;
        const auto here = space->currentData().toString();
        const auto filter = state->currentIndex() ? state->currentText().toLower() : QString();
        const auto tab = tabFilter->pin.id;
        if (!projects.isEmpty()) args << "--projects" << projects.join(',');
        if (!here.isEmpty()) args << "--space" << here;
        if (!filter.isEmpty()) args << "--state" << filter;
        if (!tab.isEmpty()) args << "--tab" << tab;
        if (!prompts() && !kind.isEmpty()) args << "--" + kind;
        else if (kind.isEmpty() && recent->isChecked()) args << "--recent" << "64";
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        fetch(pending, args, [this, kind, here, filter, tab](const QJsonObject &data) {
            if (!isVisible()) return;
            pending->deleteLater();
            pending = nullptr;
            scan->setEnabled(!query->text().isEmpty());
            if (data["instance"] != instance || data["revision"] != revision || !data["results"].isArray() ||
                (kind == "command") != data.contains("missingCommands") || (kind == "output") != data.contains("missingOutputs") ||
                prompts() != data.contains("unlinked") || (tab.isEmpty() ? data.contains("tab") : data["tab"] != tab) ||
                (projects.isEmpty() ? data.contains("projects") : data["projects"] != QJsonArray::fromStringList(projects))) {
                reportScan(data["refused"] == "stale" ? "Layout changed. Reopen Search before scanning again." :
                    prompts() ? gentsRepair(data["refused"].toString()) :
                    !kind.isEmpty() && data["refused"] == "unsupported" ? "This keeper does not support marked ranges." :
                    "Scan unavailable. No verified results.");
                return;
            }
            const auto stateOf = [](const QJsonObject &entry) {
                return entry["ended"].toBool() ? "ended" : entry["parked"].toBool() ? "parked" : "open";
            };
            QSet<QString> eligible;
            for (auto it = tasks.cbegin(); it != tasks.cend(); ++it) {
                const auto &entry = it.value();
                if ((here.isEmpty() || entry["space"] == here) && (tab.isEmpty() || entry["tab"] == tab) &&
                    (filter.isEmpty() || filter == stateOf(entry))) eligible.insert(it.key());
            }
            const auto results = data["results"].toArray();
            const int scanned = data["scanned"].toInt(-1);
            if (data["eligible"].toInt(-1) != eligible.size() || scanned < results.size() || scanned > eligible.size()) {
                reportScan("The original tasks could not be verified. Reopen Search.");
                return;
            }
            const auto startKey = kind + "Start", endKey = kind + "End";
            for (const auto &value : results) {
                const auto hit = value.toObject();
                const auto task = hit["task"].toString();
                const auto entry = tasks.value(task);
                const auto start = hit[startKey].toInt(-1), end = hit[endKey].toInt(-1);
                if (!eligible.remove(task) || hit["state"] != stateOf(entry) ||
                    (prompts() ? hit["pin"].toObject().isEmpty() : hit.contains("pin") || hit["frame"].toString().isEmpty()) ||
                    (kind.isEmpty() ? !hit["start"].isObject() || !hit["end"].isObject() : start < 0 || end != qint64(start) + query->text().size()) ||
                    hit["target"] != entry["target"] || hit["space"] != entry["space"] ||
                    hit["tab"] != entry["tab"] || hit["tabRevision"] != revisions.value(hit["tab"].toString())) {
                    invalidate();
                    reportScan("The original tasks could not be verified. Reopen Search.");
                    return;
                }
                new Match(rows, entry, hit, kind, start, end);
            }
            rows->setCurrentItem(prompts() && rows->topLevelItemCount() > 1 ? nullptr : rows->topLevelItem(0));
            QString summary = QString("%1 matched · %2 of %3 scanned").arg(rows->topLevelItemCount())
                .arg(data["scanned"].toInt()).arg(data["eligible"].toInt());
            if (data["limited"].toBool()) summary += " · Scan limit reached. Narrow the scope.";
            if (prompts()) {
                summary += QString(" · %1 unlinked").arg(data["unlinked"].toInt());
                if (const int missing = data["unavailable"].toInt())
                    summary += QString(" · %1 %2 unavailable").arg(missing).arg(missing == 1 ? "prompt" : "prompts");
                if (!rows->currentItem()) select();
                const auto issues = data["issues"].toArray();
                if (!issues.isEmpty()) summary += "\n" + gentsRepair(issues.first().toString());
            } else if (const int lost = data["unavailable"].toInt()) {
                summary += QString(" · %1 %2 unavailable").arg(lost).arg(lost == 1 ? "frame" : "frames");
            }
            if (const int missing = data[kind == "output" ? "missingOutputs" : "missingCommands"].toInt())
                summary += QString(" · %1 without a complete mark").arg(missing);
            if (const int unsupported = data[kind == "output" ? "unsupportedOutputs" : "unsupportedCommands"].toInt())
                summary += QString(" · %1 unsupported").arg(unsupported);
            if (data["historyGaps"].toInt()) summary += " · Earlier history lost";
            if (recent->isChecked() && data["alternateScreens"].toInt()) summary += " · Alternate screens have no history";
            if (rows->currentItem()) summary += " · Enter on a selected row reads the match";
            else if (rows->topLevelItemCount()) summary += " · Press Down to choose a task";
            reportScan(summary);
        }, input);
    }

    const QStringList projects;
    QJsonObject instance;
    QString revision;
    QHash<QString, QJsonObject> tasks;
    QHash<QString, QString> revisions;
    ScanTabs *tabFilter = new ScanTabs;
    QComboBox *source = new QComboBox, *space = new QComboBox, *state = new QComboBox;
    QLabel *privacy = new QLabel;
    QCheckBox *recent = new QCheckBox("Include 64 recent rows");
    QLineEdit *query = new LocalField;
    QTreeWidget *rows = new QTreeWidget;
    QLabel *status = new QLabel, *details = new QLabel;
    QPushButton *scan = new QPushButton("Scan"), *read = new QPushButton("Read match…"), *go = new QPushButton("Jump");
    QPushButton *recovery = new QPushButton("Recovery details…");
    ListActivation activation{this, rows, read};
    VisibleChoice choice{rows, activation};
    QObject *pending = nullptr;
};
} // namespace

void searchOutput(QWidget *parent, const QJsonObject &snapshot, const SearchFilter &scope,
                  const QJsonObject &keys, std::function<void(Ticket)> jump)
{
    new OutputSearch(parent, snapshot, scope, keys, std::move(jump));
}
