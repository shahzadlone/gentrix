use super::*;
use gentrix_terminal::Image;

pub(super) struct Layer {
    changed: Revision,
    generations: Vec<u64>,
    update: ImageUpdate,
    pub bytes: usize,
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
    pub fn send(&self, base: Option<Revision>) -> ImageUpdate {
        if base.is_some_and(|frame| frame >= self.changed)
            && matches!(self.update, ImageUpdate::Draw(_))
        {
            ImageUpdate::Reuse
        } else {
            self.update.clone()
        }
    }

    fn source(&self, generation: u64) -> Option<&Raster> {
        let ImageUpdate::Draw(scene) = &self.update else {
            return None;
        };
        self.generations
            .iter()
            .position(|&g| g == generation)
            .map(|i| &scene.sources[i])
    }

    fn matches(&self, cell: CellPixels, images: &[Image<'_>]) -> bool {
        let ImageUpdate::Draw(scene) = &self.update else {
            return false;
        };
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
    old: Option<&Arc<Layer>>,
) -> Result<Option<Arc<Layer>>, Refusal> {
    let images = vt
        .images(IMAGE_PLACEMENTS)
        .map_err(|_| Refusal::Unsupported)?;
    if images.is_empty() {
        return Ok(None);
    }
    let (width, height) = vt.image_cell();
    let cell = CellPixels { width, height };
    if let Some(layer) = old
        && layer.matches(cell, &images)
    {
        return Ok(Some(layer.clone()));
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
    Ok(Some(Arc::new(Layer {
        changed: frame,
        generations,
        update: ImageUpdate::Draw(scene),
        bytes,
    })))
}

pub(super) fn read(
    vt: &Terminal,
    frame: Revision,
    previous: Option<&Arc<Layer>>,
) -> Option<Arc<Layer>> {
    // Refusing a layer cannot suppress or mix the surrounding text grid.
    collect(vt, frame, previous).unwrap_or_else(|_| {
        Some(Arc::new(Layer {
            changed: frame,
            generations: Vec::new(),
            update: ImageUpdate::Omitted,
            bytes: 0,
        }))
    })
}
