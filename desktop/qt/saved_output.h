#pragma once

#include "output_anchor.h"
#include <functional>

class QWidget;
class QString;
class QJsonObject;

void reviewOutputSave(QWidget *parent, const QString &task, const QJsonObject &target);
void manageSavedOutput(QWidget *parent);
void checkSavedCopy(QWidget *parent, const QString &task, const QJsonObject &target, const OutputAnchor &anchor,
                    std::function<void(const QString &)> report);
void inspectSavedOutput(QWidget *parent, const QString &task, const QJsonObject &target, const OutputAnchor &anchor = {},
                        std::function<void(const QString &)> report = {});
