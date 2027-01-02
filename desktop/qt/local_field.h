#pragma once
#include <QLineEdit>

// One editable name or query. Cuts never become clipboard contents or
// part of a saved filter, and cannot be yanked into another field.
class LocalField final : public QLineEdit {
public:
    // clear() is undoable. A different search surface must not recover
    // the previous query through either Undo or a field-local yank.
    void resetQuery()
    {
        lastCut.clear();
        setText({});
    }

protected:
    bool event(QEvent *event) override;

private:
    void edit(int key);
    QString lastCut;
    bool composing = false;
};
