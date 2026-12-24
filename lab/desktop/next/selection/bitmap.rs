//! Optional, fixed-size opaque RGBA thumbnail. No path, URI or file decoder.
pub const WIDTH: u32 = 320;
pub const HEIGHT: u32 = 400;

pub fn decode(data: &str) -> Option<Vec<u8>> {
    if data.len() != (WIDTH * HEIGHT * 8) as usize || !data.is_ascii() {
        return None;
    }
    (0..data.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&data[i..i + 2], 16).ok())
        .collect()
}
