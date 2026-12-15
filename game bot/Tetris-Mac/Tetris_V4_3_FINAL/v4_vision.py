"""遊戲區域的顏色、形狀、三個 NEXT 辨識，無輸入事件。"""
from collections import Counter
from colorsys import rgb_to_hsv
from dataclasses import dataclass
from functools import lru_cache

import tetris_mac as base
from tetris_mac_v2_2 import HUES
from v4_capture import layout, scale_for


@lru_cache(maxsize=8192)
def color(rgb):
    if max(rgb) < 101:
        return None  # 淡影和落下時的短暫殘影
    hue, sat, _ = rgb_to_hsv(*rgb)
    # NEXT 色票與棋盤明暗面不同。綠色可偏黃或偏青，須明顯高於紅、藍。
    red, green, blue = rgb
    if green >= max(red, blue) + 19 and sat >= .23 and 78 <= hue * 360 <= 156:
        return "S"
    if sat < .12:
        return "!"  # 白色消行閃光或遮罩，形狀即使吻合也不作為證據
    if sat < .38:
        return "?"
    distance, kind = min((abs((hue * 360 - value + 180) % 360 - 180), k)
                         for k, value in HUES.items())
    return kind if distance <= 17 else "?"


SHAPES = {}
for piece, matrix in base.SHAPES.items():
    for turn, form in enumerate(base.rotations(matrix)):
        offsets = tuple((r, c) for r, line in enumerate(form)
                        for c, filled in enumerate(line) if filled)
        SHAPES[offsets] = piece, turn


@dataclass
class Frame:
    cells: dict  # (列, 欄) -> 顏色代表的種類
    queue: tuple

    def active(self, fixed, expected=None, *, geometry=False):
        if len(self.cells) != len(fixed) + 4 or not fixed.issubset(self.cells):
            return None
        delta = sorted(self.cells.keys() - fixed)
        row = delta[0][0]
        col = min(c for r, c in delta)
        shape = SHAPES.get(tuple((r - row, c - col) for r, c in delta))
        if not shape:
            return None
        colors = [self.cells[p] for p in delta]
        # 只有已知種類才允許高光造成的未知格。另一種實色始終是衝突。
        if any(k not in (shape[0], "?") for k in colors):
            return None
        if "?" in colors and (expected != shape[0] or (not geometry and colors.count(shape[0]) < 2)):
            return None
        return (*shape, row, col)

    def rows(self):
        return ["".join(self.cells.get((r, c), ".") for c in range(10)) for r in range(20)]


def occupied(board):
    return frozenset((r, c) for r, line in enumerate(board) for c, v in enumerate(line) if v)


def preview(px, points):
    votes = Counter(color(px[p]) for p in points)
    votes.pop(None, None)
    if not votes:
        return None
    kind, count = votes.most_common(1)[0]
    if kind in HUES and count >= max(7, len(points) * .075) and count > 2 * (sum(votes.values()) - count):
        return kind
    return None


class Reader:
    def __init__(self, cfg, size):
        rect, previews = layout(cfg)
        self.size = size
        sx, sy = scale_for(size, rect)
        x, y, _, bottom = rect

        def point(a, b):
            return int((a - x) * sx), int((b - y) * sy)

        self.grid = {}
        d = (bottom - y) / 20 * .16
        for r in range(20):
            for c in range(10):
                a, b = base.center(cfg, r, c)
                self.grid[r, c] = tuple(point(a + i, b + j)
                                       for i, j in ((0, 0), (d, 0), (-d, 0), (0, d), (0, -d)))
        self.boxes = [tuple(point(i, j) for i in range(a + 2, c, 3) for j in range(b + 2, d, 3))
                      for a, b, c, d in previews]

    def read(self, im):
        if im.size != self.size or im.mode != "RGB":
            raise ValueError("畫面尺寸或格式改變，請重新檢查校正")
        px = im.load()
        cells = {}
        for pos, points in self.grid.items():
            # 三點一致即省掉其餘兩點。保留未知格供跨幀確認。
            a, b, c = color(px[points[0]]), color(px[points[1]]), color(px[points[2]])
            if a == b == c:
                kind = a
            else:
                votes = [a, b, c, color(px[points[3]]), color(px[points[4]])]
                kind, count = Counter(votes).most_common(1)[0]
                if count < 3:
                    kind = "?"
            if kind:
                cells[pos] = kind
        return Frame(cells, tuple(preview(px, pts) for pts in self.boxes))
