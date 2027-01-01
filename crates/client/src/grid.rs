use super::*;
use std::sync::Arc;

/// A complete cut, never a partially applied transfer. Mailboxes may replace
/// older grids safely; unchanged rows share their allocation with the reader.
#[derive(Clone)]
pub struct Grid {
    pub target: Target,
    pub frame: Revision,
    /// Most recent full transfer on this reader, including the initial cut.
    pub full_frame: Revision,
    pub geometry: Revision,
    pub parsed: Revision,
    pub size: Size,
    pub modes: DisplayModes,
    pub title: Option<String>,
    pub mouse: Option<MouseRoute>,
    pub canonical_echo: bool,
    pub images: Option<Arc<ImageUpdate>>,
    pub cursor: Option<Caret>,
    pub finished: bool,
    pub rows: Vec<Arc<DisplayRow>>,
}

impl Grid {
    fn apply(packet: Viewport, previous: Option<&Self>) -> Result<Self, Refusal> {
        packet.validate()?;
        if packet.lengths.len() != packet.packets.len() {
            return Err(Refusal::Invalid);
        }
        if let Some(old) = previous
            && (old.target != packet.target
                || old.frame > packet.frame
                || old.geometry > packet.geometry
                || old.parsed > packet.parsed)
        {
            return Err(Refusal::Stale);
        }
        let (mut rows, full_frame) = match packet.base {
            Some(base) => {
                let old = previous.ok_or(Refusal::Gap)?;
                if old.frame != base
                    || old.geometry != packet.geometry
                    || old.size != packet.size
                    || old.modes.alternate != packet.modes.alternate
                {
                    return Err(Refusal::Gap);
                }
                (old.rows.clone(), old.full_frame)
            }
            None => (Vec::with_capacity(packet.size.rows.into()), packet.frame),
        };
        let images = match packet.images {
            Some(ImageUpdate::Reuse) => {
                let layer = previous
                    .and_then(|old| old.images.as_ref())
                    .ok_or(Refusal::Gap)?;
                if !matches!(layer.as_ref(), ImageUpdate::Draw(_)) {
                    return Err(Refusal::Gap);
                }
                Some(layer.clone())
            }
            Some(ImageUpdate::Draw(scene)) => {
                for source in &scene.sources {
                    if source.pixels.len() != source.bytes()? {
                        return Err(Refusal::Invalid);
                    }
                }
                Some(Arc::new(ImageUpdate::Draw(scene)))
            }
            Some(ImageUpdate::Omitted) => Some(
                previous
                    .and_then(|old| old.images.as_ref())
                    .filter(|layer| matches!(layer.as_ref(), ImageUpdate::Omitted))
                    .cloned()
                    .unwrap_or_else(|| Arc::new(ImageUpdate::Omitted)),
            ),
            None => None,
        };
        let mut last = None;
        for (body, length) in packet.packets.iter().zip(packet.lengths) {
            if body.len() != length as usize {
                return Err(Refusal::Invalid);
            }
            let (y, row) = decode_row(body, packet.size, packet.frame, packet.mapped)?;
            if last.is_some_and(|n| y <= n) {
                return Err(Refusal::Invalid);
            }
            last = Some(y);
            if packet.base.is_some() {
                rows[usize::from(y)] = Arc::new(row);
            } else {
                if usize::from(y) != rows.len() {
                    return Err(Refusal::Gap);
                }
                rows.push(Arc::new(row));
            }
        }
        if let Some(c) = packet.cursor
            && c.utf16 != 0
            && rows[usize::from(c.row)]
                .text
                .encode_utf16()
                .nth(c.utf16 as usize - 1)
                .is_none_or(|u| (0xd800..=0xdbff).contains(&u))
        {
            return Err(Refusal::Invalid);
        }
        Ok(Self {
            target: packet.target,
            frame: packet.frame,
            full_frame,
            geometry: packet.geometry,
            parsed: packet.parsed,
            size: packet.size,
            modes: packet.modes,
            title: packet.title,
            mouse: packet.mouse,
            canonical_echo: packet.canonical_echo,
            images,
            cursor: packet.cursor,
            finished: packet.finished,
            rows,
        })
    }
}

impl Client {
    pub fn viewport(
        &mut self,
        target: Target,
        previous: Option<&Grid>,
    ) -> io::Result<Option<Grid>> {
        let after = previous.map(|grid| grid.frame);
        self.read_grid(Action::Viewport { target, after }, target, previous)
    }

    /// Live observers only. Bounded callers such as wait-output keep their
    /// deadline. An older host still supplies five-second viewport reads.
    pub fn follow(&mut self, target: Target, previous: Option<&Grid>) -> io::Result<Option<Grid>> {
        if let Some(grid) = previous
            && self.supports("viewport.follow")
        {
            self.read_grid(
                Action::Follow {
                    target,
                    after: grid.frame,
                },
                target,
                previous,
            )
        } else {
            self.viewport(target, previous)
        }
    }

    fn read_grid(
        &mut self,
        action: Action,
        target: Target,
        previous: Option<&Grid>,
    ) -> io::Result<Option<Grid>> {
        match self.checked(action)? {
            Outcome::Unchanged {} if previous.is_some() => Ok(None),
            Outcome::Viewport(packet) if packet.target == target => {
                Grid::apply(*packet, previous).map(Some).map_err(|e| {
                    io::Error::new(io::ErrorKind::InvalidData, format!("viewport: {e:?}"))
                })
            }
            _ => Err(unexpected()),
        }
    }
}
