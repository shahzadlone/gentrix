#pragma once

#include <QJsonObject>
#include <QPalette>
#include <QRect>
#include <QStringList>

// Packaged themes in gallery order. Swatches are the original profile values,
// before contrast adjustments; Custom is stored separately in appearance.custom.
QStringList deskThemes();
QString deskVimLabel(const QString &theme);
bool deskLightPanel(const QColor &panel);
double deskContrast(const QColor &a, const QColor &b);
QJsonObject deskSwatches(const QString &theme);
QPalette deskColors(const QJsonObject &appearance);
bool deskContrastAdjusted(const QJsonObject &appearance);

class QWidget;
class QPainter;
void paintPanelEdge(QPainter &painter, QRect area, const QPalette &colors, const QString &finish, bool focused);
QString deskWindowStyle();
// Qt resolves palette(...) in stylesheets against the application palette,
// not the widget. Bind those tokens to this desk instead.
void deskStyle(QWidget *widget, const QString &sheet);
void refreshDeskStyle(QWidget *widget, const QPalette &palette);
