from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QPainterPath, QTransform

# 卵質占比 ≤ 此值 → 判定為「PVS 大」（全程式唯一定義處）
PVS_THRESHOLD = 70.0


def verdict(ratio: float) -> str:
    return "PVS大" if ratio <= PVS_THRESHOLD else "正常"


def make_smooth_path(points: list[QPoint]) -> QPainterPath | None:
    """
    Catmull-Rom spline through all points, returns a closed QPainterPath.
    With < 3 points returns a simple line; with < 2 returns None.
    """
    n = len(points)
    if n < 2:
        return None
    if n == 2:
        path = QPainterPath()
        path.moveTo(points[0].x(), points[0].y())
        path.lineTo(points[1].x(), points[1].y())
        path.closeSubpath()
        return path

    # For a closed curve add one phantom point on each end
    ext = [points[-1]] + list(points) + [points[0], points[1]]

    path = QPainterPath()
    path.moveTo(ext[1].x(), ext[1].y())

    for i in range(n):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        # Catmull-Rom → cubic Bezier control points
        cp1x = p1.x() + (p2.x() - p0.x()) / 6.0
        cp1y = p1.y() + (p2.y() - p0.y()) / 6.0
        cp2x = p2.x() - (p3.x() - p1.x()) / 6.0
        cp2y = p2.y() - (p3.y() - p1.y()) / 6.0
        path.cubicTo(cp1x, cp1y, cp2x, cp2y, p2.x(), p2.y())

    path.closeSubpath()
    return path


def compute_area(qt_points: list[QPoint]) -> float:
    """Return pixel area of the smooth closed contour."""
    if len(qt_points) < 3:
        return 0.0
    path = make_smooth_path(qt_points)
    if path is None:
        return 0.0
    # Sample a dense polygon from the smooth curve, then apply Shoelace formula
    polygon = path.toFillPolygon(QTransform())
    coords = [(p.x(), p.y()) for p in polygon]
    n = len(coords)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += coords[i][0] * coords[j][1]
        area -= coords[j][0] * coords[i][1]
    return abs(area) / 2.0


def compute_pvs_ratio(outer_points: list[QPoint], inner_points: list[QPoint]) -> float | None:
    """Return PVS ratio as a percentage (0–100), or None if invalid."""
    outer_area = compute_area(outer_points)
    inner_area = compute_area(inner_points)
    if outer_area <= 0:
        return None
    return round((inner_area / outer_area) * 100.0, 1)
