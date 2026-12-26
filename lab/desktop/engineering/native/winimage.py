"""An app-rendered Win32 window and its visible intersection are different evidence."""

import ctypes as c
from ctypes import wintypes as w
from PIL import Image, ImageChops, ImageGrab, ImageStat

u = c.WinDLL("user32", use_last_error=True)
g = c.WinDLL("gdi32", use_last_error=True)
for fn, result, args in (
    (u.PrintWindow, w.BOOL, (w.HWND, w.HDC, w.UINT)),
    (u.ClientToScreen, w.BOOL, (w.HWND, c.POINTER(w.POINT))),
    (u.GetForegroundWindow, w.HWND, ()),
    (g.CreateCompatibleDC, w.HDC, (w.HDC,)),
    (
        g.CreateDIBSection,
        w.HANDLE,
        (w.HDC, c.c_void_p, w.UINT, c.POINTER(c.c_void_p), w.HANDLE, w.DWORD),
    ),
    (g.SelectObject, w.HANDLE, (w.HDC, w.HANDLE)),
    (g.DeleteObject, w.BOOL, (w.HANDLE,)),
    (g.DeleteDC, w.BOOL, (w.HDC,)),
):
    fn.restype, fn.argtypes = result, args


def capture(hwnd, result):
    width, height = result["window"]
    screen = (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
    result["display"] = screen
    result.pop("overlap_mae", None)
    # Top-down, uncompressed 32-bit BI_RGB bitmap. No screen or clipboard data.
    header = (c.c_int32 * 10)(40, width, -height, 1 | (32 << 16))
    buffer = c.c_void_p()
    dc = g.CreateCompatibleDC(None)
    if not dc:
        raise c.WinError(c.get_last_error())
    try:
        bitmap = g.CreateDIBSection(dc, header, 0, c.byref(buffer), None, 0)
        if not bitmap:
            raise c.WinError(c.get_last_error())
        prev = g.SelectObject(dc, bitmap)
        try:
            # PW_CLIENTONLY | PW_RENDERFULLCONTENT, not a screen capture.
            if not u.PrintWindow(hwnd, dc, 3):
                return None
            g.GdiFlush()
            pixels = c.string_at(buffer.value, width * height * 4)
            image = Image.frombytes("RGB", (width, height), pixels, "raw", "BGRX")
        finally:
            g.SelectObject(dc, prev)
            g.DeleteObject(bitmap)
    finally:
        g.DeleteDC(dc)
    result["nonuniform"] = any(lo != hi for lo, hi in image.getextrema())
    if hwnd == u.GetForegroundWindow():
        point = w.POINT()
        if u.ClientToScreen(hwnd, c.byref(point)):
            box = (
                max(0, -point.x),
                max(0, -point.y),
                min(width, screen[0] - point.x),
                min(height, screen[1] - point.y),
            )
            if box[2] > box[0] and box[3] > box[1]:
                visible = ImageGrab.grab(window=hwnd).convert("RGB").crop(box)
                crop = image.crop(box)
                result["overlap"] = list(crop.size)
                result["overlap_mae"] = round(
                    max(ImageStat.Stat(ImageChops.difference(crop, visible)).mean), 3
                )
    return image
