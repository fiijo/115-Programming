"""V4.1 控制流程，僅接受可驗證的畫面。"""
from dataclasses import dataclass, replace
from time import monotonic, sleep

import tetris_mac as base
import tetris_mac_v2 as bits
import tetris_mac_v2_3 as old
import tetris_mac_v4 as v4
import v4_tracking as track
from v4_vision import occupied
from v41_search import Options, Planner, Position, reachable_move, rotation


@dataclass
class Stats(v4.Stats):
    precomputed: int = 0
    prepare_ms: float = 0.
    corrections: int = 0
    urgent: int = 0
    ccw_keys: int = 0
    batches: int = 0
    next_frames: int = 0
    auto_locks: int = 0
    clear_wait_ms: float = 0.
    lock_wait_ms: float = 0.


class Mac(v4.Mac):
    # Z 為網站預設逆時針鍵，繼承 V4 的焦點、修飾鍵、畫面時效和緊急停止檢查。
    codes = dict(v4.Mac.codes, z=6)

    def press(self, key):
        if self.deadline and monotonic() >= self.deadline:
            raise v4.Stop("已達選用的測試時間")
        super().press(key)


class Pacing:
    """從硬降前算起。分別估計一般鎖定和消行後最合適的第一次取樣時刻。"""
    def __init__(self):
        self.delay = [.078, .125]

    def remaining(self, since, clear):
        return max(0., self.delay[bool(clear)] - (monotonic() - since))

    def observe(self, clear, frames):
        i = bool(clear)
        lower, upper = (.075, .23) if clear else (.043, .102)
        change = -.006 if frames == 1 else min(.022, .005 + .006 * (frames - 2))
        self.delay[i] = max(lower, min(upper, self.delay[i] + change))


class Player:
    def __init__(self, io, args, stats, log):
        self.io, self.args, self.stats, self.log = io, args, stats, log
        self.pacing = Pacing()
        self.planner = Planner(Options(width=args.width, hold=not args.no_hold,
                                       ccw=not args.cw_only, spins=args.spins), args.budget_ms)
        self.ccw_seen = False
        self.board = base.empty_board()
        self.pos = Position((0,) * 10)

    def locate(self, view, turn, col=None):
        fixed = occupied(self.board)
        # 只有兩幀一致才允許提前發現漏鍵，最後一幀不可信就等候新畫面。
        args = (self.io.read, fixed, view.active[0], view.queue, turn, col)
        try:
            return track.locate(*args, timeout=.080)
        except track.Lost:
            return track.locate(*args, timeout=.095)

    def safe_move(self, view):
        move = reachable_move(self.board, view.active, self.pos)
        if not move:
            raise track.Lost("無可確認的同方向落點")
        return move

    def shift(self, start, dest):
        for _ in range(abs(dest - start)):
            self.io.press("right" if dest > start else "left")

    def align(self, view, move):
        """高空且橫移通道無障礙才合併旋轉和位移，最後仍由完整盤面驗證。"""
        piece, turn, row, col = view.active
        if move.spin:
            approach = (1, move.col + 1, move.row - 1)
            view = track.align(self.io.read, self.io.press, self.board, view, approach)
            return track.finish_spin(self.io.read, self.io.press, self.board, view, move)
        if turn != 0:
            # 非出生方向可能來自上塊自動鎖定。保留實際方向，不推測樞紐。
            move = self.safe_move(view)
        target, x, landing = move.turns, move.col, move.row
        keys, origin = rotation(piece, target, self.planner.options.ccw)
        if turn == target:
            keys = ()
        free = 20 - max(self.pos.cols).bit_length() - row
        use_z = keys == ("z",)
        if use_z:
            self.stats.ccw_keys += 1
        # 僅限離堆疊至少十格、有足夠時間完成一批按鍵、且出生欄正確。
        combine = (keys and origin != x and free >= 10 and not view.weak
                   and col == 3 and (not use_z or self.ccw_seen)
                   and (len(keys) + abs(x - origin)) * (self.args.key_ms + 7) <= 145
                   and self.stats.lines < 80)
        for key in keys:
            self.io.press(key)
        if combine:
            self.stats.batches += 1
            self.shift(origin, x)
            view, ok = self.locate(view, target, x)
        else:
            if keys:
                view, rotated = self.locate(view, target)
                if use_z:
                    self.ccw_seen = rotated
                    if not rotated:
                        self.planner.options = replace(self.planner.options, ccw=False)
                        self.planner.pending = None
                        self.log("ccw_off", observed=view.active)
                _, turn, row, col = view.active
            dest = old.actual_drop(self.board, piece, turn, row, x) if (
                turn == target and old.reachable(self.board, view.active, x)) else None
            if not dest or dest[0] != landing:
                alt = self.safe_move(view)
                target, x, landing = alt.turns, alt.col, alt.row
            if col == x and keys:
                return view, False
            # 慢速設定下交給 V4 分段位移及中途核對。
            if abs(x - col) * (self.args.key_ms + 7) > 155:
                return track.align(self.io.read, self.io.press, self.board, view,
                                   (target, x, landing)), False
            self.shift(col, x)
            view, ok = self.locate(view, target, x)
        if not ok:
            _, observed, r, now = view.active
            if (observed == target and 0 < abs(x - now) <= 3 and r + 3 < landing
                    and old.reachable(self.board, view.active, x)):
                self.stats.corrections += 1
                self.shift(now, x)
                view, _ = self.locate(view, target, x)
        return view, False

    def decide(self, view):
        kind, turn, row, _ = view.active
        room = 20 - max(self.pos.cols).bit_length() - row
        self.stats.incomplete_next += int(not all(view.queue))
        start = monotonic()
        if turn or room <= 5:
            self.stats.urgent += 1
            self.planner.pending = None
            move = self.safe_move(view)
        elif not view.queue[0]:
            # 不能用不明的預覽去執行第一次 HOLD。
            self.planner.pending = None
            move = Planner(replace(self.planner.options, hold=False)).choose(self.pos, kind, ())
        else:
            move = self.planner.choose(self.pos, kind, view.queue)
        self.stats.decisions += 1
        self.stats.decision_ms += (monotonic() - start) * 1000
        self.stats.precomputed = self.planner.hits
        if not move:
            raise v4.Stop("沒有合法落點")
        return move

    def step(self, view):
        original = view.active[0]
        move = self.decide(view)
        if move.hold:
            self.io.press("c")
            view = track.exchanged(self.io.read, occupied(self.board), view, self.pos.bank)
            if view.active[0] != move.piece:
                raise v4.Stop("HOLD 核對不符")
            self.stats.swaps += 1
        stored = original if move.hold else self.pos.bank
        spin, predicted = False, None
        try:
            view, spin = self.align(view, move)
        except track.Lost:
            # 重力可能已鎖定，禁止補按空白鍵，僅讀取畫面重新同步。
            self.log("lost", piece=move.piece, expected=view.queue)
        else:
            active = view.active
            drop = old.actual_drop(self.board, *active)
            if not drop or active[0] != move.piece:
                raise v4.Stop("實際位置未通過硬降核對")
            row, after, n = drop
            target = move.turns, move.col, move.row
            if (active[1], active[3], row) != target:
                self.stats.fallbacks += 1
                spin = False
            predicted = after, n
            cols = bits.encode(after)
            self.log("verified", active=active, landing=row, predicted=cols,
                     expected=view.queue, target=target, removed=n)
            since = monotonic()
            self.io.press("space")
            self.stats.hard_drops += 1
            # 以實測硬降結果預先搜尋，必須等下一塊和整盤通過才准使用。
            forecast = self.pos.advance(original, replace(move, after=cols, lines=n, spin=spin))
            begin = monotonic()
            self.planner.prepare(forecast, view.queue)
            duration = (monotonic() - begin) * 1000
            self.stats.prepare_ms += duration
            self.stats.decision_ms += duration
            sleep(self.pacing.remaining(since, n))
        if not predicted:
            since = monotonic()
        count = self.stats.captures
        after, n, new, recovered = track.locked(self.io.read, self.board, move.piece,
                                               view.queue, predicted)
        frames = self.stats.captures - count
        self.stats.next_frames += frames
        elapsed = (monotonic() - since) * 1000
        if n:
            self.stats.clear_wait_ms += elapsed
        else:
            self.stats.lock_wait_ms += elapsed
        if predicted and not recovered:
            self.pacing.observe(n, frames)
        if recovered:
            self.stats.recoveries += 1
            self.planner.pending = None
            spin = False
        if predicted is None:
            self.stats.auto_locks += 1
        self.stats.pieces += 1
        self.stats.lines += n
        self.stats.quads += int(n == 4)
        self.stats.spins += int(spin)
        _, chain, streak = v4.reward(n, self.pos.chain, self.pos.streak, spin)
        self.board = after
        self.pos = Position(bits.encode(after), stored, chain, streak)
        self.log("lock", piece=move.piece, hold=move.hold, removed=n, queue=new.queue,
                 actual_next=new.active[0], recovered=recovered, spin=spin, frames=frames,
                 lock_ms=round(elapsed, 2), weak=new.weak)
        return new

    def play(self, view):
        while not self.args.limit or self.stats.pieces < self.args.limit:
            view = self.step(view)
            if self.stats.pieces % 25 == 0:
                print(f"已核對 {self.stats.pieces} 塊，消行 {self.stats.lines}，四行消除 {self.stats.quads}", flush=True)
        return f"已達 {self.args.limit} 塊並完成最後核對"
