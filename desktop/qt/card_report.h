#pragma once

#include "list_activation.h"
#include <functional>

// A recheck revokes the displayed observation before dispatch. Returning a
// result never reads the issuer again or publishes it to a different layer.
class CardReport final : public QPushButton {
public:
    CardReport(QDialog *dialog, ButtonActivation &activation, const QString &name, const QString &hint,
               std::function<void(const QString &)> report)
        : QPushButton("Show on card", dialog)
    {
        setObjectName(name);
        setToolTip(hint);
        setAutoDefault(false);
        setEnabled(false);
        activation.bind(this, [this, dialog, report = std::move(report)] {
            const auto result = observation;
            auto *card = qobject_cast<QDialog *>(dialog->parentWidget());
            if (card && acceptLayer(dialog, card)) report(result);
        });
    }

    void setObservation(const QString &text)
    {
        observation = text;
        setEnabled(!text.isEmpty());
    }

private:
    QString observation;
};
