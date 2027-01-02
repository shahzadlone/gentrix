#include "file_opener.h"
#include "file_lookup.h"
#include <QShortcut>
#include "list_activation.h"
#include "project_preview.h"

#include <QCoreApplication>
#include <QPlainTextEdit>
#include <QTableView>
#include <QTreeWidget>

namespace {
// Match only a short, literal suffix of the original basename. An escaped
// display label, a dotfile or a dotted directory cannot supply a type.
QByteArray suffix(const QJsonObject &selection)
{
    auto path = QByteArray::fromBase64(selection["path"].toString().toLatin1());
    const auto dot = path.lastIndexOf('.');
    if (dot <= path.lastIndexOf('/') + 1 || dot + 1 == path.size() || path.size() - dot > 17) return {};
    auto ext = path.sliced(dot + 1).toLower();
    for (const auto c : ext)
        if (!(c >= 'a' && c <= 'z') && !(c >= '0' && c <= '9')) return {};
    return ext;
}

struct Viewer {
    const char *name, *access;
    quint64 limit;
    void (*open)(QWidget *, const PrivateFileView &, int);
};

template<ProjectPreview::Display format>
void preview(QWidget *owner, const PrivateFileView &file, int size)
{
    new ProjectPreview(owner, file.guard, file.project, {}, file.source, file.selection,
                       ProjectPreview::File, {}, file.kept, nullptr, format, size, file.scope);
}

template<char delimiter>
void table(QWidget *owner, const PrivateFileView &file, int size)
{
    openPrivateTable(owner, file, delimiter, std::nullopt, size);
}

constexpr Viewer viewers[] = {
    {"Raw text", "UTF-8 · Up to 64 KiB. Binary and larger files show a summary with explicit read choices.", 0, preview<ProjectPreview::Raw>},
    {"Markdown", "UTF-8 · Up to 64 KiB. Links and HTML inactive; no image requests.", 65536, preview<ProjectPreview::Markdown>},
    {"JSON", "UTF-8 · Up to 64 KiB. Invalid or oversized layouts return to the same raw text.", 65536, preview<ProjectPreview::Json>},
    {"Hex", "Read all bytes, including binary · Up to 64 KiB. Copy gives displayed text.", 65536, preview<ProjectPreview::Hex>},
    {"CSV", "Read up to 8 MiB as comma-separated UTF-8. First row included. No formulas run.", 8 << 20, table<','>},
    {"TSV", "Read up to 8 MiB as tab-separated UTF-8. First row included. No formulas run.", 8 << 20, table<'\t'>},
    {"JPEG", "Read up to 8 MiB as a JPEG, up to 16 MP. Only oriented preview pixels and dimensions reach the desk.", 8 << 20, openPrivatePhoto},
    {"Archive", "Read up to 8 MiB and list ZIP, tar or gzip tar. Member reads are separate. Nothing extracted to disk.", 8 << 20,
     [](QWidget *owner, const PrivateFileView &file, int) { openPrivateArchive(owner, file); }},
};

bool available(int index, quint64 bytes)
{
    return !viewers[index].limit || bytes <= viewers[index].limit;
}

class OpenWith final : public QDialog {
public:
    OpenWith(QWidget *owner, const PrivateFileView &file, quint64 size, const QByteArray &type, int current,
             bool room, std::function<void(int, bool)> commit, bool onceOnly = false) : QDialog(owner)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("fileOpenWith");
        setWindowTitle("Open with · Private file");
        resize(580, 360);
        auto *layout = new QVBoxLayout(this);
        auto *source = new QPlainTextEdit;
        source->setObjectName("openWithSource");
        source->setAccessibleName("Original file, version and built-in reader");
        source->setReadOnly(true);
        source->setTabChangesFocus(true);
        source->setPlainText(file.origin + "\n" + QString::number(size) + " bytes\nLocal reader: " +
                             visibleMessage(QCoreApplication::applicationDirPath() + "/gentrix"));
        layout->addWidget(source, 1);
        auto *choice = new QComboBox;
        choice->setObjectName("fileViewer");
        choice->setAccessibleName("Built-in read-only viewer");
        for (const auto &viewer : viewers) choice->addItem(viewer.name);
        choice->setCurrentIndex(current);
        layout->addWidget(choice);
        auto *effect = new QLabel;
        effect->setObjectName("viewerAccess");
        auto *scope = new QLabel;
        scope->setObjectName("viewerScope");
        if (onceOnly) scope->setText("Open once in a separate view. Files, kept snapshots and defaults do not change.");
        else if (type.isEmpty()) scope->setText("Open once only. No ordinary file extension to remember.");
        else scope->setText(QString("Enter on .%1 files · %2 · This saved project in this window only. Selection previews and kept views do not change.")
                            .arg(QString::fromLatin1(type), viewers[current].name));
        if (!room && !type.isEmpty()) scope->setText(scope->text() + " The 64-type limit is full. Reset another type first.");
        for (auto *label : {effect, scope}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            layout->addWidget(label);
        }
        auto *bar = new QHBoxLayout;
        auto *once = new QPushButton("Open once");
        auto *save = new QPushButton("Set default and open");
        auto *reset = new QPushButton("Reset default");
        auto *cancel = new QPushButton("Cancel");
        once->setObjectName("openViewerOnce");
        save->setObjectName("setViewerDefault");
        reset->setObjectName("resetViewerDefault");
        reset->setEnabled(current != 0);
        if (onceOnly) {
            reset->hide();
            save->hide();
        }
        for (auto *button : {reset, cancel, once, save}) {
            button->setAutoDefault(false);
            bar->addWidget(button);
        }
        layout->addLayout(bar);
        const auto update = [=, this](int selected) {
            activation.cancel();
            const bool fits = available(selected, size);
            effect->setText(QString("Read only · ") + viewers[selected].access +
                (fits ? "" : "\nThis file exceeds that limit. Choose Raw text for a summary or another viewer."));
            once->setEnabled(fits);
            save->setEnabled(room && !type.isEmpty() && selected != current && selected != 0 && fits);
        };
        connect(choice, &QComboBox::currentIndexChanged, this, update);
        update(current);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        const auto accept = [this, commit = std::move(commit)](int selected, bool remember) {
            if (acceptLayer(this)) commit(selected, remember);
        };
        activation.bind(once, [choice, accept] { accept(choice->currentIndex(), false); });
        activation.bind(save, [choice, accept] { accept(choice->currentIndex(), true); });
        activation.bind(reset, [accept] { accept(0, true); });
        open();
        choice->setFocus();
    }

private:
    bool event(QEvent *event) override
    {
        if (event->type() == QEvent::ShortcutOverride && static_cast<QKeyEvent *>(event)->matches(QKeySequence::Cancel)) {
            event->accept();
            return true;
        }
        return QDialog::event(event);
    }

    ButtonActivation activation{this};
};
} // namespace

void FileOpeners::bind(const QString &newRoot)
{
    if (newRoot != root) {
        root = newRoot;
        choices.clear();
    }
}

QString FileOpeners::label(const QJsonObject &selection) const
{
    return viewers[choices.value(suffix(selection))].name;
}

void FileOpeners::open(QTreeWidget *tree, const PrivateFileView &file, quint64 size, bool choose, std::function<void()> changed)
{
    const auto type = suffix(file.selection);
    const int current = choices.value(type);
    const auto launch = [this, tree, file, type, size, changed = std::move(changed)](int index, bool remember) {
        if (remember) {
            if (index) choices.insert(type, index);
            else choices.remove(type);
            changed();
            if (!index) return;
        }
        viewers[index].open(tree, file, index ? int(size) : 0);
    };
    if (!choose && available(current, size)) launch(current, false);
    else {
        auto *dialog = new OpenWith(tree, file, size, type, current, current || choices.size() < 64, launch);
        QObject::connect(tree, &QTreeWidget::itemSelectionChanged, dialog, &QDialog::reject);
        QObject::connect(tree, &QTreeWidget::currentItemChanged, dialog, &QDialog::reject);
    }
}

// Promotion adds controls and can shorten the page. Keep a visible caret
// or row on screen, but don't jump back to one the user scrolled away from.
std::function<void()> KeptFiles::visiblePosition(QDialog *preview)
{
    auto *stack = preview->findChild<QStackedWidget *>(QString(), Qt::FindDirectChildrenOnly);
    QWidget *page = stack ? stack->currentWidget() : preview->findChild<QTableView *>(QString(), Qt::FindDirectChildrenOnly);
    if (!page || !page->isVisible()) return {};
    if (auto *rows = qobject_cast<QAbstractItemView *>(page)) {
        if (rows->viewport()->rect().intersects(rows->visualRect(rows->currentIndex())))
            return [rows] { rows->scrollTo(rows->currentIndex()); };
        return {};
    }
    const auto caret = [](auto *text) -> std::function<void()> {
        if (text && text->viewport()->rect().intersects(text->cursorRect()))
            return [text] { text->ensureCursorVisible(); };
        return {};
    };
    if (auto *rich = qobject_cast<QTextEdit *>(page)) return caret(rich);
    return caret(qobject_cast<QPlainTextEdit *>(page));
}

void KeptFiles::addBrowser(QDialog *preview, const QStringList &guard, const QString &id, const FileBrowseScope &scope)
{
    auto *row = new QHBoxLayout;
    auto *browse = new QPushButton("Browse project…");
    browse->setObjectName("browseKeptProject");
    browse->setAutoDefault(false);
    browse->setToolTip("Find another file in this snapshot’s original project · Ctrl+O");
    row->addWidget(browse);
    auto *note = new QLabel("Open another file without moving the Files selection.");
    note->setWordWrap(true);
    row->addWidget(note, 1);
    static_cast<QVBoxLayout *>(preview->layout())->insertLayout(0, row);
    auto *shortcut = new QShortcut(QKeySequence::Open, preview, [browse] { browse->click(); });
    shortcut->setContext(Qt::WidgetWithChildrenShortcut);
    shortcut->setAutoRepeat(false);
    connect(browse, &QPushButton::clicked, preview, [=, this] {
        if (QApplication::activeModalWidget()) return;
        auto *lookup = new FileLookup(preview, guard, id, scope.root, scope.hidden, FileLookup::Browse);
        connect(lookup, &QDialog::accepted, preview, [=, this] {
            if (QApplication::activeModalWidget() || lookup->chosen.isEmpty() || !preview->isVisible()) return;
            const auto source = visibleMessage(scope.root) + "\nFile: " + lookup->display;
            const auto origin = source + "\nVersion: " + lookup->chosen["version"].toString();
            const PrivateFileView file{source, origin, guard, id, lookup->chosen, this, scope};
            const auto size = lookup->bytes;
            new OpenWith(preview, file, size, {}, 0, false, [preview, file, size](int index, bool) {
                viewers[index].open(preview, file, index ? int(size) : 0);
            }, true);
        });
        lookup->open();
    });
}
