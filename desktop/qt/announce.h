#pragma once

#include <QAccessible>
#include <QLabel>

// The Linux bridge does not forward generic Alert events as announcements.
// Keep the result readable on the label even without an announcement listener.
inline void announce(QLabel *source, const QString &message)
{
    if (!source->isVisible()) return;
#if QT_VERSION >= QT_VERSION_CHECK(6, 8, 0)
    QAccessibleAnnouncementEvent event(source, message);
#else
    Q_UNUSED(message);
    QAccessibleEvent event(source, QAccessible::Alert);
#endif
    QAccessible::updateAccessibility(&event);
}
