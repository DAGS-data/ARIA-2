"""
ARIA Robot Tools v2 — Python API for the Arduino UNO Q robot.
Communicates via SSH to arduino-router-cli on the ARIA.
"""

import subprocess
import time
import os

# --- Configuration ---
ARIA_HOST = "192.168.0.190"
ARIA_USER = "arduino"
SSH_KEY = os.path.expanduser("~/.ssh/hermes_unoq")
BRIDGE_SOCK = "/run/arduino-router.sock"

SSH_BASE = ["ssh", "-i", SSH_KEY, "-o", "ConnectTimeout=5",
            f"{ARIA_USER}@{ARIA_HOST}"]


def _rpc(method, *args):
    """Call an RPC method on the ARIA bridge. Returns the response value."""
    arg_list = " ".join(str(float(a)) if isinstance(a, (int, float)) else str(a) for a in args) if args else ""
    cmd = SSH_BASE + [f"arduino-router-cli -s {BRIDGE_SOCK} {method} {arg_list}"]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
    out = result.stdout.strip()
    if "Got RPC response:" in out:
        val = out.split("Got RPC response:")[-1].strip()
        if ":" in val:
            val = val.split(":", 1)[-1]
        return val
    return out


# ==================== MOTORS ====================

def forward():
    """Drive forward. Call stop() to halt."""
    _rpc("forward")

def reverse():
    """Drive backward. Call stop() to halt."""
    _rpc("reverse")

def left():
    """Pivot turn left."""
    _rpc("left")

def right():
    """Pivot turn right."""
    _rpc("right")

def stop():
    """Stop all motors immediately."""
    _rpc("stop")

def panic():
    """Emergency stop — cuts power to motors."""
    _rpc("panic")


# ==================== SENSORS ====================

def distance():
    """Get ultrasonic distance in cm (refreshed every 200ms)."""
    try: return float(_rpc("distance").strip())
    except: return -1

def light():
    """Get light sensor reading (0-1023)."""
    try: return float(_rpc("light").strip())
    except: return -1

def look(angle):
    """Pan servo to angle (0-180). Non-blocking — use with scan()."""
    _rpc("look", angle)


def temperature():
    """Get temperature in Celsius."""
    try: return float(_rpc("temperature").strip())
    except: return -1

def humidity():
    """Get relative humidity in %."""
    try: return float(_rpc("humidity").strip())
    except: return -1


# ==================== CAMERA ====================

CAM_IP = "192.168.0.207"

def snapshot(output_path="/tmp/aria_frame.jpg"):
    """Grab a still frame from the ESP32-CAM MJPEG stream and save locally.

    Requires grab_frame.py on ARIA (auto-deployed on first call).
    """
    # Deploy grabber script if not present
    subprocess.run(
        SSH_BASE + ["test -f /home/arduino/grab_frame.py || "
                    f"echo 'import socket,sys;s=socket.socket();s.settimeout(5);"
                    f"s.connect((\"{CAM_IP}\",81));s.send(b\"GET /stream HTTP/1.0\\r\\n\\r\\n\");"
                    f"d=b\"\";"
                    f"while len(d)<100000:"
                    f" c=s.recv(4096);"
                    f" if not c:break;"
                    f" d+=c;p=d.split(b\"--123456789000000000000987654321\");"
                    f" if len(p)>=3:"
                    f"  f=p[1];j=f.find(b\"\\xff\\xd8\");"
                    f"  if j>=0:out=sys.argv[1] if len(sys.argv)>1 else \"/tmp/esp32_frame.jpg\";"
                    f"  open(out,\"wb\").write(f[j:]);print(f\"OK {{len(f[j:])}}b -> {{out}}\");break;"
                    f"s.close()' > /home/arduino/grab_frame.py"],
        capture_output=True, timeout=5
    )
    subprocess.run(
        SSH_BASE + ["python3", "/home/arduino/grab_frame.py", "/tmp/esp32_frame.jpg"],
        capture_output=True, timeout=10
    )
    subprocess.run(
        ["scp", "-i", SSH_KEY, f"{ARIA_USER}@{ARIA_HOST}:/tmp/esp32_frame.jpg", output_path],
        capture_output=True, timeout=5
    )
    return output_path


# ==================== SCANNER ====================

def scan(start=10, end=170, step=20, settle=0.5):
    """
    Sweep servo and take distance readings.
    Returns list of {angle, distance, label} dicts.
    """
    results = []
    for angle in range(start, end + 1, step):
        look(angle)
        time.sleep(settle)
        d = round(distance(), 1)
        label = "OPEN" if d >= 400 else f"{d} cm"
        results.append({"angle": angle, "distance": d, "label": label})
        bar = "█" * min(int(d / 10), 20) if d < 400 else "·" * 20
        print(f"  {angle:>3}° {bar} {label}")
    look(90)
    return results


# ==================== COMPOSITE ====================

def move(direction, seconds):
    """Move in a direction for N seconds, then stop."""
    actions = {"forward": forward, "reverse": reverse,
               "left": left, "right": right}
    actions[direction]()
    time.sleep(seconds)
    stop()


# ==================== CLI ====================

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Commands: forward, reverse, left, right, stop, panic, distance, light, scan, look <angle>, move <dir> <sec>, snapshot [path], temperature, humidity")
        sys.exit(1)

    cmd = sys.argv[1]
    if   cmd == "forward":  forward()
    elif cmd == "reverse":  reverse()
    elif cmd == "left":     left()
    elif cmd == "right":    right()
    elif cmd == "stop":     stop()
    elif cmd == "panic":    panic()
    elif cmd == "distance": print(f"{distance()} cm")
    elif cmd == "light":    print(f"Light: {light()}")
    elif cmd == "look":     look(int(sys.argv[2]))
    elif cmd == "scan":
        step = int(sys.argv[2]) if len(sys.argv) > 2 else 20
        settle = float(sys.argv[3]) if len(sys.argv) > 3 else 0.5
        results = scan(step=step, settle=settle)
    elif cmd == "snapshot":
        path = sys.argv[2] if len(sys.argv) > 2 else "/tmp/aria_frame.jpg"
        print(f"Saved: {snapshot(path)}")
    elif cmd == "move":
        move(sys.argv[2], float(sys.argv[3]))
    elif cmd == "temperature": print(f"{temperature()} °C")
    elif cmd == "humidity": print(f"{humidity()} %")
    else:
        print(f"Unknown: {cmd}")
