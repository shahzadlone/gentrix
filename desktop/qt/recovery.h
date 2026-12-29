#pragma once

#include "search.h"

QString savedThrough(const QJsonObject &checkpoint);
void inspectRecovery(QWidget *parent, const QJsonObject &checkpoint, PreviewMap map);
