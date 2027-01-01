#include "colors.h"
#include <QPainter>
#include <QWidget>
#include <algorithm>
#include <cmath>
#include <iterator>

QString deskWindowStyle()
{
    return QStringLiteral(R"(
        QDialog, QMenu, QToolTip { background: palette(window); color: palette(window-text); }
        QMenu::item:selected { background: palette(highlight); color: palette(highlighted-text); }
        QLabel#brand { font-size: 21px; font-weight: 500; padding-right: 14px; }
        QWidget#drop { background: palette(link); }
        QLabel#hint, QLabel#keyboardHelp { color: palette(light); }
        QLabel#status { font-weight: 600; }
        QPushButton { background: palette(button); color: palette(button-text); border: 1px solid palette(mid);
                      border-radius: 8px; padding: 0 14px; min-height: 38px; }
        QPushButton:disabled { color: palette(shadow); }
        QPushButton:hover, QPushButton:pressed { background: palette(midlight); }
        QPushButton:checked { background: palette(alternate-base); border-color: palette(bright-text); color: palette(link); }
        QPushButton:focus { border-color: palette(link); }
        QPlainTextEdit { background: palette(base); color: palette(text); border: 1px solid palette(mid); padding: 10px;
                         selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
        QPlainTextEdit:focus { border-color: palette(bright-text); }
    )");
}

void refreshDeskStyle(QWidget *widget, const QPalette &palette)
{
    auto sheet = widget->property("deskStyle").toString();
    if (sheet.isEmpty())
        return;
    if (sheet.contains("rows(")) {
        // Dialogs inherit their owning desk's density. Customize has its own
        // example, independent of the applied profile in the same window.
        auto *owner = widget;
        while (owner->parentWidget() && !owner->property("compactRows").isValid())
            owner = owner->parentWidget();
        const bool compact = owner->property("compactRows").toBool();
        sheet.replace("rows(spaces)", compact ? "3px" : "7px");
        sheet.replace("rows(tasks)", QStringLiteral(
            "QTreeWidget::item { padding: %1px 5px; } "
            "QTreeWidget::item:selected { background: palette(highlight); color: palette(highlighted-text); }")
            .arg(compact ? 1 : 5));
    }
    static const struct { const char *token; QPalette::ColorRole role; } roles[] = {
        {"palette(base)", QPalette::Base}, {"palette(window)", QPalette::Window},
        {"palette(window-text)", QPalette::WindowText}, {"palette(text)", QPalette::Text},
        {"palette(button)", QPalette::Button}, {"palette(button-text)", QPalette::ButtonText},
        {"palette(mid)", QPalette::Mid}, {"palette(midlight)", QPalette::Midlight},
        {"palette(alternate-base)", QPalette::AlternateBase}, {"palette(link)", QPalette::Link},
        {"palette(link-visited)", QPalette::LinkVisited}, {"palette(bright-text)", QPalette::BrightText},
        {"palette(light)", QPalette::Light}, {"palette(shadow)", QPalette::Shadow},
        {"palette(highlight)", QPalette::Highlight}, {"palette(highlighted-text)", QPalette::HighlightedText}
    };
    for (const auto &[token, role] : roles)
        if (sheet.contains(QLatin1String(token)))
            sheet.replace(QLatin1String(token), palette.color(role).name());
    Q_ASSERT(!sheet.contains("palette("));
    if (widget->styleSheet() != sheet)
        widget->setStyleSheet(sheet);
}

void deskStyle(QWidget *widget, const QString &sheet)
{
    widget->setProperty("deskStyle", sheet);
    auto *root = widget;
    while (root->parentWidget())
        root = root->parentWidget();
    refreshDeskStyle(widget, root->palette());
}

namespace {
struct Theme {
    const char *name;
    QRgb base, panel, accent, secondary;
    const char *vim;
};

constexpr Theme themes[] = {
#include "desk_swatches.inc"
};

struct Swatches {
    QColor base, panel, accent, secondary;
};

Swatches packaged(const QString &name)
{
    const Theme *choice = &themes[0]; // Source
    for (const auto &theme : themes) {
        if (name == QLatin1String(theme.name)) {
            choice = &theme;
            break;
        }
    }
    return {QColor::fromRgb(choice->base), QColor::fromRgb(choice->panel),
            QColor::fromRgb(choice->accent), QColor::fromRgb(choice->secondary)};
}

Swatches custom(const QJsonObject &appearance)
{
    const auto colors = appearance.value("custom").toObject();
    const auto channel = [&colors](const QString &name, QRgb fallback) {
        const auto hex = colors.value(name).toString();
        if (hex.size() == 7 && hex.startsWith('#')) {
            const QColor color(hex);
            if (color.isValid())
                return color;
        }
        return QColor::fromRgb(fallback);
    };
    const auto &source = themes[0];
    return {channel("base", source.base), channel("panel", source.panel),
            channel("accent", source.accent), channel("secondary", source.secondary)};
}

double luminance(const QColor &color)
{
    const auto linear = [](double value) {
        return value <= .04045 ? value / 12.92 : std::pow((value + .055) / 1.055, 2.4);
    };
    return .2126 * linear(color.red() / 255.) + .7152 * linear(color.green() / 255.)
           + .0722 * linear(color.blue() / 255.);
}

QColor mix(const QColor &from, const QColor &to, int percent)
{
    const auto channel = [percent](int a, int b) { return (a * (100 - percent) + b * percent + 50) / 100; };
    return {channel(from.red(), to.red()), channel(from.green(), to.green()), channel(from.blue(), to.blue())};
}

double contrast(Qt::GlobalColor pole, double surface)
{
    return pole == Qt::black ? (surface + .05) / .05 : 1.05 / (surface + .05);
}

Qt::GlobalColor inkFor(double surface)
{
    return contrast(Qt::black, surface) > contrast(Qt::white, surface) ? Qt::black : Qt::white;
}

// Each channel moves monotonically toward the readable pole. Test the actual
// rounded sRGB result, not a linear-light approximation to the blend.
QColor readable(const QColor &color, Qt::GlobalColor pole, double against, double minimum)
{
    const auto passes = [=](const QColor &candidate) {
        const double value = luminance(candidate) + .05;
        return pole == Qt::black ? (against + .05) / value >= minimum : value / (against + .05) >= minimum;
    };
    if (passes(color))
        return color;
    int low = 0, high = 100;
    while (high - low > 1) {
        const int mid = (low + high) / 2;
        if (passes(mix(color, pole, mid)))
            high = mid;
        else
            low = mid;
    }
    return mix(color, pole, high);
}

struct Chrome {
    QColor base, panel, button, hover, selected, accent, secondary;
    Qt::GlobalColor pole;
    double against;
};

Chrome resolve(const Swatches &raw)
{
    const double baseLum = luminance(raw.base), panelLum = luminance(raw.panel);
    const double black = contrast(Qt::black, std::min(baseLum, panelLum));
    const double white = contrast(Qt::white, std::max(baseLum, panelLum));
    // Prefer a common ink without modifying either surface. If none works,
    // preserve the panel and move only the base, allowing room for tinted ink.
    const bool common = std::max(black, white) >= 4.5;
    const auto pole = common ? (black > white ? Qt::black : Qt::white) : inkFor(panelLum);
    const bool light = pole == Qt::black;
    const auto paper = light ? Qt::white : Qt::black;
    const auto base = common ? raw.base : readable(raw.base, paper, light ? 0. : 1., 7.);
    const auto shade = [&](QColor tint, int amount) {
        const auto fill = mix(raw.panel, tint, amount);
        return contrast(pole, luminance(fill)) >= 4.5 ? fill : mix(raw.panel, paper, amount);
    };
    const auto button = shade(pole, 4), hover = shade(pole, 9);
    const auto selected = shade(mix(raw.accent, pole, 20), 12);
    const auto range = std::minmax({common ? baseLum : luminance(base), panelLum, luminance(button),
                                    luminance(hover), luminance(selected)});
    const double against = light ? range.first : range.second;
    auto accent = readable(raw.accent, pole, against, 3.);
    const auto secondary = readable(raw.secondary, pole, against, 4.5);
    // Even coincident Custom swatches need a distinct focus edge and link.
    if (std::max({std::abs(accent.red() - secondary.red()), std::abs(accent.green() - secondary.green()),
                  std::abs(accent.blue() - secondary.blue())}) < 16)
        accent = readable(mix(accent, paper, 30), pole, against, 3.);
    return {base, raw.panel, button, hover, selected, accent, secondary, pole, against};
}
} // namespace

// The terminal reserves ten pixels of padding under every finish. Paint
// inside that gutter, never on cells, and never resize the PTY for decoration.
void paintPanelEdge(QPainter &painter, QRect area, const QPalette &colors, const QString &finish, bool focused)
{
    painter.save();
    painter.setBrush(Qt::NoBrush);
    painter.setRenderHint(QPainter::Antialiasing, false);
    const auto base = colors.color(QPalette::Base);
    const auto accent = colors.color(QPalette::BrightText);
    auto edge = finish == "Flush" ? base : colors.color(QPalette::Mid);
    area.adjust(0, 0, -1, -1);
    if (finish == "Glass") {
        edge = mix(edge, accent, 40);
        for (int i = 1; i <= 7; ++i) {
            painter.setPen(mix(base, accent, (8 - i) * (8 - i) / 2));
            painter.drawRect(area.adjusted(i, i, -i, -i));
        }
    }
    painter.setPen(focused ? accent : edge);
    painter.drawRect(area);
    painter.restore();
}

QStringList deskThemes()
{
    QStringList result;
    result.reserve(std::size(themes));
    for (const auto &theme : themes)
        result.append(QLatin1String(theme.name));
    return result;
}

QString deskVimLabel(const QString &theme)
{
    for (const auto &entry : themes)
        if (theme == QLatin1String(entry.name))
            return QString::fromUtf8(entry.vim);
    return {};
}

bool deskLightPanel(const QColor &panel)
{
    return luminance(panel) > .5;
}

double deskContrast(const QColor &a, const QColor &b)
{
    const auto x = luminance(a), y = luminance(b);
    return (std::max(x, y) + .05) / (std::min(x, y) + .05);
}

QJsonObject deskSwatches(const QString &theme)
{
    const auto colors = packaged(theme);
    return {{"base", colors.base.name()}, {"panel", colors.panel.name()},
            {"accent", colors.accent.name()}, {"secondary", colors.secondary.name()}};
}

bool deskContrastAdjusted(const QJsonObject &appearance)
{
    if (appearance.value("theme").toString() != "Custom")
        return false;
    const auto raw = custom(appearance);
    const auto colors = resolve(raw);
    return raw.base != colors.base || raw.accent != colors.accent || raw.secondary != colors.secondary;
}

QPalette deskColors(const QJsonObject &appearance)
{
    const auto theme = appearance.value("theme").toString();
    const auto colors = resolve(theme == "Custom" ? custom(appearance) : packaged(theme));
    const auto ink = [&](QRgb dark, QRgb light, double minimum = 4.5) {
        return readable(QColor::fromRgb(colors.pole == Qt::white ? dark : light),
                        colors.pole, colors.against, minimum);
    };
    const auto text = ink(0xebebeb, 0x191b21);
    const auto muted = ink(0xb5b5b5, 0x545454);
    const auto border = mix(colors.panel, colors.pole, 16);
    const auto selection = readable(mix(colors.panel, colors.accent, 50), colors.pole, colors.against, 3.);
    QPalette palette;
    palette.setColor(QPalette::Window, colors.panel);
    palette.setColor(QPalette::Base, colors.base);
    palette.setColor(QPalette::Button, colors.button);
    palette.setColor(QPalette::Midlight, colors.hover);
    palette.setColor(QPalette::AlternateBase, colors.selected);
    palette.setColor(QPalette::Mid, border);
    palette.setColor(QPalette::Dark, border);
    palette.setColor(QPalette::WindowText, text);
    palette.setColor(QPalette::ButtonText, text);
    palette.setColor(QPalette::Text, text);
    palette.setColor(QPalette::Light, muted);
    palette.setColor(QPalette::PlaceholderText, muted);
    palette.setColor(QPalette::Shadow, ink(0x888888, 0x686868, 3.));
    palette.setColor(QPalette::Link, colors.secondary);
    palette.setColor(QPalette::LinkVisited, ink(0xffd080, 0x89480c));
    palette.setColor(QPalette::BrightText, colors.accent);
    palette.setColor(QPalette::Highlight, selection);
    palette.setColor(QPalette::HighlightedText, inkFor(luminance(selection)));
    palette.setColor(QPalette::ToolTipBase, colors.panel);
    palette.setColor(QPalette::ToolTipText, text);
    return palette;
}
