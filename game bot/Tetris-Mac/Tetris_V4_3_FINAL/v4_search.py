"""沿用 V2 的位元盤面。分數只供搜尋和離線比較，網站不接受任何分數輸入。"""
from dataclasses import dataclass
from heapq import nlargest
from itertools import takewhile
from operator import itemgetter
from time import perf_counter

import tetris_mac as base
import tetris_mac_v2 as v2


@dataclass(frozen=True, slots=True)
class Move:
    piece: str
    hold: bool
    turns: int
    col: int
    row: int
    after: tuple
    lines: int
    spin: bool = False


def reward(lines, b2b, combo, spin=False):
    """近似 Guideline 基礎消行分（不含等級、落下、完美消除）。"""
    if not lines:
        return 0, b2b, -1
    difficult = lines == 4 or spin
    points = (0, 800, 1200, 1600)[lines] if spin else (0, 100, 300, 500, 800)[lines]
    if difficult and b2b:
        points += points // 2
    return points + 50 * (combo + 1), difficult, combo + 1


def quality(cols):
    # 右側留井。低盤時鼓勵維持乾淨的九欄平台，高盤時轉為優先降高。
    h = [v.bit_length() for v in cols]
    high = max(h)
    holes = depth = 0
    for m, height in zip(cols, h):
        empty = (1 << height) - 1 - m
        if empty:
            holes += empty.bit_count()
            depth += height - (empty & -empty).bit_length()
    bump = sum(abs(a - b) for a, b in zip(h, h[1:9]))
    pits = sum(max(0, min(a, c) - b - 2)
               for a, b, c in zip([20] + h, h[:9], h[1:]))
    well = min(h[:9]) - h[9]
    return (-15 * holes - 1.25 * depth - 1.25 * bump - 3.6 * pits
            - .48 * high - .13 * sum(h) - 1.6 * max(0, high - 9) ** 2
            - 6 * h[9] + 2.8 * min(4, well) - 1.5 * max(0, well - 7))


def spin_slots(cols):
    """T 直向進入、順時針轉為朝下。只考慮不需要踢牆、已能消行的三角落。"""
    board = v2.decode(cols)
    shapes = base.rotations(base.SHAPES["T"])
    for col in range(8):
        start = base.drop_row(board, shapes[1], col + 1)
        if start is None:
            continue
        r = start + 1
        if not (board[r - 1][col] and board[r + 1][col] and board[r + 1][col + 2]):
            continue
        if not base.fits(board, shapes[2], r, col):
            continue
        after, lines = base.place_and_clear(board, shapes[2], r, col)
        if lines:
            yield 2, col, r, v2.encode(after), lines, True


def placements(cols, piece, spins):
    for entry in v2.candidates(cols, piece):
        yield (*entry, False)
    if piece == "T" and spins:
        yield from spin_slots(cols)


def choices(queue, stored, hold):
    if not queue:
        # 首次 HOLD 多消耗一個預覽。未知的第四個 NEXT 出現時仍能換回已知的庫存。
        if stored and hold:
            yield stored, True, (), None
        return
    current, rest = queue[0], queue[1:]
    yield current, False, rest, stored
    if hold and (stored or rest):
        alternate = stored or rest[0]
        if current != alternate:
            yield alternate, True, rest if stored else rest[1:], current


def choose(cols, piece, queue, stored=None, b2b=False, combo=-1, *,
           width=8, hold=True, spins=False, budget_ms=0):
    """保留每層前 width 個不同狀態。達軟時間預算時取最後一個完整層。"""
    upcoming = (piece, *takewhile(bool, queue[:3]))
    deadline = perf_counter() + budget_ms * .001 if budget_ms else None
    beam = [(0, cols, upcoming, stored, b2b, combo, 0., None)]
    for depth in range(len(upcoming)):
        layer = {}
        for _, before, queue, bank, chain, streak, gain, first in beam:
            if depth and deadline and perf_counter() >= deadline:
                return beam[0][-1]
            for kind, swap, rest, reserve in choices(queue, bank, hold):
                for turns, x, row, after, n, spin in placements(before, kind, spins):
                    points, new_chain, new_streak = reward(n, chain, streak, spin)
                    # 計入交換、按鍵及消行動畫的時間成本。
                    keys = turns + abs(x - (4 if kind == "O" else 3))
                    bonus = points * .034 - .30 * keys - 3.2 * swap - 2.8 * bool(n) - 4 * spin
                    if n and not new_chain and max(before).bit_length() < 10:
                        bonus -= 5 * n + (6 if chain else 3)
                    value = gain + (.94 ** depth) * bonus
                    key = (after, rest, reserve, new_chain, new_streak)
                    if key in layer and layer[key][-2] >= value:
                        continue
                    rank = value + quality(after) + 2.2 * (reserve == "I") + 1.8 * new_chain
                    root = first or Move(kind, swap, turns, x, row, after, n, spin)
                    layer[key] = (rank, *key, value, root)
        if not layer:
            return None if not depth else beam[0][-1]
        beam = nlargest(width, layer.values(), key=itemgetter(0))
    return beam[0][-1]
