import os
import sys

from PyQt5.QtWidgets import QApplication
from PyQt5.QtGui import QIcon

from grid_panel import GridPanel


def _app_icon() -> QIcon:
    if getattr(sys, "frozen", False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    ico_path = os.path.join(base, "mii_icu_pvs.ico")
    return QIcon(ico_path)


def main():
    # PVS 測量需要覆蓋層座標 = 截圖像素，必須在 QApplication 建立前設定
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
    os.environ["QT_SCALE_FACTOR"] = "1"

    app = QApplication(sys.argv)
    icon = _app_icon()
    app.setWindowIcon(icon)

    panel = GridPanel()
    panel.setWindowIcon(icon)
    panel.show()
    panel.setFocus()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
