#pragma once

#include "file_create.h"

#include <QApplication>
#include <QMenu>
#include <QMessageBox>
#include <QPointer>
#include <QToolButton>

// An unfinished editor belongs to the desk, not to a replaceable tree or
// its LRU. Keep the editor itself so selections, undo and exact text survive.
class FileDrafts final : public QToolButton {
public:
    FileDrafts()
    {
        setObjectName("fileDrafts");
        setToolTip("Private new-file drafts in this window · return to the original project in Files to create");
        setAccessibleName(toolTip());
        setPopupMode(QToolButton::InstantPopup);
        setMenu(new QMenu(this));
        hide();
    }

    std::function<void(const QJsonObject &)> created;

    void bind(QWidget *tree, const QStringList &instance, const QString &project, const QString &verifiedRoot)
    {
        view = tree;
        guard = instance;
        id = project;
        root = verifiedRoot;
    }

    void start(QWidget *tree, const QString &directory, const QJsonObject &folder)
    {
        if (tree != view || current) return;
        if (entries.size() == 4) {
            auto *full = new QMessageBox(QMessageBox::Information, "Four drafts kept",
                "Use Drafts to finish or discard one before starting another.", QMessageBox::Ok, window());
            full->setAttribute(Qt::WA_DeleteOnClose);
            full->open();
            return;
        }
        if (entries.isEmpty()) window()->installEventFilter(this);
        auto *dialog = new FileCreate(window(), guard, id, root, directory, folder);
        auto *action = menu()->addAction(QString{});
        entries.append(dialog);
        connect(action, &QAction::triggered, this, [this, dialog] { visit(dialog); });
        connect(dialog, &QDialog::finished, this, [this, dialog, action, number = ++serial](int) {
            disconnect(scope);
            current = nullptr;
            if (origin && !dialog->created.isEmpty()) {
                QTimer::singleShot(0, origin, [reveal = created, key = dialog->created] { reveal(key); });
            }
            origin.clear();
            if (dialog->keep()) {
                action->setText(QString::number(number) + " · " + dialog->description().replace('&', "&&"));
            } else {
                entries.removeOne(dialog);
                menu()->removeAction(action);
                action->deleteLater();
                dialog->deleteLater();
                if (entries.isEmpty()) window()->removeEventFilter(this);
            }
            setText(QString("Drafts (%1)").arg(entries.size()));
            setVisible(!entries.isEmpty());
        });
        visit(dialog);
    }

private:
    void visit(FileCreate *dialog)
    {
        if (current || !entries.contains(dialog)) return;
        current = dialog;
        if (view && dialog->matches(guard, id, root)) {
            origin = view;
            scope = connect(origin, &QObject::destroyed, dialog, &FileCreate::invalidate);
        }
        dialog->resume(bool(origin));
    }

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (event->type() != QEvent::Close || object != window() || entries.isEmpty()) return false;
        event->ignore();
        // Never close behind an editor, a pending write or another review.
        if (current || QApplication::activeModalWidget()) return true;
        auto *prompt = new QMessageBox(QMessageBox::Warning, "Unfinished files",
            QString("Unfinished file drafts in this window: %1. Create or discard each one before closing. Nothing is saved for restart.")
                .arg(entries.size()), QMessageBox::Cancel, window());
        prompt->setObjectName("fileDraftClose");
        prompt->setAttribute(Qt::WA_DeleteOnClose);
        auto *inspect = prompt->addButton("Review draft", QMessageBox::ActionRole);
        inspect->setObjectName("reviewFileDraft");
        prompt->setDefaultButton(QMessageBox::Cancel);
        connect(prompt, &QDialog::finished, this, [this, prompt, inspect] {
            if (prompt->clickedButton() == inspect && !entries.isEmpty()) visit(entries.first());
        });
        prompt->open();
        return true;
    }

    QList<FileCreate *> entries;
    QPointer<QWidget> view, origin;
    QMetaObject::Connection scope;
    FileCreate *current = nullptr;
    QStringList guard;
    QString id, root;
    int serial = 0;
};
