#pragma once
#include <QLineEdit>

// One editable name or query. Cuts never become clipboard contents or
// part of a saved filter, and cannot be yanked into another field.
class LocalField final : public QLineEdit {
public:
    void forgetCut() { lastCut.clear(); }

protected:
    bool event(QEvent *event) override;

private:
    void edit(int key);
    QString lastCut;
    bool composing = false;
};
