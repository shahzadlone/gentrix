#[path = "../../protocol.rs"]
mod protocol;

use slint::{ComponentHandle, Image, ModelRc, SharedPixelBuffer, SharedString, VecModel};

slint::slint! {
    #[edition = "1.19"]
    component Stripe inherits Rectangle {
        in property <string> label;
        in property <color> ink: rgb(219, 232, 225);
        background: rgb(12, 20, 17);
        Text {
            x: 22px;
            width: parent.width - self.x;
            height: parent.height;
            vertical-alignment: center;
            color: root.ink;
            text: root.label;
            font-family: "DejaVu Sans Mono";
            font-size: 16px;
        }
    }

    export component Picker inherits Window {
        width: 960px;
        height: 644px;
        no-frame: true;
        background: rgb(12, 20, 17);
        in property <[string]> cells;
        in property <int> selected;
        in property <image> preview;
        callback command(string);
        forward-focus: keys;

        keys := FocusScope {
            key-pressed(event) => {
                if (event.text == Key.DownArrow) { root.command("down"); }
                else if (event.text == Key.UpArrow) { root.command("up"); }
                else if (event.text == Key.PageDown) { root.command("pagedown"); }
                else if (event.text == Key.PageUp) { root.command("pageup"); }
                else if (event.text == Key.Home) { root.command("home"); }
                else if (event.text == Key.End) { root.command("end"); }
                else if (event.text == Key.Return) { root.command("enter"); }
                else if (event.text == "v" || event.text == "V") { root.command("v"); }
                else if (event.text == "a" || event.text == "s" || event.text == "c") {
                    root.command(event.text);
                } else { return reject; }
                return accept;
            }
        }

        if root.cells.length > 0: VerticalLayout {
            Stripe { height: 64px; label: root.cells[1]; ink: rgb(85, 237, 157); }
            Stripe {
                height: 42px;
                label: root.cells[2];
                background: rgb(23, 35, 30);
                ink: rgb(171, 200, 187);
            }
            for i in 12: Stripe {
                property <bool> current: root.selected == i;
                height: 36px;
                label: root.cells[4 + i];
                background: current ? rgb(65, 229, 140) : rgb(12, 20, 17);
                ink: current ? rgb(8, 23, 14) : rgb(219, 232, 225);
                accessible-role: list-item;
                accessible-label: self.label;
                accessible-item-selectable: true;
                accessible-item-selected: current;
            }
            Stripe {
                height: 54px;
                label: root.cells[3];
                background: rgb(26, 32, 27);
                ink: rgb(255, 214, 138);
            }
            Stripe { height: 52px; label: root.cells[16]; ink: rgb(158, 198, 178); }
        }
        Image { x: 618px; y: 122px; width: 320px; height: 400px; source: root.preview; }
    }
}

fn render(picker: Picker, page: protocol::Page) {
    let cells: Vec<_> = page.lines.into_iter().map(SharedString::from).collect();
    picker.set_cells(ModelRc::new(VecModel::from(cells)));
    picker.set_selected(page.selected as i32);
    picker.set_preview(page.image.map_or_else(Image::default, |bytes| {
        Image::from_rgba8(SharedPixelBuffer::clone_from_slice(&bytes, 320, 400))
    }));
}

fn main() -> Result<(), slint::PlatformError> {
    let picker = Picker::new()?;
    picker.on_command(|command| protocol::send(&command));
    let weak = picker.as_weak();
    // Start inside the event loop so an immediate EOF cannot quit before run().
    slint::Timer::single_shot(std::time::Duration::ZERO, move || {
        std::thread::spawn(move || {
            protocol::read(|page| {
                weak.upgrade_in_event_loop(move |ui| render(ui, page)).is_ok()
            });
            let _ = slint::quit_event_loop();
        });
    });
    picker.run()
}
