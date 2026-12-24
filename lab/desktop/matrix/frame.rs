//! One trusted parent pipe per lab desktop. A frame owns its pixel buffers.
use std::io::{self, BufRead, Read, Write};

#[derive(Clone, Debug, PartialEq)]
pub struct Pane {
    pub title: String,
    pub lines: [String; 10],
    pub rgba: Vec<u8>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Frame {
    pub pulse: bool,
    pub split: u32,
    pub title: String,
    pub status: String,
    pub agents: [String; 4],
    pub left: Pane,
    pub right: Pane,
    pub terminal: String,
    pub rows: [String; 14],
}

fn packet(source: &mut impl BufRead, header: &mut String) -> Option<Frame> {
    header.clear();
    source.take(65536).read_line(header).ok()?;
    let mut fields = header.strip_suffix('\n')?.split('\t');
    let pulse = match fields.next()? {
        "0" => false,
        "1" => true,
        _ => return None,
    };
    let split: u32 = fields.next()?.parse().ok()?;
    if !(432..=688).contains(&split) || fields.clone().count() != 44 {
        return None;
    }
    let mut cell = || fields.next().unwrap().to_owned();
    let title = cell();
    let status = cell();
    let agents = std::array::from_fn(|_| cell());
    let mut pane = || Pane {
        title: cell(),
        lines: std::array::from_fn(|_| cell()),
        rgba: Vec::new(),
    };
    let mut left = pane();
    let mut right = pane();
    let terminal = cell();
    let rows = std::array::from_fn(|_| cell());
    let flags: u8 = fields.next()?.parse().ok()?;
    if flags > 3 {
        return None;
    }
    for (mask, width, dest) in [(1, split, &mut left), (2, 1120 - split, &mut right)] {
        if flags & mask != 0 {
            dest.rgba.resize(width as usize * 448 * 4, 0);
            source.read_exact(&mut dest.rgba).ok()?;
        }
    }
    Some(Frame {
        pulse,
        split,
        title,
        status,
        agents,
        left,
        right,
        terminal,
        rows,
    })
}

pub fn read(mut receive: impl FnMut(Frame) -> bool) {
    let mut source = io::stdin().lock();
    let mut header = String::new();
    while let Some(frame) = packet(&mut source, &mut header) {
        if !receive(frame) {
            break;
        }
    }
}

pub fn send(key: &str) {
    let mut output = io::stdout().lock();
    writeln!(output, "{key}").unwrap();
    output.flush().unwrap();
}
