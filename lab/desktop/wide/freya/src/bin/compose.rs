use freya::{animation::*, elements::rect::RectElement, prelude::*, winit::dpi::PhysicalPosition};
use std::{any::Any, io::Write, rc::Rc};

const BACKDROP: Color = Color::new(0xff070d10);
const INK: Color = Color::new(0xffe0f3ec);
const MUTED: Color = Color::new(0xff92aba5);
const MINT: Color = Color::new(0xff41e58c);

fn at(x: f32, y: f32, width: f32, height: f32) -> Rect {
    rect()
        .position(Position::new_absolute().left(x).top(y))
        .width(Size::px(width))
        .height(Size::px(height))
}

fn header() -> Rect {
    at(42., 27., 660., 44.)
        .horizontal()
        .cross_align(Alignment::Center)
        .child(
            label()
                .text("Gentrix")
                .font_size(26)
                .font_weight(FontWeight::BOLD)
                .color(INK),
        )
        .child(label().text("  /  Freya").font_size(20).color(MUTED))
        .child(
            at(564., 6., 96., 32.)
                .horizontal()
                .main_align(Alignment::Center)
                .cross_align(Alignment::Center)
                .corner_radius(16.)
                .background(Color::new(0xff13332a))
                .border(Border::new().width(1.).fill(Color::new(0xff285243)))
                .child(
                    rect()
                        .width(Size::px(7.))
                        .height(Size::px(7.))
                        .corner_radius(4.)
                        .background(MINT),
                )
                .child(
                    label()
                        .text("  Ready")
                        .font_size(14)
                        .color(Color::new(0xff9cf6c3)),
                ),
        )
}

#[derive(PartialEq)]
struct Message(Input);

impl Component for Message {
    fn render(&self) -> impl IntoElement {
        // Freya 0.5.4 uses the placeholder or current text as the AccessKit label.
        // Give its real TextInput node a stable name without replacing its editor.
        let mut input = self.0.render().into_element();
        if let Element::Element { element, .. } = &mut input
            && let Some(root) = Rc::get_mut(element)
            && let Some(rect) = (root as &mut dyn Any).downcast_mut::<RectElement>()
        {
            rect.accessibility.builder.set_label("Message");
        }
        input
    }
}

#[derive(PartialEq)]
struct Track(UseAnimation<AnimNum>);

impl Component for Track {
    fn render(&self) -> impl IntoElement {
        let x = self.0.get().value();
        at(42., 242., 660., 44.)
            .child(
                at(0., 20., 660., 4.)
                    .corner_radius(2.)
                    .background(Color::new(0xff29403f)),
            )
            .child(
                at(10. + x, 12., 20., 20.)
                    .corner_radius(10.)
                    .background(MINT)
                    .shadow((0., 0., 14., 2., Color::new(0x8a41e58c)))
                    .child(
                        at(7., 7., 6., 6.)
                            .corner_radius(3.)
                            .background(Color::new(0xffdaffed)),
                    ),
            )
    }
}

fn app() -> impl IntoElement {
    let mut message = use_state(String::new);
    let mut motion = use_animation(|_| AnimNum::new(0., 0.));
    let reduce = use_hook(|| std::env::var("GENTRIX_REDUCE").as_deref() == Ok("1"));
    let model = WritableSetter::new(message, move |text: String| {
        // Input sends committed_text even on selection-only changes.
        if *message.peek() == text {
            return;
        }
        if message.peek().is_empty() != text.is_empty() {
            let mut position = *motion;
            let end = if text.is_empty() { 0. } else { 620. };
            if reduce {
                position.set(AnimNum::new(end, end));
            } else {
                let start = position.peek().value();
                position.set(
                    AnimNum::new(start, end)
                        .time(450)
                        .function(Function::Cubic)
                        .ease(Ease::Out),
                );
                motion.start();
            }
        }
        let mut out = std::io::stdout().lock();
        writeln!(out, "EDIT:{text}").unwrap();
        out.flush().unwrap();
        message.set(text);
    });
    let input = Input::new(model)
        .width(Size::px(660.))
        .height(Size::px(58.))
        .corner_radius(13.)
        .padding((0., 18.))
        .background(Color::new(0xff091215))
        .focus_background(Color::new(0xff0a1719))
        .border_fill(Color::new(0xff3e5f59))
        .focus_border_fill(MINT)
        .color(INK)
        .placeholder("Write a message…")
        .placeholder_color(Color::new(0xff79938e));

    rect().expanded().background(BACKDROP).child(
        at(48., 48., 744., 324.)
            .corner_radius(26.)
            .background(
                LinearGradient::new()
                    .angle(120.)
                    .stop((Color::new(0xff152826), 0.))
                    .stop((Color::new(0xff0e191e), 100.)),
            )
            .border(Border::new().width(1.).fill(Color::new(0xff32574d)))
            .shadow((0., 12., 30., 0., Color::new(0x90000000)))
            .child(header())
            .child(
                at(42., 104., 660., 28.)
                    .main_align(Alignment::Center)
                    .child(
                        label()
                            .text("Message")
                            .font_size(16)
                            .font_weight(FontWeight::BOLD)
                            .color(INK),
                    ),
            )
            .child(at(42., 142., 660., 58.).font_size(19).child(Message(input)))
            .child(Track(motion)),
    )
}

fn main() {
    let window = WindowConfig::new(app)
        .with_title("Gentrix · Freya")
        .with_size(840., 420.)
        .with_window_attributes(|attrs, _| attrs.with_position(PhysicalPosition::new(0, 0)))
        .with_background(BACKDROP)
        .with_resizable(false)
        .with_decorations(false);
    launch(LaunchConfig::new().with_window(window));
}
