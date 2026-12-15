"""V4.3，移動核對逾時後區分仍在下落與已自動鎖定。"""
from dataclasses import dataclass
from datetime import datetime
import json
from time import monotonic, sleep

import tetris_mac as base
import tetris_mac_v2_3 as old
import tetris_mac_v4 as v4
import tetris_mac_v4_1 as v41
import tetris_mac_v4_2 as v42
import v4_tracking as track
from v4_capture import capture
from v4_vision import occupied
from v41_control import Mac


@dataclass
class MatchStats(v42.MatchStats):
    alignment_losses: int = 0
    active_reacquired: int = 0


def reacquire(read, board, previous, timeout=1.65):
    """只讀判別。回傳已核對的同一塊，或以 None 轉交原本的自動鎖定檢查。"""
    deadline = monotonic() + timeout
    fixed = occupied(board)
    kind = previous.active[0]
    queue = previous.queue
    last = states = None
    while True:
        frame = read()
        # 必須直接看見至少兩個相符預覽，不計由歷史資料補齊的預覽。
        votes = sum(bool(a) and a == b for a, b in zip(queue, frame.queue))
        current = None
        if len(frame.cells) == len(fixed) + 4:
            if votes >= 2:
                current = track.matches(frame, fixed, kind, queue, allow_weak=True)
            if (track.consistent(last, current)
                    and old.actual_drop(board, *current.active) is not None):
                return current
        elif any(frame.queue) and queue[0]:
            # 一塊落地後固定格數會變動 4 - 10 × 消行數，不會等於原格數。
            # 只有合法落點及前移的 NEXT 同時符合時，才進入下塊核對。
            if states is None:
                states = track.alternatives(board, kind)
            if track.recover(frame, states, queue) is not None:
                return None
        if monotonic() >= deadline:
            raise v4.Stop(f"移動後無法確認 {kind} 仍活動或已鎖定，未再送鍵。"
                          f"固定格 {len(fixed)}，畫面 {len(frame.cells)} 格，NEXT {frame.queue}")
        last = current
        sleep(.016 if current else .009)


class Competition(v42.Competition):
    def align(self, view, move):
        try:
            return super().align(view, move)
        except track.Lost as error:
            self.stats.alignment_losses += 1
            self.log("align_timeout", previous=view.active, expected=view.queue,
                     target=(move.turns, move.col, move.row), detail=str(error))
            current = reacquire(self.io.read, self.board, view)
            if current is None:
                # 交由原 step 的 locked 分支以後續兩幀確認。此分支不會送空白鍵。
                raise
            self.stats.active_reacquired += 1
            self.log("same_piece", active=current.active, queue=current.queue)
            # 不重送先前的旋轉、平移或 HOLD。step 會從實際位置驗證硬降及核對結果。
            return current, False


def run(args):
    if not args.play:
        return v41.run(args)
    directory = base.ROOT / "v4_runs"
    directory.mkdir(exist_ok=True)
    filename = directory / datetime.now().strftime("%Y%m%d-%H%M%S-%f-v43.jsonl")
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
            data.update(version="4.3", event=event, wall_s=round(now-launch, 3), **fields)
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
            if io and v42.likely_topout(verified, io.last_frame):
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
