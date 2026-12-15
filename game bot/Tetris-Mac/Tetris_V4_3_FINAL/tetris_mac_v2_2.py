"""Tetris Mac V2.2: hue-based NEXT recognition and shorter input waits."""
import argparse
import colorsys
import time
import tetris_mac as v1
import tetris_mac_v2 as v2


# Compare hue, not absolute RGB: same color can be brighter or darker.
HUES = {k: colorsys.rgb_to_hsv(*(v/255 for v in rgb))[0]*360
        for k, rgb in v1.COLORS.items()}


def read_next(im, cfg):
    x0,y0,x1,y1=cfg['next']
    votes=dict.fromkeys(HUES,0)
    for y in range(y0,y1,2):
        for x in range(x0,x1,2):
            rgb=im.getpixel((x,y))[:3]
            h,s,value=colorsys.rgb_to_hsv(*(v/255 for v in rgb))
            if s < .55 or value < .45:
                continue  # black, gray, or dark overlay
            h*=360
            distance=lambda k: abs((h-HUES[k]+180)%360-180)
            k=min(HUES,key=distance)
            if distance(k)<=13:
                votes[k]+=1
    ranked=sorted(votes,key=votes.get,reverse=True)
    first,second=ranked[:2]
    return (first if votes[first]>=6 and votes[first]>2*votes[second] else None),votes


def read_target(p, cfg, settled, piece, orientation, col, timeout=.38):
    """Wait for the requested position rather than accepting an old frame."""
    deadline = time.monotonic() + timeout
    while True:
        im = v1.capture(p)
        a = v1.active_piece(v1.read_board(im, cfg), settled)
        if a and a[0] == piece:
            if a[1] == orientation and a[3] == col:
                return im, a, True
        if time.monotonic() >= deadline:
            # Only return the latest frame, never a stale valid position.
            return im, a if a and a[0] == piece else None, False
        time.sleep(.015)


def move_to(p, cfg, settled, piece, orientation, target_col, a):
    """Send a batch, verify, then make at most one small correction."""
    for attempt in range(2):
        delta = target_col - a[3]
        if delta:
            for _ in range(abs(delta)):
                p.press('right' if delta > 0 else 'left')
                time.sleep(.012)
        im, a, ok = read_target(p, cfg, settled, piece, orientation, target_col)
        if ok:
            return im, a
        if a is None or a[1] != orientation or abs(target_col-a[3]) > 2:
            break
        if attempt == 0:
            print(f'位置補正：目前欄 {a[3]}，目標欄 {target_col}', flush=True)
    v1.debug(im, cfg, 'tetris_v2_2_debug.png')
    raise ValueError(f'移動核對失敗：預期方向 {orientation} 欄 {target_col}；實際 {a}。未發出落下鍵。')


def play(p, cfg, limit):
    v1.countdown()
    settled = v1.empty_board()
    expected = None
    count = total = missing = 0
    started = time.monotonic()
    while not limit or count < limit:
        im, a = v1.wait_active(p, cfg, settled, expected, timeout=12 if count == 0 else 1.4)
        piece, orientation, _, _ = a
        turn_start = time.monotonic()
        nxt, votes = read_next(im, cfg)
        missing += nxt is None
        move = v2.choose_move(settled, piece, nxt)
        if move is None:
            print('已無可用落點'); return
        _, turns, col, row, after, cleared = move
        # Clockwise rotations, as in V2.
        rotate_n = (turns-orientation) % len(v1.rotations(v1.SHAPES[piece]))
        if rotate_n:
            for _ in range(rotate_n):
                p.press('up'); time.sleep(.025)
            deadline = time.monotonic()+.40
            while True:
                im = v1.capture(p)
                a = v1.active_piece(v1.read_board(im, cfg), settled)
                if a and a[0] == piece and a[1] == turns:
                    break
                if time.monotonic() >= deadline:
                    v1.debug(im, cfg, 'tetris_v2_2_debug.png')
                    raise ValueError(f'旋轉方向不符：預期 {turns}，實際 {a}；未發出落下鍵')
                time.sleep(.015)
        if a[2] > row:
            raise ValueError('方塊已超過試算落點，停止')
        im, a = move_to(p, cfg, settled, piece, turns, col, a)
        shape = v1.rotations(v1.SHAPES[piece])[turns]
        actual_row = a[2]
        while v1.fits(settled, shape, actual_row+1, col):
            actual_row += 1
        if actual_row != row:
            v1.debug(im, cfg, 'tetris_v2_2_debug.png')
            raise ValueError('實際落點與試算不同，停止')
        p.press('space')
        count += 1; total += cleared
        print(f'V2.2 第 {count} 塊 {piece}，NEXT {nxt}，欄 {col}，消行 {cleared}，累計 {total}，NEXT 未辨識 {missing} 次', flush=True)
        settled = after; expected = nxt
        # wait_active() verifies the next board, so a long unconditional delay is unnecessary.
        if count % 25 == 0:
            print(f'統計：NEXT 未辨識 {missing}/{count}；最近一塊操作 {time.monotonic()-turn_start:.3f}s；累計 {time.monotonic()-started:.1f}s', flush=True)
        time.sleep(.08 if cleared else .04)
    v1.wait_active(p, cfg, settled, expected)
    print(f'已達測試上限 {limit} 塊，核對完成，已停止按鍵。', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--play', action='store_true', required=True)
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()
    if args.limit < 0: parser.error('--limit must be nonnegative')
    p = v1.gui()
    p.PAUSE = .015
    try:
        cfg = v1.load_config(); v1.validate(cfg, tuple(p.size()))
        play(p, cfg, args.limit)
    except p.FailSafeException:
        print('滑鼠移到螢幕角落，緊急停止。')


if __name__ == '__main__':
    try: main()
    except KeyboardInterrupt: print('已停止。')
    except (ValueError, OSError, ImportError, KeyError) as exc:
        print(f'停止：{exc}'); raise SystemExit(1)
