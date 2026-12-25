"""Read the private registry directly, including Text and EditableText."""

import dbus
from input.probe import AT, REGISTRY, Atspi


def prop(obj, interface, name):
    return obj.Get(
        AT + interface, name, dbus_interface=dbus.PROPERTIES_IFACE, timeout=1
    )


def invoke(api, method, *args):
    try:
        return bool(getattr(api, method)(*args, timeout=1))
    except dbus.DBusException as exc:
        return exc.get_dbus_name().split(".")[-1]


def scan(bus):
    """Keep live objects in memory only; callers export categories, never bus IDs."""
    nodes = []
    seen = set()
    pending = [REGISTRY]
    missing = 0
    while pending:
        address = pending.pop()
        if address in seen:
            continue
        seen.add(address)
        obj = bus.get_object(*address, introspect=False)
        node = dbus.Interface(obj, AT + "Accessible")
        try:
            pending.extend(tuple(child) for child in node.GetChildren(timeout=1))
            interfaces = node.GetInterfaces(timeout=1)
            flags = node.GetState(timeout=1)[0]
            role = Atspi.Role(int(node.GetRole(timeout=1))).value_nick
            name = str(prop(obj, "Accessible", "Name"))
            value = ""
            if AT + "Text" in interfaces:
                value = str(obj.GetText(0, -1, dbus_interface=AT + "Text", timeout=1))
            nodes.append(
                (
                    name,
                    value,
                    obj,
                    {
                        "role": role,
                        "focused": bool(flags & 1 << int(Atspi.StateType.FOCUSED)),
                        "editable": bool(flags & 1 << int(Atspi.StateType.EDITABLE)),
                        "writer": AT + "EditableText" in interfaces,
                    },
                )
            )
        except dbus.DBusException:
            missing += 1
    return nodes, missing


def inventory(bus, token):
    nodes, missing = scan(bus)
    hits = [info for name, value, _, info in nodes if token in name or token in value]
    return {
        "nodes": len(nodes) - 1,
        "missing": missing,
        "matches": hits,
        "writers": sum(info["writer"] for *_, info in nodes),
    }


class Text:
    def __init__(self, obj, info):
        self.obj = obj
        self.info = info
        self.read = dbus.Interface(obj, AT + "Text")
        self.write = dbus.Interface(obj, AT + "EditableText")

    @classmethod
    def find(cls, bus, title):
        nodes, _ = scan(bus)
        for name, _, obj, info in nodes:
            if name == title and info["focused"]:
                return cls(obj, info)

    def state(self, expected):
        selection = []
        if self.read.GetNSelections(timeout=1):
            selection = list(map(int, self.read.GetSelection(0, timeout=1)))
        return {
            "matches": str(self.read.GetText(0, -1, timeout=1)) == expected,
            "count": int(prop(self.obj, "Text", "CharacterCount")),
            "caret": int(prop(self.obj, "Text", "CaretOffset")),
            "range": selection,
        }

    def password(self, secret, bus):
        text = str(self.read.GetText(0, -1, timeout=1))
        nodes, missing = scan(bus)
        try:
            chars = [
                int(self.read.GetCharacterAtOffset(i, timeout=1))
                for i in range(len(secret))
            ]
        except dbus.DBusException:
            chars = None
        return {
            **self.info,
            "plaintext": any(
                secret in name or secret in value for name, value, *_ in nodes
            ),
            "missing": missing,
            "text_length": len(text),
            "mask_only": all(c in "*●•" for c in text),
            "offsets": "unavailable"
            if chars is None
            else "masked"
            if all(c in (0, 42, 9679, 8226) for c in chars)
            else "unmasked",
        }
