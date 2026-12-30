#pragma once

#include <QJsonObject>

class DeskScene;
class QWidget;

// Keep tab defaults at the point where a sparse desktop projection becomes
// the window's display settings. The proposed view uses the same resolution.
QJsonObject resolvedTabs(const QString &style, const QString &wheel, const QJsonObject &display);

void inspectPresentation(QWidget *parent, const DeskScene &scene, const QJsonObject &activeLook,
                         const QJsonObject &activeTabs, const QJsonObject &activeKeys, bool safeKeys,
                         const QJsonObject &report, bool proposed);
