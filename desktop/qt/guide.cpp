#include "guide.h"
#include "announce.h"
#include "colors.h"
#include "fetch.h"
#include "keys.h"
#include "project_diff.h"
#include "search.h"

#include <QDialog>
#include <QJsonArray>
#include <QLabel>
#include <QPushButton>
#include <QScrollArea>
#include <QVBoxLayout>

namespace {
QString shortcut(const KeyTable *keys, const QString &action, const QString &name)
{
    const auto chord = keys->shortcut(action);
    return chord.isEmpty() ? name : name + "  " + chord;
}

QLabel *label(const QString &text)
{
    auto *result = new QLabel(text);
    result->setTextFormat(Qt::PlainText);
    result->setWordWrap(true);
    return result;
}

// Use the workspace's map renderer, search ranking and shortcut reader. No
// preview owns a live Page, a View, a profile draft or an activation route.
class Tour final : public QDialog {
public:
    Tour(QWidget *window, KeyTable *keys, GuideMap map) : QDialog(window), keys(keys), map(std::move(map))
    {
        setObjectName("guidedSetup");
        setWindowTitle("Guided setup · Local practice");
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        resize(540, 445);
        auto *box = new QVBoxLayout(this);
        box->setSpacing(10);
        auto *top = new QHBoxLayout;
        top->addWidget(progress, 1);
        top->addWidget(replay);
        box->addLayout(top);
        body->setWidgetResizable(true);
        body->setFrameShape(QFrame::NoFrame);
        box->addWidget(body, 1);
        warning->hide();
        box->addWidget(warning);
        auto *nav = new QHBoxLayout;
        for (auto *button : {back, pause, next, replay}) {
            button->setAutoDefault(false);
            if (button != replay) nav->addWidget(button);
        }
        next->setDefault(true);
        next->setObjectName("guideNext");
        back->setObjectName("guideBack");
        pause->setObjectName("guidePause");
        replay->setObjectName("guideReplay");
        progress->setObjectName("guideProgress");
        box->addLayout(nav);
        deskStyle(this, "QPushButton { padding: 0 8px; } QLabel#guideTitle { font-size: 20px; font-weight: 600; }"
                        "QPushButton#guideNext { background: palette(highlight); color: palette(highlighted-text); }");
        connect(back, &QPushButton::clicked, this, [this] { moveTo(index - 1); });
        connect(pause, &QPushButton::clicked, this, &QDialog::reject);
        connect(replay, &QPushButton::clicked, this, [this] { moveTo(0); });
        connect(next, &QPushButton::clicked, this, [this] { moveTo(index + 1); });
        loading(true);
        open();
        fetch(this, {"guide"}, [this](const QJsonObject &state) {
            revision = state["revision"].toString();
            const int saved = steps.indexOf(state["position"].toString());
            if (saved >= 0) {
                render(saved);
                progress->setText("Resumed · " + progress->text());
            } else {
                moveTo(0);
            }
        });
    }

private:
    void loading(bool busy)
    {
        next->setEnabled(!busy);
        back->setEnabled(!busy && index > 0);
        replay->setEnabled(!busy && index > 0);
    }

    void moveTo(int step)
    {
        const auto position = steps.value(step, "done");
        if (revision.isEmpty()) {
            unsaved();
            render(step);
            return;
        }
        loading(true);
        fetch(this, {"guide", "set", revision, position}, [this, step, position](const QJsonObject &result) {
            revision = result["revision"].toString();
            if (revision.isEmpty() || result["position"] != position)
                unsaved();
            render(step);
        });
    }

    void unsaved()
    {
        revision.clear();
        warning->setText("Position not saved. Private storage is unavailable or another window changed the guide. Reopen from Search to check.");
        warning->show();
    }

    void render(int step)
    {
        if (step == steps.size()) {
            accept();
            return;
        }
        index = step;
        const auto position = steps.at(step);
        const bool last = step + 1 == steps.size();
        progress->setText(QString("Practice  %1 / %2").arg(step + 1).arg(steps.size()));
        next->setText(last ? "Finish" : "Next");
        auto *page = new QWidget;
        auto *box = new QVBoxLayout(page);
        box->setSpacing(10);
        auto *heading = label({});
        heading->setObjectName("guideTitle");
        box->addWidget(heading);
        auto *caption = label({});
        box->addWidget(caption);
        const Ticket origin{"Practice", "Studio", "editing", {{"pane", "Notes"}, {"run", "original"}}, "2"};
        const QJsonObject other{{"pane", "Logs"}, {"run", "second"}};
        QJsonObject tab{{"id", origin.tab}, {"root", origin.target}};
        const bool proposing = position == "split";
        if (!proposing) {
            const QJsonObject branch{{"anchor", origin.pane()}, {"target", other}, {"side", "right"}};
            tab["splits"] = QJsonArray{branch};
        }
        if (proposing) {
            heading->setText("Preview a split");
            caption->setText(shortcut(keys, "split.right", "Split right") +
                " shows where the next pane would go. The + is a preview. This example never starts a shell or sends input.");
        } else if (position == "pair") {
            heading->setText("Two panes, one tab");
            caption->setText("In the sample Studio tab, Notes stays on the left. The new Logs pane is selected on the right. The tab map shows which pane has focus.");
        } else if (position == "changes") {
            heading->setText("Review a working change");
            caption->setText("Changes → Working compares a file with the index. In this sample, the minus line was removed and the plus line was added. Nothing is staged.");
            box->addWidget(ProjectDiff::practice("Studio / notes.md", "@@ -1,3 +1,3 @@\n # Checks\n-Run locally\n+Run on Linux\n Keep the log\n"));
            box->addWidget(label("Staged compares the index with the last commit. This sample never opens your files."));
        } else if (position == "question") {
            heading->setText("Find the right question");
            caption->setText("Question Inbox lists open Gents questions. These two sample questions share a session. The selected document, logs-42, belongs to request build-42.");
            const QJsonObject owner{{"sessionId", "Checks"}, {"agentDid", "Reviewer"}, {"requesterDid", "You"},
                                    {"nodeDid", "Local"}, {"installation", "Practice"}, {"createdAt", "09:00"}};
            const auto question = [&owner](const QString &doc, const QString &request, const QString &time) {
                return QJsonObject{{"scope", owner}, {"item", QJsonObject{{"documentId", doc}, {"requestId", request},
                    {"createdAt", time}, {"updatedAt", time}}}};
            };
            const auto chosen = question("logs-42", "build-42", "09:07");
            box->addWidget(practiceInbox({question("logs-41", "build-41", "09:05"), chosen}, chosen));
            box->addWidget(label("Reading a question does not answer it. No agent is connected in practice."));
        } else if (position == "source") {
            heading->setText("Follow the linked task");
            caption->setText("In this example you linked build-42 to task:ace041. Search by task address to find the original Logs pane in Studio, not the one in Archive.");
            const Ticket source{origin.space, origin.tab, "ace041", other, origin.revision};
            const QJsonArray matches{
                QJsonObject{{"space", source.space}, {"tab", "Archive"}, {"task", "ace040"}, {"purpose", "Logs"},
                            {"target", QJsonObject{{"pane", "Older"}, {"run", "previous"}}}},
                QJsonObject{{"space", source.space}, {"tab", source.tab}, {"task", source.task},
                            {"purpose", "Logs"}, {"target", source.target}}};
            box->addWidget(practiceSearch("task:" + source.task, matches, source));
        } else if (position == "search") {
            heading->setText("Find the original pane");
            caption->setText(shortcut(keys, "palette", "Search") +
                " previews destinations without typing into them. Both tabs match. The highlighted result is the original Notes pane in Studio.");
            const QJsonArray matches{
                QJsonObject{{"space", origin.space}, {"tab", "Archive"}, {"task", "another"}, {"purpose", "Shell"},
                            {"target", QJsonObject{{"pane", "Draft"}, {"run", "different"}}}},
                QJsonObject{{"space", origin.space}, {"tab", origin.tab}, {"task", origin.task},
                            {"purpose", "Shell"}, {"target", origin.target}}};
            box->addWidget(practiceSearch("Shell", matches, origin));
        } else if (position == "return") {
            heading->setText("Back in Studio");
            caption->setText("Notes is selected again. Logs stays beside it. A jump finds the same task, not a new shell with the same name.");
        } else {
            heading->setText("Preview shortcut import");
            caption->setText("Settings → Shortcuts reads bindings before you decide what to keep. This tmux example only reads a sample line. Your bindings stay as they are.");
            auto *result = label("Reading the sample…");
            result->setObjectName("guideImport");
            box->addWidget(result);
            const QByteArray example = "bind % split-window -h";
            fetch(result, {"config", "shortcuts", "read", "tmux", "-"}, [result, example](const QJsonObject &data) {
                const auto rows = data["rows"].toArray();
                const auto row = rows.size() == 1 ? rows.first().toObject() : QJsonObject();
                result->setText(row["selected"].toBool() ? QString::fromLatin1(example) + "\n→ " +
                    row["chord"].toString() + "  ·  " + row["action"].toString() : "Shortcut preview unavailable. No change made.");
            }, example + '\n');
            box->addWidget(label("Outside practice, Changes needs a registered checkout and Question Inbox needs a configured Gents runtime. A local shell needs neither. Practice makes no remote connection and starts no Bay."));
        }
        if (proposing || position == "pair" || position == "source" || position == "return") {
            const auto active = position == "pair" || position == "source" ? other["pane"].toString() : origin.pane();
            auto *picture = new QLabel;
            picture->setAccessibleName(proposing ? "Proposed pane to the right of Notes" : "Studio · Selected pane: " + active);
            const auto size = position == "source" ? QSize(156, 72) : QSize(240, 112);
            picture->setPixmap(map(tab, active, proposing ? "right" : "").pixmap(size));
            box->addWidget(picture, 0, Qt::AlignHCenter);
            box->addWidget(label(proposing ? "Studio   /   Notes    +    New pane" : "Studio   /   " + active));
        }
        box->addStretch();
        body->setWidget(page);
        loading(false);
        next->setAccessibleDescription(heading->text() + ". " + caption->text());
        next->setFocus();
        announce(heading, heading->text());
    }

    const QStringList steps{"split", "pair", "changes", "question", "source", "search", "return", "shortcuts"};
    KeyTable *keys;
    GuideMap map;
    QString revision;
    int index = 0;
    QLabel *progress = label("Checking local position…"), *warning = label({});
    QScrollArea *body = new QScrollArea;
    QPushButton *back = new QPushButton("Back"), *pause = new QPushButton("Pause"),
                *next = new QPushButton("Next"), *replay = new QPushButton("Replay");
};
} // namespace

GuideBar::GuideBar(KeyTable *keys, GuideMap map, std::function<bool()> available)
    : keys(keys), map(std::move(map)), available(std::move(available)),
      hint(label("Your local desk is ready. Keep working or try a short example.")),
      quiet(new QPushButton("Quiet start")), guided(new QPushButton("Guided setup")), dismiss(new QPushButton("Dismiss"))
{
    setObjectName("guideBar");
    auto *box = new QHBoxLayout(this);
    box->setContentsMargins(0, 0, 0, 0);
    box->addWidget(hint, 1);
    hint->setObjectName("guideHint");
    quiet->setObjectName("quietStart");
    guided->setObjectName("guidedStart");
    dismiss->setObjectName("dismissGuide");
    for (auto *button : {quiet, guided, dismiss}) {
        button->setFocusPolicy(Qt::TabFocus);
        box->addWidget(button);
    }
    dismiss->hide();
    hide();
    connect(dismiss, &QPushButton::clicked, this, &QWidget::hide);
    connect(guided, &QPushButton::clicked, this, &GuideBar::openGuide);
    connect(quiet, &QPushButton::clicked, this, [this] {
        if (!this->available()) return;
        quiet->hide();
        guided->hide();
        dismiss->show();
        dismiss->setEnabled(false);
        shortcutsChanged();
        fetch(this, {"guide", "set", "none", "quiet"}, [this](const QJsonObject &result) {
            dismiss->setEnabled(true);
            if (result["position"] != "quiet")
                hint->setText("Choice not saved. Private storage is unavailable or the guide changed in another window.");
        });
    });
}

void GuideBar::offer(const QJsonObject &state)
{
    if (state["position"] == "new" && state["revision"] == "none")
        show();
}

void GuideBar::shortcutsChanged()
{
    if (!dismiss->isHidden())
        hint->setText(shortcut(keys, "palette", "Search") + "    ·    " + shortcut(keys, "split.right", "Split right") +
                      "    ·    Start agent needs a harness adapter. Reopen Guided setup in Search → Actions.");
}

void GuideBar::openGuide()
{
    if (!available()) return;
    hide();
    new Tour(window(), keys, map);
}
