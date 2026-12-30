#pragma once

#include <QString>
#include <functional>

// This window retains operation IDs and action names, not the reviewed payload.
using ReviewLog = std::function<void(const QString &operation, const QString &action)>;
