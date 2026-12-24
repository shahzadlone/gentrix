#[path = "../../../next/selection/bitmap.rs"]
mod bitmap;
use rune::{AppSpec, Color, El, Key, TextStyle, WindowOptions, el, text};
use rune_image::Pixels;
use std::{
    io::{self, BufRead, Write},
    thread,
};

const WIDTH: f32 = 960.0;
const HEIGHT: f32 = 644.0;
const BG: u32 = 0x0c1411;
const ROW_HEIGHT: f32 = 36.0;
const LINE: f32 = 22.0;
const HELP: &str =
    "↑↓  Select      PgUp / PgDn  Browse      V  Change view      Enter  Pin selection";

fn stripe(label: &str, y: f32, height: f32, background: u32, ink: u32) -> El {
    el().absolute(0.0, y)
        .size(WIDTH, height)
        .fill(Color::srgb(background))
        .child(
            text(label)
                .font(TextStyle::new(16.0, 400.0).mono().lh(LINE))
                .color(Color::srgb(ink))
                .absolute(22.0, (height - LINE) / 2.0),
        )
}

struct Page {
    line: String,
    preview: Option<Pixels>,
}

fn view(state: &Page) -> El {
    let root = el().w_full().h_full().fill(Color::srgb(BG));
    let Some((index, page)) = state.line.split_once('\t') else {
        return root;
    };
    let selected: usize = index.parse().unwrap();
    let mut fields = page.split('\t');
    let title = fields.next().unwrap();
    let header = fields.next().unwrap();
    let footer = fields.next().unwrap();
    let mut rows = el()
        .key("rows")
        .role("listbox")
        .focusable(true)
        .absolute(0.0, 106.0)
        .size(WIDTH, 12.0 * ROW_HEIGHT);
    for (i, label) in fields.by_ref().take(12).enumerate() {
        let current = i == selected;
        let (bg, ink) = if current {
            (0x41e58c, 0x08170e)
        } else {
            (BG, 0xdbe8e1)
        };
        rows = rows.child(
            stripe(label, i as f32 * ROW_HEIGHT, ROW_HEIGHT, bg, ink)
                .role("option")
                .a11y_selected(current),
        );
    }
    let root = root
        .child(stripe(title, 0.0, 64.0, BG, 0x55ed9d))
        .child(stripe(header, 64.0, 42.0, 0x17231e, 0xabc8bb))
        .child(rows)
        .child(stripe(footer, 538.0, 54.0, 0x1a201b, 0xffd68a))
        .child(stripe(
            fields.next().unwrap_or(HELP),
            592.0,
            52.0,
            BG,
            0x9ec6b2,
        ));
    if let Some(image) = &state.preview {
        root.child(
            el().absolute(618.0, 122.0)
                .size(bitmap::WIDTH as f32, bitmap::HEIGHT as f32)
                .pixels(image),
        )
    } else {
        root
    }
}

fn main() {
    let app = AppSpec {
        on_key: Some(|_, event, tx| {
            let command = match &event.key {
                Key::Home => "home",
                Key::End => "end",
                Key::Down => "down",
                Key::Up => "up",
                Key::PageUp => "pageup",
                Key::PageDown => "pagedown",
                Key::Enter => "enter",
                Key::Text(s) if !event.is_command_chord() => {
                    match s.to_ascii_lowercase().as_str() {
                        "v" => "v",
                        "a" => "a",
                        "s" => "s",
                        "c" => "c",
                        _ => return false,
                    }
                }
                _ => return false,
            };
            let mut out = io::stdout().lock();
            writeln!(out, "{command}")
                .and_then(|_| out.flush())
                .unwrap();
            // The driver owns selection; only the next viewport changes the display.
            tx.live_only();
            true
        }),
        ..AppSpec::without_init("Gentrix · Selection", (WIDTH, HEIGHT), |page: &Page, _| {
            view(page)
        })
    }
    .with_state(Page {
        line: String::new(),
        preview: None,
    })
    .window_options(
        WindowOptions::default()
            .borderless(true)
            .resizable(false)
            .position((0, 0)),
    );
    let handle = app.handle();
    thread::spawn(move || {
        for mut line in io::stdin().lock().lines().map_while(Result::ok) {
            let bitmap = line.split('\t').nth(17).and_then(bitmap::decode);
            if bitmap.is_some() {
                line.truncate(line.rfind('\t').unwrap());
            }
            handle.update(move |page, tx| {
                tx.instant();
                if page.line.is_empty() {
                    // This keyboard-only viewer must restore visible focus before the next key.
                    tx.focus("rows", true);
                }
                page.line = line;
                page.preview = bitmap.map(|data| {
                    let pixels = Pixels::new();
                    pixels.replace(bitmap::WIDTH, bitmap::HEIGHT, data);
                    pixels
                });
            });
        }
        handle.update(|_, tx| tx.quit());
    });
    app.run();
}
