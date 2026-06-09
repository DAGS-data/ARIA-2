#!/usr/bin/env python3
"""
ARIA Pilot Tools — navigation, patrol, and vision commands for remote piloting.
Extends low-level motor/sensor RPC with higher-level mission capabilities.
Runs locally — all commands go via SSH to ARIA.

Usage:
  python3 pilot_tools.py report            # Full sensor + system + camera report
  python3 pilot_tools.py patrol room       # Run "room" patrol route
  python3 pilot_tools.py patrol perimeter  # Run "perimeter" circuit
  python3 pilot_tools.py explore [steps]   # Autonomous exploration
  python3 pilot_tools.py map               # Scan room, show obstacle map
  python3 pilot_tools.py path              # Find clearest path
  python3 pilot_tools.py cruise <seconds>  # Forward with obstacle detection
  python3 pilot_tools.py watch <dur> <int> # Camera watch sequence
  python3 pilot_tools.py snapshot          # Single camera frame
  python3 pilot_tools.py sensors           # Quick sensor readings
"""

import subprocess, time, os, sys, json

# ── Config ──────────────────────────────────────────────
ARIA_HOST = "192.168.0.190"
ARIA_USER = "arduino"
SSH_KEY = os.path.expanduser("~/.ssh/hermes_unoq")
BRIDGE_SOCK = "/run/arduino-router.sock"
CAM_IP = "192.168.0.207"

SSH_BASE = ["ssh", "-i", SSH_KEY, "-o", "ConnectTimeout=5", f"{ARIA_USER}@{ARIA_HOST}"]
RPC_CMD = f"arduino-router-cli -s {BRIDGE_SOCK}"


# ═══════════════════════════════════════════════════════
# LOW-LEVEL RPC
# ═══════════════════════════════════════════════════════

def _rpc(method, *args, timeout=8):
    arg_list = " ".join(str(a) for a in args) if args else ""
    cmd = SSH_BASE + [f"{RPC_CMD} {method} {arg_list}"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = r.stdout.strip()
        if "Got RPC response:" in out:
            val = out.split("Got RPC response:")[-1].strip()
            if ":" in val:
                val = val.split(":", 1)[-1]
            return float(val.strip())
    except:
        pass
    return None


def _ssh(cmd, timeout=10):
    """Run shell command on ARIA. String → bash -c, list → direct."""
    if isinstance(cmd, str):
        return subprocess.run(
            SSH_BASE + ["bash", "-c", cmd],
            capture_output=True, text=True, timeout=timeout
        ).stdout.strip()
    else:
        return subprocess.run(
            SSH_BASE + list(cmd),
            capture_output=True, text=True, timeout=timeout
        ).stdout.strip()


# ═══════════════════════════════════════════════════════
# MOTORS
# ═══════════════════════════════════════════════════════

MOTOR_RULES = """
🔴 RULE: Test ONE motor command at a time with STOP between each.
"""

def forward():  _rpc("forward")
def reverse():  _rpc("reverse")
def left():     _rpc("left")
def right():    _rpc("right")
def stop():     _rpc("stop")
def panic():    _rpc("panic")


# ═══════════════════════════════════════════════════════
# SENSORS
# ═══════════════════════════════════════════════════════

def temperature():
    v = _rpc("temperature")
    return round(v, 1) if v else None

def humidity():
    v = _rpc("humidity")
    return round(v, 1) if v else None

def light():
    v = _rpc("light")
    return round(v, 1) if v else None

def distance():
    v = _rpc("distance", timeout=6)
    return round(v, 1) if v and v < 400 else 999.0

def look(angle):
    _rpc("look", int(angle))


# ═══════════════════════════════════════════════════════
# CAMERA
# ═══════════════════════════════════════════════════════

def snapshot(output="/tmp/pilot_frame.jpg"):
    """Grab frame from ESP32-CAM via ARIA relay. Saves locally."""
    _ssh(
        f"python3 -c \""
        f"import socket; s=socket.socket(); s.settimeout(5); "
        f"s.connect(('{CAM_IP}',81)); "
        f"s.send(b'GET /stream HTTP/1.0\\r\\n\\r\\n'); "
        f"d=b''; "
        f"while len(d)<100000: "
        f" c=s.recv(4096); "
        f" if not c: break; "
        f" d+=c; p=d.split(b'--123456789000000000000987654321'); "
        f" if len(p)>=3: "
        f"  f=p[1]; j=f.find(b'\\xff\\xd8'); "
        f"  if j>=0: open('/tmp/pilot_cam.jpg','wb').write(f[j:]); print('OK'); break; "
        f"s.close()\""
    , timeout=12)
    subprocess.run(["scp", "-i", SSH_KEY, f"{ARIA_USER}@{ARIA_HOST}:/tmp/pilot_cam.jpg", output],
                   capture_output=True, timeout=8)
    return output if os.path.exists(output) else None


def watch_camera(duration=30, interval=2):
    """Watch camera for N seconds, frame every M seconds."""
    frames = []
    steps = duration // interval
    print(f"📷 Watching camera for {duration}s (frame every {interval}s, {steps} frames)")
    for i in range(steps):
        path = f"/tmp/pilot_watch_{i}.jpg"
        result = snapshot(path)
        if result:
            frames.append(result)
            print(f"  [{i+1}/{steps}] {path} ({os.path.getsize(result)//1024} KB)")
        else:
            print(f"  [{i+1}/{steps}] FAILED")
        if i < steps - 1:
            time.sleep(interval)
    return frames


# ═══════════════════════════════════════════════════════
# PATROL ROUTES
# ═══════════════════════════════════════════════════════

ROUTES = {
    "room": [
        ("forward", 2), ("left", 0.5), ("forward", 1),
        ("right", 0.5), ("forward", 2), ("reverse", 2), ("stop", 0),
    ],
    "perimeter": [
        ("forward", 3), ("left", 0.8), ("forward", 3),
        ("left", 0.8), ("forward", 3), ("left", 0.8),
        ("forward", 3), ("stop", 0),
    ],
    "zigzag": [
        ("forward", 1.5), ("left", 0.4), ("forward", 1.5),
        ("right", 0.4), ("forward", 1.5), ("left", 0.4),
        ("forward", 1.5), ("stop", 0),
    ],
}


def patrol(route_name):
    """Execute a named patrol route."""
    if route_name not in ROUTES:
        print(f"Unknown route: {route_name}")
        print(f"Available: {', '.join(ROUTES.keys())}")
        return

    route = ROUTES[route_name]
    print(f"🚗 Patrol: {route_name} ({len(route)} steps)")
    print("─" * 40)

    for i, (cmd, secs) in enumerate(route):
        print(f"  [{i+1}/{len(route)}] {cmd.upper():8s} {secs}s ...", end=" ", flush=True)

        if cmd == "forward": forward()
        elif cmd == "reverse": reverse()
        elif cmd == "left": left()
        elif cmd == "right": right()
        elif cmd == "stop": stop(); print("✓"); continue

        if secs > 0:
            time.sleep(secs)
            stop()
        print("✓")

    print("─" * 40)
    print("✅ Patrol complete")


def cruise(seconds, check_interval=2):
    """Drive forward with obstacle detection. Stops if <30cm."""
    print(f"🚗 Cruising {seconds}s (checking every {check_interval}s)")
    forward()
    elapsed = 0
    while elapsed < seconds:
        time.sleep(min(check_interval, seconds - elapsed))
        elapsed += check_interval
        d = distance()
        status = f"📏 {d}cm" if d < 400 else "📏 OPEN"
        print(f"  [{elapsed}s] {status}")
        if d < 30:
            print(f"⚠️  Obstacle at {d}cm — stopping!")
            stop()
            return False
    stop()
    print("✅ Cruise complete")
    return True


def explore_step():
    """One autonomous exploration step: scan, decide, move."""
    print("🔍 Exploring...")
    look(30);  time.sleep(0.3); left_dist = distance()
    look(90);  time.sleep(0.3); fwd_dist = distance()
    look(150); time.sleep(0.3); right_dist = distance()
    look(90)
    print(f"  Left: {left_dist}cm | Fwd: {fwd_dist}cm | Right: {right_dist}cm")

    if fwd_dist > 60:
        print("  → Clear ahead. Driving forward.")
        forward(); time.sleep(1.5); stop()
    elif left_dist > right_dist:
        print(f"  ← Turning left ({left_dist}cm clear)")
        left(); time.sleep(0.5); stop()
    else:
        print(f"  → Turning right ({right_dist}cm clear)")
        right(); time.sleep(0.5); stop()

    print("✅ Step complete")
    return {"left": left_dist, "forward": fwd_dist, "right": right_dist}


def explore(steps=5):
    """Autonomous exploration: N explore_step() iterations."""
    print(f"🤖 Autonomous Exploration ({steps} steps)")
    results = []
    for i in range(steps):
        print(f"\n── Step {i+1}/{steps} ──")
        r = explore_step()
        results.append(r)
        if i < steps - 1:
            time.sleep(0.5)
    return results


# ═══════════════════════════════════════════════════════
# ROOM MAPPING
# ═══════════════════════════════════════════════════════

def scan_room(start=10, end=170, step=20):
    """Sweep servo, take distance readings, print ASCII bar chart."""
    print(f"📡 Scanning {start}° → {end}° (step {step}°)")
    print("─" * 50)
    results = []
    for angle in range(start, end + 1, step):
        look(angle)
        time.sleep(0.4)
        d = distance()
        results.append({"angle": angle, "distance": d})
        if d >= 400:
            bar = "·" * 20
            label = "OPEN"
        else:
            bar = "█" * min(int(d / 20), 30)
            label = f"{d} cm"
        print(f"  {angle:>3}° {bar} {label}")
    look(90)
    print("─" * 50)
    return results


def find_path():
    """Scan and return direction with most clearance."""
    data = scan_room(step=30)
    best = max(data, key=lambda r: r["distance"])
    print(f"\n🎯 Best path: {best['angle']}° at {best['distance']} cm")
    look(best["angle"])
    return best


# ═══════════════════════════════════════════════════════
# FULL REPORT
# ═══════════════════════════════════════════════════════

def report():
    """Full status report: sensors + system + camera snapshot."""
    print("╔══════════════════════════════════╗")
    print("║       🤖 ARIA STATUS REPORT     ║")
    print("╚══════════════════════════════════╝\n")

    print("─── Sensors ───")
    t = temperature()
    time.sleep(1.5)  # DHT11 needs gap between reads
    h = humidity()
    l = light()
    d = distance()
    print(f"  🌡️  Temperature: {t}°C" if t else "  🌡️  Temperature: ⚠️ offline")
    print(f"  💧 Humidity:    {h}%" if h else "  💧 Humidity:    ⚠️ offline")
    print(f"  ☀️  Light:       {l}/1023" if l else "  ☀️  Light:       ⚠️ offline")
    print(f"  📏 Distance:    {d} cm" if d < 400 else "  📏 Distance:    OPEN")
    print()

    print("─── System ───")
    uptime = _ssh(["uptime", "-p"])
    mem_raw = _ssh(["free", "-m"])
    mem_line = [l for l in mem_raw.split("\n") if "Mem:" in l]
    mem = mem_line[0].split()[2] + "/" + mem_line[0].split()[1] + " MB" if mem_line else "?"
    disk_raw = _ssh(["df", "-h", "/"])
    disk_line = disk_raw.split("\n")[1] if "\n" in disk_raw else ""
    disk_parts = disk_line.split()
    disk = f"{disk_parts[3]} free of {disk_parts[1]}" if len(disk_parts) >= 4 else "?"
    print(f"  ⏱️  Uptime:  {uptime}")
    print(f"  💾 RAM:     {mem}")
    print(f"  💿 Disk:    {disk}")
    print()

    print("─── Camera ───")
    cam_path = snapshot()
    if cam_path:
        print(f"  📷 Snapshot: {cam_path} ({os.path.getsize(cam_path)//1024} KB)")
    else:
        print("  📷 Camera:   ⚠️ offline")
    print()
    print("─── Ready for commands ───")
    return cam_path


# ═══════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("ARIA Pilot Tools — commands:")
        print("  report            Full status report")
        print("  sensors           Quick sensor readings")
        print("  patrol <name>     Execute named route (room, perimeter, zigzag)")
        print("  cruise <seconds>  Forward with obstacle detection")
        print("  explore [steps]   Autonomous exploration (default 5)")
        print("  map               Scan room, obstacle map")
        print("  path              Find clearest direction")
        print("  watch <dur> <int> Camera watch sequence")
        print("  snapshot          Single camera frame")
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == "patrol" and len(sys.argv) > 2:
        patrol(sys.argv[2])
    elif cmd == "cruise" and len(sys.argv) > 2:
        cruise(float(sys.argv[2]))
    elif cmd == "explore":
        steps = int(sys.argv[2]) if len(sys.argv) > 2 else 5
        explore(steps)
    elif cmd in ("map", "scan"):
        scan_room()
    elif cmd == "path":
        find_path()
    elif cmd == "watch":
        dur = int(sys.argv[2]) if len(sys.argv) > 2 else 30
        ival = int(sys.argv[3]) if len(sys.argv) > 3 else 2
        watch_camera(dur, ival)
    elif cmd == "snapshot":
        path = snapshot()
        if path:
            print(f"📷 {path} ({os.path.getsize(path)//1024} KB)")
        else:
            print("⚠️ Camera offline")
    elif cmd == "report":
        report()
    elif cmd == "sensors":
        print(f"🌡️  {temperature()}°C  💧 {humidity()}%  ☀️ {light()}  📏 {distance()}cm")
    else:
        print(f"Unknown command: {cmd}")
