# main.py - ESP32 MicroPython 整合版
#   1. ESP32 自己開 WiFi 熱點，手機連上後開 http://192.168.4.1 開關 LED (GPIO2)
#   2. DHT11 每 5 秒讀一次，發佈到 MQTT；MQTT 也能開關 LED
#   3. DHT11 每 20 分鐘上傳 ThingSpeak  field3=溫度 field4=濕度
#   4. 環境部 AQI 每小時上傳 ThingSpeak field1=臺灣大道 field2=忠明
#
# 網頁伺服器跑在獨立執行緒，上傳資料或外部 WiFi 斷線時，手機按鈕仍可使用

import gc
import json
import time
import socket
import _thread
import network
import dht
import machine
import ubinascii
from machine import Pin
from umqtt.simple import MQTTClient

try:
    import requests
except ImportError:
    import urequests as requests

# ==================== 設定區 ====================
# 外部 WiFi (上網用，只支援 2.4GHz)
WIFI_SSID = "labor"
WIFI_PASSWORD = "98668800"

# ESP32 熱點 (給手機連；密碼至少 8 碼)
AP_SSID = "ESP-VITA"
AP_PASSWORD = "12345678"

# 金鑰
MOENV_API_KEY = "ca9cca1a-7405-4b6f-a59a-b6707a1cf2d7"
THINGSPEAK_WRITE_KEY = "M1PQ5BYVD5U717TN"

# MQTT
MQTT_BROKER = "mqttgo.io"
MQTT_PORT = 1883
MQTT_USER = None                       # 有帳密就填字串
MQTT_PASS = None
TOPIC_PUB = b"chiacheng/esp32/dht11"   # 發佈溫濕度
TOPIC_SUB = b"chiacheng/esp32/led"     # 訂閱控制指令 (on/off)

# 腳位
DHT_PIN = 4
LED_PIN = 2

# 間隔 (秒)
DHT_INTERVAL = 5                       # 讀 DHT11 + 發佈 MQTT
DHT_UPLOAD_INTERVAL = 20 * 60          # 溫濕度上傳 ThingSpeak
AQI_INTERVAL = 60 * 60                 # AQI 上傳 ThingSpeak
THINGSPEAK_GAP = 20                    # 免費版同頻道兩次寫入至少隔 15 秒
WIFI_RETRY = 60
MQTT_RETRY = 30
# ================================================

# (測站編號, 顯示名稱, ThingSpeak 欄位)
STATIONS = (
    ("88", "臺灣大道", "field1"),
    ("31", "忠明", "field2"),
)
STATE_FILE = "aqi_last.json"           # 記錄每站最後上傳的資料時間

MOENV_URL = (
    "https://data.moenv.gov.tw/api/v2/aqx_p_432"
    "?format=json&limit=10&sort=ImportDate%20desc"
    "&filters=siteid,EQ,88,31"
    "&fields=siteid,aqi,publishtime"
    "&api_key=" + MOENV_API_KEY
)
THINGSPEAK_URL = "https://api.thingspeak.com/update"
CLIENT_ID = b"esp32-" + ubinascii.hexlify(machine.unique_id())

sensor = dht.DHT11(Pin(DHT_PIN))
led = Pin(LED_PIN, Pin.OUT, value=0)
wlan = network.WLAN(network.STA_IF)
ap = network.WLAN(network.AP_IF)


# -------------------- 熱點 + 網頁 --------------------
PAGE = """<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ESP32 LED</title>
<style>
body{font-family:sans-serif;text-align:center;margin:0;padding:48px 20px;background:#f4f5f7;color:#222}
#s{font-size:24px;margin:24px 0}
button{width:100%;max-width:320px;padding:22px;margin:8px 0;font-size:24px;border:0;border-radius:12px;color:#fff}
#on{background:#15803d}#off{background:#4b5563}
</style></head><body>
<h1>ESP32 內建燈</h1>
<div id="s">讀取中…</div>
<button id="on">開燈</button><br>
<button id="off">關燈</button>
<script>
var s=document.getElementById("s");
function call(m,u){
  fetch(u,{method:m,cache:"no-store"}).then(function(r){return r.json()})
  .then(function(d){s.textContent=d.led?"目前：亮":"目前：暗"})
  .catch(function(){s.textContent="連不到 ESP32"});
}
document.getElementById("on").onclick=function(){call("POST","/led/on")};
document.getElementById("off").onclick=function(){call("POST","/led/off")};
call("GET","/led");
setInterval(function(){call("GET","/led")},3000);
</script></body></html>""".encode()


def start_ap():
    ap.active(True)
    ap.config(essid=AP_SSID, password=AP_PASSWORD, authmode=3)   # 3 = WPA2
    print("熱點:", AP_SSID, "-> http://" + ap.ifconfig()[0])


def handle_client(conn):
    conn.settimeout(2)                 # 避免只連線不送資料的瀏覽器卡住伺服器
    req = b""
    while b"\r\n\r\n" not in req and len(req) < 2048:
        chunk = conn.recv(512)
        if not chunk:
            break
        req += chunk
    parts = req.split(b"\r\n", 1)[0].split(b" ")
    if len(parts) < 2:
        return
    route = (parts[0], parts[1])

    status, ctype, body = "200 OK", "application/json", None
    if route == (b"GET", b"/"):
        ctype, body = "text/html; charset=utf-8", PAGE
    elif route == (b"POST", b"/led/on"):
        led.value(1)
    elif route == (b"POST", b"/led/off"):
        led.value(0)
    elif route != (b"GET", b"/led"):
        status, ctype, body = "404 Not Found", "text/plain", b"Not Found"
    if body is None:
        body = json.dumps({"led": led.value()}).encode()

    head = ("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n"
            % (status, ctype, len(body)))
    conn.sendall(head.encode())
    conn.sendall(body)


def web_server():
    while True:
        srv = None
        try:
            srv = socket.socket()
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("0.0.0.0", 80))
            srv.listen(4)
            while True:
                conn = srv.accept()[0]
                try:
                    handle_client(conn)
                except Exception:      # 單一連線逾時或中斷，不影響伺服器
                    pass
                finally:
                    conn.close()
        except Exception as e:
            print("網頁伺服器錯誤:", e)
            if srv:
                srv.close()
            time.sleep(3)


# -------------------- 外部 WiFi --------------------
def connect_wifi(timeout_s=15):
    print("連線 WiFi:", WIFI_SSID)
    wlan.active(True)
    wlan.disconnect()
    wlan.connect(WIFI_SSID, WIFI_PASSWORD)
    for _ in range(timeout_s * 2):
        if wlan.isconnected():
            print("WiFi 已連線:", wlan.ifconfig()[0])
            return
        time.sleep(0.5)
    wlan.disconnect()                  # 停止背景掃描，否則熱點會不穩
    raise OSError("WiFi 連線逾時")


# -------------------- MQTT --------------------
def on_message(topic, msg):
    print("收到:", topic, msg)
    if topic == TOPIC_SUB:
        if msg == b"on":
            led.value(1)
        elif msg == b"off":
            led.value(0)


def connect_mqtt():
    client = MQTTClient(CLIENT_ID, MQTT_BROKER, port=MQTT_PORT,
                        user=MQTT_USER, password=MQTT_PASS, keepalive=120)
    client.set_callback(on_message)
    try:
        client.connect()
        client.subscribe(TOPIC_SUB)
    except Exception:
        close_mqtt(client)
        raise
    print("MQTT OK:", MQTT_BROKER)
    return client


def close_mqtt(client):
    try:
        client.sock.close()
    except Exception:
        pass


# -------------------- ThingSpeak --------------------
def upload(payload):
    payload["api_key"] = THINGSPEAK_WRITE_KEY
    gc.collect()
    r = requests.post(THINGSPEAK_URL, json=payload, timeout=20)
    try:
        body = r.text.strip()
        if r.status_code != 200 or body == "0":
            raise OSError("ThingSpeak 上傳失敗 HTTP %d: %s" % (r.status_code, body))
    finally:
        r.close()
    print("上傳成功，entry id =", body)


# -------------------- AQI --------------------
def load_state():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def fetch_latest():
    """回傳 {siteid: 該站最新一筆資料}"""
    gc.collect()
    r = requests.get(MOENV_URL, headers={"User-Agent": "ESP32"}, timeout=20)
    try:
        if r.status_code != 200:
            raise OSError("環境部 HTTP %d" % r.status_code)
        data = r.json()
    finally:
        r.close()

    if isinstance(data, dict):         # 相容舊格式 {"records": [...]}
        data = data.get("records", [])

    latest = {}
    for row in data:
        sid = str(row["siteid"])
        if sid not in latest or row["publishtime"] > latest[sid]["publishtime"]:
            latest[sid] = row
    return latest


def aqi_job():
    latest = fetch_latest()
    state = load_state()
    payload = {}
    sent = {}
    notes = []
    for sid, name, field in STATIONS:
        row = latest.get(sid)
        if row is None:
            print(name, "查無資料")
            continue
        ptime = row["publishtime"]
        if ptime <= state.get(sid, ""):
            print(name, ptime, "已上傳過，略過")
            continue
        try:
            aqi = int(row["aqi"])
        except (TypeError, ValueError):
            print(name, ptime, "AQI 無有效值，略過")
            continue
        print(name, ptime, "AQI =", aqi)
        payload[field] = aqi
        sent[sid] = ptime
        notes.append(sid + "@" + ptime)

    if not payload:
        print("AQI 沒有新資料，不上傳")
        return
    payload["status"] = ", ".join(notes)
    upload(payload)
    state.update(sent)                 # 上傳成功才記錄
    save_state(state)


# -------------------- 主迴圈 --------------------
def main():
    start_ap()
    _thread.stack_size(8 * 1024)
    _thread.start_new_thread(web_server, ())

    client = None
    reading = None                     # 最近一次成功的 (溫度, 濕度)
    reading_at = 0
    next_wifi = next_mqtt = next_aqi = next_dht_upload = next_cloud = 0
    next_dht = time.time() + 2         # DHT11 上電後先等它穩定

    while True:
        # 1) 讀 DHT11 (不需要網路)
        fresh = False
        if time.time() >= next_dht:
            next_dht = time.time() + DHT_INTERVAL
            try:
                sensor.measure()
                reading = (sensor.temperature(), sensor.humidity())
                reading_at = time.time()
                fresh = True
            except Exception as e:
                print("DHT11 讀取失敗:", e)

        # 2) 外部 WiFi；連不上時熱點與網頁照常運作
        if not wlan.isconnected():
            if client:
                close_mqtt(client)
                client = None
            if time.time() >= next_wifi:
                try:
                    connect_wifi()
                    next_mqtt = 0
                except Exception as e:
                    print("WiFi 錯誤:", e)
                next_wifi = time.time() + WIFI_RETRY
            time.sleep(0.1)
            continue

        # 3) MQTT
        if client is None and time.time() >= next_mqtt:
            try:
                client = connect_mqtt()
            except Exception as e:
                print("MQTT 連線失敗:", e)
            next_mqtt = time.time() + MQTT_RETRY
        if client:
            try:
                client.check_msg()
                if fresh:
                    payload = json.dumps({"temp": reading[0], "hum": reading[1]})
                    client.publish(TOPIC_PUB, payload)
                    print("發佈:", payload)
            except Exception as e:
                print("MQTT 斷線:", e)
                close_mqtt(client)
                client = None

        # 4) ThingSpeak：一次只做一項，並隔開 THINGSPEAK_GAP 秒
        if time.time() >= next_cloud:
            job = None
            if time.time() >= next_aqi:
                next_aqi = time.time() + AQI_INTERVAL
                job = aqi_job
            elif (time.time() >= next_dht_upload and reading
                  and time.time() - reading_at < 60):
                next_dht_upload = time.time() + DHT_UPLOAD_INTERVAL
                t, h = reading
                print("上傳溫度 = %d °C，濕度 = %d %%" % (t, h))
                job = lambda: upload({"field3": t, "field4": h})
            if job:
                try:
                    job()
                except Exception as e:         # 出錯不當機，下個週期再試
                    print("上傳錯誤:", type(e).__name__, e)
                next_cloud = time.time() + THINGSPEAK_GAP
                gc.collect()

        time.sleep(0.1)


try:
    main()
except Exception as e:
    print("致命錯誤:", e, "-> 10 秒後重開機")
    time.sleep(10)
    machine.reset()