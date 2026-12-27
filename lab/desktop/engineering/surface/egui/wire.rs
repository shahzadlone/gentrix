use eframe::egui::{Color32, ColorImage, Context, ViewportCommand};
use std::{
    fmt,
    io::{self, BufRead, Read, Write},
    sync::{Arc, Mutex},
};

pub const IMAGE: [usize; 2] = [560, 448];

#[derive(Default)]
pub struct View {
    pub marker: Color32,
    pub status: String,
    pub transcript: String,
}

// A view, a title and an image each replace only their own surface. Coalesce
// superseded updates without ever draining an unbounded queue on the UI thread.
#[derive(Default)]
pub struct Updates {
    pub view: Option<View>,
    pub title: Option<String>,
    pub image: Option<ColorImage>,
}

pub type Inbox = Arc<Mutex<[Updates; 2]>>;

pub fn listen(ctx: Context) -> Inbox {
    let inbox = Inbox::default();
    let sender = Arc::clone(&inbox);
    std::thread::spawn(move || {
        if let Err(error) = receive(&ctx, &sender) {
            eprintln!("Surface input: {error}");
        }
        ctx.send_viewport_cmd(ViewportCommand::Close);
    });
    inbox
}

fn receive(ctx: &Context, pending: &Inbox) -> io::Result<()> {
    let mut input = io::stdin().lock();
    let mut header = String::new();
    // A new identity belongs to the next image, never the preceding profile.
    // Publish both under one lock and wake the renderer only after the upload.
    let mut titles = [None, None];
    let invalid = || io::Error::new(io::ErrorKind::InvalidData, "invalid surface command");
    loop {
        header.clear();
        if input.read_line(&mut header)? == 0 {
            return Ok(());
        }
        let mut fields = header.strip_suffix('\n').ok_or_else(invalid)?.splitn(3, ' ');
        let command = fields.next().unwrap();
        let side = match fields.next() {
            Some("0") => 0,
            Some("1") => 1,
            _ => return Err(invalid()),
        };
        match command {
            "view" => {
                let mut params = fields.next().ok_or_else(invalid)?.splitn(4, ' ');
                let mut channel = || params.next().and_then(|s| s.parse().ok()).ok_or_else(invalid);
                let marker = Color32::from_rgb(channel()?, channel()?, channel()?);
                let status = params.next().unwrap_or_default().to_owned();
                let mut transcript = String::new();
                for _ in 0..10 {
                    if input.read_line(&mut transcript)? == 0 {
                        return Err(io::ErrorKind::UnexpectedEof.into());
                    }
                }
                transcript.pop(); // keep the nine separators, including any empty rows
                pending.lock().unwrap()[side].view = Some(View { marker, status, transcript });
            }
            "title" => {
                titles[side] = Some(fields.next().unwrap_or_default().to_owned());
                continue;
            }
            "image" => {
                // The wire guarantees opaque RGBA; no premultiplication or staging copy.
                let mut image = ColorImage::filled(IMAGE, Color32::TRANSPARENT);
                input.read_exact(image.as_raw_mut())?;
                let mut updates = pending.lock().unwrap();
                if let Some(title) = titles[side].take() {
                    updates[side].title = Some(title);
                }
                updates[side].image = Some(image);
            }
            _ => return Err(invalid()),
        }
        ctx.request_repaint();
    }
}

pub fn emit(event: fmt::Arguments<'_>) {
    let mut out = io::stdout().lock();
    writeln!(out, "{event}").and_then(|_| out.flush()).expect("surface output");
}
