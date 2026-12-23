import gc
import json
import time
import network

try:
    import requests
except ImportError:
    import urequests as requests

WIFI_SSID = "labor"
WIFI_PASSWORD = "98668800"
MOENV_API_KEY = "ca9cca1a-7405-4b6f-a59a-b6707a1cf2d7"
THINGSPEAK_WRITE_KEY = "M1PQ5BYVD5U717TN"

# (測站編號, 顯示名稱, ThingSpeak 欄位)
STATIONS = (
    ("88", "臺灣大道", "field1"),
    ("31", "忠明", "field2"),
)

INTERVAL_MS = 60 * 60 * 1000      # 每小時一次
STATE_FILE = "aqi_last.json"      # 記錄每站最後上傳的資料時間

MOENV_URL = (
    "https://data.moenv.gov.tw/api/v2/aqx_p_432"
    "?format=json&limit=2&sort=ImportDate%20desc"
    "&filters=siteid,EQ,88,31"
    "&fields=siteid,aqi,publishtime"
    "&api_key=" + MOENV_API_KEY
)
THINGSPEAK_URL = "https://api.thingspeak.com/update"


def connect_wifi(timeout_s=20):
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if wlan.isconnected():
        return
    print("連線 WiFi...")
    wlan.disconnect()
    wlan.connect(WIFI_SSID, WIFI_PASSWORD)
    for _ in range(timeout_s * 2):
        if wlan.isconnected():
            print("WiFi 已連線:", wlan.ifconfig()[0])
            return
        time.sleep(0.5)
    raise OSError("WiFi 連線逾時")


def load_state():
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}                 # 第一次執行，還沒有紀錄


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
        print("環境部 response %d" data)
        r.close()

    if isinstance(data, dict):    # 相容舊格式 {"records": [...]}
        data = data.get("records", [])

    latest = {}
    for row in data:
        sid = str(row["siteid"])
        # 時間格式固定為 YYYY/MM/DD HH:MM:SS，可直接比字串大小
        if sid not in latest or row["publishtime"] > latest[sid]["publishtime"]:
            latest[sid] = row
    return latest


def upload(payload):
    gc.collect()
    r = requests.post(THINGSPEAK_URL, json=payload, timeout=20)
    try:
        body = r.text.strip()
        if r.status_code != 200 or body == "0":
            raise OSError("ThingSpeak 上傳失敗 HTTP %d: %s" % (r.status_code, body))
    finally:
        r.close()
    print("上傳成功，entry id =", body)


def job():
    connect_wifi()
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
        print("沒有新資料，不上傳")
        return

    payload["api_key"] = THINGSPEAK_WRITE_KEY
    payload["status"] = ", ".join(notes)   # 留下測站編號與資料時間
    upload(payload)

    state.update(sent)                     # 上傳成功才記錄
    save_state(state)


def main():
    while True:
        start = time.ticks_ms()
        try:
            job()
        except Exception as e:             # 出錯不當機，下個小時再試
            print("錯誤:", type(e).__name__, e)
        gc.collect()
        used = time.ticks_diff(time.ticks_ms(), start)
        print("等待下一次執行（每小時一次）\n")
        time.sleep_ms(max(0, INTERVAL_MS - used))


main()
