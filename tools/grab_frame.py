#!/usr/bin/env python3
"""Grab a single JPEG frame from an ESP32-CAM MJPEG stream.

Usage:
    python3 grab_frame.py [url] [output_path]
    python3 grab_frame.py http://192.168.0.207:81/stream /tmp/frame.jpg
    python3 grab_frame.py  # uses defaults above

Default boundary: --123456789000000000000987654321 (CameraWebServer default)
Override with ESP32_BOUNDARY env var if your firmware uses a different boundary.
"""

import os, socket, sys

URL = sys.argv[1] if len(sys.argv) > 1 else "http://192.168.0.207:81/stream"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/esp32_frame.jpg"
BOUNDARY = os.environ.get("ESP32_BOUNDARY", "--123456789000000000000987654321").encode()

# Parse host and port from URL
url = URL.replace("http://", "").replace("/stream", "")
host, _, port = (url + ":80").partition(":")
port = int(port) if port else 80

s = socket.socket()
s.settimeout(5)
s.connect((host, port))
s.send(b"GET /stream HTTP/1.0\r\n\r\n")

data = b""
while len(data) < 100_000:
    chunk = s.recv(4096)
    if not chunk:
        break
    data += chunk
    parts = data.split(b"--" + BOUNDARY)
    if len(parts) >= 3:
        # parts[1] is a full frame with HTTP headers
        frame = parts[1]
        jpg_start = frame.find(b"\xff\xd8")  # JPEG SOI marker
        if jpg_start >= 0:
            jpg_data = frame[jpg_start:]
            with open(OUT, "wb") as f:
                f.write(jpg_data)
            print(f"{OUT}: {len(jpg_data)} bytes")
        else:
            print("ERROR: No JPEG data found in frame", file=sys.stderr)
            sys.exit(1)
        break
s.close()
