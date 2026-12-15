"""V4.2，高等級加速 I 塊進井，保留 V4.1 的焦點與落地核對。"""
from dataclasses import dataclass
from datetime import datetime
import json
from time import monotonic

import tetris_mac as base
import tetris_mac_v2 as bits
import tetris_mac_v2_3 as old
import tetris_mac_v4 as v4
import tetris_mac_v4_1 as v41
import v4_tracking as track
from v4_capture import capture
from v4_search import Move
from v41_control import Mac, Pacing, Player, Stats


@dataclass
class MatchStats(Stats):
    well_attempts: int = 0
    well_confirmed: int = 0
    well_blocked: int = 0


class Timing(Pacing):
    """高重力時提早尋找首幀，避免沿用低速時的等待時間。"""
    def __init__(self, stats):
        super().__init__()
        self.stats = stats

    def remaining(self, since, clear):
        if self.stats.lines < 100:
            return super().remaining(since, clear)
        lead = .145 if clear else .050
        return max(0., min(self.delay[bool(clear)], lead) - (monotonic() - since))


def well_move(cols, hold=False):
    """只接受右井能消四行的實際落點。"""
    if cols[9] or not all(m & 15 == 15 for m in cols[:9]):
        return None
    return Move("I", hold, 1, 9, 16, tuple(m >> 4 for m in cols), 4)


def path(board, active):
    """檢查目前高度的橫移通道。出生的橫 I 順轉後左緣向右兩欄。"""
    piece, turn, row, col = active
    if piece != "I" or turn not in (0, 1):
        return None
    if turn == 0:
        if col != 3 or not base.fits(board, base.SHAPES["I"], row, col):
            return None
        vertical = ("I", 1, max(0, row - 1), col + 2)
    else:
        vertical = active
    if not old.reachable(board, vertical, 9):
        return None
    return (() if turn else ("up",)) + ("right",) * (9 - vertical[3])


def likely_topout(verified, frame):
    """只在堆疊確實堵住預期出生區且預覽消失時，才標記疑似觸頂。"""
    if not verified or frame is None or any(frame.queue):
        return False
    cols = verified["predicted"]
    piece = verified["expected"][0]
    if piece not in base.SHAPES or max(cols).bit_length() < 19:
        return False
    if len(frame.cells) >= sum(m.bit_count() for m in cols) // 2:
        return False
    return not base.fits(bits.decode(cols), base.SHAPES[piece], 0, 4 if piece == "O" else 3)


class Competition(Player):
    def __init__(self, io, args, stats, log):
        super().__init__(io, args, stats, log)
        self.pacing = Timing(stats)

    def pressure(self):
        return self.stats.lines >= 100 or max(self.pos.cols).bit_length() >= 10

    def decide(self, view):
        start = monotonic()
        piece = view.active[0]
        if self.pressure() and not view.weak and all(view.queue):
            can_swap = not self.args.no_hold and (self.pos.bank or view.queue[0]) == "I"
            move = well_move(self.pos.cols, piece != "I")
            if move and ((piece == "I" and path(self.board, view.active) is not None)
                         or (piece != "I" and can_swap and
                             path(self.board, ("I", 0, 1, 3)) is not None)):
                self.planner.pending = None
                self.stats.decisions += 1
                self.stats.decision_ms += (monotonic() - start) * 1000
                return move
        return super().decide(view)

    def align(self, view, move):
        if (not self.pressure() or move.piece != "I" or move.lines != 4 or
                move.col != 9 or view.weak or not all(view.queue)):
            return super().align(view, move)
        route = path(self.board, view.active)
        # 慢鍵或通道不明時仍採逐段核對。HOLD 後使用換出來的實際畫面重新判斷。
        if route is None or len(route) * (self.args.key_ms + 7) > 145:
            return super().align(view, move)
        self.stats.well_attempts += 1
        origin = view.active
        for key in route:
            self.io.press(key)
        view, ok = self.locate(view, 1, 9)
        if not ok:
            a = view.active
            # 接地也可能在鎖定延遲內合法平移。只在剩餘通道全空時補一批。
            if (a[1] == 1 and 0 < 9 - a[3] <= 3 and not view.weak
                    and old.reachable(self.board, a, 9)):
                self.stats.corrections += 1
                self.shift(a[3], 9)
                view, ok = self.locate(view, 1, 9)
        if ok:
            self.stats.well_confirmed += 1
        else:
            self.stats.well_blocked += 1
        self.log("well", origin=origin, observed=view.active, matched=ok)
        # V4.1 step 仍會從最後核對位置重算落點，再決定能不能硬降。
        return view, False


def run(args):
    if not args.play:
        return v41.run(args)
    directory = base.ROOT / "v4_runs"
    directory.mkdir(exist_ok=True)
    filename = directory / datetime.now().strftime("%Y%m%d-%H%M%S-%f-v42.jsonl")
    stats = MatchStats()
    launch = monotonic()
    started = io = verified = None
    code, reason = 1, "未完成"
    with filename.open("x", encoding="utf-8") as output:
        def log(event, **fields):
            nonlocal verified
            if event == "verified":
                verified = fields
            elif event == "lock":
                verified = None
            now = monotonic()
            if started is None:
                stats.setup_captures, stats.setup_capture_ms = stats.captures, stats.capture_ms
            data = stats.report(now - started if started is not None else 0.)
            data.update(version="4.2", event=event, wall_s=round(now-launch, 3), **fields)
            print(json.dumps(data, ensure_ascii=False), file=output, flush=True)
            return data

        print("本局紀錄", filename, flush=True)
        log("launch", settings=vars(args))
        try:
            cfg = base.load_config()
            with capture(cfg, args.backend) as grab:
                io = Mac(cfg, grab, args, stats)
                if args.wait_new_game:
                    print("請在 PLAY 畫面停一秒再開全新一局。", flush=True)
                io.ready()
                view = track.start(io.read, timeout=180 if args.wait_new_game else 25,
                                   wait_new_game=args.wait_new_game)
                print("已核對首塊", view.active, "NEXT", view.queue, flush=True)
                stats.setup_captures, stats.setup_capture_ms = stats.captures, stats.capture_ms
                started = monotonic()
                if args.seconds:
                    io.deadline = started + args.seconds
                log("ready", active=view.active, queue=view.queue)
                reason = Competition(io, args, stats, log).play(view)
                code = 0
        except KeyboardInterrupt:
            reason, code = "Ctrl+C 緊急停止", 130
        except track.Lost as error:
            if io and likely_topout(verified, io.last_frame):
                reason = "疑似觸頂，下一塊出生區被擋且預覽已消失，已停止輸入"
                log("topout", detail=str(error))
                code = 0
            else:
                reason = str(error)
        except v4.Stop as error:
            reason = str(error)
            if reason == "已達選用的測試時間":
                code = 0
        except Exception as error:
            reason = f"{type(error).__name__} {error}"
        finally:
            frame = io.last_frame if io else None
            last = log("stop", reason=reason, board=frame.rows() if frame else None,
                       queue=frame.queue if frame else None)
            print(f"已核對 {stats.pieces} 塊，{stats.lines} 行，四行消除 {stats.quads} 次，"
                  f"{last['elapsed_s']:.2f} 秒，每秒 {last['pps']:.2f} 塊。")
            print("停止原因", reason, flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(run(v41.parse()))
