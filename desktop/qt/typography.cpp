#include "typography.h"
#include "colors.h"

#include <QAbstractTextDocumentLayout>
#include <QComboBox>
#include <QDialog>
#include <QFile>
#include <QFontDatabase>
#include <QFontInfo>
#include <QFontMetricsF>
#include <QGlyphRun>
#include <QInputMethodEvent>
#include <QJsonObject>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRawFont>
#include <QRegularExpression>
#include <QSpinBox>
#include <QTextBlock>
#include <QTextLayout>
#include <QTimer>
#include <QVBoxLayout>

namespace {
const auto bundled = QStringLiteral("bundled-mono-1");
const auto systemMono = QStringLiteral("system-mono");

QString bundledFamily()
{
    static const QString family = [] {
        const int id = QFontDatabase::addApplicationFont(":/fonts/commit-mono.woff2");
        return id < 0 ? QString() : QFontDatabase::applicationFontFamilies(id).value(0);
    }();
    return family;
}

bool usable(const QFont &font)
{
    // Some backends do not set fixedPitch for a variable font. Measure the
    // primary face instead of trusting a name or a fontconfig substitution.
    const QFontMetricsF metrics(font);
    const auto cell = metrics.horizontalAdvance('M');
    return cell > 0 && qFuzzyCompare(cell, metrics.horizontalAdvance('i')) &&
           qFuzzyCompare(cell, metrics.horizontalAdvance(' ')) && qFuzzyCompare(cell, metrics.horizontalAdvance('0'));
}

QLabel *note(const QString &text = {})
{
    auto *label = new QLabel;
    label->setTextFormat(Qt::PlainText);
    label->setText(text);
    label->setWordWrap(true);
    return label;
}

// Inspect the shaped run in its original context. Asking a font about each
// scalar separately misses composition, ligatures and fallback faces.
class GlyphSample final : public QPlainTextEdit {
public:
    GlyphSample(QLabel *label, QLabel *capacity) : result(label), capacity(capacity)
    {
        refresh.setSingleShot(true);
        connect(&refresh, &QTimer::timeout, this, [this] { result->setText(describe()); });
        connect(this, &QPlainTextEdit::cursorPositionChanged, this, &GlyphSample::inspect);
        connect(this, &QPlainTextEdit::textChanged, this, &GlyphSample::inspect);
    }

    void inspect() { refresh.start(0); }

    void measure()
    {
        const auto cells = textCapacity(*this, font());
        capacity->setText(QString("Sample viewport · About %1 columns × %2 rows").arg(cells.width()).arg(cells.height()));
    }

private:
    void resizeEvent(QResizeEvent *event) override
    {
        QPlainTextEdit::resizeEvent(event);
        measure();
    }
    void inputMethodEvent(QInputMethodEvent *event) override
    {
        QPlainTextEdit::inputMethodEvent(event);
        inspect();
    }

    QString describe() const
    {
        auto cursor = textCursor();
        const auto block = cursor.block();
        document()->documentLayout()->blockBoundingRect(block);
        const auto *layout = block.layout();
        if (!layout->preeditAreaText().isEmpty())
            return "Finish composing to check the rendered character.";
        if (block.length() == 1)
            return "Type here or move the caret to check a character.";
        cursor.clearSelection();
        cursor.setVisualNavigation(false);
        const bool first = cursor.atBlockStart();
        cursor.movePosition(first ? QTextCursor::NextCharacter : QTextCursor::PreviousCharacter, QTextCursor::KeepAnchor);
        const int start = cursor.selectionStart(), end = cursor.selectionEnd();
        QStringList codes;
        for (int i = start; i < end; ++i) {
            if (codes.size() == 8) {
                codes << "…";
                break;
            }
            const auto c = document()->characterAt(i);
            const auto scalar = c.isHighSurrogate() && i + 1 < end
                ? QChar::surrogateToUcs4(c, document()->characterAt(++i)) : c.unicode();
            codes << "U+" + QString::number(scalar, 16).rightJustified(4, '0').toUpper();
        }
        const QString prefix = (first ? "Line start · " : "Before caret · ") + codes.join(' ') + " · ";
        const auto runs = layout->glyphRuns(start - block.position(), end - start);
        QStringList faces;
        for (const auto &run : runs) {
            const auto glyphs = run.glyphIndexes();
            if (glyphs.contains(0)) return prefix + "Missing glyph";
            if (glyphs.isEmpty()) continue;
            const auto name = run.rawFont().familyName();
            if (name.isEmpty()) return prefix + "Face unknown";
            if (!faces.contains(name)) faces << name;
        }
        if (faces.isEmpty()) return prefix + "No glyph reported";
        const bool primary = faces.size() == 1 && faces.first() == QRawFont::fromFont(font()).familyName();
        return prefix + (primary ? "Primary: " : "Fallback: ") + faces.join(", ");
    }

    QLabel *const result, *const capacity;
    QTimer refresh;
};
}

// Raw viewport capacity, before any PTY limits. A clipped view can fit
// zero whole cells. Plain text blocks round their line boxes to pixels.
QSize textCapacity(const QPlainTextEdit &view, const QFont &font)
{
    const auto area = view.viewport()->contentsRect().size();
    const auto inset = 2 * view.document()->documentMargin();
    const QFontMetricsF metrics(font, view.viewport());
    const auto width = metrics.horizontalAdvance('M');
    const int height = qCeil(qMax(metrics.lineSpacing(), metrics.height()));
    return {width > 0 ? qMax(0, int((area.width() - inset) / width)) : 0,
            height > 0 ? qMax(0, int((area.height() - inset) / height)) : 0};
}

TerminalType terminalType(const QJsonObject &appearance)
{
    const auto requested = appearance["font"].toString(bundled);
    const int size = appearance["size"].toInt(14), pixels = qBound(8, size, 64);
    const auto name = requested == bundled ? bundledFamily() : requested;
    const auto system = QFontDatabase::systemFont(QFontDatabase::FixedFont);
    auto face = [pixels](QFont font) {
        font.setPixelSize(pixels);
        font.setKerning(false);
        return font;
    };
    auto font = face(requested == systemMono || name.isEmpty() ? system : QFont(name));
    QStringList warnings;
    if ((requested != systemMono && (name.isEmpty() || QFontInfo(font).family() != name)) || !usable(font)) {
        font = face(system);
        warnings << "Requested font unavailable or not fixed width. Using " + QFontInfo(font).family() + ".";
    }
    if (!usable(font))
        warnings << "System fixed font has unequal advances. Check alignment.";
    if (size != pixels)
        warnings << QString("Requested %1 px; displaying %2 px.").arg(size).arg(pixels);
    auto ligatures = appearance["ligatures"].toString(QStringLiteral("font"));
    if (ligatures != "font") {
#if QT_VERSION >= QT_VERSION_CHECK(6, 7, 0)
        const bool on = ligatures == "on";
        // Leave required shaping (including rlig and ccmp) alone. Commit
        // Mono draws comparisons and arrows with two face-specific sets.
        font.setFeature(QFont::Tag("liga"), on);
        font.setFeature(QFont::Tag("clig"), on);
        font.setFeature(QFont::Tag("calt"), on);
        if (!on) font.setFeature(QFont::Tag("dlig"), 0);
        if (requested == bundled && !name.isEmpty() && QFontInfo(font).family() == name) {
            font.setFeature(QFont::Tag("ss01"), on);
            font.setFeature(QFont::Tag("ss02"), on);
        }
#else
        warnings << "Ligature controls require Qt 6.7 or newer. Using the font default.";
        ligatures = QStringLiteral("font");
#endif
    }
    return {font, warnings.join(' '), appearance["padding"].toInt(TerminalType::DefaultPadding), ligatures};
}

void previewType(QWidget *parent, const QJsonObject &appearance, const QPalette &palette,
                 std::function<void(const QString &, int, int, const QString &)> choose)
{
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Terminal type · Preview only");
    dialog->setObjectName("typePreview");
    dialog->resize(680, 444);
    auto *box = new QVBoxLayout(dialog);
    box->addWidget(note("Try typing or composing here without a terminal connection. Font, size and inner padding "
                        "affect local terminal views, not the shared PTY grid."));
    auto *bar = new QHBoxLayout;
    auto *family = new QComboBox;
    family->setObjectName("typeFamily");
    family->setAccessibleName("Terminal font family");
    family->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
    family->addItems({bundled, systemMono});
    const auto original = appearance["font"].toString();
    // Keep even an absent choice selectable. Fallback never rewrites it.
    if (family->findText(original) < 0)
        family->addItem(original);
    static const QRegularExpression portable("\\A[\\p{L}\\p{N}][\\p{L}\\p{N} ._-]*\\z");
    for (const auto &name : QFontDatabase::families()) {
        if (name != original && name != bundled && name != systemMono && name.toUtf8().size() <= 96 &&
            !name.endsWith(' ') && portable.match(name).hasMatch() && QFontDatabase::isFixedPitch(name))
            family->addItem(name);
    }
    family->setCurrentText(original);
    bar->addWidget(family, 1);
    auto *size = new QSpinBox;
    size->setRange(1, 256);
    size->setObjectName("typeSize");
    size->setAccessibleName("Terminal font size in logical pixels");
    size->setSuffix(" px");
    size->setValue(appearance["size"].toInt());
    bar->addWidget(size);
    auto *padding = new QSpinBox;
    padding->setRange(0, 32);
    padding->setObjectName("typePadding");
    padding->setAccessibleName("Inner terminal padding in logical pixels");
    padding->setSuffix(" px");
    padding->setValue(appearance["padding"].toInt(TerminalType::DefaultPadding));
    auto *label = note("Padding");
    label->setBuddy(padding);
    bar->addWidget(label);
    bar->addWidget(padding);
    auto *reset = new QPushButton("Use built-in");
    reset->setAutoDefault(false);
    reset->setObjectName("typeReset");
    bar->addWidget(reset);
    box->addLayout(bar);
    auto *operators = new QHBoxLayout;
    auto *ligatures = new QComboBox;
    ligatures->setObjectName("typeLigatures");
    ligatures->setAccessibleName("Terminal ligatures");
    ligatures->addItem("Font default", "font");
    ligatures->addItem("On", "on");
    ligatures->addItem("Off", "off");
    ligatures->setCurrentIndex(ligatures->findData(appearance["ligatures"].toString("font")));
    auto *shaping = note("Ligatures");
    shaping->setBuddy(ligatures);
    operators->addWidget(shaping);
    operators->addWidget(ligatures);
    auto *explain = note("Compare != and -> below. The font decides which shapes are available.");
    ligatures->setAccessibleDescription(explain->text());
    operators->addWidget(explain, 1);
    box->addLayout(operators);
    auto *metrics = note(), *warning = note();
    metrics->setObjectName("typeMetrics");
    warning->setObjectName("typeWarning");
    box->addWidget(metrics);
    box->addWidget(warning);
    auto *rendered = note();
    rendered->setObjectName("typeRendered");
    auto *capacity = note();
    capacity->setObjectName("typeCapacity");
    box->addWidget(capacity);
    auto *sample = new GlyphSample(rendered, capacity);
    sample->setObjectName("typeSample");
    sample->setAccessibleName("Isolated input method and glyph sample");
    sample->setLineWrapMode(QPlainTextEdit::NoWrap);
    sample->setTabChangesFocus(true);
    sample->setPlainText("!= -> == =>  |  il1 O0 Wm  |  0123456789\nCafé · Cafe\u0301 · 山道 · انتظار\nWaiting for review\n");
    sample->moveCursor(QTextCursor::End);
    box->addWidget(sample, 1);
    box->addWidget(rendered);
    box->addWidget(note("8–64 px displayed. Other sizes are adapted locally. Move the caret to check which font drew a character."));
    auto *buttons = new QHBoxLayout;
    auto *license = new QPushButton("Commit Mono license…");
    license->setAutoDefault(false);
    buttons->addWidget(license);
    buttons->addStretch();
    auto *cancel = new QPushButton("Cancel");
    cancel->setDefault(true);
    buttons->addWidget(cancel);
    auto *use = new QPushButton("Use in preview");
    use->setObjectName("typeChoose");
    use->setAutoDefault(false);
    buttons->addWidget(use);
    box->addLayout(buttons);
    const auto update = [=] {
        const auto type = terminalType({{"font", family->currentText()}, {"size", size->value()},
                                        {"ligatures", ligatures->currentData().toString()}});
        sample->setFont(type.font);
        sample->measure();
        const QFontMetricsF fm(type.font, sample->viewport());
        metrics->setText(QString("%1 · %2 px · M advance %3 px · Line spacing %4 px")
            .arg(QFontInfo(type.font).family()).arg(type.font.pixelSize()).arg(fm.horizontalAdvance('M'), 0, 'f', 2)
            .arg(fm.lineSpacing(), 0, 'f', 2));
        sample->inspect();
        warning->setText(type.warning);
        warning->setVisible(!type.warning.isEmpty());
    };
    QObject::connect(family, &QComboBox::currentIndexChanged, dialog, update);
    QObject::connect(ligatures, &QComboBox::currentIndexChanged, dialog, update);
    QObject::connect(size, &QSpinBox::valueChanged, dialog, update);
    sample->document()->setDocumentMargin(padding->value());
    QObject::connect(padding, &QSpinBox::valueChanged, dialog, [sample](int pixels) {
        sample->document()->setDocumentMargin(pixels);
        sample->measure();
    });
    QObject::connect(reset, &QPushButton::clicked, dialog, [=] {
        family->setCurrentIndex(0);
        size->setValue(14);
        padding->setValue(TerminalType::DefaultPadding);
        ligatures->setCurrentIndex(0);
    });
    QObject::connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
    QObject::connect(use, &QPushButton::clicked, dialog, [=] {
        choose(family->currentText(), size->value(), padding->value(), ligatures->currentData().toString());
        dialog->accept();
    });
    QObject::connect(license, &QPushButton::clicked, dialog, [dialog] {
        auto *view = new QDialog(dialog);
        view->setAttribute(Qt::WA_DeleteOnClose);
        view->setWindowTitle("Commit Mono · SIL Open Font License 1.1");
        auto *text = new QPlainTextEdit;
        text->setReadOnly(true);
        QFile file(":/fonts/commit-mono-LICENSE.txt");
        if (file.open(QIODevice::ReadOnly))
            text->setPlainText(QString::fromUtf8(file.readAll()));
        (new QVBoxLayout(view))->addWidget(text);
        view->resize(650, 500);
        view->open();
    });
    // Desk polish installs the active palette on all descendants. Apply the
    // isolated draft colors only after the editor and its viewport are ready.
    dialog->ensurePolished();
    sample->setPalette(palette);
    deskStyle(sample, "QPlainTextEdit#typeSample { background: palette(base); color: palette(text); "
                      "selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }"
                      "QPlainTextEdit#typeSample:focus { border-color: palette(bright-text); }");
    refreshDeskStyle(sample, palette);
    update();
    dialog->open();
}
