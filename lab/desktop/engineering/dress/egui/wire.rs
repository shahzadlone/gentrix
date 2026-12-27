use eframe::egui::{Color32, ColorImage, Context, ViewportCommand, Pos2, pos2};
use std::{
    fmt,
    io::{self, BufRead, Read, Write},
    sync::{Arc, Mutex},
};

#[derive(Default)]
pub struct View {
    pub marker: Color32,
    pub status: String,
    pub transcript: String,
}

#[derive(Default)]
pub struct Motion {
    pub clock: u8,
    pub pointer: Pos2,
    pub dock: i8,
    pub parking: u16,
    pub animate: bool,
}

// The controller sends absolute states, not deltas. Preserve the latest update
// for each independent surface even if several arrive during one paint.
#[derive(Default)]
pub struct Updates {
    pub motion: Option<Motion>,
    pub views: [Option<View>; 2],
    pub images: [Option<ColorImage>; 2],
}

pub type Inbox = Arc<Mutex<Updates>>;

pub fn listen(ctx: Context) -> Inbox {
    let inbox = Inbox::default();
    let sender = Arc::clone(&inbox);
    std::thread::spawn(move || {
        if let Err(error) = receive(&ctx, &sender) {
            eprintln!("Workspace input: {error}");
        }
        ctx.send_viewport_cmd(ViewportCommand::Close);
    });
    inbox
}

fn receive(ctx: &Context, pending: &Inbox) -> io::Result<()> {
    let mut input = io::stdin().lock();
    let mut header = String::new();
    let invalid = || io::Error::new(io::ErrorKind::InvalidData, "invalid workspace command");
    loop {
        header.clear();
        if input.read_line(&mut header)? == 0 {
            return Ok(());
        }
        let line = header.strip_suffix('\n').ok_or_else(invalid)?;
        let (command, args) = line.split_once(' ').ok_or_else(invalid)?;
        if command == "frame" {
            let mut fields = args.split(' ');
            let mut next = || fields.next().ok_or_else(invalid);
            let motion = Motion {
                clock: next()?.parse().map_err(|_| invalid())?,
                pointer: pos2(next()?.parse().map_err(|_| invalid())?, next()?.parse().map_err(|_| invalid())?),
                dock: next()?.parse().map_err(|_| invalid())?,
                parking: next()?.parse().map_err(|_| invalid())?,
                animate: next()? == "1",
            };
            pending.lock().unwrap().motion = Some(motion);
        } else {
            let mut fields = args.splitn(5, ' ');
            let side = match fields.next() {
                Some("0") => 0,
                Some("1") => 1,
                _ => return Err(invalid()),
            };
            match command {
                "view" => {
                    let mut channel = || fields.next().and_then(|s| s.parse().ok()).ok_or_else(invalid);
                    let marker = Color32::from_rgb(channel()?, channel()?, channel()?);
                    let status = fields.next().unwrap_or_default().to_owned();
                    let mut transcript = String::new();
                    for _ in 0..10 {
                        if input.read_line(&mut transcript)? == 0 {
                            return Err(io::ErrorKind::UnexpectedEof.into());
                        }
                    }
                    transcript.pop();
                    pending.lock().unwrap().views[side] = Some(View { marker, status, transcript });
                }
                "image" => {
                    let mut image = ColorImage::filled([560, 448], Color32::TRANSPARENT);
                    input.read_exact(image.as_raw_mut())?;
                    pending.lock().unwrap().images[side] = Some(image);
                }
                _ => return Err(invalid()),
            }
        }
        ctx.request_repaint();
    }
}

pub fn emit(event: fmt::Arguments<'_>) {
    let mut out = io::stdout().lock();
    writeln!(out, "{event}").and_then(|_| out.flush()).expect("workspace output");
}
