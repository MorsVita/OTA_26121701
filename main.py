# ESP32 MicroPython：BLE 互傳訊息 + 顯示雙方 MAC
# 使用 Nordic UART Service (NUS)，多數 BLE 序列埠 App 都支援
import bluetooth
import time

NAME = "ESP32-VITA"          # 手機上看到的名稱，建議用英文，最多 26 個字

_IRQ_CENTRAL_CONNECT = 1
_IRQ_CENTRAL_DISCONNECT = 2
_IRQ_GATTS_WRITE = 3

# 屬性：讀寫權限
_NOTIFY = 0x0010
_WRITE = 0x0008
_WRITE_NO_RESPONSE = 0x0004

UART = bluetooth.UUID("6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
RX = (bluetooth.UUID("6E400002-B5A3-F393-E0A9-E50E24DCCA9E"), _WRITE | _WRITE_NO_RESPONSE)  # 手機 -> ESP32
TX = (bluetooth.UUID("6E400003-B5A3-F393-E0A9-E50E24DCCA9E"), _NOTIFY)                       # ESP32 -> 手機

ble = bluetooth.BLE()
connected = {}              # conn_handle -> MAC 字串


def mac_str(addr):
    return ":".join("%02X" % b for b in bytes(addr))


def advertise():
    name = NAME.encode()
    adv = b"\x02\x01\x06" + bytes([len(name) + 1, 0x09]) + name
    resp = b"\x11\x07" + bytes(UART)                # 告訴 App 這裡有 UART 服務
    ble.gap_advertise(100000, adv_data=adv, resp_data=resp)


def send(text):
    """把文字傳給所有已連線的裝置，每次最多 20 bytes，太長會自動分段"""
    if not connected:
        print("(尚未連線，沒有送出)")
        return
    data = text.encode()
    for handle in list(connected):
        try:
            for i in range(0, len(data), 20):
                ble.gatts_notify(handle, tx_handle, data[i:i + 20])
                time.sleep_ms(20)
        except OSError as e:
            print("傳送失敗:", e)


def on_message(text):
    """收到手機訊息時執行，想控制東西就寫在這裡"""
    print("[手機]", text)
    # 例如：if text == "1": led.on()


def on_ble(event, data):
    if event == _IRQ_CENTRAL_CONNECT:
        handle, _, addr = data
        connected[handle] = mac_str(addr)
        print("[已連線] 裝置 MAC:", connected[handle])
    elif event == _IRQ_CENTRAL_DISCONNECT:
        handle, _, addr = data
        print("[已斷線] 裝置 MAC:", connected.pop(handle, mac_str(addr)))
        advertise()         # 斷線後重新廣播，才能再次連線
    elif event == _IRQ_GATTS_WRITE:
        handle, value_handle = data
        if value_handle == rx_handle:
            raw = ble.gatts_read(rx_handle)
            try:
                on_message(raw.decode().strip())
            except UnicodeError:
                print("[手機] 非文字資料:", raw)


ble.active(True)            # 一定要先啟動
ble.config(gap_name=NAME)
ble.irq(on_ble)
((tx_handle, rx_handle),) = ble.gatts_register_services(((UART, (TX, RX)),))
ble.gatts_set_buffer(rx_handle, 200)                # 一次最多收 200 bytes

print("本機藍芽 MAC:", mac_str(ble.config("mac")[1]))
advertise()
print("等待連線，名稱:", NAME)
print("連線後，在這裡打字按 Enter 就會傳給手機")

while True:
    msg = input()
    if msg:
        send(msg)