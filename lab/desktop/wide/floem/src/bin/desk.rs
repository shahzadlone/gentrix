#[path = "../../../../matrix/frame.rs"]
mod frame;

use std::sync::{Arc, mpsc};

use floem::{
    Application, ViewId,
    context::{PaintCx, UpdateCx},
    event::{Event, EventListener},
    ext_event::register_ext_trigger,
    keyboard::{Key, NamedKey},
    peniko::{Blob, Format, Image},
    prelude::*,
    reactive::{create_effect, create_trigger},
    window::WindowConfig,
};
use floem_renderer::{Img, Renderer};
use frame::{Frame, Pane};

const RAIL: Color = Color::rgb8(0x0c, 0x15, 0x12);
const HEADER: Color = Color::rgb8(0x10, 0x1b, 0x17);
const PANEL: Color = Color::rgb8(0x10, 0x19, 0x16);
const TERMINAL: Color = Color::rgb8(0x08, 0x0e, 0x0c);
const TEXT: Color = Color::rgb8(0xdb, 0xe8, 0xe1);
const MUTED: Color = Color::rgb8(0x98, 0xb9, 0xaa);
const MINT: Color = Color::rgb8(0x71, 0xed, 0xb1);
const ACCENT: Color = Color::rgb8(0x41, 0xe5, 0x8c);
const BLUE: Color = Color::rgb8(0x76, 0xb7, 0xff);

// Floem's img() decodes encoded files. Keep the supplied RGBA allocation instead.
struct Surface {
    id: ViewId,
    image: Option<Image>,
}

impl View for Surface {
    fn id(&self) -> ViewId {
        self.id
    }

    fn update(&mut self, _: &mut UpdateCx, state: Box<dyn std::any::Any>) {
        self.image = *state.downcast::<Option<Image>>().unwrap();
        self.id.request_paint();
    }

    fn paint(&mut self, cx: &mut PaintCx) {
        if let Some(image) = &self.image {
            cx.draw_img(
                Img {
                    img: image.clone(),
                    hash: &image.data.id().to_ne_bytes(),
                },
                self.id.get_content_rect(),
            );
        }
    }
}

fn line(text: &str, height: i32, size: i32, color: Color) -> Label {
    static_label(text).style(move |s| {
        s.width_full()
            .min_width(0)
            .height(height)
            .padding_horiz(16)
            .items_center()
            .font_size(size)
            .color(color)
            .text_ellipsis()
    })
}

fn rows<const N: usize>(
    height: i32,
    size: i32,
    ink: impl Fn(usize) -> Color,
) -> (Stack, [ViewId; N]) {
    let labels: [Label; N] = std::array::from_fn(|i| line("", height, size, ink(i)));
    let ids = labels.each_ref().map(View::id);
    (
        v_stack_from_iter(labels).style(|s| s.width_full().min_width(0)),
        ids,
    )
}

fn set_rows<const N: usize>(ids: [ViewId; N], lines: [String; N]) {
    for (id, line) in ids.into_iter().zip(lines) {
        id.update_state(line);
    }
}

struct PaneViews {
    title: ViewId,
    lines: [ViewId; 10],
    surface: ViewId,
    embedded: RwSignal<bool>,
}

impl PaneViews {
    fn present(&self, pane: Pane, width: u32) {
        let embedded = !pane.rgba.is_empty();
        if embedded != self.embedded.get_untracked() {
            self.embedded.set(embedded);
            if !embedded {
                self.surface.update_state(None::<Image>);
            }
        }
        if embedded {
            let pixels = Blob::new(Arc::new(pane.rgba));
            self.surface
                .update_state(Some(Image::new(pixels, Format::Rgba8, width, 448)));
        } else {
            self.title.update_state(pane.title);
            set_rows(self.lines, pane.lines);
        }
    }
}

fn pane(width: impl Fn() -> i32 + 'static, background: Color) -> (Clip, PaneViews) {
    let title = line("", 55, 17, MINT).style(|s| s.font_bold());
    let (body, lines) = rows(37, 15, |i| if i == 0 || i == 5 { ACCENT } else { TEXT });
    let embedded = create_rw_signal(false);
    let surface = ViewId::new();
    let views = PaneViews {
        title: title.id(),
        lines,
        surface,
        embedded,
    };
    let content = v_stack((
        empty().style(|s| s.width_full().height(3).background(ACCENT)),
        title,
        body,
    ))
    .style(move |s| s.size_full().apply_if(embedded.get(), |s| s.hide()));
    let image = Surface {
        id: surface,
        image: None,
    }
    .style(|s| s.absolute().inset_left(0).inset_top(0).size_full());
    let view = clip(stack((content, image)).style(|s| s.size_full()))
        .style(move |s| s.size(width(), 448).min_width(0).background(background));
    (view, views)
}

fn key_down(event: &Event) {
    let Event::KeyDown(event) = event else { return };
    let mut buf = [0; 4];
    frame::send(match &event.key.logical_key {
        Key::Named(NamedKey::Tab) => "tab",
        Key::Named(NamedKey::ArrowLeft) => "left",
        Key::Named(NamedKey::ArrowRight) => "right",
        Key::Named(NamedKey::ArrowUp) => "up",
        Key::Named(NamedKey::ArrowDown) => "down",
        Key::Named(NamedKey::F8) => "f8",
        Key::Named(NamedKey::F9) => "f9",
        Key::Named(NamedKey::Backspace) => "backspace",
        Key::Named(NamedKey::Enter) => "enter",
        Key::Named(NamedKey::Space) => "space",
        Key::Character(key) => match key.as_bytes() {
            [b' '] => "space",
            [b'1'..=b'4'] => key.as_str(),
            [ch] if ch.is_ascii_alphabetic() => {
                char::from(ch.to_ascii_lowercase()).encode_utf8(&mut buf)
            }
            _ => return,
        },
        _ => return,
    });
}

fn workspace() -> impl IntoView {
    let (agent_rows, agents) = rows(38, 13, |_| TEXT);
    let rail = v_stack((
        line("Gentrix", 72, 22, MINT).style(|s| s.font_bold()),
        line("SPACES", 40, 12, MUTED).style(|s| s.font_bold()),
        line("Laptop", 36, 15, TEXT),
        line("Ridgeline", 40, 15, MINT).style(|s| {
            s.padding_left(32)
                .font_bold()
                .background(Color::rgb8(0x15, 0x32, 0x26))
        }),
        line("AGENTS", 60, 12, MUTED).style(|s| s.font_bold()),
        agent_rows,
        line("Enter   View", 54, 13, MUTED).style(|s| s.absolute().inset_bottom(0)),
    ))
    .style(|s| s.size(224, 900).background(RAIL));

    let pulse = create_rw_signal(false);
    let heading = line("", 60, 18, TEXT).style(|s| s.width(520).font_bold());
    let status = line("", 60, 14, MINT).style(|s| s.width(540));
    let (title_id, status_id) = (heading.id(), status.id());
    let header = h_stack((
        heading,
        status,
        empty().style(move |s| {
            s.absolute()
                .inset_left(1080)
                .inset_top(16)
                .size(24, 24)
                .background(if pulse.get() { ACCENT } else { BLUE })
        }),
    ))
    .style(|s| s.size(1120, 60).background(HEADER));

    let split = create_rw_signal(560);
    let (left, left_views) = pane(move || split.get(), PANEL);
    let (right, right_views) = pane(move || 1120 - split.get(), RAIL);
    let panes = h_stack((
        left,
        right,
        empty().style(move |s| {
            s.absolute()
                .inset_left(split.get())
                .inset_top(0)
                .size(1, 448)
                .background(Color::rgb8(0x36, 0x58, 0x49))
        }),
    ))
    .style(|s| s.size(1120, 448));

    let terminal_title = line("", 44, 15, MINT).style(|s| s.font_bold());
    let terminal_id = terminal_title.id();
    let (output, terminal_rows) = rows(21, 14, |_| TEXT);
    let terminal = v_stack((
        terminal_title,
        output.style(|s| s.font_family("DejaVu Sans Mono".to_owned())),
        line(
            "1/2  Session    3/4  Vim / Codex    Enter  View    ← →  Resize    F8  Park",
            54,
            14,
            MUTED,
        ),
    ))
    .style(|s| s.size(1120, 392).background(TERMINAL));

    let main = v_stack((header, panes, terminal)).style(|s| s.size(1120, 900));
    let root = h_stack((rail, main))
        .style(|s| s.size(1344, 900).font_family("DejaVu Sans".to_owned()))
        .on_event_stop(EventListener::KeyDown, key_down)
        .on_event_stop(EventListener::PointerDown, |event| {
            if let Some(pos) = event.point() {
                frame::send(&format!("click {} {}", pos.x as i32, pos.y as i32));
            }
        });

    let (tx, rx) = mpsc::sync_channel::<Frame>(1);
    let trigger = create_trigger();
    create_effect(move |_| {
        trigger.track();
        if let Ok(frame) = rx.try_recv() {
            if split.get_untracked() != frame.split as i32 {
                split.set(frame.split as i32);
            }
            pulse.set(frame.pulse);
            set_rows(agents, frame.agents);
            title_id.update_state(frame.title);
            status_id.update_state(frame.status);
            left_views.present(frame.left, frame.split);
            right_views.present(frame.right, 1120 - frame.split);
            terminal_id.update_state(frame.terminal);
            set_rows(terminal_rows, frame.rows);
        }
    });
    std::thread::spawn(move || {
        frame::read(|frame| {
            if tx.send(frame).is_err() {
                return false;
            }
            register_ext_trigger(trigger);
            true
        });
        floem::quit_app();
    });
    root
}

fn main() {
    let config = WindowConfig::default()
        .position((0., 0.).into())
        .size((1344., 900.))
        .undecorated(true)
        .resizable(false)
        .apply_default_theme(false);
    Application::new()
        .window(|_| workspace(), Some(config))
        .run();
}
