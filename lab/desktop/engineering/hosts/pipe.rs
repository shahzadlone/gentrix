//! Private pipe to the workspace controller. Never publish a partial scene.
use std::io::{self, Read};

pub const W: u32 = 1344;
pub const H: u32 = 900;

pub fn read(mut accept: impl FnMut(Vec<u8>) -> bool) {
    let mut input = io::stdin().lock();
    loop {
        let mut pixels = vec![0; (W * H * 4) as usize];
        if input.read_exact(&mut pixels).is_err() || !accept(pixels) {
            break;
        }
    }
}

pub fn key(value: &str) {
    match value {
        "Enter" | "Return" | "enter" => println!("enter"),
        "Tab" | "tab" => println!("tab"),
        "ArrowLeft" | "Left" | "left" => println!("left"),
        "ArrowRight" | "Right" | "right" => println!("right"),
        "Backspace" | "backspace" => println!("backspace"),
        "F8" | "f8" => println!("f8"),
        "F9" | "f9" => println!("f9"),
        "space" | "Space" | " " => println!("space"),
        _ if value.len() == 1 && value.as_bytes()[0].is_ascii_graphic() => println!("text {value}"),
        _ => {}
    }
}

pub fn press(x: i32, y: i32) {
    println!("click {x} {y}");
}
