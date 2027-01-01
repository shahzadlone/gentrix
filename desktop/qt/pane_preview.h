#pragma once

#include "announce.h"
#include "list_activation.h"
#include <QClipboard>
#include <QJsonDocument>
#include <QJsonObject>

// Copy the exact observation sent to the client, never the proposed edit
// in its reply (which can include fresh operation and destination IDs).
class PanePreview final : public QPushButton {
public:
    explicit PanePreview(ButtonActivation &activation)
    {
        setObjectName("copyPanePreview");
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
        const QJsonObject scope{{"id", tab["id"]}, {"instance", tab["root"].toObject()["instance"]}};
        preview["revision"] = tab["revision"];
        const QJsonObject read{{"version", 1}, {"capability", method},
                               {"scope", QJsonObject{{"tab", scope}}}, {"preview", preview}};
        return QJsonDocument(read).toJson(QJsonDocument::Compact);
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
    QByteArray request;
};
