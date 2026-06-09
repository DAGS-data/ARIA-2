#!/usr/bin/env python3
"""
Radar chart generator for ARIA ultrasonic scan data.
Creates a PNG polar chart showing distance readings at each angle.

Usage:
  python3 radar_chart.py "10:15.5,30:13.8,50:70.7,70:96.6,90:22.4,110:22.4,130:334.5,150:362.1,170:363.8"
  python3 radar_chart.py 10:15.5 30:13.8 50:70.7 ...   # space-separated pairs
  python3 radar_chart.py                                   # uses hardcoded example data
"""

import struct, zlib, math, sys

W, H = 700, 700
CX, CY = 350, 390  # ARIA center position (shifted down for title room)

BG = (10, 10, 26)
RING_COLOR = (50, 50, 60)
AXIS_COLOR = (40, 40, 50)
ARIA_BODY = (45, 90, 175)
ARIA_GLOW = (68, 170, 255)


def parse_data(args):
    """Parse 'angle:distance' pairs from CLI args or comma-separated string."""
    pairs = []
    for arg in args:
        for part in arg.split(","):
            part = part.strip()
            if ":" in part:
                a, d = part.split(":")
                pairs.append((float(a), float(d)))
    if not pairs:
        # Example data if none provided
        pairs = [
            (10, 15.5), (30, 13.8), (50, 70.7), (70, 96.6),
            (90, 22.4), (110, 22.4), (130, 334.5), (150, 362.1), (170, 363.8),
        ]
    return pairs


def create_png(data, output_path="radar_chart.png"):
    pixels = bytearray(W * H * 3)
    for i in range(0, len(pixels), 3):
        pixels[i], pixels[i + 1], pixels[i + 2] = BG[0], BG[1], BG[2]

    def set_px(x, y, r, g, b):
        if 0 <= x < W and 0 <= y < H:
            idx = (y * W + x) * 3
            pixels[idx], pixels[idx + 1], pixels[idx + 2] = r, g, b

    def circle(cx, cy, radius, r, g, b):
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if dx * dx + dy * dy <= radius * radius:
                    set_px(cx + dx, cy + dy, r, g, b)

    def line(x1, y1, x2, y2, r, g, b):
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        sx = 1 if x1 < x2 else -1
        sy = 1 if y1 < y2 else -1
        err = dx - dy
        while True:
            set_px(x1, y1, r, g, b)
            if x1 == x2 and y2 == y2:
                break
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                x1 += sx
            if e2 < dx:
                err += dx
                y1 += sy

    # Draw distance rings (100, 200, 300 cm)
    for radius in [100, 200, 300]:
        for angle in range(0, 360, 2):
            rad = math.radians(angle - 90)
            x = int(CX + radius * math.cos(rad))
            y = int(CY + radius * math.sin(rad))
            set_px(x, y, *RING_COLOR)

    # Draw axis lines every 45°
    for angle in [0, 45, 90, 135, 180, 225, 270, 315]:
        rad = math.radians(angle - 90)
        ex = int(CX + 320 * math.cos(rad))
        ey = int(CY + 320 * math.sin(rad))
        line(CX, CY, ex, ey, *AXIS_COLOR)

    # Draw ARIA robot
    circle(CX, CY, 14, *ARIA_BODY)
    circle(CX, CY, 8, *ARIA_GLOW)
    for t in range(-6, 7):
        y_off = -16 + abs(t) // 2
        set_px(CX + t, CY + y_off, *ARIA_GLOW)

    # Plot data points
    max_dist = max(d for _, d in data)
    for angle, dist in data:
        rad = math.radians(angle - 90)
        px = int(CX + dist * math.cos(rad))
        py = int(CY + dist * math.sin(rad))

        # Color by distance relative to max
        ratio = dist / max(max_dist, 1)
        if dist < 20:
            cr, cg, cb = 255, 80, 80
        elif dist < 50:
            cr, cg, cb = 255, 200, 50
        elif dist < 300:
            cr, cg, cb = 80, 200, 100
        else:
            cr, cg, cb = 70, 140, 255

        # Ray from center
        line(CX, CY, px, py, cr // 3, cg // 3, cb // 3)
        # Point dot
        dot_size = 5 if dist < 300 else 7
        circle(px, py, dot_size, cr, cg, cb)

    # Encode PNG
    raw = b""
    for y in range(H):
        raw += b"\x00"
        raw += bytes(pixels[(y * W * 3) : ((y + 1) * W * 3)])

    def chunk(ctype, cdata):
        c = ctype + cdata
        return struct.pack(">I", len(cdata)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw))
    png += chunk(b"IEND", b"")

    with open(output_path, "wb") as f:
        f.write(png)
    return len(png)


if __name__ == "__main__":
    data = parse_data(sys.argv[1:])
    size = create_png(data, "/tmp/aria_scan.png")
    print(f"Radar chart saved: /tmp/aria_scan.png ({size} bytes, {len(data)} points)")
