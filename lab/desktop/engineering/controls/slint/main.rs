use slint::ComponentHandle;

slint::slint! {
    #[edition = "1.19"]
    global Palette {
        out property <color> canvas: rgb(13, 17, 16);
        out property <color> panel: rgb(22, 28, 26);
        out property <color> rule: rgb(48, 61, 55);
        out property <color> ink: rgb(239, 247, 243);
        out property <color> muted: rgb(159, 179, 169);
    }

    component Label inherits Text {
        height: 32px;
        vertical-alignment: center;
        font-size: 16px;
        color: Palette.ink;
        accessible-role: text;
        accessible-label: self.text;
    }

    component Action inherits Rectangle {
        in property <string> caption;
        in property <color> ink: Palette.ink;
        callback activate();
        border-radius: 7px;
        border-width: 1px;
        border-color: touch.has-hover ? root.ink : Palette.rule;
        accessible-role: button;
        accessible-label: root.caption;
        accessible-action-default => { root.activate(); }
        Label {
            x: 0px; y: 0px; width: parent.width; height: parent.height;
            horizontal-alignment: center; text: root.caption; color: root.ink;
            font-size: 15px;
        }
        touch := TouchArea {
            mouse-cursor: pointer;
            clicked => { root.activate(); }
        }
    }

    component ShellLine inherits Label {
        x: 24px;
        font-family: "DejaVu Sans Mono";
        font-size: 17px;
    }

    export component Desk inherits Window {
        title: "Gentrix Lab";
        width: 1000px; height: 640px; no-frame: true;
        background: Palette.canvas;
        private property <bool> iris;
        private property <bool> inbox;
        private property <bool> second;
        private property <bool> wide;
        private property <bool> parked;
        private property <int> motion;
        private property <color> accent: iris ? rgb(188, 146, 255) : rgb(69, 229, 148);
        private property <color> tint: iris ? rgb(49, 39, 66) : rgb(24, 57, 43);
        private property <length> terminal-width: wide ? 530px : 390px;
        forward-focus: keys;
        keys := FocusScope {
            key-pressed(e) => {
                if (e.modifiers.control || e.modifiers.alt || e.modifiers.shift || e.modifiers.meta) {
                    return reject;
                }
                if (e.text == "j") {
                    root.second = !root.second;
                    return accept;
                }
                if (e.text == "k") {
                    root.motion = Math.mod(root.motion + 1, 16);
                    return accept;
                }
                return reject;
            }
        }

        Rectangle {
            x: 0px; y: 0px; width: 219px; height: 640px; background: Palette.panel;
            for w[i] in [23px, 15px, 20px]: Rectangle {
                x: 22px; y: 25px + 9px * i; width: w; height: 5px;
                border-radius: 2px; background: root.accent;
            }
            Label { x: 57px; y: 20px; text: "Gentrix"; font-size: 24px; font-weight: 700; }
            Label { x: 22px; y: 83px; text: "SPACES"; font-size: 12px; color: Palette.muted; }
            Label { x: 22px; y: 123px; text: "Laptop"; }
            Rectangle {
                x: 14px; y: 158px; width: 192px; height: 36px;
                border-radius: 6px; background: root.tint;
            }
            Label { x: 44px; y: 160px; text: "Gentrix"; color: root.accent; }
            Label { x: 22px; y: 201px; text: "Studio"; }
            Label { x: 44px; y: 238px; text: "DefraDB"; color: Palette.muted; }
            Rectangle { x: 20px; y: 284px; width: 180px; height: 1px; background: Palette.rule; }
            Label { x: 22px; y: 304px; text: "AGENTS"; font-size: 12px; color: Palette.muted; }
            Action {
                x: 124px; y: 302px; width: 82px; height: 36px;
                caption: root.inbox ? "Nested" : "Inbox"; ink: root.accent;
                background: root.inbox ? root.tint : Palette.canvas;
                activate => { root.inbox = !root.inbox; }
            }
            Label { x: 22px; y: 354px; text: root.inbox ? "Needs attention" : "Gents"; }
            for agent[i] in ["Codex", "OMP"]: Rectangle {
                private property <bool> selected: (i == 1) == root.second;
                x: 14px; y: 392px + 60px * i; width: 192px; height: 56px;
                background: selected ? root.tint : transparent;
                border-radius: 6px;
                if selected: Rectangle {
                    x: 0px; y: 9px; width: 3px; height: 38px;
                    background: root.accent; border-radius: 1px;
                }
                Label {
                    x: root.inbox ? 11px : 30px; y: 1px; font-size: 15px;
                    color: parent.selected ? root.accent : Palette.ink;
                    text: root.inbox ? (i == 0 ? "Codex needs you" : "OMP is running") : agent;
                }
                Label {
                    x: root.inbox ? 11px : 30px; y: 23px; font-size: 13px; color: Palette.muted;
                    text: root.inbox ? "Parent: Gents" : (i == 0 ? "Needs you" : "Running");
                }
            }
            Rectangle { x: 22px; y: 589px; width: 8px; height: 8px; border-radius: 4px; background: root.accent; }
            Label { x: 42px; y: 577px; text: "Local workspace"; font-size: 14px; color: Palette.muted; }
        }
        Rectangle { x: 219px; y: 0px; width: 1px; height: parent.height; background: Palette.rule; }
        Rectangle { x: 0px; y: 71px; width: parent.width; height: 1px; background: Palette.rule; }
        Rectangle { x: 0px; y: 545px; width: parent.width; height: 1px; background: Palette.rule; }
        Rectangle {
            x: 240px; y: 14px; width: 152px; height: 44px;
            border-radius: 7px; background: root.tint;
            left := Rectangle {
                x: 14px; y: 12px; width: root.wide ? 24px : 18px; height: 20px;
                border-radius: 2px; background: root.accent;
            }
            Rectangle {
                x: 18px + left.width; y: 12px; width: 36px - left.width; height: 20px;
                border-radius: 2px; background: root.accent;
            }
            Label { x: 68px; y: 6px; text: "Design"; font-size: 17px; color: root.accent; }
        }
        Label { x: 418px; y: 20px; text: "Review"; color: Palette.muted; }
        Action {
            x: 830px; y: 16px; width: 142px; height: 40px;
            caption: root.iris ? "Iris" : "Source"; ink: root.accent; background: root.tint;
            activate => { root.iris = !root.iris; }
        }

        if !root.parked: Rectangle {
            x: 220px; y: 72px; width: root.terminal-width; height: 473px;
            Label { x: 24px; y: 12px; text: "Terminal"; font-size: 18px; }
            Label { x: parent.width - 75px; y: 12px; text: "main"; font-size: 14px; color: Palette.muted; }
            Rectangle { x: 0px; y: 56px; width: parent.width; height: 1px; background: Palette.rule; }
            ShellLine { y: 78px; text: "$ cargo test"; }
            ShellLine { y: 114px; text: "32 passed"; color: root.accent; }
            ShellLine { y: 157px; text: "$ _"; }
            Label { x: 24px; y: 424px; text: "gentrix  /  workspace"; font-size: 14px; color: Palette.muted; }
        }
        if !root.parked: Rectangle {
            x: 220px + root.terminal-width; y: 72px; width: 780px - root.terminal-width; height: 473px;
            background: Palette.panel;
            Rectangle { x: 0px; y: 0px; width: 1px; height: parent.height; background: Palette.rule; }
            Label { x: 24px; y: 12px; text: "Gents"; font-size: 18px; }
            Rectangle { x: parent.width - 32px; y: 24px; width: 8px; height: 8px; border-radius: 4px; background: root.accent; }
            Rectangle { x: 0px; y: 56px; width: parent.width; height: 1px; background: Palette.rule; }
            Label { x: 24px; y: 77px; text: "CODEX"; font-size: 12px; color: root.accent; }
            Label { x: 24px; y: 111px; text: "Review the change"; font-size: 19px; }
            Label { x: 24px; y: 147px; text: "All checks passed."; font-size: 15px; color: Palette.muted; }
            Rectangle {
                x: 24px; y: 191px; width: 159px; height: 34px; border-radius: 6px; background: root.tint;
                Label { x: 14px; y: 1px; text: "Awaiting review"; font-size: 15px; color: root.accent; }
            }
            Label { x: 24px; y: 424px; text: "2 sub-agents"; font-size: 14px; color: Palette.muted; }
        }
        if root.parked: Rectangle {
            x: 248px; y: 94px; width: 724px; height: 165px;
            Label { x: 0px; y: 0px; text: "PARKED TABS"; font-size: 13px; color: Palette.muted; }
            Rectangle {
                x: 0px; y: 49px; width: parent.width; height: 116px; background: Palette.panel; border-radius: 9px;
                Label { x: 24px; y: 20px; text: "Design"; font-size: 21px; color: root.accent; }
                Label { x: 24px; y: 61px; text: "Terminal  /  Gents     ·     Layout saved"; }
            }
        }

        Action {
            x: 240px; y: 570px; width: 140px; height: 46px;
            caption: "Resize"; background: Palette.panel;
            activate => { root.wide = !root.wide; }
        }
        Action {
            x: 450px; y: 570px; width: 140px; height: 46px;
            caption: root.parked ? "Recover" : "Park tab"; ink: root.accent; background: root.tint;
            activate => { root.parked = !root.parked; }
        }
        Rectangle {
            x: 615px + 14px * root.motion; y: 582px; width: 10px; height: 20px;
            background: root.accent;
        }
        Rectangle {
            x: 875px; y: 574px; width: 80px; height: 36px;
            background: root.second ? rgb(82, 97, 91) : root.accent;
        }
    }
}

fn main() -> Result<(), slint::PlatformError> {
    let desk = Desk::new()?;
    desk.window().set_position(slint::LogicalPosition::new(0., 0.));
    desk.run()
}
