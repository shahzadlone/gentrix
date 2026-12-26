mod pipe;
use pipe::{H, W};
use slint::{Image, SharedPixelBuffer};
slint::slint! {
    export component Stage inherits Window {
        title: "Gentrix · Slint";
        width: 1344px; height: 900px; no-frame: true;
        in property <image> surface;
        callback key(string);
        callback down(int,int);
        forward-focus: keys;
        Image { width: 100%; height: 100%; source: root.surface; image-fit: fill; image-rendering: pixelated; accessible-label: "Gentrix workspace"; }
        keys := FocusScope {
            key-pressed(e) => {
                if(e.text == Key.LeftArrow){root.key("left");}
                else if(e.text == Key.RightArrow){root.key("right");}
                else if(e.text == Key.Return){root.key("enter");}
                else if(e.text == Key.Tab){root.key("tab");}
                else if(e.text == Key.F8){root.key("f8");}
                else if(e.text == Key.F9){root.key("f9");}
                else if(e.text == Key.Backspace){root.key("backspace");}
                else{root.key(e.text);}
                return accept;
            }
        }
        TouchArea {
            pointer-event(e) => {
                if (e.kind == PointerEventKind.down && e.button == PointerEventButton.left) {root.down(self.mouse-x / 1px, self.mouse-y / 1px);}
            }
        }
    }
}
fn main() -> Result<(), slint::PlatformError> {
    let stage = Stage::new()?;
    stage
        .window()
        .set_position(slint::LogicalPosition::new(0., 0.));
    stage.on_key(|s| pipe::key(&s));
    stage.on_down(pipe::press);
    let weak = stage.as_weak();
    slint::Timer::single_shot(std::time::Duration::ZERO, move || {
        std::thread::spawn(move || {
            pipe::read(|bytes| {
                let buffer = SharedPixelBuffer::clone_from_slice(&bytes, W, H);
                weak.upgrade_in_event_loop(move |ui| {
                    ui.set_surface(Image::from_rgba8_premultiplied(buffer))
                })
                .is_ok()
            });
            let _ = slint::quit_event_loop();
        });
    });
    stage.run()
}
