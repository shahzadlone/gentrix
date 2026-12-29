#include "list_editor.h"
#include "profile.h"

#include <QComboBox>
#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QGridLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QProcess>
#include <QPushButton>
#include <QTimer>
#include <QVBoxLayout>
#include <algorithm>
#include <utility>

namespace {
struct Scope {
    const char *key, *name;
};
constexpr Scope scopes[] = {{"search", "Search"}, {"palette", "Palette"}, {"activity", "Activity"}};
struct Motion {
    const char *key, *name, *inherited;
};
constexpr Motion motions[] = {
    {"first", "First", "ctrl+home"}, {"last", "Last", "ctrl+end"},
    {"page_up", "Page up", "pageup"}, {"page_down", "Page down", "pagedown"},
    {"previous", "Previous", "off"}, {"next", "Next", "off"},
};

using Staged = std::function<void(const QByteArray &)>;
class ListEditor final : public QDialog {
public:
    ListEditor(QWidget *parent, const QByteArray &draft, Staged staged)
        : QDialog(parent), base(draft), staged(std::move(staged))
    {
        setObjectName("listEditor");
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("List navigation");
        resize(760, 380);
        auto *body = new QVBoxLayout(this);
        auto *help = new QLabel("Each list has its own shortcuts. By default, Page Up/Down move a page and "
                                "Ctrl+Home/End jump to the first or last result. For single steps, try Ctrl+K "
                                "for Previous and Ctrl+J for Next. Off returns the key to query editing.");
        help->setWordWrap(true);
        body->addWidget(help);
        auto *grid = new QGridLayout(form);
        grid->setContentsMargins(0, 0, 0, 0);
        int column = 0;
        for (const auto &scope : scopes) {
            ++column;
            grid->addWidget(new QLabel(scope.name), 0, column);
            grid->setColumnStretch(column, 1);
            int row = 0;
            for (const auto &motion : motions) {
                ++row;
                if (column == 1)
                    grid->addWidget(new QLabel(motion.name), row, 0);
                auto *box = new QComboBox;
                box->setObjectName(QString(scope.key) + '_' + motion.key);
                box->setAccessibleName(QString(scope.name) + " · " + motion.name);
                box->addItem(QString("Default · ") + motion.inherited, "default");
                grid->addWidget(box, row, column);
                fields.append(box);
            }
        }
        body->addWidget(form, 1);
        auto *footer = new QHBoxLayout;
        status->setObjectName("listEditorStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        status->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        footer->addWidget(status, 1);
        auto *cancel = new QPushButton("Cancel");
        cancel->setObjectName("cancelListKeys");
        cancel->setAutoDefault(false);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        footer->addWidget(cancel);
        stage->setObjectName("stageListKeys");
        stage->setDefault(true);
        connect(stage, &QPushButton::clicked, this, [this] {
            QStringList edits;
            for (const auto *box : std::as_const(fields)) {
                if (changed(box))
                    edits << box->objectName() + '=' + box->currentData().toString();
            }
            run(edits);
        });
        footer->addWidget(stage);
        body->addLayout(footer);
        run({});
    }

private:
    bool changed(const QComboBox *box) const
    {
        return box->currentData().toString() != overrides.value(box->objectName()).toString("default");
    }

    void selectionChanged()
    {
        status->setText("Review updates the draft only. Apply in Settings writes the profile.");
        stage->setEnabled(form->isEnabled() && std::any_of(fields.cbegin(), fields.cend(),
                          [this](const QComboBox *box) { return changed(box); }));
    }

    void fail(const QString &error, bool staging)
    {
        form->setEnabled(staging);
        stage->setEnabled(staging);
        status->setText(error.isEmpty() ? "No confirmed response. Draft unchanged." : error);
    }

    void finish(const QJsonObject &data, bool staging)
    {
        const auto bytes = data["source"].toString().toUtf8();
        const auto choices = data["choices"].toArray();
        if (bytes.isEmpty() || bytes.size() > ProfileDraft::maxBytes || (!staging && bytes != base) ||
            !data["overrides"].isObject() || data["lists"].toObject().isEmpty() || choices.isEmpty()) {
            fail("Incomplete list navigation response. Draft unchanged.", staging);
            return;
        }
        if (staging) {
            accept();
            staged(bytes);
            return;
        }
        overrides = data["overrides"].toObject();
        for (auto *box : std::as_const(fields)) {
            for (const auto &choice : choices)
                box->addItem(choice.toString(), choice.toString());
            const auto index = box->findData(overrides.value(box->objectName()).toString("default"));
            if (index < 0) {
                fail("Unknown list shortcut. Draft unchanged.", false);
                return;
            }
            box->setCurrentIndex(index);
            connect(box, &QComboBox::currentIndexChanged, this, &ListEditor::selectionChanged);
        }
        form->setEnabled(true);
        selectionChanged();
        fields.first()->setFocus();
    }

    void run(const QStringList &edits)
    {
        const bool staging = !edits.isEmpty();
        form->setEnabled(false);
        stage->setEnabled(false);
        status->setText("Checking list shortcuts locally…");
        auto *proc = new QProcess(QCoreApplication::instance());
        proc->setWorkingDirectory(QDir::homePath());
        connect(this, &QDialog::rejected, proc, &QProcess::kill);
        connect(proc, &QProcess::started, proc, [proc, input = base] {
            proc->write(input);
            proc->closeWriteChannel();
        });
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, staging](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) fail("Cannot start the adjacent gentrix client.", staging);
        });
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::finished, this, [this, proc, staging](int code, QProcess::ExitStatus result) {
            if (!isVisible())
                return;
            if (code || result != QProcess::NormalExit)
                fail(QString::fromUtf8(proc->readAllStandardError()).trimmed(), staging);
            else
                finish(QJsonDocument::fromJson(proc->readAllStandardOutput()).object(), staging);
        });
        QTimer::singleShot(5000, proc, &QProcess::kill);
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", QStringList{"config", "list-keys"} + edits);
    }

    QByteArray base;
    Staged staged;
    QJsonObject overrides;
    QWidget *form = new QWidget;
    QList<QComboBox *> fields;
    QLabel *status = new QLabel;
    QPushButton *stage = new QPushButton("Review changes");
};
} // namespace

void editListKeys(QWidget *parent, const QByteArray &source, Staged staged)
{
    (new ListEditor(parent, source, std::move(staged)))->open();
}
