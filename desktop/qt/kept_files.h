#pragma once

#include <QDialog>
#include <QJsonObject>
#include <QLabel>
#include <QMenu>
#include <QPushButton>
#include <QToolButton>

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

    void offer(QDialog *preview, QPushButton *keep, QLabel *state, const QJsonObject &key, const QString &source)
    {
        const bool duplicate = existing(key);
        keep->setText(duplicate ? "Show kept snapshot" : "Keep snapshot");
        keep->setToolTip("Keep this version in a separate read-only window until you close it or this desk");
        keep->show();
        if (!duplicate && entries.size() == Limit) {
            keep->setEnabled(false);
            state->setText(state->text() + "\nFour snapshots kept. Close one before keeping another.");
            return;
        }
        connect(keep, &QPushButton::clicked, this, [this, preview, keep, state, key, source] {
            if (auto *other = existing(key)) {
                preview->reject();
                visit(other);
                return;
            }
            const auto number = QString::number(++serial);
            auto *desk = window();
            preview->hide();
            preview->setParent(desk, Qt::Window);
            preview->setWindowModality(Qt::NonModal);
            preview->setAttribute(Qt::WA_QuitOnClose, false);
            preview->setObjectName("keptFilePreview");
            preview->setWindowTitle("Files · Kept snapshot " + number);
            keep->hide();
            state->setText("Kept " + number + " · " + state->text() + " · Not live. The file may have changed.");
            auto label = source;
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
        });
    }
};
