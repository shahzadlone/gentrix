use super::{c_int, c_void, check, io, slice};
use gentrix_protocol::IMAGE_BYTES;
use png::{ColorType, Decoder, Limits, Transformations};
use std::{io::Cursor, sync::LazyLock};

// GhosttySysImage is a frozen part of the libghostty-vt ABI. The decoder
// must transfer exactly the allocation it requested, using the caller's
// allocator, not a Vec or an allocation from the desktop process.
#[repr(C)]
struct Image {
    width: u32,
    height: u32,
    data: *mut u8,
    len: usize,
}

type Decode =
    unsafe extern "C" fn(*mut c_void, *const c_void, *const u8, usize, *mut Image) -> bool;

unsafe extern "C" {
    fn gentrix_vt_init(decode: Decode) -> c_int;
    fn ghostty_alloc(allocator: *const c_void, len: usize) -> *mut u8;
    fn ghostty_free(allocator: *const c_void, ptr: *mut u8, len: usize);
}

pub(super) fn init() -> io::Result<()> {
    // SAFETY: every parser enters here before terminal creation. Ghostty's
    // process-global callback table must never change under a live parser.
    static INIT: LazyLock<c_int> = LazyLock::new(|| unsafe { gentrix_vt_init(decode) });
    check(*INIT)
}

unsafe extern "C" fn decode(
    _: *mut c_void,
    allocator: *const c_void,
    data: *const u8,
    size: usize,
    out: *mut Image,
) -> bool {
    if size == 0 || size > 4 << 20 {
        return false;
    }
    // SAFETY: Ghostty lends the complete in-memory payload until we return.
    let bytes = unsafe { slice::from_raw_parts(data, size) };
    let mut decoder = Decoder::new_with_limits(Cursor::new(bytes), Limits { bytes: 1 << 20 });
    decoder.set_ignore_text_chunk(true);
    decoder.set_ignore_iccp_chunk(true);
    decoder.ignore_checksums(false);
    decoder.set_transformations(Transformations::ALPHA | Transformations::STRIP_16);
    let Ok(header) = decoder.read_header_info() else {
        return false;
    };
    let (width, height) = (header.width, header.height);
    if width > 4096 || height > 4096 {
        return false;
    }
    let len = (width * height * 4) as usize;
    if len > IMAGE_BYTES {
        return false;
    }
    let Ok(mut reader) = decoder.read_info() else {
        return false;
    };
    if reader.info().animation_control.is_some() || reader.info().frame_control.is_some() {
        return false;
    }
    // SAFETY: the allocator is valid for this call only. Initialize the
    // buffer before lending it to the decoder, including for Adam7 passes.
    let pixels = unsafe { ghostty_alloc(allocator, len) };
    if pixels.is_null() {
        return false;
    }
    let buf = unsafe {
        pixels.write_bytes(0, len);
        slice::from_raw_parts_mut(pixels, len)
    };
    if reader.next_frame(buf).is_err() || reader.finish().is_err() {
        // SAFETY: failed images never reach storage. Return the full buffer.
        unsafe { ghostty_free(allocator, pixels, len) };
        return false;
    }
    // ALPHA expands palettes, RGB and transparency keys, but gray stays
    // gray+alpha. Expand backwards in the same buffer without a second frame.
    if reader.output_color_type().0 == ColorType::GrayscaleAlpha {
        for i in (0..len / 4).rev() {
            let (g, a) = (buf[2 * i], buf[2 * i + 1]);
            buf[4 * i..4 * i + 4].copy_from_slice(&[g, g, g, a]);
        }
    }
    // SAFETY: the exclusive output slot transfers ownership on success.
    unsafe {
        out.write(Image {
            width,
            height,
            data: pixels,
            len,
        });
    }
    true
}
