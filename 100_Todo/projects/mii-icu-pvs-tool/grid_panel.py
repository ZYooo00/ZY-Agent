import ctypes
import json
import os
import re
import sys
import time
from ctypes import wintypes
from datetime import datetime

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QTextEdit, QMessageBox, QApplication, QCheckBox
)
from PyQt5.QtCore import Qt, QTimer, QEvent
from PyQt5.QtGui import QFont

from screenshot import capture_screen_at_cursor
from contour import PVS_THRESHOLD


def _base_dir() -> str:
    # PyInstaller 打包後 __file__ 會指向每次啟動都不同的暫存解壓縮目錄，
    # 必須改抓 exe 本身所在的資料夾，暫存檔才能跨次啟動持續存在。
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


STATE_PATH = os.path.join(_base_dir(), "temp_state.json")
PHOTOS_DIR_NAME = "well_photos"

COLS, ROWS = 4, 3
NUM_DROPS = COLS * ROWS

# 12 個 drop 位置固定鍵位：由左至右、由上至下
POSITION_KEYS = list("QWERASDFZXCV")

# 狀態顯示樣式：背景色 / 文字色 / 顯示文字
STATE_STYLE = {
    None: {"bg": "#ffffff", "fg": "#9e9e9e", "text": ""},
    "G1": {"bg": "#fff8e1", "fg": "#f57f17", "text": "G1"},
    "G2": {"bg": "#e8f5e9", "fg": "#2e7d32", "text": "G2"},
    "G0": {"bg": "#eceff1", "fg": "#455a64", "text": "G0"},
    "NG": {"bg": "#ffebee", "fg": "#d32f2f", "text": "NG"},
}

# 摘要輸出的固定分類順序
SUMMARY_ORDER = ["G2", "G1", "G0", "NG"]

# 視窗閒置（未聚焦）時的透明度；聚焦時固定為 1.0（完全不透明）
OPACITY_IDLE = 0.72


class DropCell(QFrame):
    """4x3 網格中的單一 drop 格子。"""

    def __init__(self, index: int, letter: str, on_click):
        super().__init__()
        self._index = index
        self._on_click = on_click
        self._selected = False

        self.setFixedSize(72, 64)
        self.setFrameShape(QFrame.NoFrame)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 1, 2, 1)
        outer.setSpacing(0)

        top_row = QHBoxLayout()
        self.number_label = QLabel(str(index + 1))
        self.number_label.setStyleSheet("color:#cfcfcf; font-size:20px;")
        top_row.addWidget(self.number_label)
        top_row.addStretch()
        self.pvs_label = QLabel("")
        self.pvs_label.setStyleSheet("color:#d32f2f; font-size:14px; font-weight:bold;")
        top_row.addWidget(self.pvs_label)
        outer.addLayout(top_row)

        self.state_label = QLabel("")
        self.state_label.setAlignment(Qt.AlignCenter)
        self.state_label.setFont(QFont("Microsoft JhengHei", 13, QFont.Weight.Bold))
        outer.addWidget(self.state_label, 1)

        bottom_row = QHBoxLayout()
        self.photo_label = QLabel("")
        self.photo_label.setStyleSheet("color:#1976D2; font-size:11px;")
        bottom_row.addWidget(self.photo_label)
        bottom_row.addStretch()
        self.letter_label = QLabel(letter)
        self.letter_label.setStyleSheet("color:#cfcfcf; font-size:20px;")
        bottom_row.addWidget(self.letter_label)
        outer.addLayout(bottom_row)

        self.update_display(state=None, pvs=False, selected=False, photo_count=0)

    def mousePressEvent(self, event):
        if self._on_click:
            self._on_click(self._index)
        super().mousePressEvent(event)

    def update_display(self, state, pvs: bool, selected: bool, photo_count: int = 0):
        style = STATE_STYLE[state]
        self.state_label.setText(style["text"])
        self.state_label.setStyleSheet(f"color:{style['fg']};")
        self.pvs_label.setText("❗" if pvs else "")
        self.photo_label.setText(f"\U0001F4F7{photo_count}" if photo_count else "")

        border = "3px solid #1976D2" if selected else "1px solid #dddddd"
        self.setStyleSheet(
            f"DropCell {{ background-color:{style['bg']}; border:{border}; border-radius:6px; }}"
        )


class GridPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("GridPanel")

        self.cells_data = [{"state": None, "pvs": False, "photos": []} for _ in range(NUM_DROPS)]
        self.selected_index = 0
        self._is_capturing = False
        self._pvs_well_index = 0   # PVS 測量開始時鎖定的格子，測量中不受選取變動影響
        self._pvs_overlay = None
        self._pvs_panel_snapshot = (None, None)

        self._load_state()
        self._setup_ui()
        self._apply_always_on_top(True)
        QTimer.singleShot(100, self._position_top_left)
        self.setFocusPolicy(Qt.StrongFocus)
        self._refresh()

    def _position_top_left(self):
        screen_geo = QApplication.primaryScreen().availableGeometry()
        self.move(screen_geo.left() + 10, screen_geo.top() + 10)

    def _apply_always_on_top(self, checked):
        flags = self.windowFlags()
        if checked:
            flags |= Qt.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()
        self._apply_capture_exclusion()

    def _apply_capture_exclusion(self):
        """讓本視窗「看得到但不會被螢幕截圖截進去」（Windows 10 2004+）。
        setWindowFlags 會重建視窗，所以每次 _apply_always_on_top 後都要重設。"""
        self._excluded_from_capture = False
        try:
            fn = ctypes.windll.user32.SetWindowDisplayAffinity
            fn.argtypes = [wintypes.HWND, wintypes.DWORD]
            fn.restype = wintypes.BOOL
            if getattr(self, "_recording_mode", False):
                fn(int(self.winId()), 0)   # 錄影模式：視窗可被錄到，拍照改用「暫時隱藏」
            else:
                self._excluded_from_capture = bool(fn(int(self.winId()), 0x11))  # WDA_EXCLUDEFROMCAPTURE
        except Exception:
            self._excluded_from_capture = False

    def _toggle_recording_mode(self, on: bool):
        self._recording_mode = on
        self._apply_capture_exclusion()

    # ── 視窗焦點提示（聚焦時實心不透明、失焦時半透明且按鍵無效） ────

    def changeEvent(self, event):
        if event.type() == QEvent.ActivationChange:
            self._update_focus_style()
        super().changeEvent(event)

    def _update_focus_style(self):
        if self.isActiveWindow():
            self.setWindowOpacity(1.0)
            self.setStyleSheet("QWidget#GridPanel { background-color:#fafafa; }")
            self.focus_hint.setText("\U0001F7E2 可輸入（視窗已聚焦）")
            self.focus_hint.setStyleSheet("color:#2e7d32; font-size:11px;")
        else:
            self.setWindowOpacity(OPACITY_IDLE)
            self.setStyleSheet(
                "QWidget#GridPanel { background-color:#cfcfcf; border:2px solid #e53935; }"
            )
            self.focus_hint.setText("⚪ 請先點擊視窗才能輸入")
            self.focus_hint.setStyleSheet("color:#c62828; font-size:11px; font-weight:bold;")

    # ── UI 建置 ────────────────────────────────────────────────────

    def _setup_ui(self):
        self.setWindowTitle("MII-ICU-PVS 卵子成熟度記錄")
        self.setFixedWidth(320)

        layout = QVBoxLayout()
        layout.setSpacing(6)
        layout.setContentsMargins(10, 10, 10, 10)

        title = QLabel("\U0001F95A MII-ICU-PVS 卵子成熟度記錄")
        title.setFont(QFont("Microsoft JhengHei", 11, QFont.Weight.Bold))
        layout.addWidget(title)

        self.focus_hint = QLabel("")
        layout.addWidget(self.focus_hint)

        layout.addWidget(self._sep())

        # 說明：每一行各自一個文字框；縮排行用左邊距，不依賴字型或空白字元
        hint_box = QVBoxLayout()
        hint_box.setSpacing(1)
        hint_box.setContentsMargins(0, 0, 0, 0)
        for text, indent in [
            ("<b>【截圖】</b>Enter／Space＝截全螢幕存檔（不跳格）", 0),
            ("<b>【記錄】</b>（先點視窗讓它聚焦）", 0),
            ("0 或 3＝G0、1＝G1、2＝G2、4＝NG（自動截圖、跳下一格）", 1),
            ("5 或 `＝PVS大，預帶 G2（自動截圖、跳下一格）", 1),
            ("P＝只加 ❗，保留原狀態（不跳格）", 1),
            ("<b>【測量】</b>PVS 按 M（或下方橘色按鈕）測量", 0),
            (f"比例 ≤ {PVS_THRESHOLD:g}% 判「PVS大」，並自動標記該格", 1),
            ("<b>【檔名】</b>日期_時間_格號_序號_PVS=數值.jpg", 0),
            ("（照片不含本視窗）", 1),
        ]:
            hint_box.addWidget(self._hint_line(text, indent))
        layout.addLayout(hint_box)

        grid_wrap = QHBoxLayout()
        grid_wrap.addStretch()
        from PyQt5.QtWidgets import QGridLayout
        grid = QGridLayout()
        grid.setSpacing(4)
        self.cells = []
        for i in range(NUM_DROPS):
            row, col = divmod(i, COLS)
            cell = DropCell(i, POSITION_KEYS[i], self._on_cell_clicked)
            grid.addWidget(cell, row, col)
            self.cells.append(cell)
        grid_wrap.addLayout(grid)
        grid_wrap.addStretch()
        layout.addLayout(grid_wrap)

        layout.addWidget(self._sep())

        summary_header = QHBoxLayout()
        summary_title = QLabel("\U0001F4CB 即時摘要")
        summary_title.setStyleSheet("font-size:13px; font-weight:bold; color:#333;")
        summary_header.addWidget(summary_title)
        summary_header.addStretch()
        self.recorded_label = QLabel("")
        self.recorded_label.setStyleSheet("font-size:13px; font-weight:bold; color:#333;")
        summary_header.addWidget(self.recorded_label)
        layout.addLayout(summary_header)

        self.summary_box = QTextEdit()
        self.summary_box.setReadOnly(True)
        self.summary_box.setFocusPolicy(Qt.NoFocus)
        self.summary_box.setFixedHeight(140)
        self.summary_box.setFont(QFont("Consolas", 11))
        self.summary_box.setStyleSheet(
            "QTextEdit { border:1px solid #ddd; border-radius:4px; background:#ffffff; }"
        )
        layout.addWidget(self.summary_box)

        btn_row = QHBoxLayout()
        self.copy_btn = QPushButton("複製摘要")
        self.copy_btn.setFocusPolicy(Qt.NoFocus)
        self.copy_btn.clicked.connect(self._copy_summary)
        self.copy_btn.setStyleSheet(
            "QPushButton { background-color:#1976D2; color:white; padding:6px; "
            "font-size:13px; border-radius:4px; }"
            "QPushButton:hover { background-color:#1565C0; }"
        )
        btn_row.addWidget(self.copy_btn)

        reset_btn = QPushButton("清空重置")
        reset_btn.setFocusPolicy(Qt.NoFocus)
        reset_btn.clicked.connect(self._confirm_reset)
        reset_btn.setStyleSheet(
            "QPushButton { background-color:#d32f2f; color:white; padding:6px; "
            "font-size:13px; border-radius:4px; }"
            "QPushButton:hover { background-color:#b71c1c; }"
        )
        btn_row.addWidget(reset_btn)
        layout.addLayout(btn_row)

        capture_row = QHBoxLayout()
        self.capture_btn = QPushButton("\U0001F4F7 截圖 (Enter/Space)")
        self.capture_btn.setFocusPolicy(Qt.NoFocus)
        self.capture_btn.clicked.connect(self._capture_current_cell)
        self.capture_btn.setStyleSheet(
            "QPushButton { background-color:#455a64; color:white; padding:6px; "
            "font-size:13px; border-radius:4px; }"
            "QPushButton:hover { background-color:#37474f; }"
        )
        capture_row.addWidget(self.capture_btn)
        layout.addLayout(capture_row)

        pvs_row = QHBoxLayout()
        self.pvs_btn = QPushButton("\U0001F4CF PVS 測量 (M)")
        self.pvs_btn.setFocusPolicy(Qt.NoFocus)
        self.pvs_btn.clicked.connect(self._start_pvs_measure)
        self.pvs_btn.setStyleSheet(
            "QPushButton { background-color:#e65100; color:white; padding:6px; "
            "font-size:13px; border-radius:4px; }"
            "QPushButton:hover { background-color:#bf360c; }"
        )
        pvs_row.addWidget(self.pvs_btn)
        layout.addLayout(pvs_row)

        self.rec_check = QCheckBox("\U0001F3A5 錄影教學模式（讓本視窗可被錄到）")
        self.rec_check.setFocusPolicy(Qt.NoFocus)
        self.rec_check.setStyleSheet("color:#666; font-size:12px;")
        self.rec_check.toggled.connect(self._toggle_recording_mode)
        layout.addWidget(self.rec_check)

        self.setLayout(layout)
        self._update_focus_style()

    @staticmethod
    def _hint_line(text: str, indent: int = 0) -> QLabel:
        """說明文字的一行；indent=1 時整行往右縮進 22px（用左邊距，一定會縮）。"""
        label = QLabel(text)
        label.setTextFormat(Qt.RichText)
        label.setWordWrap(True)
        label.setStyleSheet("color:#666; font-size:13px;")
        label.setContentsMargins(22 * indent, 0, 0, 0)
        return label

    def _sep(self):
        sep = QLabel()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background-color:#ddd;")
        return sep

    # ── 選取與狀態操作 ─────────────────────────────────────────────

    def _on_cell_clicked(self, index: int):
        self.setFocus(Qt.MouseFocusReason)
        self.select(index)

    def select(self, index: int):
        self.selected_index = index % NUM_DROPS
        self._refresh()
        self._save_state()

    def set_state(self, state: str):
        self.cells_data[self.selected_index]["state"] = state
        self.selected_index = (self.selected_index + 1) % NUM_DROPS
        self._refresh()
        self._save_state()

    def toggle_pvs(self, advance: bool = False, preset_g2: bool = False):
        cell = self.cells_data[self.selected_index]
        cell["pvs"] = not cell["pvs"]
        if cell["pvs"] and preset_g2:
            # 5／` 鍵：PVS 大預帶 G2；P 鍵只加 ❗，不動原本的狀態
            cell["state"] = "G2"
        if advance:
            self.selected_index = (self.selected_index + 1) % NUM_DROPS
        self._refresh()
        self._save_state()

    def clear_selected(self):
        cell = self.cells_data[self.selected_index]
        cell["state"] = None
        cell["pvs"] = False
        self._refresh()
        self._save_state()

    def move_selection(self, delta: int):
        self.select(self.selected_index + delta)

    # ── 鍵盤事件 ───────────────────────────────────────────────────

    def keyPressEvent(self, event):
        key = event.key()

        # 數字鍵 1~4：主鍵盤與數字鍵盤共用同一組 Key_1~Key_4 代碼，天然同時支援
        # 0 與 3 都是 G0
        state_map = {Qt.Key_0: "G0", Qt.Key_1: "G1", Qt.Key_2: "G2", Qt.Key_3: "G0", Qt.Key_4: "NG"}
        if key in state_map:
            state = state_map[key]
            self._record_with_photo(lambda: self.set_state(state))
            return

        if key in (Qt.Key_5, Qt.Key_QuoteLeft):
            self._record_with_photo(lambda: self.toggle_pvs(advance=True, preset_g2=True))
            return

        if key == Qt.Key_P:
            self.toggle_pvs(advance=False)
            return

        if key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._capture_current_cell()
            return

        if key == Qt.Key_M:
            self._start_pvs_measure()
            return

        if key in (Qt.Key_Backspace, Qt.Key_Delete):
            self.clear_selected()
            return

        if key == Qt.Key_Up:
            self.move_selection(-COLS)
            return
        if key == Qt.Key_Down:
            self.move_selection(COLS)
            return
        if key == Qt.Key_Left:
            self.move_selection(-1)
            return
        if key == Qt.Key_Right:
            self.move_selection(1)
            return

        position_map = {
            Qt.Key_Q: 0, Qt.Key_W: 1, Qt.Key_E: 2, Qt.Key_R: 3,
            Qt.Key_A: 4, Qt.Key_S: 5, Qt.Key_D: 6, Qt.Key_F: 7,
            Qt.Key_Z: 8, Qt.Key_X: 9, Qt.Key_C: 10, Qt.Key_V: 11,
        }
        if key in position_map:
            self.select(position_map[key])
            return

        super().keyPressEvent(event)

    # ── 畫面更新與摘要 ─────────────────────────────────────────────

    def _refresh(self):
        for i, cell in enumerate(self.cells):
            data = self.cells_data[i]
            cell.update_display(
                data["state"], data["pvs"], i == self.selected_index,
                photo_count=len(data.get("photos", []))
            )
        self.summary_box.setHtml(self._build_summary_html())
        _, _, recorded_count = self._build_summary_data()
        self.recorded_label.setText(f"已記錄：{recorded_count} / {NUM_DROPS}")

    def _build_summary_data(self):
        groups = {}
        unrecorded = []
        for i, data in enumerate(self.cells_data):
            if data["state"] is None:
                unrecorded.append(i + 1)
            else:
                groups.setdefault((data["state"], data["pvs"]), []).append(i + 1)
        recorded_count = NUM_DROPS - len(unrecorded)
        return groups, unrecorded, recorded_count

    def _summary_rows(self):
        """回傳 (color, label, drop_list) 的列表，文字版與 HTML 版共用。"""
        groups, unrecorded, _ = self._build_summary_data()
        rows = []
        for state in SUMMARY_ORDER:
            color = STATE_STYLE[state]["fg"]
            pvs_list = groups.get((state, True))
            normal_list = groups.get((state, False))
            if pvs_list:
                rows.append(("#d32f2f", f"{state} (PVS大)", pvs_list))
            if normal_list:
                label = f"{state} (一般)" if pvs_list else state
                rows.append((color, label, normal_list))
        if unrecorded:
            rows.append((STATE_STYLE[None]["fg"], "未記錄", unrecorded))
        return rows

    def _build_summary_text(self) -> str:
        _, _, recorded_count = self._build_summary_data()
        rows = self._summary_rows()
        if not rows:
            return "尚無紀錄"
        lines = [
            f"{label} (共 {len(drops)} 顆)：{', '.join(map(str, drops))}"
            for _, label, drops in rows
        ]
        lines.append(f"已記錄：{recorded_count} / {NUM_DROPS}")
        return "\n".join(lines)

    def _build_summary_html(self) -> str:
        _, _, recorded_count = self._build_summary_data()
        rows = self._summary_rows()
        if not rows:
            return "<div>尚無紀錄</div>"
        tr_list = []
        for i, (color, label, drops) in enumerate(rows):
            width_style = " width:30px;" if i == 0 else ""
            tr_list.append(
                f'<tr><td style="color:{color}; font-weight:bold; '
                f'text-align:right;{width_style}">{len(drops)}</td>'
                f'<td>&nbsp;{label}：{", ".join(map(str, drops))}</td></tr>'
            )
        table = (
            '<table style="border-collapse:collapse; font-family:Consolas; font-size:13px;">'
            + "".join(tr_list) + "</table>"
        )
        return table

    # ── 複製摘要 ───────────────────────────────────────────────────

    def _copy_summary(self):
        QApplication.clipboard().setText(self._build_summary_text())
        self.copy_btn.setText("✅ 已複製！")
        QTimer.singleShot(1500, lambda: self.copy_btn.setText("複製摘要"))

    # ── 清空重置（含確認對話框） ───────────────────────────────────

    def _confirm_reset(self):
        reply = QMessageBox.warning(
            self, "確認清空",
            "確定要清空所有紀錄嗎？此動作無法復原。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            # 只清資料紀錄，照片實體檔案保留在 well_photos/ 資料夾中不刪除
            self.cells_data = [{"state": None, "pvs": False, "photos": []} for _ in range(NUM_DROPS)]
            self.selected_index = 0
            self._refresh()
            self._delete_state_file()

    # ── 自動暫存與還原 ─────────────────────────────────────────────

    def _save_state(self):
        try:
            with open(STATE_PATH, "w", encoding="utf-8") as f:
                json.dump(
                    {"cells": self.cells_data, "selected": self.selected_index},
                    f, ensure_ascii=False
                )
        except OSError:
            pass

    def _load_state(self):
        if not os.path.exists(STATE_PATH):
            return
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            cells = data.get("cells")
            selected = data.get("selected", 0)
            if (
                isinstance(cells, list) and len(cells) == NUM_DROPS
                and all(
                    isinstance(c, dict) and c.get("state") in STATE_STYLE and isinstance(c.get("pvs"), bool)
                    for c in cells
                )
                and isinstance(selected, int) and 0 <= selected < NUM_DROPS
            ):
                for c in cells:
                    c.setdefault("photos", [])
                self.cells_data = cells
                self.selected_index = selected
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    def _delete_state_file(self):
        try:
            if os.path.exists(STATE_PATH):
                os.remove(STATE_PATH)
        except OSError:
            pass

    # ── 截圖 ───────────────────────────────────────────────────────

    def _photos_dir(self) -> str:
        path = os.path.join(_base_dir(), PHOTOS_DIR_NAME)
        os.makedirs(path, exist_ok=True)
        return path

    @staticmethod
    def _next_seq(files, pattern: "re.Pattern") -> int:
        """掃描檔名解析出目前最大序號 +1，避免刪檔後用數量計算導致覆蓋。"""
        nums = []
        for f in files:
            m = pattern.match(f)
            if m:
                nums.append(int(m.group(1)))
        return max(nums, default=0) + 1

    def _capture_current_cell(self):
        if self._is_capturing:
            return
        self._is_capturing = True
        self.hide()
        QTimer.singleShot(250, self._do_capture)

    def _do_capture(self):
        try:
            img = capture_screen_at_cursor()
            self._save_photo(img)
        except Exception as e:
            QMessageBox.warning(self, "截圖失敗", f"無法儲存截圖：{e}")
        finally:
            self.show()
            self._apply_always_on_top(True)
            self.activateWindow()
            self.setFocus(Qt.OtherFocusReason)
            self._is_capturing = False
            self._refresh()

    def _save_photo(self, img):
        photos_dir = self._photos_dir()
        now = datetime.now()
        date_str = now.strftime("%Y%m%d")
        time_str = now.strftime("%H%M%S")
        well_no = self.selected_index + 1

        daily_files = [f for f in os.listdir(photos_dir) if f.startswith(date_str + "_")]
        well_pattern = re.compile(
            re.escape(date_str) + r"_\d{6}_" + f"{well_no:02d}" + r"_(\d+)(?:_PVS=[\d.]+)?\.(?:png|jpg)$"
        )
        well_seq = self._next_seq(daily_files, well_pattern)

        filename = f"{date_str}_{time_str}_{well_no:02d}_{well_seq:02d}.png"
        img.save(os.path.join(photos_dir, filename), "PNG")

        self.cells_data[self.selected_index]["photos"].append(filename)
        self._save_state()

    # ── 記錄鍵（1~4、5、`）：先截圖存進目前這格，再記錄並跳下一格 ──────

    def _grab_without_panel(self):
        if self._excluded_from_capture:
            return capture_screen_at_cursor()
        # 舊版 Windows 不支援排除視窗：暫時隱藏再截（會閃一下）
        self.hide()
        QApplication.processEvents()
        time.sleep(0.15)
        try:
            return capture_screen_at_cursor()
        finally:
            self.show()
            self._apply_always_on_top(True)
            self.activateWindow()
            self.setFocus(Qt.OtherFocusReason)

    def _record_with_photo(self, apply_record):
        """截圖要在記錄前做，這樣照片才會歸在按鍵當下選中的那一格。
        截圖失敗不能擋住記錄，所以記錄一定會執行，失敗再提示。"""
        error = None
        if not self._is_capturing:
            try:
                self._save_photo(self._grab_without_panel())
            except Exception as e:
                error = e
        apply_record()
        if error is not None:
            QMessageBox.warning(self, "截圖失敗", f"已完成記錄，但截圖失敗：{error}")

    # ── PVS 測量（按鈕或 M 鍵觸發） ────────────────────────────────

    def _start_pvs_measure(self):
        if self._is_capturing:
            return
        self._is_capturing = True
        self._pvs_well_index = self.selected_index
        # 隱藏前先拍下主視窗的樣子，測量時由覆蓋層畫成半透明影像（不是真的視窗，滑鼠點得穿）
        self._pvs_panel_snapshot = (self.grab(), self.mapToGlobal(self.rect().topLeft()))
        self.hide()
        QTimer.singleShot(250, self._do_pvs_capture)

    def _do_pvs_capture(self):
        try:
            from overlay import OverlayWindow
            img = capture_screen_at_cursor()
            self._pvs_overlay = OverlayWindow(img, self)
            self._pvs_overlay.panel_snapshot, self._pvs_overlay.panel_snapshot_pos = self._pvs_panel_snapshot
            self._pvs_overlay.showFullScreen()
            self._pvs_overlay.activateWindow()
            self._pvs_overlay.setFocus()
        except Exception as e:
            self.restore_after_pvs()
            QMessageBox.warning(self, "PVS 測量失敗", f"無法開始測量：{e}")

    def restore_after_pvs(self):
        """PVS 覆蓋層關閉（存檔/Esc/失敗）後，把主視窗帶回來。"""
        self.show()
        self._apply_always_on_top(True)
        self.activateWindow()
        self.setFocus(Qt.OtherFocusReason)
        self._is_capturing = False
        self._pvs_overlay = None
        self._refresh()

    def pvs_well_no(self) -> int:
        return self._pvs_well_index + 1

    def next_pvs_filename(self, ratio: float):
        """回傳 (照片資料夾, 檔名)：日期_時間_格號_序號_PVS=數值.jpg，序號與一般截圖共用。"""
        photos_dir = self._photos_dir()
        now = datetime.now()
        date_str = now.strftime("%Y%m%d")
        time_str = now.strftime("%H%M%S")
        well_no = self.pvs_well_no()

        daily_files = [f for f in os.listdir(photos_dir) if f.startswith(date_str + "_")]
        well_pattern = re.compile(
            re.escape(date_str) + r"_\d{6}_" + f"{well_no:02d}" + r"_(\d+)(?:_PVS=[\d.]+)?\.(?:png|jpg)$"
        )
        well_seq = self._next_seq(daily_files, well_pattern)
        return photos_dir, f"{date_str}_{time_str}_{well_no:02d}_{well_seq:02d}_PVS={ratio}.jpg"

    def on_pvs_saved(self, filename: str, ratio: float):
        """測量存檔後：照片記進該格；比例 ≤ 門檻自動標 PVS 大（沿用 toggle_pvs 的預帶 G2 規則）。"""
        cell = self.cells_data[self._pvs_well_index]
        cell["photos"].append(filename)
        if ratio <= PVS_THRESHOLD:
            cell["pvs"] = True   # 只加 ❗，不改狀態
        else:
            cell["pvs"] = False   # 重新測量後超過門檻，自動拿掉 PVS 標記
        self._save_state()

    def closeEvent(self, event):
        # 資料已自動暫存，直接允許關閉，不跳出警告
        event.accept()
