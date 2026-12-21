use alacritty_terminal::{
    Term, event::VoidListener, grid::Dimensions, index::{Column, Line},
    term::{Config, TermMode, cell::Flags}, vte::ansi::Processor,
};
use serde_json::{Value, json};
use std::{ffi::c_void, fs, io, sync::Arc, time::Instant};
use wezterm_term::{Terminal, TerminalConfiguration, TerminalSize, color::ColorPalette};

// Physical row zero is the oldest retained row; wide spacers are not text.
type Row = Vec<(usize, String)>;
trait Engine {
    fn open(size: Size) -> Self;
    fn write(&mut self, bytes: &[u8]);
    fn row(&mut self, physical: usize) -> Row;
    fn state(&self) -> (usize, usize, bool, usize);
}

#[derive(Clone, Copy, Debug)]
struct Size { cols: usize, rows: usize, history: usize }
impl Dimensions for Size {
    fn columns(&self) -> usize { self.cols }
    fn screen_lines(&self) -> usize { self.rows }
    fn total_lines(&self) -> usize { self.rows }
}

struct Alacritty(Term<VoidListener>, Processor);
impl Engine for Alacritty {
    fn open(size: Size) -> Self {
        let config = Config { scrolling_history: size.history, ..Default::default() };
        Self(Term::new(config, &size, VoidListener), Processor::new())
    }
    fn write(&mut self, bytes: &[u8]) { self.1.advance(&mut self.0, bytes); }
    fn row(&mut self, physical: usize) -> Row {
        let grid = self.0.grid();
        let line = &grid[Line(physical as i32 - grid.history_size() as i32)];
        let mut cells = Row::new();
        for x in 0..grid.columns() {
            let cell = &line[Column(x)];
            if cell.flags.intersects(Flags::WIDE_CHAR_SPACER | Flags::LEADING_WIDE_CHAR_SPACER) {
                continue;
            }
            let extra = cell.zerowidth().unwrap_or_default();
            if cell.c != ' ' || !extra.is_empty() {
                let mut text = cell.c.to_string();
                text.extend(extra);
                cells.push((x, text));
            }
        }
        cells
    }
    fn state(&self) -> (usize, usize, bool, usize) {
        let grid = self.0.grid();
        let pos = grid.cursor.point;
        (pos.column.0, pos.line.0 as usize, self.0.mode().contains(TermMode::ALT_SCREEN), grid.history_size())
    }
}

impl TerminalConfiguration for Size {
    fn scrollback_size(&self) -> usize { self.history }
    fn color_palette(&self) -> ColorPalette { ColorPalette::default() }
}
impl Engine for Terminal {
    fn open(size: Size) -> Self {
        let dims = TerminalSize { cols: size.cols, rows: size.rows, ..Default::default() };
        Terminal::new(dims, Arc::new(size), "replay", "1", Box::new(io::sink()))
    }
    fn write(&mut self, bytes: &[u8]) { self.advance_bytes(bytes); }
    fn row(&mut self, physical: usize) -> Row {
        let mut cells = Row::new();
        // Borrow the physical row directly. At this pin with_phys_lines can panic
        // on ranges in the second slice of a wrapped deque after scrolling.
        for cell in self.screen_mut().line_mut(physical).visible_cells() {
            if cell.str() != " " && !cell.str().is_empty() {
                cells.push((cell.cell_index(), cell.str().to_owned()));
            }
        }
        cells
    }
    fn state(&self) -> (usize, usize, bool, usize) {
        let pos = self.cursor_pos();
        (pos.x, pos.y as usize, self.is_alt_screen_active(), self.screen().phys_row(0))
    }
}

unsafe extern "C" {
    fn vt_track(vt: *mut c_void);
    fn vt_join(vt: *mut c_void, suffix: *const u8, len: usize, probe: *mut Probe) -> *mut c_void;
    fn vt_open(cols: u16, rows: u16, history: usize) -> *mut c_void;
    fn vt_state(vt: *mut c_void, x: *mut u16, y: *mut u16, history: *mut usize) -> bool;
    fn vt_text(vt: *mut c_void, x: u16, y: u32, out: *mut u32, cap: usize) -> usize;
    fn ghostty_terminal_vt_write(vt: *mut c_void, bytes: *const u8, len: usize);
    fn ghostty_terminal_free(vt: *mut c_void);
}
struct Ghostty(*mut c_void, u16);
impl Drop for Ghostty {
    fn drop(&mut self) { unsafe { ghostty_terminal_free(self.0) } }
}
impl Engine for Ghostty {
    fn open(size: Size) -> Self {
        let cols = size.cols.try_into().unwrap();
        Self(unsafe { vt_open(cols, size.rows.try_into().unwrap(), size.history) }, cols)
    }
    fn write(&mut self, bytes: &[u8]) {
        unsafe { ghostty_terminal_vt_write(self.0, bytes.as_ptr(), bytes.len()) }
    }
    fn row(&mut self, physical: usize) -> Row {
        let mut cells = Row::new();
        let mut buf = [0; 64]; // Fixtures have at most 11 scalars per cluster. Overflow aborts.
        for x in 0..self.1 {
            let n = unsafe { vt_text(self.0, x, physical as u32, buf.as_mut_ptr(), buf.len()) };
            if n > 0 && buf[..n] != [32] {
                let text = buf[..n].iter().map(|&u| char::from_u32(u).unwrap()).collect();
                cells.push((x as usize, text));
            }
        }
        cells
    }
    fn state(&self) -> (usize, usize, bool, usize) {
        let (mut x, mut y, mut history) = (0, 0, 0);
        let alt = unsafe { vt_state(self.0, &mut x, &mut y, &mut history) };
        (x.into(), y.into(), alt, history)
    }
}

#[repr(C)]
#[derive(Default)]
struct Probe {
    bytes: usize,
    ready_bytes: usize,
    ready_history: usize,
    pages: usize,
    encode_ns: u64,
    ready_ns: u64,
    backfill_ns: u64,
}

fn resume(size: Size, job: &Value, chunks: &[&[u8]]) -> Value {
    let mut samples = vec![];
    let suffix = b"\x8c!";
    for pass in 0..=job["samples"].as_u64().unwrap() {
        let mut live = Ghostty::open(size);
        unsafe { vt_track(live.0) };
        for &chunk in chunks { live.write(chunk); }
        live.write(b"\rjoin:\xe7\x95"); // Cut after two of three UTF-8 bytes of U+754C.
        let mut p = Probe::default();
        let restored = unsafe { vt_join(live.0, suffix.as_ptr(), suffix.len(), &mut p) };
        let mut joined = Ghostty(restored, live.1);
        live.write(suffix);
        let history = live.state().3;
        let bottom = history + size.rows - 1;
        let mut equal = live.state() == joined.state() && live.row(0) == joined.row(0);
        equal &= (history..=bottom).all(|i| live.row(i) == joined.row(i));
        if pass > 0 {
            samples.push(json!({
                "bytes": p.bytes, "readyBytes": p.ready_bytes, "readyHistory": p.ready_history,
                "pages": p.pages, "encodeNs": p.encode_ns, "readyNs": p.ready_ns,
                "backfillNs": p.backfill_ns, "sameProjection": equal, "history": history,
                "suffixCells": joined.row(bottom).into_iter().take(7).collect::<Row>(),
            }));
        }
    }
    Value::Array(samples)
}

fn run<E: Engine>(size: Size, job: &Value, chunks: &[&[u8]]) -> Value {
    let count = job["samples"].as_u64().unwrap() as usize;
    let mut samples = Vec::with_capacity(count);
    // Observe just the first pass for semantics-only jobs; discard it for timing jobs.
    for pass in 0..=count {
        let mut engine = E::open(size);
        let start = Instant::now();
        for &chunk in chunks { engine.write(chunk); }
        let elapsed = start.elapsed().as_nanos() as u64;
        if pass > 0 { samples.push(elapsed); }
        if pass == count {
            let (x, y, alt, history) = engine.state();
            let view: Vec<_> = (history..history + size.rows).map(|i| engine.row(i)).collect();
            let oldest = (history > 0).then(|| engine.row(0));
            return json!({"ns":samples,"cursor":[x,y],"alt":alt,"history":history,"oldest":oldest,"view":view});
        }
    }
    unreachable!()
}

fn main() {
    let args: Value = serde_json::from_reader(io::stdin().lock()).unwrap();
    let size = Size {
        cols: args["cols"].as_u64().unwrap() as usize,
        rows: args["rows"].as_u64().unwrap() as usize,
        history: args["history"].as_u64().unwrap() as usize,
    };
    for job in args["jobs"].as_array().unwrap() {
        let data = fs::read(job["file"].as_str().unwrap()).unwrap();
        let mut start = 0;
        let chunks: Vec<_> = job["ends"].as_array().unwrap().iter().map(|end| {
            let end = end.as_u64().unwrap() as usize;
            let chunk = &data[start..end];
            start = end;
            chunk
        }).collect();
        let result = match args["engine"].as_str().unwrap() {
            "Ghostty" => run::<Ghostty>(size, job, &chunks),
            "resume" => resume(size, job, &chunks),
            "Alacritty" => run::<Alacritty>(size, job, &chunks),
            "WezTerm" => run::<Terminal>(size, job, &chunks),
            _ => unreachable!(),
        };
        println!("{result}");
    }
}
