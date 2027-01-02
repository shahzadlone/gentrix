#pragma once

#include "search.h"
#include <QIcon>
#include <QJsonObject>
#include <QSocketNotifier>
#include <optional>
#include <functional>

class QWidget;

// One suspend-aware wakeup for the next review, independent of the renderer
// and keeper connections. Missing time evidence never means zero due holds.
class ShelfClock final : public QObject {
public:
    ~ShelfClock() override;
    struct Reading {
        int due;
        quint64 now;
    };
    using Report = std::function<void(std::optional<Reading>)>;
    void watch(QList<quint64> deadlines, Report report);
    void stop();

private:
    void update();
    QList<quint64> deadlines;
    Report report;
    QSocketNotifier *alarm = nullptr;
};

// The Park operation can cover multiple tabs. A reminder names one of them.
inline QString holdAddress(const QString &operation, const QString &tab)
{
    return "hold:" + operation + "/tab:" + tab;
}

// A visit remembers where to read, never a selection or verified evidence.
struct ShelfReading {
    Ticket destination;
    QString query;
    SearchFilter::QueryRange range;
    TreePlace top;
    int scope;
    bool needsQuestions;
};
using RecoverHold = std::function<void(QJsonObject, QString, ShelfReading)>;

enum class ShelfAccess { Observe, StorageBlocked, Edit };
void showShelf(QWidget *parent, const QJsonObject &layout, const QString &space, ShelfAccess access, const Ticket &target,
               const WindowNames &localNames, const LinkedPreview &linked, const PreviewMap &map,
               const std::optional<ShelfReading> &returning, RecoverHold recover, std::function<void(QJsonObject)> end);
