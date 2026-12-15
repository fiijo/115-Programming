"""從已核對的盤面出發，只接受同一塊的合法落點和完整的下一塊。"""
from dataclasses import dataclass
from time import monotonic, sleep

import tetris_mac_v2 as v2
import tetris_mac_v2_3 as v23
from v4_vision import occupied


class Lost(RuntimeError):
    """未取得可信任的遊戲畫面。"""


@dataclass(frozen=True)
class View:
    active: tuple
    queue: tuple
    weak: bool = False
    uncertain_fixed: frozenset = frozenset()


def compatible(old, new):
    return all(not a or not b or a == b for a, b in zip(old, new))


def matches(frame, fixed, kind=None, queue=(), *, allow_weak=False):
    # 欠缺色彩證據時，須從前一幀已有的 NEXT 中確認至少兩個獨立預覽。
    proof = (allow_weak and kind and
             sum(bool(a) and a == b for a, b in zip(queue, frame.queue)) >= 2)
    active = frame.active(fixed, kind, geometry=proof)
    if (not active or (kind and kind != active[0]) or not any(frame.queue)
            or not compatible(queue, frame.queue)):
        return None
    # 僅核對上一步合法落點。整片閃白仍須等待。
    uncertain = frozenset(p for p in fixed if frame.cells[p] == "?")
    if "!" in frame.cells.values() or (len(fixed) > 4 and len(uncertain) == len(fixed)):
        return None
    weak = len(uncertain) > max(2, len(fixed) // 8) or sum(
        frame.cells[p] == "?" for p in frame.cells.keys() - fixed) > 2
    if weak and not proof:
        return None
    merged = tuple(a or b for a, b in zip(frame.queue, (*queue, None, None, None)))
    return View(active, merged, weak, uncertain)


def consistent(previous, current):
    return (previous and current and previous.active[:2] == current.active[:2]
            and previous.active[3] == current.active[3] and previous.active[2] <= current.active[2]
            and previous.queue == current.queue and previous.uncertain_fixed == current.uncertain_fixed)


def start(read, timeout=12, *, wait_new_game=False):
    # 新局沒有上一塊的 NEXT 可供比對。S 顏色不明時額外要求第三張一致畫面。
    deadline = monotonic() + timeout
    last = None
    streak = 0
    pregame = 0
    while True:
        frame = read()
        if wait_new_game and pregame < 2:
            # 避免把啟動程式前就已經在下落的第一塊視為新局。
            pregame = pregame + 1 if not any(frame.queue) and len(frame.cells) != 4 else 0
            if monotonic() >= deadline:
                raise Lost("等待開局前畫面逾時，未送出按鍵")
            sleep(.16)
            continue
        current = matches(frame, frozenset())
        if not current and all(frame.queue):
            shape = frame.active(frozenset(), "S", geometry=True)
            if shape and shape[0] == "S":
                current = View(shape, frame.queue, True)
        if current and all(current.queue) and current.active[1] == 0:
            kind, _, row, col = current.active
            if row <= (2 if wait_new_game else 6) and col == (4 if kind == "O" else 3):
                streak = streak + 1 if consistent(last, current) and last.weak == current.weak else 1
                if streak >= (3 if current.weak else 2):
                    return current
                last = current
            else:
                last = None
        else:
            last = None
        if monotonic() >= deadline:
            raise Lost("未確認新局、出生位置及三個 NEXT，請確認校正或重開新局")
        sleep(.035 if last else .16)


def locate(read, fixed, kind, queue, turn=None, col=None, timeout=.17):
    """旋轉或移動後核對。逾時只可回傳最後一幀中連續兩次驗證的實際位置。"""
    deadline = monotonic() + timeout
    previous = None
    while True:
        view = matches(read(), fixed, kind, queue, allow_weak=True)
        if view and (not view.weak or consistent(previous, view)):
            _, t, r, x = view.active
            if (turn is None or turn == t) and (col is None or col == x):
                return view, True
        if monotonic() >= deadline:
            if consistent(previous, view):
                return view, False
            raise Lost("旋轉或移動後無法確認活動方塊")
        previous = view
        sleep(.008)


def exchanged(read, fixed, old, held, timeout=.65):
    target = held or old.queue[0]
    if not target or old.active[0] == target:
        raise Lost("HOLD 結果無法區分")
    queue = old.queue if held else old.queue[1:]
    deadline = monotonic() + timeout
    previous = None
    while True:
        view = matches(read(), fixed, target, queue, allow_weak=True)
        if (view and view.active[1] == 0 and view.queue[0]
                and (not view.weak or consistent(previous, view))):
            return view
        previous = view
        if monotonic() >= deadline:
            raise Lost("HOLD 後未確認交換結果，不重送交換鍵")
        sleep(.012)


def alternatives(board, piece):
    states = {}
    for _, _, _, cols, n in v2.candidates(v2.encode(board), piece):
        after = v2.decode(cols)
        states[occupied(after)] = (after, n)
    return states


def recover(frame, states, queue):
    """穩定度由呼叫端跨幀確認。模稜兩可或預覽未前移時不可任意重建。"""
    if not queue[0] or not any(a and a == b for a, b in zip(queue[1:], frame.queue)):
        return None
    found = []
    for fixed, (after, n) in states.items():
        view = matches(frame, fixed, queue[0], queue[1:], allow_weak=True)
        if view:
            found.append((after, n, view))
            if len(found) > 1:
                return None
    return found[0] if found else None


def locked(read, before, piece, queue, predicted, timeout=1.45):
    """正常路徑一次確認。預覽誤認或自動鎖定時才檢查多幀。"""
    deadline = monotonic() + timeout
    fixed = occupied(predicted[0]) if predicted else None
    states = previous = None
    while True:
        frame = read()
        view = matches(frame, fixed, queue[0], queue[1:], allow_weak=True) if predicted else None
        if view and not view.weak and view.active[1] == 0:
            return *predicted, view, False
        result = (*predicted, view) if view and view.weak else None
        if predicted and not result:
            # 第一個預覽錯誤時，完整盤面、形狀和顏色、其餘預覽均須互相印證。
            view = matches(frame, fixed, None, queue[1:])
            if (view and view.active[1] == 0 and all(queue[1:])
                    and frame.queue[:2] == queue[1:]):
                result = (*predicted, view)
        if not result and any(frame.queue):
            if states is None:
                states = alternatives(before, piece)
            result = recover(frame, states, queue)
        if result:
            after, n, view = result
            key = (occupied(after), n, view.active[:2], view.active[3], view.queue, view.uncertain_fixed)
            if previous and key == previous[0] and view.active[2] >= previous[1]:
                return after, n, view, True
            previous = key, view.active[2]
        else:
            previous = None
        if monotonic() >= deadline:
            diff = sorted(fixed - frame.cells.keys()) if predicted else []
            raise Lost(f"落地後未取得唯一合法盤面，預期 {queue[0]}，看到 {len(frame.cells)} 格及 {frame.queue}，"
                       f"缺少固定格 {diff}，未知色 {list(frame.cells.values()).count('?')}")
        sleep(.014 if result else .009)


def align(read, press, board, view, target):
    """每批按鍵後核對，無法到達時沿用 V2.3 同方向的可達落點搜尋。"""
    fixed = occupied(board)
    piece, turn, _, _ = view.active
    t, x, r = target
    turns = (t - turn) % len(v2.FORMS[piece])
    if turns:
        for _ in range(turns):
            press("up")
        view, _ = locate(read, fixed, piece, view.queue, t)
    a = view.active
    drop = v23.actual_drop(board, piece, a[1], a[2], x) if v23.reachable(board, a, x) else None
    if a[1] != t or not drop or drop[0] != r:
        alt = v23.best_reachable(board, a, view.queue[0])
        if not alt:
            raise Lost("沒有可達落點")
        _, t, x, r = alt[:4]
    delta = x - a[3]
    batch_start = monotonic()
    for index in range(abs(delta)):
        if index and monotonic() - batch_start > .115:
            # 使用較慢的按鍵設定時，中途更新畫面，避免沿用過期座標。
            partial = a[3] + (index if delta > 0 else -index)
            view, ok = locate(read, fixed, piece, view.queue, t, partial)
            if not ok or not v23.reachable(board, view.active, x):
                return view
            batch_start = monotonic()
        press("right" if delta > 0 else "left")
    if delta or not turns:
        view, ok = locate(read, fixed, piece, view.queue, t, x)
        if not ok:
            # 漏鍵時只補一次短距離位移，已接近落地則以實際位置為準。
            a = view.active
            off = x - a[3]
            if (a[1] == t and 0 < abs(off) <= 2 and a[2] + 3 < r
                    and v23.reachable(board, a, x)):
                for _ in range(abs(off)):
                    press("right" if off > 0 else "left")
                view, _ = locate(read, fixed, piece, view.queue, t, x)
    return view


def finish_spin(read, press, board, view, move):
    """直向 T 到達入口底部後才旋轉。每一格輕降皆須核對，禁止盲轉或長按。"""
    fixed = occupied(board)
    for _ in range(20):
        _, t, r, x = view.active
        if t != 1 or x != move.col + 1 or r >= move.row:
            break
        if r == move.row - 1:
            press("up")
            view, ok = locate(read, fixed, "T", view.queue, 2, move.col)
            return view, ok and view.active[2] == move.row
        press("down")
        view, _ = locate(read, fixed, "T", view.queue, t, x)
        if view.active[2] <= r:
            break
    return view, False
