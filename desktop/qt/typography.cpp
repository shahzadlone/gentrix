#include "typography.h"
#include "colors.h"

#include <QComboBox>
#include <QDialog>
#include <QFile>
#include <QFontDatabase>
#include <QFontInfo>
#include <QFontMetricsF>
#include <QJsonObject>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRawFont>
#include <QRegularExpression>
#include <QSpinBox>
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
    return {font, warnings.join(' ')};
}

void previewType(QWidget *parent, const QJsonObject &appearance, const QPalette &palette,
                 std::function<void(const QString &, int)> choose)
{
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle("Terminal type · Preview only");
    dialog->setObjectName("typePreview");
    dialog->resize(680, 444);
    auto *box = new QVBoxLayout(dialog);
    box->addWidget(note("Try typing or composing text here. This sample has no terminal connection. Only the font and size "
                        "can return to Appearance. They affect terminal views, not the shared PTY grid."));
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
    auto *reset = new QPushButton("Use built-in");
    reset->setAutoDefault(false);
    reset->setObjectName("typeReset");
    bar->addWidget(reset);
    box->addLayout(bar);
    auto *metrics = note(), *warning = note();
    metrics->setObjectName("typeMetrics");
    warning->setObjectName("typeWarning");
    box->addWidget(metrics);
    box->addWidget(warning);
    auto *sample = new QPlainTextEdit;
    sample->setObjectName("typeSample");
    sample->setAccessibleName("Isolated input method and glyph sample");
    sample->setLineWrapMode(QPlainTextEdit::NoWrap);
    sample->setTabChangesFocus(true);
    sample->setPlainText("Local   0123456789  |  il1 O0 Wm  |  != ->\nCafé · Cafe\u0301 · 山道 · انتظار\nWaiting for review\n");
    sample->moveCursor(QTextCursor::End);
    box->addWidget(sample, 1);
    box->addWidget(note("8–64 px displayed. Other sizes are adapted locally. A missing glyph may use another face or appear as a box."));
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
        const auto type = terminalType({{"font", family->currentText()}, {"size", size->value()}});
        sample->setFont(type.font);
        const QFontMetricsF fm(type.font, sample->viewport());
        const auto face = QRawFont::fromFont(type.font);
        QStringList fallback;
        for (const auto c : QStringLiteral("é\u0301山道ا"))
            if (!face.supportsCharacter(c))
                fallback << "U+" + QString::number(c.unicode(), 16).rightJustified(4, '0').toUpper();
        metrics->setText(QString("%1 · %2 px · M advance %3 px · Line spacing %4 px\n%5")
            .arg(QFontInfo(type.font).family()).arg(type.font.pixelSize()).arg(fm.horizontalAdvance('M'), 0, 'f', 2)
            .arg(fm.lineSpacing(), 0, 'f', 2).arg(fallback.isEmpty() ? "Primary face covers the sample probes."
                                                                  : "Missing in primary face: " + fallback.join(", ")));
        warning->setText(type.warning);
        warning->setVisible(!type.warning.isEmpty());
    };
    QObject::connect(family, &QComboBox::currentIndexChanged, dialog, update);
    QObject::connect(size, &QSpinBox::valueChanged, dialog, update);
    QObject::connect(reset, &QPushButton::clicked, dialog, [=] { family->setCurrentIndex(0); size->setValue(14); });
    QObject::connect(cancel, &QPushButton::clicked, dialog, &QDialog::reject);
    QObject::connect(use, &QPushButton::clicked, dialog, [=] {
        choose(family->currentText(), size->value());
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
