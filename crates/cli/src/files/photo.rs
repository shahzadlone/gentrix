use super::{Engine, Refusal, STANDARD, Serialize};
use exif::{In, Reader, Tag, Value};
use std::time::{Duration, Instant};
use zune_jpeg::{
    JpegDecoder, JpegScale,
    errors::DecodeErrors,
    zune_core::{bytestream::ZCursor, colorspace::ColorSpace, options::DecoderOptions},
};

const MAX_AXIS: usize = 8192;
const MAX_PIXELS: usize = 16_000_000;
const MAX_SCANS: usize = 32;
const PREVIEW_AXIS: usize = 1600;

#[derive(Serialize)]
pub(super) struct Photo {
    source_width: usize,
    source_height: usize,
    orientation: u16,
    width: usize,
    height: usize,
    rgb: String,
}

pub(super) fn decode(input: &[u8]) -> Result<Photo, Refusal> {
    let start = Instant::now();
    let (source_width, source_height, orientation) = inspect(input)?;
    let longest = source_width.max(source_height);
    let scale = if longest <= PREVIEW_AXIS {
        None
    } else if longest <= 2 * PREVIEW_AXIS {
        Some(JpegScale::Half)
    } else if longest <= 4 * PREVIEW_AXIS {
        Some(JpegScale::Quarter)
    } else {
        Some(JpegScale::Eighth)
    };
    let divisor = scale.map_or(1, JpegScale::denominator);
    let w = source_width.div_ceil(divisor);
    let h = source_height.div_ceil(divisor);
    let options = DecoderOptions::new_safe()
        .set_use_unsafe(false)
        .set_strict_mode(true)
        .set_max_width(MAX_AXIS)
        .set_max_height(MAX_AXIS)
        .jpeg_set_max_scans(MAX_SCANS)
        .jpeg_set_max_metadata_size(0) // No ICC or extended XMP reassembly.
        .jpeg_set_out_colorspace(ColorSpace::RGB)
        .jpeg_set_scale(scale);
    let mut decoder = JpegDecoder::new_with_options(ZCursor::new(input), options);
    decoder.set_cancel(move || start.elapsed() >= Duration::from_secs(4));
    decoder.decode_headers().map_err(refusal)?;
    if decoder.dimensions() != Some((source_width, source_height))
        || decoder.output_dimensions() != Some((w, h))
        || decoder.output_colorspace() != Some(ColorSpace::RGB)
        || decoder.output_buffer_size() != Some(w * h * 3)
    {
        return Err(Refusal::Unsupported);
    }
    let mut pixels = vec![0; w * h * 3];
    decoder.decode_into(&mut pixels).map_err(refusal)?;
    drop(decoder);
    let (width, height) = if orientation >= 5 { (h, w) } else { (w, h) };
    Ok(Photo {
        source_width,
        source_height,
        orientation,
        width,
        height,
        rgb: encode(&mut pixels, width, height, orientation),
    })
}

fn refusal(error: DecodeErrors) -> Refusal {
    match error {
        DecodeErrors::Cancelled | DecodeErrors::LargeDimensions(_) => Refusal::Exhausted,
        _ => Refusal::Unsupported,
    }
}

// Walk the framing, not the entropy coding. Require exactly one frame and a real
// terminal EOI, not an EOI embedded in metadata or a second appended picture.
fn inspect(input: &[u8]) -> Result<(usize, usize, u16), Refusal> {
    let mut data = input
        .strip_prefix(b"\xff\xd8")
        .ok_or(Refusal::Unsupported)?;
    let mut dimensions = None;
    let mut orientation = None;
    let mut scans = 0;
    let mut in_scan = false;
    loop {
        if in_scan {
            let index = data
                .iter()
                .position(|&b| b == 0xff)
                .ok_or(Refusal::Unsupported)?;
            data = &data[index..];
        }
        data = data.strip_prefix(&[0xff]).ok_or(Refusal::Unsupported)?;
        while let Some(rest) = data.strip_prefix(&[0xff]) {
            data = rest;
        }
        let (&marker, rest) = data.split_first().ok_or(Refusal::Unsupported)?;
        data = rest;
        if in_scan && matches!(marker, 0 | 0xd0..=0xd7) {
            continue; // Stuffed 0xff or restart marker.
        }
        if marker == 0xd9 && data.is_empty() && scans != 0 {
            let (width, height) = dimensions.ok_or(Refusal::Unsupported)?;
            return Ok((width, height, orientation.unwrap_or(1)));
        }
        let (&size, body) = data.split_first_chunk::<2>().ok_or(Refusal::Unsupported)?;
        let len = usize::from(u16::from_be_bytes(size))
            .checked_sub(2)
            .ok_or(Refusal::Unsupported)?;
        let (body, rest) = body.split_at_checked(len).ok_or(Refusal::Unsupported)?;
        data = rest;
        in_scan = marker == 0xda;
        match marker {
            0xc0 | 0xc2 if dimensions.is_none() => {
                let &[8, h1, h2, w1, w2, 1 | 3, ..] = body else {
                    return Err(Refusal::Unsupported);
                };
                let w = usize::from(u16::from_be_bytes([w1, w2]));
                let h = usize::from(u16::from_be_bytes([h1, h2]));
                if w > MAX_AXIS || h > MAX_AXIS || w * h > MAX_PIXELS {
                    return Err(Refusal::Exhausted);
                }
                if w == 0 || h == 0 {
                    return Err(Refusal::Unsupported);
                }
                dimensions = Some((w, h));
            }
            0xda if dimensions.is_some() => {
                scans += 1;
                if scans > MAX_SCANS {
                    return Err(Refusal::Exhausted);
                }
            }
            0xe1 if body.starts_with(b"Exif") => {
                if orientation.is_some() {
                    return Err(Refusal::Unsupported);
                }
                let tiff = body.strip_prefix(b"Exif\0\0").ok_or(Refusal::Unsupported)?;
                orientation = Some(exif_orientation(tiff)?);
            }
            0xe2 if body.starts_with(b"MPF\0") => return Err(Refusal::Unsupported),
            0xc4 | 0xdb | 0xdd | 0xe0..=0xef | 0xfe => {}
            _ => return Err(Refusal::Unsupported),
        }
    }
}

fn exif_orientation(tiff: &[u8]) -> Result<u16, Refusal> {
    // A single APP1 bounds the TIFF to <64 KiB. Keep other values lazy: many
    // tags may alias the same large value. get_field alone hides duplicates.
    let metadata = Reader::new()
        .read_raw(tiff.to_vec())
        .map_err(|_| Refusal::Unsupported)?;
    let offset = *tiff[4..].first_chunk::<4>().ok_or(Refusal::Unsupported)?;
    let le = metadata.little_endian();
    let offset = if le {
        u32::from_le_bytes(offset)
    } else {
        u32::from_be_bytes(offset)
    } as usize;
    if offset < 8 {
        return Err(Refusal::Unsupported);
    }
    let Some(field) = metadata.get_field(Tag::Orientation, In::PRIMARY) else {
        return Ok(1);
    };
    let Value::Short(values) = &field.value else {
        return Err(Refusal::Unsupported);
    };
    let &[orientation @ 1..=8] = values.as_slice() else {
        return Err(Refusal::Unsupported);
    };
    let (&count, entries) = tiff
        .get(offset..)
        .and_then(<[u8]>::split_first_chunk::<2>)
        .ok_or(Refusal::Unsupported)?;
    let number = if le {
        u16::from_le_bytes
    } else {
        u16::from_be_bytes
    };
    if entries
        .as_chunks::<12>()
        .0
        .iter()
        .take(usize::from(number(count)))
        .filter(|entry| number([entry[0], entry[1]]) == Tag::Orientation.number())
        .nth(1)
        .is_some()
    {
        return Err(Refusal::Unsupported);
    }
    Ok(orientation)
}

// Transpose first for orientations 5–8, then reflect the output axes. Each
// packed RGB row ends on a base64 quantum, so only a column needs scratch.
fn encode(pixels: &mut [u8], width: usize, height: usize, orientation: u16) -> String {
    if orientation == 1 {
        return STANDARD.encode(pixels);
    }
    let mut rgb = String::with_capacity(width * height * 4);
    let mut column = Vec::new();
    let (pixels, _) = pixels.as_chunks_mut::<3>();
    for y in 0..height {
        let y = if matches!(orientation, 3 | 4 | 7 | 8) {
            height - 1 - y
        } else {
            y
        };
        let row = if orientation >= 5 {
            column.clear();
            column.extend(pixels[y..].iter().step_by(height).copied());
            column.as_mut_slice()
        } else {
            &mut pixels[y * width..][..width]
        };
        if matches!(orientation, 2 | 3 | 6 | 7) {
            row.reverse();
        }
        STANDARD.encode_string(row.as_flattened(), &mut rgb);
    }
    rgb
}
