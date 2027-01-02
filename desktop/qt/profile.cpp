#include "alert_settings.h"
#include "colors.h"
#include "profile.h"
#include "customize.h"
#include "duration.h"
#include "health.h"
#include "filtered_tree.h"
#include "private_copy.h"
#include "profile_conflict.h"
#include "profile_import.h"
#include "keys.h"
#include "local_field.h"
#include "list_activation.h"
#include "list_editor.h"
#include "shortcuts.h"
#include "shortcut_lookup.h"
#include "tab_display.h"
#include "tree_place.h"
#include "typography.h"
#include "visible_message.h"
#include "workspace_settings.h"

#include <QApplication>
#include <QCheckBox>
#include <QDialog>
#include <QDir>
#include <QFile>
#include <QFileDialog>
#include <QFileInfo>
#include <QFontDatabase>
#include <QFontInfo>
#include <QHash>
#include <QHeaderView>
#include <QIcon>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QMimeData>
#include <QPlainTextEdit>
#include <QProcess>
#include <QPushButton>
#include <QScrollArea>
#include <QScrollBar>
#include <QSignalBlocker>
#include <QStackedWidget>
#include <QSet>
#include <QStringDecoder>
#include <QTabWidget>
#include <QTextCursor>
#include <QTextDocument>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <algorithm>
#include <utility>

ProfileDraft::ProfileDraft()
{
    // Observe the document even when a load blocks editor notifications.
    // Replacing the whole source is a new revision, not a reset to zero.
    connect(document(), &QTextDocument::contentsChanged, this, [this] { ++version; });
}

void ProfileDraft::load(const QString &text, const QByteArray &bytes)
{
    setPlainText(text);
    original = bytes;
    loaded = version;
}

std::optional<QByteArray> ProfileDraft::bytes() const
{
    if (loaded == version)
        return original;
    if (document()->characterCount() - 1 > maxBytes)
        return std::nullopt;
    // toPlainText also changes nonbreaking spaces to ASCII spaces. That
    // can silently turn invalid JSON into an accepted shortcut mapping.
    auto text = document()->toRawText();
    text.replace(QChar::ParagraphSeparator, '\n');
    auto encoded = text.toUtf8();
    if (original.contains("\r\n"))
        encoded.replace("\n", "\r\n");
    if (encoded.size() > maxBytes)
        return std::nullopt;
    return encoded;
}
void ProfileDraft::insertFromMimeData(const QMimeData *data)
{
    const auto text = data->text();
    if (text.isEmpty())
        return;
    const auto bytes = text.size() <= maxBytes ? text.toUtf8() : QByteArray();
    if (bytes.isEmpty() || bytes.size() > maxBytes) {
        emit failed("Paste exceeds 256 KiB. Draft unchanged.");
        return;
    }
    const auto cursor = textCursor();
    const bool whole = cursor.selectionStart() == 0 && cursor.selectionEnd() == document()->characterCount() - 1;
    insertPlainText(text);
    if (whole) {
        original = bytes;
        loaded = version;
    }
}

void ProfileDraft::chooseFile(const QString &title, const QString &filter)
{
    auto *picker = new QFileDialog(window(), title);
    picker->setAttribute(Qt::WA_DeleteOnClose);
    picker->setFileMode(QFileDialog::ExistingFile);
    picker->setNameFilter(filter);
    connect(picker, &QFileDialog::fileSelected, this, [this](const QString &name) {
        QFile file(name);
        if (!QFileInfo(name).isFile() || !file.open(QIODevice::ReadOnly)) {
            emit failed("Cannot open this file. Choose a readable, regular file.");
            return;
        }
        const auto bytes = file.read(maxBytes + 1);
        if (file.error() != QFileDevice::NoError) {
            emit failed("Import failed · " + file.errorString());
            return;
        }
        if (bytes.size() > maxBytes) {
            emit failed("File exceeds 256 KiB. Draft unchanged.");
            return;
        }
        using Flag = QStringConverter::Flag;
        QStringDecoder decode(QStringDecoder::Utf8, Flag::Stateless | Flag::ConvertInitialBom);
        const QString text = decode(bytes);
        if (decode.hasError()) {
            emit failed("File is not valid UTF-8. Draft unchanged.");
            return;
        }
        load(text, bytes);
        emit fileReady();
    });
    picker->open();
}

namespace ProfileUi {

QPushButton *button(const QString &id, const QString &text)
{
    auto *b = new QPushButton(text);
    b->setObjectName(id);
    b->setAccessibleName(text);
    b->setAutoDefault(false);
    return b;
}

QLabel *label(const QString &id)
{
    auto *l = new QLabel;
    l->setObjectName(id);
    l->setTextFormat(Qt::PlainText);
    l->setWordWrap(true);
    l->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    return l;
}

FilteredTree *table(const QString &id, const QString &name, const QStringList &columns)
{
    auto *tree = new FilteredTree;
    tree->setObjectName(id);
    tree->setAccessibleName(name);
    tree->setHeaderLabels(columns);
    tree->setRootIsDecorated(false);
    tree->setUniformRowHeights(true);
    tree->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
    tree->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
    tree->header()->setStretchLastSection(false);
    tree->header()->setSectionResizeMode(QHeaderView::ResizeToContents);
    tree->header()->setResizeContentsPrecision(-1);
    return tree;
}

QString displayValue(const QJsonValue &value)
{
    if (value.isNull())
        return "(absent)";
    // Qt 6.2 serializes documents, not individual values. Keep string quotes
    // and array order so a literal cannot look like an absent key or number.
    const auto json = QJsonDocument(QJsonArray{value}).toJson(QJsonDocument::Compact);
    return QString::fromUtf8(json.constData() + 1, json.size() - 2);
}

QString localReadiness(const QJsonObject &appearance, const QJsonArray &notes)
{
    const auto type = terminalType(appearance);
    QStringList lines;
    if (!type.warning.isEmpty()) lines << type.warning;
    if (appearance["theme"] == "Custom" && deskContrastAdjusted(appearance))
        lines << "Custom colors adjusted for contrast.";
    lines << QString("Local terminal face: %1 at %2 px. Inner padding: %3 px. Ligatures: %4.")
                 .arg(QFontInfo(type.font).family()).arg(type.font.pixelSize()).arg(type.padding)
                 .arg(type.ligatures == "font" ? QStringLiteral("font default") : type.ligatures);
    for (const auto &item : notes) lines << item.toString();
    return lines.join('\n');
}

} // namespace ProfileUi

namespace {
using namespace ProfileUi;

constexpr int maxBytes = ProfileDraft::maxBytes;

// TOML offsets count UTF-8 bytes; Qt uses UTF-16 and one paragraph
// boundary per CRLF pair. Count a leading BOM just like setPlainText.
std::optional<int> editorPosition(const QByteArray &input, qint64 offset, const QTextDocument *document)
{
    if (offset < 0 || offset > input.size()) return {};
    using Flag = QStringConverter::Flag;
    QStringDecoder decode(QStringDecoder::Utf8, Flag::Stateless | Flag::ConvertInitialBom);
    const QString prefix = decode(QByteArrayView(input).first(offset));
    const auto position = prefix.size() - prefix.count("\r\n");
    if (decode.hasError() || position >= document->characterCount()) return {};
    return int(position);
}

// A setting path, a portable chord or a scoped list action identifies a
// row. Physical labels, effective values and origins can all change.
struct SettingsPlace {
    TreePlace top;
    QVariant selected;

    explicit SettingsPlace(QTreeWidget *tree) : top(TreePlace::capture(tree))
    {
        const auto *row = tree->currentItem();
        if (row && row->isSelected() && !row->isHidden()) selected = row->data(0, Qt::UserRole);
    }

    QTreeWidgetItem *restore(QTreeWidget *tree) const
    {
        QTreeWidgetItem *match = nullptr;
        if (selected.isValid()) {
            for (int i = 0; i < tree->topLevelItemCount(); ++i) {
                auto *row = tree->topLevelItem(i);
                if (!row->isHidden() && row->data(0, Qt::UserRole) == selected) {
                    match = row;
                    break;
                }
            }
        }
        tree->setCurrentItem(match);
        top.restore(tree);
        return match;
    }
};

void filtered(QLineEdit *field, FilteredTree *rows, int count, const QString &label)
{
    rows->publishOrder();
    field->setAccessibleDescription(count ? QString("%1 matching %2 · Down to review").arg(count).arg(label) : "No matches");
}

void addKeys(QTreeWidget *tree, const QJsonObject &object, const QJsonObject &origins,
             const QString &prefix = {})
{
    for (auto it = object.begin(); it != object.end(); ++it) {
        const auto key = prefix + it.key();
        const auto value = it.value();
        if (value.isObject() && !value.toObject().isEmpty())
            addKeys(tree, value.toObject(), origins, key + '.');
        else {
            auto *row = new QTreeWidgetItem(tree, {key, displayValue(value), origins.value(key).toString()});
            row->setData(0, Qt::UserRole, key);
        }
    }
}

void addRowDetails(QVBoxLayout *box, FilteredTree *rows, QLabel *info, const QString &name, const QString &prompt)
{
    auto *details = new QScrollArea;
    details->setFrameShape(QFrame::NoFrame);
    details->setWidgetResizable(true);
    details->setFixedHeight(3 * info->fontMetrics().lineSpacing() + 4);
    details->setAccessibleName(name);
    info->setText(prompt);
    info->setAlignment(Qt::AlignLeft | Qt::AlignTop);
    details->setWidget(info);
    box->addWidget(details);
    QObject::connect(rows, &QTreeWidget::currentItemChanged, info, [info, details, prompt](QTreeWidgetItem *row) {
        info->setText(row ? row->data(0, Qt::UserRole + 3).toString() : prompt);
        details->verticalScrollBar()->setValue(0);
    });
}

// Use the same scope for removed keys and current ones. Prefixes are
// complete path components, never user-supplied labels or cell values.
void describeEffects(QTreeWidget *tree, const QHash<QString, QString> &effects, bool changes)
{
    for (int i = 0; i < tree->topLevelItemCount(); ++i) {
        auto *row = tree->topLevelItem(i);
        auto key = row->text(0);
        auto found = effects.constFind(key);
        while (found == effects.cend()) {
            const auto end = key.lastIndexOf('.');
            if (end < 0) break;
            key.truncate(end);
            found = effects.constFind(key);
        }
        QString note = found == effects.cend() ? QStringLiteral("Effect not reported. Check Local readiness.") : found.value();
        if (changes) note.prepend(row->data(0, Qt::UserRole).toString());
        row->setData(0, Qt::UserRole + 3, note);
        row->setData(0, Qt::AccessibleDescriptionRole, changes ? note : "Origin · " + row->text(2) + " · " + note);
    }
}

QTreeWidgetItem *matchingShortcuts(QLineEdit *shortcutSearch, FilteredTree *shortcuts, const ShortcutLookup &lookup)
{
    const auto query = shortcutSearch->text().simplified();
    const auto trigger = lookup.find(query);
    const auto binding = "binding:" + trigger.source;
    const auto terms = query.split(' ', Qt::SkipEmptyParts);
    QTreeWidgetItem *first = nullptr;
    int matches = 0;
    for (int i = 0; i < shortcuts->topLevelItemCount(); ++i) {
        auto *row = shortcuts->topLevelItem(i);
        bool match;
        if (trigger.sequence) {
            match = !trigger.source.isEmpty() && row->data(0, Qt::UserRole) == binding;
        } else {
            const auto text = row->data(0, Qt::UserRole + 1).toString();
            match = std::all_of(terms.cbegin(), terms.cend(), [&](const QString &term) {
                return text.contains(term, Qt::CaseInsensitive);
            });
        }
        // Keep the portable source (including reset authority) unchanged.
        const auto original = row->data(0, Qt::UserRole + 4);
        if (trigger.sequence && match) {
            if (!original.isValid()) row->setData(0, Qt::UserRole + 4, row->text(0));
            row->setText(0, trigger.label);
        } else if (original.isValid()) {
            row->setText(0, original.toString());
            row->setData(0, Qt::UserRole + 4, {});
        }
        row->setHidden(!match);
        matches += match;
        if (!first && match)
            first = row;
    }
    filtered(shortcutSearch, shortcuts, matches, "shortcuts");
    return first;
}

// Both views use effective physical winners. Only Settings has the source
// origins of individual list motions and can offer to reset a profile key.
int populateShortcuts(FilteredTree *shortcuts, const QJsonObject &keyboard, const QJsonObject *origins)
{
    shortcuts->clear();
    const auto leader = keyboard["leader"].toString();
    const auto alternates = alternateLeaders(keyboard);
    const auto timeout = QString::number(keyboard["timeoutMs"].toInt() / 1000.0);
    int issues = 0;
    bool refreshBound = false;
    const auto rules = keyboard["rules"].toArray();
    for (const auto &value : rules) {
        const auto rule = value.toObject();
        const auto action = rule["action"].toString();
        const auto origin = rule["origin"].toString();
        const auto source = rule["source"].toString();
        const auto chord = rule["chord"].toString();
        const bool leaf = rule["afterLeader"].toBool();
        const auto sequence = leaf ? leader + " → " + chord : chord;
        const auto shadow = rule["shadows"].toString();
        QStringList notes;
        if (!rule["available"].toBool())
            notes << "Unavailable in this desktop. Nothing will be sent.";
        for (const auto &warning : rule["warnings"].toArray())
            notes << warning.toString();
        if (!shadow.isEmpty())
            notes << "Overrides " + shadow + " where this shortcut applies.";
        const auto contexts = rule["contexts"].toArray();
        const bool desk = contexts.contains("desk"), inspector = contexts.contains("inspector");
        const auto state = !rule["available"].toBool() ? "Unavailable" : !notes.isEmpty() ? "Check" :
                           origin == "window" ? "Window" : desk ? "Terminal + desk" : inspector ? "Terminal + panel" : "Terminal";
        issues += !notes.isEmpty();
        const QStringList columns{sequence, action, state, origin};
        auto *row = new QTreeWidgetItem(shortcuts, columns);
        if (!notes.isEmpty())
            row->setForeground(2, shortcuts->palette().color(QPalette::LinkVisited));
        if (leaf || action == "leader" || action == "leader.alternate")
            notes << "Release " + (leaf ? QString("the leader") : chord) + " first. " + timeout + " s · Esc cancels.";
        if (leaf && !alternates.isEmpty())
            notes << (source == "leader leader" ? "Or repeat the same alternate leader: " : "Also after: ")
                     + alternates.join(", ") + '.';
        if (action == "leader.send")
            notes << "Sends the original leader once to the same writer only.";
        if (action == "keyboard.help") notes << "Search shortcuts or check a key without running it.";
        if (action == "window.close") notes << "Detach this window. The jobs keep running.";
        if (shadow == "window.close") notes << "Use the window controls to detach instead.";
        if (action == "refresh") {
            refreshBound = true;
            notes << "Reload the local profile and reconnect this desk. Jobs do not restart.";
        }
        const auto detail = source + "  ·  " + (origin == "window" ? "Window shortcut" :
            desk ? "Terminal and workspace controls, including empty spaces, outside text fields, dialogs, Review and composition" :
            inspector ? "Terminal and Files/Changes controls, outside text fields, Review and composition" :
            "Focused terminal only, outside Review and composition") + "\n" + notes.join(' ');
        row->setData(0, Qt::UserRole, "binding:" + source);
        row->setData(0, Qt::AccessibleDescriptionRole, action + " · " + state + " · " + origin);
        row->setData(0, Qt::UserRole + 3, detail.trimmed());
        row->setData(0, Qt::UserRole + 1, columns.join(' ') + ' ' + detail);
        if (origin == "profile") row->setData(0, Qt::UserRole + 2, source);
    }
    const auto lists = keyboard["lists"].toObject();
    for (auto scope = lists.begin(); scope != lists.end(); ++scope) {
        auto name = scope.key();
        name[0] = name.at(0).toUpper();
        const auto motions = scope.value().toObject();
        for (auto motion = motions.begin(); motion != motions.end(); ++motion) {
            const auto key = "list_keys." + scope.key() + '_' + motion.key();
            const auto chord = motion.value().toString();
            const auto origin = origins ? origins->value(key).toString("desktop") : QString("active");
            const QStringList columns{chord, key, name + " list", origin};
            const auto detail = "List navigation · " + name + ' ' + motion.key().replace('_', ' ') +
                (origin == "desktop" ? " · Default" : "") +
                (chord == "off" ? " · Off leaves the key to query editing." : " · Does not bind terminal input.");
            auto *row = new QTreeWidgetItem(shortcuts, columns);
            row->setData(0, Qt::UserRole, key);
            row->setData(0, Qt::AccessibleDescriptionRole, key + " · " + origin + " · List only");
            row->setData(0, Qt::UserRole + 3, detail);
            row->setData(0, Qt::UserRole + 1, columns.join(' ') + ' ' + detail);
        }
    }
    if (!origins && !refreshBound) {
        const QStringList columns{"Unbound", "refresh", "Actions", "desk"};
        auto *row = new QTreeWidgetItem(shortcuts, columns);
        const QString detail = "Search → Actions → Refresh · Reload the local profile and reconnect this desk. Jobs do not restart.";
        row->setData(0, Qt::AccessibleDescriptionRole, detail);
        row->setData(0, Qt::UserRole + 1, columns.join(' ') + ' ' + detail);
        row->setData(0, Qt::UserRole + 3, detail);
    }
    return issues;
}

class Profile final : public QDialog {
public:
    Profile(QWidget *parent, const QJsonObject &instance, std::function<void(const QJsonObject &)> applied,
            const QString &setting, const QString &action, ProfileWindow window, GuideBar *guide)
        : QDialog(parent), applied(std::move(applied)), target(action.isEmpty() ? setting : action),
          targetShortcut(!action.isEmpty())
    {
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("profileDialog");
        setWindowTitle(parent ? "Settings · Profile" : "Gentrix · Settings only");
        resize(1000, 660);
        if (!parent) {
            setWindowIcon(QIcon(":/weave.png"));
            setPalette(deskColors({}));
        }
        deskStyle(this, (parent ? QString() : deskWindowStyle()) + R"(
            QLabel#profilePath { font-weight: 600; }
            QLabel#profileDigest { color: palette(light); }
            QLabel#profileWarning { color: palette(link-visited); }
            QLineEdit, QTreeWidget { background: palette(base); border: 1px solid palette(mid);
                padding: 5px; selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QLineEdit:focus, QTreeWidget:focus { border-color: palette(bright-text); }
            QHeaderView::section, QTabBar::tab { background: palette(button); padding: 6px; border: none; }
            QTabBar::tab:selected, QPushButton#profileApply:enabled { background: palette(alternate-base); color: palette(link); }
            QTabWidget::pane { border: none; }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *header = new QHBoxLayout;
        header->addWidget(path, 1);
        connect(exportCopy, &QPushButton::clicked, this, [this] {
            if (const auto bytes = draftBytes())
                exportProfile(this, source, *bytes);
        });
        header->addWidget(exportCopy);
        auto *compare = button("compareSetups", "Compare setups…");
        connect(compare, &QPushButton::clicked, this, [this, instance] { compareSetups(this, instance); });
        header->addWidget(compare);
        auto *health = button("dataHealth", "Data health…");
        health->setEnabled(!instance.isEmpty());
        health->setToolTip("Compare keeper and saved layout, review storage and preview redacted diagnostics");
        connect(health, &QPushButton::clicked, this, [this, instance] { inspectHealth(this, instance); });
        header->addWidget(health);
        if (window.power) {
            auto *power = button("profilePower", "Power…");
            power->setAccessibleDescription("Adjust this window’s rendering or review keeper sleep prevention, separate from the profile.");
            connect(power, &QPushButton::clicked, this, [this, show = std::move(window.power)] { show(this); });
            header->addWidget(power);
        }
        if (!parent) {
            health->hide();
            auto *device = button("deviceData", "Device data…");
            device->setToolTip("Check private record sizes, saved diagnostics or Saved text without starting a desk");
            connect(device, &QPushButton::clicked, this, [this] { inspectDeviceData(this); });
            header->addWidget(device);
        }
        box->addLayout(header);
        box->addWidget(digest);
        box->addWidget(warning);
        warning->hide();
        auto *scope = new QLabel(parent ? "A changed draft replaces the entire profile, including comments. Omitted settings use defaults. "
                                        "Applying does not launch tools or change running terminals."
                                      : "Settings only · No desk, services or shell started. A changed draft replaces the entire profile, "
                                        "including comments. Omitted settings use defaults.");
        scope->setWordWrap(true);
        box->addWidget(scope);
        auto *body = new QHBoxLayout;
        box->addLayout(body, 1);
        auto *left = new QVBoxLayout;
        body->addLayout(left, 5);
        auto *heading = new QHBoxLayout;
        sourceTitle->setWordWrap(true);
        heading->addWidget(sourceTitle, 1);
        heading->addWidget(importGroups);
        heading->addWidget(importFile);
        left->addLayout(heading);
        auto *sections = new QHBoxLayout;
        sections->addWidget(workspace);
        sections->addWidget(editTabs);
        sections->addWidget(editTimers);
        sections->addWidget(alerts);
        sections->addWidget(customize);
        sections->addStretch();
        left->addLayout(sections);
        source->setObjectName("profileSource");
        source->setAccessibleName("Profile TOML draft");
        source->setPlaceholderText("Paste or edit the full TOML profile here");
        previous->setReadOnly(true);
        previous->setAccessibleName("Previous profile TOML");
        for (QPlainTextEdit *editor : {static_cast<QPlainTextEdit *>(source), previous}) {
            editor->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
            editor->setLineWrapMode(QPlainTextEdit::NoWrap);
            editor->setTabChangesFocus(true);
            editors->addWidget(editor);
        }
        left->addWidget(editors, 1);
        auto *actions = new QHBoxLayout;
        actions->addWidget(plan);
        actions->addWidget(rollback);
        actions->addWidget(migrate);
        left->addLayout(actions);

        auto *right = new QVBoxLayout;
        body->addLayout(right, 6);
        auto *effective = new QWidget;
        auto *list = new QVBoxLayout(effective);
        list->setContentsMargins(0, 6, 0, 0);
        auto *filter = new QHBoxLayout;
        search->setObjectName("profileSearch");
        search->setAccessibleName("Search keys, values and origins");
        search->setPlaceholderText(search->accessibleName());
        search->setClearButtonEnabled(true);
        filter->addWidget(search, 1);
        filter->addWidget(count);
        filter->addWidget(goToValue);
        list->addLayout(filter);
        list->addWidget(keys, 1);
        addRowDetails(list, keys, label("settingEffect"), "Setting owner and timing", "Select a setting to see when it takes effect.");
        installListKeys(search, keys, {}, ListEntry::FirstIfEmpty);
        approval.bind(goToValue, [this] {
            const auto span = selectedSpan();
            if (span.isEmpty()) return;
            QPlainTextEdit *editor = isRollback() ? previous : source;
            const auto bytes = displayed["source"].toString().toUtf8();
            const auto position = editorPosition(bytes, span["start"].toInteger(-1), editor->document());
            if (!position) return;
            QTextCursor cursor(editor->document());
            cursor.setPosition(*position);
            editor->setTextCursor(cursor);
            editor->setFocus();
            editor->centerCursor();
        });
        connect(keys, &QTreeWidget::currentItemChanged, this, &Profile::updateValueLink);
        connect(keys, &QTreeWidget::itemSelectionChanged, this, &Profile::updateValueLink);
        tabs->addTab(effective, "Current settings");
        auto *reviewPage = new QWidget;
        auto *reviewBox = new QVBoxLayout(reviewPage);
        reviewBox->setContentsMargins(0, 6, 0, 0);
        changeSearch->setObjectName("changeSearch");
        changeSearch->setAccessibleName("Search changes by key, kind, before or after");
        changeSearch->setPlaceholderText("Search changes by key, kind or value");
        changeSearch->setClearButtonEnabled(true);
        reviewBox->addWidget(changeSearch);
        reviewBox->addWidget(changeCount);
        routeNote->setText("Route scope compares portable settings only. Check changed matches in Compare setups. No local bindings were read or changed.");
        reviewBox->addWidget(routeNote);
        reviewBox->addWidget(changes, 1);
        addRowDetails(reviewBox, changes, label("changeEffect"), "Change owner and timing", "Select a change to see when it takes effect.");
        installListKeys(changeSearch, changes, {}, ListEntry::FirstIfEmpty);
        connect(changeSearch, &QLineEdit::textChanged, this, [this] {
            approval.cancel();
            filterChanges();
        });
        tabs->addTab(reviewPage, "Changes");
        tabs->setTabVisible(1, false);
        auto *keyboard = new QWidget;
        auto *keyBox = new QVBoxLayout(keyboard);
        keyBox->setContentsMargins(0, 6, 0, 0);
        auto *safe = new QCheckBox("Use built-in shortcuts in this window only");
        safe->setObjectName("safeKeys");
        safe->setChecked(window.safeKeys);
        safe->setEnabled(bool(window.changeKeys));
        if (window.changeKeys)
            connect(safe, &QCheckBox::toggled, this, std::move(window.changeKeys));
        auto *recovery = new QHBoxLayout;
        recovery->addWidget(safe, 1);
        recovery->addWidget(probe);
        recovery->addWidget(resetKey);
        connect(probe, &QPushButton::clicked, this, [this, safe] {
            QString scope = !token.isEmpty() ? "Proposed profile · Not applied" :
                displayed["warning"].toString().isEmpty() ? "Current profile" : "Last approved profile · File rejected";
            if (safe->isChecked()) scope += " · Built-in shortcuts override this profile in this window";
            checkShortcuts(this, displayed["keyboard"].toObject(), scope);
        });
        keyBox->addLayout(recovery);
        if (!parent) safe->hide();
        auto *keyScope = new QLabel(parent ? "Built-in mode is immediate. Reset edits the draft only. The table shows the profile."
                                           : "Reset edits the draft only. The table shows the profile.");
        keyScope->setWordWrap(true);
        keyBox->addWidget(keyScope);
        shortcutSearch->setObjectName("shortcutSearch");
        shortcutSearch->setAccessibleName("Search shortcuts, actions and conflicts");
        shortcutSearch->setPlaceholderText(shortcutSearch->accessibleName());
        shortcutSearch->setClearButtonEnabled(true);
        auto *tools = new QHBoxLayout;
        tools->addWidget(shortcutSearch, 1);
        tools->addWidget(editKeys);
        tools->addWidget(editLists);
        keyBox->addLayout(tools);
        const auto edit = [this](auto editor, auto &...context) {
            if (const auto bytes = draftBytes()) {
                editor(this, *bytes, [this, base = source->revision()](const QByteArray &updated) {
                    if (base != source->revision()) {
                        status->setText("Draft changed · Reopen the editor to review the current draft.");
                        return;
                    }
                    discardPlan();
                    setDraft(QString::fromUtf8(updated), updated);
                    review();
                }, context...);
            }
        };
        connect(importGroups, &QPushButton::clicked, this, [edit] { edit(importSettings); });
        connect(migrate, &QPushButton::clicked, this, [edit] { edit(migrateProfile); });
        connect(editKeys, &QPushButton::clicked, this, [edit] { edit(editShortcuts); });
        connect(editLists, &QPushButton::clicked, this, [edit] { edit(editListKeys); });
        connect(workspace, &QPushButton::clicked, this, [edit] { edit(editWorkspace); });
        connect(editTabs, &QPushButton::clicked, this, [edit] { edit(editTabDisplay); });
        connect(editTimers, &QPushButton::clicked, this, [edit] { edit(editRecovery); });
        connect(alerts, &QPushButton::clicked, this, [edit] { edit(editAlerts); });
        connect(customize, &QPushButton::clicked, this, [edit, guide] { edit(editAppearance, guide); });
        keyBox->addWidget(shortcuts, 1);
        installListKeys(shortcutSearch, shortcuts, {}, ListEntry::FirstIfEmpty);
        addRowDetails(keyBox, shortcuts, shortcutInfo, "Shortcut scope and warnings", "Select a shortcut for details.");
        resetKey->setToolTip("Remove just the selected profile chord from the draft and review the resulting shortcuts.");
        approval.bind(resetKey, [this] {
            const auto chord = selectedChord();
            if (chord.isEmpty()) return;
            const auto bytes = draftBytes();
            if (!bytes) return;
            const QJsonArray rows{QJsonObject{{"chord", chord}, {"action", "remove"}}};
            run({"shortcuts", "stage", "merge", "-"}, QJsonDocument(QJsonObject{
                {"source", QString::fromUtf8(*bytes)}, {"rows", rows}
            }).toJson(QJsonDocument::Compact));
        });
        tabs->addTab(keyboard, "Shortcuts");
        connect(tabs, &QTabWidget::currentChanged, this, [this] { approval.cancel(); });
        connect(shortcutSearch, &QLineEdit::textChanged, this, [this] { filterShortcuts(); });
        connect(shortcuts, &QTreeWidget::currentItemChanged, this, &Profile::updateResetKey);
        connect(shortcuts, &QTreeWidget::itemSelectionChanged, this, &Profile::updateResetKey);
        right->addWidget(tabs, 3);
        auto *local = new QHBoxLayout;
        local->addWidget(new QLabel("Local readiness"), 1);
        backup->setToolTip("Preserve the file on disk, even when Settings cannot load it. Does not save the draft.");
        approval.bind(backup, [this] { backupProfile(this); });
        local->addWidget(backup);
        local->addWidget(inspect);
        right->addLayout(local);
        if (window.inspect) {
            connect(inspect, &QPushButton::clicked, this, [this, show = std::move(window.inspect)] {
                show(this, displayed, !token.isEmpty());
            });
        } else {
            inspect->hide();
        }
        readiness->setReadOnly(true);
        readiness->setTabChangesFocus(true);
        readiness->setObjectName("profileReadiness");
        readiness->setAccessibleName("Local readiness");
        right->addWidget(readiness, 2);
        auto *footer = new QHBoxLayout;
        footer->addWidget(status, 1);
        goToError->hide();
        approval.bind(goToError, [this] {
            if (busy || source->isReadOnly() || source->revision() != issueRevision) return;
            QTextCursor cursor(source->document());
            cursor.setPosition(issuePosition);
            source->setTextCursor(cursor);
            source->setFocus();
            source->centerCursor();
        });
        footer->addWidget(goToError);
        footer->addWidget(closeButton);
        footer->addWidget(apply);
        box->addLayout(footer);

        connect(search, &QLineEdit::textChanged, this, &Profile::filterKeys);
        connect(source, &QPlainTextEdit::textChanged, this, [this] {
            discardPlan();
            updateResetKey();
            updateValueLink();
            status->setText("Draft changed · Review again before applying.");
        });
        connect(source, &ProfileDraft::failed, this, [this](const QString &message) {
            discardPlan();
            status->setText(message);
        });
        connect(importFile, &QPushButton::clicked, this, [this] {
            source->chooseFile("Import a profile into the draft", "TOML profiles (*.toml);;All files (*)");
        });
        connect(source, &ProfileDraft::fileReady, this, [this] {
            discardPlan();
            status->setText("Imported into draft only · Review before applying.");
        });
        approval.bind(plan, [this] {
            if (current.isEmpty())
                run({"show"});
            else
                review();
        });
        approval.bind(rollback, [this] {
            if (isRollback()) {
                discardPlan();
                status->setText("Rollback cancelled · Draft retained.");
            } else {
                run({"plan", "--previous"});
            }
        });
        approval.bind(apply, [this] {
            if (isRollback())
                run({"rollback", token});
            else
                run({"apply", "-", token}, reviewed);
        });
        connect(closeButton, &QPushButton::clicked, this, &Profile::reject);
        // A palette route owns the initial field, not the focus or text
        // when config show eventually replies. Even A → B → A supersedes it.
        auto *initial = targetShortcut ? shortcutSearch : search;
        if (targetShortcut) tabs->setCurrentIndex(2);
        initial->setText(target);
        initial->setFocus();
        initial->selectAll();
        const auto browse = [this] {
            target.clear();
            revealChanges = false;
        };
        connect(tabs, &QTabWidget::currentChanged, this, browse);
        for (auto *filter : {search, shortcutSearch}) connect(filter, &QLineEdit::textChanged, this, browse);
        for (auto *list : {keys, shortcuts})
            connect(list, &QTreeWidget::itemSelectionChanged, this, [this, browse] { if (busy) browse(); });
        run({"show"});
    }

private:
    bool isRollback() const { return editors->currentWidget() == previous; }

    void reject() override
    {
        // Do not terminate the writer between replacement and its receipt.
        if (!saving)
            QDialog::reject();
    }

    bool matchesEditor() const { return isRollback() || displayedRevision == source->revision(); }

    QJsonObject selectedSpan() const
    {
        const auto *row = keys->currentItem();
        if (busy || !matchesEditor() || !row || !row->isSelected() || row->isHidden()) return {};
        return displayed["sourceSpans"].toObject()[row->text(0)].toObject();
    }

    void updateValueLink()
    {
        approval.cancel();
        const bool located = !selectedSpan().isEmpty();
        const QString hint = !matchesEditor() ? "Review changes to locate values in the edited draft." :
            !located ? "Select a setting with an explicit value in the displayed profile." :
            isRollback() ? "Go to this value in the read-only previous profile." : "Go to this value in the TOML draft.";
        goToValue->setEnabled(located);
        goToValue->setToolTip(hint);
        goToValue->setAccessibleDescription(hint);
    }

    QString selectedChord() const
    {
        const auto *row = shortcuts->currentItem();
        if (busy || isRollback() || !matchesEditor() || !row || !row->isSelected() || row->isHidden())
            return {};
        // Use the portable source, never its Linux expansion or the label
        // of the command it displaced. List keys have their own editor.
        return row->data(0, Qt::UserRole + 2).toString();
    }

    void updateResetKey()
    {
        approval.cancel();
        resetKey->setEnabled(!selectedChord().isEmpty());
        const bool reviewed = matchesEditor();
        probe->setEnabled(!busy && reviewed && !displayed["keyboard"].toObject().isEmpty());
        probe->setToolTip(reviewed ? "Try shortcuts against this table without running them" : "Review changes before checking a draft shortcut");
    }

    void controls()
    {
        const bool ready = !busy && !current.isEmpty();
        inspect->setEnabled(!busy);
        backup->setEnabled(!busy);
        updateResetKey();
        updateValueLink();
        source->setReadOnly(!ready || isRollback());
        exportCopy->setEnabled(ready && !isRollback());
        importGroups->setEnabled(ready && !isRollback());
        migrate->setEnabled(ready && !isRollback());
        importFile->setEnabled(ready && !isRollback());
        editKeys->setEnabled(ready && !isRollback());
        editLists->setEnabled(ready && !isRollback());
        workspace->setEnabled(ready && !isRollback());
        editTabs->setEnabled(ready && !isRollback());
        editTimers->setEnabled(ready && !isRollback());
        alerts->setEnabled(ready && !isRollback());
        customize->setEnabled(ready && !isRollback());
        plan->setEnabled(!busy && !isRollback());
        plan->setText(current.isEmpty() ? "Retry reading profile" : current["warning"].toString().isEmpty()
                      ? "Review changes" : "Compare with disk…");
        plan->setAccessibleName(plan->text());
        rollback->setEnabled(ready && current["canRollback"].toBool());
        rollback->setText(isRollback() ? "Back to draft" : "Review rollback");
        rollback->setAccessibleName(rollback->text());
        apply->setEnabled(ready && !token.isEmpty());
        apply->setText(isRollback() ? "Apply rollback" : displayed["sourceUnchanged"].toBool() ? "Approve for recovery" : "Apply replacement");
        apply->setAccessibleName(apply->text());
        closeButton->setEnabled(!saving);
        sourceTitle->setText(isRollback() ? "Previous profile · Read only" : "TOML draft · UTF-8 · 256 KiB max");
    }

    static int filterRows(QLineEdit *field, FilteredTree *rows, const QString &label)
    {
        const auto query = field->text().trimmed();
        int matches = 0;
        for (int i = 0; i < rows->topLevelItemCount(); ++i) {
            auto *row = rows->topLevelItem(i);
            bool match = query.isEmpty();
            for (int column = 0; column < rows->columnCount() && !match; ++column)
                match = row->text(column).contains(query, Qt::CaseInsensitive);
            row->setHidden(!match);
            matches += match;
        }
        filtered(field, rows, matches, label);
        if (rows->currentItem() && rows->currentItem()->isHidden()) rows->setCurrentItem(nullptr);
        return matches;
    }

    void filterKeys()
    {
        const int matches = filterRows(search, keys, "settings");
        updateValueLink();
        count->setText(matches == 1 ? "1 key" : matches ? QString("%1 keys").arg(matches) : "No matches");
    }

    void filterChanges()
    {
        const int matches = filterRows(changeSearch, changes, "changes");
        const int total = changes->topLevelItemCount();
        if (matches != total) {
            changeCount->setText(QString("%1 of %2 · Apply replaces the whole file").arg(matches).arg(total));
            changeSearch->setAccessibleDescription(changeCount->text());
        }
        changeCount->setVisible(matches != total);
    }

    void filterShortcuts(const SettingsPlace *previousPlace = nullptr)
    {
        auto *first = matchingShortcuts(shortcutSearch, shortcuts, shortcutLookup);
        if (!previousPlace) shortcuts->setCurrentItem(first);
        else if (!previousPlace->restore(shortcuts))
            shortcutInfo->setText(previousPlace->selected.isValid() ? "Previous binding no longer listed. Select another shortcut."
                                                                     : "Select a shortcut for details.");
        updateResetKey();
        if (!first) shortcutInfo->setText("No matching shortcuts");
    }

    void selectTarget()
    {
        auto *table = targetShortcut ? shortcuts : keys;
        const auto rows = table->findItems(target, Qt::MatchExactly | Qt::MatchCaseSensitive, targetShortcut ? 1 : 0);
        if (!rows.isEmpty()) {
            table->setCurrentItem(rows.first());
            table->scrollToItem(rows.first());
        } else if (targetShortcut) {
            shortcuts->setCurrentItem(nullptr);
            shortcutInfo->setText("No shortcut assigned to " + target + ". Choose Edit or import… to add one.");
        }
        target.clear();
    }

    void presentShortcuts(const QJsonObject &keyboard, const QJsonObject &origins, bool preview)
    {
        const SettingsPlace place(shortcuts);
        const bool initial = !shortcuts->topLevelItemCount();
        shortcutLookup = ShortcutLookup(keyboard);
        const int issues = populateShortcuts(shortcuts, keyboard, &origins);
        tabs->setTabText(2, (preview ? QString("Proposed shortcuts") : QString("Shortcuts")) +
                         (issues ? QString(" · %1 to check").arg(issues) : QString()));
        filterShortcuts(initial ? nullptr : &place);
    }

    void presentRoutes(const QJsonArray &edits, const QJsonObject &proposal)
    {
        const auto base = current["intent"].toObject();
        const auto before = base["route"].toArray(), after = proposal["route"].toArray();
        for (const auto &item : edits) {
            const auto edit = item.toObject();
            const auto id = edit["id"].toString();
            const auto scope = edit["matchScope"].toString();
            const auto prior = before.at(edit["before"].toInt() - 1).toObject();
            const auto next = after.at(edit["after"].toInt() - 1).toObject();
            const auto kind = scope == "added" ? "Route added" : scope == "removed" ? "Route removed" :
                              scope == "changed" ? "Scope changed" : "Scope unchanged";
            const auto row = [this, &id, kind](const QString &field, const QString &a, const QString &b) {
                new QTreeWidgetItem(changes, {"route." + id + '.' + field, kind, a, b});
            };
            if (edit["before"] != edit["after"])
                row("position", displayValue(edit["before"]), displayValue(edit["after"]));
            const auto value = [](const QJsonObject &route, const QString &key) {
                return route.contains(key) ? displayValue(route[key]) : QString("(absent)");
            };
            if (prior.isEmpty() || next.isEmpty()) {
                const auto &route = prior.isEmpty() ? next : prior;
                for (auto it = route.begin(); it != route.end(); ++it)
                    if (it.key() != "id") row(it.key(), value(prior, it.key()), value(next, it.key()));
                continue;
            }
            for (const auto &name : edit["fields"].toArray()) {
                const auto field = name.toString();
                if (field == "environment") {
                    row(field, value(base["workspace"].toObject(), field), value(proposal["workspace"].toObject(), field));
                } else if (field == "layoutDefinition") {
                    // Refer to the shared layout diff instead of duplicating a
                    // potentially large tree for every route using it.
                    row(field, "layout." + prior["layout"].toString(), "Revised · layout." + next["layout"].toString());
                } else {
                    row(field, value(prior, field), value(next, field));
                }
            }
        }
    }

    void present(const QJsonObject &data)
    {
        displayed = data;
        const bool preview = !token.isEmpty();
        path->setText("Profile · " + visibleMessage(data["path"].toString()));
        digest->setText((preview ? "Proposed intent digest · " : "Intent digest · ") + data["fingerprint"].toString());
        const auto message = data["warning"].toString();
        warning->setText("Profile rejected · Showing the last approved revision. Repair the file, then compare with disk.");
        warning->setVisible(!message.isEmpty());
        QStringList report;
        if (!message.isEmpty()) report << visibleMessage(message) << QString();
        report << localReadiness(data["intent"].toObject()["appearance"].toObject(), data["readiness"].toArray());
        readiness->setPlainText(report.join('\n'));
        const auto origins = data["origins"].toObject();
        presentShortcuts(data["keyboard"].toObject(), origins, preview);
        QHash<QString, QString> effects;
        for (const auto &item : data["effects"].toArray()) {
            const auto group = item.toObject();
            const auto note = group["owner"].toString() + " · " + group["when"].toString() + " · " + group["detail"].toString();
            for (const auto &key : group["paths"].toArray()) effects.insert(key.toString(), note);
        }
        const SettingsPlace place(keys);
        keys->clear();
        addKeys(keys, data["intent"].toObject(), origins);
        describeEffects(keys, effects, false);
        filterKeys();
        place.restore(keys);
        tabs->setTabText(0, preview ? "Proposed settings" : message.isEmpty() ? "Current settings" : "Last approved");
        tabs->setTabVisible(1, preview);
        changes->clear();
        if (preview) {
            const auto routes = data["routeChanges"].toArray();
            routeNote->setVisible(!routes.isEmpty());
            const auto originsChanged = data["originChanges"].toArray();
            QSet<QString> changedValues;
            for (const auto &item : data["changes"].toArray()) {
                const auto change = item.toObject();
                if (!originsChanged.isEmpty()) changedValues.insert(change["key"].toString());
                if (change["key"] == "route" && !routes.isEmpty()) continue;
                new QTreeWidgetItem(changes, {change["key"].toString(), "Value", displayValue(change["before"]),
                                               displayValue(change["after"])});
            }
            if (!routes.isEmpty()) presentRoutes(routes, data["intent"].toObject());
            for (const auto &item : originsChanged) {
                const auto change = item.toObject();
                const auto key = change["key"].toString();
                auto *row = new QTreeWidgetItem(changes, {key, "Origin", change["before"].toString(), change["after"].toString()});
                // The corresponding value row can be out of view or filtered.
                row->setData(0, Qt::UserRole, changedValues.contains(key) ? "Value also changes · " : "Origin only · ");
            }
            describeEffects(changes, effects, true);
            // A prior filter must never conceal part of a new review.
            const QSignalBlocker block(changeSearch);
            changeSearch->clear();
            filterChanges();
            tabs->setTabText(1, QString("Changes · %1").arg(changes->topLevelItemCount()));
            if (revealChanges) tabs->setCurrentIndex(1);
        }
        controls();
    }

    void clearIssue()
    {
        if (goToError->isHidden()) return;
        goToError->hide();
        source->setExtraSelections({});
    }

    void showIssue(const QJsonObject &issue, const QByteArray &input)
    {
        const auto offset = issue["byte"].toInteger(-1);
        const auto line = issue["line"].toInteger(), column = issue["column"].toInteger();
        const auto reason = issue["reason"].toString();
        if (offset < 0 || offset > input.size() || line < 1 || column < 1 || reason.isEmpty())
            return fail("Invalid draft diagnostic. Review again.");
        const auto position = editorPosition(input, offset, source->document());
        if (!position)
            return fail("Could not locate the draft error. Review again.");
        fail(QString("Draft · Line %1, column %2: ").arg(line).arg(column) + reason);
        issueRevision = source->revision();
        issuePosition = *position;
        QTextCursor cursor(source->document());
        cursor.setPosition(issuePosition);
        QTextCharFormat mark;
        auto color = source->palette().highlight().color();
        color.setAlpha(55);
        mark.setBackground(color);
        mark.setProperty(QTextFormat::FullWidthSelection, true);
        source->setExtraSelections({{cursor, mark}});
        goToError->setAccessibleDescription(status->text());
        goToError->show();
    }

    void discardPlan()
    {
        approval.cancel();
        clearIssue();
        if (token.isEmpty())
            return;
        displayedRevision = currentRevision;
        token.clear();
        reviewed.clear();
        editors->setCurrentWidget(source);
        previous->clear();
        present(current);
    }

    void setDraft(const QString &text, const QByteArray &bytes)
    {
        const QSignalBlocker blocker(source);
        source->load(text, bytes);
    }

    std::optional<QByteArray> draftBytes()
    {
        const auto bytes = source->bytes();
        if (!bytes)
            status->setText("Draft exceeds 256 KiB.");
        return bytes;
    }

    void review()
    {
        if (!current["warning"].toString().isEmpty())
            return compareDisk("Profile rejected. Draft retained · Repair the file and compare again.");
        if (const auto bytes = draftBytes())
            run({"plan", "--editor", "-"}, *bytes);
    }

    void fail(const QString &message)
    {
        busy = saving = false;
        discardPlan();
        controls();
        if (current.isEmpty()) {
            const auto config = qEnvironmentVariable("XDG_CONFIG_HOME");
            path->setText(!config.isEmpty() && QDir::isRelativePath(config) ? "Invalid XDG_CONFIG_HOME" :
                          "Profile · " + visibleMessage(profileFilePath()));
            readiness->setPlainText(visibleMessage(message));
            status->setText("Cannot read profile · Check the file and retry. Nothing replaced.");
        } else {
            status->setText(visibleMessage(message));
        }
    }

    void compareDisk(const QString &reason)
    {
        // A changed rollback is not a replacement draft. Return to the
        // user's editor before comparing, without losing their pending text.
        discardPlan();
        const auto draft = draftBytes();
        if (!draft)
            return fail("Draft exceeds 256 KiB. Reduce it before comparing changes.");
        comparisonReason = reason;
        run({"compare"}, QJsonDocument(QJsonObject{
            {"original", current["source"]}, {"draft", QString::fromUtf8(*draft)}
        }).toJson(QJsonDocument::Compact));
    }

    void resolveConflict(const QJsonObject &data, quint64 revision)
    {
        const auto base = data["base"].toString();
        const auto draft = draftBytes();
        if (base.isEmpty() || !data["regions"].isArray() || !data["source"].isString()
            || !data["present"].isBool() || data["path"].toString().isEmpty()
            || (base == current["base"] && current["warning"].toString().isEmpty())) {
            fail(comparisonReason);
            return;
        }
        if (!draft || source->revision() != revision)
            return fail("Draft changed · Compare again.");
        fail(data["error"].isNull() ? "Profile changed outside Settings. Compare with disk before applying." :
             "Profile on disk is invalid. Draft retained · Repair the file and compare again.");
        compareProfile(this, current, *draft, data, [this, base, revision](const QByteArray &resolved) {
            if (revision != source->revision())
                return fail("Draft changed · Compare again.");
            run({"show"}, {}, Resolution{base, resolved});
        });
    }

    struct Resolution {
        QString base;
        QByteArray bytes;
    };

    void run(QStringList args, const QByteArray &input = {}, std::optional<Resolution> resolution = {})
    {
        approval.cancel();
        clearIssue();
        const bool comparing = args.first() == "compare";
        const bool resetting = args.first() == "shortcuts";
        const bool planning = args.first() == "plan";
        const bool restore = planning && args.last() == "--previous";
        revealChanges = planning;
        saving = args.first() == "apply" || args.first() == "rollback";
        busy = true;
        controls();
        status->setText(resetting ? "Checking the selected shortcut…" : comparing ? "Comparing draft with disk…" : planning ? "Preparing review…" :
                        saving ? "Applying reviewed profile…" : "Reading profile…");
        // Escape can close the dialog during a read. A child QProcess
        // destructor can emit finished after the editor has been deleted.
        auto *proc = new QProcess(QCoreApplication::instance());
        if (!saving)
            connect(this, &QObject::destroyed, proc, &QProcess::kill);
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                proc->deleteLater();
        });
        proc->setWorkingDirectory(QDir::homePath());
        connect(proc, &QProcess::started, proc, [proc, input] {
            if (!input.isEmpty())
                proc->write(input);
            proc->closeWriteChannel();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, proc](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                fail("Could not start the adjacent gentrix client: " + proc->errorString());
        });
        connect(proc, &QProcess::finished, this, [this, proc, comparing, planning, restore, resetting, input,
                                                   resolution, revision = source->revision()]
                (int code, QProcess::ExitStatus result) {
            if (code || result != QProcess::NormalExit) {
                const auto error = QString::fromUtf8(proc->readAllStandardError()).trimmed();
                if (planning && !restore && result == QProcess::NormalExit) {
                    if (source->revision() != revision)
                        return fail("Draft changed · Review again before applying.");
                    const auto reply = QJsonDocument::fromJson(proc->readAllStandardOutput()).object();
                    if (reply["base"] == current["base"] && reply["draftError"].isObject())
                        return showIssue(reply["draftError"].toObject(), input);
                }
                if ((planning || saving) && result == QProcess::NormalExit && !error.isEmpty()
                    && !error.contains("profile replaced; recovery sync failed"))
                    return compareDisk(error);
                fail(error.isEmpty() ? "No confirmed result. Reopen Settings to check the profile." : error);
                return;
            }
            const auto data = QJsonDocument::fromJson(proc->readAllStandardOutput()).object();
            if (comparing)
                return resolveConflict(data, revision);
            const auto text = data["source"].toString();
            const auto bytes = text.toUtf8();
            if (resetting) {
                if (!isVisible()) return;
                if (source->revision() != revision) return fail("Draft changed · Review again before resetting a key.");
                if (bytes.isEmpty() || bytes.size() > maxBytes || !data["keyboard"].toObject()["rules"].isArray())
                    return fail("Incomplete shortcut proposal. Draft unchanged.");
                discardPlan();
                setDraft(text, bytes);
                return review();
            }
            if (!data["source"].isString() || bytes.size() > maxBytes || !data["intent"].isObject() ||
                !data["origins"].isObject() || !data["readiness"].isArray() || data["path"].toString().isEmpty() ||
                !data["keyboard"].toObject()["rules"].isArray() ||
                data["base"].toString().isEmpty() || data["fingerprint"].toString().isEmpty() ||
                (planning && (data["plan"].toString().isEmpty() ||
                !data["changes"].isArray() || !data["originChanges"].isArray() || !data["routeChanges"].isArray() ||
                (!restore && input != bytes)))) {
                fail("Incomplete profile response. Reopen Settings to check the profile.");
                return;
            }
            if (resolution) {
                if (source->revision() != revision || data["base"] != resolution->base
                    || !data["warning"].toString().isEmpty())
                    return fail("Profile or draft changed again. Draft retained · Review again.");
                current = data;
                setDraft(QString::fromUtf8(resolution->bytes), resolution->bytes);
                present(current);
                return review();
            }
            if (planning && data["base"] != current["base"])
                return compareDisk("Profile changed during review. Draft retained · Review again.");
            if (planning && source->revision() != revision) {
                fail("Draft changed · Review again before applying.");
                return;
            }
            busy = false;
            if (planning) {
                token = data["plan"].toString();
                reviewed = input;
                if (restore) {
                    previous->setPlainText(text);
                    editors->setCurrentWidget(previous);
                }
                status->setText(data["sourceUnchanged"].toBool() ? "File unchanged · Approve this exact source for recovery without replacing the file or its rollback copy." :
                    !data["changes"].toArray().isEmpty() ? "Review the changes and local readiness. Nothing applied yet." :
                    !data["originChanges"].toArray().isEmpty() ? "Origins changed · Same effective values. Applying replaces the whole file." :
                    "No effective changes · Applying still replaces the whole file.");
            } else {
                status->setText(saving && displayed["sourceUnchanged"].toBool() ? "Approved for recovery · Profile file unchanged." :
                                saving ? "Profile applied · Running terminals unchanged." : data["warning"].toString().isEmpty()
                                ? "Current profile · No changes staged." : "See Local readiness for the file error.");
                if (saving && applied)
                    applied(data);
                saving = false;
                current = data;
                token.clear();
                reviewed.clear();
                editors->setCurrentWidget(source);
                previous->clear();
                setDraft(text, bytes);
            }
            if (!planning) currentRevision = source->revision();
            if (!restore) displayedRevision = source->revision();
            present(data);
            if (!target.isEmpty())
                selectTarget();
        });
        args.prepend("config");
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", args);
    }

    ButtonActivation approval{this};
    std::function<void(const QJsonObject &)> applied;
    QString target;
    bool targetShortcut;
    QLabel *path = label("profilePath"), *digest = label("profileDigest"), *warning = label("profileWarning");
    QLabel *status = label("profileStatus"), *sourceTitle = new QLabel, *count = new QLabel;
    QPushButton *importGroups = button("profileImportSettings", "Import settings…");
    QPushButton *migrate = button("profileMigrate", "Migrate with an agent…");
    QPushButton *exportCopy = button("profileExport", "Export copy…");
    QPushButton *importFile = button("profileImport", "Import whole file…"), *plan = button("profilePlan", "Review changes");
    QPushButton *rollback = button("profileRollback", "Review rollback"), *apply = button("profileApply", "Apply replacement");
    QPushButton *goToError = button("profileGoToError", "Go to error");
    quint64 issueRevision = 0;
    int issuePosition = 0;
    QPushButton *closeButton = button("profileClose", "Close");
    QStackedWidget *editors = new QStackedWidget;
    ProfileDraft *source = new ProfileDraft;
    QPlainTextEdit *previous = new QPlainTextEdit, *readiness = new QPlainTextEdit;
    QTabWidget *tabs = new QTabWidget;
    QLineEdit *search = new LocalField;
    FilteredTree *keys = table("profileKeys", "Effective settings", {"Key", "Value", "Origin"});
    QLineEdit *shortcutSearch = new LocalField;
    ShortcutLookup shortcutLookup;
    QPushButton *editKeys = button("profileEditKeys", "Edit or import…");
    QPushButton *probe = button("profileProbeKey", "Check a key…");
    QPushButton *resetKey = button("profileResetKey", "Reset selected key…");
    QPushButton *goToValue = button("profileGoToValue", "Go to value");
    quint64 currentRevision = 0, displayedRevision = 0;
    QPushButton *editLists = button("editListKeys", "List navigation…");
    QPushButton *workspace = button("editWorkspace", "Workspace…");
    QPushButton *editTabs = button("editTabDisplay", "Tabs…");
    QPushButton *editTimers = button("editRecovery", "Recovery…");
    QPushButton *alerts = button("editAlerts", "Alerts…");
    QPushButton *customize = button("customizeAppearance", "Customize…");
    QLabel *shortcutInfo = label("shortcutInfo");
    FilteredTree *shortcuts = table("profileShortcuts", "Linux desktop shortcuts",
                                   {"Physical sequence", "Action", "Status", "Origin"});
    QLineEdit *changeSearch = new LocalField;
    QLabel *changeCount = label("changeCount");
    QLabel *routeNote = label("routeScopeNote");
    FilteredTree *changes = table("profileChanges", "Reviewed changes", {"Key", "Kind", "Before", "After"});
    QPushButton *backup = button("profileBackup", "Back up file…");
    QPushButton *inspect = button("profileWindow", "This window…");
    QJsonObject current, displayed;
    QByteArray reviewed;
    QString token, comparisonReason;
    bool busy = false, saving = false, revealChanges = false;
};

} // namespace

void openShortcutHelp(QWidget *parent, const QJsonObject &keyboard, bool safeKeys)
{
    using namespace ProfileUi;
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_WindowPropagation);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setObjectName("shortcutHelp");
    dialog->setWindowTitle("Shortcut help");
    dialog->resize(740, 510);
    auto *box = new QVBoxLayout(dialog);
    auto *scope = label("shortcutMode");
    scope->setText(safeKeys ? "Built-in shortcuts active in this window" : "Active shortcuts in this window");
    auto *bar = new QHBoxLayout;
    bar->addWidget(scope, 1);
    auto *probe = button("helpProbe", "Check a key…");
    bar->addWidget(probe);
    box->addLayout(bar);
    auto *query = new LocalField;
    query->setObjectName("helpQuery");
    query->setAccessibleName("Filter active shortcuts");
    query->setPlaceholderText("Search by key, action or effect");
    query->setClearButtonEnabled(true);
    box->addWidget(query);
    auto *rows = table("helpRows", "Active shortcuts", {"Physical sequence", "Action", "Status", "Origin"});
    rows->header()->setSectionResizeMode(1, QHeaderView::Stretch);
    box->addWidget(rows, 1);
    auto *info = label("helpDetail");
    addRowDetails(box, rows, info, "Shortcut scope and warnings", "Select a shortcut for details.");
    auto *footer = new QHBoxLayout;
    footer->addWidget(new QLabel("Down to review · No shortcuts run here · Esc to return"), 1);
    auto *close = button("helpClose", "Close");
    footer->addWidget(close);
    box->addLayout(footer);
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    QObject::connect(probe, &QPushButton::clicked, dialog, [dialog, keyboard, scope] {
        checkShortcuts(dialog, keyboard, scope->text());
    });
    installListKeys(query, rows, {}, ListEntry::FirstIfEmpty);
    populateShortcuts(rows, keyboard, nullptr);
    const auto filter = [query, rows, info, lookup = ShortcutLookup(keyboard)] {
        auto *first = matchingShortcuts(query, rows, lookup);
        rows->setCurrentItem(first);
        if (!first) info->setText("No matching shortcuts");
    };
    QObject::connect(query, &QLineEdit::textChanged, dialog, filter);
    filter();
    query->setFocus();
    dialog->open();
}

std::unique_ptr<QWidget> makeSettings()
{
    return std::unique_ptr<QWidget>(new Profile(nullptr, {}, {}, {}, {}, {}, nullptr));
}

void openProfile(QWidget *parent, const QJsonObject &instance, std::function<void(const QJsonObject &)> applied,
                 const QString &setting, const QString &action, ProfileWindow window, GuideBar &guide)
{
    (new Profile(parent, instance, std::move(applied), setting, action, std::move(window), &guide))->open();
}
