// Compiled alongside the existing, pinned desktop/terminal adapters. Keep their
// unmodified JSON runner available for the throughput and join measurements.
mod native {
    include!("base.rs");
    use std::sync::mpsc::{Sender, channel};
    use wezterm_term::input::{KeyModifiers, MouseButton, MouseEvent, MouseEventKind};

    unsafe extern "C" {
        fn grid_resize(term: *mut c_void, cols: u16, rows: u16);
        fn image_pixels(term: *mut c_void) -> usize;
        fn click(term: *mut c_void, cols: u16, rows: u16, buf: *mut u8) -> usize;
    }

    fn dimensions(size: Size) -> TerminalSize {
        TerminalSize { cols: size.cols, rows: size.rows, pixel_width: 8 * size.cols,
                       pixel_height: 16 * size.rows, dpi: 96 }
    }

    trait Resizable: Engine { fn reshape(&mut self, size: Size); }
    impl Resizable for Ghostty {
        fn reshape(&mut self, size: Size) {
            self.1 = size.cols.try_into().unwrap();
            unsafe { grid_resize(self.0, self.1, size.rows.try_into().unwrap()) };
        }
    }
    impl Resizable for Alacritty {
        fn reshape(&mut self, size: Size) { self.0.resize(size); }
    }
    impl Resizable for Terminal {
        fn reshape(&mut self, size: Size) { self.resize(dimensions(size)); }
    }

    fn geometry(stage: &Value) -> Size {
        Size { cols: stage["cols"].as_u64().unwrap() as usize,
               rows: stage["rows"].as_u64().unwrap() as usize, history: 10000 }
    }

    fn trajectory<E: Resizable>(stages: &[Value], files: &[Vec<u8>], stride: usize) -> Vec<Value> {
        let mut size = geometry(&stages[0]);
        let mut term = E::open(size);
        let mut results = Vec::new();
        for (i, (stage, data)) in stages.iter().zip(files).enumerate() {
            let next = geometry(stage);
            if i == 0 || (size.rows, size.cols) != (next.rows, next.cols) {
                term.reshape(next);
                size = next;
            }
            for chunk in data.chunks(stride) { term.write(chunk); }
            let state = term.state();
            let view: Vec<_> = (state.3..state.3 + size.rows).map(|y| term.row(y)).collect();
            results.push(json!({"state":state, "view":view}));
        }
        results
    }

    struct Output(Sender<Vec<u8>>);
    impl io::Write for Output {
        fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
            self.0.send(buf.to_owned()).unwrap();
            Ok(buf.len())
        }
        fn flush(&mut self) -> io::Result<()> { Ok(()) }
    }
    #[derive(Debug)]
    struct Graphics;
    impl TerminalConfiguration for Graphics {
        fn color_palette(&self) -> ColorPalette { ColorPalette::default() }
        fn enable_kitty_graphics(&self) -> bool { true }
    }

    // Kitty direct transmission; 2x2 literal RGBA pixels scaled over 4x2 cells.
    const IMAGE: &[u8] = b"\x1b_Ga=T,t=d,i=31,f=32,s=2,v=2,c=4,r=2,q=2;AQID/wQFBv8HCAn/CgsM/w==\x1b\\";
    const DELETE: &[u8] = b"\x1b_Ga=d,d=I,i=31,q=2;\x1b\\";
    const ENABLE: &[u8] = b"\x1b[?1000h\x1b[?1006h";
    const CLICK: &[u8] = b"\x1b[<0;9;6M\x1b[<0;9;6m";

    fn probes() -> Value {
        let size = Size { cols: 80, rows: 24, history: 10000 };
        let mut ghost = Ghostty::open(size);
        ghost.reshape(size);
        unsafe { vt_track(ghost.0) };
        ghost.write(ENABLE);
        let mut buf = [0; 256];
        let n = unsafe { click(ghost.0, 80, 24, buf.as_mut_ptr()) };
        let ghost_click = &buf[..n] == CLICK;
        ghost.write(IMAGE);
        let pixels = unsafe { image_pixels(ghost.0) };
        ghost.write(b"\x1b[?1049h\x1b[Halt\x1b[3;");
        let mut p = Probe::default();
        let suffix = b"7Hcontinued";
        let ptr = unsafe { vt_join(ghost.0, suffix.as_ptr(), suffix.len(), &mut p) };
        let mut join = Ghostty(ptr, 80);
        ghost.write(suffix);
        let same_alt = join.state() == ghost.state() && join.state().2 &&
            (0..24).all(|i| join.row(i) == ghost.row(i)) &&
            join.row(2).first() == Some(&(6, String::from("c")));
        join.write(b"\x1b[?1049l");
        let restored = unsafe { image_pixels(join.0) };
        let n = unsafe { click(join.0, 80, 24, buf.as_mut_ptr()) };
        let restored_click = &buf[..n] == CLICK;
        join.write(DELETE);
        let after_delete = unsafe { image_pixels(join.0) };

        let mut al = Alacritty::open(size);
        al.write(ENABLE);
        let flags = al.0.mode().contains(TermMode::MOUSE_REPORT_CLICK | TermMode::SGR_MOUSE);
        al.write(IMAGE);
        al.write(b"ok");
        let al_marker = al.row(0);

        let (tx, rx) = channel();
        let mut wez = Terminal::new(dimensions(size), Arc::new(Graphics), "study", "1", Box::new(Output(tx)));
        wez.write(ENABLE);
        for kind in [MouseEventKind::Press, MouseEventKind::Release] {
            wez.mouse_event(MouseEvent { kind, x: 8, y: 5, button: MouseButton::Left,
                    modifiers: KeyModifiers::empty(), x_pixel_offset: 4, y_pixel_offset: 8 }).unwrap();
        }
        let cells = |t: &mut Terminal| (0..size.rows).map(|y| {
            t.screen_mut().line_mut(y).visible_cells()
                .filter(|cell| cell.attrs().images().is_some_and(|im| !im.is_empty())).count()
        }).sum::<usize>();
        wez.write(IMAGE);
        let attached = cells(&mut wez);
        wez.write(DELETE);
        let cleared = cells(&mut wez);
        wez.write(b"\x1b[9;3H\x1bPq#1;2;0;100;0#1!30~-!30~-!30~-!30~\x1b\\");
        let sixel = cells(&mut wez);
        // WezTerm's PTY writer is asynchronous; dropping the terminal closes the queue.
        drop(wez);
        let sent: Vec<_> = rx.into_iter().flatten().collect();
        json!({"ghostClick":ghost_click, "ghostPixels":pixels, "snapshotPixels":restored,
               "snapshotClick":restored_click, "snapshotCsi":same_alt, "ghostAfterDelete":after_delete,
               "alacrittyFlags":flags, "alacrittyAfterImage":al_marker,
               "wezClick":sent == CLICK, "wezImageCells":attached, "wezAfterDelete":cleared,
               "wezSixelCells":sixel})
    }

    pub fn start() {
        match std::env::args().nth(1).as_deref() {
            None => main(),
            Some("features") => println!("{}", probes()),
            Some("replay") => {
                let stages: Vec<Value> = serde_json::from_reader(io::stdin().lock()).unwrap();
                let files: Vec<_> = stages.iter().map(|s| fs::read(s["path"].as_str().unwrap()).unwrap()).collect();
                for stride in [usize::MAX, 1] {
                    println!("{}", json!({
                        "Ghostty": trajectory::<Ghostty>(&stages, &files, stride),
                        "Alacritty": trajectory::<Alacritty>(&stages, &files, stride),
                        "WezTerm": trajectory::<Terminal>(&stages, &files, stride),
                    }));
                }
            }
            _ => panic!("expected features, replay, or no arguments"),
        }
    }
}

fn main() { native::start(); }
