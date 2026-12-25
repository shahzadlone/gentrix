#[path = "../../../matrix/frame.rs"]
mod frame;

use frame::{Frame, Pane};
use rune::{AppSpec, Color, El, Key, TextStyle, WindowOptions, el, text};
use rune_image::Pixels;
use std::{mem, thread};

const WIDTH: u32 = 1120;
const HEIGHT: u32 = 448;
const RAIL: u32 = 0x0c1512;
const HEADER: u32 = 0x101b17;
const MINT: u32 = 0x41e58c;
const BLUE: u32 = 0x76b7ff;
const TEXT: u32 = 0xe2eee7;
const MUTED: u32 = 0x9cb8ac;
const RULE: u32 = 0x294138;

#[derive(Default)]
struct Desk {
    frame: Option<Frame>,
    images: [Option<Pixels>; 2],
}

impl Desk {
    fn display(&mut self, mut frame: Frame) {
        let split = frame.split;
        for (image, (pane, width)) in self
            .images
            .iter_mut()
            .zip([(&mut frame.left, split), (&mut frame.right, WIDTH - split)])
        {
            if pane.rgba.is_empty() {
                *image = None;
            } else {
                image.get_or_insert_with(Pixels::new).replace(
                    width,
                    HEIGHT,
                    mem::take(&mut pane.rgba),
                );
            }
        }
        self.frame = Some(frame);
    }
}

fn rect(x: f32, y: f32, w: f32, h: f32, color: u32) -> El {
    el().absolute(x, y).size(w, h).fill(Color::srgb(color))
}

fn label(s: &str, size: f32, weight: f32, ink: u32) -> El {
    text(s)
        .single_line()
        .font(TextStyle::new(size, weight).lh(size + 6.0))
        .color(Color::srgb(ink))
}

fn rail(frame: &Frame) -> El {
    let mut side = rect(0.0, 0.0, 224.0, 900.0, RAIL).clip_x().children([
        rect(223.0, 0.0, 1.0, 900.0, RULE),
        label("Gentrix", 22.0, 700.0, TEXT).absolute(20.0, 15.0),
        label("SPACES", 12.0, 600.0, MUTED).absolute(20.0, 81.0),
        label("Laptop", 15.0, 500.0, TEXT).absolute(20.0, 116.0),
        rect(14.0, 146.0, 195.0, 38.0, 0x173527)
            .radius(7.0)
            .child(label("Ridgeline", 15.0, 600.0, MINT).absolute(25.0, 8.0)),
        label("AGENTS", 12.0, 600.0, MUTED).absolute(20.0, 219.0),
        label("Enter   View", 13.0, 500.0, MUTED).absolute(20.0, 869.0),
    ]);
    for (i, agent) in frame.agents.iter().enumerate() {
        let y = 256.0 + i as f32 * 43.0;
        side = side.child(label(agent, 14.0, 500.0, TEXT).absolute(20.0, y));
    }
    side
}

fn pane(data: &Pane, image: &Option<Pixels>, x: f32, width: f32, bg: u32) -> El {
    let area = rect(x, 60.0, width, HEIGHT as f32, bg);
    if let Some(pixels) = image {
        return area.pixels(pixels);
    }
    let mut area = area.clip_x().children([
        rect(0.0, 0.0, width, 3.0, MINT),
        label(&data.title, 17.0, 700.0, MINT).absolute(16.0, 17.0),
    ]);
    for (i, line) in data.lines.iter().enumerate() {
        let (ink, weight) = if matches!(i, 0 | 5) {
            (MINT, 600.0)
        } else {
            (TEXT, 400.0)
        };
        area = area.child(label(line, 15.0, weight, ink).absolute(16.0, 62.0 + i as f32 * 38.0));
    }
    area
}

fn terminal(frame: &Frame) -> El {
    let mut body = rect(224.0, 508.0, WIDTH as f32, 392.0, 0x080e0c)
        .clip_x()
        .children([
        rect(0.0, 0.0, WIDTH as f32, 1.0, RULE),
        label(&frame.terminal, 15.0, 600.0, MINT).absolute(16.0, 12.0),
        rect(0.0, 350.0, WIDTH as f32, 42.0, HEADER).child(
            label(
                "1/2  Session      3/4  Vim / Codex      Enter  View      ← →  Resize      F8  Park",
                14.0,
                500.0,
                MUTED,
            )
            .absolute(16.0, 11.0),
        ),
    ]);
    let font = TextStyle::new(14.0, 400.0).mono().lh(21.0);
    for (i, line) in frame.rows.iter().enumerate() {
        body = body.child(
            text(line)
                .single_line()
                .font(font)
                .color(Color::srgb(TEXT))
                .absolute(16.0, 44.0 + i as f32 * 21.0),
        );
    }
    body
}

fn view(desk: &Desk) -> El {
    let root = el()
        .w_full()
        .h_full()
        .fill(Color::srgb(RAIL))
        .key("desk")
        .focusable(true)
        .hit()
        .on_drag(|_: &mut Desk, drag: &mut rune::Drag, tx| {
            if drag.phase == rune::Phase::Down && tx.button() == rune::PointerButton::Primary {
                frame::send(&format!("click {} {}", drag.x as i32, drag.y as i32));
            }
            tx.live_only();
        });
    let Some(frame) = &desk.frame else {
        return root;
    };
    let left = frame.split as f32;
    let divider = 224.0 + left;
    root.children([
        rail(frame),
        rect(224.0, 0.0, WIDTH as f32, 60.0, HEADER).children([
            el().absolute(16.0, 17.0)
                .size(510.0, 26.0)
                .clip_x()
                .child(label(&frame.title, 18.0, 600.0, TEXT)),
            el().absolute(548.0, 19.0)
                .size(515.0, 22.0)
                .clip_x()
                .child(label(&frame.status, 14.0, 500.0, MUTED)),
        ]),
        pane(&frame.left, &desk.images[0], 224.0, left, 0x101916),
        pane(
            &frame.right,
            &desk.images[1],
            divider,
            WIDTH as f32 - left,
            RAIL,
        ),
        rect(divider, 60.0, 1.0, HEIGHT as f32, RULE),
        terminal(frame),
        rect(
            1304.0,
            16.0,
            24.0,
            24.0,
            if frame.pulse { MINT } else { BLUE },
        ),
    ])
}

fn main() {
    let app = AppSpec {
        on_key: Some(|_, event, tx| {
            let mut ascii = [0];
            let key = match &event.key {
                Key::Tab => "tab",
                Key::Left => "left",
                Key::Right => "right",
                Key::Up => "up",
                Key::Down => "down",
                Key::Enter => "enter",
                Key::Backspace => "backspace",
                Key::Function(8) => "f8",
                Key::Function(9) => "f9",
                Key::Text(s) if !event.is_command_chord() => match s.as_bytes() {
                    [b' '] => "space",
                    [b @ (b'a'..=b'z' | b'A'..=b'Z' | b'1'..=b'4')] => {
                        ascii[0] = b.to_ascii_lowercase();
                        std::str::from_utf8(&ascii).unwrap()
                    }
                    _ => return false,
                },
                _ => return false,
            };
            frame::send(key);
            tx.live_only();
            true
        }),
        ..AppSpec::without_init("Gentrix · Rune", (1344.0, 900.0), |desk: &Desk, _| {
            view(desk)
        })
    }
    .with_state(Desk::default())
    .window_options(
        WindowOptions::default()
            .borderless(true)
            .resizable(false)
            .position((0, 0)),
    );
    let handle = app.handle();
    thread::spawn(move || {
        frame::read(|frame| {
            handle.update(move |desk, tx| {
                tx.settle();
                if desk.frame.is_none() {
                    tx.focus("desk", false);
                }
                desk.display(frame);
            });
            true
        });
        handle.update(|_, tx| tx.quit());
    });
    app.run();
}
