#pragma once

#include <QStringList>
#include <QWidget>
#include <memory>

std::unique_ptr<QWidget> makeDesk(const QStringList &panes, bool readOnly);
