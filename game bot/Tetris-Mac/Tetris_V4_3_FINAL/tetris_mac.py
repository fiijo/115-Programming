"""Mac 版：使用畫面辨識與鍵盤操作官方 Tetris 網站，不需要 API。"""
import argparse
import json
import time
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config_mac.json"
ROWS, COLS = 20, 10
SHAPES = {
    "I": [[1, 1, 1, 1]],
    "J": [[1, 0, 0], [1, 1, 1]],
    "L": [[0, 0, 1], [1, 1, 1]],
    "O": [[1, 1], [1, 1]],
    "S": [[0, 1, 1], [1, 1, 0]],
    "T": [[0, 1, 0], [1, 1, 1]],
    "Z": [[1, 1, 0], [0, 1, 1]],
}

def rotate(shape):
    """順時針旋轉 90 度。"""
    return [list(row) for row in zip(*shape[::-1])]


def rotations(shape):
    """依轉動次數列出不重複的形狀。"""
    result = []
    while shape not in result:
        result.append(shape)
        shape = rotate(shape)
    return result


def fits(board, shape, row, col):
    """這個位置會不會出界或碰到已落地的方塊？"""
    for r in range(len(shape)):
        for c in range(len(shape[0])):
            if shape[r][c]:
                y, x = row + r, col + c
                if y < 0 or y >= ROWS or x < 0 or x >= COLS or board[y][x]:
                    return False
    return True


def drop_row(board, shape, col):
    """從頂端一直往下試，回傳最後停住的列；放不下則回傳 None。"""
    if not fits(board, shape, 0, col):
        return None
    row = 0
    while fits(board, shape, row + 1, col):
        row += 1
    return row


def place_and_clear(board, shape, row, col):
    """複製盤面、放入方塊、消掉滿行；不修改原盤面。"""
    new_board = [line[:] for line in board]
    for r in range(len(shape)):
        for c in range(len(shape[0])):
            if shape[r][c]:
                new_board[row + r][col + c] = 1
    remaining = [line for line in new_board if 0 in line]
    cleared = ROWS - len(remaining)
    return [[0] * COLS for _ in range(cleared)] + remaining, cleared


def count_holes(board):
    """同一欄中，上面已經有方塊的空格稱為洞。"""
    holes = 0
    for col in range(COLS):
        covered = False
        for row in range(ROWS):
            if board[row][col]:
                covered = True
            elif covered:
                holes += 1
    return holes




def empty_board():
    return [[0]*COLS for _ in range(ROWS)]


def evaluate(board, cleared):
    heights = [next((ROWS-r for r in range(ROWS) if board[r][c]), 0) for c in range(COLS)]
    roughness = sum(abs(a-b) for a,b in zip(heights, heights[1:]))
    return 100*cleared - 45*count_holes(board) - 3.5*sum(heights) - 4*roughness - 2*max(heights)


def choose_move(board, piece):
    best = None
    for turns, shape in enumerate(rotations(SHAPES[piece])):
        for col in range(COLS-len(shape[0])+1):
            row = drop_row(board, shape, col)
            if row is None:
                continue
            after, cleared = place_and_clear(board, shape, row, col)
            score = evaluate(after, cleared)
            if best is None or score > best[0]:
                best = (score, turns, col, row, after, cleared)
    return best


def load_config():
    if not CONFIG.exists():
        raise ValueError('尚未校正，請先執行 --calibrate')
    return json.loads(CONFIG.read_text())


def validate(cfg, size):
    if tuple(cfg['screen']) != tuple(size):
        raise ValueError('螢幕尺寸已變更，請重新 --calibrate')
    for k in ('board','next'):
        x0,y0,x1,y1 = cfg[k]
        if not (0 <= x0 < x1 <= size[0] and 0 <= y0 < y1 <= size[1]):
            raise ValueError(f'{k} 範圍不正確，請重新校正')
    x0,y0,x1,y1=cfg['board']
    if abs((x1-x0)/10 / ((y1-y0)/20)-1) > .12:
        raise ValueError('棋盤比例不符 10×20，請量棋盤內緣')


def center(cfg,r,c):
    x0,y0,x1,y1=cfg['board']
    return x0+(c+.5)*(x1-x0)/10, y0+(r+.5)*(y1-y0)/20


def colored(rgb):
    # 中心有明亮實色才算方塊；Ghost 只有外框。
    return max(rgb)>=65 and (max(rgb)-min(rgb)>=30 or sum(rgb)>=290)


def read_board(im,cfg):
    x0,y0,x1,y1=cfg['board']
    d=min((x1-x0)/10,(y1-y0)/20)*.13
    board=empty_board()
    for r in range(ROWS):
        for c in range(COLS):
            x,y=center(cfg,r,c)
            samples=[colored(im.getpixel((round(x+dx),round(y+dy)))[:3]) for dx,dy in ((0,0),(d,0),(-d,0),(0,d),(0,-d))]
            board[r][c]=int(sum(samples)>=3)
    return board


COLORS={'I':(0,221,242),'J':(0,106,254),'L':(254,127,0),'O':(255,233,2),'S':(8,216,10),'T':(171,46,204),'Z':(228,33,11)}


def read_next(im,cfg):
    x0,y0,x1,y1=cfg['next']; votes=dict.fromkeys(COLORS,0)
    for y in range(y0,y1,2):
        for x in range(x0,x1,2):
            rgb=im.getpixel((x,y))[:3]
            key=min(COLORS,key=lambda k:sum((a-b)**2 for a,b in zip(rgb,COLORS[k])))
            if sum((a-b)**2 for a,b in zip(rgb,COLORS[key]))<=80**2:
                votes[key]+=1
    ranked=sorted(votes,key=votes.get,reverse=True)
    return (ranked[0] if votes[ranked[0]]>=6 and votes[ranked[0]]>2*votes[ranked[1]] else None),votes


def active_piece(actual, settled):
    # 從實際盤面扣掉已落地方塊，不假設一定在頂端四列。
    if any(settled[r][c] and not actual[r][c] for r in range(ROWS) for c in range(COLS)):
        return None
    cells={(r,c) for r in range(ROWS) for c in range(COLS) if actual[r][c] and not settled[r][c]}
    if len(cells)!=4:
        return None
    row=min(r for r,c in cells); col=min(c for r,c in cells)
    norm={(r-row,c-col) for r,c in cells}
    for piece, initial in SHAPES.items():
        for turns,shape in enumerate(rotations(initial)):
            if norm=={(r,c) for r,line in enumerate(shape) for c,v in enumerate(line) if v}:
                return piece,turns,row,col
    return None


def show(board):
    print('   0123456789')
    for r,line in enumerate(board):
        print(f'{r:2} '+''.join('#' if v else '.' for v in line))


def debug(im,cfg,name='tetris_mac_debug.png'):
    # 只儲存遊戲區域，不保存整張桌面。
    im=im.copy(); draw=ImageDraw.Draw(im); b=read_board(im,cfg)
    for key in ('board','next'):
        draw.rectangle(cfg[key],outline='yellow',width=2)
    for r in range(ROWS):
        for c in range(COLS):
            x,y=center(cfg,r,c)
            draw.ellipse((x-2,y-2,x+2,y+2),fill='lime' if b[r][c] else 'white')
    a=cfg['board']; n=cfg['next']; crop=(min(a[0],n[0]),min(a[1],n[1]),max(a[2],n[2])+1,max(a[3],n[3])+1)
    im.crop(crop).save(ROOT/name)
    print(f'除錯圖：{ROOT/name}')


def gui():
    import pyautogui as p
    p.FAILSAFE=True
    p.PAUSE=.035
    return p


def capture(p):
    p.failSafeCheck()
    im=p.screenshot().convert('RGB'); size=tuple(p.size())
    # Retina 全螢幕截圖像素與滑鼠邏輯座標可能不同。
    if im.size!=size:
        if abs(im.width/im.height-size[0]/size[1])>.03:
            raise ValueError('截圖與主螢幕比例不同，請只使用 Mac 主螢幕')
        im=im.resize(size,Image.Resampling.BILINEAR)
    return im


def calibrate(p):
    print('請保持 Chrome 和 VS Code 左右並排。遊戲畫面需顯示完整棋盤。')
    points=[]
    for label in ('棋盤內側左上角','棋盤內側右下角','NEXT 第一塊範圍左上角','NEXT 第一塊範圍右下角'):
        print(f'請在 5 秒內把滑鼠移到【{label}】，不用點擊。',flush=True)
        for i in range(5,0,-1):
            print(i,flush=True); time.sleep(1)
        point=list(p.position()); points.append(point); print(f'已記錄 {point}',flush=True)
    cfg={'screen':list(p.size()),'board':points[0]+points[1],'next':points[2]+points[3]}
    validate(cfg,tuple(p.size()))
    CONFIG.write_text(json.dumps(cfg,indent=2),encoding='utf-8')
    print(f'已儲存 {CONFIG}，接著執行 --check')
    inspect(capture(p),cfg)


def inspect(im,cfg):
    board=read_board(im,cfg); show(board)
    print('目前方塊（假設盤面全新）：',active_piece(board,empty_board()))
    print('NEXT:',read_next(im,cfg)); debug(im,cfg)


def countdown():
    print('5 秒後開始；切回 Chrome，確認遊戲已開始且有鍵盤焦點。',flush=True)
    for i in range(5,0,-1):
        print(i,flush=True); time.sleep(1)


def wait_active(p,cfg,settled,expected_piece=None,timeout=1.4):
    until=time.monotonic()+timeout
    while True:
        im=capture(p); a=active_piece(read_board(im,cfg),settled)
        if a and (expected_piece is None or a[0]==expected_piece):
            return im,a
        if time.monotonic()>=until:
            debug(im,cfg); raise ValueError('無法核對活動方塊與試算盤面，已停止；請查看除錯圖')
        time.sleep(.04)


def play(p,cfg,limit):
    countdown(); settled=empty_board(); expected_piece=None; total=0; count=0
    while not limit or count<limit:
        im,a=wait_active(p,cfg,settled,expected_piece)
        piece,orientation,_,_=a
        next_piece,_=read_next(im,cfg)
        move=choose_move(settled,piece)
        if move is None: print('已無可用落點'); return
        score,turns,col,row,after,cleared=move
        cycle=len(rotations(SHAPES[piece])); rotate_n=(turns-orientation)%cycle
        # 順時針旋轉後重新截圖，直接讀取左邊界，不硬編 START_COLS。
        if rotate_n:
            for _ in range(rotate_n): p.press('up'); time.sleep(.035)
            time.sleep(.055)
            _,a=wait_active(p,cfg,settled,piece,timeout=.5)
        if a[1]!=turns:
            raise ValueError('旋轉方向不符，停止；確認遊戲控制設定')
        delta=col-a[3]
        for _ in range(abs(delta)):
            p.press('right' if delta>0 else 'left'); time.sleep(.025)
        time.sleep(.045)
        im,a=wait_active(p,cfg,settled,piece,timeout=.5)
        if a[1]!=turns or a[3]!=col:
            debug(im,cfg); raise ValueError('移動位置與預期不同，停止，未發出落下鍵')
        # 活動方塊若已被障礙物卡住，重新從實際高度確認落點。
        if a[2]>row:
            raise ValueError('方塊已超過試算落點，停止')
        p.press('space'); count+=1; total+=cleared
        print(f'第 {count} 塊 {piece}：旋轉方向 {turns}，欄 {col}，預計消行 {cleared}，累計 {total}',flush=True)
        settled=after; expected_piece=next_piece
        time.sleep(.28 if cleared else .15)
    print(f'已達測試上限 {limit} 塊；最後一次核對。')
    wait_active(p,cfg,settled,expected_piece)
    print('測試完成，已停止按鍵。')


def demo():
    board=empty_board(); board[-1]=[1,1,1,0,0,0,1,1,1,1]
    show(board); result=choose_move(board,'T'); print('T 試算：',result[:4], '消行',result[-1]); show(result[4])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group()
    for mode in ('calibrate','check','play','demo'):
        modes.add_argument('--'+mode,action='store_true')
    modes.add_argument('--image',type=Path,help='離線測試已校正尺寸的截圖，不按鍵')
    parser.add_argument('--limit',type=int,default=0,help='最多放幾塊，0 表示不限')
    args=parser.parse_args()
    if args.limit<0: parser.error('--limit 不可為負')
    if args.demo or not any((args.calibrate,args.check,args.play,args.image)):
        demo(); return
    if args.image:
        im=Image.open(args.image).convert('RGB'); cfg=load_config(); validate(cfg,im.size); inspect(im,cfg); return
    p=gui()
    try:
        if args.calibrate: calibrate(p); return
        cfg=load_config(); validate(cfg,tuple(p.size()))
        if args.check: countdown(); inspect(capture(p),cfg)
        elif args.play: play(p,cfg,args.limit)
    except p.FailSafeException:
        print('滑鼠移到螢幕角落，緊急停止。')


if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: print('已停止。')
    except (ValueError, OSError, ImportError, KeyError) as exc:
        print(f'停止：{exc}'); raise SystemExit(1)
