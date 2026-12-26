"""Query this presenter's accessibility subtree only. No speech or interaction claim."""

import subprocess as sp
import json
import sys


def observe(pid):
    if sys.platform == "darwin":
        import ApplicationServices as ax

        if not ax.AXIsProcessTrusted():
            return {"trusted": False}
        app = ax.AXUIElementCreateApplication(pid)

        def get(node, key):
            status, value = ax.AXUIElementCopyAttributeValue(node, key, None)
            return value if not status else None

        focused = get(app, "AXFocusedUIElement")
        nodes = [app]
        seen = fields = 0
        while nodes and seen < 128:
            node = nodes.pop()
            seen += 1
            fields += get(node, "AXRole") in ("AXTextArea", "AXTextField", "AXComboBox")
            nodes.extend(get(node, "AXChildren") or [])
        return dict(
            trusted=True,
            focused=bool(focused),
            role=str(get(focused, "AXRole")) if focused else None,
            seen=seen,
            fields=fields,
        )
    query = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$target=[int]$args[0]
$handle=(Get-Process -Id $target).MainWindowHandle
if(!$handle){'{"window":false}';exit}
$root=[System.Windows.Automation.AutomationElement]::FromHandle($handle)
$focus=[System.Windows.Automation.AutomationElement]::FocusedElement
$own=$null -ne $focus -and $focus.Current.ProcessId -eq $target
$all=$root.FindAll([System.Windows.Automation.TreeScope]::Subtree,[System.Windows.Automation.Condition]::TrueCondition)
$fields=@($all | Where-Object {$_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit})
$role=if($own){$focus.Current.ControlType.ProgrammaticName}else{$null}
@{window=$true; focused=$own; role=$role; seen=$all.Count; fields=$fields.Count} | ConvertTo-Json -Compress
"""
    res = sp.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            query.replace("$args[0]", str(int(pid))),
        ],
        capture_output=True,
        timeout=10,
    )
    if res.returncode:
        return {"error": "UIAutomation"}
    return json.loads(res.stdout)
