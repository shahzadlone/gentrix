use super::*;
use gentrix_terminal::Image;

pub(super) enum Layer {
    Empty,
    Deferred,
    Omitted,
    Draw(Arc<Draw>),
}

pub(super) struct Draw {
    changed: Revision,
    generations: Vec<u64>,
    scene: ImageScene,
    bytes: usize,
}

fn placement(p: &Image<'_>, source: u8) -> ImagePlacement {
    ImagePlacement {
        source,
        x: p.x,
        y: p.y,
        w: p.w,
        h: p.h,
        sx: p.sx,
        sy: p.sy,
        sw: p.sw,
        sh: p.sh,
        layer: p.layer,
    }
}

impl Layer {
    pub fn bytes(&self) -> u32 {
        match self {
            Self::Draw(layer) => layer.bytes as u32,
            _ => 0,
        }
    }

    pub fn send(&self, base: Option<Revision>, pixels: bool) -> Option<ImageUpdate> {
        match self {
            Self::Empty => None,
            Self::Draw(layer) if pixels => {
                Some(if base.is_some_and(|frame| frame >= layer.changed) {
                    ImageUpdate::Reuse
                } else {
                    ImageUpdate::Draw(layer.scene.clone())
                })
            }
            _ => Some(ImageUpdate::Omitted),
        }
    }
}

impl Draw {
    fn source(&self, generation: u64) -> Option<&Raster> {
        self.generations
            .iter()
            .position(|&g| g == generation)
            .map(|i| &self.scene.sources[i])
    }

    fn matches(&self, cell: CellPixels, images: &[Image<'_>]) -> bool {
        let scene = &self.scene;
        scene.cell == cell
            && scene.placements.len() == images.len()
            && scene.placements.iter().zip(images).all(|(old, image)| {
                self.generations[usize::from(old.source)] == image.generation
                    && *old == placement(image, old.source)
            })
    }
}

// Native generations never repeat, even for replacement pixels under the
// same program image ID. Only visible placements in this render cut count.
fn collect(
    vt: &Terminal,
    frame: Revision,
    old: Option<&Arc<Draw>>,
    pixels: bool,
) -> Result<Layer, Refusal> {
    if !pixels && old.is_none() {
        // A zero limit stops on the first visible placement, before field
        // extraction or allocation. Unreadable graphics also merit a notice.
        return Ok(if vt.images(0).is_ok() {
            Layer::Empty
        } else {
            Layer::Deferred
        });
    }
    let images = vt
        .images(IMAGE_PLACEMENTS)
        .map_err(|_| Refusal::Unsupported)?;
    if images.is_empty() {
        return Ok(Layer::Empty);
    }
    let (width, height) = vt.image_cell();
    let cell = CellPixels { width, height };
    if let Some(layer) = old
        && layer.matches(cell, &images)
    {
        return Ok(Layer::Draw(layer.clone()));
    }
    if !pixels {
        return Ok(Layer::Deferred);
    }
    let mut scene = ImageScene {
        cell,
        sources: Vec::new(),
        placements: Vec::with_capacity(images.len()),
    };
    let mut generations = Vec::new();
    let mut total = 0;
    for image in images {
        let source = if let Some(index) = generations.iter().position(|&g| g == image.generation) {
            index
        } else {
            total += image.pixels.len();
            if total > IMAGE_BYTES || generations.len() == IMAGE_SOURCES {
                return Err(Refusal::Exhausted);
            }
            let raster = old
                .and_then(|layer| layer.source(image.generation))
                .cloned()
                .unwrap_or_else(|| Raster {
                    width: image.width,
                    height: image.height,
                    channels: image.channels,
                    pixels: Arc::new(image.pixels.to_vec()),
                });
            scene.sources.push(raster);
            generations.push(image.generation);
            generations.len() - 1
        };
        scene.placements.push(placement(&image, source as u8));
    }
    let bytes = scene.validate()?;
    Ok(Layer::Draw(Arc::new(Draw {
        changed: frame,
        generations,
        scene,
        bytes,
    })))
}

pub(super) fn read(
    vt: &Terminal,
    frame: Revision,
    previous: Option<&Layer>,
    pixels: bool,
) -> Layer {
    let old = match previous {
        Some(Layer::Draw(layer)) => Some(layer),
        _ => None,
    };
    // Refusing a layer cannot suppress or mix the surrounding text grid.
    collect(vt, frame, old, pixels).unwrap_or(Layer::Omitted)
}
