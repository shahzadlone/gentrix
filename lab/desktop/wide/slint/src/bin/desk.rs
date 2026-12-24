#[path = "../../../../matrix/frame.rs"]
mod frame;

use slint::{ComponentHandle, Image, Model, ModelRc, SharedPixelBuffer, SharedString, VecModel};

slint::slint! {
    #[edition = "1.19"]
    struct Session {
        caption: string,
        lines: [string],
        pixels: image,
    }

    component Label inherits Text {
        font-size: 14px;
        color: rgb(219, 232, 225);
        vertical-alignment: center;
        overflow: clip;
        accessible-role: text;
        accessible-label: self.text;
    }

    component Section inherits Label {
        x: 18px;
        height: 24px;
        color: rgb(144, 179, 162);
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1px;
    }

    component SessionPane inherits Rectangle {
        in property <Session> session;
        height: 448px;
        clip: true;
        if root.session.pixels.width == 0: Rectangle {
            Rectangle { y: 0px; height: 3px; background: rgb(65, 229, 140); }
            Label {
                x: 16px; y: 12px; width: parent.width - 32px; height: 34px;
                text: root.session.caption;
                color: rgb(113, 241, 174);
                font-size: 17px;
                font-weight: 700;
            }
            for line[i] in root.session.lines: Label {
                x: 16px; y: 58px + i * 37px; width: parent.width - 32px; height: 32px;
                text: line;
                color: i == 0 || i == 5 ? rgb(111, 230, 166) : rgb(219, 232, 225);
                font-size: 15px;
            }
        }
        if root.session.pixels.width > 0: Image {
            x: 0px; y: 0px; width: parent.width; height: parent.height;
            source: root.session.pixels;
            image-fit: fill;
            image-rendering: pixelated;
            accessible-label: root.session.caption;
        }
    }

    export component Desk inherits Window {
        title: "Gentrix";
        width: 1344px;
        height: 900px;
        no-frame: true;
        background: rgb(8, 14, 12);
        in property <bool> pulse;
        in property <int> split: 560;
        in property <string> heading;
        in property <string> status;
        in property <[string]> agents;
        in property <Session> left;
        in property <Session> right;
        in property <string> terminal;
        in property <[string]> rows;
        callback command(string);
        callback character(string);
        callback press(int, int);
        forward-focus: keys;

        keys := FocusScope {
            key-pressed(event) => {
                if (event.text == Key.Tab) { root.command("tab"); }
                else if (event.text == Key.LeftArrow) { root.command("left"); }
                else if (event.text == Key.RightArrow) { root.command("right"); }
                else if (event.text == Key.UpArrow) { root.command("up"); }
                else if (event.text == Key.DownArrow) { root.command("down"); }
                else if (event.text == Key.F8) { root.command("f8"); }
                else if (event.text == Key.F9) { root.command("f9"); }
                else if (event.text == Key.Backspace) { root.command("backspace"); }
                else if (event.text == Key.Return) { root.command("enter"); }
                else if (event.text == " ") { root.command("space"); }
                else { root.character(event.text); }
                return accept;
            }
        }

        Rectangle {
            x: 0px; y: 0px; width: 224px; height: parent.height;
            background: rgb(12, 21, 18);
            clip: true;
            Label {
                x: 18px; y: 0px; height: 60px;
                text: "Gentrix"; font-size: 22px; font-weight: 700;
                color: rgb(113, 241, 174);
            }
            Section { y: 78px; text: "SPACES"; }
            Label { x: 18px; y: 108px; height: 32px; text: "Laptop"; }
            Rectangle {
                x: 12px; y: 146px; width: 200px; height: 36px;
                border-radius: 5px; background: rgb(25, 58, 43);
                Label {
                    x: 24px; y: 0px; height: parent.height;
                    text: "Ridgeline"; font-weight: 600; color: rgb(113, 241, 174);
                    accessible-role: list-item;
                    accessible-item-selectable: true;
                    accessible-item-selected: true;
                }
            }
            Section { y: 212px; text: "AGENTS"; }
            for agent[i] in root.agents: Label {
                x: 18px; y: 242px + i * 38px; width: 196px; height: 36px;
                text: agent;
                accessible-role: list-item;
            }
            Label {
                x: 18px; y: 858px; height: 42px;
                text: "Enter   View"; font-size: 13px; color: rgb(144, 179, 162);
            }
        }

        Rectangle {
            x: 224px; y: 0px; width: 1120px; height: 60px;
            background: rgb(16, 27, 23);
            Label {
                x: 16px; y: 0px; width: 500px; height: parent.height;
                text: root.heading; font-size: 18px; font-weight: 700;
            }
            Label {
                x: 528px; y: 0px; width: 532px; height: parent.height;
                text: root.status; horizontal-alignment: TextHorizontalAlignment.right;
                color: rgb(167, 200, 184);
            }
            Rectangle {
                x: 1080px; y: 16px; width: 24px; height: 24px;
                background: root.pulse ? rgb(65, 229, 140) : rgb(118, 183, 255);
            }
        }

        first := SessionPane {
            x: 224px; y: 60px; width: root.split * 1px;
            background: rgb(16, 25, 22);
            session: root.left;
        }
        second := SessionPane {
            x: first.x + first.width; y: 60px; width: parent.width - self.x;
            background: rgb(12, 21, 18);
            session: root.right;
        }
        Rectangle {
            x: second.x; y: second.y; width: 1px; height: second.height;
            background: rgb(54, 81, 68);
        }

        Rectangle {
            x: 224px; y: 508px; width: 1120px; height: 392px;
            clip: true;
            Label {
                x: 16px; y: 8px; width: parent.width - 32px; height: 28px;
                text: root.terminal; font-weight: 700; color: rgb(113, 241, 174);
            }
            for row[i] in root.rows: Label {
                x: 16px; y: 42px + i * 21px; width: parent.width - 32px; height: 21px;
                text: row; font-family: "DejaVu Sans Mono";
            }
            Rectangle { y: 349px; height: 1px; background: rgb(37, 58, 48); }
            Label {
                x: 16px; y: 350px; width: parent.width - 32px; height: 42px;
                text: "1/2  Session      3/4  Vim / Codex      Enter  View      ← →  Resize      F8  Park";
                color: rgb(158, 198, 178); font-size: 13px;
            }
        }

        TouchArea {
            pointer-event(event) => {
                if (event.kind == PointerEventKind.down && event.button == PointerEventButton.left) {
                    root.press(self.mouse-x / 1px, self.mouse-y / 1px);
                }
            }
        }
    }
}

// Keep the same row objects (and accessibility nodes) when only one line changes.
fn rows<const N: usize>(model: ModelRc<SharedString>, lines: [String; N]) -> ModelRc<SharedString> {
    if model.row_count() == 0 {
        return ModelRc::new(VecModel::from(
            lines
                .into_iter()
                .map(SharedString::from)
                .collect::<Vec<_>>(),
        ));
    }
    for (index, line) in lines.into_iter().enumerate() {
        if model.row_data(index).unwrap().as_str() != line {
            model.set_row_data(index, line.into());
        }
    }
    model
}

fn session(previous: Session, pane: frame::Pane, width: u32) -> Session {
    let caption = pane.title.into();
    if pane.rgba.is_empty() {
        Session {
            caption,
            lines: rows(previous.lines, pane.lines),
            pixels: Image::default(),
        }
    } else {
        // The protocol's opaque RGBA is already premultiplied.
        let pixels = SharedPixelBuffer::clone_from_slice(&pane.rgba, width, 448);
        Session {
            caption,
            lines: ModelRc::default(),
            pixels: Image::from_rgba8_premultiplied(pixels),
        }
    }
}

fn render(desk: Desk, frame: frame::Frame) {
    desk.set_pulse(frame.pulse);
    desk.set_split(frame.split as i32);
    desk.set_heading(frame.title.into());
    desk.set_status(frame.status.into());
    desk.set_agents(rows(desk.get_agents(), frame.agents));
    desk.set_left(session(desk.get_left(), frame.left, frame.split));
    desk.set_right(session(desk.get_right(), frame.right, 1120 - frame.split));
    desk.set_terminal(frame.terminal.into());
    desk.set_rows(rows(desk.get_rows(), frame.rows));
}

fn main() -> Result<(), slint::PlatformError> {
    let desk = Desk::new()?;
    desk.window()
        .set_position(slint::LogicalPosition::new(0., 0.));
    desk.on_command(|key| frame::send(&key));
    desk.on_character(|key| {
        if let [byte @ (b'a'..=b'z' | b'A'..=b'Z' | b'1'..=b'4')] = key.as_bytes() {
            frame::send((byte.to_ascii_lowercase() as char).encode_utf8(&mut [0; 4]));
        }
    });
    desk.on_press(|x, y| frame::send(&format!("click {x} {y}")));
    let weak = desk.as_weak();
    slint::Timer::single_shot(std::time::Duration::ZERO, move || {
        std::thread::spawn(move || {
            frame::read(|frame| {
                weak.upgrade_in_event_loop(move |ui| render(ui, frame))
                    .is_ok()
            });
            let _ = slint::quit_event_loop();
        });
    });
    desk.run()
}
