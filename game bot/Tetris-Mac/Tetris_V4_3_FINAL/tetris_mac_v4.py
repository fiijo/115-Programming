"""Mac 競賽版。僅供 Chrome 的 https://play.tetris.com/?1796087706 使用。"""
import argparse
from dataclasses import dataclass, asdict
from datetime import datetime
import json
import math
from time import monotonic, sleep

import tetris_mac as base
import tetris_mac_v2 as v2
import tetris_mac_v2_3 as v23
from v4_capture import benchmark, capture, layout
from v4_search import choose, reward
from v4_vision import Reader, occupied
import v4_tracking as track


class Stop(RuntimeError):
    pass


@dataclass
class Stats:
    pieces: int = 0
    hard_drops: int = 0
    lines: int = 0
    quads: int = 0
    swaps: int = 0
    spins: int = 0
    recoveries: int = 0
    fallbacks: int = 0
    incomplete_next: int = 0
    captures: int = 0
    capture_ms: float = 0.
    setup_captures: int = 0
    setup_capture_ms: float = 0.
    vision_ms: float = 0.
    decisions: int = 0
    decision_ms: float = 0.
    keys: int = 0

    def report(self, elapsed):
        count = self.captures - self.setup_captures
        in_game_ms = self.capture_ms - self.setup_capture_ms
        return dict(**asdict(self), elapsed_s=round(elapsed, 3),
                    pps=round(self.pieces / elapsed, 3) if elapsed > 0 else 0,
                    play_captures=count, play_capture_ms=round(in_game_ms, 3),
                    avg_play_capture_ms=round(in_game_ms / max(1, count), 3),
                    avg_capture_ms=round(self.capture_ms / max(1, self.captures), 3),
                    avg_decision_ms=round(self.decision_ms / max(1, self.decisions), 3))


class Mac:
    """僅送出遊戲按鍵。不移動滑鼠、不切換視窗、不讀取網頁內部資料。"""
    codes = {"space": 49, "left": 123, "right": 124, "up": 126, "down": 125, "c": 8}

    def __init__(self, cfg, grab, args, stats):
        import AppKit
        import Quartz
        self.q = Quartz
        self.appkit = AppKit
        self.workspace = AppKit.NSWorkspace.sharedWorkspace()
        self.cfg, self.grab, self.args, self.stats = cfg, grab, args, stats
        self.window = self.reader = self.deadline = self.last_frame = None
        self.latest = 0
        self.rect = layout(cfg)[0]

    def front(self):
        q = self.q
        # 命令列沒有持續運行的 AppKit 事件迴圈，先收取應用程式切換通知。
        kit = self.appkit
        kit.NSRunLoop.currentRunLoop().runUntilDate_(kit.NSDate.dateWithTimeIntervalSinceNow_(.001))
        app = self.workspace.frontmostApplication()
        if not app or app.bundleIdentifier() != "com.google.Chrome":
            return None
        windows = q.CGWindowListCopyWindowInfo(q.kCGWindowListOptionOnScreenOnly, q.kCGNullWindowID)
        for w in windows:
            if w.get("kCGWindowLayer") != 0:
                continue
            if w.get("kCGWindowOwnerPID") != app.processIdentifier():
                return None
            if "tetris" not in str(w.get("kCGWindowName", "")).lower():
                return None
            b = w["kCGWindowBounds"]
            x, y, right, bottom = self.rect
            if (b["X"] <= x and b["Y"] <= y and b["X"] + b["Width"] >= right
                    and b["Y"] + b["Height"] >= bottom):
                return w["kCGWindowNumber"], b["X"], b["Y"], b["Width"], b["Height"]
            return None
        return None

    def safety(self):
        q = self.q
        point = q.CGEventGetLocation(q.CGEventCreate(None))
        width, height = self.cfg["screen"]
        if (point.x <= 2 or point.x >= width - 3) and (point.y <= 2 or point.y >= height - 3):
            raise Stop("滑鼠移到角落，緊急停止")
        state = q.kCGEventSourceStateCombinedSessionState
        if q.CGEventSourceKeyState(state, 53):
            raise Stop("Esc 緊急停止")
        if self.deadline and monotonic() >= self.deadline:
            raise Stop("已達選用的測試時間")
        if self.window and self.front() != self.window:
            raise Stop("Chrome 遊戲失去焦點、標題或視窗位置改變")

    def ready(self):
        if self.args.play and not self.q.CGPreflightPostEventAccess():
            raise PermissionError("請先確認執行程式的應用程式有輔助使用權限")
        print("請切到 Chrome 指定遊戲，確認焦點後點 PLAY 開新局，不必等倒數。", flush=True)
        until = monotonic() + (180 if self.args.wait_new_game else 100)
        while not self.window:
            self.safety()
            self.window = self.front()
            if monotonic() >= until:
                raise Stop("未偵測到前景 Chrome 的 Tetris 視窗")
            if not self.window:
                sleep(.2)
        if self.args.wait_new_game:
            print("已確認前景，將等候開局前畫面和新局，最多 180 秒。", flush=True)
            return
        for i in range(3, 0, -1):
            self.safety()
            print(i, flush=True)
            sleep(1)
        print("等待遊戲倒數結束和首塊出現，不必對秒。", flush=True)

    def read(self):
        self.safety()
        begin = monotonic()
        image = self.grab()
        now = monotonic()
        self.stats.captures += 1
        self.stats.capture_ms += (now - begin) * 1000
        if self.reader is None:
            self.reader = Reader(self.cfg, image.size)
        frame = self.reader.read(image)
        self.last_frame = frame
        self.stats.vision_ms += (monotonic() - now) * 1000
        self.latest = begin
        return frame

    def press(self, key):
        if not self.args.play or not self.window:
            raise Stop("未啟用遊玩模式或未確認焦點")
        self.safety()
        q = self.q
        if monotonic() - self.latest > .22:
            raise Stop("最近一次畫面過舊，停止按鍵")
        flags = q.CGEventSourceFlagsState(q.kCGEventSourceStateCombinedSessionState)
        if flags & (q.kCGEventFlagMaskCommand | q.kCGEventFlagMaskControl |
                    q.kCGEventFlagMaskAlternate | q.kCGEventFlagMaskShift):
            raise Stop("偵測到修飾鍵，停止輸入")
        code = self.codes[key]
        down = q.CGEventCreateKeyboardEvent(None, code, True)
        up = q.CGEventCreateKeyboardEvent(None, code, False)
        if down is None or up is None:
            raise Stop("無法建立按鍵事件")
        try:
            q.CGEventPost(q.kCGHIDEventTap, down)
            sleep(.008)
        finally:
            q.CGEventPost(q.kCGHIDEventTap, up)
        self.stats.keys += 1
        sleep(self.args.key_ms / 1000 - .008)


def play(io, args, stats, view, log):
    board = base.empty_board()
    bank = None
    b2b, combo = False, -1
    while not args.limit or stats.pieces < args.limit:
        piece = view.active[0]
        stats.incomplete_next += int(not all(view.queue))
        begin = monotonic()
        move = choose(v2.encode(board), piece, view.queue, bank, b2b, combo,
                      width=args.width, hold=not args.no_hold and bool(view.queue[0]),
                      spins=args.spins, budget_ms=args.budget_ms)
        stats.decisions += 1
        stats.decision_ms += (monotonic() - begin) * 1000
        if not move:
            raise Stop("沒有合法落點")
        if move.hold:
            io.press("c")
            view = track.exchanged(io.read, occupied(board), view, bank)
            bank = piece
            stats.swaps += 1
            if view.active[0] != move.piece:
                raise Stop("HOLD 核對不符")
        target = (move.turns, move.col, move.row)
        approach = (1, move.col + 1, move.row - 1) if move.spin else target
        spin = False
        predicted = None
        try:
            view = track.align(io.read, io.press, board, view, approach)
            if move.spin:
                view, spin = track.finish_spin(io.read, io.press, board, view, move)
        except track.Lost:
            # 可能已因重力自動鎖定。此時禁止補按空白，只能以後續畫面重新確認。
            pass
        else:
            active = view.active
            drop = v23.actual_drop(board, *active)
            if not drop or active[0] != move.piece:
                raise Stop("無法驗證實際落點")
            row, after, n = drop
            if (active[1], active[3], row) != target:
                stats.fallbacks += 1
                spin = False
            predicted = after, n
            log("verified", active=active, landing=row, predicted=v2.encode(after),
                expected=view.queue, target=target, removed=n)
            io.press("space")
            stats.hard_drops += 1
            sleep(.075 if n else .028)
        after, n, view, recovered = track.locked(io.read, board, move.piece, view.queue, predicted)
        if recovered:
            stats.recoveries += 1
            spin = False
        stats.pieces += 1
        stats.lines += n
        stats.quads += int(n == 4)
        stats.spins += int(spin)
        _, b2b, combo = reward(n, b2b, combo, spin)
        board = after
        log("lock", piece=move.piece, hold=move.hold, removed=n, queue=view.queue,
            actual_next=view.active[0], recovered=recovered, spin=spin)
        if stats.pieces % 25 == 0:
            print(f"已核對 {stats.pieces} 塊，消除 {stats.lines} 行，重新同步 {stats.recoveries} 次", flush=True)
    return f"已達 {args.limit} 塊並完成最後核對"


def run(args):
    if args.benchmark:
        results = benchmark(base.load_config())
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return int(all("error" in result for result in results.values()))
    stats = Stats()
    stream = io = None
    started = None
    launch = monotonic()
    reason, code = "未完成", 1

    def log(event, **extra):
        if stream:
            now = monotonic()
            if started is None:
                stats.setup_captures, stats.setup_capture_ms = stats.captures, stats.capture_ms
            data = stats.report(now - started if started is not None else 0)
            data.update(event=event, wall_s=round(now - launch, 3), **extra)
            print(json.dumps(data, ensure_ascii=False), file=stream, flush=True)

    try:
        if args.play:
            directory = base.ROOT / "v4_runs"
            directory.mkdir(exist_ok=True)
            path = directory / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".jsonl")
            stream = path.open("x", encoding="utf-8")
            print("本局紀錄", path, flush=True)
            log("launch", settings=vars(args))
        cfg = base.load_config()
        with capture(cfg, args.backend) as grab:
            io = Mac(cfg, grab, args, stats)
            io.ready()
            view = track.start(io.read, timeout=180 if args.wait_new_game else 25,
                               wait_new_game=args.wait_new_game)
            print("已驗證新局", view.active, "NEXT", view.queue, flush=True)
            stats.setup_captures, stats.setup_capture_ms = stats.captures, stats.capture_ms
            started = monotonic()
            if args.play:
                if args.seconds:
                    io.deadline = started + args.seconds
                log("ready", active=view.active, queue=view.queue)
                reason = play(io, args, stats, view, log)
            else:
                reason = "只讀檢查完成，未按鍵"
            code = 0
    except KeyboardInterrupt:
        reason, code = "Ctrl+C 緊急停止", 130
    except Stop as exc:
        reason = str(exc)
        if reason == "已達選用的測試時間":
            code = 0
    except Exception as exc:
        reason = f"{type(exc).__name__} {exc}"
    finally:
        if stream:
            # 僅存格子標籤，不存桌面或瀏覽器圖片。
            frame = io.last_frame if io else None
            log("stop", reason=reason, board=frame.rows() if frame else None,
                queue=frame.queue if frame else None)
            stream.close()
            print(json.dumps(stats.report(monotonic() - started if started else 0), ensure_ascii=False))
        print("停止原因", reason, flush=True)
    return code


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group(required=True)
    for mode in ("play", "check", "benchmark"):
        modes.add_argument("--" + mode, action="store_true")
    p.add_argument("--backend", choices=["quartz", "mss"], default="quartz")
    p.add_argument("--limit", type=int, default=0, help="核對幾塊後停止，0 不限")
    p.add_argument("--wait-new-game", action="store_true", help="先等開局前畫面，再等空盤首塊，最多 180 秒")
    p.add_argument("--seconds", type=float, default=0, help="新局確認後的測試秒數，0 不限")
    p.add_argument("--key-ms", type=float, default=23, help="每次鍵盤操作的最短間隔")
    p.add_argument("--width", type=int, default=8, help="每層保留的盤面數")
    p.add_argument("--budget-ms", type=float, default=22, help="搜尋軟預算，0 不限")
    p.add_argument("--no-hold", action="store_true", help="停用 C 鍵交換")
    p.add_argument("--spins", action="store_true", help="實驗性順時針 T-Spin")
    a = p.parse_args(argv)
    if (a.limit < 0 or not 1 <= a.width <= 64 or not 12 <= a.key_ms <= 60
            or any(v < 0 or not math.isfinite(v) for v in (a.seconds, a.budget_ms))):
        p.error("請檢查限時、塊數、搜尋寬度 1–64、按鍵間隔 12–60 毫秒與搜尋預算")
    return a


if __name__ == "__main__":
    raise SystemExit(run(parse()))
