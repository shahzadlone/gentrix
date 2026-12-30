#pragma once

#include "project_diff.h"

#include <QRegularExpression>

// A changed name may refer to a completely unrelated file. Inspect metadata
// first and require a separate choice to disclose the current bytes.
class FileComparison final : public QDialog {
public:
    FileComparison(QDialog *preview, const QStringList &guard, const QString &id, const QJsonObject &kept,
                   const QString &source, const QString &content, const QString &original,
                   const QString &digest, ReviewFolds &folds) : QDialog(preview)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("fileComparison");
        setWindowTitle("Files · Review disk version");
        resize(700, 360);
        auto *box = new QVBoxLayout(this);
        auto *origin = new QPlainTextEdit;
        origin->setObjectName("keptDestination");
        origin->setAccessibleName("Kept snapshot and current disk metadata");
        origin->setReadOnly(true);
        origin->setTabChangesFocus(true);
        origin->setPlainText(source + "\nKept version: " + kept["version"].toString());
        box->addWidget(origin, 1);
        auto *state = new QLabel("Checking the original path without reading contents…");
        state->setObjectName("comparisonStatus");
        state->setTextFormat(Qt::PlainText);
        state->setWordWrap(true);
        box->addWidget(state);
        auto *actions = new QHBoxLayout;
        actions->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setDefault(true);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        actions->addWidget(cancel);
        auto *read = new QPushButton("Read and compare");
        read->setObjectName("readForComparison");
        read->setAutoDefault(false);
        read->setEnabled(false);
        actions->addWidget(read);
        box->addLayout(actions);
        open();
        cancel->setFocus();
        fetch(this, QStringList{"files-current", id} + guard, [=, this, &folds](const QJsonObject &data) {
            const auto current = data["current"].toObject();
            const auto identity = data["identity"].toString();
            static const QRegularExpression stamp("\\Asha256:[0-9a-f]{64}\\z");
            bool ok = false;
            const auto size = data["size"].toString().toULongLong(&ok);
            if (data["project"] != id || data["selection"] != kept || current["path"] != kept["path"] ||
                !stamp.match(current["version"].toString()).hasMatch() || !stamp.match(identity).hasMatch() || !ok) {
                const auto reason = data["refused"].toString();
                state->setText(reason == "missing" ? "Original file or folder missing. The kept snapshot is unchanged."
                    : reason == "stale" ? "Root, desk or file changed. Check the original project again."
                    : reason == "denied" ? "Access denied or not a single regular file. Links and other mounts are not opened."
                    : "Cannot verify the disk version. The kept snapshot is unchanged.");
                return;
            }
            const bool replacement = identity != original;
            const QString relation = replacement ? "Replacement · a different file now occupies this path."
                : current == kept ? "Same file · metadata matches the kept version."
                                  : "Same file · metadata changed since the kept version.";
            origin->appendPlainText("Disk version: " + current["version"].toString() + "\n" + QString::number(size) + " bytes");
            origin->moveCursor(QTextCursor::Start);
            state->setText(relation + (size > 65536 ? " Over 64 KiB. No contents read."
                : " Read this disk version for a private comparison? The kept snapshot will not change."));
            if (size > 65536) return;
            if (replacement) read->setText("Read replacement and compare");
            read->setEnabled(true);
            connect(read, &QPushButton::clicked, this, [=, this, &folds] {
                const QJsonObject selection{{"kept", kept}, {"original", original}, {"digest", digest},
                                            {"current", current}, {"identity", identity}};
                const QJsonObject pair{{"before", kept["version"]}, {"after", current["version"]},
                                       {"left", "Kept"}, {"right", replacement ? "Replacement" : "Disk"}};
                accept();
                new ProjectDiff(preview, guard, id, {}, source + "\n" + relation, selection, pair, folds, content);
            });
        }, QJsonDocument(kept).toJson(QJsonDocument::Compact));
    }
};
