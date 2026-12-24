//! Latest-frame mailbox per pane. Full-frame senders swap buffers; partial paints
//! retain one canonical image and accumulate dirty rows between UI wakes.
use super::{HEIGHT, WIDTH};
use std::{
    io::{self, Read},
    process::ChildStdout,
    sync::{Arc, Mutex},
};

#[derive(Default)]
pub struct Frame {
    pub width: u32,
    backing: (u32, u32),
    rgba: Vec<u8>,
    pub lost: bool,
    // Retained surfaces accumulate damage even when the UI skips a wake.
    band: Option<std::ops::Range<u32>>,
}

impl Frame {
    pub fn present(&mut self, pixels: &rune_image::Pixels) {
        if let Some(y) = self.band.take() {
            pixels.update_rects(
                self.width,
                HEIGHT,
                &self.rgba,
                &[[0, y.start, self.width, y.end - y.start]],
            );
        } else {
            self.rgba = pixels.replace(self.backing.0, self.backing.1, std::mem::take(&mut self.rgba));
        }
        self.width = 0;
    }

    fn merge(
        &mut self,
        width: u32,
        y: std::ops::Range<u32>,
        bytes: &mut Vec<u8>,
    ) -> io::Result<()> {
        if y == (0..HEIGHT) {
            std::mem::swap(bytes, &mut self.rgba);
        } else {
            if self.rgba.len() != (width * HEIGHT * 4) as usize {
                return Err(io::ErrorKind::InvalidData.into());
            }
            let first = (y.start * width * 4) as usize;
            self.rgba[first..first + bytes.len()].copy_from_slice(bytes);
        }
        self.width = width;
        self.band = Some(match self.band.take() {
            Some(previous) => previous.start.min(y.start)..previous.end.max(y.end),
            None => y,
        });
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn skipped_wake_keeps_both_patches_and_the_gap_between_them() {
        let mut frame = Frame::default();
        frame
            .merge(1, 0..HEIGHT, &mut vec![1; HEIGHT as usize * 4])
            .unwrap();
        frame.present(&rune_image::Pixels::new());
        frame.merge(1, 6..7, &mut vec![3; 4]).unwrap();
        frame.merge(1, 4..5, &mut vec![2; 4]).unwrap();
        assert_eq!(frame.band, Some(4..7));
        assert_eq!(&frame.rgba[16..28], &[2, 2, 2, 2, 1, 1, 1, 1, 3, 3, 3, 3]);
        assert!(frame.merge(2, 0..1, &mut vec![4; 8]).is_err());
        frame
            .merge(2, 0..HEIGHT, &mut vec![5; HEIGHT as usize * 8])
            .unwrap();
        assert_eq!(frame.band, Some(0..HEIGHT));
        assert!(frame.rgba.iter().all(|&x| x == 5));
    }
}

pub type Mailbox = Arc<Mutex<[Frame; 2]>>;

pub fn listen(mut pipe: ChildStdout, frames: Mailbox, wake: impl Fn()) -> io::Result<()> {
    let mut next = Vec::new();
    let adaptive = std::env::var_os("TRIAL_ADAPTIVE").is_some();
    loop {
        let mut header = [0; 12];
        pipe.read_exact(&mut header)?;
        let mut words = header
            .chunks_exact(4)
            .map(|bytes| u32::from_le_bytes(bytes.try_into().unwrap()));
        let (tag, width, packed) = (
            words.next().unwrap(),
            words.next().unwrap(),
            words.next().unwrap(),
        );
        let index = tag & 0x7fff_ffff;
        let bands = tag != index;
        let (top, height) = (packed >> 16, packed & 0xffff);
        if index <= 1 && width == 0 && packed == 0 {
            frames.lock().unwrap()[index as usize].lost = true;
            wake();
            continue;
        }
        if index > 1
            || width == 0
            || height == 0
            || if adaptive {
                bands || top != 0 || width > 1600 || !(HEIGHT..=2 * HEIGHT).contains(&height)
            } else {
                width >= WIDTH || top + height > HEIGHT || (!bands && height != HEIGHT)
            }
        {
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
            if bands {
                slot.merge(width, top..top + height, &mut next)?;
            } else {
                slot.backing = (width, height);
                slot.width = (width * HEIGHT + height / 2) / height;
                std::mem::swap(&mut next, &mut slot.rgba);
            }
        }
        wake();
    }
}
