#pragma once

#include "announce.h"
#include "list_activation.h"
#include <QClipboard>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>

// Copy the exact observation sent to the client, never the proposed edit
// in its reply (which can include fresh operation and destination IDs).
class LayoutPreview final : public QPushButton {
public:
    explicit LayoutPreview(ButtonActivation &activation)
    {
        setObjectName("copyLayoutPreview");
        setAccessibleName("Copy preview request for gentrix observe");
        setAutoDefault(false);
        setToolTip("Copy the read-only JSON for gentrix observe. No apply command or local window settings. A new review can propose different IDs.");
        reset();
        activation.bind(this, [this] {
            QApplication::clipboard()->setText(QString::fromUtf8(request));
            setText("Copied");
            announce(this, "Preview request copied for gentrix observe. No change sent.");
        });
    }

    static QByteArray observation(const QJsonObject &tab, const QString &method, QJsonObject preview)
    {
        return single(tab["root"].toObject()["instance"].toObject(), tab["id"], tab["revision"], method, std::move(preview));
    }

    // A group is one observation of the entire space, not independent
    // reads. An empty destination denotes the Park dialog, never a guess.
    static QByteArray wholeTabs(const QJsonObject &owner, const QString &source, const QString &layout,
                                const QStringList &pairs, const QString &destination = {})
    {
        const bool group = pairs.size() > 2;
        const bool park = destination.isEmpty();
        QJsonObject fields;
        if (!park) fields["destination"] = destination;
        if (!group) {
            fields["kind"] = park ? "park" : "move";
            return single(owner, pairs.at(0), pairs.at(1), park ? "tab.inspect" : "tab.move", std::move(fields));
        }
        QJsonArray tabs;
        for (qsizetype i = 0; i < pairs.size(); i += 2)
            tabs.append(QJsonObject{{"tab", pairs[i]}, {"revision", pairs[i + 1]}});
        fields["kind"] = park ? "parkTabs" : "moveTabs";
        fields["tabs"] = tabs;
        const QJsonObject pin{{"instance", owner}, {"id", source}, {"layoutRevision", layout}};
        return encode({{"space", pin}}, park ? "tab.park_many" : "tab.move_many", fields);
    }

    void reset()
    {
        setEnabled(false);
        setText("Copy request");
        request.clear();
    }

    void verified(const QByteArray &bytes)
    {
        request = bytes;
        setEnabled(true);
    }

private:
    static QByteArray single(const QJsonObject &owner, const QJsonValue &id, const QJsonValue &revision,
                             const QString &method, QJsonObject fields)
    {
        fields["revision"] = revision;
        const QJsonObject pin{{"instance", owner}, {"id", id}};
        return encode({{"tab", pin}}, method, fields);
    }

    static QByteArray encode(const QJsonObject &scope, const QString &method, const QJsonObject &fields)
    {
        const QJsonObject read{{"version", 1}, {"capability", method}, {"scope", scope}, {"preview", fields}};
        return QJsonDocument(read).toJson(QJsonDocument::Compact);
    }

    QByteArray request;
};
