#include "output_search.h"
#include "colors.h"
#include "fetch.h"
#include "keys.h"
#include "list_activation.h"

#include <QCheckBox>
#include <QComboBox>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QPushButton>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <algorithm>

namespace {
class Match final : public QTreeWidgetItem {
public:
    Match(QTreeWidget *parent, const QJsonObject &record, const QJsonObject &hit)
        : QTreeWidgetItem(parent), ticket{hit["space"].toString(), hit["tab"].toString(), hit["task"].toString(),
                                         hit["target"].toObject(), hit["tabRevision"].toString()},
          active(hit["state"] == "open")
    {
        const auto point = [](const QJsonObject &p) { return QPoint(p["column"].toInt(), p["row"].toInt()); };
        anchor.frame = hit["frame"].toString();
        anchor.start = point(hit["start"].toObject());
        anchor.end = point(hit["end"].toObject());
        anchor.top = anchor.start.y() - 3;
        setText(0, record["purpose"].toString("Terminal"));
        setText(1, record["spaceName"].toString());
        setText(2, active ? "Open" : hit["state"] == "ended" ? "Ended" : "Parked");
        setText(3, anchor.start.y() < 0 ? QString("History %1").arg(anchor.start.y()) :
            QString(hit["alternate"].toBool() ? "Alternate %1" : "Screen %1").arg(anchor.start.y() + 1));
        setText(4, ticket.task.left(10));
    }
    Ticket ticket;
    OutputAnchor anchor;
    bool active;
};

class OutputSearch final : public QDialog {
public:
    OutputSearch(QWidget *parent, const QJsonObject &snapshot, const SearchFilter &scope,
                 const QJsonObject &keys, std::function<void(Ticket)> jump) : QDialog(parent)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("outputSearch");
        setWindowTitle("Find in terminal output · Local");
        resize(800, 480);
        deskStyle(this, "QTreeWidget::item { padding: 5px; } QTreeWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }");
        const auto layout = snapshot["layout"].toObject();
        instance = layout["instance"].toObject();
        revision = layout["revision"].toString();
        for (const auto &v : snapshot["results"].toArray()) {
            const auto entry = v.toObject();
            tasks.insert(entry["task"].toString(), entry);
        }
        for (const auto &v : layout["tabs"].toArray()) {
            const auto tab = v.toObject();
            revisions.insert(tab["id"].toString(), tab["revision"].toString());
        }
        auto *box = new QVBoxLayout(this);
        auto *privacy = new QLabel("Scan reads the selected terminals’ current screens, not files or saved snapshots. "
                                   "One match per task. The query stays local. Reading a match may reveal private output.");
        privacy->setWordWrap(true);
        box->addWidget(privacy);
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
        space->setCurrentIndex(qMax(0, space->findData(scope.space)));
        state->setCurrentIndex(qMax(0, state->findText(scope.state)));
        recent->setObjectName("outputRecent");
        scopeBar->addWidget(space, 1);
        scopeBar->addWidget(state, 1);
        scopeBar->addWidget(recent);
        box->addLayout(scopeBar);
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
        rows->setHeaderLabels({"Purpose", "Space", "State", "First row", "Task"});
        rows->header()->setSectionResizeMode(QHeaderView::Stretch);
        box->addWidget(rows, 1);
        installListKeys(query, rows, keys);
        query->installEventFilter(this);
        rows->installEventFilter(this);
        details->setObjectName("outputMatchDetails");
        details->setWordWrap(true);
        details->setTextFormat(Qt::PlainText);
        details->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        box->addWidget(details);
        auto *actions = new QHBoxLayout;
        actions->addStretch();
        read->setObjectName("outputRead");
        go->setObjectName("outputJump");
        auto *close = new QPushButton("Back to Search");
        for (auto *button : {read, go, close}) {
            button->setAutoDefault(false);
            actions->addWidget(button);
        }
        box->addLayout(actions);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QTreeWidget::currentItemChanged, this, &OutputSearch::select);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &OutputSearch::select);
        connect(query, &QLineEdit::textChanged, this, &OutputSearch::invalidate);
        connect(space, &QComboBox::currentIndexChanged, this, &OutputSearch::invalidate);
        connect(state, &QComboBox::currentIndexChanged, this, &OutputSearch::invalidate);
        connect(recent, &QCheckBox::toggled, this, &OutputSearch::invalidate);
        activation.bind(scan, [this] { start(); });
        activation.bind(read, [this] {
            const auto *m = current();
            showEvidence(this, m->ticket, "Output match · Frame " + m->anchor.frame + " · No job started.", m->anchor);
        });
        activation.bind(go, [this, jump = std::move(jump)] {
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
        if ((!m && read->hasFocus()) || ((!m || !m->active) && go->hasFocus())) query->setFocus();
        read->setEnabled(m);
        go->setEnabled(m && m->active);
        if (!m) {
            details->clear();
            return;
        }
        details->setText("task:" + m->ticket.task + " · Frame " + m->anchor.frame + "\nPane: " + m->ticket.pane() +
            (m->active ? " · Jump opens the current task, not the old frame." : " · Read only. No recovery or restart."));
    }

    void invalidate()
    {
        changed = true;
        if (rows->hasFocus() || details->hasFocus() || scan->hasFocus()) query->setFocus();
        rows->clear();
        select();
        scan->setEnabled(!pending && !query->text().isEmpty());
        status->setText("Choose Scan or release Enter in the query to read output. No automatic searches.");
    }

    void start()
    {
        const auto literal = query->text();
        const auto input = literal.toUtf8();
        if (input.size() > 4096 || std::any_of(literal.cbegin(), literal.cend(), [](QChar c) { return c.category() == QChar::Other_Control; })) {
            status->setText("Use up to 4096 UTF-8 bytes without control characters.");
            return;
        }
        pending = true;
        invalidate();
        changed = false;
        status->setText("Checking the selected screens…");
        QStringList args{"search-output", "--layout", revision};
        if (space->currentIndex())
            args << "--space" << space->currentData().toString();
        if (state->currentIndex())
            args << "--state" << state->currentText().toLower();
        if (recent->isChecked())
            args << "--recent" << "64";
        args << "--instance" << instance["boot"].toString() << instance["keeper"].toString();
        fetch(this, args, [this](const QJsonObject &data) {
            if (!isVisible()) return;
            pending = false;
            scan->setEnabled(!query->text().isEmpty());
            if (changed)
                return;
            if (data["instance"] != instance || data["revision"] != revision || !data["results"].isArray()) {
                status->setText(data["refused"] == "stale" ? "Layout changed. Reopen Search before scanning again."
                                                         : "Scan unavailable. No verified results.");
                return;
            }
            for (const auto &value : data["results"].toArray()) {
                const auto hit = value.toObject();
                const auto entry = tasks.value(hit["task"].toString());
                if (entry.isEmpty() || hit["target"] != entry["target"] || hit["space"] != entry["space"] ||
                    hit["tab"] != entry["tab"] || hit["tabRevision"] != revisions.value(hit["tab"].toString())) {
                    invalidate();
                    status->setText("The original tasks could not be verified. Reopen Search.");
                    return;
                }
                new Match(rows, entry, hit);
            }
            rows->setCurrentItem(rows->topLevelItem(0));
            QString summary = QString("%1 matched · %2 of %3 scanned").arg(rows->topLevelItemCount())
                .arg(data["scanned"].toInt()).arg(data["eligible"].toInt());
            if (data["limited"].toBool()) summary += " · Scan limit reached. Narrow the scope.";
            if (data["unavailable"].toInt()) summary += " · Some frames unavailable";
            if (data["historyGaps"].toInt()) summary += " · Earlier history lost";
            if (recent->isChecked() && data["alternateScreens"].toInt()) summary += " · Alternate screens have no history";
            if (rows->currentItem()) summary += " · Enter on a selected row reads the match";
            status->setText(summary);
        }, input);
    }

    QJsonObject instance;
    QString revision;
    QHash<QString, QJsonObject> tasks;
    QHash<QString, QString> revisions;
    QComboBox *space = new QComboBox, *state = new QComboBox;
    QCheckBox *recent = new QCheckBox("Include 64 recent rows");
    QLineEdit *query = new QLineEdit;
    QTreeWidget *rows = new QTreeWidget;
    QLabel *status = new QLabel, *details = new QLabel;
    QPushButton *scan = new QPushButton("Scan"), *read = new QPushButton("Read match…"), *go = new QPushButton("Jump");
    ListActivation activation{this, rows, read};
    bool pending = false, changed = false;
};
} // namespace

void searchOutput(QWidget *parent, const QJsonObject &snapshot, const SearchFilter &scope,
                  const QJsonObject &keys, std::function<void(Ticket)> jump)
{
    new OutputSearch(parent, snapshot, scope, keys, std::move(jump));
}
