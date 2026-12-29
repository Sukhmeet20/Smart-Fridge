from flask import Flask, jsonify, request, render_template_string
import requests, threading, time, os, json
from datetime import datetime
from collections import deque

app = Flask(__name__)

# ---------------- CONFIG PERSISTENCE ----------------
CONFIG_FILE = "config.json"
DEFAULT_CONFIG = {
    "esp32_ip": "192.168.1.100",
    "sensor_names": {
        "mq135":       "MQ-135 Gas",
        "mq2":         "MQ-2 Smoke",
        "fridgeTemp":  "Fridge Temp",
        "fridgeHum":   "Fridge Humidity",
        "ambientTemp": "Ambient Temp",
        "ambientHum":  "Ambient Humidity",
    },
    "telegram_token": "",
    "telegram_chat":  "",
}
CONFIG = {}

def load_config():
    global CONFIG
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE) as f:
            CONFIG = json.load(f)
    else:
        CONFIG = json.loads(json.dumps(DEFAULT_CONFIG))
        save_config()

def save_config():
    with open(CONFIG_FILE, "w") as f:
        json.dump(CONFIG, f, indent=2)

# ---------------- GLOBAL STATE ----------------
cache = {"data": {}, "history": deque(maxlen=30), "error": None,
         "last_update": None, "last_alert": 0}

# ---------------- ESP32 POLLER ----------------
def poll_esp():
    while True:
        ip = CONFIG.get("esp32_ip", "").strip()
        if ip:
            try:
                r = requests.get(f"http://{ip}/data", timeout=3)
                d = r.json()
                cache["data"] = d
                cache["error"] = None
                cache["last_update"] = datetime.now().strftime("%H:%M:%S")
                if d.get("fridgeTemp") is not None:
                    cache["history"].append(d["fridgeTemp"])
                check_alerts(d)
            except Exception as e:
                cache["error"] = str(e)
        time.sleep(2)

# ---------------- AI PREDICTION ----------------
def predict(history, threshold):
    if len(history) < 5:
        return "Collecting data..."
    ys = list(history); xs = list(range(len(ys))); n = len(xs)
    mx = sum(xs)/n; my = sum(ys)/n
    num = sum((x-mx)*(y-my) for x, y in zip(xs, ys))
    den = sum((x-mx)**2 for x in xs)
    if den == 0: return "Stable"
    slope = num/den
    future = ys[-1] + slope*5
    if future > threshold + 2:
        return f"⚠️ Rising {slope:+.2f}°C/step — spoilage risk"
    if future > threshold:
        return "⚠️ May cross safe limit soon"
    if slope < -0.05:
        return f"✅ Cooling ({slope:+.2f}°C/step)"
    return "✅ Stable"

# ---------------- TELEGRAM ----------------
def send_telegram(msg):
    tok  = CONFIG.get("telegram_token", "").strip()
    chat = CONFIG.get("telegram_chat",  "").strip()
    if not tok or not chat: return
    try:
        requests.get(f"https://api.telegram.org/bot{tok}/sendMessage",
                     params={"chat_id": chat, "text": msg}, timeout=5)
    except Exception as e:
        print("Telegram error:", e)

def check_alerts(d):
    if time.time() - cache["last_alert"] < 60: return
    issues = []
    if d["mq135"]      > d["thMQ135"]:      issues.append(f"MQ-135 {d['mq135']}>{d['thMQ135']}")
    if d["mq2"]        > d["thMQ2"]:        issues.append(f"MQ-2 {d['mq2']}>{d['thMQ2']}")
    if d["fridgeTemp"] > d["thFridgeTemp"]: issues.append(f"Fridge {d['fridgeTemp']}°C")
    if d["fridgeHum"]  > d["thFridgeHum"]:  issues.append(f"Fridge hum {d['fridgeHum']}%")
    if d["ambientHum"] > d["thAmbientHum"]: issues.append(f"Ambient hum {d['ambientHum']}%")
    if issues:
        cache["last_alert"] = time.time()
        send_telegram("🚨 Fridge Alert\n" + "\n".join(issues))

# ---------------- ROUTES ----------------
@app.route("/")
def dashboard():
    return render_template_string(DASHBOARD_HTML)

@app.route("/config")
def config_page():
    return render_template_string(CONFIG_HTML)

@app.route("/api/status")
def api_status():
    d = cache["data"]
    pred = predict(cache["history"], d.get("thFridgeTemp", 8))
    return jsonify({"data": d, "prediction": pred, "names": CONFIG["sensor_names"],
                    "last_update": cache["last_update"], "error": cache["error"]})

@app.route("/api/config", methods=["GET", "POST"])
def api_config():
    if request.method == "POST":
        j = request.json or {}
        if "esp32_ip"        in j: CONFIG["esp32_ip"]        = j["esp32_ip"]
        if "sensor_names"    in j: CONFIG["sensor_names"]    = j["sensor_names"]
        if "telegram_token"  in j: CONFIG["telegram_token"]  = j["telegram_token"]
        if "telegram_chat"   in j: CONFIG["telegram_chat"]   = j["telegram_chat"]
        save_config()
        return jsonify({"ok": True})
    return jsonify(CONFIG)

@app.route("/api/set_thresholds", methods=["POST"])
def api_set_thresholds():
    ip = CONFIG.get("esp32_ip", "").strip()
    if not ip: return jsonify({"ok": False, "error": "ESP32 IP not set"}), 400
    try:
        r = requests.post(f"http://{ip}/save", data=request.form, timeout=5)
        return jsonify({"ok": r.status_code in (200, 303)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

@app.route("/api/test_esp", methods=["POST"])
def api_test_esp():
    ip = (request.json or {}).get("ip", "").strip()
    try:
        r = requests.get(f"http://{ip}/data", timeout=3)
        return jsonify({"ok": r.status_code == 200, "data": r.json()})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})

@app.route("/api/test_telegram", methods=["POST"])
def api_test_telegram():
    send_telegram("✅ Test message from Fridge Dashboard")
    return jsonify({"ok": True})

@app.route("/api/reset_wifi", methods=["POST"])
def api_reset_wifi():
    ip = CONFIG.get("esp32_ip", "").strip()
    try:
        requests.post(f"http://{ip}/reset_wifi", timeout=3)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})

# ---------------- DASHBOARD HTML (animated fridge) ----------------
DASHBOARD_HTML = r"""
<!DOCTYPE html><html><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fridge Dashboard</title>
<style>
:root { --bg:#0b0f14; --card:#151b23; --accent:#4fc3f7; --safe:#69f0ae; --alert:#ff5252; --warn:#ffd54f; }
*{box-sizing:border-box}
body{font-family:system-ui,Arial,sans-serif;background:radial-gradient(circle at top,#1a2332,#0b0f14 60%);color:#e0e8f0;margin:0;padding:20px;min-height:100vh}
.header{display:flex;justify-content:space-between;align-items:center;max-width:900px;margin:0 auto 20px}
.header h1{margin:0;font-size:24px;letter-spacing:1px}
.header a{color:var(--accent);text-decoration:none;padding:8px 16px;border:1px solid var(--accent);border-radius:8px}
.header a:hover{background:var(--accent);color:#0b0f14}

/* ---------- FRIDGE ---------- */
.stage{max-width:900px;margin:0 auto;display:flex;gap:30px;flex-wrap:wrap;justify-content:center;align-items:flex-start}

.fridge-scene{perspective:1400px;width:380px;height:560px;position:relative;margin-top:70px}

/* Ambient module on top */
.ambient-module{
  position:absolute;top:-70px;left:20px;right:20px;height:60px;
  background:linear-gradient(135deg,#37474f,#263238);
  border-radius:12px;padding:8px 12px;display:flex;justify-content:space-between;align-items:center;
  box-shadow:0 4px 15px rgba(0,0,0,0.5),inset 0 1px 0 rgba(255,255,255,0.1);
  border:1px solid #455a64;
}
.ambient-module .title{font-size:10px;letter-spacing:2px;color:#90a4ae;text-transform:uppercase}
.ambient-module .readout{font-size:16px;font-weight:bold;color:var(--accent)}
.ambient-module .readout.small{font-size:11px;color:#b0bec5;font-weight:normal}

/* WiFi signal dot on ambient module */
.signal{width:8px;height:8px;border-radius:50%;background:var(--safe);box-shadow:0 0 8px var(--safe);animation:signalPulse 2s infinite}
.signal.off{background:var(--alert);box-shadow:0 0 8px var(--alert)}
@keyframes signalPulse{0%,100%{opacity:1}50%{opacity:0.4}}

/* Fridge body */
.fridge-body{
  width:100%;height:100%;position:relative;transform-style:preserve-3d;
  background:linear-gradient(135deg,#cfd8dc 0%,#90a4ae 50%,#607d8b 100%);
  border-radius:22px;
  box-shadow:0 20px 60px rgba(0,0,0,0.7),inset 0 0 30px rgba(0,0,0,0.3),inset 0 2px 0 rgba(255,255,255,0.4);
}
.fridge-body::before{
  content:'';position:absolute;top:8px;left:8px;right:8px;bottom:8px;
  border-radius:18px;background:linear-gradient(180deg,#1a2332,#0d141d);
}

/* Inside */
.fridge-inner{position:absolute;inset:16px;border-radius:14px;overflow:hidden;
  background:#0d141d;transition:background 0.6s}
.fridge-scene.open .fridge-inner{background:linear-gradient(180deg,#f5fbff 0%,#d6ecfa 100%)}
.inner-light{position:absolute;inset:0;background:radial-gradient(circle at 50% 0%,#fffbcc,transparent 65%);opacity:0;transition:opacity 0.6s;pointer-events:none;z-index:5}
.fridge-scene.open .inner-light{opacity:0.9}
.fridge-scene.alert .fridge-inner{background:linear-gradient(180deg,#ffebee 0%,#ffcdd2 100%)}
.fridge-scene.alert .inner-light{background:radial-gradient(circle at 50% 0%,#ff8a80,transparent 65%);opacity:1}

/* Shelves */
.shelf{position:absolute;left:8px;right:8px;display:flex;gap:8px;justify-content:space-around;padding:8px 4px;z-index:10;transition:opacity 0.4s}
.shelf::after{content:'';position:absolute;bottom:-3px;left:0;right:0;height:3px;background:linear-gradient(90deg,transparent,#b0bec5 20%,#b0bec5 80%,transparent);border-radius:2px;box-shadow:0 2px 4px rgba(0,0,0,0.3)}
.shelf-top   {bottom:340px}
.shelf-mid   {bottom:210px}
.shelf-bot   {bottom:80px}
.fridge-scene:not(.open) .shelf{opacity:0.15}

/* Sensor item */
.item{flex:1;background:rgba(255,255,255,0.95);border-radius:10px;padding:8px 6px;text-align:center;
  font-size:11px;color:#263238;border:2px solid #b0bec5;transition:all 0.3s;position:relative;min-height:60px;display:flex;flex-direction:column;justify-content:center;gap:2px;box-shadow:0 2px 6px rgba(0,0,0,0.15)}
.item .name{font-size:9px;font-weight:600;color:#546e7a;text-transform:uppercase;letter-spacing:0.5px;line-height:1.1}
.item .value{font-size:15px;font-weight:bold;color:#0277bd;line-height:1.1}
.item .unit{font-size:9px;color:#78909c}
.item.safe{border-color:var(--safe)}
.item.alert{border-color:var(--alert);background:#ffebee;animation:itemPulse 1.2s infinite}
.item.alert .value{color:var(--alert)}
@keyframes itemPulse{0%,100%{box-shadow:0 2px 6px rgba(0,0,0,0.15),0 0 0 rgba(255,82,82,0)}50%{box-shadow:0 2px 6px rgba(0,0,0,0.15),0 0 20px rgba(255,82,82,0.7)}}

/* Smoke wisp for gas sensors */
.item.smoke::before{content:'';position:absolute;top:0;left:50%;width:6px;height:6px;background:rgba(120,120,120,0.7);border-radius:50%;animation:rise 1.8s infinite}
@keyframes rise{0%{transform:translate(-50%,0) scale(0.5);opacity:0.9}100%{transform:translate(-50%,-30px) scale(3);opacity:0}}

/* Door */
.fridge-door{position:absolute;inset:0;border-radius:22px;transform-origin:left center;
  background:linear-gradient(135deg,#eceff1 0%,#b0bec5 45%,#78909c 100%);
  transform:rotateY(0deg);transition:transform 1s cubic-bezier(0.4,0,0.2,1);
  box-shadow:6px 0 20px rgba(0,0,0,0.4),inset 0 2px 0 rgba(255,255,255,0.6),inset 0 -2px 0 rgba(0,0,0,0.15);
  display:flex;flex-direction:column;justify-content:center;align-items:flex-end;padding-right:24px;z-index:20;backface-visibility:hidden}
.fridge-scene.open .fridge-door{transform:rotateY(-118deg);box-shadow:20px 0 40px rgba(0,0,0,0.6)}
.door-handle{width:10px;height:130px;background:linear-gradient(90deg,#455a64,#78909c,#455a64);border-radius:5px;box-shadow:inset 0 1px 3px rgba(0,0,0,0.5),0 2px 4px rgba(0,0,0,0.3);margin-bottom:40px}
.door-brand{position:absolute;top:24px;left:0;right:0;text-align:center;color:#455a64;font-size:16px;font-weight:900;letter-spacing:6px;text-shadow:0 1px 0 rgba(255,255,255,0.6)}
.door-status{position:absolute;bottom:20px;left:20px;font-size:11px;font-weight:bold;padding:5px 12px;border-radius:6px;color:#fff;letter-spacing:1px}
.door-status.closed{background:#2e7d32}
.door-status.open  {background:#1565c0}
.door-status.alert {background:var(--alert);animation:itemPulse 1.2s infinite}

/* Base/feet */
.fridge-base{position:absolute;bottom:-14px;left:20px;right:20px;height:14px;background:#37474f;border-radius:0 0 10px 10px;box-shadow:0 4px 10px rgba(0,0,0,0.6)}
.fridge-base::before,.fridge-base::after{content:'';position:absolute;top:100%;width:16px;height:10px;background:#263238;border-radius:0 0 4px 4px}
.fridge-base::before{left:20px}
.fridge-base::after{right:20px}

/* Frost/condensation */
.frost{position:absolute;inset:0;border-radius:22px;pointer-events:none;background:
  radial-gradient(ellipse at 20% 15%,rgba(255,255,255,0.5),transparent 20%),
  radial-gradient(ellipse at 80% 10%,rgba(255,255,255,0.4),transparent 15%),
  radial-gradient(ellipse at 60% 80%,rgba(255,255,255,0.3),transparent 12%);
  opacity:0.5;z-index:21}

/* ---------- SIDE PANEL ---------- */
.side-panel{flex:1;min-width:280px;max-width:380px;display:flex;flex-direction:column;gap:14px}
.card{background:var(--card);border-radius:14px;padding:16px;border:1px solid #263238}
.card .label{font-size:11px;text-transform:uppercase;letter-spacing:1.5px;color:#78909c;margin-bottom:8px}
.status-big{font-size:28px;font-weight:900;letter-spacing:2px}
.status-big.safe{color:var(--safe);text-shadow:0 0 20px rgba(105,240,174,0.4)}
.status-big.alert{color:var(--alert);text-shadow:0 0 20px rgba(255,82,82,0.6);animation:blink 1s infinite}
@keyframes blink{0%,100%{opacity:1}50%{opacity:0.5}}
.prediction{font-size:14px;color:var(--warn);font-weight:600;line-height:1.5}
.meta{font-size:11px;color:#607d8b;margin-top:6px}
.toggle-btn{background:var(--accent);color:#0b0f14;border:none;padding:10px 18px;border-radius:8px;font-weight:bold;cursor:pointer;font-size:14px;width:100%}
.toggle-btn:hover{filter:brightness(1.1)}
.error-banner{background:#4a1414;border:1px solid var(--alert);color:#ffcdd2;padding:10px;border-radius:8px;font-size:12px;margin-bottom:12px}

@media (max-width:820px){ .stage{flex-direction:column;align-items:center} .fridge-scene{margin-top:80px;transform:scale(0.9)} }
</style></head><body>

<div class="header">
  <h1>🧊 Fridge Monitor</h1>
  <a href="/config">⚙️ Config</a>
</div>

<div class="stage">

  <!-- FRIDGE -->
  <div class="fridge-scene" id="fridge">
    <div class="ambient-module">
      <div>
        <div class="title">Ambient</div>
        <div class="readout" id="amb-temp">--°C</div>
      </div>
      <div>
        <div class="title">Humidity</div>
        <div class="readout small" id="amb-hum">--%</div>
      </div>
      <div class="signal" id="signal"></div>
    </div>

    <div class="fridge-body">
      <div class="fridge-inner">
        <div class="inner-light"></div>
        <div class="shelf shelf-top">
          <div class="item" id="item-fridgeTemp">
            <div class="name">Fridge Temp</div>
            <div class="value">--</div>
            <div class="unit">°C</div>
          </div>
          <div class="item" id="item-fridgeHum">
            <div class="name">Fridge Hum</div>
            <div class="value">--</div>
            <div class="unit">%</div>
          </div>
        </div>
        <div class="shelf shelf-mid">
          <div class="item smoke" id="item-mq135">
            <div class="name">MQ-135</div>
            <div class="value">--</div>
            <div class="unit">ppm</div>
          </div>
          <div class="item smoke" id="item-mq2">
            <div class="name">MQ-2</div>
            <div class="value">--</div>
            <div class="unit">ppm</div>
          </div>
        </div>
        <div class="shelf shelf-bot">
          <div class="item" id="item-lcd">
            <div class="name">LCD</div>
            <div class="value" style="font-size:11px">IP</div>
            <div class="unit" id="esp-ip">--</div>
          </div>
        </div>
      </div>

      <div class="fridge-door">
        <div class="frost"></div>
        <div class="door-brand">FRIDGE</div>
        <div class="door-handle"></div>
        <div class="door-status closed" id="door-status">CLOSED</div>
      </div>
    </div>
    <div class="fridge-base"></div>
  </div>

  <!-- SIDE PANEL -->
  <div class="side-panel">
    <div id="error-banner" class="error-banner" style="display:none"></div>

    <div class="card">
      <div class="label">Overall Status</div>
      <div class="status-big safe" id="overall">SAFE</div>
      <div class="meta">Updated: <span id="updated">--</span></div>
    </div>

    <div class="card">
      <div class="label">🤖 AI Prediction</div>
      <div class="prediction" id="prediction">...</div>
    </div>

    <button class="toggle-btn" id="doorBtn">🔓 Open Fridge Door</button>
  </div>
</div>

<script>
const fridgeEl = document.getElementById('fridge');
const doorBtn  = document.getElementById('doorBtn');
const doorStatusEl = document.getElementById('door-status');
let userOpen = false;
let lastAlert = false;

doorBtn.onclick = () => {
  userOpen = !userOpen;
  applyDoorState();
};

function applyDoorState(){
  const shouldOpen = userOpen || lastAlert;
  fridgeEl.classList.toggle('open', shouldOpen);
  doorBtn.textContent = userOpen ? '🔒 Close Fridge Door' : '🔓 Open Fridge Door';
}

function setItem(id, value, unit, alert){
  const el = document.getElementById('item-'+id);
  if (!el) return;
  el.querySelector('.value').textContent = value;
  el.classList.toggle('alert', alert);
  el.classList.toggle('safe', !alert);
}

async function update(){
  try {
    const r = await fetch('/api/status');
    const j = await r.json();
    const d = j.data || {};
    const names = j.names || {};

    // Error banner
    const eb = document.getElementById('error-banner');
    if (j.error) { eb.style.display='block'; eb.textContent = '⚠️ ESP32 offline: ' + j.error; }
    else { eb.style.display='none'; }

    // Ambient module
    document.getElementById('amb-temp').textContent = (d.ambientTemp ?? '--') + '°C';
    document.getElementById('amb-hum').textContent  = (d.ambientHum  ?? '--') + '%';
    document.getElementById('signal').classList.toggle('off', !!j.error);

    // Sensor items
    setItem('fridgeTemp', d.fridgeTemp ?? '--', '°C', d.fridgeTemp > d.thFridgeTemp);
    setItem('fridgeHum',  d.fridgeHum  ?? '--', '%',  d.fridgeHum  > d.thFridgeHum);
    setItem('mq135',      d.mq135      ?? '--', 'ppm', d.mq135     > d.thMQ135);
    setItem('mq2',        d.mq2        ?? '--', 'ppm', d.mq2       > d.thMQ2);

    // Update sensor names from config
    for (const k of Object.keys(names)) {
      const el = document.getElementById('item-'+k);
      if (el) el.querySelector('.name').textContent = names[k];
    }

    // ESP IP on bottom shelf
    try {
      const cfg = await fetch('/api/config').then(r=>r.json());
      document.getElementById('esp-ip').textContent = cfg.esp32_ip || '--';
    } catch(e){}

    // Overall status
    lastAlert = !!d.alert;
    const overall = document.getElementById('overall');
    overall.textContent = lastAlert ? 'ALERT' : 'SAFE';
    overall.className = 'status-big ' + (lastAlert ? 'alert' : 'safe');
    fridgeEl.classList.toggle('alert', lastAlert);

    // Door state
    applyDoorState();
    doorStatusEl.textContent = lastAlert ? 'ALERT' : (userOpen ? 'OPEN' : 'CLOSED');
    doorStatusEl.className = 'door-status ' + (lastAlert ? 'alert' : (userOpen ? 'open' : 'closed'));

    // Prediction + meta
    document.getElementById('prediction').textContent = j.prediction;
    document.getElementById('updated').textContent = j.last_update || '--';
  } catch(e) {
    console.error(e);
  }
}

setInterval(update, 2000);
update();
</script>
</body></html>
"""

# ---------------- CONFIG PAGE HTML ----------------
CONFIG_HTML = r"""
<!DOCTYPE html><html><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fridge Config</title>
<style>
:root{--bg:#0b0f14;--card:#151b23;--accent:#4fc3f7;--safe:#69f0ae;--alert:#ff5252}
body{font-family:system-ui,Arial,sans-serif;background:radial-gradient(circle at top,#1a2332,#0b0f14 60%);color:#e0e8f0;margin:0;padding:20px;min-height:100vh}
.wrap{max-width:720px;margin:0 auto}
.header{display:flex;justify-content:space-between;align-items:center;margin-bottom:20px}
.header h1{margin:0;font-size:22px}
.header a{color:var(--accent);text-decoration:none;padding:8px 16px;border:1px solid var(--accent);border-radius:8px}
.card{background:var(--card);border-radius:14px;padding:20px;margin-bottom:16px;border:1px solid #263238}
.card h2{margin:0 0 16px;font-size:15px;text-transform:uppercase;letter-spacing:1.5px;color:#78909c}
.row{display:flex;gap:10px;align-items:center;margin-bottom:12px;flex-wrap:wrap}
.row label{flex:0 0 180px;font-size:13px;color:#b0bec5}
.row input{flex:1;min-width:150px;background:#0d141d;border:1px solid #37474f;border-radius:8px;padding:10px;color:#e0e8f0;font-size:14px}
.row input:focus{outline:none;border-color:var(--accent)}
button{background:var(--accent);color:#0b0f14;border:none;padding:10px 20px;border-radius:8px;font-weight:bold;cursor:pointer;font-size:14px}
button:hover{filter:brightness(1.1)}
button.ghost{background:transparent;color:var(--accent);border:1px solid var(--accent)}
button.danger{background:var(--alert);color:#fff}
button:disabled{opacity:0.5;cursor:not-allowed}
.status{margin-left:10px;font-size:12px;font-weight:bold}
.status.ok{color:var(--safe)}
.status.err{color:var(--alert)}
.toast{position:fixed;bottom:20px;left:50%;transform:translateX(-50%);background:#1e88e5;color:#fff;padding:12px 24px;border-radius:8px;font-weight:bold;box-shadow:0 6px 24px rgba(0,0,0,0.5);opacity:0;transition:opacity 0.3s;z-index:999}
.toast.show{opacity:1}
</style></head><body>

<div class="wrap">
  <div class="header">
    <h1>⚙️ Configuration</h1>
    <a href="/">← Dashboard</a>
  </div>

  <!-- ESP32 IP -->
  <div class="card">
    <h2>📡 ESP32 Connection</h2>
    <div class="row">
      <label>ESP32 IP address</label>
      <input id="esp32_ip" placeholder="192.168.1.100">
      <button class="ghost" onclick="testEsp()">Test</button>
      <span class="status" id="esp-status"></span>
    </div>
    <div class="row" style="margin-top:4px">
      <label></label>
      <span style="font-size:12px;color:#78909c">Shown on the fridge LCD for 4s at boot.</span>
      <button class="ghost" onclick="resetWifi()" style="margin-left:auto">Reset WiFi</button>
    </div>
  </div>

  <!-- Sensor names -->
  <div class="card">
    <h2>🏷️ Sensor Names</h2>
    <div class="row"><label>MQ-135</label><input id="n_mq135"></div>
    <div class="row"><label>MQ-2</label><input id="n_mq2"></div>
    <div class="row"><label>Fridge Temp</label><input id="n_fridgeTemp"></div>
    <div class="row"><label>Fridge Humidity</label><input id="n_fridgeHum"></div>
    <div class="row"><label>Ambient Temp</label><input id="n_ambientTemp"></div>
    <div class="row"><label>Ambient Humidity</label><input id="n_ambientHum"></div>
  </div>

  <!-- Thresholds -->
  <div class="card">
    <h2>🎯 Thresholds (saved on ESP32)</h2>
    <div class="row"><label>MQ-135 threshold</label><input id="t_mq135" type="number"></div>
    <div class="row"><label>MQ-2 threshold</label><input id="t_mq2" type="number"></div>
    <div class="row"><label>Fridge max temp (°C)</label><input id="t_fridge_temp" type="number" step="0.1"></div>
    <div class="row"><label>Fridge max hum (%)</label><input id="t_fridge_hum" type="number" step="0.1"></div>
    <div class="row"><label>Ambient max hum (%)</label><input id="t_ambient_hum" type="number" step="0.1"></div>
    <div class="row">
      <label></label>
      <button onclick="saveThresholds()">Save to ESP32</button>
      <button class="ghost" onclick="loadThresholds()">Reload from ESP32</button>
      <span class="status" id="th-status"></span>
    </div>
  </div>

  <!-- Telegram -->
  <div class="card">
    <h2>📲 Telegram Alerts</h2>
    <div class="row"><label>Bot token</label><input id="telegram_token" placeholder="123456:ABC-DEF..."></div>
    <div class="row"><label>Chat ID</label><input id="telegram_chat" placeholder="-100123456789"></div>
    <div class="row">
      <label></label>
      <button onclick="testTelegram()">Send Test</button>
      <span class="status" id="tg-status"></span>
    </div>
  </div>

  <div style="text-align:center;margin:24px 0">
    <button onclick="saveAll()" style="font-size:16px;padding:14px 40px">💾 Save All Settings</button>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const NAMES = ['mq135','mq2','fridgeTemp','fridgeHum','ambientTemp','ambientHum'];

function toast(msg){
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.add('show');
  setTimeout(()=>t.classList.remove('show'), 2200);
}

async function loadConfig(){
  const cfg = await fetch('/api/config').then(r=>r.json());
  document.getElementById('esp32_ip').value = cfg.esp32_ip || '';
  document.getElementById('telegram_token').value = cfg.telegram_token || '';
  document.getElementById('telegram_chat').value  = cfg.telegram_chat  || '';
  NAMES.forEach(n => {
    document.getElementById('n_'+n).value = (cfg.sensor_names && cfg.sensor_names[n]) || '';
  });
  loadThresholds();
}

async function loadThresholds(){
  const ip = document.getElementById('esp32_ip').value.trim();
  const st = document.getElementById('th-status');
  if (!ip) { st.textContent='Set ESP32 IP first'; st.className='status err'; return; }
  try {
    const d = await fetch(`http://${ip}/data`, {mode:'cors'}).then(r=>r.json());
    document.getElementById('t_mq135').value       = d.thMQ135;
    document.getElementById('t_mq2').value         = d.thMQ2;
    document.getElementById('t_fridge_temp').value = d.thFridgeTemp;
    document.getElementById('t_fridge_hum').value  = d.thFridgeHum;
    document.getElementById('t_ambient_hum').value = d.thAmbientHum;
    st.textContent='Loaded'; st.className='status ok';
  } catch(e) {
    st.textContent='Failed: '+e.message; st.className='status err';
  }
}

async function saveThresholds(){
  const st = document.getElementById('th-status');
  const body = new URLSearchParams({
    th_mq135:       document.getElementById('t_mq135').value,
    th_mq2:         document.getElementById('t_mq2').value,
    th_fridge_temp: document.getElementById('t_fridge_temp').value,
    th_fridge_hum:  document.getElementById('t_fridge_hum').value,
    th_ambient_hum: document.getElementById('t_ambient_hum').value,
  });
  try {
    const r = await fetch('/api/set_thresholds', {method:'POST', body});
    const j = await r.json();
    if (j.ok) { st.textContent='Saved to ESP32 ✓'; st.className='status ok'; toast('Thresholds saved'); }
    else { st.textContent='Error: '+(j.error||'?'); st.className='status err'; }
  } catch(e) {
    st.textContent='Error: '+e.message; st.className='status err';
  }
}

async function testEsp(){
  const ip = document.getElementById('esp32_ip').value.trim();
  const st = document.getElementById('esp-status');
  st.textContent='Testing...'; st.className='status';
  try {
    const r = await fetch('/api/test_esp', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ip})});
    const j = await r.json();
    if (j.ok) { st.textContent='Connected ✓'; st.className='status ok'; toast('ESP32 reachable'); }
    else { st.textContent='Failed: '+(j.error||'?'); st.className='status err'; }
  } catch(e) {
    st.textContent='Failed: '+e.message; st.className='status err';
  }
}

async function testTelegram(){
  const st = document.getElementById('tg-status');
  st.textContent='Sending...'; st.className='status';
  try {
    await fetch('/api/test_telegram', {method:'POST'});
    st.textContent='Sent ✓ (check Telegram)'; st.className='status ok'; toast('Test message sent');
  } catch(e) {
    st.textContent='Failed: '+e.message; st.className='status err';
  }
}

async function resetWifi(){
  if (!confirm('This will erase WiFi credentials on ESP32 and reboot it. Continue?')) return;
  try {
    const r = await fetch('/api/reset_wifi', {method:'POST'});
    const j = await r.json();
    if (j.ok) toast('ESP32 rebooting into AP "FridgeMonitorAP"');
    else toast('Error: '+j.error);
  } catch(e){ toast('Error: '+e.message); }
}

async function saveAll(){
  const names = {};
  NAMES.forEach(n => names[n] = document.getElementById('n_'+n).value);
  const payload = {
    esp32_ip:       document.getElementById('esp32_ip').value.trim(),
    sensor_names:   names,
    telegram_token: document.getElementById('telegram_token').value.trim(),
    telegram_chat:  document.getElementById('telegram_chat').value.trim(),
  };
  await fetch('/api/config', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)});
  // Also push thresholds to ESP32 if it's reachable
  try { await saveThresholds(); } catch(e){}
  toast('All settings saved ✓');
}

loadConfig();
</script>
</body></html>
"""

# ---------------- MAIN ----------------
if __name__ == "__main__":
    load_config()
    threading.Thread(target=poll_esp, daemon=True).start()
    print(f"Dashboard:  http://localhost:5000")
    print(f"Config:     http://localhost:5000/config")
    print(f"ESP32 IP:   {CONFIG.get('esp32_ip')}  (change at /config)")
    app.run(host="0.0.0.0", port=5000, debug=False)