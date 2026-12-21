use rune::{App, AppSpec, Color, Cx, El, GridRow, TextStyle, Tx, WindowOptions, el, grid};
use rune_image::Pixels;
use std::{
    env, fmt,
    fs::{self, File, Metadata},
    io::{self, BufRead, Read, Write},
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    rc::Rc,
    thread,
    time::Duration,
};

const MINT: u32 = 0x41e58c;
const HEIGHT: u32 = 480;
const WIDTH: u32 = 1100;

fn emit(name: &str) {
    let mut out = io::stdout().lock();
    writeln!(out, "{name}").and_then(|_| out.flush()).unwrap();
}

struct Page {
    name: &'static str,
    path: PathBuf,
    stamp: Option<(u64, i64, i64)>,
    pixels: Pixels,
    scratch: Vec<u8>,
}

fn stamp(meta: Metadata) -> (u64, i64, i64) {
    (meta.ino(), meta.mtime(), meta.mtime_nsec())
}

impl Page {
    fn new(dir: &Path, name: &'static str) -> Self {
        let path = dir.join(format!("{name}.bgra"));
        // A reused profile directory may still contain the previous session's last paint.
        let stamp = fs::metadata(&path).ok().map(stamp);
        Self {
            name,
            path,
            stamp,
            pixels: Pixels::new(),
            scratch: Vec::new(),
        }
    }

    fn refresh(&mut self, width: u32) -> io::Result<bool> {
        let mut file = match File::open(&self.path) {
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(false),
            result => result?,
        };
        let meta = file.metadata()?;
        let len = meta.len();
        let id = stamp(meta);
        if self.stamp == Some(id) {
            return Ok(false);
        }
        self.stamp = Some(id);
        let mut header = [0; 8];
        file.read_exact(&mut header)?;
        let size = (width * HEIGHT * 4) as usize;
        // A frame at the pre-split size can still be in flight.
        if header[..4] != width.to_le_bytes()
            || header[4..] != HEIGHT.to_le_bytes()
            || len != 8 + size as u64
        {
            return Ok(false);
        }
        self.scratch.resize(size, 0);
        file.read_exact(&mut self.scratch)?;
        for pixel in self.scratch.chunks_exact_mut(4) {
            pixel.swap(0, 2);
        }
        self.scratch = self
            .pixels
            .replace(width, HEIGHT, std::mem::take(&mut self.scratch));
        Ok(true)
    }
}

struct Browser {
    child: Child,
    pages: [Page; 2],
}

impl Browser {
    fn launch() -> io::Result<Self> {
        let dir = PathBuf::from(
            env::var_os("TRIAL_DIR").ok_or_else(|| io::Error::other("missing TRIAL_DIR"))?,
        );
        let exe = env::var_os("TRIAL_CEF").ok_or_else(|| io::Error::other("missing TRIAL_CEF"))?;
        let pages = ["work", "review"].map(|name| Page::new(&dir, name));
        let mut helper = Command::new(exe);
        if env::var_os("DISPLAY").is_none() {
            helper.arg("--ozone-platform=wayland");
        }
        let child = helper.stdin(Stdio::piped()).stdout(Stdio::null()).spawn()?;
        Ok(Self { child, pages })
    }

    fn send(&mut self, cmd: fmt::Arguments<'_>) {
        let input = self.child.stdin.as_mut().unwrap();
        if let Err(e) = writeln!(input, "{cmd}").and_then(|_| input.flush()) {
            eprintln!("CEF input: {e}");
        }
    }
}

impl Drop for Browser {
    fn drop(&mut self) {
        if matches!(self.child.try_wait(), Ok(Some(_))) {
            return;
        }
        self.send(format_args!("quit"));
        if let Err(e) = self.child.wait() {
            eprintln!("CEF shutdown: {e}");
        }
    }
}

#[derive(Default)]
struct State {
    rows: Vec<Rc<GridRow>>,
    browser: Option<Browser>,
    split: bool,
    overlay: bool,
    parked: bool,
    lost: bool,
}

impl State {
    fn widths(&self) -> [u32; 2] {
        let left = if self.split { 650 } else { 550 };
        [left, WIDTH - left]
    }

    fn command(&mut self, line: &str, tx: &mut Tx) {
        let (cmd, data) = line.split_once(' ').unwrap_or((line, ""));
        match cmd {
            "grid" => {
                let font = TextStyle::new(16.0, 400.0).mono().lh(22.0);
                self.rows.clear();
                self.rows.extend(
                    data.rsplit('|').take(8).map(|row| {
                        Rc::new(GridRow::new(row, vec![], font).color(Color::srgb(MINT)))
                    }),
                );
                self.rows.reverse();
            }
            "lose-browser" => {
                // Kill only this trial's child. Let the ordinary exit detector handle it.
                let browser = self.browser.as_mut().expect("browser not running");
                browser.child.kill().expect("terminate CEF");
                tx.request_poll();
            }
            "overlay" => self.overlay = true,
            "clear" => self.overlay = false,
            "open" | "split" | "park" | "recover" | "act" => {
                match cmd {
                    "open" if self.browser.is_some() => return emit(cmd),
                    "open" => match Browser::launch() {
                        Ok(browser) => {
                            self.lost = false;
                            self.split = false;
                            self.browser = Some(browser);
                        }
                        Err(e) => eprintln!("CEF launch: {e}"),
                    },
                    "split" => self.split = true,
                    "park" => self.parked = true,
                    "recover" => self.parked = false,
                    _ => {}
                }
                if let Some(browser) = &mut self.browser {
                    browser.send(format_args!("{cmd}"));
                    tx.request_poll();
                }
            }
            "quit" => {
                self.browser = None;
                tx.quit();
            }
            _ => return eprintln!("Unknown command: {cmd}"),
        }
        emit(cmd);
    }
}

fn poll(s: &mut State, _: f64, tx: &mut Tx) -> bool {
    let widths = s.widths();
    let Some(browser) = &mut s.browser else {
        return false;
    };
    if s.parked {
        return false;
    }
    if let Ok(Some(status)) = browser.child.try_wait() {
        eprintln!("CEF exited: {status}");
        s.browser = None;
        s.lost = true;
        return true;
    }
    let mut changed = false;
    for (page, width) in browser.pages.iter_mut().zip(widths) {
        match page.refresh(width) {
            Ok(fresh) => changed |= fresh,
            Err(e) => eprintln!("{} paint: {e}", page.name),
        }
    }
    tx.wake_after(Duration::from_millis(33));
    changed
}

fn view(s: &State, _: &mut Cx<State>) -> El {
    let mut root = el().w_full().h_full().fill(Color::srgb(0x101413));
    if let Some(browser) = &s.browser
        && !s.parked
    {
        let mut x = 0;
        for (page, width) in browser.pages.iter().zip(s.widths()) {
            if page.pixels.size() == (width, HEIGHT) {
                let name = page.name;
                root = root.child(
                    el().key(name)
                        .absolute(x as f32, 0.0)
                        .size(width as f32, HEIGHT as f32)
                        .pixels(&page.pixels)
                        .on_press(move |s: &mut State, tx: &mut Tx| {
                            if let (Some(browser), Some(p)) = (&mut s.browser, tx.press_point()) {
                                browser.send(format_args!(
                                    "click {name} {} {}",
                                    p.x as u32, p.y as u32
                                ));
                            }
                        }),
                );
            }
            x += width;
        }
    }
    if s.lost {
        let notice = GridRow::new(
            "Browser stopped. Page drafts may be lost. Shell still connected.",
            vec![],
            TextStyle::new(16.0, 400.0).mono().lh(22.0),
        )
        .color(Color::srgb(0xffb454));
        root = root.child(grid(90, 10.0, 22.0, vec![Rc::new(notice)]).absolute(40.0, 200.0));
    }
    if s.overlay {
        root = root.child(
            el().key("overlay")
                .absolute(400.0, 175.0)
                .size(300.0, 80.0)
                .fill(Color::srgb(MINT))
                .on_press(|_: &mut State| emit("blocked"))
                .child(
                    grid(
                        20,
                        10.0,
                        22.0,
                        vec![Rc::new(
                            GridRow::new(
                                "Search across panes",
                                vec![],
                                TextStyle::new(16.0, 400.0).mono().lh(22.0),
                            )
                            .color(Color::srgb(0x101413)),
                        )],
                    )
                    .absolute(54.0, 29.0),
                ),
        );
    }
    root.child(
        grid(108, 10.0, 22.0, s.rows.clone())
            .key("terminal")
            .absolute(10.0, 492.0),
    )
}

fn main() {
    let app = App::new(AppSpec {
        poll: Some(poll),
        ..AppSpec::new("Gentrix Rune", (WIDTH as f32, 680.0), State::default, view)
    })
    .window_options(
        WindowOptions::default()
            .borderless(true)
            .resizable(false)
            .position((0, 0)),
    );
    let handle = app.handle();
    thread::spawn(move || {
        for line in io::stdin().lock().lines().map_while(Result::ok) {
            let quit = line == "quit";
            handle.update(move |s, tx| s.command(&line, tx));
            if quit {
                return;
            }
        }
        handle.update(|s, tx| s.command("quit", tx));
    });
    app.run();
}
