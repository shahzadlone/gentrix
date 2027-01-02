"""Original test images encoded once with cjpeg -quality 95 -optimize -sample 1x1."""
import base64
import struct


# 96 × 64, red and green above blue and yellow, all channels either 0 or 255.
_QUADRANTS = base64.b64decode(b'''
/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAIBAQEBAQIBAQECAgICAgQDAgICAgUEBAMEBgUGBgYFBgYGBwkIBgcJ
BwYGCAsICQoKCgoKBggLDAsKDAkKCgr/2wBDAQICAgICAgUDAwUKBwYHCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoK
CgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgr/wAARCABAAGADAREAAhEBAxEB/8QAFwABAQEBAAAAAAAAAAAAAAAA
AAkKCP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/xAAXAQEBAQEAAAAAAAAAAAAAAAAACAoJ/8QAFBEBAAAAAAAAAAAA
AAAAAAAAAP/aAAwDAQACEQMRAD8A4vSm7+AAAAAKUJbYVwAAAAE11SN1AAAAAClCW2FcAAAABNdUjdQAAAAApQlt
hXAAAAATXVI3UAAAAAKUJbYVwAAAAEG20x1YAAAAAbFGANVAAAAADHW3+JXAAAAAbFGANVAAAAADHW3+JXAAAAAb
FGANVAAAAADHW3+JXAAAAAbFGANVAAAAAD//2Q==
''')
_GRAY = base64.b64decode(b'''
/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAIBAQEBAQIBAQECAgICAgQDAgICAgUEBAMEBgUGBgYFBgYGBwkIBgcJ
BwYGCAsICQoKCgoKBggLDAsKDAkKCgr/wAALCAAIAAgBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAAP/EABQQAQAA
AAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AP//Z
''')


def photo(orientation=6, *, endian='<', image=_QUADRANTS):
    """Insert an EXIF description and IFD0 orientation, or omit EXIF for None."""
    if orientation is None:
        return image
    description = b'private-photo-description\0'
    order = {'<': b'II', '>': b'MM'}[endian]
    # TIFF header, entry count, two entries and a null next-IFD pointer.
    offset = 8 + 2 + 2 * 12 + 4
    exif = (b'Exif\0\0' + order + struct.pack(endian + 'HIH', 42, 8, 2)
            + struct.pack(endian + 'HHII', 0x10e, 2, len(description), offset)
            + struct.pack(endian + 'HHIH2xI', 0x112, 3, 1, orientation, 0) + description)
    return image[:2] + b'\xff\xe1' + struct.pack('>H', len(exif) + 2) + exif + image[2:]


def gray_photo(width, height):
    """Repeat the neutral 8 × 8 block to make complete, compact limit cases."""
    start = _GRAY.index(b'\xff\xc0') + 5
    header = _GRAY[:start] + struct.pack('>HH', height, width) + _GRAY[start + 4:-3]
    # Zero DC delta and end-of-block each take one zero bit. Pad with ones.
    blocks = ((width + 7) // 8) * ((height + 7) // 8)
    full, tail = divmod(blocks, 4)
    padding = bytes([(1 << (8 - 2 * tail)) - 1]) if tail else b''
    return header + bytes(full) + padding + b'\xff\xd9'
