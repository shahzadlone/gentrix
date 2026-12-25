//! Isolate the nine Rust desks' shared stdin reader and stdout writer from GUI/SDK issues.
//! rustc --edition=2024 wire.rs; python smoke.py --packets | ./wire
#[path = "../../matrix/frame.rs"]
mod frame;

fn main() {
    let mut count = 0;
    frame::read(|f| {
        count += 1;
        let mut images = 0;
        for pane in [&f.left, &f.right] {
            if !pane.rgba.is_empty() {
                assert_eq!(&pane.rgba[..4], b"\r\n\x1a\xff");
                images += 1;
            }
        }
        frame::send(&format!("{} {} {}", f.status, f.split, images));
        true
    });
    assert_eq!(count, 4, "incomplete matrix smoke stream");
}
