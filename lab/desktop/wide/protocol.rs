//! The selection lab sends a fixed viewport over private pipes, never paths.
use std::io::{self, BufRead, Write};

#[path = "../next/selection/bitmap.rs"]
mod bitmap;

#[derive(Clone, Debug, PartialEq)]
pub struct Page {
    pub selected: usize,
    pub lines: Vec<String>,
    pub image: Option<Vec<u8>>,
}

pub fn read(mut receive: impl FnMut(Page) -> bool) {
    let mut source = io::stdin().lock();
    let mut line = String::new();
    loop {
        line.clear();
        if !matches!(source.read_line(&mut line), Ok(n) if n > 0) {
            return;
        }
        let mut cells = line.trim_end_matches('\n').split('\t');
        let mut lines: Vec<_> = cells.by_ref().take(17).map(str::to_owned).collect();
        if lines.len() == 16 {
            lines.push(
                "↑↓  Select      PgUp / PgDn  Browse      V  Change view      Enter  Pin selection"
                    .into(),
            );
        }
        let selected = lines[0].parse().expect("selection index");
        assert!(selected < 12 && lines.len() == 17);
        let image = cells.next().and_then(bitmap::decode);
        if !receive(Page {
            selected,
            lines,
            image,
        }) {
            break;
        }
    }
}

pub fn send(command: &str) {
    let mut out = io::stdout().lock();
    writeln!(out, "{command}").unwrap();
    out.flush().unwrap();
}
