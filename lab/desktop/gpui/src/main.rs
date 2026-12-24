//! GPUI desktop probe. A private CEF sidecar owns the pages; the Rust keeper owns both PTYs.
mod guest;
mod input;
mod ui;
use async_channel::{Sender, bounded};
use gpui::{
    App, Bounds, Context, FocusHandle, Pixels, Point, RenderImage, SharedString, Window,
    WindowBounds, WindowOptions, point, prelude::*, px, size,
};
use guest::Browser;
use std::{
    env,
    io::{self, BufRead, Write},
    sync::Arc,
    thread,
    time::Duration,
};

#[derive(Clone, Copy, PartialEq)]
enum Scene {
    Classic,
    Workspace,
    Studio,
}

impl Scene {
    fn requested() -> Self {
        match env::var("GENTRIX_SCENE").as_deref() {
            Ok("classic") => Self::Classic,
            Ok("workspace") => Self::Workspace,
            Err(env::VarError::NotPresent) | Ok("studio") => Self::Studio,
            _ => panic!("invalid lab scene"),
        }
    }
    fn size(self) -> (u32, u32) {
        match self {
            Self::Classic => (1100, 680),
            Self::Workspace => (1280, 960),
            Self::Studio => (1344, 900),
        }
    }
}

fn emit(line: &str) {
    writeln!(io::stdout().lock(), "{line}").unwrap();
}

#[derive(Default)]
struct Grid {
    col: u32,
    row: u32,
    rows: Vec<SharedString>,
}
impl Grid {
    fn caret(&self) -> (f32, f32) {
        (259. + self.col as f32 * 9.03, 616. + self.row as f32 * 21.)
    }
    fn update(&mut self, text: &str) {
        let mut count = 0;
        for (i, line) in text.split('\n').enumerate() {
            count += 1;
            if i == self.rows.len() {
                self.rows.push(line.to_owned().into());
            } else if &*self.rows[i] != line {
                self.rows[i] = line.to_owned().into();
            }
        }
        self.rows.truncate(count);
    }
}

enum Event {
    Command(String),
    Paint(usize, u32, Arc<RenderImage>),
    Lost(usize),
    Stopped,
}

struct Studio {
    scene: Scene,
    tx: Sender<Event>,
    browser: Option<Browser>,
    focus: FocusHandle,
    grids: [Grid; 2],
    selected: usize,
    page: Option<usize>,
    spot: Point<Pixels>,
    preedit: String,
    parked: bool,
    inbox: bool,
    overlay: bool,
    matrix: bool,
    tick: usize,
    stopped: bool,
    drag: bool,
}

impl Studio {
    fn create(scene: Scene, window: &mut Window, cx: &mut Context<Self>) -> Self {
        let focus = cx.focus_handle();
        focus.focus(window, cx);
        let (tx, rx) = bounded(8);
        let sender = tx.clone();
        thread::spawn(move || {
            for line in io::stdin().lock().lines().map_while(Result::ok) {
                if line == "quit" {
                    break;
                }
                if sender.send_blocking(Event::Command(line)).is_err() {
                    return;
                }
            }
            let _ = sender.send_blocking(Event::Command("quit".into()));
        });
        cx.spawn(async move |this, cx| {
            while let Ok(event) = rx.recv().await {
                if matches!(&event,Event::Command(s) if s=="quit") {
                    rx.close();
                }
                if this.update(cx, |s, cx| s.event(event, cx)).is_err() || rx.is_closed() {
                    break;
                }
            }
        })
        .detach();
        if scene == Scene::Studio {
            cx.spawn(async move |this, cx| {
                loop {
                    cx.background_executor()
                        .timer(Duration::from_millis(66))
                        .await;
                    if this
                        .update(cx, |s, cx| {
                            if s.matrix {
                                s.tick += 1;
                                cx.notify();
                            }
                        })
                        .is_err()
                    {
                        break;
                    }
                }
            })
            .detach();
        }
        let mut s = Self {
            scene,
            tx,
            browser: None,
            focus,
            grids: Default::default(),
            selected: 0,
            page: None,
            spot: Default::default(),
            preedit: String::new(),
            parked: false,
            inbox: false,
            overlay: false,
            matrix: true,
            tick: 0,
            stopped: false,
            drag: false,
        };
        if scene == Scene::Studio {
            s.open();
            emit("ready");
        }
        s
    }
    fn open(&mut self) {
        if self.browser.is_none() {
            self.browser = Some(Browser::open(self.scene, self.tx.clone()));
            self.stopped = false;
        }
    }
    fn select(&mut self, i: usize) {
        self.selected = i;
        self.page = None;
        if let Some(b) = &mut self.browser {
            b.blur();
        }
        emit(&format!("event terminal {i}"));
    }
    fn park(&mut self, park: bool) {
        self.parked = park;
        self.page = None;
        self.preedit.clear();
        if let Some(b) = &mut self.browser {
            b.blur();
            b.send(if park { "park" } else { "recover" });
        }
        if self.scene == Scene::Studio {
            emit(&format!("event park {}", park as u8));
        }
    }
    fn event(&mut self, event: Event, cx: &mut Context<Self>) {
        match event {
            Event::Paint(i, w, image) => {
                if let Some(b) = &mut self.browser {
                    b.paint(i, w, image, cx);
                }
            }
            Event::Lost(i) => {
                if let Some(b) = &mut self.browser {
                    b.lost[i] = true;
                }
            }
            Event::Stopped => {
                self.browser = None;
                self.stopped = true;
            }
            Event::Command(line) => {
                let (cmd, data) = line.split_once(' ').unwrap_or((&line, ""));
                match cmd {
                    "quit" => {
                        self.browser = None;
                        cx.quit();
                        return;
                    }
                    "grid" if self.scene == Scene::Studio => {
                        let mut fields = data.splitn(4, ' ');
                        let index = fields.next().unwrap().parse::<usize>().unwrap();
                        let grid = &mut self.grids[index];
                        grid.col = fields.next().unwrap().parse().unwrap();
                        grid.row = fields.next().unwrap().parse().unwrap();
                        let bytes = fields
                            .next()
                            .unwrap()
                            .as_bytes()
                            .as_chunks::<2>()
                            .0
                            .iter()
                            .map(|pair| {
                                u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap()
                            })
                            .collect();
                        grid.update(&String::from_utf8(bytes).unwrap());
                        if index != self.selected || self.parked {
                            return;
                        }
                    }
                    "grid" => {
                        let rows = &mut self.grids[0].rows;
                        rows.clear();
                        rows.extend(
                            data.rsplit('|')
                                .take(8)
                                .map(|s| SharedString::from(s.to_owned())),
                        );
                        rows.reverse();
                    }
                    "open" => self.open(),
                    "lose-browser" => self.browser.as_mut().unwrap().terminate(),
                    "reload" if self.scene == Scene::Classic => {
                        let b = self.browser.as_mut().unwrap();
                        if let Some(old) = b.images[0].take() {
                            cx.drop_image(old, None);
                        }
                        b.lost[0] = false;
                        b.send("0 reload");
                    }
                    "split" => self.browser.as_mut().unwrap().resize(if data.is_empty() {
                        650
                    } else {
                        data.parse().unwrap()
                    }),
                    "park" | "recover" => self.park(cmd == "park"),
                    "overlay" | "clear" => self.overlay = cmd == "overlay",
                    "inspect" | "act" | "lose-renderer" | "density" => {
                        self.browser.as_mut().unwrap().send(&line)
                    }
                    _ => panic!("unknown lab command {cmd}"),
                }
                if self.scene != Scene::Studio {
                    emit(cmd);
                }
            }
        }
        cx.notify();
    }
}
fn main() {
    let scene = Scene::requested();
    gpui_platform::application().run(move |cx: &mut App| {
        let (w, h) = scene.size();
        let bounds = Bounds::new(point(px(0.), px(0.)), size(px(w as f32), px(h as f32)));
        cx.on_window_closed(|cx, _| {
            if cx.windows().is_empty() {
                cx.quit()
            }
        })
        .detach();
        cx.open_window(
            WindowOptions {
                titlebar: None,
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                ..Default::default()
            },
            move |window, cx| {
                window.set_window_title("Gentrix · GPUI");
                cx.new(|cx| Studio::create(scene, window, cx))
            },
        )
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
