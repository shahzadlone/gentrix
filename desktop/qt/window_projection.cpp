#include "window_projection.h"
#include "colors.h"
#include "profile_import.h"
#include "scene.h"

#include <QCryptographicHash>
#include <QDialog>
#include <QFontDatabase>
#include <QFontInfo>
#include <QGuiApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRawFont>
#include <QTreeWidget>
#include <QVBoxLayout>

QJsonObject resolvedTabs(const QString &style, const QString &wheel, const QJsonObject &display)
{
    return {{"tabs", style}, {"tab_wheel", wheel.isEmpty() ? "standard" : wheel},
            {"agents", display["agents"].toString("nested_sub_agents")},
            {"sort", display["sort"].toString("manual")},
            {"tab_edge", display["tab_edge"].toString("top")},
            {"tab_visibility", display["tab_visibility"].toString("always")},
            {"tab_labels", display["tab_labels"].toString("full")},
            {"tab_fill", display["tab_fill"].toString("natural")},
            {"tab_width", display["tab_width"].toInt(210)},
            {"tab_text", display["tab_text"].toInt(100)},
            {"status_order", display["status_order"].toArray()}};
}

namespace {
QString digest(const QJsonObject &data)
{
    return QString::fromLatin1(QCryptographicHash::hash(QJsonDocument(data).toJson(QJsonDocument::Compact),
                                                       QCryptographicHash::Sha256).toHex());
}

// Only the winning physical rules, not names in the source, provenance,
// reserved-key warnings or displaced commands. Order affects the key guide.
QString keyDigest(const QJsonObject &keyboard)
{
    QJsonArray rules;
    for (const auto &item : keyboard["rules"].toArray()) {
        const auto rule = item.toObject();
        rules.append(QJsonArray{rule["chord"], rule["afterLeader"], rule["action"], rule["available"], rule["contexts"]});
    }
    return digest({{"leader", keyboard["leader"]}, {"timeout", keyboard["timeoutMs"]},
                   {"rules", rules}, {"lists", keyboard["lists"]}});
}

struct Projection {
    QJsonObject dependencies, fields;
    QStringList notes;
};

Projection resolve(const DeskScene &scene, const QJsonObject &look, const QJsonObject &tabs,
                   const QJsonObject &keys, bool live)
{
    Projection view;
    const auto &type = live ? scene.type() : terminalType(look);
    const QFontInfo face(type.font);
    const auto motion = live ? scene.effectiveMotion() : scene.resolveMotion(look["motion"].toString());
    const auto palette = live ? scene.palette() : deskColors(look);
    const auto raw = QRawFont::fromFont(type.font);
    const auto header = raw.fontTable("head");
    view.dependencies = {{"qt", qVersion()}, {"platform", QGuiApplication::platformName()},
                         {"reducedMotion", scene.systemReducedMotion()}, {"memoryPressure", scene.memoryPressure()},
                         {"rendering", DeskScene::renderingName(scene.rendering())},
                         {"family", face.family()}, {"style", face.styleName()},
                         {"fontHeader", QString::fromLatin1(header.toHex())}};
    if (header.isEmpty()) view.notes << "Primary font revision unavailable.";
    if (!type.warning.isEmpty()) view.notes << type.warning;
    if (scene.memoryPressure()) view.notes << "Memory pressure pauses background and motion. The saved preference is unchanged.";
    if (scene.rendering() == DeskScene::Rendering::Battery) view.notes << "Battery pauses motion in this window only.";
    if (scene.systemReducedMotion() && look["motion"].toString("Expressive") != "Still")
        view.notes << "Reduced motion overrides the profile.";
    if (look["theme"] == "Custom" && deskContrastAdjusted(look)) view.notes << "Custom colors adjusted for contrast.";
    auto &fields = view.fields;
    fields = tabs;
    fields["font"] = face.family();
    fields["font_style"] = face.styleName();
    fields["pixels"] = type.font.pixelSize();
    fields["padding"] = type.padding;
    fields["ligatures"] = type.ligatures;
    fields["motion"] = motion;
    fields["hidden_interval_ms"] = scene.hiddenInterval();
    fields["density"] = look["density"].toString("Roomy");
    fields["finish"] = look["finish"].toString("Outline");
    fields["pointer_shadow"] = live ? scene.pointerShadow() : motion == "Expressive" && look["pointer_shadow"].toBool();
    fields["caret_echo"] = live ? scene.caretEcho() : motion == "Expressive" && look["caret_echo"].toBool();
    fields["background"] = scene.memoryPressure() ? QStringLiteral("Off") : look["background"].toString("Matrix");
    if (fields["background"] != "Off") {
        fields["intensity"] = look["intensity"].toInt(100);
        if (motion != "Still") fields["speed"] = look["speed"].toInt(100);
    }
    fields["leader"] = keys["leader"];
    fields["key_table"] = keyDigest(keys);
    fields["base"] = palette.color(QPalette::Base).name();
    fields["panel"] = palette.color(QPalette::Window).name();
    fields["accent"] = palette.color(QPalette::BrightText).name();
    fields["secondary"] = palette.color(QPalette::Link).name();
    fields["text"] = palette.color(QPalette::Text).name();
    fields["selection"] = palette.color(QPalette::Highlight).name();
    return view;
}
} // namespace

void inspectPresentation(QWidget *parent, const DeskScene &scene, const QJsonObject &activeLook,
                         const QJsonObject &activeTabs, const QJsonObject &activeKeys, bool safeKeys,
                         const QJsonObject &report, bool proposed)
{
    using namespace ProfileUi;
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_WindowPropagation);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setObjectName("windowProjection");
    dialog->setWindowTitle("This window · Local presentation");
    dialog->resize(890, 630);
    auto *body = new QVBoxLayout(dialog);
    auto *scope = label("projectionScope");
    body->addWidget(scope);
    const auto current = resolve(scene, activeLook, activeTabs, activeKeys, true);
    const auto intent = report["intent"].toObject(), navigation = intent["navigation"].toObject();
    const auto other = proposed ? QString("Proposed") : !report["warning"].toString().isEmpty()
        ? QString("Last approved") : QString("Profile");
    const bool available = !intent.isEmpty();
    const auto candidate = !available ? Projection{} : resolve(scene, intent["appearance"].toObject(),
        resolvedTabs(navigation["tabs"].toString(), navigation["tab_wheel"].toString(), navigation),
        safeKeys ? activeKeys : report["keyboard"].toObject(), false);
    const bool same = available && candidate.fields == current.fields;
    QString summary = !available ? "Profile unavailable · Showing the live window only." :
        (same ? "Same effective presentation." : "Different effective presentation. Changes are marked below.");
    if (safeKeys) summary += " Built-in shortcuts override both columns in this window.";
    scope->setText(summary + " Snapshot only. Unreviewed edits, live jobs, routes and window geometry are excluded.");
    auto *rows = table("projectionRows", "Local presentation comparison", {"Setting", "In use now", other});
    body->addWidget(rows, 1);
    auto names = current.fields.keys();
    for (const auto &key : candidate.fields.keys())
        if (!current.fields.contains(key)) names << key;
    names.sort();
    for (const auto &name : names) {
        const auto a = current.fields[name], b = candidate.fields[name];
        auto show = [](const QJsonValue &value) {
            return value.isUndefined() ? QString("—") : value.isString() ? value.toString() : displayValue(value);
        };
        auto *row = new QTreeWidgetItem(rows, {name, show(a), show(b)});
        if (name == "key_table") {
            for (int column : {1, 2}) {
                const auto value = row->text(column);
                if (value.size() <= 16) continue;
                row->setToolTip(column, value);
                row->setText(column, value.left(16) + "…");
            }
        }
        if (available && a != b) {
            row->setText(0, name + " · changed");
            row->setForeground(0, dialog->palette().color(QPalette::Link));
        }
    }
    auto *notes = label("projectionNotes");
    QStringList lines;
    if (!current.notes.isEmpty()) lines << "In use now · " + current.notes.join(' ');
    if (!candidate.notes.isEmpty() && candidate.notes != current.notes) lines << other + " · " + candidate.notes.join(' ');
    notes->setText(lines.join('\n'));
    notes->setVisible(!lines.isEmpty());
    body->addWidget(notes);
    auto *explain = label("projectionDependencies");
    explain->setText(QString("Local SHA-256 · Dependencies: Qt %1 / %2, window rendering, reduced motion, memory pressure and primary font identity. "
                             "Not a check of every glyph or installed tool. Keep these device details private.")
                         .arg(qVersion(), QGuiApplication::platformName()));
    body->addWidget(explain);
    auto *hashes = new QPlainTextEdit;
    hashes->setObjectName("projectionDigests");
    hashes->setAccessibleName("Local dependency and presentation digests");
    hashes->setReadOnly(true);
    hashes->setTabChangesFocus(true);
    hashes->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
    hashes->setLineWrapMode(QPlainTextEdit::NoWrap);
    hashes->setFixedHeight(hashes->fontMetrics().lineSpacing() * 5 + 20);
    QStringList values{"Window dependencies  " + digest(current.dependencies), "Window presentation  " + digest(current.fields)};
    if (available)
        values << other + " dependencies  " + digest(candidate.dependencies) << other + " presentation  " + digest(candidate.fields);
    hashes->setPlainText(values.join('\n'));
    body->addWidget(hashes);
    auto *close = button("projectionClose", "Back to Settings");
    body->addWidget(close, 0, Qt::AlignRight);
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    dialog->open();
    rows->setFocus();
}
