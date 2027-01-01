#pragma once

#include "announce.h"
#include "fetch.h"
#include "search.h"
#include <QDialog>
#include <QLabel>
#include <QPushButton>
#include <QVBoxLayout>

// A cache sample and saved return points have different authorities. Neither
// proves that a live process, a mounted checkout or a native session exists.
class TaskRetention final : public QDialog {
public:
    TaskRetention(QWidget *parent, const Ticket &ticket, const QString &project)
        : QDialog(parent), source(ticket), pin(QString::fromUtf8(QJsonDocument(source.target).toJson(QJsonDocument::Compact)))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("taskRetention");
        setWindowTitle("Activity · What stays");
        resize(625, 395);
        auto *box = new QVBoxLayout(this);
        auto *address = label("Task and original run");
        address->setObjectName("retentionAddress");
        address->setText("task:" + source.task + "\nRun: " + source.target["run"].toString() +
                         "\nProject: " + (project.isEmpty() ? QStringLiteral("No project") : project));
        box->addWidget(address);
        auto *hint = label("Effect of putting away a task");
        hint->setText("Clear, Settle and Archive leave the terminal, saved references, files and commits alone. "
                      "These checks do not read terminal text, inspect the folder or contact Gents.");
        box->addWidget(hint);
        auto section = [box](QLabel *body, QPushButton *button) {
            auto *row = new QHBoxLayout;
            row->addWidget(body, 1);
            button->setAutoDefault(false);
            row->addWidget(button);
            box->addLayout(row, 1);
        };
        terminal->setObjectName("retainedTerminal");
        links->setObjectName("retainedReferences");
        sample->setObjectName("retentionSample");
        references->setObjectName("retentionReferences");
        section(terminal, sample);
        section(links, references);
        auto *note = label("Limits and recovery");
        note->setText("Read retained output by task address while the original keeper is available. "
                      "A saved reference can outlast that keeper; it is not a copy or a promise of recovery. "
                      "Use Linked history to check a saved request separately.");
        box->addWidget(note);
        auto *close = new QPushButton("Close");
        box->addWidget(close, 0, Qt::AlignRight);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(sample, &QPushButton::clicked, this, &TaskRetention::checkTerminal);
        connect(references, &QPushButton::clicked, this, &TaskRetention::checkLinks);
        open();
        close->setFocus();
        checkTerminal();
        checkLinks();
    }

private:
    static QLabel *label(const QString &name)
    {
        auto *text = new QLabel;
        text->setAccessibleName(name);
        text->setTextFormat(Qt::PlainText);
        text->setWordWrap(true);
        text->setTextInteractionFlags(Qt::TextSelectableByKeyboard | Qt::TextSelectableByMouse);
        return text;
    }

    void checkTerminal()
    {
        sample->setEnabled(false);
        terminal->setText("Checking terminal history…");
        fetch(this, {"retention", "task:" + source.task, "--target", pin}, [this](const QJsonObject &data) {
            sample->setEnabled(true);
            QString text = "Terminal history unavailable · Amount and gaps unknown";
            if (data["target"] == source.target && data["frame"].isString() && data["historyRows"].isDouble()) {
                text = "Terminal frame " + data["frame"].toString() + " · ";
                text += data["alternate"].toBool() ? QStringLiteral("Alternate screen · Primary scrollback hidden") :
                    QString("%1 retained rows").arg(data["historyRows"].toInt());
                if (data["historyGap"].toBool()) text += " · Earlier history lost";
                if (data["replyGap"].toBool()) text += " · Reply gap";
                text += QString("\nViewport cache: %1 encoded bytes · Not disk usage").arg(data["encodedBytes"].toInt());
            }
            terminal->setText(text);
            announce(terminal, text);
        });
    }

    void checkLinks()
    {
        references->setEnabled(false);
        links->setText("Checking saved references…");
        fetch(this, {"task-references", "task:" + source.task, "--target", pin}, [this](const QJsonObject &data) {
            references->setEnabled(true);
            const auto facts = data["references"].toObject();
            auto state = [](const QJsonValue &value) -> QString {
                if (value == "recorded") return "Saved · Availability not checked";
                if (value == "missing") return "Not saved";
                if (value == "mismatch") return "Mismatch · Do not use";
                return "Unknown";
            };
            const auto text = data["task"] == source.task && data["target"] == source.target
                ? "Gents request: " + state(facts["gents"]) + "\nRecovery folder: " + state(facts["folder"])
                : QStringLiteral("Saved references unavailable · Gents and recovery folder unknown");
            links->setText(text);
            announce(links, text);
        });
    }

    const Ticket source;
    const QString pin;
    QLabel *terminal = label("Terminal retention"), *links = label("Saved references");
    QPushButton *sample = new QPushButton("Check terminal"), *references = new QPushButton("Check references");
};
