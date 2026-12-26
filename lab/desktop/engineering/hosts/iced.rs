mod pipe;
use iced::{
    Element, Point, Task,
    futures::{SinkExt, channel::mpsc, executor::block_on},
    keyboard::{self, Key},
    mouse,
    widget::{Space, image},
    window,
};
use pipe::{H, W};
#[derive(Default)]
struct Stage {
    frame: Option<image::Handle>,
    pointer: Option<Point>,
}
#[derive(Debug)]
enum Action {
    Paint(Vec<u8>),
    Key(Key),
    Move(Option<Point>),
    Down,
}
fn boot() -> (Stage, Task<Action>) {
    let (mut tx, rx) = mpsc::channel(1);
    std::thread::spawn(move || pipe::read(|p| block_on(tx.send(p)).is_ok()));
    (
        Stage::default(),
        Task::run(rx, Action::Paint).chain(iced::exit()),
    )
}
fn update(stage: &mut Stage, action: Action) {
    match action {
        Action::Paint(p) => stage.frame = Some(image::Handle::from_rgba(W, H, p)),
        Action::Key(Key::Named(key)) => pipe::key(&format!("{key:?}")),
        Action::Key(Key::Character(c)) => pipe::key(&c),
        Action::Key(_) => {}
        Action::Move(p) => stage.pointer = p,
        Action::Down => {
            if let Some(p) = stage.pointer {
                pipe::press(p.x as i32, p.y as i32);
            }
        }
    }
}
fn view(stage: &Stage) -> Element<'_, Action> {
    match &stage.frame {
        Some(handle) => image(handle.clone()).width(W).height(H).into(),
        None => Space::new().into(),
    }
}
fn main() -> iced::Result {
    iced::application(boot, update, view)
        .title("Gentrix · Iced")
        .position(window::Position::Specific(Point::ORIGIN))
        .window_size((W as f32, H as f32))
        .resizable(false)
        .decorations(false)
        .subscription(|_| {
            iced::event::listen().filter_map(|e| match e {
                iced::Event::Keyboard(keyboard::Event::KeyPressed { key, .. }) => {
                    Some(Action::Key(key))
                }
                iced::Event::Mouse(mouse::Event::CursorMoved { position }) => {
                    Some(Action::Move(Some(position)))
                }
                iced::Event::Mouse(mouse::Event::CursorLeft) => Some(Action::Move(None)),
                iced::Event::Mouse(mouse::Event::ButtonPressed(mouse::Button::Left)) => {
                    Some(Action::Down)
                }
                _ => None,
            })
        })
        .run()
}
