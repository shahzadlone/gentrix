#pragma once

#include <QMimeData>
#include <QTextDocumentFragment>
#include <QTextEdit>

class PrivateDocument : public QTextEdit {
public:
    PrivateDocument()
    {
        setReadOnly(true);
        setAcceptDrops(false);
        setTabChangesFocus(true);
        setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        setUndoRedoEnabled(false);
    }

private:
    QMimeData *createMimeDataFromSelection() const override
    {
        auto *data = new QMimeData;
        data->setText(textCursor().selection().toPlainText());
        return data;
    }
};
