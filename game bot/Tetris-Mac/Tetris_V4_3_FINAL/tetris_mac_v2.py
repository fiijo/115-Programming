"""Tetris Mac V2: two-piece lookahead, same calibration and keyboard safeguards."""
import argparse
import time
import random
import tetris_mac as v1

# Column bit masks: bit 0 is bottom, bit 19 is top.
FULL = (1 << 20)-1
SCORE = (0, 1, 3, 5, 12)  # heuristic, not actual game points

def encode(board):
    return tuple(sum(1 << (19-r) for r in range(20) if board[r][c]) for c in range(10))

def decode(cols):
    return [[(cols[c] >> (19-r)) & 1 for c in range(10)] for r in range(20)]

FORMS = {}
for piece, shape in v1.SHAPES.items():
    forms=[]
    for turns, form in enumerate(v1.rotations(shape)):
        h=len(form); w=len(form[0]); masks=tuple(sum(1 << (h-1-r) for r in range(h) if form[r][c]) for c in range(w))
        bottoms=tuple((m & -m).bit_length()-1 for m in masks)
        forms.append((turns,h,w,masks,bottoms))
    FORMS[piece]=forms

def candidates(cols,piece):
    heights=tuple(c.bit_length() for c in cols)
    for turns,h,w,masks,bottoms in FORMS[piece]:
        for x in range(11-w):
            y=max(0, max(heights[x+i]-bottoms[i] for i in range(w)))
            if y+h>20:
                # Near the ceiling a spawn can fit below an overhang.
                board=decode(cols); shape=v1.rotations(v1.SHAPES[piece])[turns]
                row=v1.drop_row(board,shape,x)
                if row is not None:
                    after,n=v1.place_and_clear(board,shape,row,x)
                    yield turns,x,row,encode(after),n
                continue
            out=list(cols)
            for i,m in enumerate(masks): out[x+i]|=m<<y
            common=FULL
            for m in out: common &= m
            n=common.bit_count()
            while common:
                bit=common & -common; low=bit-1
                out=[(m & low) | ((m >> 1) & ~low) for m in out]
                common=(common >> 1) & ~low
            yield turns,x,20-y-h,tuple(out),n

def evaluate(cols):
    heights=[m.bit_length() for m in cols]
    holes=sum(h-m.bit_count() for h,m in zip(heights,cols))
    bump=sum(abs(a-b) for a,b in zip(heights[:8],heights[1:9]))
    gap=max(0,heights[8]-heights[9])
    top=max(heights)
    # Penalize buried holes and high stacks; keep a moderate reward for line clears.
    depth=sum(h - ((m ^ ((1<<h)-1)) & -(m ^ ((1<<h)-1))).bit_length()+1 for h,m in zip(heights,cols) if m.bit_count()!=h)
    return (-8.5*holes - .4*depth - .55*sum(heights) - .85*bump
            - .7*top - 1.1*max(0,top-12)**2
            + .7*min(gap,4) - .5*max(0,gap-6) - .4*heights[9])

def choose_move(board,piece,next_piece=None):
    cols=encode(board); best=None
    for turns,x,row,out,n in candidates(cols,piece):
        immediate=evaluate(out)+2.5*SCORE[n]
        if next_piece in FORMS:
            future=max((evaluate(o)+2.5*SCORE[k] for _,_,_,o,k in candidates(out,next_piece)),default=-1e6)
            score=.25*evaluate(out)+2.5*SCORE[n]+future
        else: score=immediate
        if best is None or score>best[0]: best=(score,turns,x,row,out,n)
    if best is None: return None
    score,turns,x,row,out,n=best
    return score,turns,x,row,decode(out),n

def play(p,cfg,limit):
    v1.countdown(); settled=v1.empty_board(); expected=None; total=count=0
    while not limit or count<limit:
        im,a=v1.wait_active(p,cfg,settled,expected,timeout=12 if count==0 else 1.4)
        piece,orientation,_,_=a
        nxt,_=v1.read_next(im,cfg)
        move=choose_move(settled,piece,nxt)
        if move is None: print('已無可用落點'); return
        _,turns,col,row,after,cleared=move
        rotate_n=(turns-orientation)%len(v1.rotations(v1.SHAPES[piece]))
        if rotate_n:
            for _ in range(rotate_n): p.press('up'); time.sleep(.035)
            time.sleep(.055)
            _,a=v1.wait_active(p,cfg,settled,piece,timeout=.5)
        if a[1]!=turns: raise ValueError('旋轉方向不符，停止')
        delta=col-a[3]
        for _ in range(abs(delta)):
            p.press('right' if delta>0 else 'left'); time.sleep(.025)
        time.sleep(.045)
        im,a=v1.wait_active(p,cfg,settled,piece,timeout=.5)
        if a[1]!=turns or a[3]!=col:
            v1.debug(im,cfg); raise ValueError('移動位置與預期不同，停止，未發出落下鍵')
        if a[2]>row: raise ValueError('方塊已超過試算落點，停止')
        # Verify actual drop from the current height, not just from the top.
        shape=v1.rotations(v1.SHAPES[piece])[turns]; actual_row=a[2]
        while v1.fits(settled,shape,actual_row+1,col): actual_row+=1
        if actual_row!=row:
            v1.debug(im,cfg); raise ValueError('實際落點與試算不同，停止')
        p.press('space'); count+=1; total+=cleared
        print(f'V2 第 {count} 塊 {piece}，NEXT {nxt}，欄 {col}，消行 {cleared}，累計 {total}',flush=True)
        settled=after; expected=nxt
        time.sleep(.28 if cleared else .15)
    v1.wait_active(p,cfg,settled,expected)
    print(f'已達測試上限 {limit} 塊，核對完成，已停止按鍵。')

def simulate(seed,limit,solver):
    rng=random.Random(seed); seq=[]
    while len(seq)<limit+1:
        bag=list(v1.SHAPES); rng.shuffle(bag); seq.extend(bag)
    board=v1.empty_board(); lines=0; counts=[0]*5; start=time.monotonic()
    for i in range(limit):
        m=solver(board,seq[i],seq[i+1])
        if m is None: break
        board=m[4]; n=m[5]; lines+=n; counts[n]+=1
    return sum(counts),lines,counts[4],time.monotonic()-start

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--play',action='store_true'); modes.add_argument('--simulate',action='store_true')
    parser.add_argument('--limit',type=int,default=0); parser.add_argument('--seed',type=int,default=42)
    a=parser.parse_args()
    if a.limit<0: parser.error('--limit must be nonnegative')
    if a.simulate:
        for label,solver in [('V1',lambda b,p,n:v1.choose_move(b,p)),('V2',choose_move)]:
            n,l,f,t=simulate(a.seed,a.limit or 200,solver)
            print(f'{label}: 方塊 {n}, 消行 {l}, 四行消除 {f}, 耗時 {t:.2f}s',flush=True)
        return
    p=v1.gui()
    try:
        cfg=v1.load_config(); v1.validate(cfg,tuple(p.size())); play(p,cfg,a.limit)
    except p.FailSafeException: print('滑鼠移到螢幕角落，緊急停止。')

if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: print('已停止。')
    except (ValueError,OSError,ImportError,KeyError) as exc: print(f'停止：{exc}'); raise SystemExit(1)
