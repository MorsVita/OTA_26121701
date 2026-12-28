import network
import time

# ESP-NOW 使用 STA 介面，必須先啟動
sta = network.WLAN(network.STA_IF)
sta.active(True)
time.sleep_ms(100)

mac = sta.config('mac')   # 回傳 6 bytes

# 一般格式，方便閱讀
print("MAC 位址:", ':'.join('%02X' % b for b in mac))

# bytes 格式，可直接貼到另一塊板子的程式
print("peer = b'" + ''.join('\\x%02x' % b for b in mac) + "'")