import os
import csv
import datetime
from PIL import Image, ImageDraw
from PyQt5.QtCore import QPoint
from PyQt5.QtWidgets import QApplication

from contour import verdict


def _csv_path(photos_dir: str) -> str:
    return os.path.join(photos_dir, "pvs_records.csv")


def _ensure_csv_headers(photos_dir: str):
    path = _csv_path(photos_dir)
    if not os.path.exists(path):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow([
                "時間", "格號", "圖檔名",
                "外圈面積(px²)", "內圈面積(px²)",
                "卵質占比(PVS值)", "判定"
            ])


def save_record(photos_dir: str, filename: str, well_no: int,
                outer_area: float, inner_area: float, ratio: float,
                screenshot_pil: Image.Image,
                outer_pts: list[QPoint], inner_pts: list[QPoint]) -> str:
    """存標註圖（檔名由呼叫端決定）+ CSV 一列。回傳圖檔完整路徑。"""

    now = datetime.datetime.now()
    time_str = now.strftime("%Y-%m-%d %H:%M:%S")
    verd = verdict(ratio)

    img = screenshot_pil.copy()
    draw = ImageDraw.Draw(img)

    def draw_contour(pts, color):
        if len(pts) < 2:
            return
        # 把平滑曲線取樣成密集折線再用 PIL 畫
        from contour import make_smooth_path
        from PyQt5.QtGui import QTransform
        if len(pts) >= 3:
            path = make_smooth_path(pts)
            polygon = path.toFillPolygon(QTransform())
            coords = [(p.x(), p.y()) for p in polygon]
        else:
            coords = [(p.x(), p.y()) for p in pts]
        draw.line(coords + [coords[0]], fill=color, width=3)
        for p in pts:
            x, y = p.x(), p.y()
            draw.ellipse([x - 6, y - 6, x + 6, y + 6], fill=color)

    draw_contour(outer_pts, (255, 68, 68))
    draw_contour(inner_pts, (255, 170, 0))

    try:
        from PIL import ImageFont
        font = ImageFont.truetype("msjh.ttc", 48)
    except Exception:
        font = None

    text = f"Well {well_no}: PVS={ratio}%  {verd}"
    draw.rectangle([0, 0, 720, 68], fill=(0, 0, 0))
    draw.text((8, 10), text, fill=(255, 255, 255), font=font)

    img_path = os.path.join(photos_dir, filename)
    img.save(img_path, "JPEG", quality=92)

    _ensure_csv_headers(photos_dir)
    _write_csv_row_safe(photos_dir, [
        time_str, well_no, filename,
        round(outer_area, 1), round(inner_area, 1),
        ratio, verd
    ])

    return img_path


def _write_csv_row_safe(photos_dir: str, row):
    """寫入 CSV 一列；檔案被 Excel 鎖住時丟出 IOError。"""
    path = _csv_path(photos_dir)
    try:
        with open(path, "a", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(row)
    except PermissionError:
        raise IOError(
            "CSV 紀錄檔正在被 Excel 使用中。\n"
            "請先關閉 Excel，再點擊「確認存檔」。"
        )


def copy_to_clipboard(well_no: int, ratio: float, verd: str):
    text = f"格{well_no:02d}, PVS: {ratio}%, {verd}"
    QApplication.clipboard().setText(text)
