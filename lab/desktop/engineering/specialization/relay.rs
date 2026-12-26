//! Compatibility cost: the presenter still consumes one complete image per update.
mod strip;
use std::io::{self, Write};
use strip::{H, ORIGINS, W};

fn main() {
    let mut output = io::stdout().lock();
    let mut scene = Vec::new();
    strip::read(|packet| {
        if packet.slot == 0 {
            scene = packet.bytes;
        } else {
            let [x, y] = ORIGINS[packet.slot];
            let [w, h] = packet.dims;
            assert!(x + w <= W && y + h <= H);
            let offset = ((y * W + x) * 4) as usize;
            for (dst, src) in scene[offset..]
                .chunks_mut(W as usize * 4)
                .zip(packet.bytes.chunks_exact(w as usize * 4))
            {
                dst[..src.len()].copy_from_slice(src);
            }
        }
        output.write_all(&scene).unwrap();
        output.flush().unwrap();
        true
    });
}
