from flask import Flask, jsonify, render_template_string, request
import requests, threading, time
from datetime import datetime
from collections import deque
import statistics

ESP32_URL = "http://192.168.0.119"   # <-- change to ESP32 IP
BOT_TOKEN = "9276977593:AAGtPYELpPdb9RrWtrFJtU_22fktIkw21uM"
CHAT_ID   = "1388627814"

app = Flask(__name__)

# Sensor display names – set HERE, not on ESP32
SENSOR_NAMES = {
    "mq135":       "MQ-135 (Fridge Gas)",
    "mq2":         "MQ-2 (Fridge Smoke/Gas)",
    "fridgeTemp":  "Fridge Temperature",
    "fridgeHum":   "Fridge Humidity",
    "ambientTemp": "Ambient Temperature",
    "ambientHum":  "Ambient Humidity",
}

cache = {"data": {}, "history": deque(maxlen=30), "error": None,
         "last_update": None, "last_alert": 0}

# ---------- Background poller ----------
def poll_esp():
    while True:
        try:
            r = requests.get(f"{ESP32_URL}/data", timeout=3)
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

# ---------- AI prediction (linear regression) ----------
def predict(temp_history, threshold):
    if len(temp_history) < 5:
        return "Collecting data..."
    ys = list(temp_history)
    xs = list(range(len(ys)))
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return "Stable"
    slope = num / den
    future = ys[-1] + slope * 5   # 5 samples ahead ≈ 10 s
    if future > threshold + 2:
        return f"⚠️ Rising {slope:+.2f}°C/step – spoilage risk soon"
    if future > threshold:
        return "⚠️ May cross safe limit soon"
    if slope < -0.05:
        return f"✅ Cooling ({slope:+.2f}°C/step)"
    return "✅ Stable"

# ---------- Telegram ----------
def send_telegram(msg):
    try:
        requests.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            params={"chat_id": CHAT_ID, "text": msg}, timeout=5)
    except Exception as e:
        print("Telegram error:", e)

def check_alerts(d):
    if time.time() - cache["last_alert"] < 60:
        return
    issues = []
    if d["mq135"] > d["thMQ135"]: issues.append(f"MQ-135 {d['mq135']} > {d['thMQ135']}")
    if d["mq2"]   > d["thMQ2"]:   issues.append(f"MQ-2 {d['mq2']} > {d['thMQ2']}")
    if d["fridgeTemp"] > d["thFridgeTemp"]: issues.append(f"Fridge {d['fridgeTemp']}°C")
    if d["fridgeHum"]  > d["thFridgeHum"]:  issues.append(f"Fridge hum {d['fridgeHum']}%")
    if d["ambientHum"] > d["thAmbientHum"]: issues.append(f"Ambient hum {d['ambientHum']}%")
    if issues:
        cache["last_alert"] = time.time()
        send_telegram("🚨 Fridge Alert\n" + "\n".join(issues))

# ---------- Flask routes ----------
@app.route("/api/status")
def api_status():
    d = cache["data"]
    pred = predict(cache["history"], d.get("thFridgeTemp", 8))
    return jsonify({"data": d, "prediction": pred,
                    "names": SENSOR_NAMES,
                    "last_update": cache["last_update"],
                    "error": cache["error"]})

@app.route("/api/set_thresholds", methods=["POST"])
def api_set_thresholds():
    try:
        r = requests.post(f"{ESP32_URL}/save", data=request.form, timeout=5)
        return jsonify({"ok": r.status_code == 200})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

@app.route("/")
def dashboard():
    return render_template_string(DASHBOARD_HTML)

DASHBOARD_HTML = """
<!DOCTYPE html><html><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fridge Dashboard</title>
<style>
body{font-family:Arial;background:#111;color:#eee;margin:0;padding:16px}
.card{background:#1e1e1e;border-radius:12px;padding:16px;margin-bottom:14px}
.val{font-size:26px;font-weight:bold;color:#4fc3f7}
.safe{color:#69f0ae}.alert{color:#ff5252}
.pred{color:#ffd54f;font-size:18px;font-weight:bold}
.label{font-size:14px;color:#aaa}
input{font-size:16px;padding:4px;width:100px}
button{font-size:16px;padding:8px 20px;background:#4fc3f7;border:none;border-radius:6px}
</style></head><body>
<h2>🧊 Fridge Dashboard</h2>
<div id="cards"></div>

<div class="card">
  <div class="label">🤖 AI Prediction</div>
  <div class="pred" id="prediction">...</div>
</div>

<div class="card">
  <div class="label">Set Thresholds (writes back to ESP32)</div>
  <form id="thForm">
    MQ-135: <input name="th_mq135" id="t_mq135"><br>
    MQ-2: <input name="th_mq2" id="t_mq2"><br>
    Fridge °C: <input name="th_fridge_temp" id="t_fridge_temp"><br>
    Fridge %: <input name="th_fridge_hum" id="t_fridge_hum"><br>
    Ambient %: <input name="th_ambient_hum" id="t_ambient_hum"><br><br>
    <button type="submit">Save to ESP32</button>
  </form>
</div>

<script>
const SENSORS = ['mq135','mq2','fridgeTemp','fridgeHum','ambientTemp','ambientHum'];
const TH = {mq135:'thMQ135', mq2:'thMQ2', fridgeTemp:'thFridgeTemp',
            fridgeHum:'thFridgeHum', ambientHum:'thAmbientHum'};

async function update(){
  const r = await fetch('/api/status');
  const j = await r.json();
  const d = j.data;
  if (j.error) { document.getElementById('prediction').innerText = '❌ ' + j.error; return; }

  let html = '';
  for (const k of SENSORS){
    const thKey = TH[k];
    let extra = thKey && d[thKey] !== undefined ? ` <span class="label">/ ${d[thKey]}</span>` : '';
    html += `<div class="card">
      <div class="label">${j.names[k]}</div>
      <div class="val">${d[k] ?? '--'}${extra}</div>
    </div>`;
  }
  html += `<div class="card"><div class="label">Last update: ${j.last_update}</div>
    <div class="val ${d.alert?'alert':'safe'}">${d.alert?'ALERT':'SAFE'}</div></div>`;
  document.getElementById('cards').innerHTML = html;

  document.getElementById('prediction').innerText = j.prediction;

  // Only populate inputs once
  if (!window.thFilled && d.thMQ135 !== undefined){
    document.getElementById('t_mq135').value = d.thMQ135;
    document.getElementById('t_mq2').value = d.thMQ2;
    document.getElementById('t_fridge_temp').value = d.thFridgeTemp;
    document.getElementById('t_fridge_hum').value = d.thFridgeHum;
    document.getElementById('t_ambient_hum').value = d.thAmbientHum;
    window.thFilled = true;
  }
}

document.getElementById('thForm').onsubmit = async (e)=>{
  e.preventDefault();
  const fd = new FormData(e.target);
  const r = await fetch('/api/set_thresholds', {method:'POST', body:fd});
  const j = await r.json();
  alert(j.ok ? 'Saved to ESP32!' : 'Error: ' + j.error);
};

setInterval(update, 2000);
update();
</script></body></html>
"""

if __name__ == "__main__":
    threading.Thread(target=poll_esp, daemon=True).start()
    app.run(host="0.0.0.0", port=5000, debug=False)