//! Optional viewport.images: decoded pixels follow all row packets in
//! source order. No encoded files, guest paths or persistent texture IDs.
use super::*;
use std::sync::Arc;

pub const IMAGE_BYTES: usize = 2 << 20;
pub const IMAGE_SOURCES: usize = 16;
pub const IMAGE_PLACEMENTS: usize = 32;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "snake_case")]
pub enum ImageUpdate {
    /// Reuse only a complete image layer from this packet's exact row base.
    Reuse,
    /// The active image layer could not be represented. Never retain old pixels.
    Omitted,
    Draw(ImageScene),
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Raster {
    pub width: u32,
    pub height: u32,
    pub channels: u8,
    #[serde(skip)]
    pub pixels: Arc<Vec<u8>>,
}

impl Raster {
    pub fn bytes(&self) -> Result<usize, Refusal> {
        if !(1..=4096).contains(&self.width)
            || !(1..=4096).contains(&self.height)
            || !matches!(self.channels, 3 | 4)
        {
            return Err(Refusal::Invalid);
        }
        Ok((self.width * self.height * u32::from(self.channels)) as usize)
    }
}

record!(ImagePlacement {
    source: u8,
    x: i32,
    y: i32,
    w: u32,
    h: u32,
    sx: u32,
    sy: u32,
    sw: u32,
    sh: u32,
    layer: u8
});

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct ImageScene {
    pub cell: CellPixels,
    pub sources: Vec<Raster>,
    pub placements: Vec<ImagePlacement>,
}

impl ImageScene {
    /// Validate the complete allocation and every draw before reading bodies.
    pub fn validate(&self) -> Result<usize, Refusal> {
        if self.cell.width == 0
            || self.cell.height == 0
            || !(1..=IMAGE_SOURCES).contains(&self.sources.len())
            || !(1..=IMAGE_PLACEMENTS).contains(&self.placements.len())
        {
            return Err(Refusal::Invalid);
        }
        let mut bytes = 0;
        for image in &self.sources {
            bytes += image.bytes()?;
            if bytes > IMAGE_BYTES {
                return Err(Refusal::Exhausted);
            }
        }
        let mut used = 0u32;
        let mut layer = 0;
        for p in &self.placements {
            let image = self
                .sources
                .get(usize::from(p.source))
                .ok_or(Refusal::Invalid)?;
            if p.layer < layer
                || p.layer > 2
                || p.sw == 0
                || p.sh == 0
                || p.sx.checked_add(p.sw).is_none_or(|n| n > image.width)
                || p.sy.checked_add(p.sh).is_none_or(|n| n > image.height)
                || !(1..=1 << 20).contains(&p.w)
                || !(1..=1 << 20).contains(&p.h)
                || p.x.unsigned_abs() > 1 << 24
                || p.y.unsigned_abs() > 1 << 24
            {
                return Err(Refusal::Invalid);
            }
            layer = p.layer;
            used |= 1 << p.source;
        }
        if used != (1 << self.sources.len()) - 1 {
            return Err(Refusal::Invalid);
        }
        Ok(bytes)
    }
}
