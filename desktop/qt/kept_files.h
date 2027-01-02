#pragma once

#include "fetch.h"
#include "file_comparison.h"

#include <QDateTime>
#include <QJsonArray>
#include <QDialog>
#include <QJsonObject>
#include <QLabel>
#include <QMenu>
#include <QPushButton>
#include <QToolButton>
#include <QWindow>

class KeptFiles;

struct FileBrowseScope {
    QString root;
    bool hidden = false;
};

struct PrivateFileView {
    QString source, origin;
    QStringList guard;
    QString project;
    QJsonObject selection;
    KeptFiles *kept;
    FileBrowseScope scope;
};

// The inspector rebuilds its tree on every refresh. Explicitly kept reads
// belong to the desk instead, with no further dependency on a live checkout.
class KeptFiles final : public QToolButton {
    static constexpr int Limit = 4;
    struct Entry {
        QJsonObject key;
        QDialog *window;
        QAction *action;
    };
    QList<Entry> entries;
    ReviewFolds folds{16};
    int serial = 0;

    QDialog *existing(const QJsonObject &key) const
    {
        for (const auto &entry : entries)
            if (entry.key == key) return entry.window;
        return nullptr;
    }

    static void visit(QDialog *window)
    {
        if (window->isMinimized()) window->showNormal();
        window->raise();
        window->activateWindow();
    }

    void refresh()
    {
        setText(QString("Kept (%1)").arg(entries.size()));
        setVisible(!entries.isEmpty());
    }

public:
    KeptFiles()
    {
        setObjectName("keptFiles");
        setToolTip("Show a private file snapshot kept in this window, across projects");
        setAccessibleName(toolTip());
        setPopupMode(QToolButton::InstantPopup);
        setMenu(new QMenu(this));
        refresh();
    }

    void offer(QDialog *preview, QPushButton *keep, QPushButton *compare, QLabel *state, const QStringList &guard,
               const QString &id, const QJsonObject &selection, const QString &source,
               const QString &content, const QString &identity, const QString &digest, const FileBrowseScope &scope)
    {
        offerView(preview, keep, state, guard, id, selection, source, scope, {}, [=, this] {
            compare->show();
            compare->setEnabled(!identity.isEmpty() && !digest.isEmpty());
            compare->setToolTip(compare->isEnabled() ? "Check the current path before reading the reviewed disk version"
                                                      : "File identity was unavailable when this snapshot was read");
            connect(compare, &QPushButton::clicked, preview, [=, this] {
                new FileComparison(preview, guard, id, selection, source, content, identity, digest, folds);
            });
        });
    }

    void offerProjection(QDialog *view, QPushButton *keep, QLabel *state, const PrivateFileView &file, const QString &format)
    {
        offerView(view, keep, state, file.guard, file.project, file.selection, file.source, file.scope, format, {});
    }

private:
    void addBrowser(QDialog *preview, const QStringList &guard, const QString &id, const FileBrowseScope &scope);
    static std::function<void()> visiblePosition(QDialog *preview);

    void offerView(QDialog *preview, QPushButton *keep, QLabel *state, const QStringList &guard,
                   const QString &id, const QJsonObject &selection, const QString &source,
                   const FileBrowseScope &scope, const QString &format, const std::function<void()> &enableComparison)
    {
        const QJsonObject key{{"instance", QJsonArray::fromStringList(guard)}, {"project", id},
                              {"selection", selection}, {"format", format}};
        const bool duplicate = existing(key);
        keep->setText(duplicate ? "Show kept snapshot" : "Keep snapshot");
        keep->setToolTip("Keep this version in a separate read-only window until you close it or this desk");
        keep->show();
        if (!duplicate && entries.size() == Limit) {
            keep->setEnabled(false);
            state->setText(state->text() + "\nFour snapshots kept. Close one before keeping another.");
            state->show();
            return;
        }
        connect(keep, &QPushButton::clicked, this, [=, this] {
            // A projection can open from an ordinary modal read or from
            // another kept view. Never close a kept parent on promotion.
            auto *reader = format.isEmpty() ? nullptr : qobject_cast<QDialog *>(preview->parentWidget());
            if (auto *other = existing(key)) {
                preview->reject();
                if (reader && reader->isModal()) reader->reject();
                visit(other);
                return;
            }
            const auto number = QString::number(++serial);
            const auto restore = visiblePosition(preview);
            auto *desk = window();
            preview->hide();
            // Reuse the reader and its selection, not the native modal
            // surface. Otherwise Qt can still have that surface focused
            // while no widget window owns the next keyboard action.
            if (auto *surface = preview->windowHandle()) surface->destroy();
            preview->setParent(desk, Qt::Window);
            preview->setWindowModality(Qt::NonModal);
            preview->setAttribute(Qt::WA_QuitOnClose, false);
            if (reader && reader->isModal()) reader->reject();
            preview->setObjectName(format.isEmpty() ? "keptFilePreview" : "keptProjection");
            preview->setWindowTitle("Files · Kept snapshot " + number + (format.isEmpty() ? QString() : " · " + format));
            const auto labelState = "Kept " + number + " · " + state->text() + " · Not live. ";
            state->setText(labelState + "The file may have changed.");
            state->show();
            if (enableComparison) enableComparison();
            addBrowser(preview, guard, id, scope);
            keep->setObjectName("checkFileVersion");
            keep->setText("Check version");
            keep->setToolTip("Check the original project, path and file metadata without reading the contents");
            connect(keep, &QPushButton::clicked, preview, [=] {
                keep->setEnabled(false);
                state->setText(labelState + "Checking metadata…");
                fetch(preview, QStringList{"files-check", id} + guard, [=](const QJsonObject &data) {
                    const auto observed = QDateTime::currentDateTime().toString(Qt::ISODate);
                    const bool match = data["project"] == id && data["selection"] == selection && data["matched"] == true;
                    const auto message = match ? "Metadata matched" : data["refused"] == "stale"
                        ? "File, root or desk changed or unavailable" : "Cannot verify original file";
                    state->setText(labelState + message + " · " + observed);
                    keep->setEnabled(true);
                }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
            });
            auto label = format.isEmpty() ? source : format + " · " + source;
            label.replace('\n', " · ").replace('&', "&&");
            auto *action = menu()->addAction(number + " · " + label);
            entries.append({key, preview, action});
            connect(action, &QAction::triggered, preview, [preview] { visit(preview); });
            connect(preview, &QDialog::finished, this, [this, preview] {
                for (int i = 0; i < entries.size(); ++i) {
                    if (entries.at(i).window != preview) continue;
                    auto *action = entries.takeAt(i).action;
                    menu()->removeAction(action);
                    action->deleteLater();
                    refresh();
                    return;
                }
            });
            refresh();
            preview->show();
            if (restore) restore();
        }, Qt::SingleShotConnection);
    }
};
