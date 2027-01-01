#pragma once

class QJsonObject;
class QWidget;
struct Ticket;

void showPower(QWidget *parent, const QJsonObject &instance, const Ticket &candidate, bool readOnly);
