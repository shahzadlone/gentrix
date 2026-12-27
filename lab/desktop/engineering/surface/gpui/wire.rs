use gpui::{RenderImage, SharedString};
use image::{Frame, RgbaImage};
use std::{io::{self, BufRead, Write}, sync::Arc};

pub const WIDTH: u32 = 560;
pub const HEIGHT: u32 = 448;

pub enum Update {
    View { marker: u32, status: SharedString, text: String },
    Image(Arc<RenderImage>),
    Title(SharedString),
}

pub fn event(kind: &str, side: usize, data: impl std::fmt::Display) {
    let mut output = io::stdout().lock();
    writeln!(output, "{kind} {side} {data}").and_then(|_| output.flush()).unwrap();
}

fn line(input: &mut impl BufRead, value: &mut String) -> io::Result<()> {
    if input.read_line(value)? == 0 {
        return Err(io::ErrorKind::UnexpectedEof.into());
    }
    if value.ends_with('\n') {
        value.pop();
        if value.ends_with('\r') { value.pop(); }
    }
    Ok(())
}

fn receive(tx: async_channel::Sender<(usize, Update)>) -> io::Result<()> {
    let mut input = io::stdin().lock();
    let mut header = String::new();
    while !input.fill_buf()?.is_empty() {
        header.clear();
        line(&mut input, &mut header)?;
        let invalid = io::ErrorKind::InvalidData;
        let mut fields = header.splitn(3, ' ');
        let kind = fields.next().unwrap();
        let side = match fields.next() {
            Some("0") => 0,
            Some("1") => 1,
            _ => return Err(invalid.into()),
        };
        let update = match kind {
            "view" => {
                let mut params = fields.next().ok_or(invalid)?.splitn(4, ' ');
                let mut marker = 0;
                for _ in 0..3 {
                    let byte = params.next().ok_or(invalid)?.parse::<u8>().map_err(|_| invalid)?;
                    marker = (marker << 8) | u32::from(byte);
                }
                let status = params.next().ok_or(invalid)?.into();
                let mut text = String::with_capacity(640);
                for row in 0..10 {
                    if row != 0 { text.push('\n'); }
                    line(&mut input, &mut text)?;
                }
                Update::View { marker, status, text }
            }
            "image" => {
                let mut bytes = vec![0; (WIDTH * HEIGHT * 4) as usize];
                io::Read::read_exact(&mut input, &mut bytes)?;
                // GPUI's RenderImage expects BGRA pixels, despite the image crate type.
                for pixel in bytes.chunks_exact_mut(4) { pixel.swap(0, 2); }
                let image = RgbaImage::from_raw(WIDTH, HEIGHT, bytes).unwrap();
                Update::Image(Arc::new(RenderImage::new(vec![Frame::new(image)])))
            }
            "title" => Update::Title(fields.next().unwrap_or_default().into()),
            _ => return Err(invalid.into()),
        };
        if tx.send_blocking((side, update)).is_err() { break; }
    }
    Ok(())
}

pub fn updates() -> async_channel::Receiver<(usize, Update)> {
    let (tx, rx) = async_channel::bounded(2);
    std::thread::spawn(move || {
        if let Err(err) = receive(tx) { eprintln!("GPUI input: {err}"); }
    });
    rx
}
