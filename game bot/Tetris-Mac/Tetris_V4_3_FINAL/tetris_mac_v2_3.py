"""Tetris Mac V2.3: reachable moves, verified fallback, timing diagnostics.
Uses existing tetris_mac.py, tetris_mac_v2.py, tetris_mac_v2_2.py and config_mac.json.
"""
import argparse
import time
from collections import deque
import tetris_mac as v1
import tetris_mac_v2 as v2
import tetris_mac_v2_2 as v22


def actual_drop(board, piece, orientation, row, col):
    """Calculate a hard drop from a verified, currently occupied position."""
    shape = v1.rotations(v1.SHAPES[piece])[orientation]
    if not v1.fits(board, shape, row, col):
        return None
    while v1.fits(board, shape, row + 1, col):
        row += 1
    after, cleared = v1.place_and_clear(board, shape, row, col)
    return row, after, cleared


def reachable(board, a, target):
    piece, orientation, row, col = a
    shape = v1.rotations(v1.SHAPES[piece])[orientation]
    return all(v1.fits(board, shape, row, c)
               for c in range(min(col, target), max(col, target) + 1))


def best_reachable(board, a, nxt):
    """Keep the observed orientation; avoid crossing occupied cells."""
    piece, orientation, row, col = a
    shape = v1.rotations(v1.SHAPES[piece])[orientation]
    best = None
    for x in range(11 - len(shape[0])):
        if not reachable(board, a, x):
            continue
        drop = actual_drop(board, piece, orientation, row, x)
        if drop is None:
            continue
        r, after, n = drop
        out = v2.encode(after)
        immediate = v2.evaluate(out)
        score = immediate + 2.5 * v2.SCORE[n]
        if nxt in v2.FORMS:
            future = max((v2.evaluate(o) + 2.5 * v2.SCORE[k]
                          for _, _, _, o, k in v2.candidates(out, nxt)), default=-1e6)
            score = .25 * immediate + 2.5 * v2.SCORE[n] + future
        # Slightly prefer fewer keys when the board scores are nearly equal.
        score -= .12 * abs(x - col)
        candidate = (score, orientation, x, r, after, n)
        if best is None or score > best[0]:
            best = candidate
    return best


class Tracker:
    def __init__(self, p, cfg):
        self.p, self.cfg = p, cfg
        self.times = deque(maxlen=60)

    def read(self, settled):
        start = time.monotonic()
        im = v1.capture(self.p)
        a = v1.active_piece(v1.read_board(im, self.cfg), settled)
        self.times.append(time.monotonic() - start)
        return im, a

    def wait(self, settled, piece=None, orientation=None, col=None, timeout=.22):
        deadline = time.monotonic() + timeout
        while True:
            im, a = self.read(settled)
            valid = a is not None and (piece is None or a[0] == piece)
            exact = valid and (orientation is None or a[1] == orientation) and (col is None or a[3] == col)
            if exact:
                return im, a, True
            if time.monotonic() >= deadline:
                return im, a if valid else None, False
            time.sleep(.008)

    def stop(self, im, settled, reason):
        v1.debug(im, self.cfg, 'tetris_v2_3_debug.png')
        x0,y0,x1,y1 = self.cfg['board']; a,b,c,d = self.cfg['next']
        im.crop((min(x0,a),min(y0,b),max(x1,c)+1,max(y1,d)+1)).save(v1.ROOT/'tetris_v2_3_raw.png')
        print('預期固定盤面：', flush=True); v1.show(settled)
        print('實際辨識盤面：', flush=True); v1.show(v1.read_board(im,self.cfg))
        raise ValueError(reason + '；未再發出按鍵。')


def play(p, cfg, limit):
    v1.countdown()
    tr = Tracker(p, cfg)
    settled = v1.empty_board(); expected = None
    count = lines = missing = fallback = 0
    while not limit or count < limit:
        im,a,ok = tr.wait(settled, expected, timeout=12 if count == 0 else 1.4)
        if not ok:
            tr.stop(im,settled,f'新方塊核對失敗：預期 {expected}，實際 {a}')
        piece, orientation, _, _ = a
        nxt,_ = v22.read_next(im,cfg)
        start = time.monotonic()
        move = v2.choose_move(settled,piece,nxt)
        solve_time = time.monotonic()-start
        if move is None:
            tr.stop(im,settled,'已無可用落點')
        _,turns,col,row,_,_ = move
        used_fallback = False
        rotate_n = (turns-orientation) % len(v1.rotations(v1.SHAPES[piece]))
        if rotate_n:
            for _ in range(rotate_n):
                p.press('up'); time.sleep(.018)
            im,a,ok = tr.wait(settled,piece,turns,timeout=.20)
            if a is None:
                tr.stop(im,settled,'旋轉後活動方塊消失或盤面不一致')
            if not ok:
                used_fallback=True
        # Check whether the desired move is physically possible from the current row.
        drop = actual_drop(settled,piece,a[1],a[2],col) if reachable(settled,a,col) else None
        if a[1]!=turns or drop is None or drop[0]!=row:
            used_fallback=True
            alt=best_reachable(settled,a,nxt)
            if alt is None:
                tr.stop(im,settled,'無可核對的備用落點')
            _,turns,col,row,_,_=alt
        delta=col-a[3]
        if delta:
            for _ in range(abs(delta)):
                p.press('right' if delta>0 else 'left'); time.sleep(.010)
            im,a,ok=tr.wait(settled,piece,turns,col,timeout=.16)
            if a is None:
                tr.stop(im,settled,'移動後活動方塊消失或盤面不一致')
            if not ok:
                # Do not send repeated corrections at high gravity: land only at
                # the verified actual position and update the real board model.
                used_fallback=True
                print(f'位置備援：預期 {turns}/{col}，實際 {a[1]}/{a[3]}',flush=True)
        # A fresh frame is particularly important when the solver ran after the last capture.
        # A matching orientation/column is not required for a safe fallback, but the piece and
        # all previously settled cells must still be verified.
        if not delta:
            im,a,ok=tr.wait(settled,piece,timeout=.12)
            if not ok:
                tr.stop(im,settled,'落下前活動方塊核對失敗')
        if a[1]!=turns or a[3]!=col:
            used_fallback=True
        drop=actual_drop(settled,piece,a[1],a[2],a[3])
        if drop is None:
            tr.stop(im,settled,'實際落點無效')
        actual_row,after,cleared=drop
        if actual_row!=row:
            used_fallback=True
        # Retry NEXT on the most recent verified frame, only if it was missing.
        if nxt is None:
            nxt,_=v22.read_next(im,cfg)
        missing+=nxt is None
        p.press('space')
        count+=1; lines+=cleared; fallback+=used_fallback
        settled=after; expected=nxt
        print(f'V2.3 第 {count} 塊 {piece}，NEXT {nxt}，欄 {a[3]}，消行 {cleared}，累計 {lines}，備援 {fallback}，NEXT 未辨識 {missing}',flush=True)
        if count%25==0:
            avg=sum(tr.times)/max(1,len(tr.times))
            print(f'統計：平均截圖與辨識 {avg:.3f}s，最近決策 {solve_time:.3f}s，備援 {fallback}/{count}',flush=True)
        time.sleep(.08 if cleared else .04)
    im,a,ok=tr.wait(settled,expected,timeout=1.4)
    if not ok:
        tr.stop(im,settled,'最後一次核對失敗')
    print(f'已達測試上限 {limit} 塊，核對完成，停止按鍵。',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--play',action='store_true',required=True)
    parser.add_argument('--limit',type=int,default=0)
    args=parser.parse_args()
    if args.limit<0: parser.error('--limit must be nonnegative')
    p=v1.gui(); p.PAUSE=.015
    try:
        cfg=v1.load_config(); v1.validate(cfg,tuple(p.size())); play(p,cfg,args.limit)
    except p.FailSafeException:
        print('滑鼠移到螢幕角落，緊急停止。')


if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: print('已停止。')
    except (ValueError,OSError,ImportError,KeyError) as exc:
        print(f'停止：{exc}'); raise SystemExit(1)
