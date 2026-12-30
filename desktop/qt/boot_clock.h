#pragma once

#include <QtGlobal>
#include <ctime>
#include <optional>

// Linux boot time includes suspend. Never present a failed clock read or a
// sample from the future as a fresh observation.
inline std::optional<quint64> bootMillis()
{
    timespec time{};
    if (clock_gettime(CLOCK_BOOTTIME, &time) != 0)
        return {};
    return quint64(time.tv_sec) * 1000 + time.tv_nsec / 1000000;
}

inline std::optional<quint64> bootAgeSeconds(quint64 since)
{
    const auto now = bootMillis();
    if (!now || *now < since)
        return {};
    return (*now - since) / 1000;
}
