//! Latest-frame mailbox per pane. The reader owns the incoming buffer; the UI only swaps.
use super::{HEIGHT, WIDTH};
use std::{
    io::{self, Read},
    process::ChildStdout,
    sync::{Arc, Mutex},
};

#[derive(Default)]
pub struct Frame {
    pub width: u32,
    pub rgba: Vec<u8>,
    pub lost: bool,
}

pub type Mailbox = Arc<Mutex<[Frame; 2]>>;

pub fn listen(mut pipe: ChildStdout, frames: Mailbox, wake: impl Fn()) -> io::Result<()> {
    let mut next = Vec::new();
    loop {
        let mut header = [0; 12];
        pipe.read_exact(&mut header)?;
        let mut words = header
            .chunks_exact(4)
            .map(|bytes| u32::from_le_bytes(bytes.try_into().unwrap()));
        let (index, width, height) = (
            words.next().unwrap(),
            words.next().unwrap(),
            words.next().unwrap(),
        );
        if index <= 1 && width == 0 && height == 0 {
            frames.lock().unwrap()[index as usize].lost = true;
            wake();
            continue;
        }
        if index > 1 || width == 0 || width >= WIDTH || height != HEIGHT {
            return Err(io::ErrorKind::InvalidData.into());
        }
        next.resize((width * height * 4) as usize, 0);
        pipe.read_exact(&mut next)?;
        for pixel in next.chunks_exact_mut(4) {
            pixel.swap(0, 2);
        }
        {
            let mut slots = frames.lock().unwrap();
            let slot = &mut slots[index as usize];
            slot.width = width;
            std::mem::swap(&mut next, &mut slot.rgba);
        }
        wake();
    }
}
