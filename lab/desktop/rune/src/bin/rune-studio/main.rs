//! Rune host for the integrated desktop trial. The driver owns both PTYs;
//! the CEF process owns the two isolated documents and their browser profiles.
mod guests;
#[path = "../../stream.rs"]
mod stream;
mod terminal;
mod ui;

use guests::Guests;
use rune::{AppSpec, Ime, Key, KeyEvent, Tx, WindowOptions};
use std::{
    fmt,
    io::{self, BufRead, Write},
    thread,
};
use terminal::Terminal;

const WIDTH: u32 = 1100;
const HEIGHT: u32 = 480;
const TERMINAL: &str = "terminal";
const PAGES: [&str; 2] = ["work", "review"];

fn emit(message: fmt::Arguments<'_>) {
    let mut out = io::stdout().lock();
    writeln!(out, "{message}").and_then(|_| out.flush()).unwrap();
}

struct Studio {
    guests: Guests,
    weave: rune::LiveShape,
    terminals: [Terminal; 2],
    selected: usize,
    focused: Option<&'static str>,
    preedit: String,
    inbox: bool,
    parked: bool,
    matrix: ui::Matrix,
    ready: bool,
}

impl Studio {
    fn poll(&mut self, now: f64, tx: &mut Tx) -> bool {
        if !self.ready {
            self.ready = true;
            tx.focus(TERMINAL, false);
            emit(format_args!("ready"));
        }
        self.matrix.tick(now, tx)
    }

    fn select(&mut self, index: usize, tx: &mut Tx) {
        tx.instant();
        self.preedit.clear();
        self.selected = index;
        tx.focus(TERMINAL, false);
        emit(format_args!("event terminal {index}"));
    }

    fn park(&mut self, tx: &mut Tx) {
        // Never cross-fade old guests or terminal drafts through the parked card.
        tx.settle();
        self.parked = !self.parked;
        self.preedit.clear();
        if self.parked {
            if tx.by_keys() {
                tx.focus("park", true);
            } else {
                tx.blur();
            }
            self.guests.send(format_args!("blur"));
            self.guests.send(format_args!("park"));
        } else {
            self.guests.send(format_args!("recover"));
            self.guests.refresh();
            tx.focus(TERMINAL, false);
        }
        emit(format_args!("event park {}", self.parked as u8));
    }

    fn focus(&mut self, key: &'static str, active: bool) {
        self.preedit.clear();
        if active {
            self.focused = Some(key);
        } else {
            if self.focused == Some(key) {
                self.focused = None;
            }
            if key != TERMINAL {
                self.guests.cancel_click(key);
                self.guests.send(format_args!("blur"));
            }
        }
    }

    // Bind this to the actual keyboard targets, never to an unfocused window.
    fn key(&mut self, event: &KeyEvent, tx: &mut Tx) -> bool {
        if self.parked || (event.key == Key::Tab && (event.mods.shift || event.mods.ctrl)) {
            return false;
        }
        let handled = match tx.focused() {
            Some(TERMINAL) => terminal::key(self.selected, event),
            Some(page) if PAGES.contains(&page) => self.guests.key(page, event),
            _ => false,
        };
        if handled {
            // The next PTY snapshot or OSR paint, not a key echo, changes the view.
            tx.live_only();
        }
        handled
    }

    fn ime(&mut self, event: &Ime, tx: &mut Tx) -> bool {
        let Some(target) = tx.focused() else { return false };
        if self.parked || !(target == TERMINAL || PAGES.contains(&target)) {
            return false;
        }
        match event {
            Ime::Preedit(text, ..) => self.preedit.clone_from(text),
            Ime::Commit(text) => {
                self.preedit.clear();
                if target == TERMINAL {
                    terminal::send(self.selected, text.as_bytes());
                } else {
                    self.guests.text(target, text);
                }
            }
            Ime::Disabled => self.preedit.clear(),
            _ => return false,
        }
        true
    }
}

fn main() -> io::Result<()> {
    let (guests, pipe) = Guests::launch()?;
    let frames = guests.frames.clone();
    let app = AppSpec {
        poll: Some(Studio::poll),
        ..AppSpec::without_init("Gentrix · Studio", (1344.0, 900.0), ui::view)
    }
    .with_state(Studio {
        guests,
        weave: ui::weave(),
        terminals: Default::default(),
        selected: 0,
        focused: None,
        preedit: String::new(),
        inbox: false,
        parked: false,
        matrix: ui::Matrix::new(),
        ready: false,
    })
    .on_ime(Studio::ime)
    .window_options(WindowOptions::default().borderless(true).resizable(false).position((0, 0)));

    let display = app.handle();
    thread::spawn(move || {
        if let Err(error) = stream::listen(pipe, frames, || {
            display.update_if(|s, tx| {
                tx.instant();
                !s.parked && s.guests.refresh()
            });
        }) && error.kind() != io::ErrorKind::UnexpectedEof
        {
            eprintln!("CEF stream: {error}");
        }
        display.update(|s, _| s.guests.lost = [true; 2]);
    });

    let driver = app.handle();
    thread::spawn(move || {
        for line in io::stdin().lock().lines().map_while(Result::ok) {
            if line == "quit" {
                break;
            }
            if line == "lose-renderer" || line.starts_with("density ") {
                driver.update(move |s, _| s.guests.send(format_args!("{line}")));
                continue;
            }
            if let Some(snapshot) = terminal::Snapshot::parse(line) {
                driver.update_if(move |s, tx| {
                    tx.instant();
                    let index = snapshot.index;
                    let changed = s.terminals[index].update(snapshot);
                    changed && !s.parked && s.selected == index
                });
            } else {
                eprintln!("Expected grid <index> <col> <row> <hex> or quit");
            }
        }
        driver.update(|s, tx| {
            s.guests.close();
            tx.quit();
        });
    });
    app.run();
    Ok(())
}
