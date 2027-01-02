#pragma once

#include <QString>

class QDialog;
class QWidget;
struct Ticket;

QString rootChangeLabel(const QString &change);
QDialog *openStatusEvidence(QWidget *parent, const Ticket &ticket);
