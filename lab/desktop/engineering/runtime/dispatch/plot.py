"""A data plot, not a screenshot. Bars include CLI, tool and observer time."""

from ctypes import CDLL


def timeline(vt, folder, order, jobs):
    # Resolve the staged Pillow extension's shaper only in this observer.
    CDLL(vt / 'lib/libraqm.so.0')
    from PIL import Image, ImageDraw, ImageFont
    canvas = Image.new('RGB', (1200, 620), '#101c28')
    draw = ImageDraw.Draw(canvas)
    title = ImageFont.truetype('DejaVuSans-Bold.ttf', 32)
    label = ImageFont.truetype('DejaVuSans.ttf', 21)
    small = ImageFont.truetype('DejaVuSans.ttf', 18)
    bright, muted = '#f0f6fb', '#b2c6dc'
    waiting, busy, stop = '#718fc0', '#77e3c1', '#ffa879'
    draw.text((46, 31), 'Two permits, three spaces', bright, title)
    for x, name, color in [(48, 'Waiting', waiting), (241, 'Permit held', busy),
                           (477, 'Cancellation to release', stop)]:
        draw.rectangle((x, 97, x + 34, 111), color)
        draw.text((x + 48, 90), name, bright, label)
    draw.text((1152, 90), 'Elapsed seconds', muted, label, anchor='ra')

    duration = max(row['end'] for row in jobs.values())

    def pos(ms):
        return 116 + round(845 * ms / duration)

    for step in range(6):
        ms = duration * step / 5
        x = pos(ms)
        draw.line((x, 182, x, 535), '#304357', 1)
        draw.text((x, 146), f'{ms / 1000:.1f}', muted, small, anchor='ma')

    for i, job in enumerate(order):
        y = 204 + 51 * i
        row = jobs[job]
        draw.text((48, y), job, bright, label, anchor='lm')
        x, start, end = map(pos, (row['enqueued'], row['start'], row['end']))
        draw.rectangle((x, y - 10, start, y + 10), waiting)
        draw.rectangle((start, y - 10, end, y + 10), busy)
        if 'cancel' in row:
            draw.rectangle((pos(row['cancel']), y - 10, end, y + 10), stop)
        draw.text((1152, y), row['state'], stop if 'cancel' in row else muted, label, anchor='rm')
    draw.text((48, 562), 'Dispatched jobs only. Permit time includes submission, observation and any approval.', muted, label)
    canvas.save(folder / 'dispatch-timing.webp', lossless=True)
    return ['dispatch-timing', 'Measured from admission to release. C1 starts before the older B2 request; B1 holds its permit through cancellation.']
