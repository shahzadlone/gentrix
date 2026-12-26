//! Private ordered lab stream. Full images delimit changes to the fixed pane geometry.
use std::io::{self, Read};

pub const W: u32 = 1344;
pub const H: u32 = 900;
pub const STRIP: [u32; 2] = [488, 32];
pub const ORIGINS: [[u32; 2]; 3] = [[0, 0], [280, 360], [820, 360]];

pub struct Frame {
    pub slot: usize,
    pub dims: [u32; 2],
    pub bytes: Vec<u8>,
}

pub fn read(mut accept: impl FnMut(Frame) -> bool) {
    let mut input = io::stdin().lock();
    let mut tag = [0];
    let mut initialized = false;
    while input.read_exact(&mut tag).is_ok() {
        let slot = usize::from(tag[0]);
        let dims = match slot {
            0 => [W, H],
            1 | 2 if initialized => STRIP,
            _ => panic!("missing base or unknown slot"),
        };
        let mut bytes = vec![0; (dims[0] * dims[1] * 4) as usize];
        input.read_exact(&mut bytes).expect("short update");
        if !accept(Frame { slot, dims, bytes }) {
            return;
        }
        initialized = true;
    }
}
