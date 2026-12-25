use slint::ComponentHandle;
use std::io::{self, Write};

slint::slint! {
    #[edition = "1.19"]
    component Caption inherits Text {
        vertical-alignment: center;
        color: rgb(228, 242, 238);
        font-size: 16px;
        accessible-role: text;
        accessible-label: self.text;
    }

    export component Compose inherits Window {
        title: "Gentrix";
        width: 840px;
        height: 420px;
        no-frame: true;
        background: rgb(7, 13, 16);
        in property <bool> reduce-motion;
        callback committed(string);
        forward-focus: message;

        // Layer translucent rounded edges for a soft shadow on the software renderer.
        for spread in [16px, 10px, 5px]: Rectangle {
            x: 48px - spread; y: 56px - spread;
            width: 744px + 2 * spread; height: 324px + 2 * spread;
            border-radius: 24px + spread;
            background: rgba(0, 0, 0, 0.17);
        }
        Rectangle {
            x: 48px; y: 48px; width: 744px; height: 324px;
            border-radius: 24px;
            border-color: rgb(45, 79, 73);
            border-width: 1px;
            background: @linear-gradient(120deg, rgb(20, 39, 40), rgb(13, 23, 29));

            brand := Caption {
                x: 42px; y: 31px; height: 36px;
                text: "Gentrix"; font-size: 26px; font-weight: 700;
            }
            Caption {
                x: brand.x + brand.preferred-width + 14px; y: 34px; height: 34px;
                text: "/  Slint"; font-size: 19px; color: rgb(146, 177, 175);
            }
            Rectangle {
                x: 606px; y: 33px; width: 96px; height: 32px;
                border-radius: 16px; background: rgb(20, 55, 45);
                border-color: rgb(37, 92, 72); border-width: 1px;
                Rectangle {
                    x: 15px; y: 12px; width: 8px; height: 8px;
                    border-radius: 4px; background: rgb(65, 229, 140);
                }
                Caption {
                    x: 32px; height: parent.height; text: "Ready";
                    color: rgb(147, 242, 191); font-size: 14px; font-weight: 600;
                }
            }
            Rectangle {
                x: 42px; y: 86px; width: 660px; height: 1px;
                background: rgb(38, 60, 62);
            }
            label := Caption {
                x: 42px; y: 105px; height: 26px;
                text: "Message"; font-weight: 600;
            }
            Rectangle {
                x: 42px; y: 142px; width: 660px; height: 58px;
                border-radius: 12px; background: rgb(8, 17, 21);
                border-color: message.has-focus ? rgb(65, 229, 140) : rgb(60, 94, 95);
                border-width: message.has-focus ? 2px : 1px;
                Rectangle {
                    x: 16px; y: 0px; width: parent.width - 32px; height: parent.height;
                    clip: true;
                    message := TextInput {
                        single-line: true;
                        accessible-label: label.text;
                        vertical-alignment: center;
                        color: rgb(229, 245, 240); font-size: 20px;
                        selection-background-color: rgb(65, 229, 140);
                        selection-foreground-color: rgb(7, 13, 16);
                        edited => { root.committed(self.text); }

                        // Keep the caret in the viewport even for long single-line edits.
                        property <length> scroll;
                        property <length> viewport: parent.width - self.text-cursor-width;
                        width: max(self.viewport, self.preferred-width);
                        height: parent.height;
                        x: -clamp(self.scroll, 0px, self.width - self.viewport);
                        cursor-position-changed(pos) => {
                            self.scroll = clamp(-self.x, pos.x - self.viewport, pos.x);
                        }
                    }
                }
            }
            Rectangle {
                x: 42px; y: 262px; width: 660px; height: 4px;
                border-radius: 2px; background: rgb(41, 65, 69);
                Rectangle {
                    x: message.text == "" ? 10px : 630px;
                    animate x { duration: root.reduce-motion ? 0ms : 450ms; easing: ease-out; }
                    y: -8px; width: 20px; height: 20px;
                    for radius in [20px, 16px, 13px]: Rectangle {
                        x: 10px - radius; y: 10px - radius;
                        width: 2 * radius; height: 2 * radius;
                        border-radius: radius; background: rgba(65, 229, 140, 0.12);
                    }
                    Rectangle { border-radius: 10px; background: rgb(65, 229, 140); }
                }
            }
        }
    }
}

fn main() -> Result<(), slint::PlatformError> {
    let card = Compose::new()?;
    card.window()
        .set_position(slint::LogicalPosition::new(0., 0.));
    card.set_reduce_motion(std::env::var_os("GENTRIX_REDUCE").as_deref() == Some("1".as_ref()));
    card.on_committed(|text| {
        let mut out = io::stdout().lock();
        writeln!(out, "EDIT:{text}").unwrap();
        out.flush().unwrap();
    });
    card.run()
}
