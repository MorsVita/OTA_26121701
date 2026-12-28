# ESP32 MicroPython：顯示本機藍芽 MAC 與連接裝置的 MAC (BLE)
import bluetooth
import time

NAME = "ESP32-BLE"          # 手機上看到的名稱，建議用英文，最多 26 個字

_IRQ_CENTRAL_CONNECT = 1
_IRQ_CENTRAL_DISCONNECT = 2

ble = bluetooth.BLE()
connected = {}              # conn_handle -> MAC 字串


def mac_str(addr):
    return ":".join("%02X" % b for b in bytes(addr))


def type_str(addr_type, addr):
    if addr_type == 0:
        return "公開位址(固定)"
    top = bytes(addr)[0] >> 6
    if top == 3:
        return "靜態隨機位址"
    return "私有隨機位址(會變動)"


def advertise():
    name = NAME.encode()
    payload = b"\x02\x01\x06" + bytes([len(name) + 1, 0x09]) + name
    ble.gap_advertise(100000, adv_data=payload)     # 每 100 ms 廣播一次


def on_ble(event, data):
    if event == _IRQ_CENTRAL_CONNECT:
        handle, addr_type, addr = data
        mac = mac_str(addr)
        connected[handle] = mac
        print("[已連線] 裝置 MAC:", mac, type_str(addr_type, addr))
    elif event == _IRQ_CENTRAL_DISCONNECT:
        handle, addr_type, addr = data
        print("[已斷線] 裝置 MAC:", connected.pop(handle, mac_str(addr)))
        advertise()         # 斷線後重新廣播，才能再次連線


ble.active(True)            # 一定要先啟動，才讀得到 MAC
ble.config(gap_name=NAME)
ble.irq(on_ble)

_, my_addr = ble.config("mac")
print("本機藍芽 MAC:", mac_str(my_addr))

advertise()
print("等待連線，名稱:", NAME)

while True:
    time.sleep(1)