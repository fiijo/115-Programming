"""只擷取棋盤和三個預覽區。設定檔及 API 皆用主螢幕邏輯座標。"""
from contextlib import contextmanager
from statistics import mean, median
from time import perf_counter
from math import ceil

from PIL import Image
import tetris_mac as base


def layout(cfg):
    x, y, right, bottom = cfg["board"]
    a, b, c, d = cfg["next"]
    # 參考圖每格 26 點、NEXT 相距 60 點，舊版除錯圖則為 25 和 56 點。
    step = (bottom - y) / 20 * 2.27
    previews = [cfg["next"]]
    for i in (1, 2):
        previews.append(cfg.get(f"next{i+1}", (a, b + round(i * step), c, d + round(i * step))))
    for rect in previews:
        base.validate(dict(cfg, next=rect), cfg["screen"])
    if any(r[0] < right or r[1] < y or r[3] > bottom for r in previews):
        raise ValueError("請校正棋盤右側的 NEXT 範圍")
    if any(p[3] > q[1] for p, q in zip(previews, previews[1:])):
        raise ValueError("NEXT 框重疊")
    return (x, y, max(r[2] for r in previews), bottom), previews


def scale_for(size, rect):
    x, y, right, bottom = rect
    sx, sy = size[0] / (right - x), size[1] / (bottom - y)
    if min(sx, sy) < .98 or abs(sx - sy) > .02 or sx > 4:
        raise ValueError(f"區域截圖比例錯誤 {size}，請確認主螢幕及 Retina 縮放")
    return sx, sy


def quartz_grab(q, box):
    image = q.CGWindowListCreateImage(box, q.kCGWindowListOptionOnScreenOnly,
                                      q.kCGNullWindowID, q.kCGWindowImageNominalResolution)
    if image is None or q.CGImageGetBitsPerPixel(image) != 32:
        raise RuntimeError("Quartz 擷取失敗或像素格式不支援")
    size = q.CGImageGetWidth(image), q.CGImageGetHeight(image)
    stride = q.CGImageGetBytesPerRow(image)
    raw = q.CGDataProviderCopyData(q.CGImageGetDataProvider(image))
    return Image.frombytes("RGB", size, bytes(raw), "raw", "BGRX", stride, 1)


def mss_grab(sct, rect):
    frame = sct.grab(rect)
    # 高解析度時直接在原始像素上取樣，不整張 resize。
    return Image.frombytes("RGB", tuple(frame.size), frame.bgra, "raw", "BGRX")


@contextmanager
def capture(cfg, backend):
    import Quartz as q
    size = q.CGDisplayBounds(q.CGMainDisplayID()).size
    base.validate(cfg, (int(size.width), int(size.height)))
    if not q.CGPreflightScreenCaptureAccess():
        raise PermissionError("請在 macOS 允許執行端錄製螢幕")
    rect, _ = layout(cfg)
    x, y, right, bottom = rect
    if backend == "mss":
        import mss
        with (getattr(mss, "MSS", None) or mss.mss)() as sct:
            yield lambda: mss_grab(sct, rect)
    elif backend == "quartz":
        box = q.CGRectMake(x, y, right - x, bottom - y)
        yield lambda: quartz_grab(q, box)
    else:
        raise ValueError("請指定 mss 或 quartz")


def summary(values):
    return dict(mean_ms=round(mean(values), 3), median_ms=round(median(values), 3),
                p95_ms=round(sorted(values)[ceil(len(values) * .95) - 1], 3))


def benchmark(cfg, n=60):
    """不寫入畫面、不連網站、不送按鍵。包括轉換成 RGB 的時間。"""
    results = {}
    rect, _ = layout(cfg)
    for backend in ("mss", "quartz"):
        try:
            with capture(cfg, backend) as grab:
                for _ in range(3):
                    size = grab().size
                scale = scale_for(size, rect)
                values = []
                for _ in range(n):
                    start = perf_counter()
                    frame = grab()
                    values.append((perf_counter() - start) * 1000)
                    if frame.size != size:
                        raise ValueError("截圖尺寸改變")
                results[backend] = dict(size=size, scale=scale, n=n, **summary(values))
        except Exception as error:
            results[backend] = dict(error=str(error))
    return results


if __name__ == "__main__":
    print(benchmark(base.load_config()))
