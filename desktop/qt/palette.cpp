#include "palette.h"
#include "fetch.h"
#include "keys.h"
#include "local_field.h"
#include "shortcut_lookup.h"
#include "filtered_tree.h"
#include "announce.h"
#include "visible_choice.h"

#include <QAction>
#include <QDialog>
#include <QHeaderView>
#include <QJsonArray>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMenu>
#include <QPushButton>
#include <QSignalBlocker>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <QVarLengthArray>
#include <algorithm>
#include <limits>
#include <tuple>
#include <utility>

namespace {
QString words(QString text)
{
    return text.toLower().replace('.', ' ').replace('_', ' ').simplified();
}

constexpr int noMatch = std::numeric_limits<int>::max() / 2;
constexpr int abbreviated = 5; // Lower ranks are reserved for literal matches.

// Track the best alignment of each prefix and the one ending at the
// previous character. A greedy scan misses later initials and compact runs.
int abbreviationRank(QStringView text, QStringView query)
{
    if (query.isEmpty() || query.size() > text.size()) return noMatch;
    struct Path { int best = noMatch, adjacent = noMatch; };
    QVarLengthArray<Path, 48> paths(query.size() + 1);
    paths[0].best = abbreviated;
    for (qsizetype i = 0; i < text.size(); ++i) {
        const bool start = !i || !text[i - 1].isLetterOrNumber();
        for (auto n = qMin(i + 1, query.size()); n > 0; --n) {
            auto &path = paths[n];
            const auto &before = paths[n - 1];
            path.adjacent = text[i] != query[n - 1] ? noMatch :
                qMin(before.best + (start ? 0 : 4), before.adjacent + 1);
            path.best = qMin(path.best, path.adjacent);
        }
    }
    return paths.last().best;
}

class Choice final : public QTreeWidgetItem {
public:
    Choice(QTreeWidget *rows, DeskCommand command, bool setting, const QStringList &recent)
        : QTreeWidgetItem(rows, {command.title, setting ? "Setting" : "Action", command.shortcut}),
          command(std::move(command)), setting(setting), order(rows->topLevelItemCount() - 1)
    {
        title = words(this->command.title);
        id = words(this->command.id);
        int at = recent.indexOf(this->command.id);
        recency = at < 0 ? recent.size() : at;
        if (!this->command.available)
            setForeground(0, rows->palette().color(QPalette::Light));
    }

    bool abbreviation() const { return rank >= abbreviated && rank != noMatch; }

    void match(const QString &query, const QStringList &terms, const ShortcutMatch &trigger, QStringView letters)
    {
        const bool hit = !setting && !trigger.action.isEmpty() && trigger.action == command.id;
        if (hit || matchedShortcut) {
            if (hit && !matchedShortcut) preferred = command.shortcut;
            command.shortcut = hit ? trigger.label : preferred;
            setText(2, command.shortcut);
            matchedShortcut = hit;
        }
        if (hit)
            rank = -1;
        else if (query.isEmpty() || title == query || id == query)
            rank = 0;
        else if (title.startsWith(query) || id.startsWith(query))
            rank = 1;
        else if (title.contains(' ' + query) || id.contains(' ' + query))
            rank = 2;
        else if (title.contains(query) || id.contains(query))
            rank = 3;
        else {
            rank = 4;
            for (const auto &term : terms) {
                if (!title.startsWith(term) && !id.startsWith(term) && !title.contains(' ' + term) && !id.contains(' ' + term)) {
                    rank = abbreviationRank(title, letters);
                    if (rank > abbreviated && id != title) rank = qMin(rank, abbreviationRank(id, letters));
                    break;
                }
            }
        }
        setHidden(rank == noMatch);
    }

    QVariant data(int column, int role) const override
    {
        if (column != 0 || role != Qt::AccessibleDescriptionRole)
            return QTreeWidgetItem::data(column, role);
        if (isHidden()) return {};
        auto description = text(1) + " · " + command.id + (command.available ? "" : " · Unavailable here");
        if (matchedShortcut) description += " · " + text(2);
        if (abbreviation()) description += " · Abbreviation match";
        return description;
    }

    bool operator<(const QTreeWidgetItem &other) const override
    {
        const auto &item = static_cast<const Choice &>(other);
        return std::tie(rank, recency, order) < std::tie(item.rank, item.recency, item.order);
    }

    DeskCommand command;
    const bool setting;
private:
    QString title, id, preferred;
    bool matchedShortcut = false;
    int rank = 0, recency, order;
};

class Palette final : public QDialog {
public:
    Palette(QDialog *search, const QJsonObject &keyboard, const QString &context, QList<DeskCommand> commands,
            QStringList &recent, SettingsRoute settings, ExplainRoute explain)
        : QDialog(search), shortcuts(keyboard), recent(recent), settings(std::move(settings)), explain(std::move(explain))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("commandPalette");
        setWindowTitle("Actions and settings");
        resize(760, 520);
        auto *box = new QVBoxLayout(this);
        query->setObjectName("paletteQuery");
        query->setPlaceholderText("Find an action or setting by name or shortcut");
        query->setAccessibleName(query->placeholderText());
        query->setClearButtonEnabled(true);
        box->addWidget(query);
        rows->setObjectName("paletteRows");
        rows->setAccessibleName("Available commands and settings");
        rows->setHeaderLabels({"Name", "Type", "Shortcut at opening"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(0, QHeaderView::Stretch);
        rows->header()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
        box->addWidget(rows, 1);
        for (auto &entry : commands)
            new Choice(rows, std::move(entry), false, recent);
        auto *scope = new QLabel(context);
        scope->setTextFormat(Qt::PlainText);
        scope->setWordWrap(true);
        box->addWidget(scope);
        detail->setObjectName("palettePreview");
        detail->setTextFormat(Qt::PlainText);
        detail->setWordWrap(true);
        box->addWidget(detail);
        auto *footer = new QHBoxLayout;
        note->setWordWrap(true);
        note->setObjectName("paletteStatus");
        footer->addWidget(note, 1);
        auto *back = new QPushButton("Back to Search");
        inspect->setObjectName("paletteExplain");
        inspect->setToolTip("Explain the selected action or setting (F1)");
        inspect->setFocusPolicy(Qt::TabFocus);
        edit->setObjectName("paletteEdit");
        go->setObjectName("paletteOpen");
        for (auto *button : {inspect, edit, back, go}) {
            button->setAutoDefault(false);
            footer->addWidget(button);
        }
        box->addLayout(footer);
        connect(back, &QPushButton::clicked, this, &QDialog::reject);
        connect(query, &QLineEdit::textChanged, this, [this] { filter(nullptr); });
        connect(rows, &QTreeWidget::currentItemChanged, this, &Palette::describe);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, &Palette::describe);
        activation.bind(inspect, [this] {
            if (const auto *row = reviewed())
                this->explain(this, row->command, row->setting);
        });
        rows->setContextMenuPolicy(Qt::CustomContextMenu);
        connect(rows, &QTreeWidget::customContextMenuRequested, this, [this](const QPoint &point) {
            const auto *row = static_cast<Choice *>(rows->itemAt(point));
            if (!row || row->isHidden())
                return;
            auto *menu = new QMenu(rows);
            menu->setAttribute(Qt::WA_DeleteOnClose);
            menu->setObjectName("paletteContextMenu");
            // Filtering and the late settings catalog only hide or reorder rows.
            // Keep the clicked choice, not its position or the current selection.
            menu->addAction(inspect->text(), this, [this, row] {
                if (QApplication::activeModalWidget() == this && !row->isHidden())
                    this->explain(this, row->command, row->setting);
            })->setObjectName("paletteContextExplain");
            menu->popup(rows->viewport()->mapToGlobal(point));
        });
        activation.bind(edit, [this] {
            if (auto *row = reviewed(); row && row->command.bindable && this->settings)
                this->settings(this, {}, row->command.id);
        });
        activation.bind(go, [this, search] {
            auto *row = reviewed();
            if (!row || !row->command.available)
                return;
            const auto &command = row->command;
            this->recent.removeAll(command.id);
            this->recent.prepend(command.id);
            if (this->recent.size() > 12)
                this->recent.removeLast();
            if (row->setting || command.id == "settings.open") {
                this->settings(this, row->setting ? command.id : QString(), {});
                return;
            }
            // Only the host supplies callable actions. Even a setting with a
            // matching name can never dispatch a workspace operation.
            const auto run = command.open;
            if (acceptLayer(this, search) && acceptLayer(search)) run();
        });
        installListKeys(query, rows, keyboard["lists"].toObject()["palette"].toObject());
        query->installEventFilter(this);
        rows->installEventFilter(this);
        filter(nullptr);
        query->setFocus();
        open();
        if (!this->settings) {
            status("Read-only desk · Settings unavailable");
            return;
        }
        status("Reading setting names…");
        fetch(this, {"config", "keys"}, [this](const QJsonObject &data) {
            if (!data["keys"].isArray()) {
                status("Setting names unavailable · Open Settings to check the profile");
                return;
            }
            auto *selected = current();
            const bool cleared = rows->currentItem() && !selected;
            for (const auto &value : data["keys"].toArray()) {
                const auto key = value.toString();
                new Choice(rows, {key, key, "Inspect this setting and its origin. Nothing is applied.", {}, true, false, {}}, true, this->recent);
            }
            // A late catalog lookup must not redirect an existing choice.
            filter(selected, cleared);
            status(data["warning"].toBool() ? "Last approved profile · Check Settings" : "Release Enter to open · Esc returns to Search");
        });
    }

private:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (activation.filter(object, event)) {
            if (event->type() == QEvent::KeyPress && !static_cast<QKeyEvent *>(event)->isAutoRepeat() && go->isEnabled())
                reviewed(); // Reveal on press, never dispatch on the matching release.
            return true;
        }
        if (activation.composing() || (event->type() != QEvent::KeyPress && event->type() != QEvent::ShortcutOverride))
            return false;
        const auto &key = *static_cast<QKeyEvent *>(event);
        if (key.key() != Qt::Key_F1 || key.modifiers() != Qt::NoModifier || layoutCommit(key)) return false;
        event->accept();
        if (event->type() == QEvent::KeyPress && !key.isAutoRepeat()) inspect->click();
        return true;
    }

    void status(const QString &message)
    {
        guidance = message;
        note->setText(message);
    }

    const Choice *reviewed()
    {
        if (!choice.reveal()) return current();
        note->setText("Selection shown · Check the preview and repeat the action.");
        announce(note, note->text());
        return nullptr;
    }

    Choice *current() const
    {
        auto *item = rows->currentItem();
        return item && item->isSelected() && !item->isHidden() ? static_cast<Choice *>(item) : nullptr;
    }

    void filter(Choice *keep, bool cleared = false)
    {
        const auto raw = query->text();
        const auto trigger = shortcuts.find(raw);
        const auto text = words(raw);
        const auto terms = text.split(' ', Qt::SkipEmptyParts);
        // Never reinterpret a missed chord, dotted path or position as initials.
        const auto input = QStringView(raw).trimmed();
        const bool abbreviate = input.size() >= 3 && trigger.source.isEmpty() && !trigger.sequence &&
            std::all_of(input.begin(), input.end(), [](QChar c) { return c.isLetter(); });
        const auto letters = abbreviate ? QStringView(text) : QStringView();
        const QSignalBlocker blocked(rows);
        for (int i = 0; i < rows->topLevelItemCount(); ++i)
            static_cast<Choice *>(rows->topLevelItem(i))->match(text, terms, trigger, letters);
        rows->sortItems(0, Qt::AscendingOrder);
        rows->publishOrder();
        auto *first = rows->topLevelItem(0);
        auto *next = keep ? keep : !cleared && first && !first->isHidden() ? first : nullptr;
        rows->setCurrentItem(next, 0, QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
        if (current())
            rows->scrollToItem(current());
        describe();
    }

    void describe()
    {
        activation.cancel();
        note->setText(guidance);
        const auto *row = current();
        const bool canOpen = row && row->command.available;
        const bool canEdit = settings && row && row->command.bindable;
        if ((!row && inspect->hasFocus()) || (!canOpen && go->hasFocus()) || (!canEdit && edit->hasFocus()))
            query->setFocus();
        inspect->setEnabled(row != nullptr);
        go->setEnabled(canOpen);
        edit->setEnabled(canEdit);
        detail->setText(!row ? "No matching action or setting" :
            (row->command.available ? QString() : QString("Unavailable here · ")) +
            (row->abbreviation() ? QString("Abbreviation match · ") : QString()) + row->command.detail);
    }

    const ShortcutLookup shortcuts;
    QStringList &recent;
    SettingsRoute settings;
    ExplainRoute explain;
    QLineEdit *query = new LocalField;
    FilteredTree *rows = new FilteredTree;
    QLabel *detail = new QLabel;
    QLabel *note = new QLabel;
    QString guidance;
    QPushButton *inspect = new QPushButton("Explain…");
    QPushButton *edit = new QPushButton("Edit shortcut…"), *go = new QPushButton("Open");
    ListActivation activation{this, rows, go};
    VisibleChoice choice{rows, activation};
};
} // namespace

void openPalette(QDialog *search, const QJsonObject &keyboard, const QString &context, QList<DeskCommand> commands,
                 QStringList &recent, SettingsRoute settings, ExplainRoute explain)
{
    new Palette(search, keyboard, context, std::move(commands), recent, std::move(settings), std::move(explain));
}
