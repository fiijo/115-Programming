"""V4.1。保留 V4 落點偏好，快取盤面評分並在動畫期間預先展開搜尋。"""
from dataclasses import dataclass
from functools import lru_cache
from heapq import nlargest
from itertools import takewhile
from operator import itemgetter
from time import perf_counter

import tetris_mac_v2 as bits
import tetris_mac_v2_3 as old
from v4_search import Move, choices, placements, quality, reward


score_board = lru_cache(maxsize=16384)(quality)


def rotation(piece, turns, ccw):
    """由出生方向旋轉時的按鍵及旋轉後左界，實際位置仍由截圖確認。"""
    if turns == 3 and ccw:
        return ("z",), 3
    origin = 4 if piece == "O" else 3
    if turns == 1:
        origin += 2 if piece == "I" else 1
    return ("up",) * turns, origin


@lru_cache(maxsize=512)
def costs(piece, turns, x, ccw):
    keys, origin = rotation(piece, turns, ccw)
    return len(keys) + abs(origin - x)


@dataclass(frozen=True, slots=True)
class Position:
    cols: tuple
    bank: str | None = None
    chain: bool = False
    streak: int = -1

    def advance(self, current, move):
        _, chain, streak = reward(move.lines, self.chain, self.streak, move.spin)
        return Position(move.after, current if move.hold else self.bank, chain, streak)


@dataclass(frozen=True, slots=True)
class Options:
    width: int = 8
    hold: bool = True
    ccw: bool = True
    key_cost: float = .30
    swap_cost: float = 3.2
    spins: bool = False
    route_cost: bool = False


def _initial(pos):
    return [(0., pos.cols, 0, pos.bank, pos.chain, pos.streak, 0., None)]


def _expand(beam, seq, depth, opt, deadline):
    layer = {}
    discount = .94 ** depth
    for _, before, index, bank, chain, streak, gain, first in beam:
        if depth and deadline and perf_counter() >= deadline:
            return None
        low = max(before).bit_length() < 10
        for kind, swap, _, reserve in choices(seq[index:], bank, opt.hold):
            following = index + 1 + int(swap and bank is None)
            for turns, x, row, after, n, spin in placements(before, kind, opt.spins):
                points, new_chain, combo = reward(n, chain, streak, spin)
                # 實測過度偏好短路徑會犧牲四行消除，預設保留 V4 原本的中央偏好。
                keys = (costs(kind, turns, x, opt.ccw) if opt.route_cost
                        else turns + abs(x - (4 if kind == "O" else 3)))
                cost = opt.key_cost * keys + opt.swap_cost * swap
                bonus = points * .034 - cost - 2.8 * bool(n) - 4 * spin
                if n and not new_chain and low:
                    bonus -= 5 * n + (6 if chain else 3)
                value = gain + discount * bonus
                key = (after, following, reserve, new_chain, combo)
                duplicate = layer.get(key)
                if duplicate and duplicate[-2] >= value:
                    continue
                rank = value + score_board(after) + 2.2 * (reserve == "I") + 1.8 * new_chain
                root = first or Move(kind, swap, turns, x, row, after, n, spin)
                layer[key] = (rank, *key, value, root)
    return nlargest(opt.width, layer.values(), key=itemgetter(0))


class Planner:
    """硬降後利用動畫空檔預先展開兩層。盤面、庫存、連擊或預覽變動就作廢。"""
    def __init__(self, options=Options(), budget_ms=18):
        self.options = options
        self.budget_ms = budget_ms
        self.pending = None
        self.hits = 0

    def prepare(self, pos, queue):
        self.pending = None
        if len(queue) != 3 or not all(queue):
            return
        deadline = perf_counter() + min(self.budget_ms or 10, 10) * .001
        beam = _initial(pos)
        for depth in range(2):
            beam = _expand(beam, queue, depth, self.options, deadline)
            if not beam:
                return
        self.pending = (pos, tuple(queue), beam)

    def choose(self, pos, piece, queue):
        seq = (piece, *takewhile(bool, queue[:3]))
        deadline = perf_counter() + self.budget_ms * .001 if self.budget_ms else None
        pending, self.pending = self.pending, None
        if pending and pending[:2] == (pos, seq[:3]):
            beam, begin = pending[2], 2
            self.hits += 1
        else:
            beam, begin = _initial(pos), 0
        for depth in range(begin, len(seq)):
            result = _expand(beam, seq, depth, self.options, deadline)
            if not result:
                break
            beam = result
        return beam[0][-1]


def reachable_move(board, active, pos):
    """高度不足時直接從看到的位置列舉可平移的同向落點，不假設能穿越障礙。"""
    kind, turns, row, col = active
    best = None
    value = float("-inf")
    for x in range(11 - bits.FORMS[kind][turns][2]):
        if not old.reachable(board, active, x):
            continue
        drop = old.actual_drop(board, kind, turns, row, x)
        if not drop:
            continue
        y, after, n = drop
        cols = bits.encode(after)
        points = reward(n, pos.chain, pos.streak)[0]
        rank = score_board(cols) + .034 * points - .8 * abs(col - x)
        if rank > value:
            value = rank
            best = Move(kind, False, turns, x, y, cols, n)
    return best
