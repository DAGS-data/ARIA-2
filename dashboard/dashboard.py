#!/usr/bin/env python3
"""
ARIA Sensor Dashboard v3 — real-time sensor monitoring web UI.
Runs on ARIA (Arduino UNO Q). No pip dependencies needed.

v3: Live ESP32-CAM stream, distance sensor removed, 1-hour poll interval.

Usage:
  python3 dashboard.py              # Start on port 8080
  python3 dashboard.py --port 9000  # Custom port

Open http://192.168.0.190:8080 in your browser.

v2: Threaded server, cached readings, timeout-resilient (won't hang on dead sensors).
"""

import http.server
import json
import sqlite3
import subprocess
import threading
import time
import os
import sys
from datetime import datetime, timedelta
from socketserver import ThreadingMixIn

# ── Config ──────────────────────────────────────────────
PORT = 8080
POLL_INTERVAL = 3600
DB_PATH = os.path.expanduser("~/aria_dashboard.db")
BRIDGE_SOCK = "/run/arduino-router.sock"
BRIDGE_CMD = f"arduino-router-cli -s {BRIDGE_SOCK}"
MAX_HISTORY_HOURS = 24
RPC_TIMEOUT = 6

# Thread-safe cache for latest readings (served instantly, never blocks)
_sensor_cache = {}
_cache_lock = threading.Lock()

# ── Database ────────────────────────────────────────────

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            temperature REAL, humidity REAL, light REAL, distance REAL,
            success INTEGER DEFAULT 1
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ts ON readings(timestamp)")
    conn.commit()
    return conn

def cleanup_old(conn):
    cutoff = (datetime.now() - timedelta(hours=MAX_HISTORY_HOURS)).isoformat()
    conn.execute("DELETE FROM readings WHERE timestamp < ?", (cutoff,))
    conn.commit()

# ── Sensor RPC ──────────────────────────────────────────

def rpc(method, *args):
    """Call arduino-router-cli. Returns float or None."""
    arg_list = " ".join(str(a) for a in args) if args else ""
    cmd = f"{BRIDGE_CMD} {method} {arg_list}"
    try:
        result = subprocess.run(cmd, shell=True, capture_output=True,
                                text=True, timeout=RPC_TIMEOUT)
        out = result.stdout.strip()
        if "Got RPC response:" in out:
            val = out.split("Got RPC response:")[-1].strip()
            if ":" in val:
                val = val.split(":", 1)[-1]
            return float(val.strip())
    except Exception:
        pass
    return None

def read_all_sensors():
    """Read all sensors. Each call has its own timeout."""
    return {
        "temperature": rpc("temperature"),
        "humidity": rpc("humidity"),
        "light": rpc("light"),
    }

def get_system_info():
    info = {"uptime": "?", "ram_total": "?", "ram_used": "?",
            "disk_total": "?", "disk_free": "?", "total_readings": 0}
    try:
        r = subprocess.run(["uptime", "-p"], capture_output=True, text=True, timeout=3)
        info["uptime"] = r.stdout.strip()
    except: pass
    try:
        r = subprocess.run(["free", "-m"], capture_output=True, text=True, timeout=3)
        for line in r.stdout.split("\n"):
            if "Mem:" in line:
                p = line.split()
                info["ram_total"], info["ram_used"], info["ram_free"] = p[1], p[2], p[3]
    except: pass
    try:
        r = subprocess.run(["df", "-h", "/"], capture_output=True, text=True, timeout=3)
        lines = r.stdout.strip().split("\n")
        if len(lines) >= 2:
            p = lines[1].split()
            info["disk_total"], info["disk_used"], info["disk_free"] = p[1], p[2], p[3]
    except: pass
    try:
        conn = sqlite3.connect(DB_PATH)
        info["total_readings"] = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
        conn.close()
    except: pass
    return info

# ── Collector (background thread) ───────────────────────

def collector_loop():
    conn = init_db()
    print(f"[collector] Started (interval={POLL_INTERVAL}s)", flush=True)

    while True:
        try:
            readings = read_all_sensors()
            now = datetime.now().isoformat()
            success = 1 if all(v is not None for v in readings.values()) else 0

            # Update thread-safe cache
            with _cache_lock:
                _sensor_cache.clear()
                _sensor_cache.update({k: v for k, v in readings.items() if v is not None})
                _sensor_cache["timestamp"] = now

            # Store in DB
            conn.execute("""
                INSERT INTO readings (timestamp, temperature, humidity, light, distance, success)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (now, readings["temperature"], readings["humidity"],
                  readings["light"], None, success))
            conn.commit()
            cleanup_old(conn)

            def ok(v): return f"{v:.1f}" if v is not None else "FAIL"
            print(f"[{now[11:19]}] T:{ok(readings['temperature'])}°C "
                  f"H:{ok(readings['humidity'])}% L:{ok(readings['light'])} "
                  f"| {'OK' if success else 'PARTIAL'}", flush=True)

        except Exception as e:
            print(f"[collector] Error: {e}", flush=True)

        time.sleep(POLL_INTERVAL)


# ── HTTP Handlers ───────────────────────────────────────

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ARIA Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Segoe UI',system-ui,sans-serif;background:#0d1117;color:#c9d1d9;padding:16px;min-height:100vh}
h1{font-size:1.6em;margin-bottom:4px;color:#58a6ff}
h1 span{font-size:.5em;color:#484f58;margin-left:8px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:16px 0}
.card{background:#161b22;border:1px solid #21262d;border-radius:8px;padding:16px;text-align:center}
.card .label{font-size:.7em;color:#8b949e;text-transform:uppercase;letter-spacing:1px}
.card .value{font-size:2em;font-weight:700;margin:4px 0;transition:color .3s}
.card .sub{font-size:.7em;color:#484f58}
.temp .value{color:#ff7b72} .hum .value{color:#79c0ff} .light .value{color:#d2a8ff}
.cam-stream{background:#161b22;border:1px solid #21262d;border-radius:8px;padding:8px;grid-column:1/-1}
.cam-stream h3{font-size:.8em;color:#8b949e;margin-bottom:6px}
.cam-stream img{width:100%;max-height:400px;border-radius:6px;display:block}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:16px;margin:16px 0}
.chart-box{background:#161b22;border:1px solid #21262d;border-radius:8px;padding:16px}
.chart-box h3{font-size:.8em;color:#8b949e;margin-bottom:8px}
.chart-box canvas{max-height:220px}
.sys{background:#161b22;border:1px solid #21262d;border-radius:8px;padding:16px;margin:16px 0;
  display:flex;gap:20px;flex-wrap:wrap;font-size:.78em;color:#8b949e}
.sys strong{color:#c9d1d9}
.status-dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px}
.ok{background:#3fb950}.warn{background:#d29922}.fail{background:#f85149}
.footer{text-align:center;font-size:.65em;color:#30363d;margin-top:16px}
</style>
</head>
<body>
<h1>🤖 ARIA Sensor Dashboard <span id="status">connecting...</span></h1>

<div class="grid">
  <div class="card temp"><div class="label">🌡️ Temperature</div><div class="value" id="ct">--</div><div class="sub">°C</div></div>
  <div class="card hum"><div class="label">💧 Humidity</div><div class="value" id="ch">--</div><div class="sub">%</div></div>
  <div class="card light"><div class="label">☀️ Light</div><div class="value" id="cl">--</div><div class="sub">/ 1023</div></div>
</div>

<div class="cam-stream"><h3>📷 Live Camera</h3><img id="cam" src="http://192.168.0.207:81/stream" onerror="this.style.display='none';document.getElementById('cam-err').style.display='block'" /><div id="cam-err" style="display:none;color:#f85149;padding:20px;text-align:center">⚠️ Camera offline (192.168.0.207:81)</div></div>

<div class="charts">
  <div class="chart-box"><h3>🌡️ Temperature</h3><canvas id="c-temp"></canvas></div>
  <div class="chart-box"><h3>💧 Humidity</h3><canvas id="c-hum"></canvas></div>
  <div class="chart-box"><h3>☀️ Light</h3><canvas id="c-light"></canvas></div>
</div>

<div class="sys" id="sys-info">Loading...</div>
<div class="footer">ARIA Dashboard v3 — sensors every hour + live cam</div>

<script>
const charts = {};

function mkChart(id, label, color) {
  const ctx = document.getElementById(id).getContext('2d');
  return new Chart(ctx, {type:'line',data:{labels:[],datasets:[{label,data:[],
    borderColor:color,backgroundColor:color+'20',fill:true,tension:.3,
    pointRadius:0,borderWidth:2}]},options:{responsive:true,maintainAspectRatio:false,
    scales:{x:{ticks:{color:'#484f58',maxTicksLimit:8,maxRotation:0},grid:{color:'#21262d'}},
    y:{ticks:{color:'#484f58'},grid:{color:'#21262d'},beginAtZero:false}},
    plugins:{legend:{display:false}},animation:{duration:300}}});
}

async function refresh() {
  try {
    const r = await fetch('/api/current');
    const d = await r.json();
    document.getElementById('ct').textContent = d.temperature ?? '--';
    document.getElementById('ch').textContent = d.humidity ?? '--';
    document.getElementById('cl').textContent = d.light ?? '--';
    const ok = d.temperature && d.humidity;
    document.getElementById('status').innerHTML = ok
      ? '<span class="status-dot ok"></span>live'
      : '<span class="status-dot warn"></span>partial';
  } catch(e) {
    document.getElementById('status').innerHTML = '<span class="status-dot fail"></span>offline';
  }
  try {
    const h = await fetch('/api/history?hours=2');
    const data = await h.json();
    ['c-temp','c-hum','c-light'].forEach(id => {if(!charts[id])charts[id]=mkChart(id,'','');});
    updateChart('c-temp',data,'temperature','#ff7b72');
    updateChart('c-hum',data,'humidity','#79c0ff');
    updateChart('c-light',data,'light','#d2a8ff');
  } catch(e) {}
  try {
    const s = await fetch('/api/system');
    const sys = await s.json();
    document.getElementById('sys-info').innerHTML =
      `<span><strong>Uptime:</strong> ${sys.uptime}</span>`+
      `<span><strong>RAM:</strong> ${sys.ram_used}/${sys.ram_total} MB</span>`+
      `<span><strong>Disk:</strong> ${sys.disk_free} free of ${sys.disk_total}</span>`+
      `<span><strong>Readings:</strong> ${sys.total_readings} stored</span>`;
  } catch(e) {}
}
function updateChart(id, data, field, color) {
  const ch = charts[id]; if (!ch) return;
  ch.data.labels = data.map(d=>d.time);
  ch.data.datasets[0].data = data.map(d=>d[field]);
  ch.data.datasets[0].borderColor = color;
  ch.data.datasets[0].backgroundColor = color+'20';
  ch.update('none');
}
refresh(); setInterval(refresh, 3600000);
</script>
</body>
</html>"""

class DashboardHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, html, code=200):
        body = html.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]

        if path in ("/", "/index.html"):
            self._html(DASHBOARD_HTML)

        elif path == "/api/current":
            with _cache_lock:
                self._json(dict(_sensor_cache))

        elif path == "/api/history":
            hours = 2
            if "?" in self.path:
                for p in self.path.split("?")[1].split("&"):
                    if p.startswith("hours="):
                        try: hours = int(p.split("=")[1])
                        except: pass
            conn = sqlite3.connect(DB_PATH)
            cutoff = (datetime.now() - timedelta(hours=hours)).isoformat()
            rows = conn.execute(
                "SELECT timestamp, temperature, humidity, light, distance "
                "FROM readings WHERE timestamp > ? "
                "ORDER BY timestamp ASC LIMIT 500", (cutoff,)
            ).fetchall()
            conn.close()
            data = []
            for ts, t, h, l, d in rows:
                e = {"time": ts[11:16]}
                if t is not None: e["temperature"] = round(t, 1)
                if h is not None: e["humidity"] = round(h, 1)
                if l is not None: e["light"] = round(l, 1)
                if d is not None: e["distance"] = round(d, 1)
                data.append(e)
            self._json(data)

        elif path == "/api/system":
            self._json(get_system_info())

        else:
            self._json({"error": "not found"}, 404)


class ThreadedServer(ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

# ── Main ────────────────────────────────────────────────

def main():
    global PORT
    if "--port" in sys.argv:
        PORT = int(sys.argv[sys.argv.index("--port") + 1])

    print(f"""
╔══════════════════════════════════════════╗
║      🤖 ARIA Sensor Dashboard v3        ║
╠══════════════════════════════════════════╣
║  Port:     {PORT:<5}                        ║
║  Interval: {POLL_INTERVAL:<5}s                       ║
║  URL:      http://192.168.0.190:{PORT}   ║
╚══════════════════════════════════════════╝
""", flush=True)

    threading.Thread(target=collector_loop, daemon=True).start()
    server = ThreadedServer(("0.0.0.0", PORT), DashboardHandler)
    print(f"[server] Listening on 0.0.0.0:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] Shutting down...")
        server.shutdown()

if __name__ == "__main__":
    main()
