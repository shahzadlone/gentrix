#pragma once

#include "output_anchor.h"
#include <functional>

class QWidget;
class QJsonObject;

// Only for observations already scoped to the card's exact task and target.
struct SavedTextMark {
    QString id, original;
    quint64 frame = 0, parsed = 0;
};
using SavedTextReport = std::function<void(const QString &, const SavedTextMark &)>;

void reviewOutputSave(QWidget *parent, const QString &task, const QJsonObject &target);
void manageSavedOutput(QWidget *parent);
void checkSavedCopy(QWidget *parent, const QString &task, const QJsonObject &target, const OutputAnchor &anchor,
                    SavedTextReport report);
void inspectSavedOutput(QWidget *parent, const QString &task, const QJsonObject &target, const OutputAnchor &anchor = {},
                        SavedTextReport report = {});
