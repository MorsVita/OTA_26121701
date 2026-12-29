import gc
import time
import network
import dht
from machine import Pin

try:
    import requests
except ImportError:
    import urequests as requests

WIFI_SSID = "labor"
WIFI_PASSWORD = "98668800"
THINGSPEAK_WRITE_KEY = "M1PQ5BYVD5U717TN"

DHT_PIN = 4                       # DHT11 DATA 接 GPIO4
INTERVAL_MS = 20 * 60 * 1000      # 20min 一次

THINGSPEAK_URL = "https://api.thingspeak.com/update"

sensor = dht.DHT11(Pin(DHT_PIN))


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


def read_dht11(retries=3):
    """回傳 (溫度°C, 濕度%)，讀取失敗會自動重試"""
    for i in range(retries):
        time.sleep(2)             # 等感測器穩定，也是兩次讀取的間隔
        try:
            sensor.measure()
            return sensor.temperature(), sensor.humidity()
        except Exception as e:    # 逾時或 checksum 錯誤
            print("DHT11 第 %d 次讀取失敗:" % (i + 1), e)
    raise OSError("DHT11 讀取失敗，請檢查接線")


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
    temperature, humidity = read_dht11()
    print("溫度 = %d °C，濕度 = %d %%" % (temperature, humidity))

    connect_wifi()
    upload({
        "api_key": THINGSPEAK_WRITE_KEY,
        "field3": temperature,
        "field4": humidity,
    })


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