"""Read back the active virtual X mode: requesting an output rate is not evidence."""

import json
import os
from Xlib import display

if os.environ["DISPLAY"] != os.environ["GENTRIX_PRIVATE_DISPLAY"]:
    raise ValueError("private display only")
connection = display.Display()
resources = connection.screen().root.xrandr_get_screen_resources_current()
active = {connection.xrandr_get_crtc_info(crtc, 0).mode for crtc in resources.crtcs}
(mode,) = [m for m in resources.modes if m.id in active]
print(
    json.dumps(
        dict(
            request_mhz=int(os.environ["GENTRIX_REFRESH_MHZ"]),
            dot_clock=mode.dot_clock,
            h_total=mode.h_total,
            v_total=mode.v_total,
            hz=round(mode.dot_clock / (mode.h_total * mode.v_total), 3)
            if mode.dot_clock and mode.h_total and mode.v_total
            else None,
        )
    )
)
connection.close()
