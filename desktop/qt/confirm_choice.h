#pragma once

#include "list_activation.h"
#include "visible_message.h"

#include <QPlainTextEdit>
#include <QVBoxLayout>

// The button owns approval, not finished(): closing can synchronously open
// a different review, and a covered press cannot be completed on return.
inline void confirmChoice(QDialog *parent, const QString &name, const QString &title, const QString &text,
                          const QString &action, std::function<void()> apply)
{
    class Review final : public QDialog {
    public:
        using QDialog::QDialog;
        ButtonActivation approval{this};
    };
    auto *review = new Review(parent);
    review->setAttribute(Qt::WA_DeleteOnClose);
    review->setAttribute(Qt::WA_WindowPropagation);
    review->setWindowTitle(title);
    review->setObjectName(name + "Review");
    review->resize(710, 405);
    auto *box = new QVBoxLayout(review);
    auto *proof = new QPlainTextEdit;
    proof->setObjectName(name + "Proof");
    proof->setAccessibleName(title);
    proof->setReadOnly(true);
    proof->setTabChangesFocus(true);
    proof->setPlainText(visibleMessage(text));
    box->addWidget(proof, 1);
    auto *bar = new QHBoxLayout;
    auto *cancel = new QPushButton("Cancel");
    auto *approve = new QPushButton(action);
    cancel->setDefault(true);
    approve->setAutoDefault(false);
    approve->setObjectName(name + "Confirm");
    bar->addStretch();
    bar->addWidget(cancel);
    bar->addWidget(approve);
    box->addLayout(bar);
    QObject::connect(cancel, &QPushButton::clicked, review, &QDialog::reject);
    review->approval.bind(approve, [review, parent, apply = std::move(apply)] {
        if (acceptLayer(review, parent)) apply();
    });
    review->open();
    cancel->setFocus();
}
