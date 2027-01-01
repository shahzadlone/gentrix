#include "announce.h"
#include "colors.h"
#include "keys.h"
#include "shortcuts.h"
#include "profile.h"

#include <QComboBox>
#include <QCoreApplication>
#include <QDialog>
#include <QDir>
#include <QFontDatabase>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QProcess>
#include <QPushButton>
#include <QSignalBlocker>
#include <QTimer>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <utility>

namespace {
struct Format {
    const char *name, *id, *example;
};
constexpr Format formats[] = {
    {"Current draft", "gentrix", ""},
    {"tmux", "tmux", "set -g prefix C-b\nbind % split-window -h\nbind h select-pane -L\nbind l select-pane -R\nbind z resize-pane -Z\n"},
    {"Rex", "rex", "rex.bind('ctrl+b>d', 'pane.split.right')\nrex.bind('ctrl+b>z', 'pane.zoom')\n"},
    {"T3", "t3", R"([{"key":"mod+alt+d","command":"terminal.split"},
 {"key":"mod+g","command":"terminal.toggle","when":"!terminalFocus"}])"},
    {"Orca v1", "orca", R"({"version":1,"keybindings":{"terminal.splitRight":"Mod+Alt+D","terminal.expandPane":"Alt+Z"}})"},
    {"Herdr · TUI / Desktop", "herdr", "[keys]\nprefix = 'ctrl+b'\nzoom = 'prefix+z'\nfocus_pane_left = ['prefix+h', 'alt+h']\n"},
    {"Gentrix", "gentrix", "schema = 1\n[bindings]\n'ctrl+b' = 'leader'\n'leader z' = 'pane.zoom'\n"},
};

// Keep the only keyboard focus in a separate modal surface. In particular,
// Tab, Enter and window shortcuts must not move focus or trigger an action.
class ChordCapture : public QDialog {
protected:
    explicit ChordCapture(QWidget *parent) : QDialog(parent)
    {
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        setFocusPolicy(Qt::StrongFocus);
        box = new QVBoxLayout(this);
        feedback->setObjectName("chordFeedback");
        feedback->setTextFormat(Qt::PlainText);
        feedback->setWordWrap(true);
        feedback->setMinimumHeight(fontMetrics().lineSpacing() * 3);
        box->addWidget(feedback);
        auto *cancel = new QPushButton("Close (Esc)");
        cancel->setFocusPolicy(Qt::NoFocus);
        cancel->setAutoDefault(false);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        box->addWidget(cancel, 0, Qt::AlignRight);
    }

    QVBoxLayout *box;
    QLabel *feedback = new QLabel;

private:
    virtual bool press(const QKeyEvent &) = 0;
    virtual void release() = 0;
    std::optional<quint64> held;

    bool event(QEvent *event) override
    {
        switch (event->type()) {
        case QEvent::WindowDeactivate:
            if (isVisible()) reject();
            break;
        case QEvent::ShortcutOverride:
            event->accept();
            return true;
        case QEvent::KeyPress: {
            const auto &key = *static_cast<QKeyEvent *>(event);
            if (key.isAutoRepeat()) return true;
            if (key.key() == Qt::Key_Escape) {
                reject();
                return true;
            }
            if (!held && press(key)) held = strokeId(key);
            return true;
        }
        case QEvent::KeyRelease: {
            const auto &key = *static_cast<QKeyEvent *>(event);
            if (!key.isAutoRepeat() && held == strokeId(key)) {
                held.reset();
                release();
            }
            return true;
        }
        default: break;
        }
        return QDialog::event(event);
    }

};

class ChordRecorder final : public ChordCapture {
public:
    ChordRecorder(QWidget *parent, bool leaf) : ChordCapture(parent), leaf(leaf)
    {
        setObjectName("chordRecorder");
        setWindowTitle(leaf ? "Record after leader" : "Record direct shortcut");
        box->insertWidget(0, new QLabel(leaf ? "Press just the key or chord that follows the leader."
                                           : "Press a shortcut with Ctrl, Alt or Meta, or a function key."));
        feedback->setText("Only the chord field will change. Check conflicts in Review changes.");
        QTimer::singleShot(15000, this, &QDialog::reject);
    }

    QString chord;

private:
    bool press(const QKeyEvent &key) override
    {
        QString reason;
        chord = recordChord(key, leaf, reason);
        if (!chord.isEmpty()) feedback->setText("Release to use “" + chord + "”. Esc cancels.");
        else if (!reason.isEmpty()) feedback->setText(reason);
        return !chord.isEmpty();
    }
    void release() override { accept(); }
    bool leaf;
};

class ShortcutProbe final : public ChordCapture {
public:
    ShortcutProbe(QWidget *parent, const QJsonObject &keyboard, const QString &scope)
        : ChordCapture(parent), keyboard(keyboard)
    {
        setObjectName("shortcutProbe");
        setWindowTitle("Check a key");
        auto *source = new QLabel(scope);
        source->setObjectName("probeScope");
        source->setWordWrap(true);
        box->insertWidget(0, source);
        title->setObjectName("probeTitle");
        title->setTextFormat(Qt::PlainText);
        title->setWordWrap(true);
        auto heading = font();
        heading.setBold(true);
        title->setFont(heading);
        box->insertWidget(1, title);
        title->setText("Press a shortcut or a leader sequence");
        feedback->setText("Release each key to check it. No action runs and no input goes to the terminal. Esc closes this check.");
        setMinimumWidth(440);
        timeout.setSingleShot(true);
        timeout.setTimerType(Qt::PreciseTimer);
        timeout.setInterval(keyboard["timeoutMs"].toInt());
        connect(&timeout, &QTimer::timeout, this, [this] {
            title->setText("Leader timed out");
            feedback->setText("Press another shortcut to check it.");
            announce(title, title->text());
        });
    }

private:
    bool press(const QKeyEvent &key) override
    {
        pending = traceShortcut(key, keyboard, timeout.isActive() && !deadline.hasExpired() ? prefix : 0);
        if (pending.title.isEmpty()) return false;
        timeout.stop();
        title->setText("Release to check");
        feedback->clear();
        return true;
    }

    void release() override
    {
        if (pending.leader) {
            prefix = pending.leader;
            deadline = QDeadlineTimer(timeout.interval(), Qt::PreciseTimer);
            timeout.start();
            pending.detail.prepend(QString("Press the next key within %1 s.\n").arg(timeout.interval() / 1000.0));
        }
        title->setText(pending.title);
        feedback->setText(pending.detail);
        announce(title, pending.title + ". " + pending.detail);
    }

    const QJsonObject keyboard;
    QLabel *title = new QLabel;
    ShortcutTrace pending;
    int prefix = 0;
    QTimer timeout;
    QDeadlineTimer deadline;
};

using Staged = std::function<void(const QByteArray &)>;
class Shortcuts final : public QDialog {
public:
    Shortcuts(QWidget *parent, const QByteArray &draft, Staged staged, const QByteArray &reply = {})
        : QDialog(parent), base(draft), staged(std::move(staged)), migration(!reply.isEmpty())
    {
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("shortcutDialog");
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Edit or import shortcuts");
        resize(960, 640);
        auto *body = new QVBoxLayout(this);
        auto *content = new QVBoxLayout(form);
        content->setContentsMargins(0, 0, 0, 0);
        body->addWidget(form, 1);
        auto *heading = new QHBoxLayout;
        auto button = [this](QHBoxLayout *box, const char *id, const char *text, auto callback) {
            auto *b = new QPushButton(text);
            b->setAutoDefault(false);
            b->setObjectName(id);
            box->addWidget(b);
            connect(b, &QPushButton::clicked, this, callback);
            return b;
        };
        format->setObjectName("shortcutFormat");
        format->setAccessibleName("Shortcut source format");
        for (const auto &f : formats)
            format->addItem(f.name);
        heading->addWidget(format);
        example = button(heading, "shortcutStarter", "Load starter", [this] {
            const QByteArray bytes = formats[format->currentIndex()].example;
            source->load(QString::fromUtf8(bytes), bytes);
        });
        file = button(heading, "shortcutFile", "Open file…", [this] {
            source->chooseFile("Open a shortcut excerpt", "All files (*)");
        });
        heading->addStretch();
        button(heading, "shortcutRead", "Read mappings", [this] { read(); });
        content->addLayout(heading);
        source->setObjectName("shortcutSource");
        source->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        source->setLineWrapMode(QPlainTextEdit::NoWrap);
        source->setTabChangesFocus(true);
        source->setAccessibleName("Shortcut source excerpt");
        source->setPlaceholderText("Paste only shortcut lines · UTF-8, up to 256 KiB. No execution or includes.");
        content->addWidget(source, 2);
        auto *tools = new QHBoxLayout;
        add = button(tools, "shortcutAdd", "Add row", [this] {
            auto *row = append("Manual", {}, {}, {}, false, true);
            rows->setCurrentItem(row);
            chord->setFocus();
        });
        button(tools, "shortcutMapped", "Select mapped", [this] { selectMapped(true); });
        button(tools, "shortcutNone", "Clear selection", [this] { selectMapped(false); });
        tools->addStretch();
        tools->addWidget(count);
        content->addLayout(tools);
        rows->setObjectName("shortcutRows");
        rows->setAccessibleName("Select shortcut mappings");
        rows->setHeaderLabels({"Use · Source", "Chord", "Action", "Review"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        for (int i = 0; i < 3; ++i)
            rows->header()->setSectionResizeMode(i, QHeaderView::ResizeToContents);
        content->addWidget(rows, 4);
        auto *editor = new QHBoxLayout;
        chord->setObjectName("shortcutChord");
        chord->setMaxLength(96);
        chord->setAccessibleName("Selected row chord");
        chord->setPlaceholderText("Chord · ctrl+b or leader z");
        action->setObjectName("shortcutAction");
        action->setAccessibleName("Selected row action");
        editor->addWidget(chord, 1);
        recordDirect = button(editor, "shortcutDirect", "Record direct…", [this] { record(false); });
        recordLeaf = button(editor, "shortcutLeaf", "After leader…", [this] { record(true); });
        editor->addWidget(action, 1);
        content->addLayout(editor);
        note->setWordWrap(true);
        note->setTextFormat(Qt::PlainText);
        deskStyle(note, "color:palette(link-visited)");
        content->addWidget(note);
        auto *policy = new QHBoxLayout;
        mode->setObjectName("shortcutMode");
        mode->setAccessibleName("Custom shortcut changes");
        mode->addItem("Merge", "merge");
        mode->addItem("Replace", "replace");
        mode->addItem("Reset shortcuts", "reset");
        policy->addWidget(mode);
        scope->setWordWrap(true);
        policy->addWidget(scope, 1);
        content->addLayout(policy);
        auto *footer = new QHBoxLayout;
        status->setObjectName("shortcutStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        footer->addWidget(status, 1);
        button(footer, "shortcutCancel", "Cancel", [this] { reject(); })->setDefault(true);
        stage = button(footer, "shortcutStage", "Review changes", [this] { review(); });
        deskStyle(stage, "QPushButton:enabled { background: palette(alternate-base); color: palette(link); }");
        body->addLayout(footer);
        connect(rows, &QTreeWidget::currentItemChanged, this, [this] { edit(); });
        connect(rows, &QTreeWidget::itemChanged, this, [this] {
            status->setText("Selection changed · Review again to check for conflicts.");
            controls();
        });
        connect(chord, &QLineEdit::textEdited, this, [this](const QString &text) {
            if (auto *row = rows->currentItem()) row->setText(1, text);
        });
        connect(action, &QComboBox::currentIndexChanged, this, [this] {
            if (auto *row = rows->currentItem()) row->setText(2, action->currentData().toString());
        });
        connect(mode, &QComboBox::currentIndexChanged, this, [this] { controls(); });
        connect(format, &QComboBox::currentIndexChanged, this, [this](int index) {
            const bool current = !index;
            source->setVisible(!current);
            example->setEnabled(!current);
            file->setEnabled(!current);
            mode->setCurrentIndex(current ? 1 : 0);
            clear();
            if (current) read();
        });
        connect(source, &ProfileDraft::textChanged, this, [this] { clear(); });
        connect(source, &ProfileDraft::failed, this, [this](const QString &message) {
            clear();
            status->setText(message);
        });
        if (migration) {
            setWindowTitle("Review shortcuts from agent reply");
            format->setCurrentText("Gentrix");
            format->setEnabled(false);
            source->setReadOnly(true);
            source->load(QString::fromUtf8(reply), reply);
            file->hide();
            example->hide();
            mode->setEnabled(false);
        } else {
            source->hide();
            file->setEnabled(false);
            example->setEnabled(false);
            mode->setCurrentIndex(1);
        }
        read();
    }

private:
    void clear()
    {
        rows->clear();
        edit();
        controls();
        status->setText("Read mappings to preview this source. No commands or files are run.");
    }

    void record(bool leaf)
    {
        const auto index = rows->currentIndex();
        if (!index.isValid()) return;
        auto *dialog = new ChordRecorder(this, leaf);
        connect(dialog, &QDialog::accepted, this, [this, dialog, current = QPersistentModelIndex(index)] {
            if (!current.isValid() || current != rows->currentIndex() || !chord->isEnabled())
                return;
            chord->setText(dialog->chord);
            rows->currentItem()->setText(1, dialog->chord);
            chord->setFocus();
        });
        dialog->open();
    }

    void enableEditor(bool enabled)
    {
        chord->setEnabled(enabled);
        action->setEnabled(enabled);
        recordDirect->setEnabled(enabled);
        recordLeaf->setEnabled(enabled);
    }

    void edit()
    {
        auto *row = rows->currentItem();
        chord->setText(row ? row->text(1) : QString());
        const QSignalBlocker blocker(action);
        action->setCurrentIndex(row ? action->findData(row->text(2)) : 0);
        note->setText(row && !row->text(3).isEmpty() ? row->text(3) :
            "Select scoped rows individually only to make them global. ‘remove’ releases a custom claim, not a built-in.");
        enableEditor(row && rows->isEnabled());
    }

    QTreeWidgetItem *append(const QString &location, const QString &key, const QString &command,
                            const QString &message, bool held, bool selected)
    {
        auto *row = new QTreeWidgetItem(rows, {location, key, command, message});
        row->setData(0, Qt::UserRole, held);
        row->setCheckState(0, selected ? Qt::Checked : Qt::Unchecked);
        if (held || command.isEmpty() || key.isEmpty()) row->setForeground(3, palette().color(QPalette::LinkVisited));
        return row;
    }

    void selectMapped(bool all)
    {
        const QSignalBlocker blocker(rows);
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            const bool mapped = !row->text(1).isEmpty() && !row->text(2).isEmpty() && !row->data(0, Qt::UserRole).toBool();
            row->setCheckState(0, all && mapped ? Qt::Checked : Qt::Unchecked);
        }
        controls();
    }

    void controls()
    {
        int selected = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i)
            selected += rows->topLevelItem(i)->checkState(0) == Qt::Checked;
        const bool reset = mode->currentData() == "reset";
        add->setEnabled(!reset && rows->topLevelItemCount() < 512 && action->count() > 1);
        rows->setEnabled(!reset);
        enableEditor(!reset && rows->currentItem());
        count->setText(reset ? "No rows used" : QString("%1 of %2 selected").arg(selected).arg(rows->topLevelItemCount()));
        scope->setText(reset ? "Clear all custom shortcuts, retaining built-ins and other settings." :
            mode->currentData() == "merge" ? "Update checked chords and keep other custom mappings. A new leader replaces the old one." :
            "Keep only checked custom mappings. Built-ins remain underneath.");
        stage->setEnabled(form->isEnabled() && (reset || selected > 0));
    }

    void read()
    {
        const auto index = format->currentIndex();
        const auto bytes = index ? source->bytes() : std::optional(base);
        if (!bytes) {
            status->setText("Excerpt exceeds 256 KiB.");
            return;
        }
        run({"read", formats[index].id, "-"}, *bytes);
    }

    void review()
    {
        QJsonArray chosen;
        const auto policy = mode->currentData().toString();
        if (policy != "reset") {
            for (int i = 0; i < rows->topLevelItemCount(); ++i) {
                auto *row = rows->topLevelItem(i);
                if (row->checkState(0) == Qt::Checked)
                    chosen.append(QJsonObject{{"chord", row->text(1)}, {"action", row->text(2)}});
            }
        }
        run({"stage", policy, "-"}, QJsonDocument(QJsonObject{{"source", QString::fromUtf8(base)}, {"rows", chosen}}).toJson(QJsonDocument::Compact));
    }

    void finish(const QJsonObject &data, bool staging, const QString &error)
    {
        form->setEnabled(true);
        controls();
        if (data.isEmpty()) {
            status->setText(error.isEmpty() ? "No confirmed response. Draft unchanged." : error);
            return;
        }
        if (staging) {
            const auto bytes = data["source"].toString().toUtf8();
            if (bytes.isEmpty() || bytes.size() > ProfileDraft::maxBytes || !data["keyboard"].isObject()) {
                status->setText("Incomplete shortcut proposal. Draft unchanged.");
                return;
            }
            accept();
            staged(bytes);
            return;
        }
        const auto mappings = data["rows"].toArray();
        if (!data["rows"].isArray() || mappings.size() > 512 || data["actions"].toArray().isEmpty()) {
            status->setText("Invalid mapping response. Draft unchanged.");
            return;
        }
        {
            const QSignalBlocker blockRows(rows), blockAction(action);
            rows->clear();
            action->clear();
            action->addItem("Choose action…", QString());
            for (const auto &v : data["actions"].toArray()) action->addItem(v.toString(), v.toString());
            for (const auto &v : mappings) {
                const auto row = v.toObject();
                // The current draft opens in Replace. Its existing review
                // shortcuts are not imports: dropping them here would unbind
                // unrelated keys. External excerpts still require opt-in.
                const bool current = format->currentIndex() == 0;
                append(row["location"].toString(), row["chord"].toString(), row["action"].toString(),
                       row["note"].toString(), !current && row["held"].toBool(), current || (!migration && row["selected"].toBool()));
            }
            rows->setCurrentItem(rows->topLevelItem(0));
        }
        edit();
        controls();
        status->setText(migration ? "Check each suggested mapping. Review stages only selected keys in the migration draft." :
                                    "Review stages the TOML draft. Only Apply in Settings writes the file.");
    }

    void run(QStringList args, const QByteArray &input)
    {
        form->setEnabled(false);
        stage->setEnabled(false);
        status->setText("Checking shortcuts locally…");
        const bool staging = args.first() == "stage";
        auto *proc = new QProcess(QCoreApplication::instance());
        proc->setWorkingDirectory(QDir::homePath());
        connect(this, &QDialog::rejected, proc, &QProcess::kill);
        connect(proc, &QProcess::started, proc, [proc, input] {
            proc->write(input);
            proc->closeWriteChannel();
        });
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, staging](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) finish({}, staging, "Cannot start the adjacent gentrix client.");
        });
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::finished, this, [this, staging, proc, revision = source->revision()]
                (int code, QProcess::ExitStatus state) {
            if (!isVisible())
                return;
            if (source->revision() != revision) {
                finish({}, staging, "Excerpt changed · Read mappings again.");
                return;
            }
            finish(!code && state == QProcess::NormalExit ? QJsonDocument::fromJson(proc->readAllStandardOutput()).object() : QJsonObject(),
                   staging, QString::fromUtf8(proc->readAllStandardError()).trimmed());
        });
        QTimer::singleShot(5000, proc, &QProcess::kill);
        args.prepend("shortcuts");
        args.prepend("config");
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
    }

    QByteArray base;
    Staged staged;
    const bool migration;
    QWidget *form = new QWidget;
    QComboBox *format = new QComboBox, *mode = new QComboBox, *action = new QComboBox;
    ProfileDraft *source = new ProfileDraft;
    QTreeWidget *rows = new QTreeWidget;
    QLabel *status = new QLabel, *note = new QLabel, *scope = new QLabel, *count = new QLabel;
    QLineEdit *chord = new QLineEdit;
    QPushButton *stage, *example, *file, *add, *recordDirect, *recordLeaf;
};
} // namespace

void checkShortcuts(QWidget *parent, const QJsonObject &keyboard, const QString &scope)
{
    (new ShortcutProbe(parent, keyboard, scope))->open();
}

void editShortcuts(QWidget *parent, const QByteArray &source, Staged staged)
{
    (new Shortcuts(parent, source, std::move(staged)))->open();
}

void reviewMigratedShortcuts(QWidget *parent, const QByteArray &source, const QByteArray &reply, Staged staged)
{
    (new Shortcuts(parent, source, std::move(staged), reply))->open();
}
