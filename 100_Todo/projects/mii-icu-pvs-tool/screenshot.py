"""螢幕截圖工具，抓滑鼠游標所在的整個螢幕。移植自 pvs-tool/main.py 的同名邏輯。"""


def capture_screen_at_cursor():
    import mss
    from PIL import Image
    from PyQt5.QtGui import QCursor

    cursor_pos = QCursor.pos()
    cx, cy = cursor_pos.x(), cursor_pos.y()

    with mss.mss() as sct:
        for monitor in sct.monitors[1:]:
            mx, my = monitor["left"], monitor["top"]
            mw, mh = monitor["width"], monitor["height"]
            if mx <= cx < mx + mw and my <= cy < my + mh:
                raw = sct.grab(monitor)
                return Image.frombytes("RGB", raw.size, raw.rgb)

    with mss.mss() as sct:
        raw = sct.grab(sct.monitors[1])
        return Image.frombytes("RGB", raw.size, raw.rgb)
