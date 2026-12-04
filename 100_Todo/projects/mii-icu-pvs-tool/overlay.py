import io
from PyQt5.QtWidgets import QWidget, QLabel
from PyQt5.QtGui import QPixmap, QPainter, QColor, QPen, QFont, QImage, QCursor
from PyQt5.QtCore import Qt, QPoint, QSize, QTimer, QEvent


LINE_COLOR_OUTER = QColor("#FF4444")   # Red: outer contour (shell)
LINE_COLOR_INNER = QColor("#FFAA00")   # Orange: inner contour (ooplasm)
POINT_RADIUS = 6
LINE_WIDTH = 3

HINT_TEXT = (
    "拖拉=橢圓(拖時滾輪調短軸)  |  左鍵=新增點  |  拖曳●=移動  |  "
    "右鍵線=插入  |  右鍵●=刪除  |  "
    "Space/中鍵=確認  |  Del=清除此圈  |  Esc=離開"
)


def _pil_to_qpixmap(pil_img):
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    buf.seek(0)
    qimg = QImage.fromData(buf.read())
    return QPixmap.fromImage(qimg)


class OverlayWindow(QWidget):
    MODE_OUTER = "outer"
    MODE_INNER = "inner"

    def __init__(self, screenshot, panel):
        super().__init__()
        self.panel = panel
        self.base_pixmap = _pil_to_qpixmap(screenshot)   # 乾淨截圖（不含主視窗），存檔用這張
        self.panel_snapshot = None       # 主視窗的影像，只用來畫在覆蓋層上當提示，不會存進照片
        self.panel_snapshot_pos = QPoint(0, 0)

        self.mode = self.MODE_OUTER
        self.outer_points = []   # list of QPoint
        self.inner_points = []

        self.outer_locked = False  # True after Space confirms outer ring

        self.drag_index = None    # index of point being dragged
        self.drag_target = None   # which list is being dragged ("outer"/"inner")
        self._drag_moved = False
        self._undo_stack = []
        self._ellipse_drag_start = None   # QPoint when dragging from empty canvas
        self._ellipse_drag_current = None
        self._ellipse_minor_ratio = 1.0   # scroll wheel adjusts during ellipse drag (1.0 = circle)

        self._setup_window()

    # ── Window lifecycle ──────────────────────────────────────────────────────

    def closeEvent(self, event):
        """Always bring the MII-ICU panel back when overlay closes."""
        self.panel.restore_after_pvs()
        super().closeEvent(event)

    # ── Window setup ────────────────────────────────────────────────────────

    def _setup_window(self):
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)

    def _screen_geometry(self):
        from PyQt5.QtWidgets import QApplication
        cursor = QCursor.pos()
        for screen in QApplication.screens():
            if screen.geometry().contains(cursor):
                return screen.geometry()
        return QApplication.primaryScreen().geometry()

    # ── Active point list ────────────────────────────────────────────────────

    @property
    def _active_points(self):
        return self.inner_points if self.mode == self.MODE_INNER else self.outer_points

    @property
    def _active_color(self):
        return LINE_COLOR_INNER if self.mode == self.MODE_INNER else LINE_COLOR_OUTER

    # ── Painting ─────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        painter = QPainter(self)

        # Background: frozen screenshot
        painter.drawPixmap(0, 0, self.width(), self.height(), self.base_pixmap)

        # 主視窗影像：半透明畫在凍結畫面上，滑鼠事件仍由覆蓋層處理，所以底下的卵子照樣可以圈
        if self.panel_snapshot is not None:
            painter.setOpacity(0.72)
            painter.drawPixmap(self.mapFromGlobal(self.panel_snapshot_pos), self.panel_snapshot)
            painter.setOpacity(1.0)

        self._draw_contour(painter, self.outer_points, LINE_COLOR_OUTER, self.outer_locked)
        self._draw_contour(painter, self.inner_points, LINE_COLOR_INNER, False)

        if self._ellipse_drag_start is not None and self._ellipse_drag_current is not None:
            if (self._ellipse_drag_current - self._ellipse_drag_start).manhattanLength() > 10:
                self._draw_ellipse_preview(painter)

        self._draw_hint_bar(painter)

    def _draw_contour(self, painter, points, color, locked):
        if not points:
            return

        from contour import make_smooth_path

        pen = QPen(color, LINE_WIDTH, Qt.SolidLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        if len(points) >= 3:
            path = make_smooth_path(points)
            if path:
                painter.drawPath(path)
        elif len(points) == 2:
            painter.drawLine(points[0], points[1])

        # Draw control points as draggable handles
        dot_color = QColor(color)
        dot_color.setAlpha(180 if not locked else 100)
        painter.setBrush(dot_color)
        painter.setPen(Qt.NoPen)
        for pt in points:
            painter.drawEllipse(pt, POINT_RADIUS, POINT_RADIUS)

    def _draw_hint_bar(self, painter):
        bar_height = 28
        bar_rect = self.rect().adjusted(0, self.height() - bar_height, 0, 0)

        painter.fillRect(bar_rect, QColor(0, 0, 0, 180))

        painter.setPen(QColor(220, 220, 220))
        painter.setFont(QFont("Microsoft JhengHei", 9))
        painter.drawText(bar_rect.adjusted(8, 0, -8, 0), Qt.AlignVCenter, HINT_TEXT)

    # ── Undo stack ────────────────────────────────────────────────────────────

    def _save_undo(self):
        """Push current state onto the undo stack (max 50 steps)."""
        snapshot = (
            [QPoint(p) for p in self.outer_points],
            [QPoint(p) for p in self.inner_points],
            self.outer_locked,
            self.mode,
        )
        self._undo_stack.append(snapshot)
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)

    def _undo(self):
        if not self._undo_stack:
            return
        outer, inner, locked, mode = self._undo_stack.pop()
        self.outer_points = outer
        self.inner_points = inner
        self.outer_locked = locked
        self.mode = mode
        self.update()

    # ── Hit testing ───────────────────────────────────────────────────────────

    def _hit_point(self, pos, points):
        """Return index of point within POINT_RADIUS of pos, or -1."""
        for i, pt in enumerate(points):
            if (pos - pt).manhattanLength() <= POINT_RADIUS * 2:
                return i
        return -1

    def _hit_segment(self, pos, points):
        """Return index i if pos is near the smooth curve segment points[i]→points[i+1]."""
        if len(points) < 2:
            return -1

        threshold_sq = (LINE_WIDTH + 10) ** 2
        px, py = pos.x(), pos.y()

        # 2-point case: make_smooth_path draws a straight line, match that here
        if len(points) == 2:
            a, b = points[0], points[1]
            dx, dy = b.x() - a.x(), b.y() - a.y()
            length_sq = dx * dx + dy * dy
            if length_sq == 0:
                return -1
            t = max(0.0, min(1.0, ((px - a.x()) * dx + (py - a.y()) * dy) / length_sq))
            cx_, cy_ = a.x() + t * dx, a.y() + t * dy
            if ((px - cx_) ** 2 + (py - cy_) ** 2) <= threshold_sq:
                return 0
            return -1

        # 3+ points: sample along the actual Catmull-Rom Bezier curve (same formula as make_smooth_path)
        n = len(points)
        ext = [points[-1]] + list(points) + [points[0], points[1]]

        for seg_i in range(n):
            if self._hit_point(pos, [points[seg_i], points[(seg_i + 1) % n]]) >= 0:
                continue

            p0, p1, p2, p3 = ext[seg_i], ext[seg_i+1], ext[seg_i+2], ext[seg_i+3]
            cp1x = p1.x() + (p2.x() - p0.x()) / 6.0
            cp1y = p1.y() + (p2.y() - p0.y()) / 6.0
            cp2x = p2.x() - (p3.x() - p1.x()) / 6.0
            cp2y = p2.y() - (p3.y() - p1.y()) / 6.0

            # 51 sample points to avoid gaps even on large-diameter contours
            for step in range(51):
                t = step / 50.0
                mt = 1.0 - t
                bx = mt**3 * p1.x() + 3*mt**2*t * cp1x + 3*mt*t**2 * cp2x + t**3 * p2.x()
                by = mt**3 * p1.y() + 3*mt**2*t * cp1y + 3*mt*t**2 * cp2y + t**3 * p2.y()
                if ((px - bx)**2 + (py - by)**2) <= threshold_sq:
                    return seg_i

        return -1

    # ── Mouse events ─────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        pos = event.pos()
        active = self._active_points

        if event.button() == Qt.MidButton:
            self._handle_space()
            return

        if event.button() == Qt.LeftButton:
            idx = self._hit_point(pos, active)
            if idx >= 0:
                self._save_undo()
                self.drag_index = idx
                self.drag_target = self.mode
                self._drag_moved = False
            elif len(active) == 0:
                # Empty canvas — start potential ellipse drag
                self._ellipse_drag_start = QPoint(pos)
                self._ellipse_drag_current = QPoint(pos)
                self._ellipse_minor_ratio = 1.0
            else:
                self._save_undo()
                active.append(QPoint(pos))
                self.update()

        elif event.button() == Qt.RightButton:
            idx = self._hit_point(pos, active)
            if idx >= 0:
                self._save_undo()
                active.pop(idx)
                self.update()
            else:
                seg_idx = self._hit_segment(pos, active)
                if seg_idx >= 0:
                    self._save_undo()
                    active.insert(seg_idx + 1, QPoint(pos))
                    self.update()

    def mouseMoveEvent(self, event):
        if self.drag_index is not None:
            target = self.outer_points if self.drag_target == self.MODE_OUTER else self.inner_points
            target[self.drag_index] = QPoint(event.pos())
            self._drag_moved = True
            self.update()
        elif self._ellipse_drag_start is not None:
            self._ellipse_drag_current = QPoint(event.pos())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._ellipse_drag_start is not None:
                end = event.pos()
                dist = (end - self._ellipse_drag_start).manhattanLength()
                self._save_undo()
                if dist > 10:
                    self._active_points.extend(self._make_ellipse_points(
                        self._ellipse_drag_start, end))
                else:
                    self._active_points.append(QPoint(self._ellipse_drag_start))
                self._ellipse_drag_start = None
                self._ellipse_drag_current = None
                self.update()
            else:
                if self.drag_index is not None and not self._drag_moved and self._undo_stack:
                    self._undo_stack.pop()
                self.drag_index = None
                self.drag_target = None
                self._drag_moved = False

    # ── Wheel event ───────────────────────────────────────────────────────────

    def wheelEvent(self, event):
        if self._ellipse_drag_start is not None:
            delta = event.angleDelta().y()          # +120 per notch up, -120 down
            self._ellipse_minor_ratio += delta / 2400.0   # ±0.05 per notch
            self._ellipse_minor_ratio = max(0.1, min(3.0, self._ellipse_minor_ratio))
            self.update()
            event.accept()
        else:
            super().wheelEvent(event)

    # ── Keyboard events ───────────────────────────────────────────────────────

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()

        if mods & Qt.ControlModifier and key == Qt.Key_Z:
            self._undo()
            return

        if key == Qt.Key_Escape:
            self.close()
            return

        if key == Qt.Key_Delete:
            self._active_points.clear()
            self.update()
            return

        if key == Qt.Key_Space:
            self._handle_space()
            return

    def _handle_space(self):
        if self.mode == self.MODE_OUTER:
            if len(self.outer_points) < 5:
                self._show_min_points_warning()
                return
            self._save_undo()   # Ctrl+Z can now revert back to outer ring mode
            self.outer_locked = True
            self.mode = self.MODE_INNER
            self.update()

        elif self.mode == self.MODE_INNER:
            if len(self.inner_points) < 5:
                self._show_min_points_warning()
                return
            self._show_result()

    def _show_min_points_warning(self):
        from PyQt5.QtWidgets import QMessageBox
        QMessageBox.warning(self, "點數不足", "至少需要 5 個點才能計算，請繼續點擊。")

    def _show_result(self):
        from result_dialog import ResultDialog
        dlg = ResultDialog(self.outer_points, self.inner_points, self.base_pixmap, self.panel, self)
        dlg.exec()

    def _make_ellipse_points(self, p1: QPoint, p2: QPoint) -> list:
        import math
        cx = (p1.x() + p2.x()) / 2.0
        cy = (p1.y() + p2.y()) / 2.0
        r_major = max(math.hypot(p2.x() - p1.x(), p2.y() - p1.y()) / 2.0, 10)
        r_minor = max(r_major * self._ellipse_minor_ratio, 5)
        angle = math.atan2(p2.y() - p1.y(), p2.x() - p1.x())
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        points = []
        for i in range(8):
            t = i * math.pi / 4
            lx = r_major * math.cos(t)   # local x along major axis
            ly = r_minor * math.sin(t)   # local y along minor axis
            x = cx + lx * cos_a - ly * sin_a
            y = cy + lx * sin_a + ly * cos_a
            points.append(QPoint(int(x), int(y)))
        return points

    def _draw_ellipse_preview(self, painter):
        import math
        from PyQt5.QtGui import QPainterPath
        p1, p2 = self._ellipse_drag_start, self._ellipse_drag_current
        cx = (p1.x() + p2.x()) / 2.0
        cy = (p1.y() + p2.y()) / 2.0
        r_major = max(math.hypot(p2.x() - p1.x(), p2.y() - p1.y()) / 2.0, 10)
        r_minor = max(r_major * self._ellipse_minor_ratio, 5)
        angle = math.atan2(p2.y() - p1.y(), p2.x() - p1.x())
        angle_deg = math.degrees(angle)

        color = self._active_color
        pen = QPen(color, LINE_WIDTH, Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        # Draw rotated ellipse outline using painter transform
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(angle_deg)
        path = QPainterPath()
        path.addEllipse(-r_major, -r_minor, r_major * 2, r_minor * 2)
        painter.drawPath(path)
        painter.restore()

        # Draw 8 preview points in world space
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        dot_color = QColor(color)
        dot_color.setAlpha(180)
        painter.setBrush(dot_color)
        painter.setPen(Qt.NoPen)
        for i in range(8):
            t = i * math.pi / 4
            lx = r_major * math.cos(t)
            ly = r_minor * math.sin(t)
            x = int(cx + lx * cos_a - ly * sin_a)
            y = int(cy + lx * sin_a + ly * cos_a)
            painter.drawEllipse(QPoint(x, y), POINT_RADIUS, POINT_RADIUS)
