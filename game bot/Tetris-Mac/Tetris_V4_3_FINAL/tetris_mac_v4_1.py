"""Mac V4.1，僅供 Chrome 的 https://play.tetris.com/?1796087706。"""
import argparse
from datetime import datetime
import json
import math
from time import monotonic

import tetris_mac as base
import tetris_mac_v4 as v4
import v4_tracking as track
from v4_capture import benchmark, capture
from v41_control import Player, Stats, Mac
from v41_search import Options


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--play", action="store_true", help="新局核對通過後開始遊玩")
    mode.add_argument("--check", action="store_true", help="只讀新局，不發出按鍵")
    mode.add_argument("--benchmark", action="store_true", help="只測擷取速度，不發出按鍵")
    parser.add_argument("--backend", choices=["quartz", "mss"], default="quartz")
    parser.add_argument("--limit", type=int, default=0, help="已核對塊數上限，0 不限")
    parser.add_argument("--seconds", type=float, default=0, help="開局後測試秒數，0 不限")
    parser.add_argument("--width", type=int, default=Options().width,
                        help="每層搜尋寬度")
    parser.add_argument("--budget-ms", type=float, default=18, help="前景搜尋軟預算，0 不限")
    parser.add_argument("--key-ms", type=float, default=19, help="單鍵最短間隔，預設 19 毫秒")
    parser.add_argument("--cw-only", action="store_true", help="只用上鍵旋轉，停用 Z")
    parser.add_argument("--no-hold", action="store_true", help="停用 C 鍵交換")
    parser.add_argument("--spins", action="store_true", help="啟用實驗性的輕降 T-Spin")
    parser.add_argument("--wait-new-game", action=argparse.BooleanOptionalAction, default=True,
                        help="等候開局前畫面後才確認第一塊，預設開啟")
    args = parser.parse_args(argv)
    if (args.limit < 0 or not 1 <= args.width <= 64 or not 12 <= args.key_ms <= 60
            or any(v < 0 or not math.isfinite(v) for v in (args.seconds, args.budget_ms))):
        parser.error("塊數及時間需非負，搜尋寬度限 1 到 64，每鍵間隔限 12 到 60 毫秒")
    return args


def run(args):
    cfg = base.load_config()
    if args.benchmark:
        results = benchmark(cfg)
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return int(all("error" in result for result in results.values()))
    stats = Stats()
    launch = monotonic()
    start = stream = io = None
    reason, code = "未完成", 1

    def log(event, **extra):
        if stream is None:
            return
        now = monotonic()
        if start is None:
            stats.setup_captures = stats.captures
            stats.setup_capture_ms = stats.capture_ms
        row = stats.report(now - start if start is not None else 0.)
        row.update(version="4.1", event=event, wall_s=round(now - launch, 3), **extra)
        print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)

    try:
        if args.play:
            folder = base.ROOT / "v4_runs"
            folder.mkdir(exist_ok=True)
            path = folder / datetime.now().strftime("%Y%m%d-%H%M%S-%f-v41.jsonl")
            stream = path.open("x", encoding="utf-8")
            print("本局紀錄", path, flush=True)
            log("launch", settings=vars(args))
        with capture(cfg, args.backend) as grab:
            io = Mac(cfg, grab, args, stats)
            if args.wait_new_game:
                print("請先讓 PLAY 畫面在前景停留一秒，再開新局。", flush=True)
            io.ready()
            view = track.start(io.read, timeout=180 if args.wait_new_game else 25,
                               wait_new_game=args.wait_new_game)
            print("已核對首塊", view.active, "NEXT", view.queue, flush=True)
            if args.play:
                stats.setup_captures, stats.setup_capture_ms = stats.captures, stats.capture_ms
                start = monotonic()
                if args.seconds:
                    io.deadline = start + args.seconds
                log("ready", active=view.active, queue=view.queue)
                reason = Player(io, args, stats, log).play(view)
            else:
                reason = "只讀核對完成，未按鍵"
            code = 0
    except KeyboardInterrupt:
        reason, code = "Ctrl+C 緊急停止", 130
    except v4.Stop as error:
        reason = str(error)
        if reason == "已達選用的測試時間":
            code = 0
    except Exception as error:
        reason = f"{type(error).__name__} {error}"
    finally:
        if stream:
            frame = io.last_frame if io else None
            log("stop", reason=reason, board=frame.rows() if frame else None,
                queue=frame.queue if frame else None)
            stream.close()
            print(json.dumps(stats.report(monotonic() - start if start is not None else 0.)))
        print("停止原因", reason, flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(run(parse()))
