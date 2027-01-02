#pragma once

#include "list_activation.h"
#include <QCheckBox>
#include <QStringList>
#include <functional>

// A placement preference for this window only. Never changes the keeper's
// reviewed operation or the meaning of an opened receipt.
enum class TabDelivery { Enter, Background };
using StartTab = std::function<void(QStringList, TabDelivery)>;

class BackgroundTab final : public QCheckBox {
public:
    explicit BackgroundTab(ButtonActivation &approval) : QCheckBox("Open in background · Keep current tab")
    {
        setObjectName("backgroundTab");
        setToolTip("No input requested. The launch reminder stays in Operations.");
        setAccessibleDescription(toolTip());
        connect(this, &QCheckBox::toggled, &approval, &ButtonActivation::cancel);
    }

    TabDelivery delivery() const { return isChecked() ? TabDelivery::Background : TabDelivery::Enter; }
};
