from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QPushButton,
    QHBoxLayout, QMessageBox
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QFont

from contour import compute_area, compute_pvs_ratio, verdict, PVS_THRESHOLD
from export import save_record, copy_to_clipboard


class ResultDialog(QDialog):
    def __init__(self, outer_points, inner_points, base_pixmap, panel, overlay):
        super().__init__(overlay)
        self.outer_points = outer_points
        self.inner_points = inner_points
        self.base_pixmap = base_pixmap
        self.panel = panel
        self.overlay = overlay

        self.outer_area = compute_area(outer_points)
        self.inner_area = compute_area(inner_points)
        self.ratio = compute_pvs_ratio(outer_points, inner_points)
        self.verd = verdict(self.ratio) if self.ratio is not None else "—"

        self._setup_ui()

    def _setup_ui(self):
        self.setWindowFlags(
            Qt.Dialog |
            Qt.WindowStaysOnTopHint |
            Qt.FramelessWindowHint
        )
        self.setFixedWidth(270)
        self._position_below_panel()

        layout = QVBoxLayout()
        layout.setSpacing(10)
        layout.setContentsMargins(20, 20, 20, 20)

        well_no = self.panel.pvs_well_no()
        from datetime import date
        date_str = date.today().strftime("%Y-%m-%d")

        # ── Header ──────────────────────────────────────────────────────────
        header = QLabel(f"第 {well_no:02d} 格  ·  {date_str}")
        header.setFont(QFont("Microsoft JhengHei", 10))
        header.setAlignment(Qt.AlignCenter)
        layout.addWidget(header)

        # ── Ratio display ────────────────────────────────────────────────────
        if self.ratio is not None:
            ratio_text = f"{self.ratio} %"
            color = "#d32f2f" if self.ratio <= PVS_THRESHOLD else "#2e7d32"
        else:
            ratio_text = "計算錯誤"
            color = "#999"

        ratio_label = QLabel(
            f"<span style='font-size:28px; font-weight:bold; color:{color}'>{ratio_text}</span>"
        )
        ratio_label.setAlignment(Qt.AlignCenter)
        ratio_label.setTextFormat(Qt.RichText)
        layout.addWidget(ratio_label)

        verdict_label = QLabel(f"判定：<b>{self.verd}</b>")
        verdict_label.setAlignment(Qt.AlignCenter)
        verdict_label.setStyleSheet(f"color: {color}; font-size: 13px;")
        layout.addWidget(verdict_label)

        # ── Separator ────────────────────────────────────────────────────────
        sep = QLabel()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background:#ddd;")
        layout.addWidget(sep)

        # ── Primary action: 確認存檔 (big blue) ──────────────────────────────
        save_btn = QPushButton("確認存檔 (Space)")
        save_btn.setStyleSheet(
            "background-color:#1976D2; color:white; padding:8px;"
            "font-size:14px; font-weight:bold; border-radius:4px;"
        )
        save_btn.setFocusPolicy(Qt.NoFocus)
        save_btn.clicked.connect(self._save)
        layout.addWidget(save_btn)

        # ── Secondary actions ─────────────────────────────────────────────────
        sec_row = QHBoxLayout()
        copy_btn = QPushButton("複製資訊")
        copy_btn.setFocusPolicy(Qt.NoFocus)
        copy_btn.clicked.connect(self._copy)
        sec_row.addWidget(copy_btn)

        redo_btn = QPushButton("重新測量")
        redo_btn.setFocusPolicy(Qt.NoFocus)
        redo_btn.clicked.connect(self._redo)
        sec_row.addWidget(redo_btn)

        layout.addLayout(sec_row)
        self.setLayout(layout)

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()

        # Ctrl+Z: close dialog, return to inner ring for editing (keeps inner points)
        if mods & Qt.ControlModifier and key == Qt.Key_Z:
            self._back_to_inner()
            return

        if key == Qt.Key_Space:
            self._save()
            return

        super().keyPressEvent(event)

    def _back_to_inner(self):
        """Close dialog and return to inner ring editing, keeping inner points intact."""
        self.reject()
        self.overlay.outer_locked = True
        self.overlay.mode = self.overlay.MODE_INNER
        self.overlay.update()
        QTimer.singleShot(0, self.overlay.activateWindow)
        QTimer.singleShot(0, self.overlay.setFocus)

    def _position_below_panel(self):
        panel_geo = self.panel.geometry()
        self.adjustSize()
        x = panel_geo.right() - self.width()
        y = panel_geo.bottom() + 6
        self.move(x, y)

    def _copy(self):
        if self.ratio is not None:
            copy_to_clipboard(self.panel.pvs_well_no(), self.ratio, self.verd)

    def _save(self):
        if self.ratio is None:
            QMessageBox.warning(self, "錯誤", "無法計算面積，請重新測量。")
            return

        well_no = self.panel.pvs_well_no()
        photos_dir, filename = self.panel.next_pvs_filename(self.ratio)

        # Convert QPixmap → PIL Image (Format_RGBA8888 avoids BGRA channel swap)
        from PIL import Image
        from PyQt5.QtGui import QImage
        buf = self.base_pixmap.toImage().convertToFormat(QImage.Format_RGBA8888)
        buf_bytes = bytes(buf.bits().asarray(buf.sizeInBytes()))
        pil_img = Image.frombytes("RGBA", (buf.width(), buf.height()), buf_bytes)
        pil_img = pil_img.convert("RGB")

        try:
            save_record(
                photos_dir, filename, well_no,
                self.outer_area, self.inner_area, self.ratio,
                pil_img, self.outer_points, self.inner_points
            )
        except IOError as e:
            QMessageBox.warning(self, "存檔失敗", str(e))
            return

        # 照片記進該格、PVS ≤ 門檻時自動標 PVS 大
        self.panel.on_pvs_saved(filename, self.ratio)
        self.accept()
        self.overlay.close()

    def _redo(self):
        self.reject()
        self.overlay.outer_points.clear()
        self.overlay.inner_points.clear()
        self.overlay.outer_locked = False
        self.overlay.mode = self.overlay.MODE_OUTER
        self.overlay.update()
