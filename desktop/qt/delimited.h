#pragma once

#include <QByteArray>
#include <QList>
#include <QString>

class Delimited final {
public:
    Delimited() = default;
    static Delimited parse(QByteArray bytes, char delimiter);
    QString error() const { return error_; }
    int rows() const { return rows_; }
    int columns() const { return columns_; }
    QString cell(int row, int column) const;

private:
    QByteArray bytes_;
    QList<int> starts_;
    QString error_;
    int rows_ = 0;
    int columns_ = 0;
};
