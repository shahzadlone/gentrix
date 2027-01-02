#pragma once

#include "visible_message.h"
#include <QJsonObject>

// This is the launcher's request, not a claim about the behavior of a
// program, interpreter or startup script once it begins running.
inline QString hostShellMode(const QJsonObject &plan)
{
    const auto shell = plan["shell"].toObject();
    if (shell["environment"] != "Host" || shell["loginRequested"] != false || shell["status"] != "executable" ||
        !plan["program"].toString().startsWith('/')) return {};
    if (shell["source"] == "SHELL") return "From SHELL · No login flag";
    if (shell["source"] == "default" && plan["program"] == "/bin/sh") return "SHELL unset · Gentrix default · No login flag";
    return {};
}

inline QString hostShellIssue(const QJsonObject &plan)
{
    const auto status = plan["shell"].toObject()["status"].toString();
    if (status == "invalid") return "SHELL must be an absolute UTF-8 program path.";
    const QString reason = status == "missing" ? "Host shell missing" : status == "notExecutable" ? "Host shell not executable" :
                           "Host shell could not be verified";
    return reason + ": " + visibleMessage(plan["program"].toString()).replace('\n', "\\n");
}
